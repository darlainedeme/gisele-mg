"""Institutional compounds: the seeds, the campus polygons and the growth rule, on a small copy of
the the school cluster (an invented place): the school's homestead, a second homestead 12 m from it,
a third 24 m away and a family's homestead 45 m out."""

from __future__ import annotations

import numpy as np
import shapely

from gisele.core.block2 import institutions as inst


def _box(x: float, y: float, w: float = 8.0, h: float = 6.0) -> shapely.Polygon:
    return shapely.box(x, y, x + w, y + h)


def _cluster() -> dict[str, np.ndarray]:
    """Metric footprints: A (the school and two houses), B 12 m east of A, C 24 m north of A
    and more than 30 m from B, D 45 m west of A."""
    geoms = [
        _box(0, 0, 14, 12),  # 0: the school, A's head
        _box(18, 0),  # 1: A
        _box(0, 16),  # 2: A
        _box(38, 0),  # 3: B, 12 m from A's house at x 26
        _box(50, 0),  # 4: B
        _box(0, 46),  # 5: C, 24 m above A's house at y 22
        _box(-53, 0),  # 6: D, 45 m west
    ]
    return {
        "geoms": np.array(geoms, dtype=object),
        "homestead": np.array(["A", "A", "A", "B", "B", "C", "D"], dtype=object),
        "klass": np.array(["residential"] * 7, dtype=object),
        "settlement": np.array([1] * 7),
        "keys": np.arange(7, dtype=np.int64),
    }


def _run(c: dict[str, np.ndarray], grow_m: float, **kw: object) -> inst.Compounds:
    seeds = np.array(["school", "", "", "", "", "", ""], dtype=object)
    return inst.compounds(
        c["geoms"],
        seeds,
        c["homestead"],
        c["klass"],
        c["settlement"],
        c["keys"],
        grow_m=grow_m,
        **kw,  # type: ignore[arg-type]
    )


def test_the_school_takes_its_homestead_then_its_neighbours_within_the_distance() -> None:
    c = _cluster()
    at10 = _run(c, 10.0)
    assert at10.institution.tolist() == [0, 0, 0, -1, -1, -1, -1]
    assert at10.role.tolist()[:3] == ["seed", "member", "member"]
    at20 = _run(c, 20.0)
    assert at20.institution.tolist() == [0, 0, 0, 0, 0, -1, -1]  # B joins whole
    at30 = _run(c, 30.0)
    assert at30.institution.tolist() == [0, 0, 0, 0, 0, 0, -1]  # C too; D, 45 m out, stays
    assert set(at30.kind[:6]) == {"school"} and at30.by[0] == "growth"


def test_the_cap_stops_the_growth() -> None:
    c = _cluster()
    capped = _run(c, 30.0, caps={"school": (4, 1e9)})
    assert capped.institution.tolist() == [0, 0, 0, -1, -1, -1, -1]  # B would make 5
    assert capped.capped[0] == "buildings" and not capped.capped[1:].any()
    alone = _run(c, 30.0, caps={"school": (2, 1e9)})  # its own homestead is over the cap
    assert alone.institution.tolist() == [0, -1, -1, -1, -1, -1, -1]
    assert alone.capped[0] == "homestead"
    assert _run(c, 30.0).capped[0] == ""  # D, 45 m out, is beyond the distance, not a cap
    # A's hull is 428 m2, with B 876 m2: a 500 m2 cap keeps A alone
    small = _run(c, 30.0, caps={"school": (20, 500.0)})
    assert small.institution.tolist() == [0, 0, 0, -1, -1, -1, -1]
    assert small.capped[0] == "area"


def test_mills_workshops_and_small_industry_seed_nothing() -> None:
    klass = np.array(
        ["industrial", "industrial", "industrial", "commercial", "public"], dtype=object
    )
    sub = np.array(["mill", "industrial", "industrial", "shop", "market"], dtype=object)
    area = np.array([400.0, 150.0, 250.0, 300.0, 500.0])
    assert inst.seed_kind(klass, sub, area).tolist() == ["", "", "industrial", "", ""]
    pub = np.array(["public"] * 4, dtype=object)
    kinds = np.array(["school", "health", "religious", "admin"], dtype=object)
    assert inst.seed_kind(pub, kinds, np.full(4, 10.0)).tolist() == kinds.tolist()


def test_growth_never_takes_another_customer() -> None:
    c = _cluster()
    c["klass"] = c["klass"].copy()
    c["klass"][3] = "commercial"  # B's first building is a shop: the shop stays its own
    c["homestead"] = c["homestead"].copy()
    c["homestead"][3] = ""
    got = _run(c, 30.0)
    assert got.institution[3] == -1
    # B's other house, 24 m from A's, still joins: the shop between is not a step it needs
    assert got.institution[4] == 0


def test_an_urban_seed_is_its_building_and_a_campus_takes_everything_inside() -> None:
    c = _cluster()
    c["settlement"] = np.array([2] * 7)
    urban = _run(c, 30.0)
    assert urban.institution.tolist() == [0, 0, 0, -1, -1, -1, -1]  # its homestead, no growth
    campus = np.array([shapely.box(-60, -5, 30, 25)], dtype=object)  # A and D inside
    got = _run(c, 30.0, campus_m=campus, campus_kinds=np.array(["school"], dtype=object))
    assert got.institution.tolist() == [0, 0, 0, -1, -1, -1, 0]
    assert got.by[6] == "campus" and got.role[0] == "seed"


def test_campus_kinds_from_land_use() -> None:
    sub = np.array(["education", "medical", "developed", "developed", "residential"], dtype=object)
    cls = np.array(["school", "hospital", "industrial", "commercial", "residential"], dtype=object)
    # industrial land is zoning, not a compound
    assert inst.campus_kind(sub, cls).tolist() == ["school", "health", "", "", ""]
