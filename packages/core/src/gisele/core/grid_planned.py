"""Distances to dated grid plans, assembled beside block 1 without changing its sheet."""

from __future__ import annotations

from typing import Any

import numpy as np
import shapely

from gisele.core.block1.context import Indicator
from gisele.core.geometry import WGS84, project
from gisele.core.types import AOI, Artefact, FeatureSet, Tag, Value

STATUSES = ("planned", "under_construction", "under_study")
PROPS = ("id", "feature", "status", "voltage_kv", "voltage_class", "name", "source", "source_date")


def distances(aoi: AOI, lines: Artefact[FeatureSet]) -> list[Indicator]:
    fs = lines.payload
    polygon = project(aoi.shape(), WGS84, aoi.crs)
    projected = project(fs.geometry, WGS84, aoi.crs)
    rows = []
    for status in STATUSES:
        for cls in ("MV", "HV", "unknown"):
            candidates = (
                [
                    i
                    for i in range(len(fs))
                    if fs.columns["feature"][i] == "line"
                    and fs.columns["status"][i] == status
                    and fs.columns["voltage_class"][i] == cls
                    and shapely.get_type_id(fs.geometry[i]) in (1, 5)
                ]
                if lines.available
                else []
            )
            for end, origin in (("centroid_km", polygon.centroid), ("edge_km", polygon)):
                note = (
                    lines.note
                    if not lines.available
                    else f"no {status} {cls} line in the grid-planned layer"
                )
                value = Value.unavailable(note or "grid-planned layer unavailable", unit="km")
                if candidates:
                    i = min(
                        candidates,
                        key=lambda i: (
                            float(shapely.distance(origin, projected[i])),
                            str(fs.columns["id"][i]),
                        ),
                    )
                    kv = fs.columns["voltage_kv"][i]
                    voltage = (
                        "unknown voltage"
                        if kv is None or not np.isfinite(float(kv))
                        else f"{kv:g} kV"
                    )
                    name = fs.columns.get("name", np.full(len(fs), None))[i]
                    note = f"{status.replace('_', ' ')}, {voltage}"
                    if name:
                        note += f", {name}"
                    note += f", {fs.columns['source'][i]}, {fs.columns['source_date'][i]}"
                    value = Value(
                        value=round(float(shapely.distance(origin, projected[i])) / 1000, 3),
                        unit="km",
                        tag=Tag.PROXY,
                        sources=lines.sources,
                        note=note,
                    )
                rows.append(
                    Indicator(
                        key=f"grid.{status}.{cls.lower()}.{end}",
                        section="3.1 Grid and plan",
                        label=(
                            f"Distance to the nearest {status.replace('_', ' ')} {cls} line "
                            f"({'centroid' if end == 'centroid_km' else 'edge'})"
                        ),
                        value=value,
                    )
                )
    return rows


def nearest(rows: list[Indicator]) -> tuple[float | None, str]:
    """The nearest dated plan line of any status and voltage, from the site's edge, and its
    description (status, voltage, name, source, date); with none, why. P5's grid question reads it
    from the batch table."""
    edges = [r for r in rows if r.key.endswith(".edge_km")]
    found = [r for r in edges if isinstance(r.value.value, (int, float))]
    if not found:
        # the layer's own note (missing, unreadable) over the per-kind "no ... line" notes
        notes = sorted({r.value.note for r in edges if r.value.note})
        layer = [n for n in notes if not n.endswith("line in the grid-planned layer")]
        return None, (layer[0] if layer else "no dated plan line in the grid-planned layer")
    best = min(found, key=lambda r: (float(r.value.value), r.key))  # type: ignore[arg-type]
    return float(best.value.value), str(best.value.note or "")  # type: ignore[arg-type]


def layer_geojson(
    aoi: AOI, lines: Artefact[FeatureSet], radius_m: float = 50_000
) -> dict[str, Any]:
    features = []
    fs = lines.payload
    if lines.available and len(fs):
        centre = project(aoi.shape(), WGS84, aoi.crs).centroid
        geoms = project(fs.geometry, WGS84, aoi.crs)
        for i in np.flatnonzero(shapely.distance(centre, geoms) <= radius_m):
            props = {}
            for k in PROPS:
                v = fs.columns[k][i]
                if isinstance(v, np.generic):
                    v = v.item()
                props[k] = None if isinstance(v, float) and not np.isfinite(v) else v
            features.append(
                {
                    "type": "Feature",
                    "geometry": shapely.geometry.mapping(fs.geometry[i]),
                    "properties": props,
                }
            )
    return {"type": "FeatureCollection", "features": features}
