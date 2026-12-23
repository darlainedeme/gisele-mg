"""Schematic plant geometry in UTM metres, never a sizing calculation."""

from __future__ import annotations

import math
from typing import Any

from shapely.geometry import LineString, Point, Polygon, box, mapping

from gisele.core.block5.siting import PARAMS as SITING_PARAMS
from gisele.core.params import param

PARAMS = {
    "m2_per_kwp": SITING_PARAMS["m2_per_kwp"],
    "spacing_factor": SITING_PARAMS["spacing_factor"],
    "aspect_ratio": param(2.0, None, "placeholder: east-west field aspect ratio"),
    "row_spacing_m": param(5.0, "m", "placeholder: schematic PV rows"),
    "container_kwh": param(500.0, "kWh", "placeholder: usable capacity per started container"),
    "battery_dimensions": param([6.1, 2.4, 2.6], "m", "placeholder: 20-foot battery container"),
    "generator_threshold_kw": param(80.0, "kW", "placeholder: 100 kVA at power factor 0.8"),
    "small_house": param([4.0, 3.0, 3.0], "m", "placeholder: small generator house"),
    "large_house": param([6.0, 4.0, 3.5], "m", "placeholder: large generator house"),
    "gap_m": param(2.0, "m", "placeholder: schematic gap beside the field"),
}


def draw_plant(
    pv_kwp: float,
    m2_per_kwp: float,
    spacing_factor: float,
    battery_kwh: float,
    genset_kw: float,
    plot: Polygon | None,
    root: Point,
) -> dict[str, Any]:
    """Shrink the centroid-centred rectangle until the entire field is inside the plot."""
    area = max(0, pv_kwp * m2_per_kwp * spacing_factor)
    width = math.sqrt(area * PARAMS["aspect_ratio"].value)
    depth = area / width if width else 0
    centre = (
        plot.centroid
        if plot is not None
        else Point(root.x + width / 2 + PARAMS["gap_m"].value, root.y)
    )

    def rectangle(scale: float) -> Polygon:
        return box(
            centre.x - width * scale / 2,
            centre.y - depth * scale / 2,
            centre.x + width * scale / 2,
            centre.y + depth * scale / 2,
        )

    scale = 1.0
    if plot is not None and not plot.covers(rectangle(scale)):
        lo, hi = 0.0, 1.0
        for _ in range(50):
            mid = (lo + hi) / 2
            if plot.covers(rectangle(mid)):
                lo = mid
            else:
                hi = mid
        scale = lo
    field = rectangle(scale)
    x0, y0, x1, y1 = field.bounds
    rows = [
        mapping(
            LineString(
                [
                    (x0, y0 + (i + 0.5) * PARAMS["row_spacing_m"].value),
                    (x1, y0 + (i + 0.5) * PARAMS["row_spacing_m"].value),
                ]
            )
        )
        for i in range(int((y1 - y0) / PARAMS["row_spacing_m"].value))
    ]
    boxes = []
    x = x0

    def add(kind: str, dims: list[float]) -> None:
        nonlocal x
        w, d, h = dims
        boxes.append(
            {
                "kind": kind,
                "polygon": mapping(
                    box(x, y1 + PARAMS["gap_m"].value, x + w, y1 + PARAMS["gap_m"].value + d)
                ),
                "height_m": h,
            }
        )
        x += w + PARAMS["gap_m"].value

    for _ in range(math.ceil(max(0, battery_kwh) / PARAMS["container_kwh"].value)):
        add("battery", PARAMS["battery_dimensions"].value)
    if genset_kw > 0:
        add(
            "generator",
            PARAMS[
                "small_house"
                if genset_kw <= PARAMS["generator_threshold_kw"].value
                else "large_house"
            ].value,
        )
    return {
        "available": True,
        "note": "PV field shrunk to fit the chosen plot" if scale < 1 else None,
        "field": mapping(field),
        "rows": rows,
        "boxes": boxes,
        "requested_area_m2": area,
        "area_m2": field.area,
    }
