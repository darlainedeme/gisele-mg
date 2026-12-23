"""The household rule, the user's choice of three: homesteads, each building, or each building above
a set area, with the national check beside the last two."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block2 import household_rule as hr

ROWS = [
    {
        "iso3": "MOZ",
        "country": "Mozambique",
        "rule": "homesteads",
        "min_area_m2": "",
        "households": "7414756",
        "census_households": "7504760",
        "census_basis": "the 2017 census grown to 2025 (INE, by district)",
    },
    {
        "iso3": "MOZ",
        "country": "Mozambique",
        "rule": "buildings",
        "min_area_m2": "",
        "households": "15506973",
        "census_households": "7504760",
        "census_basis": "the 2017 census grown to 2025 (INE, by district)",
    },
    *(
        {
            "iso3": "MOZ",
            "country": "Mozambique",
            "rule": "buildings_min_area",
            "min_area_m2": str(a),
            "households": str(h),
            "census_households": "7504760",
            "census_basis": "the 2017 census grown to 2025 (INE, by district)",
        }
        for a, h in ((10, 17273594), (15, 15259527), (20, 12786074))
    ),
]


def test_the_three_rules_and_their_labels() -> None:
    assert list(hr.LABELS) == ["homesteads", "buildings", "buildings_min_area"]
    assert hr.PARAMS["household_rule"].value == "homesteads"
    assert [v for v, _ in hr.PARAMS["household_rule"].choices] == list(hr.LABELS)
    assert hr.PARAMS["household_min_area_m2"].value == 15.0
    assert "placeholder" in hr.PARAMS["household_min_area_m2"].basis


def test_an_unknown_rule_or_area_falls_back_and_says_so() -> None:
    assert hr.chosen("buildings") == ("buildings", None)
    rule, why = hr.chosen("every hut")
    assert rule == "homesteads" and why and "unknown household rule" in why
    assert hr.min_area(20) == (20.0, None)
    area, why = hr.min_area("big")
    assert area == 15.0 and why and "not an area" in why
    assert hr.min_area(-3)[0] == 15.0


def test_the_area_rule_counts_houses_and_the_small_untagged_ones() -> None:
    klass = np.array(
        ["residential", "residential", "ancillary", "ancillary", "public"], dtype=object
    )
    rule = np.array(
        ["size:small", "tag:building", "size:<15m2", "tag:building", "tag:place"], dtype=object
    )
    area = np.array([40.0, 12.0, 11.0, 30.0, 90.0])
    take, could = hr.counted(klass, rule, area, 15.0)
    assert could.tolist() == [True, True, True, False, False]  # a tagged shed never counts
    assert take.tolist() == [True, False, False, False, False]
    take, _ = hr.counted(klass, rule, area, 10.0)
    assert take.tolist() == [True, True, True, False, False]


def test_the_national_check_reads_between_the_table_areas() -> None:
    at15 = hr.national_check(ROWS, "buildings_min_area", 15.0)
    assert at15 is not None
    assert at15["households"] == 15259527 and at15["ratio"] == pytest.approx(2.033, abs=1e-3)
    mid = hr.national_check(ROWS, "buildings_min_area", 17.5)
    assert mid is not None and mid["households"] == round((15259527 + 12786074) / 2)
    old = hr.national_check(ROWS, "buildings", None)
    assert old is not None and old["ratio"] == pytest.approx(2.066, abs=1e-3)
    assert old["country"] == "Mozambique"
    assert hr.national_check((), "buildings", None) is None
    assert hr.national_check(ROWS, "buildings_min_area", None)["households"] == 15259527  # type: ignore[index]


def test_the_building_rules_warn_with_the_national_check() -> None:
    assert hr.warning("homesteads", hr.national_check(ROWS, "homesteads"), None) is None
    w = hr.warning("buildings", hr.national_check(ROWS, "buildings"), None)
    assert w is not None
    assert w.startswith(
        "Households by residential footprint (old rule: 1 per 120 m\u00b2, at least 1 and at "
        "most 4 a residential building, none in other buildings): across Mozambique"
    )
    assert "counts each residential one as at least one household" in w
    assert "15.51 million households against 7.50 million" in w and "2.07 times as many" in w
    w3 = hr.warning("buildings_min_area", hr.national_check(ROWS, "buildings_min_area", 15.0), 15.0)
    assert w3 is not None and "(under 15 m2)" in w3 and "2.03 times" in w3
    none = hr.warning("buildings", None, None)
    assert none is not None and "no national check yet" in none
    fb = hr.warning("buildings", hr.national_check(ROWS, "buildings"), None, fallback=True)
    assert fb is not None and fb.startswith("No homestead table reaches this site")
    assert "1 per 120 m\u00b2 of residential footprint" in fb and "none in other buildings" in fb
    assert "each building is a household" not in fb.lower()


def _site() -> object:
    """Five buildings with their homestead columns: a homestead of two (its head and a
    member), a head the calibration dropped, a small house no table reaches, a school."""
    import shapely

    from gisele.core.types import FeatureSet

    return FeatureSet(
        geometry=np.array([shapely.Point(i, 0) for i in range(5)], dtype=object),
        columns={
            "id": np.array(list("abcde"), dtype=object),
            "class": np.array(["residential"] * 4 + ["public"], dtype=object),
            "class_rule": np.array(["size:small"] * 4 + ["tag:school"], dtype=object),
            "area_m2": np.array([150.0, 50.0, 300.0, 12.0, 90.0]),
            "households": np.array([1, 1, 3, 1, 0], dtype=np.int64),  # 1 per 120 m2, cap 4
            "homestead_found": np.array([True, True, True, False, False]),
            "homestead": np.array(["h1", "h1", "h2", "", ""], dtype=object),
            "homestead_role": np.array(["head", "member", "head", "", ""], dtype=object),
            "homestead_households": np.array([1, 0, 0, 0, 0], dtype=np.int64),
            "homestead_dropped": np.array([False, False, True, False, False]),
            "homestead_buildings": np.array([2, 2, 1, 0, 0], dtype=np.int64),
            "homestead_area_m2": np.array([200.0, 200.0, 300.0, 0.0, 0.0]),
            "homestead_d_m": np.array([20.0, 20.0, 20.0, 0.0, 0.0]),
        },
    )


def test_block_1_counts_households_by_the_rule_chosen_here() -> None:
    """The Context page's population and consumption count the households of block 2's rule on
    the precomputed buildings, before the run's edits of buildings."""
    b = _site()
    home = hr.precomputed(b, None)
    assert home.rule == "homesteads" and home.households.tolist() == [1, 0, 0, 1, 0]
    assert home.homestead.tolist() == [True, False, False, False, False]
    each = hr.precomputed(b, {"block2.household_rule": "buildings"})
    assert each.households.tolist() == [1, 1, 3, 1, 0] and not each.homestead.any()
    area = hr.precomputed(b, {"block2.household_rule": "buildings_min_area"})
    assert area.households.tolist() == [1, 1, 1, 0, 0]
    edited = {"block2.household_rule": "buildings", "block2.household_area_m2": 100.0}
    assert hr.precomputed(b, edited).households.tolist() == [2, 1, 3, 1, 0]
    # the footprint rule's edit reaches only the buildings no homestead table reaches
    edited["block2.household_rule"] = "homesteads"
    assert hr.precomputed(b, edited).households.tolist() == [1, 0, 0, 1, 0]
    # no table reaches the site: the rule before homesteads, as block 2 does
    plain = type(b)(
        geometry=b.geometry,
        columns={k: v for k, v in b.columns.items() if not k.startswith("homestead")},
    )
    none = hr.precomputed(plain, None)
    assert none.rule == "buildings" and none.households.tolist() == [1, 1, 3, 1, 0]
