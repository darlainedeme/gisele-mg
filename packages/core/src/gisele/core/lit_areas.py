"""Served today read per lit area (show the area-level reading on the map and
keep per-building tags in the download").

A lit building is one block 2 marks lit (its HREA light score at or above block 1's
threshold). Lit buildings whose centroids lie within `lit_area_gap_m` of one another, by
single linkage, form one lit area. Each area takes one reading from its buildings' served
evidence (a line or mini-grid within the drop distance, `gisele.core.block1.served`):

- `evidence`: every lit building in it has served evidence;
- `partly`: some do, and the area gives their count and share;
- `none`: none does.

The map draws the area, not the building, so two neighbours in one area never read
differently. No count moves: the per-building tags stay in block 2's buildings, and the
areas' evidence counts add up to block 1's `served.buildings`. Nothing here is a step of a
run; the run's `/served-areas` route reads block 2's stored buildings.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import shapely

from gisele.core.block1.served import TIERS
from gisele.core.geometry import WGS84, project
from gisele.core.params import Param, param

CODE_VERSION = "lit_areas/1"

PARAMS: dict[str, Param] = {
    "lit_area_gap_m": param(
        100.0,
        "m",
        "placeholder: lit buildings within 100 m of one another read as one lit area on "
        "the map (D), about a village block; no count reads it",
    ),
}
# the outline's simplification, in metres: a drawing, not a measure
SIMPLIFY_M = 5.0


def lit_areas(
    lon: np.ndarray,
    lat: np.ndarray,
    lit: np.ndarray,
    served_by: np.ndarray,
    crs: str,
    gap_m: float | None = None,
) -> list[dict[str, Any]]:
    """The lit areas of a site's buildings, largest first: each with its outline (WGS84),
    its lit buildings, the dark buildings inside its outline, how many lit ones carry served
    evidence, their share, its reading and the strongest evidence tier in it. Building ids
    never leave: an area is numbered."""
    gap = float(PARAMS["lit_area_gap_m"].value if gap_m is None else gap_m)
    lit = np.asarray(lit, dtype=bool)
    if not lit.any():
        return []
    x = np.asarray(lon, dtype=np.float64)[lit]
    y = np.asarray(lat, dtype=np.float64)[lit]
    tier = np.asarray(served_by, dtype=object)[lit]
    pts = project(shapely.points(x, y), WGS84, crs)
    dark = project(
        shapely.points(np.asarray(lon, dtype=np.float64)[~lit], np.asarray(lat)[~lit]),
        WGS84,
        crs,
    )
    # single linkage: two points closer than the gap share a disc of radius gap / 2
    blobs = shapely.get_parts(shapely.union_all(shapely.buffer(pts, gap / 2.0, quad_segs=4)))
    tree = shapely.STRtree(blobs)
    pt_i, blob_i = tree.query(pts, predicate="intersects")
    owner = np.full(len(pts), -1, dtype=np.int64)
    # a point on two touching discs' seam keeps the first: query order is stable
    for p, b in zip(pt_i[::-1], blob_i[::-1], strict=True):
        owner[p] = b
    # the dark buildings inside an area's outline: lit and dark neighbours read as one place
    dark_in = np.zeros(len(blobs), dtype=np.int64)
    if len(dark):
        _d, dark_blob = tree.query(dark, predicate="within")
        np.add.at(dark_in, dark_blob, 1)
    areas = []
    for b in range(len(blobs)):
        members = np.flatnonzero(owner == b)
        if not len(members):
            continue
        has = np.array([t is not None and str(t) != "" for t in tier[members]], dtype=bool)
        n, k = len(members), int(has.sum())
        found = {str(t) for t in tier[members][has]}
        strongest = next((t for t in TIERS if t in found), None)
        outline = project(shapely.simplify(blobs[b], SIMPLIFY_M), crs, WGS84)
        centre = project(shapely.centroid(blobs[b]), crs, WGS84)
        areas.append(
            {
                "geometry": outline,
                "lit_buildings": n,
                "dark_buildings_inside": int(dark_in[b]),
                "with_evidence": k,
                "share": round(k / n, 4),
                "reading": "evidence" if k == n else "partly" if k else "none",
                "strongest": strongest,
                "_order": (-n, round(float(centre.x), 7), round(float(centre.y), 7)),
            }
        )
    areas.sort(key=lambda a: a["_order"])
    for i, a in enumerate(areas, start=1):
        a.pop("_order")
        a["area"] = i
    return areas


def feature_collection(areas: list[dict[str, Any]]) -> dict[str, Any]:
    """The areas as GeoJSON, their numbers and readings as properties."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": shapely.geometry.mapping(a["geometry"]),
                "properties": {k: v for k, v in a.items() if k != "geometry"},
            }
            for a in areas
        ],
    }
