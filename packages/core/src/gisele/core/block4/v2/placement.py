"""Where a candidate would sit.

Every activity has a rule from the criteria table: roadside (the commercial building
nearest the main road), market cluster (the commercial building with most commercial
neighbours), landing site (the polygon's point nearest fishable water, or a landing tag
within 1 km), field edge (the polygon's point nearest perennial water), or the centre of
gravity: the demand-weighted centroid of the households, weighted by wealth (building
footprint, a proxy: RWI's 2.4 km cells are too coarse inside a village), snapped to the
nearest road inside the polygon and pushed out of any no-go area. The user can drag any
candidate; the business case does not depend on the point.

Everything here works in the site's metric CRS.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from gisele.core.types import Tag

COMMERCIAL_NEIGHBOUR_M = 150.0
LANDING_TAG_M = 1000.0


@dataclass(frozen=True)
class SiteGeometry:
    polygon: BaseGeometry
    ids: np.ndarray
    x: np.ndarray
    y: np.ndarray
    households: np.ndarray
    area_m2: np.ndarray
    commercial: np.ndarray  # bool
    dist_main_road_m: np.ndarray
    roads: BaseGeometry | None  # all roads touching the polygon, merged
    fishable_water: BaseGeometry | None
    perennial_water: BaseGeometry | None
    landing_tags: BaseGeometry | None  # points
    nogo: BaseGeometry | None


@dataclass(frozen=True)
class Placement:
    rule: str
    x: float
    y: float
    building_id: str | None
    note: str
    tag: Tag


def _snap_to_road(pt: shapely.Point, site: SiteGeometry) -> tuple[shapely.Point, str]:
    roads = site.roads
    if roads is None or roads.is_empty:
        return pt, "no road inside the polygon, left at the centroid"
    inside = roads.intersection(site.polygon)
    if inside.is_empty:
        inside = roads
    q = nearest_points(inside, pt)[0]
    return shapely.Point(q.x, q.y), f"snapped {pt.distance(q):.0f} m to the nearest road"


def _out_of_nogo(pt: shapely.Point, site: SiteGeometry) -> tuple[shapely.Point, str]:
    if site.nogo is None or site.nogo.is_empty or not site.nogo.contains(pt):
        return pt, ""
    free = site.polygon.difference(site.nogo)
    if free.is_empty:
        return pt, "; the whole polygon is a no-go area"
    q = nearest_points(free, pt)[0]
    return shapely.Point(q.x, q.y), f"; pushed {pt.distance(q):.0f} m out of a no-go area"


def centre_of_gravity(site: SiteGeometry) -> Placement:
    w = site.households.astype(np.float64) * np.maximum(site.area_m2.astype(np.float64), 1.0)
    if len(w) and w.sum() > 0:
        pt = shapely.Point(float((w * site.x).sum() / w.sum()), float((w * site.y).sum() / w.sum()))
        why = "households weighted by building footprint (wealth proxy)"
    else:
        rp = site.polygon.representative_point()
        pt = shapely.Point(rp.x, rp.y)
        why = "no households: the polygon's centre"
    snapped, note = _snap_to_road(pt, site)
    free, note2 = _out_of_nogo(snapped, site)
    return Placement(
        "centre_of_gravity",
        free.x,
        free.y,
        None,
        f"demand-weighted centroid, {why}; {note}{note2}",
        Tag.PROXY,
    )


def roadside(site: SiteGeometry) -> Placement:
    n = len(site.ids)
    if n == 0:
        p = centre_of_gravity(site)
        return Placement("roadside", p.x, p.y, None, "no buildings: " + p.note, p.tag)
    d = np.where(np.isfinite(site.dist_main_road_m), site.dist_main_road_m, 1e12)
    pool = np.flatnonzero(site.commercial) if site.commercial.any() else np.arange(n)
    i = int(pool[np.lexsort((site.ids[pool].astype(str), d[pool]))[0]])
    kind = "commercial building" if site.commercial.any() else "building"
    return Placement(
        "roadside",
        float(site.x[i]),
        float(site.y[i]),
        str(site.ids[i]),
        f"the {kind} nearest the main road ({d[i]:.0f} m)"
        if d[i] < 1e12
        else f"a {kind}, no main road in reach",
        Tag.PROXY,
    )


def market_cluster(site: SiteGeometry) -> Placement:
    idx = np.flatnonzero(site.commercial)
    if len(idx) == 0:
        p = roadside(site)
        return Placement(
            "market_cluster", p.x, p.y, p.building_id, "no commercial building: " + p.note, p.tag
        )
    xs, ys = site.x[idx], site.y[idx]
    dd = np.hypot(xs[:, None] - xs[None, :], ys[:, None] - ys[None, :])
    count = (dd <= COMMERCIAL_NEIGHBOUR_M).sum(axis=1)
    order = np.lexsort((site.ids[idx].astype(str), -count))
    i = int(idx[order[0]])
    return Placement(
        "market_cluster",
        float(site.x[i]),
        float(site.y[i]),
        str(site.ids[i]),
        "the commercial building with most commercial neighbours within "
        f"{COMMERCIAL_NEIGHBOUR_M:.0f} m "
        f"({int(count[order[0]]) - 1})",
        Tag.PROXY,
    )


def landing_site(site: SiteGeometry) -> Placement:
    if site.landing_tags is not None and not site.landing_tags.is_empty:
        near = site.landing_tags.intersection(site.polygon.buffer(LANDING_TAG_M))
        if not near.is_empty:
            q = nearest_points(near, site.polygon.centroid)[0]
            return Placement(
                "landing_site",
                q.x,
                q.y,
                None,
                "a landing, pier or fish-market tag within 1 km",
                Tag.PROXY,
            )
    if site.fishable_water is not None and not site.fishable_water.is_empty:
        q = nearest_points(site.polygon, site.fishable_water)[0]
        return Placement(
            "landing_site", q.x, q.y, None, "the polygon's point nearest fishable water", Tag.PROXY
        )
    p = centre_of_gravity(site)
    return Placement("landing_site", p.x, p.y, None, "no fishable water in reach: " + p.note, p.tag)


def field_edge(site: SiteGeometry) -> Placement:
    if site.perennial_water is not None and not site.perennial_water.is_empty:
        q = nearest_points(site.polygon, site.perennial_water)[0]
        return Placement(
            "field_edge", q.x, q.y, None, "the polygon's point nearest perennial water", Tag.PROXY
        )
    p = centre_of_gravity(site)
    return Placement("field_edge", p.x, p.y, None, "no perennial water in reach: " + p.note, p.tag)


RULES = {
    "centre_of_gravity": centre_of_gravity,
    "roadside": roadside,
    "market_cluster": market_cluster,
    "landing_site": landing_site,
    "field_edge": field_edge,
}


def place(rule: str, site: SiteGeometry) -> Placement:
    return RULES.get(rule, centre_of_gravity)(site)


def place_many(rule: str, site: SiteGeometry, n: int) -> list[Placement]:
    """`n` units of one activity (a pin with a count): the roadside and market rules take
    the next buildings in their order, one unit to a building; the other rules have one
    point, which the units share."""
    first = place(rule, site)
    if n <= 1 or rule not in ("roadside", "market_cluster") or len(site.ids) == 0:
        return [first] * max(n, 1)
    d = np.where(np.isfinite(site.dist_main_road_m), site.dist_main_road_m, 1e12)
    pool = (
        np.flatnonzero(site.commercial) if site.commercial.sum() >= n else np.arange(len(site.ids))
    )
    order = pool[np.lexsort((site.ids[pool].astype(str), d[pool]))]
    out = [first]
    for i in order:
        if len(out) >= n:
            break
        if str(site.ids[i]) == first.building_id:
            continue
        out.append(
            Placement(
                rule,
                float(site.x[i]),
                float(site.y[i]),
                str(site.ids[i]),
                f"the next building nearest the main road ({d[i]:.0f} m)",
                Tag.PROXY,
            )
        )
    while len(out) < n:
        out.append(first)
    return out
