"""The user's edits of the twin: the kinds a site's map can carry and the checks each must pass
before it is stored.

The app stores and serves them (`gisele.api.ugc`, the site's feature routes). The kinds: a
footprint drawn or deleted, a road, one of five land classes, the area the PV field must sit in,
and a pole the user moved. Every check here is
pure and deterministic, so a block can run the same one on a stored edit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.block2.attributes import MAIN_ROAD_CLASSES
from gisele.core.geometry import WGS84, project

REACH_M = 1000.0  # how far outside the site polygon an edit may reach
WHO_MAX = 64  # characters in the browser's edit label
# Size caps, D placeholders with no research source: a run tests every edit against block 5's raster
# cells and block 7's graph edges, so an unbounded edit would make one run arbitrarily slow. Both
# sit far above what a hand-drawn footprint, road or area, or a hand-edited village twin needs.
MAX_VERTICES = 5000  # per edit, GeoJSON positions counted as stored (rings closed)
MAX_FEATURES = 500  # live edits per author per site

# block 2's classes and their subtypes, as the Community page's building editor offers
# them (packages/web/src/pages/legends.tsx, SUBTYPES); the first subtype is the default
SUBTYPES: dict[str, tuple[str, ...]] = {
    "residential": ("house", "compound"),
    "commercial": ("shop", "workshop", "entertainment"),
    "public": ("school", "health", "religious", "admin", "market"),
    "industrial": ("mill", "industrial"),
    "ancillary": ("tiny", "outbuilding", "agricultural", "service"),
    "other": ("transportation", "military"),
}
# the classes block 2 counts as roads (it drops footways, steps, cycleways, bridleways
# and pedestrian ways, `block2.attributes.NON_ROAD_CLASSES`)
ROAD_CLASSES = (*MAIN_ROAD_CLASSES, "residential", "unclassified", "service", "track")
LAND_CLASSES = ("no_go_grid", "no_go_pv", "trees", "water", "mountain")

# each kind's geometry types and the property keys it takes
GEOMETRY: dict[str, tuple[str, ...]] = {
    "building_added": ("Polygon",),
    "building_removed": ("Polygon", "MultiPolygon"),
    "road": ("LineString",),
    "land_class": ("Polygon", "MultiPolygon"),
    "pv_area": ("Polygon", "MultiPolygon"),
    # Where the user put a pole; stored and shown, read by no block until the method for a moved
    # pole is decided
    "pole_moved": ("Point",),
}
PROPERTIES: dict[str, tuple[str, ...]] = {
    "building_added": ("class", "subtype", "households"),
    "building_removed": ("building_id",),
    "road": ("road_class",),
    "land_class": ("land_class",),
    "pv_area": (),
    "pole_moved": ("from",),
}
KINDS = tuple(GEOMETRY)


@dataclass(frozen=True)
class Problem:
    """One reason an edit is refused: the field it names (`kind`, `who`, `geometry` or
    `properties.<key>`) and what is wrong, in words the page can show."""

    field: str
    message: str


def check_who(who: str | None) -> tuple[str | None, list[Problem]]:
    """The edit label, stripped: required, at most 64 characters."""
    w = (who or "").strip()
    if not w:
        return None, [Problem("who", "required: the label this browser's edits go under")]
    if len(w) > WHO_MAX:
        return None, [Problem("who", f"at most {WHO_MAX} characters")]
    return w, []


def check_geometry(
    kind: str, geometry: dict[str, Any] | None, site: BaseGeometry, crs: str
) -> tuple[BaseGeometry | None, list[Problem]]:
    """The edit's geometry: its kind's GeoJSON type, valid, and within 1 km of the site
    polygon (`site` in EPSG:4326, measured in the site's working `crs`)."""
    allowed = GEOMETRY[kind]
    if not isinstance(geometry, dict) or "type" not in geometry:
        return None, [Problem("geometry", f"required: a GeoJSON {' or '.join(allowed)}")]
    if geometry["type"] not in allowed:
        return None, [
            Problem("geometry", f"a {kind} is a {' or '.join(allowed)}, not a {geometry['type']}")
        ]
    try:
        g = shapely.geometry.shape(geometry)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        return None, [Problem("geometry", f"not readable as GeoJSON: {e}")]
    if g.is_empty:
        return None, [Problem("geometry", "empty")]
    n = int(shapely.get_num_coordinates(g))
    if n > MAX_VERTICES:
        return None, [
            Problem(
                "geometry",
                f"too detailed: {n:,} vertices, at most {MAX_VERTICES:,}; simplify the shape",
            )
        ]
    if not g.is_valid:
        return None, [Problem("geometry", f"not valid: {shapely.is_valid_reason(g)}")]
    reach = project(site, WGS84, crs).buffer(REACH_M + 1.0)  # a metre for the buffer's facets
    if not reach.covers(project(g, WGS84, crs)):
        return None, [Problem("geometry", "reaches more than 1 km outside the site polygon")]
    return g, []


def _lonlat(x: Any) -> tuple[float, float] | None:
    """A [lon, lat] pair of finite numbers, or None."""
    if not isinstance(x, list | tuple) or len(x) != 2:
        return None
    if any(isinstance(v, bool) or not isinstance(v, int | float) for v in x):
        return None
    lon, lat = float(x[0]), float(x[1])
    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        return None
    return lon, lat


def check_properties(
    kind: str,
    properties: dict[str, Any] | None,
    building_ids: set[str] | None,
    site: BaseGeometry | None = None,
    crs: str | None = None,
    geometry: BaseGeometry | None = None,
) -> tuple[dict[str, Any], list[Problem]]:
    """The edit's properties against its kind's schema, with the defaults filled in.
    `building_ids` are the site's buildings for a `building_removed` (None: the site has
    no run with its buildings yet)."""
    p = dict(properties or {})
    problems = [
        Problem(f"properties.{k}", f"not a property of a {kind}")
        for k in sorted(p)
        if k not in PROPERTIES[kind]
    ]
    out: dict[str, Any] = {}
    if kind == "building_added":
        klass = p.get("class", "residential")
        if klass not in SUBTYPES:
            problems.append(Problem("properties.class", f"one of {', '.join(SUBTYPES)}"))
        else:
            subtype = p.get("subtype", SUBTYPES[klass][0])
            if subtype not in SUBTYPES[klass]:
                problems.append(
                    Problem("properties.subtype", f"one of {', '.join(SUBTYPES[klass])}")
                )
            out = {"class": klass, "subtype": subtype}
        hh = p.get("households")
        if hh is not None:
            if isinstance(hh, bool) or not isinstance(hh, int) or not 0 <= hh <= 100:
                problems.append(Problem("properties.households", "a whole number, 0 to 100"))
            else:
                out["households"] = hh
    elif kind == "building_removed":
        bid = p.get("building_id")
        if not isinstance(bid, str) or not bid:
            problems.append(Problem("properties.building_id", "required: the building's id"))
        elif building_ids is None:
            problems.append(
                Problem("properties.building_id", "no run of this site has its buildings yet")
            )
        elif bid not in building_ids:
            problems.append(Problem("properties.building_id", f"no building {bid} on this site"))
        else:
            out = {"building_id": bid}
    elif kind == "road":
        rc = p.get("road_class")
        if rc not in ROAD_CLASSES:
            problems.append(Problem("properties.road_class", f"one of {', '.join(ROAD_CLASSES)}"))
        else:
            out = {"road_class": rc}
    elif kind == "land_class":
        lc = p.get("land_class")
        if lc not in LAND_CLASSES:
            problems.append(Problem("properties.land_class", f"one of {', '.join(LAND_CLASSES)}"))
        else:
            out = {"land_class": lc}
    elif kind == "pole_moved":
        src = _lonlat(p.get("from"))
        if src is None:
            problems.append(
                Problem("properties.from", "required: the pole's old place, [lon, lat]")
            )
        else:
            here = shapely.Point(src)
            if site is not None and crs is not None:
                reach = project(site, WGS84, crs).buffer(REACH_M + 1.0)
                if not reach.covers(project(here, WGS84, crs)):
                    problems.append(
                        Problem("properties.from", "more than 1 km outside the site polygon")
                    )
            if geometry is not None and here.equals(geometry):
                problems.append(
                    Problem("properties.from", "the same place as the pole's new one: no move")
                )
            if not any(q.field == "properties.from" for q in problems):
                out = {"from": [src[0], src[1]]}
    return out, problems


def check(
    kind: str,
    geometry: dict[str, Any] | None,
    properties: dict[str, Any] | None,
    who: str | None,
    site: BaseGeometry,
    crs: str,
    building_ids: set[str] | None = None,
) -> tuple[dict[str, Any], list[Problem]]:
    """An edit as it would be stored ({kind, geometry, properties, who}) and every reason
    to refuse it; it is stored only when the list is empty."""
    if kind not in KINDS:
        return {}, [Problem("kind", f"one of {', '.join(KINDS)}")]
    w, problems = check_who(who)
    g, gp = check_geometry(kind, geometry, site, crs)
    props, pp = check_properties(kind, properties, building_ids, site, crs, g)
    problems += gp + pp
    out = {
        "kind": kind,
        "geometry": shapely.geometry.mapping(g) if g is not None else None,
        "properties": props,
        "who": w,
    }
    return out, problems
