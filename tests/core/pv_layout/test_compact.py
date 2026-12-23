import pytest
from shapely.geometry import Polygon, box, mapping
from shapely.ops import unary_union

from gisele.core.pv_layout import (
    CompactSpec,
    MiniGridSpec,
)
from gisele.core.pv_layout.compact import corner_angles
from gisele.core.pv_layout.projection import LocalProjection
from tests.core.pv_layout.helpers import metric_features
from tests.core.pv_layout.test_minigrid import mini_plan


def test_fence_tracks_installed_block_and_density_excludes_access_and_reserve():
    r = mini_plan(box(0, 0, 80, 70), compact=CompactSpec(expansion_reserve_tables=2))
    fence = metric_features(r, "enclosure")[0]
    assets = metric_features(r, "pv_table") + metric_features(r, "power_house")
    expected = box(*unary_union(assets).bounds).buffer(3, join_style="mitre")
    assert fence.symmetric_difference(expected).area < 1e-4
    assert r.area_used_m2 == pytest.approx(fence.area, abs=1e-4)
    assert r.area_used_m2 < 500
    assert r.density["fenced_w_m2"] == pytest.approx(22000 / fence.area, abs=1e-5)
    reserve = metric_features(r, "expansion_reserve")[0]
    assert reserve.distance(fence) >= 1 - 1e-5
    assert r.areas_m2["expansion_reserve"] > 0
    without = mini_plan(box(0, 0, 80, 70))
    assert without.area_used_m2 == pytest.approx(r.area_used_m2)
    assert not metric_features(without, "expansion_reserve")


def test_six_tables_form_one_aligned_block_with_straight_external_access():
    r = mini_plan(box(0, 0, 70, 70), target=119.3, battery_usable_kwh=205)
    assert r.fitted_kwp == 132
    assert r.row_bearing_deg == 90 and r.best_azimuth_deg == 0
    tables = metric_features(r, "pv_table")
    assert len(tables) == 6
    assert r.design["block_rows"] * r.design["block_columns"] == 6
    assert all(t.symmetric_difference(box(*t.bounds)).area < 1e-4 for t in tables)
    centers = [t.centroid for t in tables]
    assert len({round(p.x, 4) for p in centers}) == r.design["block_columns"]
    assert len({round(p.y, 4) for p in centers}) == r.design["block_rows"]
    fence = metric_features(r, "enclosure")[0]
    line = metric_features(r, "access_centerline")[0]
    assert len(line.coords) == 2
    assert line.intersection(fence.buffer(-1e-5)).length < 1e-5
    assert metric_features(r, "access_track")[0].intersection(fence).area < 1e-4
    trench = metric_features(r, "dc_trench")[0]
    cables = metric_features(r, "dc_cable")
    assert r.search["dc_trench_length_m"] == pytest.approx(trench.length, abs=1e-4)
    assert trench.length == pytest.approx(unary_union(cables).length, abs=1e-4)
    assert trench.length < sum(c.length for c in cables)
    assert trench.intersection(unary_union(tables).buffer(-1e-5)).length < 1e-5
    walkways = unary_union(metric_features(r, "block_walkways"))
    assert walkways.buffer(1e-5).covers(trench)


def test_stepped_fence_improves_fit_with_at_most_eight_right_angle_vertices():
    polygon = Polygon([(0, 0), (62, 0), (62, 32), (32, 32), (32, 66), (0, 66)])
    r = mini_plan(
        polygon, target=176, compact=CompactSpec(placement_samples=8, positions_per_template=8)
    )
    assert r.fitted_kwp == 176
    assert r.search["adaptive_triggered"]
    assert r.search["rectangular_table_capacity"] < 8
    assert r.design["enclosure_shape"] == "stepped"
    enclosure = metric_features(r, "enclosure")[0]
    assert len(enclosure.exterior.coords) <= 9 and not enclosure.interiors
    assert enclosure.area < enclosure.convex_hull.area
    assert all(abs(angle - 90) < 1e-3 for angle in corner_angles(enclosure))
    assert metric_features(r, "usable_land")[0].buffer(1e-5).covers(enclosure)
    for asset in metric_features(r, "pv_table") + metric_features(r, "power_house"):
        assert asset.distance(enclosure.boundary) >= 3 - 1e-5


def test_expansion_default_off_and_invalid_compact_rules():
    assert CompactSpec().expansion_reserve_tables == 0
    for kwargs in (
        {"fence_margin_m": -1},
        {"adaptive_waste_fraction": 1},
        {"minimum_corner_angle_deg": 59},
        {"expansion_reserve_tables": True},
    ):
        with pytest.raises(ValueError, match="must"):
            CompactSpec(**kwargs)


def test_walkway_floor_is_in_reported_pitch():
    from gisele.core.pv_layout import SpacingRules

    r = mini_plan(
        box(0, 0, 70, 70),
        target=40,
        spacing=SpacingRules(
            tilt_deg=0, min_row_gap_m=0, max_shading_profile_angle_deg=None, track_width_m=3
        ),
    )
    assert r.fits_target
    assert r.spacing["row_gap_m"] == 1
    assert r.spacing["row_pitch_m"] == pytest.approx(r.spacing["table_ground_depth_m"] + 1)


def test_utility_fence_road_and_drainage_avoid_enclosed_rock():
    p = LocalProjection(38.7, -13.7)
    r = mini_plan(
        box(0, 0, 100, 90),
        target=60,
        profile="utility",
        non_buildable=[mapping(p.unproject(box(40, 30, 56, 48)))],
        compact=CompactSpec(placement_samples=8, positions_per_template=8),
    )
    assert r.fits_target
    blocked = unary_union(
        metric_features(r, "non_buildable") + metric_features(r, "non_buildable_setback")
    )
    fence = metric_features(r, "enclosure")[0]
    assert fence.boundary.intersection(blocked.buffer(-1e-4)).length < 1e-4
    for role in ("pv_table", "power_house", "perimeter_road", "drainage_reservation"):
        assert unary_union(metric_features(r, role)).intersection(blocked).area < 1e-4
    trench = unary_union(metric_features(r, "dc_trench"))
    for corridor, crossing in (
        ("perimeter_road", "dc_road_crossing"),
        ("drainage_reservation", "dc_drainage_crossing"),
    ):
        shared = trench.intersection(unary_union(metric_features(r, corridor)))
        if shared.length > 1e-4:
            assert unary_union(metric_features(r, crossing)).buffer(1e-4).covers(shared)


def test_downhill_drain_is_separate_from_fence_side_trench_and_walkway():
    r = mini_plan(
        box(0, 0, 70, 70),
        mini_grid=MiniGridSpec(slope_pct=3, downhill_bearing_deg=90),
    )
    assert r.fits_target
    trench = unary_union(metric_features(r, "dc_trench"))
    drain = unary_union(metric_features(r, "drainage_reservation"))
    assert trench.distance(drain) >= 0.5 - 1e-4
    assert unary_union(metric_features(r, "block_walkways")).buffer(1e-4).covers(trench)
