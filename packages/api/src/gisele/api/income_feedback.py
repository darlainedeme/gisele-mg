"""One additional pass over demand and productive use."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from gisele.core import canonical
from gisele.core.block3 import income
from gisele.core.params import resolve
from gisele.core.types import Tag, Value

DESIGN_YEAR = "block6.design_year"
BUDGETS_FILE = "income_budgets.json"


def design_year_of(raw: Any, years: set[int], auto: int) -> int:
    """The year the residual is read at, as block 6 sizes for it: `auto` (or unset) is the
    year of largest demand, a whole project year (5, 5.0 or "5") is that year when the run
    models it, and any other value is refused with the key named, never a bare error."""
    if isinstance(raw, Mapping):
        raw = raw.get("value")
    if raw is None or raw == "auto":
        return auto
    try:
        year = float(raw) if not isinstance(raw, bool) else None
    except (TypeError, ValueError, OverflowError):
        year = None
    if year is None or not year.is_integer():
        raise ValueError(f"{DESIGN_YEAR} must be 'auto' or a whole project year, not {raw!r}")
    return int(year) if int(year) in years else auto


def block3_income(state: Any) -> Any:
    from gisele.api.network_run import design_year_load
    from gisele.api.productive_wiring import CASES_FILE
    from gisele.api.runner import (
        _block3,
        _Raw,
        demand_bundles,
        output_json,
        run_bundle,
        twin_table,
    )
    from gisele.core.block4.productive import SCENARIOS

    own = run_bundle(state.params)
    raw = state.results["block4"].files.get(CASES_FILE)
    payload = json.loads(raw) if raw else None
    buildings, loads = twin_table(state), output_json(state, "block4")["loads"]
    # each bundle at its own share ("at the bundle's share", low 0, central 0.10, high 0.20), the
    # high bundle a high horizon adds included
    by_bundle: dict[str, dict[str, float]] = {}
    skipped: dict[str, int] = {}
    for name in dict.fromkeys((*demand_bundles(state), own)):
        share_of = float(SCENARIOS[name]["income_feedback"].value)
        by_bundle[name], skipped_of = income.additions(buildings, loads, payload, share_of)
        if name == own:
            skipped = skipped_of
    share = SCENARIOS[own]["income_feedback"]
    monthly = by_bundle[own]
    first = output_json(state, "block3")
    out = _block3(state, income_monthly=by_bundle)
    second = json.loads(canonical.canonical_json(out.output))
    rows = income.comparison(first, second)
    design_year = design_year_of(
        state.params.assumptions.get(DESIGN_YEAR),
        {int(r["year"]) for r in rows},
        design_year_load(state)[0],
    )
    row = next(r for r in rows if r["bundle"] == own and r["year"] == design_year)
    summary = {
        "design_year": design_year,
        "bundle": own,
        "by_year": rows,
        "residual_share": row["residual_share"],
        "one_pass_unsettled": row["above_one_percent"],
        "baseline_connections_zero": row["connections_pass1"] == 0,
    }
    second["income_feedback"] = summary
    parameters = second["parameters"]
    additions = {
        "productive_income_feedback": resolve(income.PARAMS, state.params.assumptions, "ws03")[
            "productive_income_feedback"
        ].as_value(),
        "income_feedback_share": Value(
            value=share.value,
            unit="share",
            tag=Tag.DEFAULT,
            note="the run bundle's; each bundle at its own ("
            + ", ".join(f"{n} {SCENARIOS[n]['income_feedback'].value:g}" for n in by_bundle)
            + "); "
            + income.SOURCE,
        ),
        "income_feedback_lag": Value(
            value=1,
            unit="project year",
            tag=Tag.DEFAULT,
            note="first project year uses baseline cash",
        ),
        "income_feedback_owners": Value(
            value=len(monthly),
            unit="households",
            tag=Tag.DEFAULT,
            note="slot zero owns each unit on a residential building",
        ),
        "income_feedback_budget": Value(
            value=sum(monthly.values()),
            unit="USD/month",
            tag=Tag.DEFAULT,
            note="share times stored annual margin / 12",
        ),
        **{
            f"income_feedback_skipped_{k}": Value(
                value=v, unit="loads", tag=Tag.DEFAULT, note="not added to a household budget"
            )
            for k, v in skipped.items()
        },
    }
    parameters.update({k: v.model_dump(mode="json") for k, v in additions.items()})
    out.output = _Raw(second)
    # Keep the fixed additions beside the result for audit, never update them downstream:
    # bundle to owning building to USD/month
    out.files[BUDGETS_FILE] = json.dumps(by_bundle, sort_keys=True).encode()
    return out


def fixed_budgets(state: Any) -> dict[str, dict[str, float]] | None:
    """The income budgets block 3's second pass computed once, from pass one's margins, held fixed
    for the affordability loop: each pass reruns block 3 at its tariff with them, as it reruns block
    3 with the switch off, and no pass computes income again. None with the switch off, so that loop
    is the one it was."""
    if not getattr(state, "income_feedback", False):
        return None
    out = state.results.get("block3_income")
    raw = out.files.get(BUDGETS_FILE) if out is not None else None
    if raw is None:
        raise RuntimeError(
            f"block3_income stored no {BUDGETS_FILE}: the affordability loop cannot hold "
            "the income budgets fixed"
        )
    budgets: dict[str, dict[str, float]] = json.loads(raw)
    return budgets


def block4_income(state: Any) -> Any:
    from gisele.api.runner import _block4

    view = replace(state, results=dict(state.results))
    view.results["block3"] = state.results["block3_income"]
    return _block4(view)


def compute_state(state: Any, step: str) -> Any:
    if not income.enabled(state.params.assumptions) or step in (
        "block1",
        "block2",
        "block3",
        "block3_high",
        "block4",
        "block3_income",
        "block4_income",
    ):
        return state
    results = dict(state.results)
    for old, new in (("block3", "block3_income"), ("block4", "block4_income")):
        if new in results:
            results[old] = results[new]
    return replace(state, results=results)
