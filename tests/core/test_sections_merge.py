"""The incremental section merge gives the pairwise search's answer."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.block2 import sections


def _reference_merge(
    faces: list[BaseGeometry], counts: list[int], target: int, min_area: float
) -> list[BaseGeometry]:
    """The merge, kept here as the reference."""
    faces = list(faces)
    counts = list(counts)

    def neighbour(i: int) -> int | None:
        best, best_len = None, 0.0
        for j in range(len(faces)):
            if j == i:
                continue
            shared = shapely.intersection(faces[i].boundary, faces[j].boundary).length
            if shared > best_len:
                best, best_len = j, shared
        return best

    while True:
        slivers = [i for i in range(len(faces)) if faces[i].area < min_area]
        if len(faces) <= target and not slivers:
            return faces
        order = slivers or sorted(range(len(faces)), key=lambda i: (counts[i], faces[i].area))
        merged = False
        for i in order:
            j = neighbour(i)
            if j is None:
                continue
            faces[j] = shapely.union(faces[j], faces[i])
            counts[j] += counts[i]
            del faces[i], counts[i]
            merged = True
            break
        if not merged:
            return faces


def _grid_faces(seed: int) -> tuple[list[BaseGeometry], list[int]]:
    rng = np.random.default_rng(seed)
    xs = np.cumsum(rng.uniform(40, 160, 9))
    ys = np.cumsum(rng.uniform(40, 160, 8))
    faces, counts = [], []
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            faces.append(shapely.box(xs[i], ys[j], xs[i + 1], ys[j + 1]))
            counts.append(int(rng.integers(0, 40)))
    return faces, counts


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
@pytest.mark.parametrize("target", [3, 8])
def test_same_partition_as_the_pairwise_search(seed: int, target: int) -> None:
    faces, counts = _grid_faces(seed)
    min_area = 6_000.0
    new = sections._merge(faces, counts, target, min_area)
    ref = _reference_merge(faces, counts, target, min_area)
    assert len(new) == len(ref)

    # the same faces went into the same sections: compare by the set of face centroids
    def members(parts: list[BaseGeometry]) -> set[frozenset[int]]:
        pts = [f.centroid for f in faces]
        return {frozenset(k for k, p in enumerate(pts) if part.contains(p)) for part in parts}

    assert members(new) == members(ref)
    assert sum(p.area for p in new) == pytest.approx(sum(f.area for f in faces))


def test_a_section_touching_the_site_along_a_line_takes_a_sliver() -> None:
    """A section that touches the site's edge along a line clips to a collection, whose boundary
    shapely leaves undefined: block 2 failed when a sliver was left to hand out. The
    sliver goes to the neighbour sharing the longest edge, and the sections cover the site
    exactly."""
    from shapely.geometry import Polygon, box

    from gisele.core.block2.twin import _snap_to_site

    site = box(0, 0, 2, 2)
    # a U whose inner arm overlaps the site and whose outer arm touches its top edge
    hook = Polygon(
        [
            (1, 1),
            (3, 1),
            (3, 3),
            (0.2, 3),
            (0.2, 2),
            (0.5, 2),
            (0.5, 2.5),
            (2.5, 2.5),
            (2.5, 1.5),
            (1, 1.5),
        ]
    )
    left = box(-1, -1, 0.999, 2.5)  # leaves a strip 0.001 wide at x = 0.999 to 1
    low = box(0.999, -1, 3, 1)
    faces = [hook, left, low]
    assert shapely.get_type_id(shapely.intersection(hook, site)) == 7  # the collection
    out = _snap_to_site(faces, site)
    assert len(out) == 3
    covered = shapely.union_all(out)
    assert abs(covered.area - site.area) < 1e-9
    assert shapely.difference(site, covered).area < 1e-12
    # what the clip left (x 0.999 to 1 by y 1 to 2, and x 1 to 2 by y 1.5 to 2, one piece)
    # went to the hook, which shares 1.5 of its edge against the left section's 1
    assert out[0].area == pytest.approx(0.5 + 0.501, abs=1e-9)
    assert out[1].area == pytest.approx(0.999 * 2, abs=1e-9)
    assert out[2].area == pytest.approx(1.001, abs=1e-9)
