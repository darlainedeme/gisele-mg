"""Stored-only 3D content assembly.

The endpoint and offline recorder pass the same read callback. No runner, adapter or
storage writer is reachable from this module.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from shapely.geometry import LineString, Point, mapping, shape

from gisele.core.geometry import WGS84, project, utm_epsg
from gisele.core.model3d_plant import PARAMS as PLANT_PARAMS
from gisele.core.model3d_plant import draw_plant
from gisele.core.model3d_poles import PARAMS as POLE_PARAMS
from gisele.core.model3d_poles import place_poles

Read = Callable[[str, str | None], dict[str, Any] | None]
MISSING = {"available": False, "note": "not stored"}
ICONS = {
    "mill",
    "workshop",
    "shop",
    "cold_room",
    "pump",
    "school",
    "health",
    "admin",
    "water_point",
}
ALIASES = {
    "feed_mill": "mill",
    "grain_mill": "mill",
    "maize_mill": "mill",
    "retail_shop": "shop",
    "water_kiosk": "water_point",
    "health_centre": "health",
    "health_center": "health",
    "welding": "workshop",
    "carpentry": "workshop",
    "irrigation": "pump",
}


def value(v: Any, default: float = 0) -> float:
    if isinstance(v, dict):
        v = v.get("value", v.get("p50", default))
    return float(v) if isinstance(v, int | float) else default


def labels_view(
    rows: list[dict[str, Any]], loads: list[dict[str, Any]], buildings: dict[str, Any] | None
) -> dict[str, Any]:
    centres = {
        str(f.get("properties", {}).get("id")): shape(f["geometry"]).centroid
        for f in (buildings or {}).get("features", [])
    }
    labels: list[dict[str, Any]] = []
    for row in rows:
        cls = str(row.get("customer_class", ""))
        if not cls.startswith("public/"):
            continue
        p = centres.get(str(row["id"]))
        if p is not None:
            labels.append(
                {
                    "id": str(row["id"]),
                    "kind": cls.split("/", 1)[1],
                    "name": row.get("name") or cls.split("/", 1)[1],
                    "lon": p.x,
                    "lat": p.y,
                }
            )
    for load in loads:
        if not load.get("building_id"):
            continue
        p = centres.get(str(load["building_id"]))
        lon, lat = load.get("lon"), load.get("lat")
        if lon is None or lat is None:
            if p is None:
                continue
            lon, lat = p.x, p.y
        labels.append(
            {
                "id": str(load["id"]),
                "kind": str(load.get("activity") or load.get("type_id") or "generic"),
                "name": load.get("name")
                or load.get("type_name")
                or load.get("activity")
                or "Productive user",
                "lon": lon,
                "lat": lat,
            }
        )
    labels.sort(key=lambda r: (r["kind"], r["name"], r["id"]))
    for i, label in enumerate(labels):
        kind = ALIASES.get(label["kind"], label["kind"])
        label.update(number=i + 1, icon=kind if kind in ICONS else "generic")
    return {"available": True, "note": None, "items": labels}


def donut_view(bundle: dict[str, Any], b4: dict[str, Any], b6: dict[str, Any]) -> dict[str, Any]:
    year = int(value(b6.get("design_year"), 1))
    y3 = next((r for r in bundle.get("by_year", []) if r["year"] == year), None)
    y4 = next((r for r in b4.get("by_year", []) if r["year"] == year), None)
    energy = b6.get("energy_kwh") or {}
    if y3 is None or y4 is None or "load_at_meters" not in energy:
        return dict(MISSING)
    categories: dict[str, float] = {"households": value(y3.get("residential_kwh"))}
    public: dict[str, float] = defaultdict(float)
    for r in bundle.get("buildings", []):
        if str(r.get("customer_class")).startswith("public/"):
            public[r["customer_class"].split("/", 1)[1]] += value(r.get("kwh_day"))
    public_sum = sum(public.values())
    for kind, weight in public.items():
        categories["public/" + kind] = (
            value(y3.get("public_kwh")) * weight / public_sum if public_sum else 0
        )
    productive: dict[str, float] = defaultdict(float)
    for r in b4.get("loads", []):
        productive[str(r.get("activity") or r.get("type_id") or "generic")] += value(
            r.get("daily_kwh_year1")
        )
    prod_sum = sum(productive.values())
    for kind, weight in productive.items():
        categories["productive/" + kind] = (
            value(y4.get("kwh")) * weight / prod_sum if prod_sum else 0
        )
    unscaled = sum(categories.values())
    if not unscaled:
        return dict(MISSING)
    meters = value(energy["load_at_meters"])
    slices = [
        {
            "name": k,
            "kwh": v * meters / unscaled,
            "source": "block3 design-year P50"
            if not k.startswith("productive/")
            else "block4 design-year P50, activity shares from stored loads",
            "tag": "default",
        }
        for k, v in sorted(categories.items())
    ]
    load = value(energy.get("load"))
    losses = value(energy.get("network_losses"))
    # Older outputs fold the safety margin into the meters figure. Do not invent it.
    margin = value(energy.get("safety_margin"))
    slices.extend(
        [
            {"name": k, "kwh": v, "source": source, "tag": "default"}
            for k, v, source in [
                (
                    "safety margin",
                    margin,
                    "block6.energy_kwh.safety_margin (0 when not separately stored)",
                ),
                ("network losses", losses, "block6.energy_kwh.network_losses"),
            ]
        ]
    )
    return {
        "available": True,
        "note": None,
        "year": year,
        "slices": slices,
        "load_kwh": load,
        "load_at_meters_kwh": meters,
        "unscaled_kwh": unscaled,
    }


def content(read: Read, params: dict[str, Any]) -> dict[str, Any]:
    b3, b4, b5, pick, b6, b7 = [
        read(b, None) for b in ("block3", "block4", "block5", "block5_pick", "block6", "block7")
    ]
    b3, b5 = b3 or {}, b5 or {}
    bundles = b3.get("bundles") or {}
    bundle: dict[str, Any] = bundles.get(params.get("bundle", "central")) or next(
        iter(bundles.values()), {}
    )
    buildings = read("block2", "buildings")
    labels = (
        labels_view(bundle.get("buildings", []), (b4 or {}).get("loads", []), buildings)
        if bundle and b4 is not None and buildings is not None
        else dict(MISSING)
    )
    donut = (
        donut_view(bundle, b4, b6)
        if bundle and b4 is not None and b6 is not None
        else dict(MISSING)
    )
    backbone = read("block7", "backbone")
    drops = read("block7", "drops")
    mv = read("block7", "mv_line")
    root = params.get("root_point")
    plot = None
    if pick is not None:
        plot = pick.get("chosen")
        r = pick.get("root") or {}
        root = [r.get("lon"), r.get("lat")]
    elif not root:
        plot = next(
            (c for c in b5.get("candidates", []) if c.get("rank") == params.get("plot_rank")), None
        ) or b5.get("chosen")
        r = b5.get("root") or plot or {}
        root = [r.get("lon"), r.get("lat")]
    feats = (backbone or {}).get("features", [])
    origin = (
        root
        if root and all(v is not None for v in root)
        else (list(shape(feats[0]["geometry"]).coords[0]) if feats else [0, 0])
    )
    crs = f"EPSG:{utm_epsg(*origin)}"

    def to_utm(g: Any) -> Any:
        return project(g, WGS84, crs)

    def to_geo(g: Any) -> Any:
        return mapping(project(g, crs, WGS84))

    lines = [
        (int(f.get("properties", {}).get("feeder", 0)), to_utm(shape(f["geometry"]))) for f in feats
    ]
    poles: dict[str, Any] = dict(MISSING)
    markers = []
    if b7 is not None and b7.get("bill"):
        bill = {k: value(v) for k, v in b7["bill"].items()}
        mv_shapes = [to_utm(shape(f["geometry"])) for f in (mv or {}).get("features", [])]
        mv_line = (
            LineString([c for line_part in mv_shapes for c in line_part.coords])
            if mv_shapes
            else None
        )
        poles = place_poles(
            bill,
            lines,
            [to_utm(shape(f["geometry"])) for f in (drops or {}).get("features", [])],
            mv_line,
            value((b7.get("parameters") or {}).get("angle_deg"), POLE_PARAMS["angle_deg"].value),
            str(b7.get("mode", "overhead")),
            root=to_utm(Point(origin)),
        )
        poles["points"] = [
            [*project(Point(x, y), crs, WGS84).coords[0], k] for x, y, k in poles.get("points", [])
        ]
    for feeder in sorted({f for f, _ in lines}):
        line = min(
            (line_part for f, line_part in lines if f == feeder),
            key=lambda line_part: line_part.distance(to_utm(Point(origin))),
        )
        p = min(
            (Point(line.coords[0]), Point(line.coords[-1])),
            key=lambda p: p.distance(to_utm(Point(origin))),
        )
        p = project(p, crs, WGS84)
        markers.append({"id": f"F{feeder + 1}", "lon": p.x, "lat": p.y})
    plant: dict[str, Any] = dict(MISSING)
    polygon = plot.get("polygon") if plot else None
    manual = bool(params.get("root_point")) or (pick or {}).get("how") == "placed_by_user"
    if (
        b6 is not None
        and b6.get("sizes")
        and root
        and all(v is not None for v in root)
        and (polygon or manual)
    ):
        sizes = b6["sizes"]
        bp = b5.get("parameters") or {}
        plant = draw_plant(
            value(sizes.get("pv_kwp")),
            value(bp.get("m2_per_kwp"), PLANT_PARAMS["m2_per_kwp"].value),
            value(bp.get("spacing_factor"), PLANT_PARAMS["spacing_factor"].value),
            value(sizes.get("battery_kwh_usable")),
            value(sizes.get("genset_new_kw")) + value(sizes.get("genset_existing_kept_kw")),
            to_utm(shape(polygon)) if polygon else None,
            to_utm(Point(root)),
        )
        plant["field"] = to_geo(shape(plant["field"]))
        plant["rows"] = [to_geo(shape(g)) for g in plant["rows"]]
        for box in plant["boxes"]:
            box["polygon"] = to_geo(shape(box["polygon"]))
    return {
        "poles": poles,
        "plant": plant,
        "labels": labels,
        "markers": {
            "available": bool(backbone),
            "note": None if backbone else "not stored",
            "items": markers,
        },
        "donut": donut,
    }
