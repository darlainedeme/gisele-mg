"""A road is a cost, not a bar. Block 5 masks no cell for its distance to a mapped road and its
score drops the distance; each plot carries its edge's distance to the nearest mapped road within
block 2's 5 km search, which block 8 prices as an access track. The 300 m rule stays as the named
sensitivity `block5.road_exclusion`."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.api.sitedata import SiteData
from gisele.core.block5 import siting
from gisele.core.geometry import WGS84, project
from tests.core.test_block5 import _inputs, data  # noqa: F401  (the module's fixture)

RULE = {"block5.road_exclusion": True}


def _roads_m(data: SiteData, crs: str) -> np.ndarray:  # noqa: F811
    roads = data.get("roads").payload
    return np.asarray(
        project(roads.geometry[roads.column("subtype") == "road"], WGS84, crs), dtype=object
    )


def _no_roads(data: SiteData) -> object:  # noqa: F811
    roads = data.get("roads").payload
    return roads.take(np.zeros(0, dtype=int))


def _score_without_road(plot: siting.Plot) -> float:
    c, p = plot.components, siting.PARAMS
    return (
        float(p["weight_load_per_km"].value) * c["load_km"]
        + float(p["weight_anchor_per_km"].value) * c["anchor_km"]
        + float(p["weight_slope_per_pct"].value) * c["slope_pct"]
        + c["cover_penalty"]
    )


def test_no_cell_is_masked_for_its_distance_and_the_score_drops_it(data: SiteData) -> None:  # noqa: F811
    off = siting.run_siting(_inputs(data))
    on = siting.run_siting(_inputs(data, assumptions=RULE))
    assert off.candidates and on.candidates
    assert "far from a road" not in off.grid["excluded_by"]
    assert on.grid["excluded_by"]["far from a road"] > 0
    assert off.grid["suitable"] > on.grid["suitable"]
    # the 10 m carriageway clearance stays in both
    assert off.grid["excluded_by"]["on a road"] == on.grid["excluded_by"]["on a road"]
    w = float(siting.PARAMS["weight_road_per_100m"].value)
    for plot in off.candidates:
        assert plot.score == pytest.approx(_score_without_road(plot), abs=1e-3)
    for plot in on.candidates:
        assert plot.components["road_m"] <= 300.0 + 1e-6
        assert plot.score == pytest.approx(
            _score_without_road(plot) + w * plot.components["road_m"] / 100.0, abs=1e-3
        )
        assert siting.priced_access_m(plot.access_road_m, _params(on)) is None


def _params(res: siting.SitingResult) -> dict[str, object]:
    return {k: v.model_dump(mode="json") for k, v in res.parameters.items()}


def test_each_plot_carries_its_edge_distance_to_the_nearest_mapped_road(data: SiteData) -> None:  # noqa: F811
    res = siting.run_siting(_inputs(data))
    crs = data.aoi.crs
    assert res.candidates
    lines = _roads_m(data, crs)
    for plot in res.candidates:
        assert plot.access_road_m is not None and plot.access_note is None
        box = project(shapely.geometry.shape(plot.polygon), WGS84, crs)
        want = float(np.min(shapely.distance(box, lines)))
        assert plot.access_road_m == pytest.approx(want, abs=0.06)
        # the edge is never further than the cell centre the score's components read
        assert plot.access_road_m <= plot.components["road_m"] + 1e-6
    # priced as measured by default
    assert siting.priced_access_m(res.candidates[0].access_road_m, _params(res)) == (
        res.candidates[0].access_road_m
    )


def test_beyond_the_search_a_plot_reads_no_mapped_road_and_is_not_priced(data: SiteData) -> None:  # noqa: F811
    res = siting.run_siting(_inputs(data, assumptions={"block5.access_search_m": 1.0}))
    assert res.candidates
    for plot in res.candidates:
        if plot.access_road_m is None:
            assert plot.access_note == "no mapped road within 0.001 km: access not priced"
    assert any(p.access_road_m is None for p in res.candidates)


def test_a_site_with_no_mapped_road_still_gets_a_plot(data: SiteData) -> None:  # noqa: F811
    """At Stonebridge, Eastfield and Northfield the rule left no plot: with no mapped road at all,
    the rule's sensitivity finds none, and the default one, its access not priced."""
    none = _no_roads(data)
    off = siting.run_siting(_inputs(data, roads=none))
    on = siting.run_siting(_inputs(data, roads=none, assumptions=RULE))
    assert not on.candidates and on.chosen is None
    assert off.candidates and off.chosen is not None
    for plot in off.candidates:
        assert plot.access_road_m is None
        assert plot.access_note == "no mapped road within 5 km: access not priced"
        assert "road_m" not in plot.components  # never an infinite distance


def test_the_roads_of_the_5_km_search_are_the_ones_measured(data: SiteData) -> None:  # noqa: F811
    """The site's own roads stand in only when block 2's 5 km search is not given."""
    roads = data.get("roads").payload
    res = siting.run_siting(_inputs(data, roads_access=_no_roads(data)))
    assert res.candidates
    assert all(p.access_road_m is None for p in res.candidates)
    same = siting.run_siting(_inputs(data, roads_access=roads))
    assert [p.access_road_m for p in same.candidates] == [
        p.access_road_m for p in siting.run_siting(_inputs(data)).candidates
    ]


@pytest.mark.parametrize(
    ("road_m", "params", "want"),
    [
        (812.4, {}, 812.4),
        (812.4, {"road_exclusion": {"value": False}, "access_track_min_m": {"value": 0.0}}, 812.4),
        (812.4, {"road_exclusion": {"value": True}}, None),
        (None, {}, None),
        (40.0, {"access_track_min_m": {"value": 50.0}}, None),
        (50.0, {"access_track_min_m": 50.0}, None),
        (50.1, {"access_track_min_m": 50.0}, 50.1),
    ],
)
def test_the_priced_distance(
    road_m: float | None, params: dict[str, object], want: float | None
) -> None:
    assert siting.priced_access_m(road_m, params) == want


def test_the_parameters() -> None:
    p = siting.PARAMS
    assert p["road_exclusion"].value is False
    assert p["access_track_min_m"].value == 0.0 and p["access_track_min_m"].unit == "m"
    assert p["access_search_m"].value == 5000.0
    assert p["max_road_distance_m"].value == 300.0
    assert siting.CODE_VERSION == "block5/33"
