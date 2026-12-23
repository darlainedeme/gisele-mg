"""pv-siting/6's river rule on Block 7's graph recipe: water is a barrier, a mapped road is the
crossing, an MV line spans a wide river at a price."""

from __future__ import annotations

import pytest
from shapely.geometry import LineString, Point, Polygon, box

from gisele.core.block7.network import PARAMS as B7
from gisele.core.pv_connect import (
    MV_SPAN_M,
    ROUTE,
    build_graph,
    crossing_premium,
    road_crossings,
    route,
    wide_crossings,
)
from gisele.data.pv_siting import catalogue_rows

RIVER = box(-1000, 100, 1000, 250)  # 150 m across, from y = 100 to 250
HOUSE = Point(0, 400)
TARGET = Point(0, 0)
BRIDGE = LineString([(500, 600), (500, -200)])


def test_the_graph_is_block7s_recipe() -> None:
    assert ROUTE.road_weight == B7["road_weight"].value == 0.05
    assert ROUTE.offroad_weight == B7["offroad_weight"].value
    assert ROUTE.pole_to_pole_weight == B7["pole_to_pole_weight"].value
    assert ROUTE.max_offroad_m == B7["max_offroad_m"].value
    assert ROUTE.node_spacing_m == B7["node_spacing_m"].value
    assert MV_SPAN_M == B7["mv_span_m"].value == 80


def test_water_is_a_barrier_and_a_mapped_road_the_crossing() -> None:
    g = build_graph([BRIDGE], [TARGET], RIVER)
    got = route(g, HOUSE)
    assert got is not None
    # off road to the bridge, along it across the river, off road to the target
    assert 150 <= got.road_m <= 600
    assert got.length_m > HOUSE.distance(TARGET) + 500
    line = LineString(got.coords)
    over = line.intersection(RIVER).length
    assert over == pytest.approx(150, abs=1e-6)  # only along the road
    assert line.coords[0] == (0, 400) and line.coords[-1] == (0, 0)


def test_no_mapped_crossing_no_lv_route() -> None:
    assert route(build_graph([], [TARGET], RIVER), HOUSE) is None
    # a road that stays on one bank is no crossing
    bank = LineString([(-300, 500), (300, 500)])
    assert route(build_graph([bank], [TARGET], RIVER), HOUSE) is None
    # with no water, the straight off-road link stands
    dry = route(build_graph([], [TARGET], Polygon()), HOUSE)
    assert dry is not None and dry.length_m == pytest.approx(400)


def test_a_line_target_is_reached_at_its_nearest_node() -> None:
    tree = LineString([(-200, -50), (200, -50)])
    got = route(build_graph([BRIDGE], [tree], RIVER), HOUSE)
    assert got is not None and got.coords[-1][1] == pytest.approx(-50)


def test_a_wide_crossing_takes_two_long_span_structures() -> None:
    rows = catalogue_rows()
    line = LineString([(0, 400), (0, 0)])
    assert wide_crossings(line, RIVER) == [pytest.approx(150)]
    usd, quantities = crossing_premium(rows, 1)
    # one H frame a bank: 2 concrete 9 m poles, 4 stays and 2 hardware sets
    assert quantities == {"pole_concrete_9m": 4, "stay": 8, "pole_hardware": 4}
    assert usd == pytest.approx(2 * (2 * 280.0 + 4 * 26.5595 + 2 * 40.0))
    assert usd == pytest.approx(1492.48, abs=0.01)
    # a stream an MV span crosses takes nothing
    assert wide_crossings(line, box(-1000, 100, 1000, 160)) == []
    assert crossing_premium(rows, 0)[0] == 0


def test_the_barrier_is_the_mapped_water_without_the_fences_setback() -> None:
    """A path whose ends stand 10 m from the banks is a crossing; behind a 15 m setback it was
    not."""
    path = LineString([(500, 260), (500, 90)])
    got = route(build_graph([path], [TARGET], RIVER), HOUSE)
    assert got is not None and got.road_m == pytest.approx(170)
    assert route(build_graph([path], [TARGET], RIVER.buffer(15)), HOUSE) is None


def test_each_crossing_on_the_route_is_listed_in_route_order() -> None:
    """Each run over water, its length and its middle, for one field check each."""
    second = box(-1000, -150, 1000, -100)  # a stream 50 m across, south of the target
    line = LineString([(0, 400), (0, -300)])
    got = road_crossings(line, RIVER.union(second))
    assert [round(m) for m, _ in got] == [150, 50]
    assert [(p.x, p.y) for _, p in got] == [(0, 175), (0, -125)]
    assert road_crossings(LineString([(0, 400), (0, 300)]), RIVER) == []
