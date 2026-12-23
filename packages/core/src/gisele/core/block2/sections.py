"""Survey sections: the settlement split by its roads and water.

The AOI is cut by the road network and water lines into faces. Small faces
merge into their neighbour sharing the longest boundary until the count reaches
the target, which scales with the number of buildings (six to ten in a typical
field study, eight typical). When roads do not split the area enough, the
largest sections are split by k-means on building centroids with Voronoi
boundaries. Sections always cover the AOI exactly and every building gets one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.params import param

PARAMS = {
    "buildings_per_section": param(
        70, "buildings", "about 70 buildings per section, eight for a village of 560"
    ),
    "max_sections": param(8, "sections", "six to ten, eight typical of a field study"),
    "min_face_area_m2": param(
        2_000.0, "m2", "slivers below this merge into a neighbour whatever their buildings"
    ),
}


def target_sections(n_buildings: int, p: Mapping[str, Any] | None = None) -> int:
    v = p or {k: x.value for k, x in PARAMS.items()}
    per = int(v["buildings_per_section"])
    cap = int(v["max_sections"])
    return int(max(1, min(cap, round(n_buildings / per))))


def _faces(aoi_m: BaseGeometry, lines_m: np.ndarray) -> list[BaseGeometry]:
    if len(lines_m) == 0:
        return list(shapely.get_parts(aoi_m))
    cut = shapely.union_all(shapely.intersection(lines_m, aoi_m.buffer(1.0)))
    edges = shapely.union_all([aoi_m.boundary, cut])
    faces = [
        f for f in shapely.get_parts(shapely.polygonize(shapely.get_parts(edges))) if not f.is_empty
    ]
    # keep faces inside the AOI (polygonize also closes loops outside it)
    faces = [f for f in faces if aoi_m.contains(f.representative_point())]
    covered = shapely.union_all(faces) if faces else shapely.Polygon()
    rest = shapely.difference(aoi_m, covered)
    for part in shapely.get_parts(rest):
        if part.area > 1e-6:
            faces.append(part)
    return faces


def _merge(
    faces: list[BaseGeometry], counts: list[int], target: int, min_area: float
) -> list[BaseGeometry]:
    """Merge small faces into the neighbour sharing the longest boundary.

    Slivers (under `min_area`) go first, then the faces with the fewest
    buildings, until there are at most `target`. The faces are a planar
    partition, so the boundary two merged faces share with a third is the sum of
    what each shared with it, and areas add up: the adjacency is computed once
    (an STRtree finds the touching pairs) and updated on each merge, instead of
    intersecting every boundary again. Ties go to the face earlier in the list,
    as before. The merged geometries are built once, at the end.
    """
    n = len(faces)
    if n == 0:
        return []
    area = [float(f.area) for f in faces]
    cnt = [int(c) for c in counts]
    members: dict[int, list[int]] = {i: [i] for i in range(n)}
    shared: dict[int, dict[int, float]] = {i: {} for i in range(n)}
    tree = shapely.STRtree(faces)
    left, right = tree.query(np.asarray(faces, dtype=object), predicate="intersects")
    keep = left < right
    left, right = left[keep], right[keep]
    if len(left):
        bounds = np.asarray([f.boundary for f in faces], dtype=object)
        lengths = shapely.length(shapely.intersection(bounds[left], bounds[right]))
        for a, b_, length in zip(left.tolist(), right.tolist(), lengths.tolist(), strict=True):
            if length > 0:
                shared[a][b_] = length
                shared[b_][a] = length
    alive = list(range(n))  # surviving faces, in their original order

    def neighbour(i: int) -> int | None:
        best, best_len = None, 0.0
        for j in alive:  # list order breaks ties, as the pairwise search did
            length = shared[i].get(j, 0.0)
            if j != i and length > best_len:
                best, best_len = j, length
        return best

    while True:
        slivers = [i for i in alive if area[i] < min_area]
        if len(alive) <= target and not slivers:
            break
        order = slivers or sorted(alive, key=lambda i: (cnt[i], area[i]))
        merged = False
        for i in order:
            j = neighbour(i)
            if j is None:
                continue
            area[j] += area[i]
            cnt[j] += cnt[i]
            members[j].extend(members.pop(i))
            for k, length in shared.pop(i).items():
                if k == j:
                    continue
                shared[j][k] = shared[j].get(k, 0.0) + length
                shared[k][j] = shared[k].get(j, 0.0) + length
                shared[k].pop(i, None)
            shared[j].pop(i, None)
            alive.remove(i)
            merged = True
            break
        if not merged:
            break  # disjoint parts cannot merge further
    return [
        faces[i] if len(members[i]) == 1 else shapely.union_all([faces[m] for m in members[i]])
        for i in alive
    ]


def _split(face: BaseGeometry, pts: np.ndarray, k: int) -> list[BaseGeometry]:
    from sklearn.cluster import KMeans

    if k <= 1 or len(pts) < k:
        return [face]
    km = KMeans(n_clusters=k, n_init=4, random_state=0).fit(pts)
    centres = shapely.multipoints(km.cluster_centers_)
    cells = shapely.get_parts(shapely.voronoi_polygons(centres, extend_to=face.envelope.buffer(10)))
    out = [shapely.intersection(c, face) for c in cells]
    return [o for o in out if not o.is_empty and o.area > 0]


def make_sections(
    aoi_m: BaseGeometry,
    lines_m: np.ndarray,
    centroids_m: np.ndarray,
    p: Mapping[str, Any] | None = None,
) -> tuple[list[BaseGeometry], np.ndarray]:
    """Section polygons (metric CRS) and each building's section index; `p` the
    parameters under the user's edits (the defaults when None)."""
    v = p or {k: x.value for k, x in PARAMS.items()}
    n_b = len(centroids_m)
    target = target_sections(n_b, v)
    min_area = float(v["min_face_area_m2"])
    faces = _faces(aoi_m, lines_m)
    xy = (
        np.column_stack([shapely.get_x(centroids_m), shapely.get_y(centroids_m)])
        if n_b
        else np.empty((0, 2))
    )

    def counts_for(polys: list[BaseGeometry]) -> list[int]:
        return [int(shapely.contains_xy(p, xy[:, 0], xy[:, 1]).sum()) if n_b else 0 for p in polys]

    faces = _merge(faces, counts_for(faces), target, min_area)
    # split the fullest sections while there are too few
    while len(faces) < target and n_b:
        counts = counts_for(faces)
        i = int(np.argmax(counts))
        inside = shapely.contains_xy(faces[i], xy[:, 0], xy[:, 1])
        need = min(
            target - len(faces) + 1,
            max(2, counts[i] // max(1, int(v["buildings_per_section"]))),
        )
        parts = _split(faces[i], xy[inside], need)
        if len(parts) <= 1:
            break
        faces = faces[:i] + parts + faces[i + 1 :]
    # stable order: north to south, west to east
    faces.sort(key=lambda f: (-round(f.centroid.y, 1), round(f.centroid.x, 1)))
    section = np.full(n_b, -1, dtype=np.int64)
    for k, f in enumerate(faces):
        if n_b:
            hit = shapely.contains_xy(f, xy[:, 0], xy[:, 1]) & (section < 0)
            section[hit] = k
    if (section < 0).any():  # centroids on a boundary or just outside: nearest section
        tree = shapely.STRtree(faces)
        for j in np.flatnonzero(section < 0):
            section[j] = int(tree.nearest(shapely.Point(xy[j])))
    return faces, section
