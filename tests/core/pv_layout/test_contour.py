import numpy as np
import pytest
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from gisele.core.pv_layout import ModuleSpec, SpacingRules, TableSpec, row_spacing
from gisele.core.pv_layout.contour import contour_envelopes, pack_intervals


def test_stepped_envelopes_follow_the_land_and_recover_more_than_rectangle():
    land = Polygon([(0, 0), (80, 0), (80, 30), (40, 30), (40, 65), (0, 65)])
    rectangles = contour_envelopes(land, "rectangle")
    steps = contour_envelopes(land, "stepped")
    assert steps and max(g.area for g in steps) > max(g.area for g in rectangles)
    for g in steps:
        assert land.buffer(1e-6).covers(g)
        assert 6 <= len(g.exterior.coords) - 1 <= 8
        edges = np.diff(np.asarray(g.exterior.coords), axis=0)
        assert np.max(np.min(abs(edges), axis=1)) < 1e-6


def test_row_segments_mix_whole_tables_and_preserve_power_and_spacing():
    module = TableSpec().envelope_module(ModuleSpec(), 0.02)
    row = row_spacing(-15, module, SpacingRules())
    land = box(0, 0, 42, row.module_ground_depth_m)
    tables, xy, widths, powers, blocks = pack_intervals(land, module, row, 0.4, 20, 0.02, 400, 0)
    assert widths == [20, 10, 5]
    assert sum(powers) == pytest.approx(38.5)
    assert len(tables) == len(xy) == len(blocks)
    assert unary_union(tables).area == pytest.approx(sum(g.area for g in tables))
    assert all(land.covers(g) for g in tables)
    assert min(a.distance(b) for i, a in enumerate(tables) for b in tables[i + 1 :]) >= 0.4 - 1e-8
    assert tables[1].distance(tables[2]) >= 1.0 - 1e-8
