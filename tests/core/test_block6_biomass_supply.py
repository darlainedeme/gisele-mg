"""Known answers from the biomass plant and hybrid specs and the hybrid costs."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import supply as s6
from gisele.core.block6 import wind_supply as ws
from gisele.core.costs import parse_catalogue
from gisele.core.finance import discount_rate
from gisele.core.params import resolve, values
from gisele.core.types import Tag, Value

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = parse_catalogue(
    (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
)
FIXTURE = ROOT / "tests/fixtures/typical_year_supply.parquet"
DIESEL = Value(value=1.82, unit="USD/l", tag=Tag.PROXY)
P = values(resolve(s6.PARAMS, {}, "block6"))


def num(v: Value) -> float:
    assert isinstance(v.value, (int, float))
    return float(v.value)


SCREEN = {"block6.biomass_units": False, "block6.biomass_floor_credit": True}


def _inputs(**kw: object) -> s6.SupplyInputs:
    t = pq.read_table(FIXTURE)
    base = {
        "resolution": "representative",
        "site_id": "village",
        "load_by_year": {6: t["load_kw"].to_numpy().astype(np.float64)},
        "pv_per_kwp": t["pv_kw_per_kwp"].to_numpy().astype(np.float64),
        "catalogue": CATALOGUE,
        "diesel_usd_l": DIESEL,
        "discount_rate": discount_rate("investor"),
    }
    base.update(kw)
    # the continuous screen with its floor credit, as these tests were written before step 4's
    # whole units and zero credit (tests/core/test_block6_biomass_units.py tests those)
    base["assumptions"] = {**SCREEN, **dict(kw.get("assumptions") or {})}  # type: ignore[call-overload]
    return s6.SupplyInputs(**base)


def residues(budget: float = 150_000.0) -> bs.BiomassFuel:
    # block 5's placeholder conversion, 1.3 kg of dry residue a kWh
    return bs.BiomassFuel("residues", budget, budget * 1.3 / 1000, "t/yr of dry residue", 1.3)


def dung(budget: float = 40_000.0) -> bs.BiomassFuel:
    # block 5's placeholders: 0.04 m3 a fresh kg and 1.8 kWh a m3, so 1 / 0.072 kg a kWh
    kg = 1.0 / (0.04 * 1.8)
    return bs.BiomassFuel("dung", budget, budget / 1.8, "m3/yr of biogas", kg)


def both(r: float = 150_000.0, d: float = 40_000.0) -> bs.BiomassInputs:
    return bs.BiomassInputs(fuels=(residues(r), dung(d)), note="a hand-built reading")


@pytest.fixture(scope="module")
def off() -> s6.SupplyResult:
    return s6.run_supply(_inputs())


@pytest.fixture(scope="module")
def on() -> s6.SupplyResult:
    return s6.run_supply(_inputs(biomass=both()))


def test_switch_off_writes_no_biomass_key_and_no_parameter(
    off: s6.SupplyResult,
) -> None:
    data = off.model_dump(mode="json")
    assert "biomass" not in data
    assert off.code_version == s6.OFF_OUTPUT_VERSION == "block6/37"
    assert not set(off.parameters) & bs.PARAM_KEYS
    assert "gasifier_kw" not in off.sizes and "biogas_kw" not in off.sizes


def test_biomass_on_prints_its_parameters(on: s6.SupplyResult) -> None:
    assert on.code_version == s6.BIOMASS_OUTPUT_VERSION == "block6/40"
    assert set(on.parameters) >= bs.PARAM_KEYS
    assert {"gasifier_kw", "biogas_kw"} <= set(on.sizes)
    assert on.biomass["screen"] == bs.SCREEN and on.biomass["firm"] == bs.FIRM


def test_each_genset_stays_within_its_year_of_fuel(on: s6.SupplyResult) -> None:
    gensets = {g["pool"]: g for g in on.biomass["gensets"]}
    for pool, fuel in (("residues", residues()), ("dung", dung())):
        g = gensets[pool]
        assert g["status"] == "computed"
        assert g["used_kwh"] <= fuel.budget_kwh + 1e-3
        assert g["fuel_burnt_t"] == pytest.approx(g["used_kwh"] * fuel.kg_per_kwh / 1000, abs=2e-3)
        assert g["fuel_left_t"] == pytest.approx(fuel.tonnes_a_year - g["fuel_burnt_t"], abs=2e-3)
    assert num(on.energy_kwh["biomass"]) == pytest.approx(
        sum(g["used_kwh"] for g in gensets.values()), abs=0.2
    )


def test_cheap_fuel_spends_its_budget_and_lowers_the_generation_cost(
    off: s6.SupplyResult, on: s6.SupplyResult
) -> None:
    """Placeholder prices make the fuel far cheaper than diesel, so the LP burns every kWh
    each pool allows: the annual cap binds, and the diesel and the cost fall."""
    gensets = {g["pool"]: g for g in on.biomass["gensets"]}
    assert gensets["residues"]["budget_used_share"] == pytest.approx(1.0, abs=1e-6)
    assert gensets["dung"]["budget_used_share"] == pytest.approx(1.0, abs=1e-6)
    assert num(on.energy_kwh["genset"]) < num(off.energy_kwh["genset"])
    assert num(on.lcoe_usd_kwh) < num(off.lcoe_usd_kwh)  # type: ignore[arg-type]


def test_a_budget_of_zero_gives_the_switch_off_sizes(off: s6.SupplyResult) -> None:
    """The design's section 5: a cap of zero gives the switch-off sizes."""
    zero = s6.run_supply(_inputs(biomass=both(0.0, 0.0)))
    for k in ("pv_kwp", "battery_kwh_usable", "battery_inverter_kw", "genset_kw"):
        assert num(zero.sizes[k]) == pytest.approx(num(off.sizes[k]), rel=1e-6, abs=1e-6)
    assert num(zero.sizes["gasifier_kw"]) == pytest.approx(0.0, abs=1e-6)
    assert num(zero.lcoe_usd_kwh) == pytest.approx(num(off.lcoe_usd_kwh), rel=1e-9)  # type: ignore[arg-type]
    assert all(g["firm_credit_kw"] == 0.0 for g in zero.biomass["gensets"])


def test_the_floor_counts_each_genset_only_up_to_what_its_fuel_keeps_up(
    on: s6.SupplyResult,
) -> None:
    """It is printed apart from the firm power, never inside it, and the shortfall counts both."""
    for g in on.biomass["gensets"]:
        bound = g["budget_kwh"] / 8760.0
        assert g["firm_credit_bound_kw"] == pytest.approx(bound, abs=1e-3)
        assert g["firm_credit_kw"] <= min(bound, g["kw"]) + 1e-3
    credit = sum(g["firm_credit_kw"] for g in on.biomass["gensets"])
    firm = num(on.sizes["battery_inverter_kw"]) + num(on.sizes["genset_kw"])
    pf = on.power_floor
    assert num(pf["firm_kw"]) == pytest.approx(firm, abs=0.01)
    assert num(pf["conditional_credit_kw"]) == pytest.approx(credit, abs=0.01)
    assert "not firm power" in str(pf["conditional_credit_kw"].note)
    assert "D case" in str(pf["conditional_credit_kw"].note)
    short = max(num(pf["floor_kw"]) - firm - credit, 0.0)
    assert num(pf["shortfall_kw"]) == pytest.approx(short, abs=0.01)


def test_no_biomass_prints_no_conditional_credit(off: s6.SupplyResult) -> None:
    assert "conditional_credit_kw" not in off.power_floor


def test_the_om_sits_on_the_installed_capex_as_block_8s_does() -> None:
    inp = _inputs(biomass=both())
    pr = s6.prices(CATALOGUE, P)
    money = s6.Money(rate=0.1, years=20, diesel_usd_l=1.0, peak_kw=10.0)
    af = s6.annuity(0.1, 20)
    labour = CATALOGUE["installation_labour"].value("central") / 100.0
    for g in s6.biomass_generators(inp, P, pr, money):
        t = bs.TECH[g.pool]
        hw = float(P[t["capex"]])
        capex_part = pr.markup * hw * s6.replacement_factor(float(P[t["life"]]), 20, 0.1)
        om_year = (g.npc_per_kw - capex_part) / af
        assert om_year == pytest.approx(hw * (1 + labour) * float(P[t["om"]]))


def test_a_genset_sized_at_zero_collects_no_committed_fuel() -> None:
    """Dung priced out of the sizing leaves the biogas genset at 0 kW, and its committed collection
    is zero, while the residue genset that is built still pays its whole year."""
    dear = {"block6.biomass_procurement": "committed", "block6.biogas_plant_usd_kw": 1e9}
    r = s6.run_supply(_inputs(biomass=both(), assumptions=dear))
    gensets = {g["pool"]: g for g in r.biomass["gensets"]}
    assert num(r.sizes["biogas_kw"]) == pytest.approx(0.0, abs=1e-6)
    assert gensets["dung"]["committed_usd_year"] == 0.0
    assert gensets["dung"]["consumed_usd_year"] == 0.0
    assert gensets["residues"]["kw"] > 0
    assert gensets["residues"]["committed_usd_year"] == pytest.approx(
        residues().tonnes_a_year * 40.0, abs=0.02
    )
    whole = r.biomass["procurement"]["committed_usd_year"]
    assert whole == pytest.approx(gensets["residues"]["committed_usd_year"], abs=0.01)


def test_committed_procurement_is_reported_beside_the_sizing_never_sized_again(
    on: s6.SupplyResult,
) -> None:
    committed = s6.run_supply(
        _inputs(biomass=both(), assumptions={"block6.biomass_procurement": "committed"})
    )
    for k in ("pv_kwp", "battery_kwh_usable", "gasifier_kw", "biogas_kw"):
        assert num(committed.sizes[k]) == pytest.approx(num(on.sizes[k]), rel=1e-9)
    pr = committed.biomass["procurement"]
    assert pr["case"] == "committed" and on.biomass["procurement"]["case"] == "consumed"
    whole = residues().tonnes_a_year * 40.0 + dung().tonnes_a_year * 5.0
    assert pr["committed_usd_year"] == pytest.approx(whole, abs=0.02)
    assert pr["committed_usd_year"] >= pr["consumed_usd_year"] - 1e-6


def test_a_fuel_the_reading_did_not_find_has_no_genset_and_no_zero_budget() -> None:
    only = s6.run_supply(_inputs(biomass=bs.BiomassInputs(fuels=(residues(),))))
    gensets = {g["pool"]: g for g in only.biomass["gensets"]}
    assert gensets["dung"]["status"] == "not_evaluated"
    assert "never a zero budget" in gensets["dung"]["note"]
    assert num(only.sizes["biogas_kw"]) == 0.0
    assert gensets["residues"]["status"] == "computed"


def test_a_fuel_whose_conversion_is_unusable_reads_not_evaluated_with_why() -> None:
    why = "the biogas conversion (0.0 m3 a kg, 1.8 net kWh a m3) is not a usable positive number"
    only = s6.run_supply(
        _inputs(biomass=bs.BiomassInputs(fuels=(residues(),), missing=(("dung", why),)))
    )
    gensets = {g["pool"]: g for g in only.biomass["gensets"]}
    assert gensets["dung"]["status"] == "not_evaluated"
    assert gensets["dung"]["note"].startswith("not evaluated: the biogas conversion")
    assert "never a zero coefficient" in gensets["dung"]["note"]
    assert num(only.sizes["biogas_kw"]) == 0.0


def test_the_fuel_price_a_kwh_is_the_tonne_price_times_the_tonnes_once() -> None:
    """2 dry tonnes at 500 net kWh a tonne support 1,000 kWh; at USD 30 a tonne a consumed-only
    dispatch of 250 kWh burns 0.5 t and costs 15."""
    fuel = bs.BiomassFuel("residues", 1000.0, 2.0, "t/yr of dry residue", 2.0)
    p = {**P, "biomass_collection_residue_usd_t": 30.0}
    assert fuel.tonnes_a_year == pytest.approx(2.0)
    assert bs.fuel_usd_kwh(fuel, p) * 250.0 == pytest.approx(15.0)
    assert bs.fuel_usd_kwh(fuel, p) * 1000.0 == pytest.approx(60.0)  # committed: all 2 t
    credit = {**P, "biomass_floor_credit": True}  # the Study option, off by default (step 4)
    assert bs.firm_kw_max(fuel, credit) == pytest.approx(1000.0 / 8760.0)
    assert bs.firm_kw_max(replace(fuel, budget_kwh=0.0), credit) == 0.0
    assert bs.firm_kw_max(fuel, P) == 0.0  # the default gives no credit


def test_wind_and_biomass_together_keep_both_records() -> None:
    hours = np.arange(8760)
    profile = np.clip(0.35 + 0.3 * np.cos(2 * np.pi * (hours % 24) / 24), 0.0, 1.0)
    cls = ws.WindClass("20 kW", 20.0, 24.0, 6.0, float(profile.mean()), profile)
    wind = ws.WindInputs(default=ws.WindCase("plot", "at the plot", 0.0, (cls,)), optimistic=None)
    r = s6.run_supply(_inputs(wind=wind, biomass=both(), lite=True))
    assert r.code_version == s6.BIOMASS_OUTPUT_VERSION == "block6/40"
    assert s6.CODE_VERSION == "block6/50"
    assert s6.TIE_OUTPUT_VERSION == "block6/39"
    assert r.wind and r.biomass
    assert {"wind_kw", "gasifier_kw", "biogas_kw"} <= set(r.sizes)
    assert set(r.parameters) >= ws.PARAM_KEYS | bs.PARAM_KEYS


def test_the_full_year_writes_each_gensets_hours_and_balances() -> None:
    r = s6.run_supply(_inputs(resolution="full", biomass=both(), lite=True))
    d = r.dispatch
    assert {"gasifier_kw", "biogas_kw"} <= set(d)
    supply = (
        d["pv_used_kw"]
        + d["battery_discharge_kw"]
        - d["battery_charge_kw"]
        + d["genset_kw"]
        + d["unserved_kw"]
        + d["gasifier_kw"]
        + d["biogas_kw"]
    )
    assert np.all(supply >= d["load_kw"] - 1e-6)
    assert float(d["gasifier_kw"].sum()) <= residues().budget_kwh + 1e-3
    assert "biomass" in r.monthly_mix_kwh and "biomass" in r.first_week


def test_the_consumed_fuel_follows_each_years_load(on: s6.SupplyResult) -> None:
    """The consumed fuel each year is the design year's scaled by that year's load, as the diesel's
    litres, each genset at most its whole year; the design year's is the year's consumed figure."""
    proc = on.biomass["procurement"]
    by_year = proc["consumed_usd_by_year"]
    assert proc["by_year_basis"] == s6.FUEL_BY_YEAR_BASIS
    assert by_year[str(on.design_year)] == pytest.approx(proc["consumed_usd_year"], abs=0.02)
    assert set(by_year) == {str(y) for y in on.fuel["litres_by_year"]}


def test_a_years_fuel_is_capped_at_each_gensets_whole_year() -> None:
    record = {
        "gensets": [
            {
                "status": "computed",
                "consumed_usd_year": 80.0,
                "collection_usd_t": 10.0,
                "fuel_burnt_t": 8.0,
                "fuel_left_t": 2.0,
                "collectable_usd_year": 100.0,
            },
            {"status": "not_evaluated"},
        ]
    }
    assert s6.consumed_by_year(record, {1: 0.5, 6: 1.0, 20: 1.5}) == {
        "1": 40.0,
        "6": 80.0,
        "20": 100.0,
    }


def test_a_years_fuel_is_capped_at_the_fuel_records_collectable_year() -> None:
    """At USD 100 a tonne, 10.0006 t collectable is USD 1,000.06; the display tonnes, 8.001 t burnt
    and 2.000 t left, read USD 1,000.10."""
    record = {
        "gensets": [
            {
                "status": "computed",
                "consumed_usd_year": 800.06,
                "collection_usd_t": 100.0,
                "fuel_burnt_t": 8.001,
                "fuel_left_t": 2.0,
                "collectable_usd_year": 1000.06,
            }
        ]
    }
    assert s6.consumed_by_year(record, {1: 0.5, 20: 1.5}) == {"1": 400.03, "20": 1000.06}


def test_a_row_written_before_the_collectable_year_keeps_its_old_cap() -> None:
    """Read again, it keeps the cap it had then, its collection price on the display tonnes burnt
    and left, and never raises."""
    old = {
        "status": "computed",
        "consumed_usd_year": 800.06,
        "collection_usd_t": 100.0,
        "fuel_burnt_t": 8.001,
        "fuel_left_t": 2.0,
    }
    assert s6.collectable_usd(old) == pytest.approx(1000.1)
    assert s6.consumed_by_year({"gensets": [old]}, {1: 0.5, 20: 1.5}) == {
        "1": 400.03,
        "20": 1000.1,
    }
    assert s6.collectable_usd({**old, "collectable_usd_year": 1000.06}) == 1000.06


def test_each_built_genset_records_its_collectable_year_from_the_fuel(
    on: s6.SupplyResult,
) -> None:
    """The cap's figure is the fuel's own tonnes at the collection price, to the cent: the
    whole year's (no residue expires with the seasonal limit off)."""
    fuels = {f.pool: f for f in both().fuels}
    rows = [g for g in on.biomass["gensets"] if g["status"] == "computed"]
    assert rows
    for g in rows:
        whole = max(fuels[g["pool"]].tonnes_a_year, g["fuel_burnt_t"])
        assert g["collectable_usd_year"] == round(whole * g["collection_usd_t"], 2)


def test_wind_on_and_a_reading_with_no_fuel_write_no_fuel_series() -> None:
    """With wind on and a biomass reading that found no fuel, an earlier version wrote a series of
    zeros; now no series is written, as with wind off."""
    from tests.core.test_block6_wind_supply import CALM, _case

    r = s6.run_supply(
        _inputs(
            biomass=bs.BiomassInputs(fuels=(), note="no fuel found"),
            wind=ws.WindInputs(default=_case("plot", CALM), optimistic=None),
            lite=True,
        )
    )
    assert r.biomass is not None
    assert "consumed_usd_by_year" not in r.biomass["procurement"]
    assert "by_year_basis" not in r.biomass["procurement"]


def test_the_sensitivity_rows_carry_the_biomass_they_hold(
    on: s6.SupplyResult, off: s6.SupplyResult
) -> None:
    assert on.sensitivities and all(r.biomass_kw is not None for r in on.sensitivities)
    assert all(r.wind_kw is None for r in on.sensitivities)
    assert all("biomass_kw" not in r for r in off.model_dump(mode="json")["sensitivities"])


def test_a_reading_with_no_fuel_writes_no_fuel_series() -> None:
    """A reading that found no fuel prints the version before, so its record keeps its bytes: no
    series by year is written."""
    r = s6.run_supply(_inputs(biomass=bs.BiomassInputs(fuels=(), note="no fuel found"), lite=True))
    assert r.code_version == s6.OFF_OUTPUT_VERSION
    assert "consumed_usd_by_year" not in ((r.biomass or {}).get("procurement") or {})
