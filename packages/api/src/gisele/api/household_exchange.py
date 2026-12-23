"""The granular CSV and building view, joined from stored model records only."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from gisele.api import household_types, households, rwi_credit
from gisele.core import draws
from gisele.core.block3 import household_edits
from gisele.core.block3.income import enabled

VERSION = 1
EDIT_COLUMN = "demand_override_kwh_month"
# A transport bound, not a model parameter. No partial import is accepted.
MAX_BYTES = 32 * 1024 * 1024
# the household file's upload is off in every view until the release. The download is unchanged.
# Tests turn it on so the validation below stays covered.
UPLOAD_OPEN = False
UPLOAD_OFF = "Uploading a household file is not available before the release"
METADATA_HEADER = "X-GISEle-Household-Metadata"
BASIS = (
    "Modelled households at the demand model's offered price, one saved sample at a time. "
    "Individual connection years were not estimated. Connected shares follow expected uptake; "
    "electricity use and energy bills include that share and the year's growth. Bills exclude "
    "connection payments. A sample's totals can differ from the separate median estimates."
)
FIRST_PASS = (
    "Business income feedback is on: these saved households describe the initial demand "
    "estimate, before that feedback. The Demand page shows the estimate with its effect."
)
IDENTITY_COLUMNS = frozenset(
    {"schema_version", "run_id", "bundle", "draw", "year", "household_id", "building_id"}
)
COLUMNS = (
    "schema_version",
    "run_id",
    "bundle",
    "draw",
    "year",
    "household_id",
    "building_id",
    "longitude",
    "latitude",
    "class",
    "subtype",
    "class_rule",
    "building_households",
    "building_area_m2",
    "building_served",
    "building_section",
    "homestead_id",
    "household_slot",
    "type",
    "power_w",
    "ramp_tier",
    "ramp_archetype",
    "appliances",
    "cooling_appliances",
    "cooling_months",
    # the baskets' CC BY 4.0 attribution, kept in the file itself: a saved CSV loses the response's
    # metadata header
    "appliance_source",
    "connected_share",
    "demand_kwh_month",
    "bill_usd_month",
    "tariff_usd_kwh",
    "demand_tag",
    EDIT_COLUMN,
)


def building_rows(data: bytes, building_id: str | None = None) -> list[dict[str, Any]]:
    # Do not copy geometry bytes or arbitrary columns into downloads.
    names = (
        "id",
        "lon",
        "lat",
        "class",
        "subtype",
        "class_rule",
        "households",
        "served",
        "section",
        "area_m2",
        "households_fixed",
        "homestead_id",
    )
    schema = pq.read_schema(pa.BufferReader(data))
    table = pq.read_table(pa.BufferReader(data), columns=[n for n in names if n in schema.names])
    if building_id is not None:
        table = table.filter(pc.equal(pc.cast(table["id"], pa.string()), building_id))
    rows: list[dict[str, Any]] = table.to_pylist()
    return rows


def household_locations(
    buildings: Sequence[Mapping[str, Any]], params: Mapping[str, Any]
) -> dict[str, tuple[Mapping[str, Any], int]]:
    """Invert the stored ids' deterministic building/slot keys, without sampling again."""
    surveyed = params.get("households_surveyed") or {}
    out: dict[str, tuple[Mapping[str, Any], int]] = {}
    seen = set()
    for building in buildings:
        bid = str(building["id"])
        if bid in seen:
            raise ValueError("duplicate building id in stored record")
        seen.add(bid)
        if building.get("class") != "residential":
            continue
        count = 1 if bid in surveyed else int(building.get("households") or 0)
        keys = draws.sub_keys(np.repeat(draws.keys([bid]), count + 1), np.arange(count + 1))
        for rank, key in enumerate(keys):
            hid = f"hh_{int(key):016x}"
            if hid in out:
                raise ValueError("ambiguous household id in stored record")
            out[hid] = building, rank
    return out


def record(
    run_id: str,
    params: Mapping[str, Any],
    data: bytes,
    twin: bytes,
    output: bytes,
    bundle: str | None,
    draw: int | None,
    year: int,
    *,
    building_id: str | None = None,
) -> dict[str, Any]:
    bundles = params.get("bundles") or ["central"]
    bundle = bundle or ("central" if "central" in bundles else str(bundles[0]))
    buildings = building_rows(twin, building_id)
    if building_id is not None and not buildings:
        raise KeyError(building_id)
    locations = household_locations(buildings, params)
    rows, info = households.read(
        data, bundle, draw, year, ids=locations if building_id is not None else None
    )
    edits = household_edits.read(params.get("assumptions"))
    model_record = json.loads(output)
    shapes = model_record.get("load_shapes")
    shapes = shapes if isinstance(shapes, Mapping) else None
    by_type = {
        kind: household_types.service_details(kind, shapes)
        for kind in {row["type"] for row in rows}
    }
    basis = BASIS
    if enabled(params.get("assumptions") or {}):
        basis += " " + FIRST_PASS
    result = []
    for row in sorted(rows, key=lambda r: r["id"]):
        if row["id"] not in locations:
            raise ValueError("a stored household has no matching building slot")
        building, slot = locations[row["id"]]
        lon, lat = building.get("lon"), building.get("lat")
        if (
            not isinstance(lon, int | float)
            or not isinstance(lat, int | float)
            or not -180 <= lon <= 180
            or not -90 <= lat <= 90
        ):
            raise ValueError("a household building has no valid WGS84 coordinate")
        kind = by_type[row["type"]]
        edited = row["id"] in edits
        result.append(
            {
                "schema_version": VERSION,
                "run_id": run_id,
                "bundle": bundle,
                "draw": info["draw"],
                "year": year,
                "household_id": row["id"],
                "building_id": building["id"],
                "longitude": lon,
                "latitude": lat,
                "class": building.get("class"),
                "subtype": building.get("subtype"),
                "class_rule": building.get("class_rule"),
                "building_households": building.get("households"),
                "building_area_m2": building.get("area_m2"),
                "building_served": building.get("served"),
                "building_section": building.get("section"),
                "homestead_id": building.get("homestead_id"),
                "household_slot": slot,
                "type": row["type"],
                "power_w": kind["power_w"],
                "ramp_tier": kind["ramp_tier"],
                "ramp_archetype": kind["ramp_archetype"],
                "appliances": kind["appliances"],
                "cooling_appliances": kind["cooling_appliances"],
                "cooling_months": kind["cooling_months"],
                "appliance_source": kind["source"],
                "connected_share": row["connected"],
                "demand_kwh_month": row["demand_kwh_month"],
                "bill_usd_month": row["bill_usd_month"],
                "tariff_usd_kwh": info["tariff_usd_kwh"],
                "demand_tag": "U" if edited else "D",
                "demand_basis": household_edits.BASIS if edited else BASIS,
                "appliance_basis": kind["basis"],
                "record_basis": basis,
                EDIT_COLUMN: edits.get(row["id"]),
            }
        )
    return {
        "status": "stored",
        "schema_version": VERSION,
        **info,
        "basis": basis,
        "rows": result,
        "buildings": buildings,
        "output": model_record,
        "editable_columns": [EDIT_COLUMN],
        "override_unit": household_edits.UNIT,
        "override_basis": household_edits.BASIS,
        "metadata": {
            "record_basis": basis,
            "demand_basis": {"D": BASIS, "U": household_edits.BASIS},
            "appliance_basis": next(iter(by_type.values()), {}).get(
                "basis", "No household appliance records in this selection."
            ),
            "appliance_source": household_types.RAMP_SOURCE,
            "override_unit": household_edits.UNIT,
            "override_max": household_edits.MAX_KWH_MONTH,
            "editable_columns": [EDIT_COLUMN],
        },
    }


def cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list | dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    text = str(value)
    # Spreadsheet formula escaping applies to text only, so negative coordinates stay numeric.
    if isinstance(value, str) and text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def export(view: Mapping[str, Any]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({k: cell(row[k]) for k in COLUMNS} for row in view["rows"])
    return stream.getvalue()


def same_cell(raw: str, original: Any, key: str) -> bool:
    """Accept spreadsheet formatting, while retaining exact household/run identities."""
    if key in IDENTITY_COLUMNS:
        return raw == cell(original)
    if isinstance(original, bool):
        return raw.strip().casefold() == str(original).casefold()
    if isinstance(original, int | float):
        try:
            value = float(raw)
        except ValueError:
            return False
        return math.isfinite(value) and math.isclose(value, original, rel_tol=1e-6)
    return raw.removeprefix("'") == cell(original).removeprefix("'")


def validate(
    text: str, view: Mapping[str, Any], params: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """Validate the whole export before returning any inputs for a rerun."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("household CSV exceeds 32 MiB")
    expected = {r["household_id"]: r for r in view["rows"]}
    edits = household_edits.read(params.get("assumptions"))
    changed, seen = 0, set()
    try:
        # the export's first line is the wealth index's credit, skipped as written
        body = rwi_credit.without_comments(text.lstrip("\ufeff"))
        reader = csv.DictReader(io.StringIO(body, newline=""), strict=True)
        if (
            reader.fieldnames is None
            or len(reader.fieldnames) != len(COLUMNS)
            or set(reader.fieldnames) != set(COLUMNS)
        ):
            raise ValueError("CSV headers must match the household export")
        for line, row in enumerate(reader, 2):
            hid = row.get("household_id") or ""
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"row {line}: wrong number of columns")
            if hid not in expected or hid in seen:
                raise ValueError(f"row {line}: unknown or duplicate household id")
            seen.add(hid)
            original = expected[hid]
            for key in COLUMNS:
                if key != EDIT_COLUMN and not same_cell(row[key], original[key], key):
                    raise ValueError(f"row {line}: {key} is read-only; use {EDIT_COLUMN}")
            raw = row[EDIT_COLUMN].strip()
            try:
                value = float(raw) if raw else None
            except ValueError:
                raise ValueError(
                    f"row {line}: demand must be blank or a non-negative number"
                ) from None
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError(f"row {line}: demand must be finite and non-negative")
            if value is not None and value > household_edits.MAX_KWH_MONTH:
                raise ValueError(
                    f"row {line}: demand must not exceed "
                    f"{household_edits.MAX_KWH_MONTH:g} {household_edits.UNIT}"
                )
            if value != original[EDIT_COLUMN]:
                changed += 1
                if value is None:
                    edits.pop(hid, None)
                else:
                    edits[hid] = value
    except csv.Error:
        raise ValueError("malformed household CSV") from None
    if seen != set(expected):
        raise ValueError("CSV must contain every exported household exactly once")
    assumptions = dict(params.get("assumptions") or {})
    if changed:
        if edits:
            assumptions[household_edits.KEY] = {
                "value": edits,
                "tag": "U",
                "unit": household_edits.UNIT,
                "basis": household_edits.BASIS,
                "source_run": expected[next(iter(expected))]["run_id"],
            }
        else:
            assumptions.pop(household_edits.KEY, None)
    return {**params, "assumptions": assumptions}, changed


def detail(view: Mapping[str, Any], building_id: str) -> dict[str, Any]:
    building = next((b for b in view["buildings"] if str(b["id"]) == building_id), None)
    if building is None:
        raise KeyError(building_id)
    bundle = (view["output"].get("bundles") or {}).get(view["bundle"], {})
    demand = next((b for b in bundle.get("buildings", []) if str(b["id"]) == building_id), None)
    return {
        "status": "stored",
        "schema_version": VERSION,
        "bundle": view["bundle"],
        "draw": view["draw"],
        "year": view["year"],
        "basis": view["basis"],
        "metadata": view["metadata"],
        "building": building,
        "demand": demand,
        "households": [r for r in view["rows"] if str(r["building_id"]) == building_id],
        "reasons": {
            "coordinates": "WGS84 position from the run's stored building record.",
            "classification": building.get("class_rule") or "No classification reason was stored.",
            "households": "The selected stored draw; counts can differ from the building estimate.",
            "tier": "The stored service level selected by the connection decision, or the "
            "desired level where the household did not connect. Its RAMP tier identifies "
            "the hourly-use archetype; placeholder shapes are identified in each row.",
            "kwh": "Each household's stored monthly contribution includes the selected year's "
            "growth and adoption ramp. User inputs, where present, carry tag U and their basis.",
            "demand": "The building's stored summary across draws, at the model offer; "
            "household rows are the selected draw and year, not the tariff verdict.",
            "appliances": "The service level's archetype basket, not observed appliance ownership.",
        },
    }
