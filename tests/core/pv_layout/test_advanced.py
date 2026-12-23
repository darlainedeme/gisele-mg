import math

import numpy as np
import pytest
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box, mapping
from shapely.ops import unary_union

from gisele.core.pv_layout import (
    CompactSpec,
    MiniGridSpec,
    ModuleSpec,
    SearchLimitError,
    SearchOptions,
    SpacingRules,
    TableSpec,
    plan_layout,
    row_spacing,
)
from gisele.core.pv_layout.advanced import (
    array_geometry,
    merge_walkways,
    orthogonal_fence,
    patterns,
)
from gisele.core.pv_layout.compact import _straight_access, access_obstacle_index
from gisele.core.pv_layout.orientation import yield_ratio
from gisele.core.pv_layout.projection import LocalProjection
from tests.core.pv_layout.helpers import metric_features


@pytest.mark.parametrize("blocked", [False, True])
def test_indexed_tree_exclusions_preserve_access_decision_and_geometry(blocked):
    obstacles = [box(20 + x * 4, -12, 22 + x * 4, -8) for x in range(150)]
    if blocked:
        obstacles.append(box(-30, -15, 30, -5))
    forbidden = unary_union(obstacles)
    args = (
        Point(0, 0),
        box(-10, 0, 10, 20),
        LineString([(-20, -20), (20, -20)]),
        forbidden,
        box(-10, 0, 10, 20),
        MiniGridSpec(),
        SpacingRules(),
        np.array([0, -1]),
    )
    original = _straight_access(*args)
    index = access_obstacle_index(forbidden)
    assert unary_union(index.geometries).equals(forbidden)
    indexed = _straight_access(*args, obstacle_index=index)
    if blocked:
        assert original is indexed is None
    else:
        assert all(a.equals_exact(b, 1e-10) for a, b in zip(original, indexed, strict=True))


def test_large_holed_mask_is_indexed_without_changing_occupied_area():
    forest = box(-100, -100, 100, 100).difference(box(-30, -30, 30, 30))
    index = access_obstacle_index(forest)
    assert len(index.geometries) > 1
    assert unary_union(index.geometries).equals(forest)
    assert sum(g.area for g in index.geometries) == pytest.approx(forest.area)


def test_walkway_union_recovers_invalid_rotated_ring_without_area_inflation():
    crossing = Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])
    combined = merge_walkways(crossing, box(1, -1, 3, 0))
    assert combined.is_valid
    assert combined.area == pytest.approx(4)


@pytest.mark.parametrize("angle", [10, 30])
def test_three_orientations_only_rotate_when_adjusted_fence_ratio_wins(angle):
    p = LocalProjection(38.7, -13.7)
    plot = rotate(box(0, 0, 75, 75), angle, origin=(0, 0))
    road = rotate(LineString([(-10, -5), (90, -5)]), angle, origin=(0, 0))
    r = plan_layout(
        mapping(p.unproject(plot)),
        119.3,
        -13.7,
        road=mapping(p.unproject(road)),
        battery_usable_kwh=205,
        compact=CompactSpec(placement_samples=8, positions_per_template=8),
    )
    assert r.fits_target
    # The request and result use slightly different local tangent origins.
    assert r.design["fence_axis_rotation_deg"] == pytest.approx(0, abs=1e-3)
    enclosure = rotate(
        metric_features(r, "enclosure")[0], -r.design["fence_axis_rotation_deg"], origin=(0, 0)
    )
    coords = np.asarray(enclosure.exterior.coords)
    edges = np.diff(coords, axis=0)
    assert np.max(np.min(abs(edges), axis=1)) < 1e-4
    deviation = (r.best_azimuth_deg + 180) % 360 - 180
    assert abs(deviation) <= 15 + 1e-6
    assert {c["mode"] for c in r.design["orientation_candidates"]} == {
        "north",
        "road_north",
        "road_rotated",
    }
    rotated = next(c for c in r.design["orientation_candidates"] if c["mode"] == "road_rotated")
    assert rotated["fence_angle_deg"] == pytest.approx(angle, abs=1e-3)
    assert rotated["row_angle_deg"] == pytest.approx(min(angle, 15), abs=1e-3)
    assert r.design["estimated_azimuth_yield_loss_pct"] >= 0
    feasible = [c for c in r.design["orientation_candidates"] if c["fitted_kwp"] >= 119.3]
    assert r.design["yield_adjusted_kwp_per_fence_m"] == max(
        c["effective_kwp_per_fence_m"] for c in feasible
    )
    tables = unary_union(metric_features(r, "pv_table"))
    assert tables.buffer(1e-4).covers(unary_union(metric_features(r, "pv_module")))
    trench = unary_union(metric_features(r, "dc_trench"))
    assert trench.intersection(tables.buffer(-1e-4)).length < 1e-5
    assert metric_features(r, "access_centerline")[0].coords.__len__() == 2


def test_yield_reference_symmetry_and_small_azimuth_penalty():
    assert yield_ratio(-15, 15, 0) == pytest.approx(1)
    assert yield_ratio(-15, 15, 15) == pytest.approx(yield_ratio(-15, 15, 345))
    assert 0.98 < yield_ratio(-15, 15, 15) < 1
    assert math.isfinite(yield_ratio(15, 15, 195))


def test_stepped_fence_has_right_angles_and_two_block_patterns_exist():
    tables = [box(0, 0, 24, 4), box(0, 9, 24, 13), box(0, 18, 12, 22)]
    house = box(0, -7, 5, -2)
    fence = orthogonal_fence(tables, house, 3, True)
    assert fence is not None
    assert 6 <= len(fence.exterior.coords) - 1 <= 8
    assert fence.covers(unary_union([*tables, house]))
    assert fence.area < box(*fence.bounds).area
    assert any(mode == "two_blocks" for _, mode, _ in patterns(6, 2, True))


def test_adjacent_blocks_have_a_maintenance_aisle_and_whole_table_spacing():
    module = TableSpec().envelope_module(ModuleSpec(), 0.02)
    row = row_spacing(-15, module, SpacingRules())
    tables, _, _ = array_geometry(
        (2, 2, 1, 1), module, row, MiniGridSpec(), 0.4, 0, 2, "two_blocks"
    )
    left, right = unary_union(tables[:4]), unary_union(tables[4:])
    assert left.distance(right) == pytest.approx(1)
    assert right.bounds[1] - left.bounds[1] == pytest.approx(row.row_pitch_m)
    assert sum(t.area for t in tables) == pytest.approx(unary_union(tables).area)


def test_search_limit_is_applied_before_materializing_a_large_grid():
    from tests.core.pv_layout.test_minigrid import mini_plan

    with pytest.raises(SearchLimitError, match="max_cells_per_grid"):
        mini_plan(box(0, 0, 100, 100), search=SearchOptions(max_cells_per_grid=1))
