from __future__ import annotations

import json

import numpy as np
import pytest
from shapely.affinity import rotate
from shapely.geometry import LineString, Polygon, box, shape
from shapely.ops import unary_union

from gisele.core.pv_layout import ModuleSpec, SearchOptions, SpacingRules
from gisele.core.pv_layout.geometry import polygons
from tests.core.pv_layout.helpers import metric_features


@pytest.mark.parametrize(
    "plot",
    [
        box(0, 0, 60, 45),
        Polygon([(0, 0), (70, 2), (65, 35), (43, 30), (36, 55), (0, 43)]),
        box(0, 0, 12, 100),
        Polygon(
            [(0, 0), (70, 0), (70, 60), (0, 60)], holes=[[(25, 20), (45, 20), (45, 40), (25, 40)]]
        ),
    ],
    ids=["simple", "irregular", "narrow", "holed"],
)
def test_complete_layout_geometry_and_accounting(run_layout, plot):
    rules = SpacingRules()
    module = ModuleSpec()
    result = run_layout(plot, spacing=rules)
    assert result.fits_target, result.reasons
    assert result.target_kwp <= result.fitted_kwp < result.target_kwp + module.power_kwp
    assert result.module_count == result.required_modules == 37
    assert result.searched_capacity_modules >= result.module_count
    assert not result.search["optimality_proven"]
    assert all(shape(feature["geometry"]).is_valid for feature in result.geojson["features"])
    for feature in result.geojson["features"]:
        for polygon in polygons(shape(feature["geometry"])):
            assert polygon.exterior.is_ccw
            assert all(not ring.is_ccw for ring in polygon.interiors)
    site = metric_features(result, "plot")[0]
    buildable = metric_features(result, "buildable_area")[0]
    available = metric_features(result, "pv_available_area")[0]
    modules = metric_features(result, "pv_module")
    house = metric_features(result, "power_house")[0]
    track = metric_features(result, "access_track")[0]
    centerline = metric_features(result, "access_centerline")[0]
    road = metric_features(result, "road")[0]
    assert centerline.distance(road) < 1e-5
    assert centerline.distance(house) < 1e-5
    assert track.intersection(house).area < 1e-5
    for geometry in [house, *modules]:
        assert buildable.buffer(1e-5).covers(geometry)
        assert geometry.distance(site.boundary) >= rules.edge_setback_m - 1e-5
    for module_geometry in modules:
        assert available.buffer(1e-5).covers(module_geometry)
        assert module_geometry.distance(track) >= rules.track_clearance_m - 1e-5
        assert module_geometry.distance(house) >= 1.0 - 1e-5
    for row in metric_features(result, "pv_row"):
        assert available.buffer(1e-5).covers(row)
    total_module_area = sum(p.area for p in modules)
    assert unary_union(modules).area == pytest.approx(total_module_area, abs=1e-5)
    assert total_module_area == pytest.approx(
        result.module_count * module.width_m * result.spacing["module_ground_depth_m"], rel=1e-7
    )
    for ring in site.interiors:
        hole = Polygon(ring)
        assert unary_union([house, track, *modules]).intersection(hole).area < 1e-5
    a = result.areas_m2
    assert a["plot"] == pytest.approx(
        a["edge_setback_loss"]
        + a["exclusion_setback_loss"]
        + a["infrastructure_reservation"]
        + a["pv_available"],
        abs=1e-5,
    )
    assert 0 < a["occupied_onsite"] <= a["used"] + 1e-5 <= a["plot"] + 1e-5
    assert a["pv_module_footprint"] == pytest.approx(total_module_area, abs=1e-5)
    assert a["used"] == pytest.approx(metric_features(result, "used_area")[0].area, abs=1e-5)
    assert json.loads(json.dumps(result.to_dict(), allow_nan=False))["fits_target"]


def test_exclusions_buffered_for_panels_house_and_entire_track(run_layout):
    rules = SpacingRules(exclusion_setback_m=3, edge_setback_m=4)
    exclusions = [box(20, 15, 35, 32), box(-5, 30, 10, 45)]
    result = run_layout(box(0, 0, 75, 65), target=80, exclusions=exclusions, spacing=rules)
    assert result.fits_target
    obstacles = metric_features(result, "exclusion")
    for role in ("pv_module", "power_house", "access_track"):
        for geom in metric_features(result, role):
            for obstacle in obstacles:
                assert geom.distance(obstacle) >= 3 - 1e-5
    assert result.areas_m2["exclusion_setback_loss"] > 0


def test_rows_have_physical_pitch_and_modules_have_along_row_gaps(run_layout):
    result = run_layout(box(0, 0, 35, 35), target=1_000)
    assert result.status == "partial"
    angle = 90 - result.row_bearing_deg
    rows = [rotate(r, -angle, origin=(0, 0)) for r in metric_features(result, "pv_row")]
    levels = sorted({round(r.bounds[1], 5) for r in rows})
    deltas = np.diff(levels) / result.spacing["row_pitch_m"]
    assert len(deltas) > 2
    assert np.allclose(deltas, np.round(deltas), atol=1e-5)
    assert np.all(deltas >= 1 - 1e-5)
    module_features = [
        f for f in result.geojson["features"] if f["properties"]["role"] == "pv_module"
    ]
    geometries = metric_features(result, "pv_module")
    for i in range(1, len(geometries)):
        if (
            module_features[i]["properties"]["row_index"]
            == module_features[i - 1]["properties"]["row_index"]
        ):
            assert geometries[i].distance(geometries[i - 1]) >= SpacingRules().module_gap_m - 1e-5
    assert (
        sum(
            f["properties"]["module_count"]
            for f in result.geojson["features"]
            if f["properties"]["role"] == "pv_row"
        )
        == result.module_count
    )


def test_large_target_explains_searched_shortfall_and_area_bound(run_layout):
    result = run_layout(box(0, 0, 30, 30), target=5_000)
    codes = {r["code"] for r in result.reasons}
    assert result.status == "partial"
    assert result.fitted_kwp == result.searched_capacity_kwp
    assert "TARGET_EXCEEDS_SEARCHED_CAPACITY" in codes
    assert "MODULE_FOOTPRINT_AREA_BOUND" in codes
    assert result.reasons[0]["missing_modules"] == result.required_modules - result.module_count


def test_setbacks_can_remove_everything(run_layout):
    result = run_layout(box(0, 0, 3, 3))
    assert result.status == "infeasible"
    assert result.module_count == 0
    assert result.reasons[0]["code"] == "NO_BUILDABLE_AREA"
    assert result.best_azimuth_deg is None


def test_exclusion_can_remove_everything(run_layout):
    result = run_layout(box(0, 0, 50, 50), exclusions=[box(-1, -1, 51, 51)])
    assert result.reasons[0]["code"] == "NO_BUILDABLE_AREA"


def test_narrow_site_cannot_fit_house_despite_large_area(run_layout):
    result = run_layout(box(0, 0, 5, 300), target=1)
    assert result.status == "infeasible"
    assert result.areas_m2["plot"] > 1_400
    assert result.reasons[0]["code"] == "POWER_HOUSE_NOT_PLACED"


def test_rotated_narrow_parcel_includes_edge_bearings(run_layout):
    plot = rotate(box(0, 0, 15, 120), 23, origin=(0, 0))
    result = run_layout(plot, target=10, search=SearchOptions(azimuth_step_deg=60, phase_samples=2))
    assert result.fits_target
    alpha = (90 - result.row_bearing_deg) % 180
    assert min(abs(alpha - 23), abs(alpha - 113)) < 0.01
    assert result.search["angles_tested"] > 3


def test_road_too_far_is_actionable_infeasibility(run_layout):
    result = run_layout(box(0, 0, 50, 50), road=LineString([(-10, -100), (60, -100)]))
    assert result.status == "infeasible"
    assert result.reasons[0]["code"] == "ACCESS_NOT_ROUTED"
    assert not metric_features(result, "pv_module")


def test_road_inside_plot_produces_no_offsite_track(run_layout):
    result = run_layout(
        box(0, 0, 60, 60),
        road=LineString([(10, 8), (50, 8)]),
        spacing=SpacingRules(max_offsite_track_m=0),
    )
    assert result.fits_target
    assert result.areas_m2["access_track_offsite"] < 1e-5


def test_offsite_access_is_measured_and_reported(run_layout):
    result = run_layout(box(0, 0, 50, 50))
    assert result.fits_target
    assert result.areas_m2["access_track_offsite"] > 10
    assert result.search["offsite_centerline_length_m"] == pytest.approx(5, abs=1e-3)
    assert any("easement" in w for w in result.warnings)


def test_target_rounds_up_once_and_capacity_is_independent_of_target(run_layout):
    plot = box(0, 0, 30, 30)
    small = run_layout(plot, target=1.1)
    exact = run_layout(plot, target=16.5)
    large = run_layout(plot, target=5_000)
    assert small.module_count == 2
    assert exact.module_count == 30
    assert exact.fitted_kwp == 16.5
    assert small.searched_capacity_modules == large.searched_capacity_modules
    assert small.best_azimuth_deg == large.best_azimuth_deg


def test_deterministic_output(run_layout):
    plot = Polygon([(0, 0), (30, 0), (33, 30), (10, 35), (0, 25)])
    assert run_layout(plot).to_dict() == run_layout(plot).to_dict()
