"""Public facilities from official lists: where a country's ministries publish where their schools
and health units are, the twin places them from those lists before any tag or footprint rule, each
building tagged with its list.

For Mozambique: the Ministry of Health's master health facility list (MISAU, SIS-MA,
with each unit's class; it describes end 2017, so a unit built since is not in it) and
INGD's national school network (2022, with each school's classrooms). A listed point is
placed on the footprint that contains it, else on the largest footprint within
`official_match_m` (the lists' points are rounded to about 10 m and often sit beside the
building); other buildings the tag rules call the same kind of facility within that
distance are parts of the same one (a school's classroom blocks), counted once. A point
with no footprint that near stays on the map and out of the load. The user's manual
edits still win.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely

from gisele.core.geometry import WGS84, project
from gisele.core.params import param
from gisele.core.types import Artefact, FeatureSet

PARAMS = {
    "official_match_m": param(
        100.0,
        "m",
        "an official list's facility goes on the footprint that contains its point, else "
        "on the largest footprint within this distance",
    ),
}


@dataclass(frozen=True)
class OfficialList:
    """One official list as the twin reads it."""

    kind: str  # the twin's public subtype: "school" or "health"
    rule: str  # the class rule it sets: "official:ingd"
    title: str  # how the page names it
    vintage: str  # the year it describes
    artefact: Artefact[FeatureSet]

    @property
    def source(self) -> str:
        return ", ".join(self.artefact.sources) or self.title


@dataclass
class Placed:
    """Where the lists put their facilities on this site."""

    # per building: the facility it holds, or is part of
    facility_id: np.ndarray
    source: np.ndarray
    name: np.ndarray
    facility_class: np.ndarray  # the health unit's class or the school's level
    classrooms: np.ndarray  # the school's classrooms, NaN otherwise
    part: np.ndarray  # a part of a facility counted on another building
    rule: np.ndarray  # the class rule for placed buildings and parts, "" otherwise
    kind: np.ndarray  # the public subtype for placed buildings and parts
    points: list[dict[str, Any]] = field(default_factory=list)  # every listed point near


def place(
    lists: list[OfficialList],
    buildings: FeatureSet,
    klass: np.ndarray,
    subtype: np.ndarray,
    area: np.ndarray,
    size_class: np.ndarray,
    aoi_poly: Any,
    crs: str,
    match_m: float,
) -> Placed:
    """Each listed facility near the site on a footprint, the rest listed unplaced."""
    n = len(buildings)
    out = Placed(
        facility_id=np.full(n, None, dtype=object),
        source=np.full(n, None, dtype=object),
        name=np.full(n, None, dtype=object),
        facility_class=np.full(n, None, dtype=object),
        classrooms=np.full(n, np.nan),
        part=np.zeros(n, dtype=bool),
        rule=np.full(n, "", dtype=object),
        kind=np.full(n, None, dtype=object),
    )
    geoms = buildings.geometry if n else np.empty(0, dtype=object)
    tree = shapely.STRtree(geoms) if n else None
    cent_m = project(shapely.centroid(geoms), WGS84, crs) if n else np.empty(0, dtype=object)
    aoi_m = project(aoi_poly, WGS84, crs)
    near_site = aoi_m.buffer(match_m)
    taken = np.zeros(n, dtype=bool)
    for lst in lists:
        fs = lst.artefact.payload
        if not lst.artefact.available or not len(fs):
            continue
        pts_m = project(fs.geometry, WGS84, crs)
        near = shapely.intersects(near_site, pts_m)
        cols = fs.columns
        for i in np.flatnonzero(near):
            fid = str(cols["id"][i])
            name = str(cols["name"][i]) if "name" in cols else None
            fclass = (
                str(cols["classification"][i])
                if "classification" in cols
                else str(cols["level"][i])
                if "level" in cols
                else None
            )
            rooms = (
                float(cols["classrooms"][i])
                if "classrooms" in cols and float(cols["classrooms"][i]) > 0
                else np.nan
            )
            k = _footprint(
                tree,
                geoms,
                cent_m,
                pts_m[i],
                fs.geometry[i],
                taken,
                area,
                klass,
                subtype,
                size_class,
                lst.kind,
                match_m,
            )
            point = {
                "id": fid,
                "name": name,
                "category": lst.kind,
                "class": fclass,
                "classrooms": None if np.isnan(rooms) else int(rooms),
                "source": lst.source,
                "list": lst.title,
                "vintage": lst.vintage,
                "within_site": bool(shapely.intersects(aoi_m, pts_m[i])),
                "placed_on": None if k is None else str(buildings.column("id")[k]),
                "geometry": fs.geometry[i],
            }
            out.points.append(point)
            if k is None:
                continue
            taken[k] = True
            out.facility_id[k], out.source[k], out.name[k] = fid, lst.source, name
            out.facility_class[k], out.classrooms[k] = fclass, rooms
            out.rule[k], out.kind[k] = lst.rule, lst.kind
            # the same kind of facility the tag rules found beside it: its other buildings
            d = shapely.distance(cent_m, pts_m[i])
            parts = (d <= match_m) & ~taken & (klass == "public") & (subtype == lst.kind)
            for j in np.flatnonzero(parts):
                taken[j] = True
                out.facility_id[j], out.source[j], out.name[j] = fid, lst.source, name
                out.part[j], out.rule[j], out.kind[j] = True, f"{lst.rule}:part", lst.kind
    return out


def _footprint(
    tree: Any,
    geoms: np.ndarray,
    cent_m: np.ndarray,
    point_m: Any,
    point: Any,
    taken: np.ndarray,
    area: np.ndarray,
    klass: np.ndarray,
    subtype: np.ndarray,
    size_class: np.ndarray,
    kind: str,
    match_m: float,
) -> int | None:
    """The building a listed point goes on: the free footprint that contains it, else
    within the distance a free footprint the tag rules already call this kind of
    facility, else the largest free footprint that is not tiny."""
    if tree is None:
        return None
    inside = [int(k) for k in tree.query(point, predicate="within") if not taken[k]]
    if inside:
        return max(inside, key=lambda k: area[k])
    d = shapely.distance(cent_m, point_m)
    cand = np.flatnonzero((d <= match_m) & ~taken)
    if not len(cand):
        return None
    same = cand[(klass[cand] == "public") & (subtype[cand] == kind)]
    if len(same):
        return int(same[np.argmin(d[same])])
    sized = cand[size_class[cand] != "tiny"]
    pick = sized if len(sized) else cand
    return int(pick[np.argmax(area[pick])])
