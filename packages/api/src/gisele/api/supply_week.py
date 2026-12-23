"""Supply's first week by customer class, read from the run's saved sizing inputs."""

from __future__ import annotations

import io
import json
from collections.abc import Mapping
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.api.engine import FileReader
from gisele.api.runner import RunParams, run_bundle
from gisele.core.block3.income import enabled as income_enabled
from gisele.core.block6.mgpy_bridge import PIN as MGPY_ENGINE
from gisele.core.finance import project_years
from gisele.core.graph import split_branch

HOURS = 168
CLASSES = ("households", "public", "productive", "cooking", "losses")


def _week_rows(data: bytes, year: int, columns: list[str], bundle: str | None = None) -> pa.Table:
    filters: list[tuple[str, str, int | str]] = [("year", "=", year), ("hour", "<", HOURS)]
    if bundle is not None:
        filters.append(("bundle", "=", bundle))
    table = pq.read_table(io.BytesIO(data), columns=["hour", *columns], filters=filters)
    table = table.sort_by("hour")
    if not np.array_equal(table["hour"].to_numpy(), np.arange(HOURS)):
        raise ValueError("the saved load has no complete first week for this year")
    return table


def _kw(table: pa.Table, column: str) -> np.ndarray:
    return np.asarray(table[column].to_numpy(), dtype=np.float64)


def _watts(classes: np.ndarray, load: np.ndarray, losses: np.ndarray) -> dict[str, list[float]]:
    """Round the stack to the published week's watts, keeping the recorded losses.

    Distribute any spare watts in order of the fractional remainders of the meter
    classes. This keeps the stack nonnegative and its sum exact at the API's precision.
    """
    meter_watts = np.rint((load - losses) * 1000).astype(np.int64)
    meters = classes.sum(axis=1)
    shares = np.divide(
        classes, meters[:, None], out=np.zeros_like(classes), where=meters[:, None] > 0
    )
    quotas = shares * meter_watts[:, None]
    watts = np.floor(quotas).astype(np.int64)
    order = np.argsort(watts - quotas, axis=1, kind="stable")
    for hour, spare in enumerate(meter_watts - watts.sum(axis=1)):
        watts[hour, order[hour, :spare]] += 1
    stack = np.column_stack((watts, np.rint(losses * 1000))) / 1000
    return dict(zip(CLASSES, stack.T.tolist(), strict=True))


def first_week(
    output: Mapping[str, Any], stored_step: str, params: RunParams, read: FileReader
) -> dict[str, list[float]] | None:
    """Draw the 168 published hours from the exact meter and loss basis used to size.

    A detailed verdict at a different tariff has its own meter series, but the run
    stores only its total. The original tariff's classes cannot split that series.
    """
    week = output.get("first_week") or {}
    if not week.get("load"):
        return None
    block, lens = split_branch(stored_step)
    if block == "block6_mgpy":
        detailed = json.loads(read(stored_step, "output.json") or b"{}")
        verdict = detailed.get("verdict") or {}
        if verdict.get("status") != "computed" or verdict.get("on") != "run":
            return None

    suffix = "_income" if income_enabled(params.assumptions) else ""
    load_data = read(f"block4{suffix}", "load_8760.parquet")
    profile_data = read(f"block3{suffix}", "profile_8760.parquet")
    if load_data is None or profile_data is None:
        return None

    year = output.get("design_year")
    if block == "block6_mgpy" or output.get("engine") == MGPY_ENGINE:
        # The detailed dispatch checks the final year even when the preview picked an
        # earlier design year. It takes at most the project's recorded horizon.
        years = pq.read_table(io.BytesIO(load_data), columns=["year"])["year"].to_numpy()
        labels = sorted(set(years.tolist()))[: project_years(params.for_block("finance"))]
        year = labels[-1] if labels else None
    if not isinstance(year, int):
        return None

    columns = ["p50_kw", "p50_residential_kw"]
    cooking_column = "p50_cooking_kw"
    names = pq.ParquetFile(io.BytesIO(profile_data)).schema_arrow.names
    if cooking_column in names:
        columns.append(cooking_column)
    profile = _week_rows(profile_data, year, columns, run_bundle(params))
    load_rows = _week_rows(load_data, year, ["residential_public_kw", "productive_kw"])
    combined = _kw(load_rows, "residential_public_kw")
    if not np.array_equal(combined, _kw(profile, "p50_kw")):
        return None
    households = _kw(profile, "p50_residential_kw")
    cooking = _kw(profile, cooking_column) if cooking_column in columns else np.zeros(HOURS)
    public = combined - households - cooking
    # Block 3 stores its parts and total independently at float32 precision.
    if np.any(public < -2 * np.finfo(np.float32).eps * combined):
        return None

    cap_step = f"block7_connect@{lens}" if lens is not None else "block7_connect"
    cap = json.loads(read(cap_step, "output.json") or b"{}")
    kept = (cap.get("kept_share") or {}) if cap.get("status") == "computed" else {}
    meter_share = float(kept.get("residential_public_load", 1.0))
    productive_share = float(kept.get("productive_load", 1.0))
    classes = np.column_stack(
        (
            households * meter_share,
            np.maximum(public, 0.0) * meter_share,
            _kw(load_rows, "productive_kw") * productive_share,
            cooking * meter_share,
        )
    )
    margin = ((output.get("parameters") or {}).get("safety_margin") or {}).get("value") or 0.0
    load = np.asarray(week["load"], dtype=np.float64)
    losses = np.asarray(week.get("network_losses", np.zeros(HOURS)), dtype=np.float64)
    meters = classes.sum(axis=1)
    if (
        load.shape != (HOURS,)
        or losses.shape != (HOURS,)
        or np.any(losses < 0)
        or np.any(losses > load)
        or np.any(classes < 0)
        or np.any((meters == 0) & (load > losses))
        # Both the load and the loss were rounded to the nearest watt in first_week.
        or not np.allclose(meters * (1.0 + margin) + losses, load, atol=0.001001, rtol=0)
    ):
        return None
    return _watts(classes, load, losses)
