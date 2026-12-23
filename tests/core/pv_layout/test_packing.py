import pytest
from shapely.affinity import rotate
from shapely.geometry import box

from gisele.core.pv_layout import ModuleSpec, SearchOptions, SpacingRules, row_spacing
from gisele.core.pv_layout.packing import pack


@pytest.mark.parametrize(("latitude", "expected_azimuth"), [(25, 180), (-25, 0)])
def test_capacity_ties_prefer_equator_facing(latitude, expected_azimuth):
    module = ModuleSpec(width_m=1, length_m=1, power_kwp=0.5)
    rules = SpacingRules(tilt_deg=0, module_gap_m=0, min_row_gap_m=0)
    result = pack(
        box(0, 0, 10, 10),
        latitude,
        module,
        row_spacing(latitude, module, rules),
        rules,
        SearchOptions(azimuth_step_deg=45, phase_samples=2),
    )
    assert len(result.xy) == 100
    assert result.azimuth_deg == expected_azimuth
    assert result.row_bearing_deg == 90


def test_narrow_rotated_exact_fit_needs_polygon_edge_angle():
    module = ModuleSpec(width_m=1, length_m=2, power_kwp=0.5)
    rules = SpacingRules(tilt_deg=0, module_gap_m=0, min_row_gap_m=0)
    available = rotate(box(0, 0, 10, 2), 17, origin=(0, 0))
    result = pack(
        available,
        25,
        module,
        row_spacing(25, module, rules),
        rules,
        SearchOptions(azimuth_step_deg=60, phase_samples=1),
    )
    assert len(result.xy) == 10
    assert result.angle_deg == pytest.approx(17)
