import math

import pytest
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import unary_union

from gisele.core.pv_layout import HouseSizing, InputError, MiniGridSpec, TableSpec, plan_layout
from gisele.core.pv_layout.projection import LocalProjection
from tests.core.pv_layout.helpers import metric_features

SHAPES = {
    "simple": box(0, 0, 60, 45),
    "irregular": Polygon([(0, 0), (70, 2), (65, 35), (43, 30), (36, 55), (0, 43)]),
    "narrow": box(0, 0, 12, 100),
    "holed": Polygon(
        [(0, 0), (70, 0), (70, 60), (0, 60)], holes=[[(25, 20), (45, 20), (45, 40), (25, 40)]]
    ),
}


def mini_plan(polygon, target=20, **kwargs):
    p = LocalProjection(38.7, -13.7)
    x0, y0, x1, _ = polygon.bounds
    road = LineString([(x0 - 10, y0 - 5), (x1 + 10, y0 - 5)])
    return plan_layout(
        mapping(p.unproject(polygon)),
        target,
        kwargs.pop("latitude", -13.7),
        road=mapping(p.unproject(road)),
        **kwargs,
    )


@pytest.fixture(scope="module")
def modern_results():
    return {
        name: mini_plan(polygon, battery_usable_kwh=40, mini_grid=MiniGridSpec(slope_pct=0))
        for name, polygon in SHAPES.items()
    }


@pytest.mark.parametrize("name", ["simple", "irregular", "holed"])
def test_practical_enclosure_tables_and_internal_assets(modern_results, name):
    r = modern_results[name]
    assert r.fits_target, r.reasons
    assert r.fitted_kwp == 22 and r.module_count == 40
    enclosure = metric_features(r, "enclosure")[0]
    usable = metric_features(r, "usable_land")[0]
    assert usable.buffer(1e-5).covers(enclosure)
    assert len(enclosure.exterior.coords) == 5 and not enclosure.interiors
    assert enclosure.symmetric_difference(enclosure.minimum_rotated_rectangle).area < 1e-5
    house = metric_features(r, "power_house")[0]
    equipment = metric_features(r, "battery") + metric_features(r, "inverter")
    assert equipment and all(house.buffer(1e-5).covers(g) for g in equipment)
    assert sum(g.area for g in equipment) == pytest.approx(unary_union(equipment).area)
    assert enclosure.buffer(-2 + 1e-5).covers(house)
    tables = metric_features(r, "pv_table")
    assert len(tables) == 1
    assert all(enclosure.buffer(-2 + 1e-5).covers(g) for g in tables)
    assert sum(g.area for g in tables) == pytest.approx(unary_union(tables).area)
    assert not metric_features(r, "perimeter_road")
    assert not metric_features(r, "drainage_reservation")
    gate = metric_features(r, "gate")[0]
    fence = metric_features(r, "fence")[0]
    assert gate.length == pytest.approx(4, abs=1e-5)
    assert fence.intersection(gate).length < 1e-5
    assert unary_union([fence, gate]).hausdorff_distance(enclosure.boundary) < 0.001
    track = metric_features(r, "access_track")[0]
    assert track.buffer(1e-5).covers(gate.interpolate(0.5, normalized=True))
    assert track.intersection(house).area < 1e-5
    assert track.intersection(unary_union(tables)).area < 1e-5
    assert r.areas_m2["area_given_up"] + r.areas_m2["enclosure"] == pytest.approx(
        r.areas_m2["plot"]
    )
    assert r.density["used_w_m2"] == pytest.approx(22000 / r.area_used_m2)
    assert all(shape(f["geometry"]).is_valid for f in r.geojson["features"])


def test_cables_reach_every_table_and_respect_obstacles(modern_results):
    for r in modern_results.values():
        if not r.module_count:
            continue
        cables = metric_features(r, "dc_cable")
        tables = metric_features(r, "pv_table")
        house = metric_features(r, "power_house")[0]
        enclosure = metric_features(r, "enclosure")[0]
        assert len(cables) == len(tables)
        for cable, table in zip(cables, tables, strict=False):
            assert Point(cable.coords[0]).distance(house) < 1e-5
            assert Point(cable.coords[-1]).distance(table) < 1e-5
            assert enclosure.buffer(1e-5).covers(cable)
            assert cable.intersection(unary_union(tables).buffer(-1e-5)).length < 1e-4
        assert sum(c.length for c in cables) == pytest.approx(
            r.search["dc_circuit_length_m"], abs=1e-5
        )
        assert unary_union(cables).length == pytest.approx(r.search["dc_trench_length_m"], abs=1e-4)
        assert r.search["gate_to_house_m"] <= 15 + 1e-5


def test_house_is_square_to_fence_and_faces_gate_even_with_a_load_point():
    p = LocalProjection(38.7, -13.7)
    r = mini_plan(SHAPES["simple"], load_side=mapping(p.unproject(Point(120, -80))))
    house = metric_features(r, "power_house")[0]
    gate = metric_features(r, "gate")[0].centroid
    bearing = math.degrees(math.atan2(gate.x - house.centroid.x, gate.y - house.centroid.y)) % 360
    feature = next(f for f in r.geojson["features"] if f["properties"]["role"] == "power_house")
    assert feature["properties"]["faces_gate_bearing_deg"] == pytest.approx(bearing, abs=1e-4)
    assert min(abs(bearing - a) for a in (0, 90, 180, 270, 360)) < 1e-4
    assert house.symmetric_difference(box(*house.bounds)).area < 1e-4
    assert house.distance(gate) == pytest.approx(3, abs=1e-4)


def test_narrow_plot_adapts_to_whole_two_by_five_tables(modern_results):
    r = modern_results["narrow"]
    assert r.fits_target and r.fitted_kwp == 22
    assert len(metric_features(r, "pv_table")) == 4
    assert r.design["table_format"] == "2 x 5 portrait"
    assert [a["attempted"] for a in r.design["table_adaptation"]] == ["2 x 20", "2 x 10"]


def test_slope_reserves_one_downstream_strip_and_unknown_slope_is_flagged():
    r = mini_plan(box(0, 0, 80, 60), mini_grid=MiniGridSpec(slope_pct=3, downhill_bearing_deg=180))
    drain = metric_features(r, "drainage_reservation")[0]
    enclosure = metric_features(r, "enclosure")[0]
    assert 0 < drain.area < enclosure.length * 2
    assert all(drain.intersection(t).area < 1e-5 for t in metric_features(r, "pv_table"))
    with pytest.raises(InputError, match="downhill"):
        mini_plan(SHAPES["simple"], mini_grid=MiniGridSpec(slope_pct=3))
    unknown = mini_plan(SHAPES["simple"])
    assert any("Slope is unknown" in w for w in unknown.warnings)


def test_battery_input_changes_house_size_not_field_equipment():
    sizing = HouseSizing()
    small, *_ = sizing.size(119.3, 0)
    large, nbattery, ninverter = sizing.size(119.3, 205)
    assert nbattery == 9 and ninverter == 6
    assert large.width_m * large.length_m > small.width_m * small.length_m
    r = mini_plan(box(0, 0, 80, 60), battery_usable_kwh=205)
    assert r.design["battery_usable_kwh"] == 205
    assert r.areas_m2["battery_footprint"] > 0
    assert not metric_features(r, "battery_reservation")


def test_custom_tables_and_target_rounding_are_indivisible():
    r = mini_plan(SHAPES["simple"], target=10, table=TableSpec(2, 10), battery_usable_kwh=0)
    assert r.fitted_kwp == 11 and r.module_count == 20
    assert len(metric_features(r, "pv_module")) == 20
    assert all(
        f["properties"]["module_count"] == 20
        for f in r.geojson["features"]
        if f["properties"]["role"] == "pv_table"
    )


def test_small_fragments_do_not_turn_into_partial_tables():
    r = mini_plan(box(0, 0, 18, 18), target=20, battery_usable_kwh=0)
    assert r.module_count == 20 and r.fitted_kwp == 11
    assert len(metric_features(r, "pv_table")) == 1
    assert r.design["table_format"] == "2 x 10 portrait"
    assert r.status == "partial" and r.reasons


def test_latitude_minimum_and_explicit_utility_selection():
    r = mini_plan(SHAPES["simple"], latitude=-3)
    assert r.spacing["tilt_deg"] == 10
    with pytest.raises(InputError, match="below 1000"):
        mini_plan(SHAPES["simple"], target=1000)
    r = mini_plan(box(0, 0, 100, 100), profile="utility", battery_usable_kwh=40)
    assert r.design["profile"] == "utility"
    assert r.areas_m2["perimeter_road"] > 0 and r.areas_m2["drainage_reservation"] > 0


@pytest.mark.parametrize("kwargs", [{"columns": 0}, {"portrait_rows": True}, {"table_gap_m": -1}])
def test_invalid_table_inputs(kwargs):
    with pytest.raises(InputError):
        TableSpec(**kwargs)
