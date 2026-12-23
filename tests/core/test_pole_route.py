"""Tests of pole route."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import shapely

from gisele.core.block7.graph import RouteInputs, RouteParams, route


def inputs() -> RouteInputs:
    # a straight road east of the power house; two houses near x = 200, one near 380
    return RouteInputs(
        root_xy=(0.0, 0.0),
        building_ids=np.array(["a", "b", "c"], dtype=object),
        building_xy=np.array([[200.0, 30.0], [210.0, 30.0], [380.0, 30.0]]),
        roads=[shapely.LineString([(0, 0), (400, 0)])],
        params=RouteParams(),
    )


def node_of(r, i: int) -> np.ndarray:  # type: ignore[no-untyped-def]
    return r.xy[int(r.building_node[i])]


def test_without_a_moved_pole_the_route_is_as_before() -> None:
    a, b = route(inputs()), route(replace(inputs(), moved_poles=[]))
    assert np.array_equal(a.xy, b.xy) and np.array_equal(a.parent, b.parent)
    assert np.array_equal(a.building_node, b.building_node)
    assert "moved_poles" not in a.stats


def test_a_moved_pole_is_a_forced_node_that_covers_first() -> None:
    base = route(inputs())
    old = node_of(base, 0)  # the road pole houses a and b drop from
    new = (205.0, 60.0)
    r = route(replace(inputs(), moved_poles=[(new, (float(old[0]), float(old[1])))]))
    forced = int(np.flatnonzero(np.all(np.isclose(r.xy, new), axis=1))[0])
    assert forced in r.terminals.tolist() and r.in_tree[forced]  # the tree reaches it
    # a and b take their drops from the moved pole; c is untouched
    assert r.building_node[0] == forced and r.building_node[1] == forced
    assert np.allclose(node_of(r, 2), node_of(base, 2))
    # the old node left: no terminal at its place any more
    assert not np.any(np.all(np.isclose(r.xy[r.terminals], old), axis=1))
    (rec,) = r.stats["moved_poles"]
    assert rec["status"] == "connected" and rec["reason"] is None
    assert rec["old_node"] == "removed" and rec["old_node_m"] == 0.0
    assert rec["buildings"] == 2


def test_an_old_place_with_no_node_within_one_span_says_so() -> None:
    r = route(replace(inputs(), moved_poles=[((205.0, 60.0), (100.0, 300.0))]))
    (rec,) = r.stats["moved_poles"]
    assert rec["old_node"] == "none within one span" and rec["old_node_m"] is None
    assert rec["status"] == "connected"


def test_the_radius_is_the_span() -> None:
    base = route(inputs())
    old = node_of(base, 0)
    off = (float(old[0]) + 30.0, float(old[1]) + 30.0)  # about 42 m from the node
    near = route(replace(inputs(), moved_poles=[((205.0, 60.0), off)], move_radius_m=45.0))
    far = route(replace(inputs(), moved_poles=[((205.0, 60.0), off)], move_radius_m=40.0))
    assert near.stats["moved_poles"][0]["old_node"] == "removed"
    assert far.stats["moved_poles"][0]["old_node"] == "none within one span"


def test_a_moved_pole_inside_no_go_grid_fails_loudly() -> None:
    barrier = shapely.box(195, 50, 215, 70)
    r = route(replace(inputs(), moved_poles=[((205.0, 60.0), (200.0, 0.0))], exclusions=[barrier]))
    (rec,) = r.stats["moved_poles"]
    assert rec["status"] == "unreachable" and "no_go_grid" in rec["reason"]
    assert rec["buildings"] == 0
    # the houses it would have served are covered by the rest of the cover
    assert r.building_node[0] >= 0 and r.building_node[1] >= 0


def test_the_whole_tree_is_routed_again_and_reaches_every_house() -> None:
    base = route(inputs())
    old = node_of(base, 0)
    r = route(replace(inputs(), moved_poles=[((205.0, 60.0), (float(old[0]), float(old[1])))]))
    assert (r.building_node >= 0).all() and r.unreachable == []
    assert r.stats["tree_length_m"] > 0
    # the drops stay within the maximum drop length
    assert (r.drop_m <= RouteParams().max_drop_m + 1e-6).all()
