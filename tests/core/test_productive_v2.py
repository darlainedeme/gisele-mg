"""Productive use v2, offline on the fixtures."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.core.block4.v2 import PRODUSE_SENTENCE
from gisele.core.block4.v2 import archetypes as arch
from gisele.core.block4.v2.engine import V2Inputs, run_v2
from gisele.core.block4.v2.placement import SiteGeometry
from gisele.core.block4.v2.scoring import Feature, score_activity
from gisele.core.block4.v2.tables import Catalogue, Criteria, load_catalogue, load_criteria
from gisele.core.pins import Pin
from gisele.data import adapters

ROOT = Path(__file__).resolve().parents[2]
SITES = json.loads((ROOT / "tests/fixtures/productive_v2_sites.json").read_text())["sites"]
RUNS = json.loads((ROOT / "tests/fixtures/productive_v2_runs.json").read_text())["sites"]
QUALITY = {"measured SSA", "reported industry", "other region", "ASSUMPTION"}


def _text(name: str) -> str:
    return next(a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == name).package_text()


@pytest.fixture(scope="module")
def cat() -> Catalogue:
    return load_catalogue(
        _text("productive_activities_v2.csv"),
        _text("productive_catalogue_v2.csv"),
        _text("productive_shapes_v2.csv"),
    )


@pytest.fixture(scope="module")
def crit() -> Criteria:
    return load_criteria(
        _text("productive_criteria_v2.csv"),
        _text("productive_weights_v2.csv"),
        _text("productive_placement_v2.csv"),
        _text("productive_archetypes_v2.csv"),
    )


def feats(raw: dict[str, Any]) -> dict[str, Feature]:
    return {k: Feature(**v) for k, v in raw.items()}


def site(n: int = 6) -> SiteGeometry:
    """A small metric site: a road through a square, a few houses and two shops."""
    poly = shapely.box(0, 0, 1000, 1000)
    x = np.linspace(100, 900, n)
    y = np.linspace(200, 800, n)
    return SiteGeometry(
        polygon=poly,
        ids=np.array([f"b{i}" for i in range(n)]),
        x=x,
        y=y,
        households=np.ones(n),
        area_m2=np.full(n, 40.0),
        commercial=np.array([i < 2 for i in range(n)]),
        dist_main_road_m=np.linspace(10, 500, n),
        roads=shapely.LineString([(0, 500), (1000, 500)]),
        fishable_water=None,
        perennial_water=None,
        landing_tags=None,
        nogo=None,
    )


def inputs(cat: Catalogue, crit: Criteria, name: str, **kw: Any) -> V2Inputs:
    r = RUNS[name]
    base: dict[str, Any] = {
        "site_id": name,
        "aoi_hash": name,
        "features": feats(r["features"]),
        "site": site(),
        "crs": "EPSG:32736",
        "catalogue": cat,
        "criteria": crit,
        "tariff_usd_kwh": r["tariff_usd_kwh"],
        "tariff_source": r["tariff_source"],
        "reference_tariffs": r["reference_tariffs"],
    }
    base.update(kw)
    return V2Inputs(**base)


# ------------------------------------------------------------------------


def test_about_thirty_activities_every_value_with_a_source(cat: Catalogue) -> None:
    assert 30 <= len(cat.activities) <= 40
    for (act, param), t in cat.params.items():
        assert t.source.strip(), (act, param)
        assert t.quality in QUALITY, (act, param)
        assert act in cat.activities or act in ("_common", "_fish", "_fallback")
    for must in (
        "cassava_grater",
        "rice_huller",
        "grain_dryer",
        "cold_room",
        "ice_maker",
        "milk_chiller",
        "egg_incubator",
        "poultry_brooder",
        "irrigation_pump",
        "water_kiosk",
        "brick_press",
        "soap_making",
        "bakery",
        "fish_dryer",
        "feed_mill",
        "sawmill",
        "mobile_money",
        "vaccine_fridge",
        "school_ict",
        "street_lighting",
        "telecom_tower",
        "mine_anchor",
        "agro_input_shop",
    ):
        assert must in cat.activities, must
    assert cat.activities["mine_anchor"].pin_only


def test_every_activity_has_its_columns(cat: Catalogue) -> None:
    for act in cat.activities:
        for p in ("window", "maturity", "three_phase", "payment_models"):
            assert cat.get(act, p) is not None, (act, p)
        if act != "mine_anchor":
            assert cat.v(act, "rated_kw") is not None, act


def test_shapes_are_a_day_and_generated_by_ramp(cat: Catalogue) -> None:
    rows = list(csv.DictReader(io.StringIO(_text("productive_shapes_v2.csv"))))
    assert {r["activity_id"] for r in rows} == set(cat.activities)
    for r in rows:
        assert r["generator"] == "rampdemand 0.5.2"
        assert abs(sum(float(r[f"h{h:02d}"]) for h in range(24)) - 1) < 1e-4
    # the bakery bakes before the morning, the street lights burn at night
    assert cat.shapes["bakery"][4:10].sum() > 0.95
    assert cat.shapes["street_lighting"][9:17].sum() == 0


def test_shapes_regenerate_byte_for_byte() -> None:
    pytest.importorskip("ramp")
    import importlib.util

    spec = importlib.util.spec_from_file_location("pc", ROOT / "library/productive_catalogue_v2.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = {
        r["activity_id"]: r for r in csv.DictReader(io.StringIO(_text("productive_shapes_v2.csv")))
    }
    for act in ("hammer_mill", "shop"):
        again = mod.ramp_shape(act, int(rows[act]["seed"]))
        assert [f"{x:g}" for x in again] == [
            f"{float(rows[act][f'h{h:02d}']):g}" for h in range(24)
        ]


# ----------------------------------------------------------------


def test_every_criterion_declares_its_function_and_source(crit: Criteria) -> None:
    for c in crit.criteria:
        assert c.function in ("ramp", "decay", "class", "flag"), c.key
        assert c.source.strip(), c.key
        allowed = (
            ("strength",)
            if c.activity_id.startswith("archetype.")
            else ("resource", "market", "demand", "constraint")
        )
        assert c.component in allowed, c.key
    for (group, wset), w in crit.weights.items():
        assert abs(w.resource + w.market + w.demand - 1) < 1e-9, (group, wset)


def test_village_processing_gates_on_households_only(crit: Criteria) -> None:
    for act in ("hammer_mill", "cassava_grater", "rice_huller", "thresher_sheller", "grain_dryer"):
        gates = {c.criterion_id for c in crit.of(act) if c.gate}
        assert gates == {"households", "protected"}, act


@pytest.mark.parametrize("name", ["village_a", "village_b"])
def test_a_criterion_weighted_zero_has_exactly_no_effect(
    cat: Catalogue, crit: Criteria, name: str
) -> None:
    f = feats(RUNS[name]["features"])
    for act in ("hammer_mill", "shop", "ice_maker", "irrigation_pump", "milk_chiller"):
        group = cat.activities[act].group
        for c in crit.of(act):
            ov = {f"criteria.{c.key}.weight": 0.0}
            zero = score_activity(act, group, crit, f, overrides=ov)
            gone = Criteria(
                crit.version,
                [x for x in crit.criteria if x.key != c.key],
                crit.weights,
                crit.placement,
                crit.archetypes,
            )
            without = score_activity(act, group, gone, f)
            assert (zero.score, zero.raw, zero.gates_passed) == (
                without.score,
                without.raw,
                without.gates_passed,
            ), c.key
            # and the feature it reads can move freely
            moved = dict(f)
            moved[c.feature] = Feature(value=1e6)
            assert score_activity(act, group, crit, moved, overrides=ov).score == zero.score, c.key


def test_a_gate_zeroes_the_score_and_keeps_the_raw(cat: Catalogue, crit: Criteria) -> None:
    f = feats(RUNS["village_a"]["features"])
    s = score_activity("ice_maker", "surplus", crit, f)
    assert not s.gates_passed and s.score == 0.0 and s.raw > 0
    assert "fishable_water" in s.failed_gates


def test_placement_puts_every_passing_candidate_on_the_map(cat: Catalogue, crit: Criteria) -> None:
    out = run_v2(inputs(cat, crit, "village_a"))
    for c in out.candidates:
        assert (c.placement is not None) == c.gates_passed


# -------------------------------------------------------------------------


def _fires(crit: Criteria, name: str) -> dict[str, bool]:
    f = feats(SITES[name]["features"])
    return {a.archetype_id: a.triggered for a in arch.evaluate(crit, f, {})}


def test_fishing_triggers_on_the_inhambane_coast(crit: Criteria) -> None:
    assert _fires(crit, "shore_village")["fishing"]


def test_fishing_triggers_on_the_lake_village(crit: Criteria) -> None:
    # no AfTS port on Lake Niassa: it holds on Overture water and a market in reach
    assert _fires(crit, "lake_village")["fishing"]


def test_fishing_does_not_trigger_50_km_from_water(crit: Criteria) -> None:
    assert SITES["inland_village"]["fishable_water_km_wide"] >= 50
    assert not _fires(crit, "inland_village")["fishing"]


def test_a_landing_tag_scores_but_never_gates(crit: Criteria) -> None:
    # these fishing places have no landing tag in OSM
    for name in ("coast_town", "beach_town", "beach_hamlet"):
        assert not SITES[name]["features"]["landing_evidence"]["value"]
        assert _fires(crit, name)["fishing"], name
    assert not any(c.feature == "landing_evidence" for c in crit.archetypes)


def test_mining_is_a_prompt_until_the_user_confirms_a_mine(crit: Criteria) -> None:
    f = feats(RUNS["village_b"]["features"])
    f["quarry_km"] = Feature(value=5.0)
    m = next(a for a in arch.evaluate(crit, f, {}) if a.archetype_id == "mining")
    assert not m.triggered and m.prompt


# -------------------------------------------------------------------


def test_village_a_three_mills_are_pinnable(cat: Catalogue, crit: Criteria) -> None:
    pins = [
        {"kind": "milling", "source": "a visit", "lon": 34.0 + 0.001 * i, "lat": -23.0}
        for i in range(3)
    ]
    out = run_v2(inputs(cat, crit, "village_a", pins=tuple(Pin(**p) for p in pins)))
    mills = [e for e in out.existing if e.status == "pinned" and e.activity_id == "hammer_mill"]
    assert len(mills) == 3
    assert all(e.lon is not None and e.tag == "user" for e in mills)
    assert len({(e.lon, e.lat) for e in mills}) == 3  # three buildings, not one point
    assert any(c.activity_id == "hammer_mill" for c in out.business_cases)


@pytest.mark.parametrize("name", ["village_a", "village_b"])
def test_the_mill_pays_back_in_6_to_12_months_or_says_why(
    cat: Catalogue, crit: Criteria, name: str
) -> None:
    out = run_v2(inputs(cat, crit, name))
    mill = next(c for c in out.business_cases if c.activity_id == "hammer_mill")
    assert mill.label == "potential"
    assert mill.payback_ref_months == (6.0, 12.0)
    inside = mill.payback_months is not None and 6 <= mill.payback_months <= 12
    if not inside:
        # the explanation the page prints: the flag, the breakeven tariff and the payback
        # at each tariff line
        assert mill.outside_ref
        assert mill.breakeven_tariff_usd_kwh is not None
        assert len(mill.payback_at_tariffs) == len(RUNS[name]["reference_tariffs"])


def test_services_report_no_profit(cat: Catalogue, crit: Criteria) -> None:
    out = run_v2(inputs(cat, crit, "village_b"))
    for c in out.business_cases:
        if c.model == "service":
            assert c.margin_usd is None and c.payback_months is None
            assert c.bill_usd_month is not None


def test_the_water_kiosk_sells_to_its_buyers_at_a_sourced_price(
    cat: Catalogue, crit: Criteria
) -> None:
    out = run_v2(inputs(cat, crit, "village_a"))
    k = next(c for c in out.business_cases if c.activity_id == "water_kiosk")
    hh = RUNS["village_a"]["features"]["households"]["value"]
    buyers = hh * cat.f("water_kiosk", "share_buying")
    use = (
        buyers
        * cat.f("_common", "persons_per_household")
        * cat.f("water_kiosk", "lpcd")
        * 365
        / 1000
    )
    assert k.production is not None and k.production <= use + 0.01
    assert "Sphere" in cat.params[("water_kiosk", "lpcd")].source
    assert "URBAN PROXY" in cat.params[("water_kiosk", "price_usd_20l")].source
    # the bill a buying household pays stays under the cap on its spending
    cap = cat.f("water_kiosk", "bill_cap_share") * cat.f(
        "water_kiosk", "household_spending_usd_month"
    )
    assert k.bill_usd_month is not None and k.bill_usd_month <= cap + 0.005  # to the cent


def test_mill_seasonality_follows_the_harvest(cat: Catalogue, crit: Criteria) -> None:
    calendar = {"zone": "southern", "harvest_months": [3, 4, 5], "source": "FEWS NET"}
    out = run_v2(inputs(cat, crit, "village_a", calendar=calendar))
    mill = next(c for c in out.business_cases if c.activity_id == "hammer_mill")
    f = mill.monthly_factor
    assert len(f) == 12 and abs(sum(f) / 12 - 1) < 1e-3
    assert f[3] > f[8]  # April above September
    assert abs(f[8] / f[3] - cat.f("hammer_mill", "offseason_factor")) < 1e-3
    sheller = next((c for c in out.business_cases if c.activity_id == "thresher_sheller"), None)
    if sheller is not None:
        assert sheller.monthly_factor[8] == 0.0
    flat = run_v2(inputs(cat, crit, "village_a"))
    assert (
        next(c for c in flat.business_cases if c.activity_id == "hammer_mill").monthly_factor == []
    )


# ------------------------------------------------------------------------ cross-cutting


def test_potential_label_and_the_produse_sentence(cat: Catalogue, crit: Criteria) -> None:
    out = run_v2(inputs(cat, crit, "village_b"))
    assert out.label == "potential"
    assert "did hardly translate into higher firm profits" in out.produse
    assert out.produse == PRODUSE_SENTENCE
    assert all(c.label == "potential" for c in out.candidates)
    assert all(b.label == "potential" for b in out.business_cases)
    assert all(ld.label == "potential" for ld in out.loads)


def test_deterministic(cat: Catalogue, crit: Criteria) -> None:
    a = run_v2(inputs(cat, crit, "village_a")).model_dump_json()
    b = run_v2(inputs(cat, crit, "village_a")).model_dump_json()
    assert a == b


def test_every_feature_carries_its_source(cat: Catalogue, crit: Criteria) -> None:
    for name in RUNS:
        for k, f in RUNS[name]["features"].items():
            if f["value"] is not None and not k.startswith("norm."):
                assert f["sources"] or f["note"], (name, k)


# ------------------------------------------------------------


def test_the_kiosk_price_carries_its_year_in_meticais_and_dollars(
    cat: Catalogue, crit: Criteria
) -> None:
    # 2014 meticais to today's with Mozambique's CPI, then at today's rate, meticais beside dollars
    mzn = cat.params[("water_kiosk", "price_mzn_20l")]
    usd = cat.params[("water_kiosk", "price_usd_20l")]
    month = mzn.unit.split("(")[1].split(")")[0]
    assert usd.unit == f"USD ({month}) per 20 L" and mzn.unit == f"MZN ({month}) per 20 L"
    assert "MZN 1.1 (2014) x Mozambique CPI" in usd.source
    assert "US CPI" not in usd.source
    for level in ("low", "central", "high"):
        m, u = mzn.at(level), usd.at(level)
        assert m is not None and u is not None
        assert 60 < m / u < 70  # today's rate, about MZN 63 per USD
    spend = cat.params[("water_kiosk", "household_spending_usd_month")]
    assert "PIP" in spend.source and "IOF 2022" in spend.source
    v = spend.at("central")
    assert v is not None and 60 < v < 150  # a median household, not the 2014/15 mean
    kiosk = next(
        c
        for c in run_v2(inputs(cat, crit, "village_a")).business_cases
        if c.activity_id == "water_kiosk"
    )
    assert f"MZN ({month}) per 20 L = " in kiosk.note and "urban proxy" in kiosk.note
    names = {ln.name for ln in kiosk.inputs}
    assert {"price_mzn_20l", "price_usd_20l", "household_spending_mzn_month"} <= names


def _found(n: int, act: str) -> list[dict[str, Any]]:
    v0 = {"shop": "retail_shop", "bar_restaurant": "bar_restaurant", "tailoring": "tailoring"}
    return [
        {"id": f"{act}{i}", "type_id": v0[act], "type_name": act, "status": "existing"}
        for i in range(n)
    ]


def test_existing_businesses_fill_a_service_market(cat: Catalogue, crit: Criteria) -> None:
    # Thirteen services tied because the households ramp saturates; the market room (1 - existing /
    # expected) separates the ones a place already has
    loads = _found(14, "shop") + _found(4, "bar_restaurant") + _found(3, "tailoring")
    out = run_v2(inputs(cat, crit, "village_b", existing=loads))
    f = out.features
    hh = float(RUNS["village_b"]["features"]["households"]["value"])
    bar_expected = hh * cat.f("bar_restaurant", "units_per_1000_households") / 1000
    assert f["room_share.bar_restaurant"].value == pytest.approx(
        max(0.0, 1 - 4 / bar_expected), abs=1e-4
    )
    assert f["room_share.shop"].value < 1.0
    assert f["room_share.bakery"].value == 1.0  # none found
    score = {c.activity_id: c.score for c in out.candidates}
    assert score["bar_restaurant"] < score["tailoring"] < score["bakery"]


def test_ties_are_marked_not_ranked_silently(cat: Catalogue, crit: Criteria) -> None:
    out = run_v2(inputs(cat, crit, "village_b"))
    by = {c.activity_id: c for c in out.candidates}
    for c in out.candidates:
        for o in c.tied_with:
            assert by[o].score == pytest.approx(c.score, abs=1e-6)
            assert c.activity_id in by[o].tied_with


def test_tree_cover_alone_cannot_rank_a_sawmill_top(cat: Catalogue, crit: Criteria) -> None:
    f = feats(RUNS["village_b"]["features"])
    f["tree_share_10km"] = Feature(value=0.9, unit="share")
    f["road_access_score"] = Feature(value=1.0, unit="score")
    f.pop("forest_licence", None)
    s = score_activity("sawmill", "surplus", crit, f)
    # no licence known: the resource term is at most a half
    assert s.components["resource"] is not None and s.components["resource"] <= 0.5 + 1e-9
    f["forest_licence"] = Feature(value=True, unit=None)
    lic = score_activity("sawmill", "surplus", crit, f)
    assert lic.score > s.score
    # a track only: the truck-road gate fails
    f["road_access_score"] = Feature(value=0.3, unit="score")
    assert "truck_road" in score_activity("sawmill", "surplus", crit, f).failed_gates


def test_a_forest_licence_pin_is_site_evidence_not_an_activity(
    cat: Catalogue, crit: Criteria
) -> None:
    pin = Pin(kind="forest_licence", source="test", lon=33.0, lat=-24.0)
    out = run_v2(inputs(cat, crit, "village_b", pins=(pin,)))
    assert not any("is not a v2 activity" in w for w in out.warnings)
    assert not any(e.activity_id == "forest_licence" for e in out.existing)


def _fish(d: float, shore: float, tag: bool, tt: float, boats: float = 30.0) -> dict[str, Feature]:
    return {
        "fishable_water_km": Feature(value=d, unit="km"),
        "shore_building_share": Feature(value=shore, unit="share"),
        "landing_tag": Feature(value=tag, unit=None),
        "tt_50k_h": Feature(value=tt, unit="h"),
        "fishing_vessels": Feature(value=boats, unit="boats"),
    }


def test_fishing_strength_tells_a_fishing_village_from_one_by_the_water(
    crit: Criteria,
) -> None:
    strong, _ = arch.strength_of(crit, "fishing", _fish(0.0, 0.7, True, 1.0))
    weak, terms = arch.strength_of(crit, "fishing", _fish(0.9, 0.0, False, 5.5))
    assert strong is not None and weak is not None and strong > weak + 0.4
    assert {t["criterion_id"] for t in terms} == {"water", "shore", "landing", "market", "size"}
    norms = {"strengths": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9], "source": "test"}
    assert arch.national_rank(strong, norms)["band"] == "strong"
    assert arch.national_rank(weak, norms)["band"] == "weak"
    assert arch.national_rank(0.55, norms)["share_below"] == pytest.approx(5 / 9, abs=1e-4)


def test_the_archetype_result_carries_strength_and_rank(cat: Catalogue, crit: Criteria) -> None:
    norms = {"fishing": {"strengths": [0.2, 0.5, 0.8], "source": "test"}}
    out = run_v2(inputs(cat, crit, "village_b", strength_norms=norms))
    fishing = next(a for a in out.archetypes if a.archetype_id == "fishing")
    assert fishing.strength_basis.startswith("the weighted mean of its strength terms")
    assert fishing.national is not None and fishing.national["n"] == 3
    trading = next(a for a in out.archetypes if a.archetype_id == "trading_centre")
    assert trading.strength_basis == "the mean score of its member activities"
    assert trading.national is None


def test_the_known_fishing_places_rank_as_the_evidence_reads(crit: Criteria) -> None:
    # the lake village (a landing tag, two thirds of its buildings on the shore) and the shore
    # village (95% on the shore) read stronger than the beach town, 590 m from the water with none
    # on the shore
    s = {
        name: arch.strength_of(crit, "fishing", feats(SITES[name]["features"]))[0]
        for name in ("lake_village", "shore_village", "beach_town", "inland_village")
    }
    assert s["lake_village"] > s["beach_town"] and s["shore_village"] > s["beach_town"]
    assert s["inland_village"] < s["beach_town"]


def test_a_small_spot_by_the_water_is_not_a_strong_fishing_place(crit: Criteria) -> None:
    # A 27-building spot ranked third; size now counts
    big, _ = arch.strength_of(crit, "fishing", _fish(0.1, 0.5, True, 0.8, boats=30.0))
    small, _ = arch.strength_of(crit, "fishing", _fish(0.1, 0.5, True, 0.8, boats=1.8))
    assert big is not None and small is not None and big - small > 0.15


def test_fish_volume_follows_the_settlements_households(cat: Catalogue, crit: Criteria) -> None:
    from gisele.core.block4.v2 import business
    from gisele.core.block4.v2.engine import derived

    def case(act: str, hh: float) -> business.BusinessCase:
        f = feats(RUNS["village_a"]["features"])
        f["households"] = Feature(value=hh, unit="households")
        return business.build(cat, act, derived(cat, f), 0.38, "central", {}, {})

    small, large = case("ice_maker", 20), case("ice_maker", 200)
    assert "boats from the settlement's households" in small.note
    assert small.production is not None and large.production is not None
    assert large.production == pytest.approx(10 * small.production, rel=1e-3) or (
        large.binding == "capacity"
    )
    assert (
        case("cold_room", 200).production
        == pytest.approx(10 * case("cold_room", 20).production, rel=1e-3)
        or case("cold_room", 200).binding == "capacity"
    )
    boats = 200 * cat.f("_common", "persons_per_household") / cat.f("_fish", "people_per_vessel")
    assert boats == pytest.approx(200 * 4.4 / 42, rel=1e-6)
    assert "Medard" in cat.params[("_fish", "people_per_vessel")].source


def test_the_ice_machines_price_is_a_flagged_placeholder(cat: Catalogue) -> None:
    capex = cat.params[("ice_maker", "capex_usd")]
    assert capex.quality == "ASSUMPTION"
    assert "PLACEHOLDER, not a source" in capex.source
    assert "needs an installed-cost source" in capex.source
    cap = cat.params[("ice_maker", "capacity_kg_day")]
    assert cap.at("low") == 25 and capex.at("low") == 200  # NREL18's freezer, one machine


def test_the_fish_dryer_shows_use_and_bill_not_an_invented_revenue(
    cat: Catalogue, crit: Criteria
) -> None:
    out = run_v2(inputs(cat, crit, "village_b"))
    d = next((c for c in out.business_cases if c.activity_id == "fish_dryer"), None)
    if d is None:
        from gisele.core.block4.v2 import business

        d = business.build(
            cat, "fish_dryer", feats(RUNS["village_b"]["features"]), 0.38, "central", {}, {}
        )
    assert d.revenue_usd is None and d.margin_usd is None and d.payback_months is None
    assert d.bill_usd_month is not None and "no sourced drying fee" in d.note
    assert ("_fish", "drying_fee_usd_kg") not in cat.params


def test_block_2s_household_size_takes_the_catalogues_4_4(cat: Catalogue, crit: Criteria) -> None:
    """The persons per household block 2 resolved replaces the catalogue's
    _common.persons_per_household (4.4, an ASSUMPTION "until block 2's own figure is read") in the
    fishing boats and the water kiosk, at every level, with its source and tag; with no record the
    catalogue's stays, so v2 is as before."""
    from gisele.core import household_size as hsz
    from gisele.core.block4.v2.engine import with_household_size
    from gisele.core.types import Tag

    size = hsz.PersonsPerHousehold(
        value=3.92631056,
        tag=Tag.MEASURED,
        switch=hsz.CENSUS,
        basis="census",
        level="district",
        area="Chigubo",
        residence_basis="all",
        requested_residence="rural",
        source="INE 2017 census",
    )
    swapped = with_household_size(cat, size)
    for level in ("low", "central", "high"):
        assert swapped.f("_common", "persons_per_household", level) == 3.92631056  # type: ignore[arg-type]
    assert cat.f("_common", "persons_per_household") == 4.4  # the catalogue itself is untouched
    assert with_household_size(cat, None) is cat
    before = run_v2(inputs(cat, crit, "village_a"))
    assert run_v2(inputs(cat, crit, "village_a", household_size=None)) == before
    after = run_v2(inputs(cat, crit, "village_a", household_size=size))
    hh = RUNS["village_a"]["features"]["households"]["value"]
    assert after.features["fishing_vessels"].value == round(hh * 3.92631056 / 42.0, 3)
    assert before.features["fishing_vessels"].value == round(hh * 4.4 / 42.0, 3)
    k0 = next(c for c in before.business_cases if c.activity_id == "water_kiosk")
    k1 = next(c for c in after.business_cases if c.activity_id == "water_kiosk")
    line = next(ln for ln in k1.inputs if ln.name == "_common.persons_per_household")
    assert line.value == 3.92631056 and line.quality == "measured"
    assert line.source.startswith("block 2's persons per household: Chigubo")
    old = next(ln for ln in k0.inputs if ln.name == "_common.persons_per_household")
    assert old.value == 4.4 and old.quality == "ASSUMPTION"
    if k0.binding == k1.binding == "demand":
        assert k1.production == pytest.approx(k0.production * 3.92631056 / 4.4, rel=1e-3)
    # one placeholder fewer where the kiosk read the catalogue's assumption
    assert after.placeholders == before.placeholders - 1
