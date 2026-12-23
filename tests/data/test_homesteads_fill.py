"""The census fill: the districts short of the census are filled, so the national total meets the
census within 1%. The fill adds to h2's assignment and changes nothing else: a district at or above
its census keeps its households, a flagged district (Cabo Delgado) is not filled, a dropped
homestead is a household again before any homestead holds two, and the rest goes by roofed area. A
run reads the filled tables only with block 2's `households_fill_census` on, where they are
built."""

from __future__ import annotations

import numpy as np

from gisele.data import homesteads as dhs
from gisele.data import storage
from gisele.data.adapters import DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.precompute import PRECOMPUTE_VERSION

RURAL, PERI, URBAN = 0, 1, 2


def _assignment(households: list[int], dropped: list[bool], area: list[float]) -> dhs.Assignment:
    """Every building its own homestead's head."""
    n = len(households)
    return dhs.Assignment(
        head=np.arange(n),
        role=np.array(["head"] * n, dtype=object),
        households=np.array(households, dtype=np.int8),
        dropped=np.array(dropped),
        d_m=np.full(n, 20.0, dtype=np.float32),
        buildings=np.ones(n, dtype=np.int64),
        area_m2=np.array(area, dtype=float),
    )


def _country() -> tuple[np.ndarray, np.ndarray, np.ndarray, dhs.Assignment]:
    """Three districts. District 0 is short: six rural homesteads for a census of 10, one of
    them dropped. District 1 is over: its draw left 3 households of 4 homesteads, its census.
    District 2 is short and flagged (Cabo Delgado)."""
    dist = np.array([0] * 6 + [1] * 4 + [2] * 2)
    sclass = np.array([RURAL] * 6 + [RURAL] * 4 + [RURAL] * 2)
    hh = [1, 1, 1, 1, 1, 0, 1, 1, 1, 0, 1, 1]  # district 0, then 1, then 2
    dropped = [False] * 5 + [True] + [False] * 3 + [True] + [False] * 2
    area = [10.0, 20.0, 30.0, 40.0, 100.0, 50.0] + [30.0] * 4 + [40.0, 40.0]
    return dist, sclass, np.arange(12, dtype=np.uint64) + 1000, _assignment(hh, dropped, area)


def _targets() -> tuple[np.ndarray, np.ndarray]:
    target = np.zeros((3, 3))
    target[0, RURAL] = 10.0
    target[1, RURAL] = 3.0
    target[2, RURAL] = 5.0
    return target, np.array([False, False, True])


def test_a_short_district_meets_its_census_and_the_others_keep_theirs() -> None:
    dist, sclass, keys, a = _country()
    target, flagged = _targets()
    out, s = dhs.fill(dist, sclass, keys, a, target, flagged)
    hh = out.households.astype(int)
    assert hh[dist == 0].sum() == 10  # filled to its census
    assert hh[dist == 1].tolist() == a.households[dist == 1].tolist()  # at its census: as h2
    assert hh[dist == 2].tolist() == a.households[dist == 2].tolist()  # flagged: not filled
    assert out.dropped[dist == 1].tolist() == a.dropped[dist == 1].tolist()
    assert s["districts"][0]["before"] == 5 and s["districts"][0]["after"] == 10
    assert s["districts_filled"] == 1 and s["unplaced"] == 0
    assert out.households.dtype == np.int16


def test_a_dropped_homestead_comes_back_first_then_households_go_by_area() -> None:
    dist, sclass, keys, a = _country()
    target, flagged = _targets()
    out, s = dhs.fill(dist, sclass, keys, a, target, flagged)
    hh = out.households.astype(int)[dist == 0]
    # five to add: the dropped homestead (50 m2) back first, then four more by roofed area
    # over the six homesteads (250 m2): 100 m2 takes 1.6, 50 m2 0.8, 40 m2 0.64, 30 m2 0.48
    assert not out.dropped[5]
    assert s["restored"] == 1 and s["added"] == 4
    assert hh.tolist() == [1, 1, 1, 2, 3, 2]


def test_the_fill_has_no_draw() -> None:
    dist, sclass, keys, a = _country()
    target, flagged = _targets()
    one, _ = dhs.fill(dist, sclass, keys, a, target, flagged)
    two, _ = dhs.fill(dist, sclass, keys, a, target, flagged)
    assert one.households.tolist() == two.households.tolist()


def test_a_district_s_shortfall_goes_to_the_classes_that_lack_it() -> None:
    """Rural at its census, urban short: only the urban buildings take households."""
    dist = np.zeros(6, dtype=np.int64)
    sclass = np.array([RURAL, RURAL, RURAL, URBAN, URBAN, URBAN])
    a = _assignment([1] * 6, [False] * 6, [20.0, 20.0, 20.0, 60.0, 30.0, 30.0])
    target = np.array([[3.0, 0.0, 7.0]])
    out, _ = dhs.fill(dist, sclass, np.arange(6, dtype=np.uint64), a, target, np.array([False]))
    hh = out.households.astype(int)
    assert hh[:3].tolist() == [1, 1, 1]
    assert hh[3:].tolist() == [3, 2, 2]  # 4 more by area (60, 30, 30 m2): 2, 1, 1
    assert hh.sum() == 10


def test_the_national_total_meets_the_census_within_one_percent() -> None:
    rng = np.random.default_rng(7)
    nd = 40
    dist = np.repeat(np.arange(nd), 50)
    sclass = rng.integers(0, 3, len(dist))
    a = _assignment([1] * len(dist), [False] * len(dist), list(rng.uniform(10, 200, len(dist))))
    have = np.zeros((nd, 3))
    np.add.at(have, (dist, sclass), 1.0)
    # half the districts short by up to 30%, the rest at their homesteads
    target = have * np.where(np.arange(nd) % 2 == 0, rng.uniform(1.0, 1.3, nd), 1.0)[:, None]
    out, s = dhs.fill(
        dist, sclass, np.arange(len(dist), dtype=np.uint64), a, target, np.zeros(nd, bool)
    )
    assert abs(out.households.astype(int).sum() / target.sum() - 1.0) < 0.01
    assert abs(s["ratio_after"] - 1.0) < 0.01 and s["ratio_before"] < 0.99


def test_apportion_is_largest_remainder() -> None:
    assert dhs._apportion(5, np.array([1.0, 1.0, 1.0])).tolist() == [2, 2, 1]
    assert dhs._apportion(4, np.array([0.0, 0.0])).tolist() == [2, 2]
    assert dhs._apportion(0, np.array([3.0])).tolist() == [0]
    assert dhs._apportion(3, np.array([1.0, 1.0]), np.array([9, 1])).tolist() == [1, 2]


def _ctx(tmp_path: object, version: str | None, iso3: str = "MOZ") -> DataContext:
    entries = []
    if version is not None:
        entries.append(
            CatalogueEntry(
                dataset_id=dhs.HOMESTEADS_ID,
                version=f"{version}-{PRECOMPUTE_VERSION}",
                iso3=iso3,
                mode="precompute",
                uri="local://x/calibration.json",
                format="parquet",
                licence="ODbL-1.0",
                attribution="GISEle-L",
            )
        )
    return DataContext(public=storage.LocalStore(root=tmp_path), catalogue=Catalogue(entries))


def test_a_run_reads_the_filled_tables_only_when_it_asks_and_they_are_built(tmp_path) -> None:  # type: ignore[no-untyped-def]
    on_h2 = _ctx(tmp_path, "h2")
    assert dhs.tables_for(on_h2, "MOZ", True) == "h3"
    assert dhs.tables_for(on_h2, "moz", True) == "h3"
    assert dhs.tables_for(on_h2, "MOZ", False) is None  # off: the catalogue's, as before
    assert dhs.tables_for(_ctx(tmp_path, "h1"), "MOZ", True) is None
    assert dhs.tables_for(_ctx(tmp_path, None), "MOZ", True) is None
    assert dhs.tables_for(_ctx(tmp_path, "h2", "UGA"), "UGA", True) is None


def test_the_switch_is_on_by_default_and_keys_the_steps_only_when_on() -> None:
    from types import SimpleNamespace

    from gisele.api import graph_inputs as gi
    from gisele.api.runner import RunParams, households_fill

    # the grouping without the size limits (on by default): this is about the census fill
    today = {"block2.homestead_caps_by_size": False}
    on = RunParams(assumptions=today)
    off = RunParams(assumptions={**today, "block2.households_fill_census": False})
    assert households_fill(on) and not households_fill(off)
    assert households_fill(RunParams())
    assert gi._household_rule(SimpleNamespace(params=on)) == {**today, "homesteads_tables": "h3"}
    assert gi._household_rule(SimpleNamespace(params=off)) == {
        **today,
        "block2.households_fill_census": False,
    }
    assert "homesteads_tables" not in gi._twin_edits(SimpleNamespace(params=off))
    assert gi._twin_edits(SimpleNamespace(params=on))["homesteads_tables"] == "h3"


def test_no_homestead_passes_what_the_rule_before_homesteads_gave_it() -> None:
    """The fill's ceiling: the footprint households of the homestead's houses. What a full
    homestead cannot take goes to the others; what none can take is left and reported."""
    dist = np.zeros(3, dtype=np.int64)
    sclass = np.zeros(3, dtype=np.int64)
    a = _assignment([1, 1, 1], [False] * 3, [1000.0, 10.0, 10.0])
    keys = np.arange(3, dtype=np.uint64)
    cap = np.array([2, 2, 1])
    out, s = dhs.fill(dist, sclass, keys, a, np.array([[6.0, 0.0, 0.0]]), np.array([False]), cap)
    # three to add, room for two: the large one is full at 2, the next at 2, the last at 1
    assert out.households.astype(int).tolist() == [2, 2, 1]
    assert s["added"] == 2 and s["unplaced"] == 1
    assert s["districts"][0]["after"] == 6 - 1


def test_the_cap_is_the_footprint_households_of_the_homestead_s_houses() -> None:
    from types import SimpleNamespace

    a = dhs.Assignment(
        head=np.array([0, 0, 0, 3]),
        role=np.array(["head", "member", "outbuilding", "head"], dtype=object),
        households=np.array([1, 0, 0, 1], dtype=np.int8),
        dropped=np.zeros(4, bool),
        d_m=np.zeros(4, np.float32),
        buildings=np.array([2, 2, 2, 1]),
        area_m2=np.array([400.0, 400.0, 400.0, 30.0]),
    )
    p = SimpleNamespace(households=np.array([3.0, 1.0, 0.0, 0.0]))
    assert dhs.caps_of(p, a).tolist()[0] == 4 and dhs.caps_of(p, a).tolist()[3] == 1  # type: ignore[arg-type]
