"""Per-building attributes, the part of block 2 that is precomputed nationwide.

The same function runs in the nationwide precompute (one H3 partition at a time) and in the live
path (one polygon), so the values must depend only on the building and its neighbourhood, never on
which other buildings came in the same call:

- footprint metrics in the UTM zone of the building's own centroid,
- distances to the nearest road and main road within a 5 km cap, from roads
  loaded at least 5 km around every building,
- the class from the tag-then-size cascade (tags first, then size, shape and
  position), with the rule and a confidence,
- households from the class and the footprint, and persons at the country's
  persons per household,
- the HREA lightscore at the centroid and the served flag,
- the H3 cell (resolution 8) and its resolution-5 parent (the storage partition).

Things that depend on the whole site (wealth rank within the site, sections)
belong to blocks 2 and 3 proper, not here.
"""

from __future__ import annotations

import h3
import numpy as np
import shapely

from gisele.core.block1.served import HREA_THRESHOLD_BASIS
from gisele.core.geometry import WGS84, compactness, project, utm_zone_array
from gisele.core.params import Param, param
from gisele.core.types import FeatureSet, RasterWindow

CODE_VERSION = "block2-attributes/1"

PARAMS: dict[str, Param] = {
    "road_search_m": param(
        5000.0, "m", "search cap for road distances; beyond it the distance is left empty"
    ),
    "roadside_m": param(30.0, "m", "within 30 m of a main road raises the commercial prior"),
    "size_min_m2": param(
        15.0, "m2", "DRE Atlas size classes start at 15 m2; smaller footprints are ancillary"
    ),
    "size_medium_m2": param(120.0, "m2", "DRE Atlas size classes: small 15 to 120 m2"),
    "size_large_m2": param(
        200.0, "m2", "DRE Atlas size classes: medium 120 to 200 m2, large above"
    ),
    "strip_elongation": param(
        2.5,
        None,
        "oriented-envelope aspect above which a roadside building reads as a commercial strip",
    ),
    "household_area_m2": param(
        120.0,
        "m2",
        "one household per 120 m2 of residential footprint (one per DRE small-class footprint)",
    ),
    "max_households": param(4, "households", "cap per building"),
    "hrea_threshold": param(0.5, None, HREA_THRESHOLD_BASIS),
    "h3_resolution": param(8, None, "about 0.74 km2 per cell"),
    "partition_resolution": param(5, None, "storage partitions, about 252 km2 per cell"),
}

MAIN_ROAD_CLASSES = ("motorway", "trunk", "primary", "secondary", "tertiary")
NON_ROAD_CLASSES = ("footway", "steps", "cycleway", "bridleway", "pedestrian")

# Overture building subtype (from OSM building tags) to (class, subtype).
SUBTYPE_MAP: dict[str, tuple[str, str]] = {
    "residential": ("residential", "house"),
    "education": ("public", "school"),
    "medical": ("public", "health"),
    "religious": ("public", "religious"),
    "civic": ("public", "admin"),
    "commercial": ("commercial", "shop"),
    "entertainment": ("commercial", "entertainment"),
    "industrial": ("industrial", "industrial"),
    "agricultural": ("ancillary", "agricultural"),
    "outbuilding": ("ancillary", "outbuilding"),
    "service": ("ancillary", "service"),
    "transportation": ("other", "transportation"),
    "military": ("other", "military"),
}
# Overture building class refines or overrides the subtype.
CLASS_MAP: dict[str, tuple[str, str]] = {
    **dict.fromkeys(("school", "kindergarten", "college", "university"), ("public", "school")),
    **dict.fromkeys(("hospital", "clinic"), ("public", "health")),
    **dict.fromkeys(
        ("church", "mosque", "chapel", "cathedral", "temple", "shrine", "synagogue", "religious"),
        ("public", "religious"),
    ),
    **dict.fromkeys(
        ("government", "public", "civic", "townhall", "fire_station", "police"), ("public", "admin")
    ),
    **dict.fromkeys(
        ("retail", "commercial", "kiosk", "supermarket", "office"), ("commercial", "shop")
    ),
    **dict.fromkeys(
        ("industrial", "warehouse", "factory", "manufacture"), ("industrial", "industrial")
    ),
    **dict.fromkeys(
        (
            "house",
            "residential",
            "hut",
            "detached",
            "semidetached_house",
            "apartments",
            "bungalow",
            "terrace",
            "dormitory",
            "farm",
        ),
        ("residential", "house"),
    ),
    **dict.fromkeys(
        ("farm_auxiliary", "barn", "stable", "cowshed", "sty", "greenhouse", "silo"),
        ("ancillary", "agricultural"),
    ),
    **dict.fromkeys(
        ("shed", "garage", "garages", "toilets", "roof", "carport"), ("ancillary", "outbuilding")
    ),
}
# Places inside a footprint, matched on words of their category (first rule wins).
PLACE_RULES: tuple[tuple[tuple[str, ...], tuple[str, str]], ...] = (
    (
        ("school", "education", "college", "university", "kindergarten", "academy"),
        ("public", "school"),
    ),
    (("hospital", "clinic", "health", "medical", "doctor", "maternity"), ("public", "health")),
    (("church", "mosque", "worship", "religious", "temple", "chapel"), ("public", "religious")),
    (
        ("government", "town_hall", "police", "court", "post_office", "community", "municipal"),
        ("public", "admin"),
    ),
    (("market",), ("public", "market")),
    (("mill",), ("industrial", "mill")),
    (
        (
            "shop",
            "store",
            "restaurant",
            "bar",
            "cafe",
            "bank",
            "hotel",
            "lodging",
            "pharmacy",
            "retail",
            "atm",
            "fuel",
            "barber",
            "salon",
            "beauty",
            "service",
        ),
        ("commercial", "shop"),
    ),
)

CLASS_ORDER = ("public", "industrial", "commercial", "residential", "ancillary", "other")


def elongation(geoms_m: np.ndarray) -> np.ndarray:
    """Long over short side of each oriented envelope (1 for a square), vectorised."""
    n = len(geoms_m)
    out = np.ones(n, dtype=np.float64)
    if n == 0:
        return out
    ring = shapely.get_exterior_ring(shapely.oriented_envelope(geoms_m))
    counts = shapely.get_num_coordinates(ring)
    coords = shapely.get_coordinates(ring)
    ok = counts == 5
    if ok.all():
        c = coords.reshape(n, 5, 2)
    else:
        offsets = np.concatenate([[0], np.cumsum(counts)])[:-1]
        c = np.zeros((n, 5, 2))
        for i in np.flatnonzero(ok):
            c[i] = coords[offsets[i] : offsets[i] + 5]
    s1 = np.hypot(*(c[:, 1] - c[:, 0]).T)
    s2 = np.hypot(*(c[:, 2] - c[:, 1]).T)
    lo, hi = np.minimum(s1, s2), np.maximum(s1, s2)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(ok & (lo > 0), hi / lo, 1.0)
    return out


def _place_class(basic: object, category: object) -> tuple[str, str] | None:
    text = f"{basic or ''} {category or ''}".lower()
    if not text.strip():
        return None
    for words, result in PLACE_RULES:
        if any(w in text for w in words):
            return result
    return None


def _nearest_distance(points_m: np.ndarray, lines_m: np.ndarray, cap: float) -> np.ndarray:
    out = np.full(len(points_m), np.nan)
    if len(points_m) == 0 or len(lines_m) == 0:
        return out
    tree = shapely.STRtree(lines_m)
    idx, dist = tree.query_nearest(
        points_m, max_distance=cap, return_distance=True, all_matches=False
    )
    out[idx[0]] = dist
    return out


def building_attributes(
    buildings: FeatureSet,
    roads: FeatureSet,
    places: FeatureSet,
    hrea: RasterWindow | None,
    persons_per_household: float,
) -> FeatureSet:
    """Attributes for every building in `buildings` (same order), see module docstring."""
    p = {k: v.value for k, v in PARAMS.items()}
    n = len(buildings)
    geoms = buildings.geometry
    cent = shapely.centroid(geoms)
    lon = shapely.get_x(cent)
    lat = shapely.get_y(cent)
    zones = utm_zone_array(lon, lat) if n else np.empty(0, dtype=np.int64)

    area = np.zeros(n)
    perim = np.zeros(n)
    compact = np.zeros(n)
    elong = np.ones(n)
    d_road = np.full(n, np.nan)
    d_main = np.full(n, np.nan)

    road_class = roads.column("class")
    is_road = (roads.column("subtype") == "road") & ~np.isin(road_class, NON_ROAD_CLASSES)
    is_main = is_road & np.isin(road_class, MAIN_ROAD_CLASSES)
    road_geoms = roads.geometry[is_road] if len(roads) else roads.geometry
    main_geoms = roads.geometry[is_main] if len(roads) else roads.geometry

    for zone in np.unique(zones):
        sel = zones == zone
        crs = f"EPSG:{int(zone)}"
        g = project(geoms[sel], WGS84, crs)
        area[sel] = shapely.area(g)
        perim[sel] = shapely.length(g)
        compact[sel] = compactness(g)
        elong[sel] = elongation(g)
        c_m = project(cent[sel], WGS84, crs)
        if len(road_geoms):
            d_road[sel] = _nearest_distance(
                c_m, project(road_geoms, WGS84, crs), p["road_search_m"]
            )
        if len(main_geoms):
            d_main[sel] = _nearest_distance(
                c_m, project(main_geoms, WGS84, crs), p["road_search_m"]
            )

    size_class = np.where(
        area < p["size_min_m2"],
        "tiny",
        np.where(
            area < p["size_medium_m2"],
            "small",
            np.where(area < p["size_large_m2"], "medium", "large"),
        ),
    ).astype(object)

    cls = np.full(n, "", dtype=object)
    sub = np.full(n, "", dtype=object)
    rule = np.full(n, "", dtype=object)
    conf = np.zeros(n)

    # 1. tags: the building's own OSM tags through Overture, a tag always wins
    b_sub = buildings.column("subtype")
    b_cls = buildings.column("class")
    tagged = np.flatnonzero((b_cls != None) | (b_sub != None))  # noqa: E711
    for i in tagged:
        hit = CLASS_MAP.get(str(b_cls[i])) if b_cls[i] else None
        if hit is None and b_sub[i]:
            hit = SUBTYPE_MAP.get(str(b_sub[i]))
        if hit is not None:
            cls[i], sub[i] = hit
            rule[i] = "tag:building"
            conf[i] = 0.95

    # 1b. tags: a place inside the footprint (a school, a clinic, a shop)
    if len(places) and n:
        tree = shapely.STRtree(geoms)
        pairs = tree.query(places.geometry, predicate="within")
        basic = places.column("basic_category")
        category = places.column("category")
        best: dict[int, tuple[int, tuple[str, str]]] = {}
        for p_i, b_i in zip(pairs[0], pairs[1], strict=True):
            hit = _place_class(basic[p_i], category[p_i])
            if hit is None:
                continue
            rank = CLASS_ORDER.index(hit[0])
            if b_i not in best or rank < best[b_i][0]:
                best[int(b_i)] = (rank, hit)
        for b_i, (_rank, hit) in best.items():
            if rule[b_i] == "tag:building" and cls[b_i] != "residential":
                continue  # a specific building tag beats a place
            cls[b_i], sub[b_i] = hit
            rule[b_i] = "tag:place"
            conf[b_i] = 0.9

    # 2. size, shape and position, for buildings without a tag
    untagged = rule == ""
    roadside = d_main <= p["roadside_m"]
    strip = untagged & roadside & (elong >= p["strip_elongation"]) & (area >= 40)
    road_ml = untagged & roadside & ~strip & (area >= p["size_medium_m2"])
    tiny = untagged & (area < p["size_min_m2"])
    for mask, c, s, r, k in (
        (tiny, "ancillary", "tiny", "size:<15m2", 0.6),
        (strip & ~tiny, "commercial", "shop", "shape:roadside-strip", 0.5),
        (road_ml & ~tiny, "commercial", "shop", "position:roadside-medium-large", 0.45),
    ):
        cls[mask], sub[mask], rule[mask], conf[mask] = c, s, r, k
    rest = rule == ""
    for mask, s, r, k in (
        (rest & (size_class == "small"), "house", "size:small", 0.75),
        (rest & (size_class == "medium"), "house", "size:medium", 0.6),
        (rest & (size_class == "large"), "compound", "size:large", 0.45),
    ):
        cls[mask], sub[mask], rule[mask], conf[mask] = "residential", s, r, k

    # households: residential buildings only, one per 120 m2, capped
    hh = np.zeros(n, dtype=np.int64)
    res = cls == "residential"
    hh[res] = np.clip(
        np.floor(area[res] / p["household_area_m2"] + 0.5), 1, p["max_households"]
    ).astype(np.int64)
    hh_rule = np.where(res, "footprint:1-per-120m2-cap4", "non-residential").astype(object)
    persons = hh * float(persons_per_household)

    # HREA at the centroid
    if hrea is not None and hrea.data.size:
        light = hrea.sample(lon, lat)
        served = np.full(n, None, dtype=object)
        known = ~np.isnan(light)
        served[known] = light[known] >= p["hrea_threshold"]
    else:
        light = np.full(n, np.nan)
        served = np.full(n, None, dtype=object)

    r8 = np.array(
        [h3.latlng_to_cell(la, lo, p["h3_resolution"]) for la, lo in zip(lat, lon, strict=True)],
        dtype=object,
    )
    r5 = np.array([h3.cell_to_parent(c, p["partition_resolution"]) for c in r8], dtype=object)

    columns = {
        "id": buildings.column("id"),
        "lon": np.round(lon, 7),
        "lat": np.round(lat, 7),
        "area_m2": np.round(area, 2),
        "perimeter_m": np.round(perim, 2),
        "compactness": np.round(compact, 4),
        "elongation": np.round(elong, 3),
        "height_m": _float(buildings.column("height")),
        "num_floors": _float(buildings.column("num_floors")),
        "size_class": size_class,
        "dist_road_m": np.round(d_road, 1),
        "dist_main_road_m": np.round(d_main, 1),
        "class": cls,
        "subtype": sub,
        "class_rule": rule,
        "class_confidence": conf,
        "households": hh,
        "persons": np.round(persons, 2),
        "households_rule": hh_rule,
        "hrea_lightscore": np.round(light, 4),
        "served": served,
        "roof_material": buildings.column("roof_material"),
        "footprint_source": buildings.column("source"),
        # Overture's `source_confidence` is read but not kept: a new column here is a new precompute
        # (`PRECOMPUTE_VERSION`) and a nationwide re-run, not a label fix
        "h3_r8": r8,
        "h3_r5": r5,
    }
    return FeatureSet(geometry=geoms, columns=columns)


def _float(values: np.ndarray) -> np.ndarray:
    if values.dtype != object:
        return values.astype(np.float64)
    return np.where(values == None, np.nan, values).astype(np.float64)  # noqa: E711
