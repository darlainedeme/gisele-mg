"""The grid extension's MV route along the road graph."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core.block9.route import RouteParams, road_graph, route_to_grid

LINE = [("mv-1", shapely.LineString([(10_100.0, -5_000.0), (10_100.0, 5_000.0)]))]


def test_without_roads_the_route_is_the_straight_line() -> None:
    r = route_to_grid((0.0, 0.0), [], {"current": LINE})["current"]
    assert r.status == "straight" and r.road_m == 0.0
    assert r.route_m == pytest.approx(10_100.0) and r.straight_m == pytest.approx(10_100.0)
    assert r.priced_m == pytest.approx(1.5 * 10_100.0)
    assert r.attach_xy == pytest.approx((10_100.0, 0.0)) and r.target_id == "mv-1"


def test_a_road_toward_the_line_is_followed() -> None:
    road = shapely.LineString([(100.0, 0.0), (5_000.0, 0.0), (10_000.0, 0.0)])
    r = route_to_grid((0.0, 0.0), [road], {"current": LINE})["current"]
    assert r.status == "routed"
    assert r.road_m == pytest.approx(9_900.0) and r.offroad_m == pytest.approx(200.0)
    assert r.priced_m == pytest.approx(9_900.0 + 1.5 * 200.0)
    assert r.road_share == pytest.approx(9_900.0 / 10_100.0)
    assert r.path_xy[0] == pytest.approx([0.0, 0.0])
    assert r.path_xy[-1] == pytest.approx([10_100.0, 0.0])


def test_a_road_is_left_when_it_wanders_more_than_the_multiplier() -> None:
    """A road that goes 1 km out of the way is followed to its nearest point to the line
    (11 km of road and 100 m across, against 10.1 km across country); one that goes 6 km
    out of the way (16 km) is not, at a multiplier of 1.5; at 2.5 it is."""
    near = shapely.LineString([(0.0, 0.0), (0.0, 1_000.0), (10_000.0, 1_000.0), (10_000.0, 0.0)])
    far = shapely.LineString([(0.0, 0.0), (0.0, 6_000.0), (10_000.0, 6_000.0), (10_000.0, 0.0)])
    a = route_to_grid((0.0, 0.0), [near], {"k": LINE})["k"]
    assert a.status == "routed" and a.road_m == pytest.approx(11_000.0)
    assert a.priced_m == pytest.approx(11_000.0 + 1.5 * 100.0)
    assert a.attach_xy == pytest.approx((10_100.0, 1_000.0))
    b = route_to_grid((0.0, 0.0), [far], {"k": LINE})["k"]
    assert b.status == "straight" and b.priced_m == pytest.approx(1.5 * 10_100.0)
    c = route_to_grid((0.0, 0.0), [far], {"k": LINE}, RouteParams(offroad_multiplier=2.5))["k"]
    assert c.status == "routed" and c.road_m == pytest.approx(16_000.0)


def test_the_route_attaches_anywhere_on_the_line_and_takes_the_nearest_target() -> None:
    """The line's nearest point to the road's end, not a vertex of the line; of two
    lines the one the route reaches for less."""
    road = shapely.LineString([(0.0, 0.0), (0.0, 3_000.0), (8_000.0, 3_000.0)])
    targets = {
        "current": [
            ("far", shapely.LineString([(30_000.0, -9_000.0), (30_000.0, 9_000.0)])),
            ("mv-1", shapely.LineString([(8_500.0, -9_000.0), (8_500.0, 9_000.0)])),
        ]
    }
    r = route_to_grid((0.0, 0.0), [road], targets)["current"]
    assert r.target_id == "mv-1"
    assert r.attach_xy == pytest.approx((8_500.0, 3_000.0))
    assert r.road_m == pytest.approx(11_000.0) and r.offroad_m == pytest.approx(500.0)


def test_several_target_sets_in_one_search() -> None:
    road = shapely.LineString([(100.0, 0.0), (10_000.0, 0.0)])
    hv = [("hv-1", shapely.LineString([(-4_000.0, -9_000.0), (-4_000.0, 9_000.0)]))]
    out = route_to_grid((0.0, 0.0), [road], {"current": LINE, "hv_corridor": hv, "none": []})
    assert set(out) == {"current", "hv_corridor"}
    assert out["hv_corridor"].status == "straight"
    assert out["hv_corridor"].route_m == pytest.approx(4_000.0)
    assert out["current"].status == "routed"


def test_road_vertices_within_a_metre_are_one() -> None:
    a = shapely.LineString([(0.0, 0.0), (100.0, 0.0)])
    b = shapely.LineString([(100.3, 0.2), (200.0, 0.0)])
    xy, pairs, lengths = road_graph([a, b])
    assert len(xy) == 3 and len(pairs) == 2
    assert lengths.sum() == pytest.approx(100.0 + float(np.hypot(99.7, 0.2)), abs=0.5)
