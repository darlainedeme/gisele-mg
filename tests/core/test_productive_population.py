"""The population plan's denominator, single envelope and deterministic activity mix."""

import math

import numpy as np
import pytest

from gisele.api.runner import RunParams
from gisele.core.block4 import population as p
from gisele.core.block4.productive import logistic_ramp


def test_defaults_and_true_are_the_same_run() -> None:
    # the population plan is on by default: an explicit on is the run with the switch absent, and an
    # explicit off keeps its plain False (its other edits go with it)
    assert RunParams().model_dump() == RunParams(assumptions={p.SWITCH: True}).model_dump()
    off = RunParams(
        assumptions={p.SWITCH: False, "block4.productive_dropped_placements": ["unused"]}
    )
    assert off.assumptions == {p.SWITCH: False}
    assert p.is_on({}) and not p.is_on(off.assumptions)
    # the default yields where it cannot apply: productive use v2 not on
    assert RunParams(productive_v2="off").assumptions == {p.SWITCH: False}
    assert p.PARAMS["productive_users_per_100_households"].value == {
        "low": 5,
        "central": 8,
        "high": 15,
    }


@pytest.mark.parametrize("value", ["false", 1, "on", None])
def test_switch_is_strict(value: object) -> None:
    with pytest.raises(ValueError, match="must be true or false"):
        RunParams(assumptions={p.SWITCH: value})


def test_one_total_and_entrepreneurs_never_added_on_top() -> None:
    rows = p.counts(1000, 8, [1, 3, 5, 20], 3, 1.0, 3)
    assert rows["1"]["target"] < rows["3"]["target"] < rows["20"]["target"] == 80
    for row in rows.values():
        assert row["target"] == row["found"] + row["added"]
        assert row["found"] == 3
        assert row["added"] >= 0
    # a share of every user asks for all 80, but only the added shop places can give them:
    # the found businesses' places are never taken
    assert rows["20"]["half"] == 80
    places = [(f"p{i}", "shop") for i in range(77)]
    homes, firms = p.split(places, rows["20"]["added"], rows["20"]["half"], set())
    assert len(homes) == 77 and firms == []


def test_household_entrepreneurs_are_half_of_the_users_by_default() -> None:
    """Half of the population plan's productive users run from their homes, inside the total, never
    on top; the source and line are on the value."""
    share = p.PARAMS["household_entrepreneur_share"]
    assert share.value == 0.5 and share.tag.value == "proxy"
    assert share.sources == (p.CENSUS_HOME_SHOPS, p.HOME_SHARE, p.SHOPS_RULING)
    for part in (
        "Tanzania Building Census 2022",
        "tables 2.4 and 2.5",
        "242,259",
        "486,017",
        "49.8%",
        "March 2024",
    ):
        assert part in p.CENSUS_HOME_SHOPS
    line = (
        "About half of rural productive buildings are homes with a shop (Tanzania's 2022 "
        "census); no study gives this for Mozambique. Check it on the field visit."
    )
    assert line == p.ENTREPRENEURS_LINE and line in share.basis and line in p.ENTREPRENEURS_NOTE
    rows = p.counts(1000, 8, [1, 3, 5, 20], 3, 0.5, 3)
    for row in rows.values():
        assert row["found"] + row["added"] == row["target"]
        # half of all the users, found and added, rounded half up
        assert row["half"] == math.floor(0.5 * row["target"] + 0.5)
    assert rows["20"] == {"found": 3, "added": 77, "half": 40, "target": 80}
    # the same total at any share: entrepreneurs take places inside it
    none = p.counts(1000, 8, [1, 3, 5, 20], 3, 0.0, 3)
    for year, row in rows.items():
        assert none[year]["half"] == 0
        assert none[year]["target"] == row["target"]
        assert none[year]["added"] == row["added"]


LEAD_SHOP_LIKE = {
    "shop": "shop",
    "retail": "retail_shop",
    "phone charging": "phone_charging",
    "tailoring": "tailoring",
    "barber": "barber",
    "hair salon": "hair_salon",
    "mobile money": "mobile_money",
}
LEAD_BUSINESSES = {
    "brick press": "brick_press",
    "bakery": "bakery",
    "welding": "welding",
    "milling": "hammer_mill",
    "bar or restaurant": "bar_restaurant",
    "freezers": "chest_freezer",
    "incubators": "egg_incubator",
    "brooders": "poultry_brooder",
    "soap": "soap_making",
    "cinema": "cinema_tv",
    "agro-input shops": "agro_input_shop",
}


def test_the_shop_like_places() -> None:
    from gisele.data import adapters

    table = next(
        a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == "productive_catalogue_v2.csv"
    )
    catalogue = {line.split(",", 1)[0] for line in table.package_text().splitlines()[1:]}
    assert set(LEAD_SHOP_LIKE.values()) == p.SHOP_LIKE
    # v2's ids, with block 4's own id for a retail shop, which found businesses carry
    assert p.SHOP_LIKE - catalogue == {"retail_shop"}
    assert set(LEAD_BUSINESSES.values()) <= catalogue
    assert not p.SHOP_LIKE & set(LEAD_BUSINESSES.values())
    # carpentry, which the ruling does not name, keeps its places (a workshop with machines)
    assert "carpentry" in catalogue and "carpentry" not in p.SHOP_LIKE
    # the note names the types, so the reading shows wherever the class or its share shows
    for words in (
        "shop or retail, phone charging, tailoring, barber, hair salon and mobile money",
        "Brick presses, bakeries, welding, milling, bars and restaurants, freezers, "
        "incubators, brooders, soap, cinemas, agro-input shops and carpentry keep their "
        "places as businesses",
        "Where the shop-like places are fewer than half, the entrepreneurs stop at their count",
    ):
        assert words in p.SHOPS_LINE
    assert p.SHOPS_LINE in p.ENTREPRENEURS_NOTE
    assert p.SHOPS_LINE in p.PARAMS["household_entrepreneur_share"].basis
    assert p.SHOPS_RULING in p.PARAMS["household_entrepreneur_share"].sources


def test_entrepreneurs_come_only_from_shop_like_places_and_machines_keep_theirs() -> None:
    places = [
        ("a", "shop"),
        ("b", "brick_press"),
        ("c", "phone_charging"),
        ("d", "bakery"),
        ("e", "tailoring"),
        ("f", "welding"),
        ("g", "barber"),
        ("h", "carpentry"),
        ("i", "hair_salon"),
        ("j", "agro_input_shop"),
        ("k", "mobile_money"),
        ("l", "shop"),
    ]
    homes, firms = p.split(places, 12, 4, set())
    # the first shop-like places in placement order, so the half is met
    assert homes == ["a", "c", "e", "g"]
    assert firms == ["b", "d", "f", "h", "i", "j", "k", "l"]
    machines = {uid for uid, act in places if act not in p.SHOP_LIKE}
    assert machines <= set(firms)
    # only the year's added places count; nested from year to year
    early, early_firms = p.split(places, 5, 2, set())
    assert early == ["a", "c"] and early_firms == ["b", "d", "e"]
    assert set(early) <= set(homes)
    # a share of 0 makes every place a business
    assert p.split(places, 12, 0, set()) == ([], [uid for uid, _ in places])


def test_the_cap_at_the_shop_like_places_and_its_note() -> None:
    places = [("a", "shop"), ("b", "brick_press"), ("c", "barber"), ("d", "bakery")]
    # half of 4 found and 4 added is 4, but only 2 of the added places are shop-like
    rows = p.counts(100, 8, [1, 5], 4, 0.5, 3)
    assert rows["5"] == {"found": 4, "added": 4, "half": 4, "target": 8}
    homes, firms = p.split(places, 4, rows["5"]["half"], set())
    assert homes == ["a", "c"] and firms == ["b", "d"]
    by_year = {
        "1": {"entrepreneurs": 1, "half": 3},
        "2": {"entrepreneurs": 2, "half": 4},
        "3": {"entrepreneurs": 2, "half": 4},
        "4": {"entrepreneurs": 4, "half": 4},
        "5": {"entrepreneurs": 2, "half": 4},
    }
    assert p.cap_note(by_year) == (
        "Capped at the shop-like places: 1 of the half (3) in year 1; "
        "2 of the half (4) in years 2 to 3; 2 of the half (4) in year 5."
    )
    assert p.cap_note({"1": {"entrepreneurs": 3, "half": 3}}) == ""


def test_a_dropped_place_is_neither_an_entrepreneur_nor_a_business() -> None:
    places = [("a", "shop"), ("b", "welding"), ("c", "shop"), ("d", "tailoring")]
    homes, firms = p.split(places, 4, 2, {"a", "b"})
    assert homes == ["c", "d"] and firms == []
    assert p.split(places, 4, 1, {"a"}) == (["c"], ["b", "d"])


@pytest.mark.parametrize("value", [-0.1, 1.5, float("nan"), True, "half"])
def test_the_entrepreneur_share_is_a_share(value: object) -> None:
    with pytest.raises(ValueError, match="household_entrepreneur_share"):
        RunParams(assumptions={p.SWITCH: True, "block4.household_entrepreneur_share": value})


def test_off_drops_the_share_and_the_count_note_says_it_is_held_from_year_5() -> None:
    assert (
        RunParams(
            assumptions={p.SWITCH: False, "block4.household_entrepreneur_share": 0.3}
        ).model_dump()
        == RunParams(assumptions={p.SWITCH: False}).model_dump()
    )
    held = "held from year 5: the model has no household growth yet"
    assert held in p.NOTE and held in p.PARAMS["productive_users_per_100_households"].basis


def test_no_settlement_size_gradient_and_found_users_are_not_erased() -> None:
    for households in [100, 500, 2000]:
        row = p.counts(households, 8, [20], 0, 0.5, 3)["20"]
        assert row["target"] / households == 0.08
    # the found businesses above the envelope stay businesses: no added place, no entrepreneur
    row = p.counts(10, 5, [1, 5], 4, 0.5, 3)["5"]
    assert row == {"found": 4, "added": 0, "half": 2, "target": 4}
    assert p.split([("a", "shop")], row["added"], row["half"], set()) == ([], [])


def test_mix_is_proportional_nested_and_capacity_limited() -> None:
    weights = {"shop": 75, "tailor": 25}
    locations = {a: [(f"b{i:03}", 1 - i / 200) for i in range(120)] for a in weights}
    order = p.allocate(weights, locations, 100, set())
    acts = [a for a, _ in order]
    assert acts.count("shop") == 75 and acts.count("tailor") == 25
    assert order[:20] == p.allocate(weights, locations, 20, set())
    assert len(p.allocate(weights, locations, 200, set())) == 120
    assert order == p.allocate(dict(reversed(list(weights.items()))), locations, 100, set())
    assert len({b for _, b in order}) == 100


def test_placement_takes_the_best_free_location_and_preserves_found_buildings() -> None:
    locations = {"shop": [("zero", 0), ("best", 0.9), ("second", 0.7), ("third", 0.4)]}
    assert p.allocate({"shop": 1}, locations, 5, {"best"}) == [
        ("shop", "second"),
        ("shop", "third"),
    ]


@pytest.mark.parametrize(
    "rates",
    [
        {"low": -1, "central": 8, "high": 15},
        {"low": 9, "central": 8, "high": 15},
        {"low": 5, "central": float("nan"), "high": 15},
        {"central": 8},
    ],
)
def test_invalid_ranges_are_refused(rates: dict) -> None:
    with pytest.raises(ValueError, match=r"productive.user"):
        RunParams(assumptions={p.SWITCH: True, p.KEYS[1]: rates})


def test_alternative_count_switches_cannot_both_apply() -> None:
    with pytest.raises(ValueError, match="alternative counts"):
        RunParams(assumptions={p.SWITCH: True, "block4.candidates_realised": "on"})
    with pytest.raises(ValueError, match="requires productive_v2"):
        RunParams(productive_v2="none", assumptions={p.SWITCH: True})
    params = RunParams(assumptions={p.SWITCH: True, "block4.candidates_realised": {"value": "off"}})
    assert "block4.candidates_realised" not in params.assumptions


@pytest.mark.parametrize(("key", "value"), [("logistic_years", 0), ("lever2_share", 1.1)])
def test_enabled_uptake_bounds(key: str, value: float) -> None:
    with pytest.raises(ValueError, match=key):
        RunParams(assumptions={p.SWITCH: True, f"block4.{key}": value})


def test_sources_carry_the_citations() -> None:
    # Each source names its pinpoint
    cited = p.PARAMS["productive_users_per_100_households"].sources
    assert cited == p.SOURCES and len(cited) == 4
    for pin, source in zip(
        (
            ("NBS and OCGS, March 2024", "tables 2.4 and 2.5"),
            ("Come Zebra et al. 2026", "sections 2.1 and 2.2"),
            ("AMDA 2024", "p. 61"),
        ),
        cited,
        strict=False,
    ):
        assert all(part in source for part in pin), source


def test_year_five_meets_the_target_and_later_years_follow_the_households() -> None:
    # The target scales with each year's households, year 5 meets it, earlier years ramp from the
    # businesses found toward it
    years = list(range(1, 21))
    growing = {y: 400 * 1.03 ** (y - 1) for y in years}  # block 3's yearly households
    households = p.households_by_year(408.0, growing, years)
    assert households[1] == 408.0
    assert households[20] == pytest.approx(408 * 1.03**19)
    rows = p.counts(households, 8, years, 6, 0.0, 3)
    assert p.TARGET_YEAR == 5
    assert rows["5"]["target"] == math.floor(households[5] * 8 / 100 + 0.5)
    assert rows["20"]["target"] == math.floor(households[20] * 8 / 100 + 0.5)
    assert rows["20"]["target"] != rows["5"]["target"]
    assert rows["1"]["target"] < rows["3"]["target"] < rows["5"]["target"]
    # before year 5 the ramp heads for year 5's target, as before the ruling
    ramp = logistic_ramp(np.asarray([1, 3]), 3)
    for year, share in zip((1, 3), ramp, strict=True):
        extra = math.floor((households[5] * 8 / 100 - 6) * float(share) + 0.5)
        assert rows[str(year)]["target"] == 6 + extra


def test_a_flat_household_series_keeps_block_2s_count_every_year() -> None:
    years = [1, 5, 20]
    flat = p.households_by_year(408.0, dict.fromkeys(years, 397.0), years)
    assert flat == dict.fromkeys(years, 408.0)
    assert p.counts(flat, 8, years, 6, 0.5, 3) == p.counts(408.0, 8, years, 6, 0.5, 3)
    # no series at all: block 2's count, no growth assumed
    assert p.households_by_year(408.0, {}, years) == dict.fromkeys(years, 408.0)
