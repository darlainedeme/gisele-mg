"""On the hand-built seasonal residues the gasifier fails on storage at the shed's USD
125 a m2 and is built at USD 20."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest

from gisele.core.block6 import biomass_store as st
from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import supply as s6
from tests.core.test_block6_biomass_supply import CATALOGUE, P, _inputs, num, residues
from tests.core.test_block6_residue_season import seasonal

ON = {"block6.biomass_units": True, "block6.biomass_floor_credit": False}
# E3's clock: the pages keep the days' choice and leave the full year's candidates with their stores
# to the check after them, or run them with the switch on. With whole generator units off, the
# switch's search ranks as the pages' does, so the tests of the full year's comparison read it in
# seconds
FULL = {**ON, "block6.biomass_search_whole_units": True, "block6.genset_units": False}
TABLE = [0.0, *[kw for kw in bs.UNITS_KWE["residues"] if kw <= float(P["biomass_max_kw"])]]


def residues_only() -> bs.BiomassInputs:
    return bs.BiomassInputs(fuels=(seasonal().fuels[0],), note="the seasonal residues alone")


def _full(**edits: object) -> s6.SupplyResult:
    return s6.run_supply(
        _inputs(
            resolution="full", biomass=residues_only(), lite=True, assumptions={**FULL, **edits}
        )
    )


@pytest.fixture(scope="module")
def full() -> s6.SupplyResult:
    return _full()


@pytest.fixture(scope="module")
def cheap() -> s6.SupplyResult:
    """The same run with the shed at USD 20 a m2, a known answer that builds the gasifier."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(st.FORMS, "shed", replace(st.FORMS["shed"], usd_m2=20.0))
        return _full()


@pytest.fixture(scope="module")
def both_cheap() -> s6.SupplyResult:
    """Both routes on the full year with the shed at USD 20 a m2, so combinations carrying a
    gasifier price its loose store."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(st.FORMS, "shed", replace(st.FORMS["shed"], usd_m2=20.0))
        return s6.run_supply(
            _inputs(resolution="full", biomass=seasonal(), lite=True, assumptions=FULL)
        )


def units(r: s6.SupplyResult) -> dict:  # type: ignore[type-arg]
    u = r.biomass["units"]
    assert isinstance(u, dict)
    return u


def test_the_pages_search_counts_every_solve_and_names_each_skip(full: s6.SupplyResult) -> None:
    """E3: the search ranks on the LP's own objective with the generator continuous, so the shared
    count search's two grounds hold. Every size of the table and zero is listed, each solved or
    skipped on a named ground, the solved ones in order of cost, and the count is every solve: the
    relaxed one, each solved size and the full year's candidates."""
    u = units(full)
    assert full.status == "computed", full.message
    assert u["ranking"] == s6.BIOMASS_RANK_LP
    # on the LP's own objective both grounds hold
    assert u["search"] == "on_both_grounds"
    assert u["search_basis"] == s6.BIOMASS_SEARCH_SCOPE["on_both_grounds"]
    days = u["days"]
    assert sorted(d["kw"]["residues"] for d in days) == TABLE
    assert {d["ground"] for d in days} <= {"zero", "solved", "bound", "convexity"}
    solved = [d for d in days if d["no_store_usd"] is not None]
    assert [d["no_store_usd"] for d in solved] == sorted(d["no_store_usd"] for d in solved)
    assert all(d["ground"] in ("bound", "convexity") for d in days if d not in solved)
    assert u["sizes_kwe"] == {"residues": TABLE[1:]}
    assert u["solves"] == 1 + len(solved) + len(u["full_year"])
    assert full.timings["biomass_search_s"] > 0


def _pair(biomass: bs.BiomassInputs, **edits: object) -> tuple[dict, dict]:
    """The pages' pruned search and every combination (`_biomass_every`, swapped in for the
    pruned search), both with the generator continuous, so both rank on the same cost and only
    the pruning differs."""
    a = {**ON, "block6.genset_units": False, **edits}
    pages = units(s6.run_supply(_inputs(biomass=biomass, assumptions=a)))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            s6,
            "_biomass_pruned",
            lambda pools, sizes, cap, relaxed, cost_of, days, rank: s6._biomass_every(
                pools, sizes, cost_of
            ),
        )
        every = units(s6.run_supply(_inputs(biomass=biomass, assumptions=a)))
    return pages, every


def _key(d: dict) -> tuple[tuple[str, float], ...]:
    return tuple(sorted((k, float(v)) for k, v in d["kw"].items()))


@pytest.mark.parametrize(
    "gasifier_usd_kw",
    [500.0, None, 6_000.0],
    ids=["cheap gasifier", "central", "dear gasifier"],
)
def test_the_pruned_search_matches_every_combination_on_its_own_ranking(
    gasifier_usd_kw: float | None,
) -> None:
    edits = {} if gasifier_usd_kw is None else {"block6.gasifier_genset_usd_kw": gasifier_usd_kw}
    pages, every = _pair(seasonal(), **edits)
    assert pages["chosen"] == every["chosen"]
    # an infeasible candidate's cost is written as None, on either side
    found = {_key(d): d["no_store_usd"] for d in every["days"]}
    best = min(v for v in found.values() if v is not None)
    for d in pages["days"]:
        if d["ground"] in ("bound", "convexity"):
            assert d["no_store_usd"] is None
            assert found[_key(d)] is None or found[_key(d)] >= best - 0.01
        elif d["no_store_usd"] is not None:
            assert d["no_store_usd"] == pytest.approx(found[_key(d)], abs=0.01)
    assert min(d["no_store_usd"] for d in pages["days"] if d["no_store_usd"] is not None) == (
        pytest.approx(best, abs=0.01)
    )
    assert sorted(map(_key, pages["days"])) == sorted(map(_key, every["days"]))
    # every solve counted: the relaxed one, each gasifier size relaxed with the biogas plant
    # free (zero included), and each candidate solved; every combination solves each once
    solved = sum(d["ground"] in ("zero", "solved") for d in pages["days"])
    assert pages["solves"] == 1 + len(TABLE) + solved
    assert every["solves"] == 1 + len(every["days"])


def test_the_full_year_prices_each_candidates_own_store(full: s6.SupplyResult) -> None:
    """Each full-year candidate's dispatch is repriced three ways with no extra solve: the
    loose store (the default), the baled store with its baling and no store; zero buys none,
    and a store is never below the seven-day floor."""
    u = units(full)
    rows = {r["kw"]["residues"]: r for r in u["full_year"]}
    assert 0.0 in rows and any(kw > 0 for kw in rows)
    zero = rows[0.0]
    assert zero["loose"]["area_m2"]["shed"] == 0 and zero["loose"]["usd"]["shed"] == 0.0
    assert zero["loose_usd"] == zero["baled_usd"] == zero["no_store_usd"]
    markup = s6.prices(CATALOGUE, P).markup
    for kw, r in rows.items():
        if kw <= 0:
            continue
        loose, baled = r["loose"], r["baled"]
        assert loose["stored"] == "loose" and baled["stored"] == "baled"
        assert loose["area_m2"]["shed"] >= st.area_m2(loose["week_m3"], st.FORMS["shed"])
        assert loose["area_m2"]["shed"] > baled["area_m2"]["shed"]
        assert loose["baling_usd_year"] == 0.0 and baled["baling_usd_year"] > 0.0
        assert r["loose_usd"] - r["no_store_usd"] == pytest.approx(
            loose["usd"]["shed"] * markup, abs=0.02
        )
        assert r["baled_usd"] > r["no_store_usd"]


def test_the_record_states_the_markup_the_record_streams_and_the_weeks_tag(
    full: s6.SupplyResult,
) -> None:
    b = units(full)["store_basis"]
    assert b["markup"] == pytest.approx(s6.prices(CATALOGUE, P).markup, abs=1e-6)
    assert round(b["markup"], 2) == 1.33
    assert b["markup_basis"] == st.MARKUP_BASIS
    assert b["record_streams"]["densities_kg_m3"] == {"husks": 100.0, "cobs": 150.0, "chips": 200.0}
    assert b["week"] == {"days": 7, "tag": "D", "basis": st.WEEK_BASIS}


def test_at_the_sheds_price_the_gasifier_fails_on_storage(full: s6.SupplyResult) -> None:
    """It wins with no store and loses with the baled store: the label says so, nothing is
    built, no store is billed and the page carries the baled caveat."""
    u = units(full)
    gas = u["labels"]["residues"]
    assert gas["label"] == "fails_on_storage" and gas["basis"] == "the full year"
    assert gas["caveat"] == st.BALED_CAVEAT
    assert u["labels"]["dung"]["label"] == "no_fuel"
    assert u["labels"]["dung"]["basis"] == "block 5's reading"
    assert u["chosen"] == {"residues": 0.0} and "store_bought" not in u
    assert num(full.sizes["gasifier_kw"]) == 0.0
    assert u["store_basis"]["lp"] == st.LP_BEFORE_STORE


def test_a_cheap_store_builds_the_gasifier_and_bills_its_store(cheap: s6.SupplyResult) -> None:
    """At USD 20 a m2 the loose store's complete cost beats zero: the gasifier is built at its
    table size, held at it, and the store its own full-year dispatch fills is the one billed."""
    u = units(cheap)
    assert u["labels"]["residues"]["label"] == "built"
    kw = u["chosen"]["residues"]
    assert kw in TABLE[1:]
    assert num(cheap.sizes["gasifier_kw"]) == pytest.approx(kw, abs=1e-9)
    row = next(r for r in u["full_year"] if r["kw"]["residues"] == kw)
    bought = u["store_bought"]
    assert bought["area_m2"] == row["loose"]["area_m2"]["shed"]
    assert bought["usd_m2"] == 20.0 and bought["usd"] == pytest.approx(bought["area_m2"] * 20.0)
    assert bought["npc_usd"] == pytest.approx(row["loose_usd"] - row["no_store_usd"], abs=0.02)
    assert "provisional" in bought["basis"]


def test_the_representative_days_cannot_price_a_store() -> None:
    """The days hold no stock: the store reads not evaluated and so does the gasifier's label; the
    units are still held at the days' best."""
    r = s6.run_supply(_inputs(biomass=residues_only(), assumptions=ON))
    u = units(r)
    assert u["resolution"] == "the representative days" and u["store"] == st.DAYS_NOT_EVALUATED
    assert u["full_year"] == []
    assert u["labels"]["residues"]["label"] == "not_evaluated"
    assert num(r.sizes["gasifier_kw"]) == pytest.approx(u["chosen"]["residues"], abs=1e-9)


def test_a_route_the_lp_leaves_at_zero_fails_before_storage() -> None:
    """At USD 50,000 a kW the relaxed LP takes no gasifier and a fully priced zero beats every
    size with no store: label 2 with its reason, the LP's zero recorded beside it."""
    r = s6.run_supply(
        _inputs(
            biomass=residues_only(),
            assumptions={**ON, "block6.gasifier_genset_usd_kw": 50_000.0},
        )
    )
    gas = units(r)["labels"]["residues"]
    assert gas["label"] == "fails_before_storage" and gas["reason"] == "zero_wins"
    assert gas["lp_zero"] is True and gas["relaxed_kw"] == 0.0
    assert units(r)["chosen"] == {"residues": 0.0}


def test_with_the_seasonal_limit_off_the_page_says_why_the_full_year_builds_no_gasifier() -> None:
    """The days, which rank with no store, choose a gasifier; the full year builds none. Both labels
    say why in the same words."""
    annual = bs.BiomassInputs(fuels=(residues(150_000.0),), note="an annual budget, no season")
    days = units(s6.run_supply(_inputs(biomass=annual, assumptions=ON)))
    year = units(
        s6.run_supply(_inputs(resolution="full", biomass=annual, lite=True, assumptions=FULL))
    )
    # the pages on the full year (E3's clock) keep to the same rule: no ledger, no gasifier
    pages = units(
        s6.run_supply(_inputs(resolution="full", biomass=annual, lite=True, assumptions=ON))
    )
    assert days["chosen"]["residues"] > 0
    assert year["chosen"] == {"residues": 0.0} and "store_bought" not in year
    assert pages["chosen"] == {"residues": 0.0} and "store_bought" not in pages
    for u in (days, year, pages):
        gas = u["labels"]["residues"]
        assert gas["label"] == "not_evaluated" and gas["reason"] == "no_ledger"
        assert gas["reason_text"] == st.NOT_EVALUATED_REASONS["no_ledger"]
    assert year["labels"]["residues"]["basis"] == "the full year"
    built = [r for r in year["full_year"] if r["kw"]["residues"] > 0]
    assert built and all(r["store_reason"] == st.NO_LEDGER for r in built)


def test_the_biogas_label_prices_both_sides_with_the_gasifiers_store(
    both_cheap: s6.SupplyResult,
) -> None:
    """So the label reads "built" only where the best combination with biogas, store included, beats
    the best without, and never while 0 kWe is chosen."""
    u = units(both_cheap)
    assert both_cheap.status == "computed", both_cheap.message
    rows = u["full_year"]

    def cost(r: dict) -> float:
        return float(r["loose_usd"] if r["loose_usd"] is not None else r["no_store_usd"])

    with_dung = [cost(r) for r in rows if r["kw"].get("dung", 0.0) > 0]
    without = [cost(r) for r in rows if r["kw"].get("dung", 0.0) <= 0]
    biogas = u["labels"]["dung"]
    assert biogas["label"] in st.BIOGAS_LABELS
    if with_dung and without:
        assert biogas["basis"] == "the full year"
        assert (biogas["label"] == "built") == (min(with_dung) < min(without))
    assert (biogas["label"] == "built") == (u["chosen"].get("dung", 0.0) > 0)
    assert any(r["kw"].get("residues", 0.0) > 0 and r["loose_usd"] is not None for r in rows)


def test_the_full_years_candidates_solved_side_by_side_move_no_byte(
    full: s6.SupplyResult, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pages' clock: the full year's candidates are independent LPs, each on one HiGHS thread,
    solved side by side. One at a time gives the same output to the byte, timings aside, and the
    same count of solves."""
    monkeypatch.setattr(s6, "FULL_YEAR_THREADS", 1)
    one = _full()
    side, alone = json.loads(full.model_dump_json()), json.loads(one.model_dump_json())
    side.pop("timings", None)
    alone.pop("timings", None)
    assert side == alone
    assert units(one)["solves"] == units(full)["solves"]


@pytest.fixture(scope="module")
def pages() -> s6.SupplyResult:
    """The pages' default on the full year: the full search's switch off, whole generator units
    on, the shed at its USD 125 a m2."""
    return s6.run_supply(
        _inputs(resolution="full", biomass=residues_only(), lite=True, assumptions=ON)
    )


def test_the_pages_keep_the_days_choice_and_price_its_store_from_the_runs_dispatch(
    pages: s6.SupplyResult, full: s6.SupplyResult
) -> None:
    """E3's clock ("the count search moves to the background pass and the page shows the preview
    first"). The pages solve no full-year candidate: they keep the days' cheapest units with no
    store, size the run on the full year holding them and price the gasifier's store from that run's
    own dispatch, and the label says the comparison with the store runs after them. At the shed's
    USD 125 a m2 that is the case the remedy names: the days build the gasifier, and the full
    search, which the check runs, reads fails on storage and builds none."""
    u = units(pages)
    assert pages.status == "computed", pages.message
    assert u["full_year"] == [] and u["full_year_after_pages"] is True
    solved = [d for d in u["days"] if d["no_store_usd"] is not None]
    assert u["chosen"] == solved[0]["kw"]
    assert u["solves"] == 1 + len(solved)
    kw = u["chosen"]["residues"]
    assert kw in TABLE[1:]
    assert num(pages.sizes["gasifier_kw"]) == pytest.approx(kw, abs=1e-9)
    gas = u["labels"]["residues"]
    assert gas["label"] == "not_evaluated" and gas["reason"] == "after_pages"
    assert gas["reason_text"] == st.NOT_EVALUATED_REASONS["after_pages"]
    # nothing is missing, the comparison is only still to come: the label's own text says so
    assert gas["text"] == st.AFTER_PAGES_TEXT
    assert gas["basis"] == "the representative days"
    # the record says how the store was priced; the run's own key is folded into the units
    assert u["store_from_run"] == s6.STORE_FROM_RUN and "store_from_run" not in pages.biomass
    bought = u["store_bought"]
    assert bought["usd_m2"] == 125.0 and bought["area_m2"] > 0
    assert bought["usd"] == pytest.approx(bought["area_m2"] * 125.0)
    markup = s6.prices(CATALOGUE, P).markup
    assert bought["npc_usd"] == pytest.approx(bought["usd"] * markup, abs=0.02)
    # the full search the check runs: the gasifier fails on storage, none built
    every = units(full)
    assert every["labels"]["residues"]["label"] == "fails_on_storage"
    assert every["chosen"] == {"residues": 0.0}
    # and the check says so beside the pages' units
    rec = bs.check_record(u, every, 1.0)
    assert rec["agrees"] is False
    assert rec["check"]["labels"]["residues"] == "fails_on_storage"
    assert rec["note"].endswith(
        "On the full year with its fuel store, the gasifier genset "
        f"{st.LABELS['fails_on_storage']}."
    )


def test_the_pages_solve_no_full_year_candidate_and_finish_sooner(
    pages: s6.SupplyResult, full: s6.SupplyResult
) -> None:
    """The point of E3's clock: the pages' search is the days' alone. The full search adds the
    full year's candidates, each an 8,760-hour LP."""
    assert units(pages)["solves"] < units(full)["solves"]
    assert units(full)["full_year"]
    assert pages.timings["biomass_search_s"] < full.timings["biomass_search_s"]


def test_the_smallest_feasible_unit_is_solved_where_the_grounds_skipped_it() -> None:
    """Now the smallest unit feasible on the days is always solved, up the table from the smallest
    until one is feasible."""
    zero = {"residues": 0.0}
    sizes = [0.0, 20.0, 30.0, 32.0]
    tried: list = [
        (dict(zero), 100.0, "zero"),
        ({"residues": 20.0}, None, "bound"),
        ({"residues": 30.0}, 90.0, "solved"),
        ({"residues": 32.0}, 95.0, "solved"),
    ]
    asked: list[float] = []

    def cost_of(c: dict) -> float:  # type: ignore[type-arg]
        asked.append(c["residues"])
        return 92.0

    s6.smallest_feasible("residues", sizes, zero, tried, cost_of)
    assert asked == [20.0]
    assert ({"residues": 20.0}, 92.0, "solved") in tried
    assert sum(1 for c, _, _ in tried if c == {"residues": 20.0}) == 1
    # infeasible at the smallest: up the table, through a size the grounds skipped, to the
    # first feasible one, and no further
    tried = [
        (dict(zero), 100.0, "zero"),
        ({"residues": 20.0}, None, "bound"),
        ({"residues": 30.0}, None, "convexity"),
        ({"residues": 32.0}, 95.0, "solved"),
    ]
    asked.clear()

    def infeasible_at_20(c: dict) -> float:  # type: ignore[type-arg]
        asked.append(c["residues"])
        return math.inf if c["residues"] == 20.0 else 91.0

    s6.smallest_feasible("residues", sizes, zero, tried, infeasible_at_20)
    assert asked == [20.0, 30.0]
    assert ({"residues": 30.0}, 91.0, "solved") in tried
    # already solved and feasible: no solve at all
    asked.clear()
    s6.smallest_feasible("residues", sizes, zero, tried, infeasible_at_20)
    assert asked == []


def test_a_full_year_candidate_is_priced_only_in_full() -> None:
    """A candidate with a gasifier is priced only with its loose store priced and complete; one with
    none at its no-store cost."""
    gas = {"combo": {"residues": 20.0, "dung": 0.0}, "no_store_usd": 900.0}
    assert s6.fully_priced({**gas, "loose_usd": None, "complete": False}) is None
    assert s6.fully_priced({**gas, "loose_usd": 960.0, "complete": False}) is None
    assert s6.fully_priced({**gas, "loose_usd": 960.0, "complete": True}) == 960.0
    plain = {"combo": {"residues": 0.0, "dung": 10.0}, "no_store_usd": 700.0}
    assert s6.fully_priced({**plain, "loose_usd": None, "complete": False}) == 700.0


def test_the_search_with_whole_generator_units_is_labelled_limited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Here every size is skipped, as the grounds may, and the smallest unit feasible on the days is
    still solved."""

    def all_skipped(pools, sizes, cap, relaxed, cost_of, days, rank):  # type: ignore[no-untyped-def]
        zero = dict.fromkeys(pools, 0.0)
        return [(zero, cost_of(zero), "zero")] + [
            ({**zero, pools[0]: kw}, None, "bound") for kw in sizes[pools[0]][1:]
        ]

    monkeypatch.setattr(s6, "_biomass_pruned", all_skipped)
    r = s6.run_supply(
        _inputs(
            biomass=residues_only(),
            lite=True,
            assumptions={**ON, "block6.biomass_search_whole_units": True},
        )
    )
    u = units(r)
    assert r.status == "computed", r.message
    assert u["ranking"] == s6.BIOMASS_RANK_REPLAY
    assert u["search"] == "limited"
    assert u["search_basis"] == s6.BIOMASS_SEARCH_SCOPE["limited"]
    solved = [d for d in u["days"] if d["ground"] == "solved"]
    assert solved and min(d["kw"]["residues"] for d in solved) == TABLE[1]
