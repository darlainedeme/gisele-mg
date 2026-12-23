import math

import pytest
from shapely.geometry import Polygon, box, shape
from shapely.ops import unary_union

from gisele.core.pv_layout import (
    EquipmentSpec,
    InputError,
    ModuleSpec,
    PowerHouseSpec,
    SiteAllowances,
    SpacingRules,
    row_spacing,
)
from tests.core.pv_layout.helpers import metric_features


@pytest.mark.parametrize("latitude", [-10, -15, -20])
def test_southern_window_and_profile_rule_are_more_conservative_than_noon(latitude):
    new = row_spacing(latitude, ModuleSpec(), SpacingRules())
    old = row_spacing(latitude, ModuleSpec(), SpacingRules.legacy())
    assert new.design_solar_elevation_deg < new.winter_noon_elevation_deg
    assert new.row_pitch_m > old.row_pitch_m
    assert new.resulting_profile_angle_deg <= 20 + 1e-8
    assert new.nominal_collector_gcr == pytest.approx(2.278 / new.row_pitch_m)
    assert new.nominal_horizontal_gcr == pytest.approx(
        new.nominal_collector_gcr * math.cos(math.radians(-latitude))
    )
    # Independent sun vector, sampled across 09:00 to 15:00 and every row orientation.
    phi, delta = math.radians(latitude), math.radians(23.44)
    for hour in range(9, 16):
        h = math.radians(15 * (hour - 12))
        east = -math.cos(delta) * math.sin(h)
        north = math.cos(phi) * math.sin(delta) - math.sin(phi) * math.cos(delta) * math.cos(h)
        up = math.sin(phi) * math.sin(delta) + math.cos(phi) * math.cos(delta) * math.cos(h)
        for bearing in range(0, 360, 15):
            transverse = abs(
                east * math.sin(math.radians(bearing)) + north * math.cos(math.radians(bearing))
            )
            assert new.row_gap_m + 1e-8 >= new.module_height_m * transverse / up


@pytest.mark.parametrize(
    "plot",
    [
        box(0, 0, 60, 45),
        Polygon([(0, 0), (70, 2), (65, 35), (43, 30), (36, 55), (0, 43)]),
        Polygon(
            [(0, 0), (70, 0), (70, 60), (0, 60)], holes=[[(25, 20), (45, 20), (45, 40), (25, 40)]]
        ),
    ],
    ids=["simple", "irregular", "holed"],
)
def test_complete_developed_site_geometry(run_layout, plot):
    result = run_layout(
        plot,
        target=120,
        site_allowances=SiteAllowances(),
        power_house=PowerHouseSpec(),
        spacing=SpacingRules(),
    )
    assert result.module_count > 0, result.reasons
    modules = metric_features(result, "pv_module")
    used = metric_features(result, "used_area")[0]
    site = metric_features(result, "plot")[0]
    forbidden_roles = [
        "perimeter_road",
        "drainage_reservation",
        "block_walkways",
        "inverter_reservation",
        "battery_reservation",
        "power_house_reservation",
    ]
    reservations = [g for role in forbidden_roles for g in metric_features(result, role)]
    for module in modules:
        assert unary_union(reservations).intersection(module).area < 1e-5
    for g in reservations + modules:
        assert used.buffer(1e-5).covers(g)
        assert site.buffer(1e-5).covers(g)
    assert result.areas_m2["power_house_footprint"] == pytest.approx(60)
    assert result.areas_m2["battery_footprint"] == pytest.approx(6.058 * 2.438)
    assert result.areas_m2["inverter_footprint"] == pytest.approx(2.562 * 0.956)
    assert result.areas_m2["used"] > result.areas_m2["legacy_used"]
    assert result.density["used_w_m2"] == pytest.approx(
        1000 * result.fitted_kwp / used.area, rel=1e-7
    )
    assert result.density["plot_w_m2"] <= result.density["used_w_m2"]
    assert result.density["developed_collector_gcr"] > result.density["developed_horizontal_gcr"]
    areas = result.areas_m2
    assert areas["plot"] == pytest.approx(
        areas["edge_setback_loss"]
        + areas["exclusion_setback_loss"]
        + areas["infrastructure_reservation"]
        + areas["pv_available"],
        abs=1e-6,
    )
    assert all(shape(f["geometry"]).is_valid for f in result.geojson["features"])
    assert sum(
        f["properties"]["power_kwp"]
        for f in result.geojson["features"]
        if f["properties"]["role"] == "pv_row"
    ) == pytest.approx(result.fitted_kwp)


def test_narrow_polygon_fails_instead_of_squeezing_out_site_allowances(run_layout):
    result = run_layout(box(0, 0, 12, 100), site_allowances=SiteAllowances())
    assert result.module_count == 0
    assert result.reasons[0]["code"] == "SITE_ALLOWANCES_EXHAUST_PLOT"
    assert result.density["used_w_m2"] is None
    assert result.density["plot_w_m2"] == 0


def test_perimeter_road_cannot_be_clipped_through_exclusion(run_layout):
    result = run_layout(
        box(0, 0, 80, 80), exclusions=[box(-2, 25, 12, 35)], site_allowances=SiteAllowances()
    )
    assert result.reasons[0]["code"] == "PERIMETER_ROAD_BLOCKED"


def test_equipment_reservation_changes_capacity_and_never_overlaps_track(run_layout):
    plot = box(0, 0, 70, 60)
    spec = SiteAllowances()
    result = run_layout(
        plot,
        target=10_000,
        site_allowances=spec,
        power_house=PowerHouseSpec(),
        spacing=SpacingRules(),
    )
    no_equipment = SiteAllowances(
        battery=EquipmentSpec(6.058, 2.438, 3.048, 0), inverter=EquipmentSpec(2.562, 0.956, 1, 0)
    )
    without = run_layout(
        plot,
        target=10_000,
        site_allowances=no_equipment,
        power_house=PowerHouseSpec(),
        spacing=SpacingRules(),
    )
    assert without.searched_capacity_modules >= result.searched_capacity_modules
    track = metric_features(result, "access_track")[0]
    for role in ("battery_reservation", "inverter_reservation"):
        assert metric_features(result, role)[0].intersection(track).area < 1e-5


@pytest.mark.parametrize("kwargs", [{"drainage_width_m": -1}, {"block_span_m": 0}, {"enabled": 1}])
def test_site_allowance_validation(kwargs):
    with pytest.raises(InputError):
        SiteAllowances(**kwargs)


def test_all_new_inputs_have_provenance(run_layout):
    result = run_layout(box(0, 0, 60, 60), site_allowances=SiteAllowances())
    parameters = result.provenance["parameters"]
    for key in (
        "site.fence_setback_m",
        "site.perimeter_road_width_m",
        "site.drainage_width_m",
        "site.block_walkway_width_m",
        "site.battery.width_m",
        "site.inverter.width_m",
    ):
        assert parameters[key]["source_id"] in result.provenance["sources"]
        assert parameters[key]["unit"] == "m"
    assert parameters["site.block_span_m"]["tag"] == "D"
    assert "placeholder" in parameters["site.block_span_m"]["note"]
