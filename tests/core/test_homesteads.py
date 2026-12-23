"""The homestead rule: outbuildings, chains within d, the cap, and counts."""

from __future__ import annotations

import numpy as np
import shapely

from gisele.core import draws as keyed
from gisele.core.block2 import homesteads as hs
from gisele.core.types import FeatureSet

LAT0 = -23.35
K = np.cos(np.radians(LAT0))


def _squares(xy_m: list[tuple[float, float]], side: float = 4.0) -> np.ndarray:
    """Square footprints (lon/lat) with their lower-left corners at these metres."""
    out = []
    for x, y in xy_m:
        x0, y0 = x / (hs.M_PER_DEG_LON * K), LAT0 + y / hs.M_PER_DEG_LAT
        dx, dy = side / (hs.M_PER_DEG_LON * K), side / hs.M_PER_DEG_LAT
        out.append(shapely.box(x0, y0, x0 + dx, y0 + dy))
    return np.array(out, dtype=object)


def _metres(g: np.ndarray) -> np.ndarray:
    def f(xy: np.ndarray) -> np.ndarray:
        o = np.empty_like(xy)
        o[:, 0] = xy[:, 0] * hs.M_PER_DEG_LON * K
        o[:, 1] = xy[:, 1] * hs.M_PER_DEG_LAT
        return o

    return np.asarray(shapely.transform(g, f))


def _homesteads(
    xy: list[tuple[float, float]], d: float, ids: list[str] | None = None
) -> list[set[str]]:
    g = _squares(xy)
    ids = ids or [f"b{i}" for i in range(len(xy))]
    k = keyed.keys(ids)
    gm = _metres(g)
    a, b = shapely.STRtree(gm).query(gm, predicate="dwithin", distance=50.0)
    keep = a < b
    a, b = a[keep].astype(np.int64), b[keep].astype(np.int64)
    w = hs.link_weights(np.asarray(shapely.distance(gm[a], gm[b])), k[a], k[b])
    sa, sb, sw = hs.spanning_links(len(g), a, b, w)
    t = hs.tree(len(g), sa, sb, sw, np.asarray(shapely.bounds(g)), 8, 50.0)
    lab = hs.assign(t, np.full(t.nodes, d))
    groups: dict[int, set[str]] = {}
    for i, x in enumerate(lab.tolist()):
        groups.setdefault(x, set()).add(ids[i])
    got = sorted(groups.values(), key=lambda s: sorted(s))
    # the counts agree with the assignment at that distance
    c = hs.counts(t, np.zeros(len(g), dtype=np.int64), 1, np.array([d]))
    assert int(c[0, 0]) == len(got)
    return got


def test_the_settlement_classes_follow_ghsl_smod() -> None:
    got = hs.settlement_class(np.array([10, 11, 12, 13, 21, 22, 23, 30]))
    assert got.tolist() == [0, 0, 0, 0, 1, 1, 2, 2]


def test_buildings_join_within_the_distance_edge_to_edge() -> None:
    xy = [(0, 0), (14, 0)]  # 4 m squares, 10 m apart edge to edge
    assert len(_homesteads(xy, 9.5)) == 2
    assert len(_homesteads(xy, 10.5)) == 1


def test_a_chain_joins_through_its_links() -> None:
    xy = [(0, 0), (12, 0), (24, 0)]  # 8 m gaps: the ends are 20 m apart but chained
    assert _homesteads(xy, 9.0) == [{"b0", "b1", "b2"}]


def test_a_chain_of_more_than_eight_splits_at_its_longest_link() -> None:
    # nine buildings, 6 m gaps, except one 9 m gap after the fifth
    x, xy = 0.0, []
    for i in range(9):
        xy.append((x, 0.0))
        x += 4 + (9 if i == 4 else 6)
    got = _homesteads(xy, 10.0)
    assert sorted(len(s) for s in got) == [4, 5]  # 76 m across as one: the cap splits it


def test_a_chain_wider_than_fifty_metres_splits_even_when_small() -> None:
    xy = [(0, 0), (14, 0), (28, 0), (48, 0)]  # 10, 10 and 16 m gaps: 52 m across
    got = _homesteads(xy, 20.0)
    assert sorted(len(s) for s in got) == [1, 3]


def test_the_grouping_does_not_depend_on_the_order_of_the_buildings() -> None:
    rng = np.random.default_rng(3)
    xy = [(float(x), float(y)) for x, y in rng.uniform(0, 300, size=(120, 2))]
    ids = [f"id{i}" for i in range(len(xy))]
    base = _homesteads(xy, 15.0, ids)
    o = rng.permutation(len(xy))
    again = _homesteads([xy[i] for i in o], 15.0, [ids[i] for i in o])
    assert base == again


def test_the_counts_fall_as_the_distance_grows() -> None:
    rng = np.random.default_rng(5)
    xy = [(float(x), float(y)) for x, y in rng.uniform(0, 400, size=(200, 2))]
    got = [len(_homesteads(xy, d)) for d in (5.0, 10.0, 20.0, 40.0)]
    assert got == sorted(got, reverse=True)
    assert got[0] > got[-1]


def test_an_outbuilding_joins_its_nearest_larger_building() -> None:
    src = np.array([0, 0, 1])
    dst = np.array([0, 1, 1])
    dist = np.array([5.0, 3.0, 7.0])
    best, gap = hs.nearest(src, dst, dist, keyed.keys(["x", "y"]), 3)
    assert best.tolist() == [1, 1, -1]
    assert gap[:2].tolist() == [3.0, 7.0]


def test_the_drop_leans_on_the_smallest_and_adds_up() -> None:
    size = np.array([6.0, 10.0, 20.0, 40.0, 80.0, 160.0])
    p = hs.drop_probabilities(size, 2.0)
    assert abs(p.sum() - 2.0) < 1e-6
    assert np.all(np.diff(p) <= 0)
    assert hs.drop_probabilities(size, 0.0).sum() == 0.0


def test_groups_reach_every_merge_of_a_deep_chain() -> None:
    # 300 buildings in a row with gaps that widen along it: every merge sits on the last one,
    # so the tree is 299 merges deep
    n = 300
    a = np.arange(n - 1, dtype=np.int64)
    b = a + 1
    w = 1.0 + 0.01 * a
    box = np.zeros((n, 4))
    t = hs.tree(n, a, b, w, box, 10_000, 1e9)
    group = np.full(n, 3, dtype=np.int64)  # one group, not 0, so no stray zero can pass
    g = hs.node_groups(t, group)
    assert g.shape == (t.nodes,)
    assert set(g.tolist()) == {3}
    for d in (1.5, 2.0, 3.9):
        lab = hs.assign(t, np.full(t.nodes, d))
        c = hs.counts(t, group, 4, np.array([d]))
        assert int(c[3, 0]) == len(set(lab.tolist()))
        assert int(c[:3].sum()) == 0


# ------------------------------------------------------------------ a site's homesteads


def _site(roles: list[str], hid: list[str], hh_table: list[int], road: list[float]) -> FeatureSet:
    n = len(roles)
    return FeatureSet(
        geometry=np.array([shapely.box(i * 10, 0, i * 10 + 4, 4) for i in range(n)], dtype=object),
        columns={
            "id": np.array([f"b{i}" for i in range(n)], dtype=object),
            "homestead_found": np.ones(n, dtype=bool),
            "homestead": np.array(hid, dtype=object),
            "homestead_role": np.array(roles, dtype=object),
            "homestead_households": np.array(hh_table, dtype=np.int64),
            "homestead_dropped": np.zeros(n, dtype=bool),
            "homestead_buildings": np.full(n, 3),
            "homestead_area_m2": np.full(n, 60.0),
            "homestead_d_m": np.full(n, 20.0),
            "dist_road_m": np.array(road, dtype=float),
            "area_m2": np.full(n, 20.0),
        },
    )


def _none(n: int) -> np.ndarray:
    return np.full(n, "", dtype=object)


def test_the_meter_sits_on_the_homestead_house_nearest_a_road() -> None:
    b = _site(["head", "member", "outbuilding"], ["h1"] * 3, [1, 0, 0], [40.0, 5.0, 1.0])
    klass = np.array(["residential", "residential", "ancillary"], dtype=object)
    hh, meter = hs.homestead_meters(hs.homesteads_of(b), klass, np.array([1, 0, 0]), _none(3), b)
    # the member 5 m from a road carries it, not the outbuilding at 1 m
    assert hh.tolist() == [0, 1, 0]
    assert meter.tolist() == [False, True, False]


def test_a_head_the_lists_make_public_hands_its_household_on() -> None:
    b = _site(["head", "member"], ["h1"] * 2, [1, 0], [5.0, 30.0])
    klass = np.array(["public", "residential"], dtype=object)
    hh, meter = hs.homestead_meters(hs.homesteads_of(b), klass, np.array([0, 0]), _none(2), b)
    assert hh.tolist() == [0, 1]
    assert meter.tolist() == [False, True]


def test_a_dropped_homestead_holds_no_household_and_a_manual_edit_stands() -> None:
    b = _site(["head", "member", "head"], ["h1", "h1", "h2"], [0, 0, 1], [5.0, 30.0, 9.0])
    klass = np.array(["residential"] * 3, dtype=object)
    rule = np.array(["", "", "manual"], dtype=object)
    hh, meter = hs.homestead_meters(hs.homesteads_of(b), klass, np.array([0, 0, 2]), rule, b)
    assert hh.tolist() == [0, 0, 2]  # h1 dropped by the calibration; h2 as the user set it
    assert not meter.any()


def test_the_layer_outlines_each_homestead_of_two_or_more_buildings() -> None:
    import json

    b = _site(["head", "member", "head"], ["h1", "h1", "h2"], [1, 0, 1], [1.0, 2.0, 3.0])
    layer = hs.homestead_layer(hs.homesteads_of(b), b.geometry, np.array([1, 0, 1]))
    fc = json.loads(layer.data)
    assert [f["properties"]["homestead"] for f in fc["features"]] == ["h1"]
    assert fc["features"][0]["properties"]["buildings"] == 2
    assert fc["features"][0]["properties"]["households"] == 1


def test_without_homestead_tables_the_footprint_rule_stands() -> None:
    b = FeatureSet(
        geometry=np.array([shapely.box(0, 0, 1, 1)], dtype=object),
        columns={"id": np.array(["b0"], dtype=object)},
    )
    homes = hs.homesteads_of(b)
    assert not homes.found.any()
