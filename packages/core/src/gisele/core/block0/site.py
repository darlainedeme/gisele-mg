"""Block 0: turn a drawn, uploaded, searched or clicked area into an AOI and a site card.

Geometries are validated and repaired, 3D flattened, multipolygons
accepted; area warning above 5 km2 and refusal above 80 km2; working CRS the
local UTM zone; the AOI hash as the architecture specifies; the site card with
country, admin units, settlement class, centroid, area and as-of year. A polygon
crossing a border resolves to the country holding its centroid, with a warning.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, cast

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict
from shapely.geometry.base import BaseGeometry

from gisele.core.geometry import (
    WGS84,
    aoi_hash,
    circle,
    geodesic_area_km2,
    polygonal,
    project,
    round_coords,
    utm_epsg,
)
from gisele.core.params import param
from gisele.core.types import AOI, FeatureSet, RasterWindow, Status, Tag, Value

CODE_VERSION = "block0/3"  # 3: the guard on buildings; 2: the DRE Atlas settlement id

PARAMS = {
    "area_warn_km2": param(5.0, "km2", "warn above 5 km2"),
    "area_refuse_km2": param(
        80.0,
        "km2",
        "refuse above 80 km2, so a 5 km circle (78.5 km2) runs. What a site's size costs is "
        "guarded on its buildings",
    ),
    # the guard on a site's buildings: memory runs out before time does, both placeholders from one
    # cold run of each kind
    "buildings_warn": param(
        8000,
        "buildings",
        "placeholder: the pages took 108 to 126 s at 6,215 to 8,623 buildings, "
        "against 60 to 97 s at 347 to 1,928",
    ),
    "buildings_refuse": param(
        15000,
        "buildings",
        "placeholder: the run worker peaked at 9.1 GiB at 8,566 buildings, "
        "about 0.29 GiB more a thousand, so about 10.9 GiB at 15,000 of its 12 GiB (perf "
        "notes)",
    ),
    "buffer_m": param(200.0, "m", "road buffer default"),
    "radius_m": param(
        500.0, "m", "default radius around a point or a search result, adjusted on the map"
    ),
    "cluster_eps_m": param(150.0, "m", "DBSCAN distance, as the DRE Atlas builds settlements"),
    "cluster_min_samples": param(
        20, "buildings", "DBSCAN neighbours, as the DRE Atlas (3 in sparse countries)"
    ),
}

SMOD_LABELS = {
    30: ("urban centre", "urban centre"),
    23: ("dense urban cluster", "urban cluster"),
    22: ("semi-dense urban cluster", "urban cluster"),
    21: ("suburban or peri-urban", "urban cluster"),
    13: ("rural cluster (village)", "rural"),
    12: ("low density rural", "rural"),
    11: ("very low density rural", "rural"),
    10: ("water", "water"),
}


class EntryMode(StrEnum):
    DRAW = "draw"
    UPLOAD = "upload"
    SEARCH = "search"
    POINT_RADIUS = "point_radius"
    POINT_CLUSTER = "point_cluster"
    # a DRE Atlas settlement's outline, as published or edited
    DRE_ATLAS = "dre_atlas"


class SiteInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: EntryMode
    name: str | None = None
    as_of_year: int | None = None
    buffer_m: float = 200.0
    source_label: str | None = None  # file name, search result, or clicked point


class SiteContext(BaseModel):
    """What the caller looked up for the site card (all optional)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    iso3: str | None = None
    country_name: str | None = None
    country_source: str | None = None
    border: Any = None  # the country's land polygon, to detect crossings
    divisions: Any = None  # FeatureSet of division areas
    ghsl: Any = None  # RasterWindow around the centroid
    sources: tuple[str, ...] = ()
    dre: Any = None  # FeatureSet of DRE Atlas settlements around the polygon
    dre_sources: tuple[str, ...] = ()
    # the polygon's buildings, counted from the precompute (None: not counted)
    buildings: int | None = None
    buildings_sources: tuple[str, ...] = ()


class SiteCard(BaseModel):
    site_id: str
    aoi_hash: str
    name: str | None
    entry_mode: EntryMode
    source_label: str | None
    country: Value
    province: Value
    district: Value
    district_code_library: Value
    settlement_class: Value
    stratum: Value
    dre_settlement: Value
    centroid: dict[str, float]
    area_km2: Value
    buffer_m: Value
    working_crs: str
    as_of_year: Value
    run_year: int
    warnings: list[str]
    # counted before the run for the guard on buildings; a card saved before has none
    buildings: Value = Value.not_yet(
        "not counted for sites made by an earlier version", unit="buildings"
    )


class SiteResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    ok: bool
    refused: str | None = None
    aoi: AOI | None = None
    card: SiteCard | None = None
    warnings: list[str] = []


def dre_settlement(poly: BaseGeometry, ctx: SiteContext) -> Value:
    """The DRE Atlas settlement the site is, when they overlap by more than half.

    The overlap is measured against the smaller of the two areas, so a site drawn
    inside a large settlement and a small settlement inside a large site both match.
    """
    dre = ctx.dre
    if dre is None:
        return Value.unavailable("DRE Atlas settlements not available for this country")
    if len(dre) == 0:
        return Value(
            value=None, tag=Tag.PROXY, sources=ctx.dre_sources, note="no DRE settlement here"
        )
    best, best_ratio = None, 0.0
    for i, g in enumerate(dre.geometry):
        if g is None or not g.intersects(poly):
            continue
        smaller = min(float(g.area), float(poly.area))
        ratio = float(shapely.intersection(g, poly).area) / smaller if smaller > 0 else 0.0
        if ratio > best_ratio:
            best, best_ratio = i, ratio
    if best is None or best_ratio <= 0.5:
        return Value(
            value=None,
            tag=Tag.PROXY,
            sources=ctx.dre_sources,
            note="no DRE Atlas settlement overlaps the site by more than half",
        )
    name = dre.column("village_name")[best] if "village_name" in dre.columns else None
    return Value(
        value=str(dre.column("geohash")[best]),
        tag=Tag.PROXY,
        sources=ctx.dre_sources,
        note=f"{name or 'unnamed'}, overlap {best_ratio:.0%} of the smaller area",
    )


def normalise(geom: BaseGeometry) -> BaseGeometry:
    """Flatten, repair, keep the polygonal part, round to the hash precision."""
    poly = polygonal(geom)
    if poly.is_empty:
        return poly
    poly = polygonal(round_coords(poly))
    return shapely.normalize(poly)


def point_radius(lon: float, lat: float, radius_m: float) -> BaseGeometry:
    return circle(lon, lat, radius_m)


def cluster_polygon(
    lon: float,
    lat: float,
    centroids_lon: np.ndarray,
    centroids_lat: np.ndarray,
    eps_m: float = 150.0,
    min_samples: int = 20,
    cap_km2: float = 5.0,
) -> tuple[BaseGeometry, dict[str, Any]]:
    """The settlement around a point: DBSCAN on building centroids, the cluster
    holding or nearest the point, its concave hull buffered by half `eps_m`,
    shrunk around the point until it is under `cap_km2`."""
    from sklearn.cluster import DBSCAN

    crs = f"EPSG:{utm_epsg(lon, lat)}"
    pts = project(shapely.points(centroids_lon, centroids_lat), WGS84, crs)
    xy = np.column_stack([shapely.get_x(pts), shapely.get_y(pts)])
    p = project(shapely.Point(lon, lat), WGS84, crs)
    px, py = p.x, p.y
    if len(xy) < min_samples:
        raise ValueError("too few buildings around the point to form a settlement")
    labels = DBSCAN(eps=eps_m, min_samples=min_samples).fit_predict(xy)
    d = np.hypot(xy[:, 0] - px, xy[:, 1] - py)
    clustered = labels >= 0
    if not clustered.any():
        raise ValueError("no settlement cluster near the point")
    nearest = int(labels[clustered][np.argmin(d[clustered])])
    members = xy[labels == nearest]
    md = np.hypot(members[:, 0] - px, members[:, 1] - py)

    def hull(sel: np.ndarray) -> BaseGeometry:
        g = cast(BaseGeometry, shapely.concave_hull(shapely.multipoints(sel), ratio=0.3))
        buffered: BaseGeometry = g.buffer(eps_m / 2)
        return buffered

    poly = hull(members)
    info: dict[str, Any] = {"cluster_buildings": len(members), "capped": False}
    if poly.area / 1e6 > cap_km2:
        lo, hi = 0.0, float(md.max())
        for _ in range(30):
            mid = (lo + hi) / 2
            sel = members[md <= mid]
            if len(sel) >= 3 and hull(sel).area / 1e6 <= cap_km2:
                lo = mid
            else:
                hi = mid
        sel = members[md <= lo]
        poly = hull(sel)
        info.update(capped=True, radius_m=round(lo, 1), buildings_kept=len(sel))
    info["hull_km2"] = round(poly.area / 1e6, 3)
    back: BaseGeometry = project(poly, crs, WGS84)
    return back, info


def _admin(
    divisions: FeatureSet | None, lon: float, lat: float, subtype: str
) -> tuple[str | None, str | None]:
    if divisions is None or len(divisions) == 0:
        return None, None
    sub = divisions.column("subtype")
    cls = divisions.column("class")
    idx = np.flatnonzero((sub == subtype) & (cls == "land"))
    if len(idx) == 0:
        idx = np.flatnonzero(sub == subtype)
    hits = [int(i) for i in idx if shapely.contains_xy(divisions.geometry[i], lon, lat)]
    if not hits:
        return None, None
    i = hits[0]
    return str(divisions.column("name")[i]), str(divisions.column("division_id")[i])


def _smod(ghsl: RasterWindow | None, lon: float, lat: float) -> int | None:
    if ghsl is None or ghsl.data.size == 0:
        return None
    v = ghsl.sample(np.array([lon]), np.array([lat]))[0]
    return None if np.isnan(v) else int(v)


def define_site(geom: BaseGeometry, inp: SiteInput, ctx: SiteContext) -> SiteResult:
    poly = normalise(geom)
    if poly.is_empty:
        return SiteResult(
            ok=False, refused="the area is empty: draw or upload a polygon with an area"
        )
    area = geodesic_area_km2(poly)
    warn_km2 = float(PARAMS["area_warn_km2"].value)
    refuse_km2 = float(PARAMS["area_refuse_km2"].value)
    if area > refuse_km2:
        return SiteResult(
            ok=False,
            refused=(
                f"the area is {area:.1f} km2, above the {refuse_km2:.0f} km2 limit: "
                "GISEle-L studies a settlement, not a district (block 7 routes a village "
                "network). Draw a smaller polygon around the settlement."
            ),
        )
    n_buildings = ctx.buildings
    refuse_b = int(PARAMS["buildings_refuse"].value)
    warn_b = int(PARAMS["buildings_warn"].value)
    if n_buildings is not None and n_buildings > refuse_b:
        return SiteResult(
            ok=False,
            refused=(
                f"the area holds {n_buildings:,} buildings, more than the {refuse_b:,} one run "
                "can take. Draw a smaller area, around one settlement."
            ),
        )
    warnings: list[str] = []
    if area > warn_km2:
        warnings.append(
            f"the area is {area:.1f} km2, above {warn_km2:.0f} km2: runs take longer and "
            "the network design (block 7) may need an MV backbone"
        )
    if n_buildings is not None and n_buildings > warn_b:
        warnings.append(
            f"the area holds {n_buildings:,} buildings, more than {warn_b:,}: the pages take "
            "about two minutes"
        )
    c = poly.centroid
    lon, lat = float(c.x), float(c.y)
    epsg = utm_epsg(lon, lat)
    crs = f"EPSG:{epsg}"
    crossing = ctx.border is not None and not ctx.border.contains(poly)
    if crossing and ctx.border.intersects(poly):
        warnings.append(
            "the polygon crosses the national border or the coastline; it resolves to the "
            "country holding its centroid"
        )
    hash_ = aoi_hash(poly, inp.buffer_m)
    province, province_id = _admin(ctx.divisions, lon, lat, "region")
    district, district_id = _admin(ctx.divisions, lon, lat, "county")
    smod = _smod(ctx.ghsl, lon, lat)
    run_year = datetime.now(UTC).year
    src_div = tuple(s for s in ctx.sources if s.startswith("overture-division"))
    src_ghsl = tuple(s for s in ctx.sources if s.startswith("ghsl"))

    def admin_value(name: str | None, what: str) -> Value:
        if name is None:
            return Value.unavailable(f"no {what} found at the centroid in Overture divisions")
        return Value(value=name, tag=Tag.PROXY, sources=src_div)

    card = SiteCard(
        site_id=f"s_{hash_[:16]}",
        aoi_hash=hash_,
        name=inp.name,
        entry_mode=inp.mode,
        source_label=inp.source_label,
        country=(
            Value(
                value=ctx.iso3,
                tag=Tag.PROXY,
                sources=(ctx.country_source,) if ctx.country_source else (),
                note=ctx.country_name,
            )
            if ctx.iso3
            else Value.unavailable("the centroid is outside the countries GISEle-L has data for")
        ),
        province=admin_value(province, "province"),
        district=admin_value(district, "district"),
        district_code_library=Value.not_yet(
            "the census district, matched through the household library"
            + (f"; Overture division {district_id}" if district_id else "")
        ),
        settlement_class=(
            Value(
                value=SMOD_LABELS.get(smod, (f"class {smod}", ""))[0],
                tag=Tag.PROXY,
                sources=src_ghsl,
                note=f"GHSL SMOD code {smod}, epoch 2020",
            )
            if smod is not None
            else Value.unavailable("GHSL settlement model not available at the centroid")
        ),
        stratum=(
            Value(
                value=SMOD_LABELS.get(smod, ("", "unknown"))[1],
                tag=Tag.PROXY,
                sources=src_ghsl,
                note="urban centre, urban cluster or rural, the archetype library's three strata",
            )
            if smod is not None
            else Value.unavailable("needs the GHSL settlement class")
        ),
        dre_settlement=dre_settlement(poly, ctx),
        centroid={"lon": round(lon, 6), "lat": round(lat, 6)},
        area_km2=Value(
            value=round(area, 4),
            unit="km2",
            tag=Tag.MEASURED,
            note="geodesic area of the user's polygon",
        ),
        buildings=(
            Value(
                value=n_buildings,
                unit="buildings",
                tag=Tag.PROXY,
                sources=ctx.buildings_sources,
                note="the open footprints whose centre lies in the polygon, as block 2 takes them",
            )
            if n_buildings is not None
            else Value.unavailable(
                "not counted: the country's buildings are not precomputed", unit="buildings"
            )
        ),
        buffer_m=Value(
            value=inp.buffer_m,
            unit="m",
            tag=Tag.DEFAULT if inp.buffer_m == 200.0 else Tag.MEASURED,
            note=PARAMS["buffer_m"].basis,
        ),
        working_crs=crs,
        as_of_year=(
            Value(
                value=inp.as_of_year, tag=Tag.MEASURED, note="set by the user for a validation run"
            )
            if inp.as_of_year
            else Value(value=run_year, tag=Tag.DEFAULT, note="the run year, the default as-of year")
        ),
        run_year=run_year,
        warnings=warnings,
    )
    admin = {k: v for k, v in (("province", province), ("district", district)) if v}
    if province_id:
        admin["province_id"] = province_id
    if district_id:
        admin["district_id"] = district_id
    aoi = AOI(
        geometry=shapely.geometry.mapping(poly),
        buffer_m=inp.buffer_m,
        crs=crs,
        iso3=ctx.iso3,
        admin=admin,
        hash=hash_,
    )
    return SiteResult(ok=True, aoi=aoi, card=card, warnings=warnings)


def status_of(v: Value) -> Status:
    return v.status
