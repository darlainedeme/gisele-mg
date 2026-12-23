"""A site cut in two by a river.

The router drops every off-road link across water, so a far bank with no mapped crossing is
routed nowhere. Every building on a piece of the graph that water cut off from the power
house is listed as separated by water, not only the ones nearest the bank, and the routing
step reports how the river divides the buildings it saw.
"""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core.block7.graph import RouteInputs, route
from gisele.core.block7.split import COMPASS, SERVED_SHARE, WATER_REASON, bearing, river_split
from tests.fixtures import network as vf

RIVER = shapely.box(-5000.0, 700.0, 5000.0, 760.0)


def _far_bank(rows: int) -> tuple[np.ndarray, np.ndarray]:
    """A hamlet north of the river, `rows` rows of ten, the last ones far from the bank."""
    xy = np.array([[300.0 + 30 * (i % 10), 820.0 + 80 * (i // 10)] for i in range(10 * rows)])
    return np.array([f"n{i:03d}" for i in range(len(xy))], dtype=object), xy


def _routed(rows: int) -> tuple[np.ndarray, np.ndarray, list[dict[str, str]]]:
    ids, xy = vf.houses(hamlet=False)
    nid, nxy = _far_bank(rows)
    all_ids, all_xy = np.r_[ids, nid].astype(object), np.vstack([xy, nxy])
    r = route(
        RouteInputs(
            root_xy=vf.ROOT,
            building_ids=all_ids,
            building_xy=all_xy,
            roads=vf.roads(),
            water=[RIVER],
        )
    )
    return all_ids, all_xy, r.unreachable


@pytest.mark.parametrize(
    ("dx", "dy", "name"),
    [(1, 0, "east"), (1, 1, "north-east"), (0, 1, "north"), (-1, 0.2, "west"), (0.3, -1, "south")],
)
def test_the_bearing_names_eight_points_of_the_compass(dx: float, dy: float, name: str) -> None:
    assert bearing(dx, dy) == name and len(COMPASS) == 8
    assert bearing(0.0, 0.0) is None


def test_every_building_on_the_far_bank_is_cut_off_by_water() -> None:
    """Five rows north of the river, the last 380 m from the bank: all fifty are listed as
    separated by water, the ones far from the bank too."""
    ids, _, unreachable = _routed(rows=5)
    gone = {u["building_id"] for u in unreachable}
    assert gone == {i for i in ids if str(i).startswith("n")} and len(gone) == 50
    assert {u["reason"] for u in unreachable} == {WATER_REASON}


def test_a_river_that_cuts_off_more_than_a_tenth_splits_the_site() -> None:
    ids, xy, unreachable = _routed(rows=5)
    s = river_split(ids, xy, unreachable)
    assert s == {
        "buildings": 230,
        "served_side_buildings": 180,
        "cut_by_water": 50,
        "served_side": "south",
        "split": True,
    }
    assert s["served_side_buildings"] < SERVED_SHARE * s["buildings"]


def test_a_few_buildings_across_the_water_do_not_split_the_site() -> None:
    """One row of ten across the river: 180 of 190 on the served side, over 90%."""
    ids, xy, unreachable = _routed(rows=1)
    s = river_split(ids, xy, unreachable)
    assert (s["buildings"], s["served_side_buildings"], s["cut_by_water"]) == (190, 180, 10)
    assert s["served_side"] == "south" and s["split"] is False


def test_no_water_no_split_and_other_reasons_are_not_the_rivers() -> None:
    ids, xy = vf.houses(hamlet=False)
    r = route(RouteInputs(root_xy=vf.ROOT, building_ids=ids, building_xy=xy, roads=vf.roads()))
    assert r.unreachable == []
    s = river_split(ids, xy, r.unreachable)
    assert s == {
        "buildings": len(ids),
        "served_side_buildings": len(ids),
        "cut_by_water": 0,
        "served_side": None,
        "split": False,
    }
    # buildings the route cannot reach for another reason are not across a river
    other = [{"building_id": str(i), "reason": "no path from the power house"} for i in ids[:60]]
    assert river_split(ids, xy, other)["split"] is False


def test_a_crossing_on_a_mapped_road_joins_the_far_bank() -> None:
    """A road across the river is a crossing: nothing is cut off and the site is not split."""
    ids, xy = vf.houses(hamlet=False)
    nid, nxy = _far_bank(rows=5)
    bridge = shapely.LineString([(450.0, 400.0), (450.0, 1200.0)])
    r = route(
        RouteInputs(
            root_xy=vf.ROOT,
            building_ids=np.r_[ids, nid].astype(object),
            building_xy=np.vstack([xy, nxy]),
            roads=[*vf.roads(), bridge],
            water=[RIVER],
        )
    )
    assert r.unreachable == []
    assert river_split(np.r_[ids, nid], np.vstack([xy, nxy]), r.unreachable)["split"] is False
