from __future__ import annotations

import math

import numpy as np
import pytest
from shapely.geometry import LineString, Polygon, box, mapping

from gisele.core.pv_layout import (
    InputError,
    ModuleSpec,
    PowerHouseSpec,
    SearchLimitError,
    SearchOptions,
    SpacingRules,
    plan_layout,
    row_spacing,
)
from gisele.core.pv_layout.projection import LocalProjection, read_geometry


@pytest.mark.parametrize(
    ("longitude", "latitude"), [(0, 0), (-46.63, -23.55), (12.5, 60), (170, -75)]
)
def test_ellipsoid_projection_round_trip(longitude, latitude):
    projection = LocalProjection(longitude, latitude)
    xy = np.array([[0, 0], [100, -80], [-9000, 8000], [10000, 10000]])
    lon, lat = projection.inverse_xy(xy[:, 0], xy[:, 1])
    x, y = projection.forward_xy(lon, lat)
    assert np.allclose(np.column_stack((x, y)), xy, atol=2e-8)


def test_projection_uses_wgs84_metres_and_true_north():
    projection = LocalProjection(0, 0)
    x, y = projection.forward_xy([0.001, 0], [0, 0.001])
    # Independent known WGS84 scales at the equator, not degree-based buffering.
    assert x[0] == pytest.approx(111.3194908, abs=1e-5)
    assert y[1] == pytest.approx(110.5742758, abs=1e-5)
    assert abs(x[1]) < 1e-9 and abs(y[0]) < 1e-9


def test_projection_rejects_nonlocal_geometry(projection):
    with pytest.raises(InputError, match="20 km"):
        projection.project(LineString([(-46.63, -23.55), (-45.63, -23.55)]))


def test_spacing_has_known_shadow_geometry_and_hemisphere_symmetry():
    module = ModuleSpec(width_m=1, length_m=2, power_kwp=0.5)
    rules = SpacingRules.legacy(tilt_deg=30, design_solar_elevation_deg=45, min_row_gap_m=0.2)
    spacing = row_spacing(30, module, rules)
    assert spacing.module_height_m == pytest.approx(1)
    assert spacing.module_ground_depth_m == pytest.approx(math.sqrt(3))
    assert spacing.row_gap_m == pytest.approx(1)
    assert spacing.row_pitch_m == pytest.approx(1 + math.sqrt(3))
    assert row_spacing(30, module, SpacingRules()) == row_spacing(-30, module, SpacingRules())
    assert (
        row_spacing(50, module, SpacingRules()).row_pitch_m
        > row_spacing(20, module, SpacingRules()).row_pitch_m
    )


def test_polar_winter_requires_explicit_design_elevation():
    with pytest.raises(InputError, match="horizon"):
        row_spacing(70, ModuleSpec(), SpacingRules())
    assert row_spacing(70, ModuleSpec(), SpacingRules(design_solar_elevation_deg=12)).row_gap_m > 0


@pytest.mark.parametrize(
    ("factory", "kwargs"),
    [
        (ModuleSpec, {"width_m": 0}),
        (ModuleSpec, {"power_kwp": -1}),
        (ModuleSpec, {"length_m": float("nan")}),
        (ModuleSpec, {"power_kwp": True}),
        (SpacingRules, {"edge_setback_m": -1}),
        (SpacingRules, {"tilt_deg": 90}),
        (SpacingRules, {"track_width_m": 0}),
        (SpacingRules, {"shadow_multiplier": 0.9}),
        (SpacingRules, {"design_solar_elevation_deg": 91}),
        (SearchOptions, {"azimuth_step_deg": 0}),
        (SearchOptions, {"phase_samples": 1.5}),
        (SearchOptions, {"max_house_candidates": 0}),
        (PowerHouseSpec, {"clearance_m": -1}),
    ],
)
def test_rejects_invalid_rule_values(factory, kwargs):
    with pytest.raises(InputError):
        factory(**kwargs)


@pytest.mark.parametrize("target", [0, -1, float("inf"), float("nan"), True])
def test_invalid_target(run_layout, target):
    with pytest.raises(InputError, match="target_kwp"):
        run_layout(box(0, 0, 30, 30), target=target)


@pytest.mark.parametrize(
    "geometry",
    [
        mapping(Polygon([(0, 0), (1, 1), (0, 1), (1, 0)])),
        {"type": "Polygon", "coordinates": []},
        mapping(Polygon([(181, 0), (182, 0), (182, 1), (181, 1)])),
        mapping(Polygon([(179, 0), (-179, 0), (-179, 1), (179, 1)])),
        mapping(Polygon([(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)])),
        {"type": "Feature", "geometry": None},
    ],
)
def test_rejects_bad_geojson(geometry):
    with pytest.raises(InputError):
        read_geometry(geometry, ("Polygon",), "plot")


def test_malformed_line_is_a_public_input_error():
    with pytest.raises(InputError, match="road"):
        read_geometry({"type": "LineString", "coordinates": [[0, 0]]}, ("LineString",), "road")


def test_accepts_geojson_features(projection):
    plot = {
        "type": "Feature",
        "properties": {"name": "test"},
        "geometry": mapping(projection.unproject(box(0, 0, 60, 50))),
    }
    road = {
        "type": "Feature",
        "properties": {},
        "geometry": mapping(projection.unproject(LineString([(0, -5), (60, -5)]))),
    }
    assert plan_layout(plot, 5, -23.55, road=road).fits_target


def test_search_resource_limit_is_explicit(run_layout):
    with pytest.raises(SearchLimitError, match="max_cells_per_grid"):
        run_layout(box(0, 0, 40, 40), search=SearchOptions(max_cells_per_grid=5))
