"""Without cohorts the output is the annual mode's, version and all."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from gisele.core import fuel_stock as fs
from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import lp
from gisele.core.block6 import supply as s6
from tests.core.test_block6_biomass_supply import _inputs, dung, residues

# maize released 1 May (day 120) and sorghum 31 May (day 150), six calendar months each
MAIZE = bs.FuelCohort("maize", "05-01", "11-01", 100_000.0, 120, 184)
SORGHUM = bs.FuelCohort("sorghum", "05-31", "11-30", 50_000.0, 150, 183)


def seasonal(opening: str = "steady") -> bs.BiomassInputs:
    r = replace(residues(150_000.0), cohorts=(MAIZE, SORGHUM), opening=opening)
    return bs.BiomassInputs(fuels=(r, dung()), note="a hand-built seasonal reading")


@pytest.fixture(scope="module")
def full() -> s6.SupplyResult:
    return s6.run_supply(_inputs(resolution="full", biomass=seasonal(), lite=True))


def test_the_gasifier_burns_only_between_release_and_expiry(full: s6.SupplyResult) -> None:
    assert full.code_version == "block6/40"
    season = full.biomass["season"]
    assert season["status"] == "computed" and season["case"] == bs.SEASONAL
    gas = np.asarray(full.dispatch["gasifier_kw"], dtype=float).reshape(365, 24).sum(axis=1)
    usable = np.zeros(365, dtype=bool)
    for c in (MAIZE, SORGHUM):
        usable[fs.cohort_days(c.release, c.usable, "steady")] = True
    assert float(gas[~usable].sum()) == pytest.approx(0.0, abs=1e-3)
    # each cohort gives at most its own net electricity, and the replay finds no draw outside
    by = {c["crop"]: c for c in season["cohorts"]}
    assert by["maize"]["burnt_kwh"] <= 100_000.0 + 1e-3
    assert by["sorghum"]["burnt_kwh"] <= 50_000.0 + 1e-3
    assert season["replay"]["outside_kwh"] == 0.0
    for c in season["cohorts"]:
        total = c["carried_in_kwh"] + c["kwh"] - c["burnt_kwh"] - c["expired_kwh"]
        assert total == pytest.approx(c["carried_out_kwh"], abs=1e-2)
    # the gasifier's year by month adds up to what it burnt
    assert sum(season["burnt_by_month_kwh"]) == pytest.approx(float(gas.sum()), abs=1.0)
    months = season["burnt_by_month_kwh"]
    assert months[0:4] == pytest.approx([0.0] * 4, abs=1e-3)  # nothing before 1 May
    assert months[11] == pytest.approx(0.0, abs=1e-3)  # sorghum expires on 30 November
    # biogas keeps its annual budget, and says so; MicroGridsPy says the limit is not its
    assert season["dung"] == bs.DUNG_ANNUAL
    assert bs.MGPY_SEASONAL in full.biomass["mgpy"]


def test_the_record_says_what_is_modelled_and_expired_residue_is_not_left(
    full: s6.SupplyResult,
) -> None:
    """Point 2: the replay reconciles the gasifier with its cohorts, within a D tolerance it
    prints."""
    b = full.biomass
    assert b["screen"] == bs.SCREEN_SEASONAL and "not modelled" not in b["screen"]
    assert not any("seasonal availability not modelled" in n for n in full.notes)
    assert any(bs.SCREEN_SEASONAL in n for n in full.notes)
    season = b["season"]
    replay = season["replay"]
    assert replay["tolerance_kwh"] == fs.REPLAY_TOLERANCE_KWH
    assert "placeholder (D)" in replay["tolerance_basis"]
    assert "equal to its cohorts' withdrawals" in replay["note"]
    gas = {g["pool"]: g for g in b["gensets"]}["residues"]
    expired_kwh = sum(c["expired_kwh"] for c in season["cohorts"])
    assert gas["fuel_expired_t"] == pytest.approx(expired_kwh * 1.3 / 1000, abs=1e-3)
    # the steady year carries out what it carried in: nothing of the year's residue is left
    assert gas["fuel_left_t"] == pytest.approx(0.0, abs=2e-3)
    assert "neither burnt nor expired" in gas["fuel_left_note"]
    # full precision: the cohorts' kWh as handed in, the year their sum, unrounded
    assert season["kwh_year"] == 150_000.0
    assert [c["kwh"] for c in season["cohorts"]] == [100_000.0, 50_000.0]


def test_the_full_years_lifetimes_and_resolution_are_labelled(full: s6.SupplyResult) -> None:
    """Point 5: the lifetime fixed point runs on representative days, where the gasifier
    carries its cohorts' annual total: the lives the costs use, and the resolution line, say
    so. The full year's own lives, from its dispatch, carry the limit and no label."""
    assert full.resolution is not None and full.resolution.endswith(bs.SEASONAL_REPRESENTATIVE)
    assert full.battery["life_years_used"].note == bs.SEASONAL_REPRESENTATIVE
    assert full.genset["life_years_used"].note == bs.SEASONAL_REPRESENTATIVE
    assert full.battery["life_years_from_dispatch"].note is None
    days = full.biomass["season"]["representative_days"]
    assert days["note"] == bs.SEASONAL_REPRESENTATIVE
    # a lite run has no sensitivities or frontier: only the lifetime fixed point is listed
    assert days["results"] == [bs.SEASONAL_REPRESENTATIVE_RESULTS[0]]


def test_representative_day_sensitivities_and_frontier_are_labelled() -> None:
    """Point 5: every sensitivity and frontier point is solved on representative days, so each
    carries the label on the stored output; without cohorts none does and the dump keeps its
    keys."""
    shares = s6.SupplyConfig(frontier=[0.5, 0.9])
    r = s6.run_supply(_inputs(biomass=seasonal(), config=shares))
    assert r.sensitivities and len(r.frontier) == 2
    assert all(x.fuel_case == bs.SEASONAL_REPRESENTATIVE for x in r.sensitivities)
    assert all(x.fuel_case == bs.SEASONAL_REPRESENTATIVE for x in r.frontier)
    dumped = r.model_dump(mode="json")
    assert dumped["sensitivities"][0]["fuel_case"] == bs.SEASONAL_REPRESENTATIVE
    assert r.resolution is not None and bs.SEASONAL_REPRESENTATIVE in r.resolution
    annual = s6.run_supply(
        _inputs(biomass=bs.BiomassInputs(fuels=(residues(150_000.0), dung())), config=shares)
    )
    plain = annual.model_dump(mode="json")
    assert all("fuel_case" not in x for x in plain["sensitivities"] + plain["frontier"])
    assert annual.battery["life_years_used"].note is None
    assert annual.resolution is not None and bs.SEASONAL_REPRESENTATIVE not in annual.resolution


def _sizing(use: np.ndarray, out_daily: np.ndarray) -> Any:
    """A full-year sizing stand-in: one gasifier on the residues pool, its hourly output the
    daily kWh spread over each day's 24 hours, and one cohort's daily withdrawals."""
    hourly = np.repeat(out_daily / 24.0, 24)
    gen = SimpleNamespace(pool="residues")
    return SimpleNamespace(
        capped=(gen,),
        weights=np.ones(8760),
        sol=SimpleNamespace(cohort_use=(use,), capped_kw=(10.0,), capped=(hourly,)),
    )


def test_a_replay_with_a_draw_before_arrival_reads_failed_never_computed() -> None:
    """Point 2: a replay recording 5 kWh drawn before the cohort arrived failed; so does a gasifier
    whose output does not match its cohorts' withdrawals. Each says failed with its reason, never
    computed."""
    fuel = replace(residues(100_000.0), cohorts=(MAIZE,), seasonal=True)
    use = np.zeros(365)
    use[120:130] = 100.0
    ok = s6.biomass_season(_sizing(use, use), fuel)
    assert ok is not None and ok["status"] == "computed"
    early = use.copy()
    early[100] = 5.0  # five kWh drawn before the release on day 120
    bad = s6.biomass_season(_sizing(early, early), fuel)
    assert bad is not None and bad["status"] == "failed"
    assert "5 kWh on days it was not usable" in bad["reason"]
    assert "burnt_kwh" not in bad["cohorts"][0]
    made = use.copy()
    made[125] += 1.0
    off = s6.biomass_season(_sizing(use, made), fuel)
    assert off is not None and off["status"] == "failed" and "on day 125" in off["reason"]


def test_a_site_with_no_calendar_reads_not_evaluated_never_computed() -> None:
    """Point 6: the switch on and no cohort dated (no calendar for the country). The gasifier
    is not evaluated with its reason, never computed on a zero budget and never put down to
    the fuel's price; the season says not evaluated with the reason; the biogas genset keeps
    its annual budget."""
    why = "the GGCMI calendar is not in the catalogue for this country"
    none = replace(
        residues(0.0),
        seasonal=True,
        season_reason=why,
        left_out=(bs.LeftOut("maize", 25.0, 19_230.8, why),),
    )
    r = s6.run_supply(_inputs(biomass=bs.BiomassInputs(fuels=(none, dung()))))
    assert r.code_version == "block6/40"
    gas, bio = (g for g in r.biomass["gensets"])
    assert gas["pool"] == "residues" and gas["status"] == "not_evaluated"
    assert why in gas["note"] and "price" not in gas["note"] and "dear" not in gas["note"]
    assert bio["status"] == "computed"
    season = r.biomass["season"]
    assert season["status"] == "not_evaluated" and season["reason"] == why
    assert season["note"] == bs.SEASONAL_NONE
    assert season["not_evaluated"] == [
        {"crop": "maize", "residue_t": 25.0, "kwh": 19_230.8, "reason": why}
    ]
    assert r.sizes["gasifier_kw"].value == 0.0
    # no gasifier column in the LP at all, never one on a zero budget: no unit cost for it
    assert "npc_per_gasifier_kw" not in r.unit_costs and "npc_per_biogas_kw" in r.unit_costs
    assert r.biomass["screen"] == bs.SCREEN_SEASONAL
    # no cohort, so nothing on the representative days carries a seasonal label
    assert all(x.fuel_case is None for x in r.sensitivities)


def test_the_season_costs_against_the_annual_budget(full: s6.SupplyResult) -> None:
    """The same 150 MWh as an annual budget can burn in any month, so the seasonal case can
    only cost as much or more: the gasifier is idle from December to April."""
    annual = s6.run_supply(
        _inputs(
            resolution="full",
            biomass=bs.BiomassInputs(fuels=(residues(150_000.0), dung())),
            lite=True,
        )
    )
    assert annual.code_version == "block6/40"
    assert "season" not in annual.biomass
    total = s6._complete  # the system and the lost load, as the LP minimises them
    assert total(full) >= total(annual) - 1.0


def test_representative_days_say_the_season_is_not_evaluated() -> None:
    r = s6.run_supply(_inputs(biomass=seasonal()))
    season = r.biomass["season"]
    assert season["status"] == "not_evaluated" and season["note"] == bs.SEASONAL_DAYS
    assert r.code_version == "block6/40"


def test_a_seasonal_gasifier_earns_no_floor_credit_in_its_fuel_gap() -> None:
    """With cohorts it earns none, since no dated, fuel-feasible floor case is checked; the
    yearly-budget case keeps its 1 kW."""
    p = {"biomass_firm_hours": 8760.0, "biomass_floor_credit": True}  # the Study option
    annual = residues(8_760.0)
    assert bs.firm_kw_max(annual, p) == pytest.approx(1.0)
    may_to_november = bs.FuelCohort("maize", "05-01", "12-01", 8_760.0, 120, 214)
    gap = replace(annual, cohorts=(may_to_november,))
    usable = np.zeros(365, dtype=bool)
    usable[fs.cohort_days(120, 214, "steady")] = True
    assert not usable[:31].any()  # no residue usable in January
    assert bs.firm_kw_max(gap, p) == 0.0
    g = lp.CappedGenerator(
        name="gasifier",
        pool="residues",
        budget_kwh=8_760.0,
        npc_per_kw=1.0,
        npc_per_kwh=0.0,
        availability=0.85,
        max_kw=100.0,
        firm_kw_max=bs.firm_kw_max(gap, p),
    )
    assert lp.pool_credit([50.0], [g]) == [0.0]


def test_the_seasonal_floor_counts_no_gasifier_credit_and_says_why(
    full: s6.SupplyResult,
) -> None:
    """On the full year with the cohorts, the gasifier's credit and its bound are zero with
    the reason printed, the floor's conditional credit is the biogas genset's alone, and the
    shortfall is the floor less the firm power and that credit."""
    by = {g["pool"]: g for g in full.biomass["gensets"]}
    gas = by["residues"]
    assert gas["firm_credit_kw"] == 0.0
    assert gas["firm_credit_bound_kw"] == 0.0
    assert gas["firm_credit_note"] == bs.SEASONAL_NO_CREDIT
    assert "firm_credit_note" not in by["dung"]
    pf = full.power_floor
    credit = float(pf["conditional_credit_kw"].value)
    assert credit == pytest.approx(by["dung"]["firm_credit_kw"], abs=1e-3)
    assert bs.SEASONAL_NO_CREDIT in str(pf["conditional_credit_kw"].note)
    firm = float(pf["firm_kw"].value)
    short = max(float(pf["floor_kw"].value) - firm - credit, 0.0)
    assert float(pf["shortfall_kw"].value) == pytest.approx(short, abs=0.01)
