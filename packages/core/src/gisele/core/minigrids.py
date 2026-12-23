"""Mini-grid context measured at request time, without changing a run."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from pydantic import BaseModel, Field, PrivateAttr
from pyproj import Transformer
from shapely.ops import transform

from gisele.core.block1.context import Indicator
from gisele.core.types import AOI, Artefact, FeatureSet, Tag, Value


class Nearest(BaseModel):
    id: str
    name: str | None = None
    operator: str | None = None
    status: str
    edge_km: float
    centroid_km: float
    source: str
    source_date: str
    tag: Tag
    potential_customers: int | None = None


class Near(BaseModel):
    available: bool
    note: str | None = None
    near_km: float
    count_within: int | None = None
    overlap: bool | None = None
    nearest_existing: Nearest | None = None
    nearest_planned: Nearest | None = None
    rows: list[Indicator] = Field(default_factory=list)
    _overlapping: Nearest | None = PrivateAttr(default=None)
    # The review, for the risk row only: the nearest listed system whose mapped point lies inside
    # the site, and whether the list draws any service area
    _inside: Nearest | None = PrivateAttr(default=None)
    _has_areas: bool = PrivateAttr(default=False)


def near(aoi: AOI, points: Artefact[FeatureSet], near_km: float = 10.0) -> Near:
    import shapely

    out = Near(available=points.available, note=points.note, near_km=near_km)
    fs = points.payload
    project = Transformer.from_crs(fs.crs, aoi.crs, always_xy=True).transform
    site = transform(
        Transformer.from_crs("EPSG:4326", aoi.crs, always_xy=True).transform, aoi.shape()
    )
    systems = []
    overlaps = []
    areas = []
    inside = []
    if points.available:
        for i, g in enumerate(fs.geometry):
            status = str(fs.column("status")[i])
            if status not in ("existing", "under_development", "planned"):
                continue
            props = {k: col[i] for k, col in fs.columns.items()}
            point = transform(project, g)
            system = Nearest(
                **{
                    k: props.get(k)
                    for k in (
                        "id",
                        "name",
                        "operator",
                        "status",
                        "source",
                        "source_date",
                        "tag",
                        "potential_customers",
                    )
                },
                edge_km=float(site.distance(point)) / 1000,
                centroid_km=float(site.centroid.distance(point)) / 1000,
            )
            systems.append(system)
            area = props.get("service_area")
            # A listing's service area takes precedence; its mapped point refers only where the
            # listing draws no area
            if area is None and site.intersects(point):
                inside.append(system)
            if area is not None:
                intersects = bool(site.intersects(transform(project, shapely.from_wkb(area))))
                areas.append(intersects)
                if intersects:
                    overlaps.append(system)
        systems.sort(key=lambda s: (s.edge_km, s.id))
        out.nearest_existing = next((s for s in systems if s.status == "existing"), None)
        out.nearest_planned = next((s for s in systems if s.status != "existing"), None)
        out.count_within = sum(s.edge_km <= near_km for s in systems)
        out.overlap = any(areas) if areas else None
        out._overlapping = min(overlaps, key=lambda s: (s.edge_km, s.id)) if overlaps else None
        out._inside = min(inside, key=lambda s: s.id) if inside else None
        out._has_areas = bool(areas)

    def row(key: str, label: str, value: Value) -> None:
        out.rows.append(
            Indicator(
                key=f"grid.minigrid.{key}", section="3.1 Grid and plan", label=label, value=value
            )
        )

    for kind, nearest in (("existing", out.nearest_existing), ("planned", out.nearest_planned)):
        for measure, origin in (("edge", "edge"), ("centroid", "centroid")):
            value = (
                Value(
                    value=getattr(nearest, f"{measure}_km"),
                    unit="km",
                    tag=nearest.tag,
                    sources=points.sources,
                    note=f"{nearest.name or nearest.id}, {nearest.status}, "
                    f"{nearest.source}, {nearest.source_date}",
                )
                if nearest
                else Value.unavailable(points.note or f"no {kind} mini-grid in the list", "km")
            )
            row(f"{kind}.{measure}_km", f"Nearest {kind} mini-grid from the site's {origin}", value)
    row(
        "count_within",
        f"Mini-grids within {near_km:g} km (a placeholder, context only)",
        Value(
            value=out.count_within,
            unit="systems",
            tag=Tag.PROXY,
            sources=points.sources,
            note=f"Within {near_km:g} km of the site's edge; potential sites excluded. The "
            "distance is a placeholder and decides nothing",
        )
        if points.available
        else Value.unavailable(points.note or "no mini-grid list"),
    )
    row(
        "overlap",
        "Mini-grid service area overlaps the site",
        Value(
            value=out.overlap,
            tag=Tag.PROXY,
            sources=points.sources,
        )
        if out.overlap is not None
        else Value.unavailable(points.note or "no mini-grid service areas"),
    )
    return out


def sentence(near: Near) -> str | None:
    """The one sentence after the verdict: a listed service area over the site first; then a listed
    system's mapped point inside the site where that listing draws no service area (whatever other
    listings of the country draw); otherwise the nearest listed system's distance as context, with
    its source and date. No distance decides whether it shows: the screening distance is the Context
    page's placeholder count only."""
    if not near.available:
        return None
    status = {
        "existing": "existing",
        "planned": "planned",
        "under_development": "under development",
    }
    check = "check whether it serves or plans to serve these households before going further."

    def identity(x: Nearest) -> str:
        return f"{x.name or x.id} ({x.source}, {x.source_date})"

    if near.overlap and near._overlapping is not None:
        x = near._overlapping
        description = {
            "existing": "an existing mini-grid",
            "planned": "a planned mini-grid",
            "under_development": "a mini-grid under development",
        }[x.status]
        return f"This site lies inside the service area of {description}, {identity(x)}: {check}"
    if near._inside is not None:
        x = near._inside
        listed_as = {
            "existing": "A listed existing mini-grid",
            "planned": "A listed planned mini-grid",
            "under_development": "A listed mini-grid under development",
        }[x.status]
        return (
            f"{listed_as}, {identity(x)}, is mapped inside this site, "
            f"and this listing draws no service area: {check}"
        )
    listed = [x for x in (near.nearest_existing, near.nearest_planned) if x is not None]
    if not listed:
        return None
    x = min(listed, key=lambda c: c.edge_km)
    return (
        f"The nearest listed mini-grid, {x.name or x.id}, {status[x.status]} ({x.source}, "
        f"{x.source_date}), is {x.edge_km:.1f} km from this site, a distance given as context "
        "only: ask locally whether any mini-grid serves or plans to serve these households."
    )


def _json_scalar(value: Any) -> Any:
    if isinstance(value, np.generic):
        value = value.item()
    return None if isinstance(value, float) and not math.isfinite(value) else value


def layer_geojson(
    aoi: AOI, points: Artefact[FeatureSet], radius_m: float = 50_000
) -> dict[str, Any]:
    import shapely

    fs = points.payload
    project = Transformer.from_crs(fs.crs, aoi.crs, always_xy=True).transform
    centroid = transform(
        Transformer.from_crs("EPSG:4326", aoi.crs, always_xy=True).transform, aoi.shape()
    ).centroid
    to_wgs = Transformer.from_crs(fs.crs, "EPSG:4326", always_xy=True).transform
    features: list[dict[str, Any]] = []
    if points.available:
        for i, g in enumerate(fs.geometry):
            if centroid.distance(transform(project, g)) > radius_m:
                continue
            features.append(
                {
                    "type": "Feature",
                    "geometry": shapely.geometry.mapping(transform(to_wgs, g)),
                    "properties": {
                        k: _json_scalar(fs.column(k)[i])
                        for k in (
                            "id",
                            "name",
                            "operator",
                            "status",
                            "capacity_kw",
                            "connections",
                            "source",
                            "source_date",
                            "tag",
                        )
                    },
                }
            )
    features.sort(key=lambda f: str(f["properties"]["id"]))
    return {"type": "FeatureCollection", "features": features}
