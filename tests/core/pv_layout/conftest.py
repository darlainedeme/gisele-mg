from __future__ import annotations

import pytest
from shapely.geometry import LineString, mapping

from gisele.core.pv_layout import (
    PowerHouseSpec,
    SearchOptions,
    SiteAllowances,
    SpacingRules,
    plan_layout,
)
from gisele.core.pv_layout.projection import LocalProjection


@pytest.fixture
def projection():
    return LocalProjection(-46.63, -23.55)


@pytest.fixture
def run_layout(projection):
    def run(plot, target=20, *, road=None, exclusions=(), latitude=-23.55, **kwargs):
        if road is None:
            x0, y0, x1, _ = plot.bounds
            road = LineString([(x0 - 10, y0 - 5), (x1 + 10, y0 - 5)])
        return plan_layout(
            mapping(projection.unproject(plot)),
            target,
            latitude,
            road=mapping(projection.unproject(road)),
            exclusions=[mapping(projection.unproject(p)) for p in exclusions],
            search=kwargs.pop("search", SearchOptions(azimuth_step_deg=30, phase_samples=2)),
            site_allowances=kwargs.pop("site_allowances", SiteAllowances.disabled()),
            power_house=kwargs.pop("power_house", PowerHouseSpec(4, 3, 1)),
            spacing=kwargs.pop("spacing", SpacingRules.legacy()),
            profile=kwargs.pop("profile", "legacy"),
            **kwargs,
        )

    return run
