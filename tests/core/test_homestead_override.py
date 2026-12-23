"""The homestead-distance override (off by default): its settings, its rule against the national
pass's, and the live rebuild on synthetic buildings."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core.block2 import homesteads as hs
from gisele.core.block2 import household_rule as hrule
from gisele.core.types import FeatureSet

LAT0 = -12.9
K = np.cos(np.radians(LAT0))


def _squares(xy_m: list[tuple[float, float]], side: float = 4.0) -> np.ndarray:
    out = []
    for x, y in xy_m:
        x0, y0 = 40.0 + x / (hs.M_PER_DEG_LON * K), LAT0 + y / hs.M_PER_DEG_LAT
        dx, dy = side / (hs.M_PER_DEG_LON * K), side / hs.M_PER_DEG_LAT
        out.append(shapely.box(x0, y0, x0 + dx, y0 + dy))
    return np.array(out, dtype=object)


def _site(
    xy: list[tuple[float, float]],
    prefix: str = "b",
    klass: list[str] | None = None,
    settlement: list[int] | None = None,
    institution: list[str] | None = None,
    side: float = 4.0,
    area: list[float] | None = None,
) -> tuple[FeatureSet, hs.SiteHomes]:
    n = len(xy)
    g = _squares(xy, side)
    ids = np.array([f"{prefix}{i}" for i in range(n)], dtype=object)
    cols = {
        "id": ids,
        "class": np.array(klass or ["residential"] * n, dtype=object),
        "class_rule": np.array([""] * n, dtype=object),
        "households": np.ones(n),
        "area_m2": np.array(area or [side * side] * n, dtype=float),
        "settlement": np.array(settlement or [hs.RURAL] * n, dtype=np.int64),
        "institution": np.array(institution or [""] * n, dtype=object),
        "homestead_found": np.ones(n, dtype=bool),
        "homestead_d_m": np.full(n, 6.5),
        "lon": np.asarray(shapely.get_x(shapely.centroid(g))),
        "lat": np.asarray(shapely.get_y(shapely.centroid(g))),
    }
    b = FeatureSet(geometry=g, columns=cols)
    homes = hs.SiteHomes(
        found=np.ones(n, dtype=bool),
        id=np.array([f"h{i}" for i in range(n)], dtype=object),
        role=np.array(["head"] * n, dtype=object),
        households=np.ones(n, dtype=np.int64),
        dropped=np.zeros(n, dtype=bool),
        buildings=np.ones(n, dtype=np.int64),
        area=np.full(n, side * side),
        d_m=np.full(n, 6.5),
        institution=cols["institution"],
    )
    return b, homes


def _groups(homes: hs.SiteHomes) -> list[set[int]]:
    by: dict[str, set[int]] = {}
    for i, h in enumerate(homes.id.tolist()):
        if h and homes.role[i] in ("head", "member"):
            by.setdefault(h, set()).add(i)
    return sorted(by.values(), key=min)


def test_off_by_default():
    assert hs.override_distances({}) is None
    assert hs.override_distances({"block2.household_rule": "homesteads"}) is None
    assert hs.override_distances({"block2.homestead_distance_rural_m": ""}) is None


def test_settings():
    assert hs.override_distances({"block2.homestead_distance_rural_m": 16.5}) == (16.5, 16.5)
    assert hs.override_distances(
        {"block2.homestead_distance_rural_m": 16.5, "block2.homestead_distance_periurban_m": 9.5}
    ) == (16.5, 9.5)
    assert hs.override_distances({"block2.homestead_distance_periurban_m": {"value": 9.5}}) == (
        9.5,
        9.5,
    )
    with pytest.raises(ValueError, match="at most 50"):
        hs.override_distances({"block2.homestead_distance_rural_m": 0})
    with pytest.raises(ValueError, match="at most 50"):
        hs.override_distances({"block2.homestead_distance_rural_m": 60})


def test_rule_agrees_with_the_national_pass():
    dhs = pytest.importorskip("gisele.data.homesteads")
    assert hs.TINY_M2 == dhs.TINY_M2
    assert hs.LINK_MAX_M == dhs.LINK_MAX_M
    assert hs.ATTACH_MAX_M == dhs.ATTACH_MAX_M
    assert hs.CAP_BUILDINGS == dhs.CAP_BUILDINGS
    assert hs.SMALL_RULE == dhs.SIZE_RULE == hrule.SMALL_RULE
    assert not np.isfinite(dhs.CAP_ACROSS_M)


def test_chains_at_the_distance():
    # gaps of 5 m chain at 6.5 m; a gap of 14 m does not
    b, homes = _site([(0, 0), (9, 0), (18, 0), (36, 0)])
    new, check = hs.rechain(b, homes, None, 6.5, 6.5)
    assert _groups(new) == [{0, 1, 2}, {3}]
    assert int(new.households.sum()) == 2
    assert new.source == "override"
    assert check["site_buildings"] == 4 and check["households_rebuilt"] == 2
    # at 20 m all four chain
    new, _ = hs.rechain(b, homes, None, 20.0, 20.0)
    assert _groups(new) == [{0, 1, 2, 3}]


def test_cap_of_eight():
    b, homes = _site([(9 * i, 0) for i in range(10)])
    new, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    assert all(len(g) <= hs.CAP_BUILDINGS for g in _groups(new))
    assert sum(len(g) for g in _groups(new)) == 10


def test_classes_do_not_chain_together():
    b, homes = _site([(0, 0), (9, 0)], settlement=[hs.RURAL, hs.PERIURBAN])
    new, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    assert _groups(new) == [{0}, {1}]


def test_institutions_are_carved_out():
    b, homes = _site([(0, 0), (9, 0), (18, 0)], institution=["", "school-1", ""])
    new, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    assert new.role[1] == "other"
    assert _groups(new) == [{0}, {2}]


def test_outbuildings_attach():
    b, homes = _site([(0, 0), (6, 0)], area=[16.0, 4.0])  # the second is under 8 m2
    new, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    assert new.role[1] == "outbuilding"
    assert new.id[1] == new.id[0]
    assert int(new.households.sum()) == 1


def test_the_ring_joins_a_homestead_across_the_outline():
    b, homes = _site([(0, 0), (18, 0)])
    ring, _ = _site([(9, 0)], prefix="r")
    alone, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    assert _groups(alone) == [{0}, {1}]
    joined, check = hs.rechain(b, homes, ring, 6.5, 6.5)
    assert joined.id[0] == joined.id[1]
    assert check["ring_buildings"] == 1


def test_unchanged_tables_compare_equal():
    # a site whose tables already hold the rebuild's homesteads: nothing changed
    b, homes = _site([(0, 0), (40, 0)])
    first, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    again, check = hs.rechain(b, first, None, 6.5, 6.5)
    assert check["changed"] == 0
    assert check["same_homestead_and_role"] == 2
    assert np.array_equal(first.id, again.id)


# ---- the override with rule 2 and B3: block2.homestead_override_rule2
def test_rule2_is_on_by_default_and_can_be_named_off():
    assert hrule.override_rule2_on({}) is True
    assert hrule.override_rule2_on({"block2.homestead_override_rule2": False}) is False


def test_rule2_caps_a_chain_by_its_main_building():
    # ten 16 m2 huts 9 m apart: before, at most 8 a homestead (the merges stop at 5 and 5);
    # with rule 2, at most Zambezia's 4 in the 15 to 25 m2 bin
    b, homes = _site([(9 * i, 0) for i in range(10)])
    old, check_old = hs.rechain(b, homes, None, 6.5, 6.5)
    new, check = hs.rechain(b, homes, None, 6.5, 6.5, province="Zambezia", rule2=True)
    assert 4 < max(len(g) for g in _groups(old)) <= hs.CAP_BUILDINGS
    assert max(len(g) for g in _groups(new)) <= 4
    assert sum(len(g) for g in _groups(new)) == 10
    assert check["rule2"] and check["limits"]["province"] == "Zambézia"
    assert not check_old["rule2"] and check_old["limits"] is None


def test_rule2_limits_a_homestead_s_width():
    # seven 64 m2 houses 12 m apart reach 80 m across: Zambezia's 50 to 75 m2 bin allows 7
    # buildings but 57.9 m, so the chain splits; before, it stayed whole
    b, homes = _site([(12 * i, 0) for i in range(7)], side=8.0)
    old, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    new, _ = hs.rechain(b, homes, None, 6.5, 6.5, province="Zambézia", rule2=True)
    assert _groups(old) == [set(range(7))]
    assert len(_groups(new)) >= 2
    assert sum(len(g) for g in _groups(new)) == 7


def test_province_names_match_without_case_or_accents():
    from gisele.core.block2 import homestead_limits as hl

    assert hl.province_key("Zambezia") == "Zambézia"
    assert hl.province_key("cabo delgado") == "Cabo Delgado"
    assert hl.province_key(None) == hl.province_key("Atlantis") == "Mozambique"


def test_b3_s_extra_households_are_spread_again_by_roofed_area():
    # the tables gave the first homestead 3 households (2 beyond one, from the fill)
    b, homes = _site([(0, 0), (9, 0), (18, 0), (60, 0)], area=[16.0, 16.0, 16.0, 30.0])
    homes.households[0] = 3
    old, _ = hs.rechain(b, homes, None, 6.5, 6.5)
    new, check = hs.rechain(b, homes, None, 6.5, 6.5, province="Zambézia", rule2=True)
    assert int(old.households.sum()) == len(_groups(old)) == 2
    assert check["fill_extras_tables"] == 2 and check["fill_placed"] == 2
    assert int(new.households.sum()) == len(_groups(new)) + 2
    # no homestead holds more than the households the rule before homesteads gave its houses
    for g in _groups(new):
        head = next(i for i in g if new.role[i] == "head")
        assert new.households[head] <= len(g)


def test_a_district_the_fill_leaves_alone_gets_nothing_extra():
    # Cabo Delgado's homesteads hold one household each in the tables: nothing to spread
    b, homes = _site([(0, 0), (9, 0), (18, 0)])
    new, check = hs.rechain(b, homes, None, 6.5, 6.5, province="Cabo Delgado", rule2=True)
    assert check["fill_extras_tables"] == 0
    assert int(new.households.sum()) == len(_groups(new))


def test_spread_respects_room_and_weights():
    from gisele.core.block2 import homestead_limits as hl

    got, left = hl.spread(5, np.array([1.0, 1.0, 2.0]), np.array([5, 5, 1]), np.arange(3))
    assert got.tolist() == [2, 2, 1] and left == 0
    got, left = hl.spread(5, np.array([1.0, 1.0]), np.array([1, 2]), np.arange(2))
    assert got.tolist() == [1, 2] and left == 2
