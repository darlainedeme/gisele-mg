"""Institutional compounds: a school, a health unit, a religious building, a government office, a
fuel station, a warehouse or a large industrial building is one customer, with the buildings around
it that belong to it.

A rural school is a cluster: classroom blocks, latrines, the teachers' houses, a store. The
homestead rule groups those like a family's compound and would give them households: one
school can split into three homesteads, two of them counted as households.

1. Seeds. A building the official facility lists place, or the tag rules call a school, a
   health unit, a religious building or a government office; a fuel station (a place of that
   category on or beside the footprint); a warehouse (a storage place) or an industrial
   building of at least `INDUSTRIAL_MIN_M2`. A mill, a workshop, a carpentry shop or a shop
   stays its own customer with its own load and seeds nothing: in rural Mozambique those are
   usually inside a family's compound.
2. Campus polygons. An education, medical or religious land-use polygon makes every
   building whose centroid lies inside it one institution. Industrial land is zoning, not a
   compound, and is left out.
3. Growth, where no polygon holds the seed. The seed's homestead becomes the institution, then
   it takes the homestead or lone building nearest to it, edge to edge, while that lies within
   `GROW_M` and the institution stays within its type's caps (buildings, and the area of its
   buildings' hull). Only rural and peri-urban seeds grow; an urban seed is its building (or
   its polygon). Growth takes residential homesteads and ancillary buildings, never another
   customer (a shop, a mill, another facility).
4. Order. The institutions are carved out first; the homesteads are grouped and calibrated on
   the buildings left (`gisele.data.homesteads`).

Every number here is a placeholder, tagged default where a run uses it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import shapely

# the seeds that grow, in the order they claim buildings where two reach the same homestead
KINDS = ("health", "school", "admin", "religious", "fuel", "warehouse", "industrial")
PUBLIC_KINDS = ("health", "school", "admin", "religious")
INDUSTRIAL_MIN_M2 = 200.0  # placeholder: 757 of the country's 910 industrial buildings
GROW_M = 20.0  # placeholder: the distance, edge to edge, over which a seed takes a neighbour
# placeholders: at most this many buildings, and this much area within their hull (m2)
CAPS: dict[str, tuple[int, float]] = {
    "school": (20, 20_000.0),
    "health": (15, 15_000.0),
    "admin": (10, 10_000.0),
    "religious": (6, 5_000.0),
    "fuel": (4, 3_000.0),
    "warehouse": (10, 20_000.0),
    "industrial": (10, 20_000.0),
}
# land-use polygons that are an institution's campus: (Overture subtype, class or "*"). Industrial
# land is not one: it is zoning, and in Mozambique it holds neighbourhoods (034 buildings and 17,
# 660 households, one of them 1,630 buildings); industrial sites seed from their buildings instead
CAMPUS: dict[tuple[str, str], str] = {
    ("education", "*"): "school",
    ("medical", "*"): "health",
    ("religious", "*"): "religious",
}
GROWING_CLASSES = (0, 1)  # rural and peri-urban (GHSL SMOD 13 or below, 21 and 22)


def seed_kind(klass: np.ndarray, subtype: np.ndarray, area: np.ndarray) -> np.ndarray:
    """Per building, the institution it seeds by its class ("" none): the tag rules' public
    facilities, and industrial buildings of at least INDUSTRIAL_MIN_M2. Official lists, fuel
    stations and warehouses come from points placed on footprints (`with_points`)."""
    out = np.full(len(klass), "", dtype=object)
    pub = (klass == "public") & np.isin(subtype, PUBLIC_KINDS)
    out[pub] = subtype[pub]
    ind = (klass == "industrial") & (subtype == "industrial") & (area >= INDUSTRIAL_MIN_M2)
    out[ind] = "industrial"
    return out


def campus_kind(subtype: np.ndarray, klass: np.ndarray) -> np.ndarray:
    """Per land-use polygon, the institution its campus is ("" none)."""
    out = np.full(len(subtype), "", dtype=object)
    for (s, c), kind in CAMPUS.items():
        hit = subtype == s
        if c != "*":
            hit &= klass == c
        out[hit & (out == "")] = kind
    return out


@dataclass
class Compounds:
    """Per building: the institution it belongs to (-1 none), and its role."""

    institution: np.ndarray  # the index of its seed building, -1 none
    kind: np.ndarray  # the institution's kind, "" none
    role: np.ndarray  # "seed", "member" or ""
    by: np.ndarray  # "campus" or "growth" or ""
    # on a seed whose growth a cap stopped: "buildings", "area", or "homestead" (its own
    # homestead was already over the cap, so it is the seed alone); "" otherwise
    capped: np.ndarray

    @classmethod
    def none(cls, n: int) -> Compounds:
        return cls(
            institution=np.full(n, -1, dtype=np.int64),
            kind=np.full(n, "", dtype=object),
            role=np.full(n, "", dtype=object),
            by=np.full(n, "", dtype=object),
            capped=np.full(n, "", dtype=object),
        )


def compounds(
    geoms_m: np.ndarray,
    seeds: np.ndarray,
    homestead: np.ndarray,
    klass: np.ndarray,
    settlement: np.ndarray,
    keys: np.ndarray,
    campus_m: np.ndarray | None = None,
    campus_kinds: np.ndarray | None = None,
    grow_m: float = GROW_M,
    caps: dict[str, tuple[int, float]] | None = None,
    claimable: np.ndarray | None = None,
) -> Compounds:
    """The institutions among these buildings (metric footprints, national order irrelevant).

    `seeds` holds each building's kind ("" none), `homestead` its homestead id ("" none),
    `klass` its class (only residential homesteads and ancillary buildings are taken),
    `settlement` its class (0 rural, 1 peri-urban, 2 urban), `keys` a stable key per building
    (the order seeds claim in, within a kind). Campus polygons (metric) with their kinds come
    first. `claimable` marks the buildings this call may take (all by default), so a window's
    edge buildings, claimed elsewhere, stay out."""
    caps = CAPS if caps is None else caps
    n = len(geoms_m)
    out = Compounds.none(n)
    if not n:
        return out
    free = np.ones(n, dtype=bool) if claimable is None else claimable.copy()
    homestead = np.asarray(homestead, dtype=object)
    takeable = np.isin(klass, ("residential", "ancillary"))
    tree = shapely.STRtree(geoms_m)
    cent = shapely.centroid(geoms_m)
    # each homestead's buildings, in index order, looked up rather than searched for
    home_of: dict[str, list[int]] = {}
    for i, h in enumerate(homestead.tolist()):
        if str(h):
            home_of.setdefault(str(h), []).append(i)

    # 1. campus polygons: every building inside one is its institution
    if campus_m is not None and len(campus_m):
        kinds = campus_kinds if campus_kinds is not None else np.full(len(campus_m), "school")
        for j in np.argsort([KINDS.index(k) if k in KINDS else 99 for k in kinds], kind="stable"):
            inside = tree.query(campus_m[j], predicate="intersects")
            inside = np.array(
                [int(i) for i in inside if free[i] and shapely.contains(campus_m[j], cent[i])],
                dtype=np.int64,
            )
            if not len(inside):
                continue
            # the seed: a building of the campus's kind, else its largest building
            own = inside[seeds[inside] == kinds[j]]
            head = (
                int(own[0]) if len(own) else int(inside[np.argmax(shapely.area(geoms_m[inside]))])
            )
            out.institution[inside] = head
            out.kind[inside] = kinds[j]
            out.role[inside] = "member"
            out.role[head] = "seed"
            out.by[inside] = "campus"
            free[inside] = False

    # 2. growth from each seed not already in a campus
    order = sorted(
        (int(i) for i in np.flatnonzero((seeds != "") & free)),
        key=lambda i: (KINDS.index(str(seeds[i])), int(keys[i])),
    )
    for s in order:
        if not free[s]:
            continue
        kind = str(seeds[s])
        cap_n, cap_area = caps.get(kind, (1, 0.0))
        members = [s]
        if str(homestead[s]):  # the seed's homestead is the institution's start
            members = [i for i in home_of[str(homestead[s])] if free[i]] or [s]
        capped = ""
        if len(members) > cap_n:  # a homestead larger than the cap: the seed alone
            members = [s]
            capped = "homestead"
        chosen = set(members)
        # an urban seed, or one whose own homestead is over the cap, stands alone
        if settlement[s] in GROWING_CLASSES and capped != "homestead":
            while True:
                body = shapely.union_all(geoms_m[sorted(chosen)])
                near = tree.query(body, predicate="dwithin", distance=grow_m)
                cand = [
                    int(i)
                    for i in near
                    if i not in chosen and free[i] and takeable[i] and not str(seeds[i])
                ]
                if not cand:
                    break
                d = shapely.distance(body, geoms_m[cand])
                best = cand[int(np.argmin(d))]
                # a homestead joins whole, a lone building alone
                group = (
                    [i for i in home_of[str(homestead[best])] if free[i]]
                    if str(homestead[best])
                    else [best]
                )
                group = [i for i in group if i not in chosen and takeable[i] and not str(seeds[i])]
                grown = chosen | set(group)
                hull = shapely.convex_hull(shapely.union_all(geoms_m[sorted(grown)]))
                if len(grown) > cap_n or shapely.area(hull) > cap_area:
                    capped = "buildings" if len(grown) > cap_n else "area"
                    break
                chosen = grown
        idx = np.array(sorted(chosen), dtype=np.int64)
        out.institution[idx] = s
        out.kind[idx] = kind
        out.role[idx] = "member"
        out.role[s] = "seed"
        out.by[idx] = "growth"
        out.capped[s] = capped
        free[idx] = False
    return out


# what a seed is as a customer, where its own class says it is none (a listed school on a
# footprint the tag rules called a house is public already, placed by its list)
SEED_CLASS: dict[str, tuple[str, str]] = {
    "school": ("public", "school"),
    "health": ("public", "health"),
    "religious": ("public", "religious"),
    "admin": ("public", "admin"),
    "fuel": ("commercial", "shop"),
    "warehouse": ("industrial", "industrial"),
    "industrial": ("industrial", "industrial"),
}
CUSTOMER_CLASSES = ("public", "industrial", "commercial")


def institution_layer(ids: np.ndarray, kinds: np.ndarray, geoms: np.ndarray) -> Any:
    """Each institution on the site outlined (its buildings' hull, 2 m out), with its kind
    and its buildings here."""
    from gisele.core.geojson import feature_collection

    by: dict[str, list[int]] = {}
    for j in np.flatnonzero(ids != "").tolist():
        by.setdefault(str(ids[j]), []).append(int(j))
    outs, props_id, props_kind, props_n = [], [], [], []
    pad = 2.0 / 110_574.0
    for iid, members in sorted(by.items()):
        hull = shapely.buffer(shapely.convex_hull(shapely.union_all(geoms[members])), pad)
        outs.append(hull)
        props_id.append(iid)
        props_kind.append(str(kinds[members[0]]))
        props_n.append(len(members))
    return feature_collection(
        np.array(outs, dtype=object) if outs else np.empty(0, dtype=object),
        {"institution": props_id, "kind": props_kind, "buildings": props_n},
    )
