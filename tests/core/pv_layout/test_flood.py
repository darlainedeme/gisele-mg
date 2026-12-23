import numpy as np
import pytest
from shapely.geometry import LineString, box, mapping

from gisele.core.pv_layout.flood import flood_screen
from gisele.core.pv_layout.projection import LocalProjection


@pytest.fixture
def terrain():
    # In a tiny equatorial window, latitude-linear elevations have exact bilinear interpolation.
    p = LocalProjection(0, 0)
    bounds = [-0.002, -0.002, 0.002, 0.002]
    latitude = 0.002 - (np.arange(40) + 0.5) * 0.004 / 40
    values = np.repeat((100 + latitude * 10000)[:, None], 40, axis=1)
    return p, {
        "dem": {"bounds": bounds, "elevation_m": values.tolist(), "source": "analytic test grid"},
        "water": [mapping(LineString([(-0.0015, 0), (0.0015, 0)]))],
        "water_source": "synthetic stream",
        "threshold_m": 2,
    }


@pytest.mark.parametrize(
    ("minimum_latitude", "flag"), [(0.0001, True), (0.0002, False), (0.0003, False)]
)
def test_height_above_nearest_drainage_and_threshold(terrain, minimum_latitude, flag):
    p, inputs = terrain
    plot = p.project(box(-0.0002, minimum_latitude, 0.0002, 0.0004))
    result, features = flood_screen(plot, p, inputs)
    assert result["minimum_height_above_nearest_drainage_m"] == pytest.approx(
        minimum_latitude * 10000, abs=1e-5
    )
    assert result["flag_below_threshold"] is flag
    assert result["status"] == ("flagged" if flag else "above_threshold")
    assert any(role == "nearest_drainage" for _, role, _ in features)


def test_unknown_water_or_dem_never_yields_safe_result(terrain):
    p, inputs = terrain
    plot = p.project(box(-0.0002, 0.0001, 0.0002, 0.0004))
    for data in ({}, {"dem": None}, {"dem": inputs["dem"]}, {"water": inputs["water"]}):
        result, _ = flood_screen(plot, p, data)
        assert result["status"] == "unknown"
        assert result["flag_below_threshold"] is None
    assert flood_screen(plot, p, {"dem": inputs["dem"]})[0]["plot_dem_min_m"] is not None


def test_missing_dem_at_nearest_drainage_is_unknown(terrain):
    p, inputs = terrain
    inputs["water"] = [mapping(LineString([(-0.001, 0.003), (0.001, 0.003)]))]
    result, _ = flood_screen(p.project(box(-0.0002, 0.0001, 0.0002, 0.0004)), p, inputs)
    assert result["status"] == "unknown"


def test_wetland_intersection_is_zero_height_and_flagged(terrain):
    p, inputs = terrain
    inputs["water"] = [mapping(box(-0.001, -0.001, 0.001, 0.001))]
    result, _ = flood_screen(p.project(box(-0.0002, 0.0001, 0.0002, 0.0004)), p, inputs)
    assert result["flag_below_threshold"] is True
    assert result["minimum_height_above_nearest_drainage_m"] == pytest.approx(0)


def test_bad_dem_is_rejected(terrain):
    p, inputs = terrain
    inputs["dem"]["bounds"] = [0, 0, 0, 1]
    with pytest.raises(ValueError, match="bounds"):
        flood_screen(box(0, 0, 10, 10), p, inputs)
