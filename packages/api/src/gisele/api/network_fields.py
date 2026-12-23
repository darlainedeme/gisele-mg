"""Read the motors and evaluated routes used by Network's Checks and LV or MV."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from gisele.api.network_run import _to_lonlat
from gisele.core.block7.engine import Design
from gisele.core.block7.graph import route_from_bytes
from gisele.core.block7.network import designs_from_bytes


def motors(
    network: Mapping[str, Any], loads: Mapping[str, Any], load_step: str, protected: bool
) -> dict[str, Any]:
    checked = (network.get("electrical") or {}).get("motor_starting") or {}
    by_id = {str(load["id"]): load for load in loads.get("loads") or []}
    reasons = {
        str(row[key]): (row.get("reason"), f"block7.{group}")
        for group, key in (
            ("not_placed", "id"),
            ("not_connected", "id"),
            ("unreachable", "building_id"),
        )
        for row in network.get(group) or []
        if row.get(key) is not None and row.get("reason")
    }
    rows = []
    for row in checked.get("rows") or []:
        motor_id = row.get("id")
        load = by_id.get(str(motor_id), {})
        building = load.get("building_id")
        connection = building or load.get("id")
        match = None
        if row.get("status") == "not on the design":
            match = reasons.get(str(motor_id)) or reasons.get(str(connection))
        reason, source = match if match is not None else (None, None)
        location = (
            [load["lon"], load["lat"]]
            if not protected and load.get("lon") is not None and load.get("lat") is not None
            else None
        )
        rows.append(
            {
                "motor_id": None if protected else motor_id,
                "type_id": row.get("type_id"),
                "status": row.get("status"),
                "motor_kw": row.get("motor_kw"),
                "building_id": None if protected else building,
                "connection_id": None if protected else connection,
                "location": location,
                "exclusion_reason": reason,
                "exclusion_source": source,
            }
        )
    return {
        "status": checked.get("status"),
        "rows": rows,
        "individual_locations": "withheld" if protected else "where recorded",
        "fields": {
            "motor_id": {"source": "block7.electrical.motor_starting.rows.id", "unit": "id"},
            "type_id": {"source": "block7.electrical.motor_starting.rows.type_id", "unit": "id"},
            "status": {"source": "block7.electrical.motor_starting.rows.status", "unit": "status"},
            "motor_kw": {"source": "block7.electrical.motor_starting.rows.motor_kw", "unit": "kW"},
            "building_id": {"source": f"{load_step}.loads.building_id", "unit": "id"},
            "connection_id": {"source": f"{load_step}.loads.building_id or loads.id", "unit": "id"},
            "location": {"source": f"{load_step}.loads.lon and loads.lat", "unit": "WGS84 degrees"},
            "exclusion_reason": {"source": "row.exclusion_source", "unit": "text"},
        },
    }


def route_options(table: Mapping[str, Any]) -> list[dict[str, Any]]:
    options = []
    for item in table.get("lv") or []:
        row = item["row"]
        options.append(
            {
                "id": f"lv:{row['k']}",
                "kind": "lv_only",
                "feeders": row["k"],
                "passes_p50": row.get("feasible"),
                "passes_p90": row.get("feasible_p90"),
                "source": "block7_search/candidates.json:lv",
            }
        )
    for item in table.get("mv") or []:
        row = item["row"]
        options.append(
            {
                "id": f"mv:{row['system']}:{row['transformers_asked']}",
                "kind": "mv_lv",
                "system": row["system"],
                "transformers_asked": row["transformers_asked"],
                "passes_evaluation": row.get("feasible"),
                "source": "block7_search/candidates.json:mv",
            }
        )
    return options


def route_geometry(
    option: Mapping[str, Any], archive: bytes, route: bytes, crs: str
) -> dict[str, Any] | None:
    pairs, mv = designs_from_bytes(archive)
    designs: list[tuple[str, Design, str]] = []
    if option["kind"] == "lv_only":
        pair = next((p for p in pairs if p.plain.k == option["feeders"]), None)
        if pair is None:
            return None
        if option["passes_p90"] is True and pair.grown is not None and pair.grown.feasible:
            designs.append(("LV", pair.grown, "P90"))
        elif option["passes_p50"] is True and pair.plain.feasible:
            designs.append(("LV", pair.plain, "P50"))
    elif option["passes_evaluation"] is True:
        choice = next(
            (d for d in mv if d.system == option["system"] and d.m == option["transformers_asked"]),
            None,
        )
        if choice is not None and choice.feasible:
            if choice.mv is not None:
                designs.append(("MV", choice.mv, "P90"))
            designs.extend(("LV", c.grown, "P90") for c in choice.cells if c.grown is not None)
    if not designs:
        return None
    xy = route_from_bytes(route).xy
    lonlat = _to_lonlat(crs)(xy).round(7).tolist()
    features = [
        {
            "type": "Feature",
            "properties": {"option_id": option["id"], "kind": kind, "design_set": design_set},
            "geometry": {"type": "LineString", "coordinates": [lonlat[i] for i in line.nodes]},
        }
        for kind, design, design_set in designs
        for line in design.lines
        if len(line.nodes) > 1
    ]
    return {"type": "FeatureCollection", "features": features}
