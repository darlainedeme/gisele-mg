"""Tests of mgpy biomass."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import supply as s6
from gisele.core.block6.supply import Money, annuity, prices, replacement_factor
from gisele.core.params import resolve, values
from tests.core.test_mgpy import _village
from tests.core.test_mgpy_wind import _mix

RESIDUES = bs.BiomassFuel("residues", 3000.0, 3.9, "t dry", 1.3)
DUNG = bs.BiomassFuel("dung", 800.0, 11.12, "t fresh", 13.9)


def _with(*fuels: bs.BiomassFuel, years: int = 2) -> mb.MgpyInputs:
    return dataclasses.replace(_village(years), biomass=bs.BiomassInputs(fuels=fuels))


def test_no_biomass_fuel_builds_the_model_before_the_new_sources() -> None:
    """Design, section 5: a run with no capped generator builds the same model as today. A
    reading that found no fuel, or a fuel with no year of it, adds no generator."""
    before = mb.payload(_village())[0]
    for inp in (
        _with(),
        _with(dataclasses.replace(RESIDUES, budget_kwh=0.0)),
    ):
        pl = mb.payload(inp)[0]
        assert pl == before
        assert mb._printed_version(inp) == "mgpy/29"


def test_each_fuel_is_a_generator_type_of_its_own_priced_as_block_6_prices_it() -> None:
    inp = _with(RESIDUES, DUNG)
    pl, _, used, notes = mb.payload(inp)
    p = pl["params"]
    p6 = inp.block6
    m = prices(inp.catalogue, p6).markup
    assert p["Generator_Types"] == 3
    assert p["Generator_Names"][1] == "Diesel generator"
    assert p["Generator_Names"][2] == "Gasifier genset (crop residues)"
    assert p["Generator_Names"][3] == "Biogas genset (cattle dung)"
    # a unit of fuel is a net kWh: MicroGridsPy's marginal cost is the collection a kWh
    for g in (2, 3):
        assert p["Fuel_LHV"][g] == 1000.0 and p["Generator_Efficiency"][g] == 1.0
        assert p["FUEL_unit_CO2_emission"][g] == 0.0
        assert p["Generator_Min_output"][g] == 0.0 and p["Generator_pgen"][g] == 0.0
    # the reduced year counts each period for its days, as the diesel's fuel is
    scale = float(pl["scale"])
    assert p["Fuel_Specific_Start_Cost"][2] == pytest.approx(bs.fuel_usd_kwh(RESIDUES, p6) * scale)
    assert p["Fuel_Specific_Start_Cost"][3] == pytest.approx(bs.fuel_usd_kwh(DUNG, p6) * scale)
    assert p["Generator_Specific_Investment_Cost"][2] == pytest.approx(
        m * float(p6["gasifier_genset_usd_kw"]) / 1000.0
    )
    # the O&M share sits on installed capex, so MicroGridsPy, whose O&M multiplies its marked-up
    # investment cost, is handed the share times installed over marked-up capex
    installed = s6.installed_share(inp.catalogue)
    assert p["Generator_Specific_OM_Cost"][3] == pytest.approx(
        float(p6["biogas_om_share"]) * installed / m
    )
    assert p["Generator_Lifetime"][2] == round(float(p6["gasifier_life_years"]))
    assert pl["biomass"]["caps_wh"] == {"2": 3_000_000.0, "3": 800_000.0}
    assert pl["biomass"]["max_w"] == float(p6["biomass_max_kw"]) * 1000.0
    assert used["gasifier_budget_kwh"] == 3000.0 and used["biogas_budget_kwh"] == 800.0
    assert sum("yearly fuel constraint" in n for n in notes) == 2


def test_only_the_fuels_the_reading_found_become_gensets() -> None:
    inp = _with(DUNG)
    assert [(g, f.pool) for g, f in mb.biomass_types(inp)] == [(2, "dung")]
    assert mb.payload(inp)[0]["params"]["Generator_Names"][2] == "Biogas genset (cattle dung)"


@pytest.fixture(scope="module")
def village() -> tuple[mb.MgpyResult, mb.MgpyResult]:
    return mb.run_mgpy(_village())[0], mb.run_mgpy(_with(RESIDUES, DUNG))[0]


def test_the_yearly_fuel_cap_binds_every_year_and_in_the_final_year(
    village: tuple[mb.MgpyResult, mb.MgpyResult],
) -> None:
    """Each year of the expansion, counted for the days its periods stand for, and the final year on
    its 8,760 hours burn at most each fuel's year; on this village both burn all of it."""
    _, r = village
    assert r.status == "computed", r.message
    assert r.code_version == mb.BIOMASS_OUTPUT_VERSION == "mgpy/30"
    for row in r.yearly:
        assert row["biomass_kwh"] <= 3800.0 + 0.5
    gens = {g["pool"]: g for g in r.biomass["gensets"]}
    assert gens["residues"]["used_kwh"] <= 3000.0 + 0.5
    assert gens["dung"]["used_kwh"] <= 800.0 + 0.5
    assert r.final_year["biomass_kwh"] == pytest.approx(
        gens["residues"]["used_kwh"] + gens["dung"]["used_kwh"], abs=0.2
    )
    assert r.final_year["biomass_kwh"] == pytest.approx(3800.0, rel=1e-3)
    for key in ("gasifier_kw", "biogas_kw"):
        assert 0.0 < float(r.sizes[key].value or 0.0) <= 100.0 + 1e-6


def test_the_gensets_lower_the_cost_and_the_books_balance(
    village: tuple[mb.MgpyResult, mb.MgpyResult],
) -> None:
    off, r = village
    assert float(r.costed["npc_usd"]) < float(off.costed["npc_usd"])
    for key, (rebuilt, reported) in r.costed["checks"].items():
        assert rebuilt == pytest.approx(reported, abs=0.05), key
    assert r.costed["parts"]["biomass"] > 0 and r.costed["parts"]["biomass_fuel"] > 0
    assert {"gasifier_genset", "biogas_plant", "biomass_fuel"} <= set(r.costed["lines"])
    rows = {row["quantity"]: row for row in r.agreement["rows"]}
    assert rows["Gasifier genset, kW"]["threshold"] is None  # shown, not tested
    assert all("biomass_kwh" in m for m in r.monthly_energy_kwh)
    assert "biomass" in r.first_week


def test_the_fuel_line_is_the_collection_as_it_burns(
    village: tuple[mb.MgpyResult, mb.MgpyResult],
) -> None:
    """In the final year, the tonnes burnt are the kWh at the one conversion route, at the
    collection price."""
    _, r = village
    for g in r.biomass["gensets"]:
        fuel = RESIDUES if g["pool"] == "residues" else DUNG
        t = g["used_kwh"] * fuel.kg_per_kwh / 1000.0
        assert g["fuel_burnt_t"] == pytest.approx(t, abs=1e-3)
        assert g["consumed_usd_year"] == pytest.approx(t * g["collection_usd_t"], abs=0.01)
        assert g["firm_credit_kw"] == 0.0


def test_the_genset_line_costs_what_block_6_costs_a_kw() -> None:
    """One accounting: a one-step sizing with 10 kW of gasifier costs ten times block 6's NPC a kW
    of the package, bought again at its life with its O&M share on the installed capex."""
    # This test is one accounting at fixed lives, not ageing, so it names ageing off
    inp = dataclasses.replace(
        _with(RESIDUES, years=20), asset_ageing={"ws05.asset_ageing_enabled": False}
    )
    pr = prices(inp.catalogue, inp.block6)
    r, n = 0.08, 20
    params, used, _ = mb.mgpy_parameters(inp, values(resolve(mb.PARAMS, {}, "mgpy")), pr, 8.0)
    main = {
        "discount_rate": r,
        "years_steps": [[y, 1] for y in range(1, n + 1)],
        "steps": [1],
        "pv_units": {1: 0.0},
        "battery_wh": {1: 0.0},
        "genset_w": {1: 0.0},
        "biomass_w": {2: {1: 10_000.0}},
        "biomass_fuel": {2: 123.0},
        "fuel": 0.0,
        "lost_load": 0.0,
        "npc": 0.0,
        "investment": 0.0,
        "om": 0.0,
        "salvage": 0.0,
    }
    cc = mb.costed(inp, main, params, used, {"rating_kw": 0.0}, 0.0, 0.0, 1.0)
    p6 = inp.block6
    gens = s6.biomass_generators(
        s6.SupplyInputs(
            site_id="v",
            load_by_year={1: np.ones(8760)},
            pv_per_kwp=np.zeros(8760),
            catalogue=inp.catalogue,
            diesel_usd_l=inp.diesel_usd_l,
            discount_rate=inp.discount_rate,
            biomass=inp.biomass,
        ),
        p6,
        pr,
        Money(rate=r, years=n, diesel_usd_l=1.5, peak_kw=8.0),
    )
    # block 6's NPC a kW by hand: the marked-up package bought again at its life, its O&M share on
    # the installed capex, the hardware with its installation labour
    hardware = float(p6["gasifier_genset_usd_kw"])
    capex = pr.markup * hardware
    om = hardware * s6.installed_share(inp.catalogue) * float(p6["gasifier_om_share"])
    per_kw = capex * replacement_factor(float(p6["gasifier_life_years"]), n, r) + om * annuity(r, n)
    assert gens[0].npc_per_kw == pytest.approx(per_kw)
    assert cc["parts"]["biomass"] == pytest.approx(10.0 * per_kw, rel=1e-6)
    assert cc["parts"]["biomass_fuel"] == pytest.approx(123.0)
    assert cc["lives"]["gasifier_years"] == float(p6["gasifier_life_years"])


def test_a_genset_sized_at_zero_collects_no_committed_fuel() -> None:
    inp = _with(RESIDUES, DUNG)
    inp = dataclasses.replace(inp, block6={**inp.block6, "biomass_procurement": "committed"})
    final = {"gasifier_kw": 12.0, "biogas_kw": 0.0}
    used = {"gasifier_fuel_usd_kwh": 0.05, "biogas_fuel_usd_kwh": 0.07}
    out = mb.biomass_readback(inp, final, {}, used, False)
    by = {g["pool"]: g for g in out["gensets"]}
    assert by["dung"]["kw"] == 0.0 and by["dung"]["committed_usd_year"] == 0.0
    price = float(inp.block6[bs.TECH["residues"]["collection"]])
    assert by["residues"]["committed_usd_year"] == pytest.approx(
        RESIDUES.tonnes_a_year * price, abs=0.01
    )


def test_block_6s_shape_carries_the_gensets_for_block_8(
    village: tuple[mb.MgpyResult, mb.MgpyResult],
) -> None:
    _, r = village
    inp = _with(RESIDUES, DUNG)
    out = mb.as_block6(r, inp, design_year=2)
    for key in ("gasifier_kw", "biogas_kw"):
        assert out["sizes"][key]["value"] == pytest.approx(float(r.sizes[key].value or 0.0))
    for key in ("gasifier_genset_usd_kw", "biogas_om_share", "gasifier_life_years"):
        assert out["parameters"][key]["value"] == float(inp.block6[key])
    proc = out["biomass"]["procurement"]
    assert proc["case"] == "consumed"
    assert proc["consumed_usd_year"] == pytest.approx(
        sum(g["consumed_usd_year"] for g in r.biomass["gensets"]), abs=0.01
    )
    assert out["energy_kwh"]["biomass"]["value"] == pytest.approx(r.final_year["biomass_kwh"])
    assert "biomass" in out["monthly_mix_kwh"]


def test_micro_gridspys_fuel_follows_each_years_load_by_block_6s_rule(
    village: tuple[mb.MgpyResult, mb.MgpyResult],
) -> None:
    """MicroGridsPy's burn is its final year's, so each year is that burn scaled by the year's load
    over the final year's, each genset at most its whole year, block 6's own rule
    (`consumed_by_year`). The village's load grows 20% a year over its two years."""
    _, r = village
    inp = _with(RESIDUES, DUNG)
    proc = mb.as_block6(r, inp, design_year=2)["biomass"]["procurement"]
    by = proc["consumed_usd_by_year"]
    assert proc["by_year_basis"] == mb.MGPY_FUEL_BY_YEAR_BASIS
    assert by == s6.consumed_by_year({"gensets": r.biomass["gensets"]}, {1: 1 / 1.2, 2: 1.0})
    assert by["2"] == pytest.approx(proc["consumed_usd_year"], abs=0.02)
    whole = sum(
        g["collection_usd_t"] * (g["fuel_burnt_t"] + g["fuel_left_t"]) for g in r.biomass["gensets"]
    )
    assert by["1"] == pytest.approx(min(proc["consumed_usd_year"] / 1.2, whole), abs=0.02)
    assert by["1"] < by["2"]


def test_wind_and_biomass_together_and_each_alone_print_one_version() -> None:
    both = dataclasses.replace(_with(RESIDUES), wind=_mix())
    assert mb._printed_version(both) == "mgpy/30"
    assert mb._printed_version(_with(RESIDUES)) == "mgpy/30"
    assert mb._printed_version(dataclasses.replace(_village(), wind=_mix())) == "mgpy/29"
    pl = mb.payload(both)[0]["params"]
    assert pl["RES_Sources"] == 2 and pl["Generator_Types"] == 2


def test_no_biomass_keeps_the_output_before_the_new_sources(
    village: tuple[mb.MgpyResult, mb.MgpyResult],
) -> None:
    off, _ = village
    assert off.code_version == "mgpy/29"
    dumped = off.model_dump(mode="json")
    assert "biomass" not in dumped and "gasifier_kw" not in off.sizes
    out = mb.as_block6(off, _village(), design_year=2)
    assert "biomass" not in out and "gasifier_kw" not in out["sizes"]
    assert "gasifier_genset_usd_kw" not in out["parameters"]


@pytest.mark.filterwarnings("ignore::UserWarning", "ignore::RuntimeWarning")
def test_parity_with_the_preview_on_a_hand_built_biomass_site() -> None:
    village = _village(years=1)
    load = village.load_by_year[1]
    fuels = bs.BiomassInputs(fuels=(RESIDUES, DUNG))
    supply = s6.run_supply(
        s6.SupplyInputs(
            site_id="village",
            load_by_year={1: load},
            pv_per_kwp=village.pv_per_kwp,
            catalogue=village.catalogue,
            diesel_usd_l=village.diesel_usd_l,
            discount_rate=village.discount_rate,
            project_years=20,
            resolution="full",
            lite=True,
            biomass=fuels,
            # the continuous screen with its credit, as the parity was written before step 4,
            # and whole units off, as the village is (block6/26 turned them on by default)
            assumptions={
                "block6.biomass_units": False,
                "block6.biomass_floor_credit": True,
                "block6.genset_units": False,
            },
        )
    )
    sz = supply.sizes
    preview = {
        "pv_kwp": float(sz["pv_kwp"].value or 0.0),
        "battery_kwh": float(sz["battery_kwh_usable"].value or 0.0),
        "genset_kw": float(sz["genset_kw"].value or 0.0),
        "gasifier_kw": float(sz["gasifier_kw"].value or 0.0),
        "biogas_kw": float(sz["biogas_kw"].value or 0.0),
        "npc_usd": float(supply.npc["total"].value or 0.0),
    }
    assert preview["gasifier_kw"] > 0
    inp = dataclasses.replace(
        village,
        project_years=20,
        load_by_year=dict.fromkeys(range(1, 21), load),
        preview=preview,
        biomass=fuels,
        assumptions={"mgpy.step_duration_years": 20},
    )
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    rows = {r["quantity"]: r for r in result.agreement["rows"]}
    assert result.agreement["within"] is True, rows


def test_block_6s_whole_units_are_held_at_every_step() -> None:
    """MicroGridsPy takes the same size. Block 6's search chose a 20 kWe gasifier and no biogas
    plant; MicroGridsPy holds each at that kWe at every step, its year of fuel still binding, and
    prints mgpy/30 (wind alone prints mgpy/27). Without the held units the payload is as
    before."""
    free = _with(RESIDUES, DUNG)
    held = dataclasses.replace(free, biomass_held_kw={"residues": 20.0, "dung": 0.0})
    pl, _, used, notes = mb.payload(held)
    assert pl["biomass"]["held_w"] == {"2": 20_000.0, "3": 0.0}
    assert "held_w" not in mb.payload(free)[0]["biomass"]
    assert used["gasifier_held_kw"] == 20.0 and used["biogas_held_kw"] == 0.0
    assert sum("whole units block 6's search chose" in n for n in notes) == 2
    assert mb._printed_version(held) == "mgpy/30" == mb.BIOMASS_OUTPUT_VERSION
    assert mb._printed_version(free) == "mgpy/30"
    assert mb._printed_version(dataclasses.replace(held, wind=_mix())) == "mgpy/30"
    r, _ = mb.run_mgpy(held)
    assert r.status == "computed", r.message
    assert r.code_version == "mgpy/30"
    assert float(r.sizes["gasifier_kw"].value or 0.0) == pytest.approx(20.0, abs=1e-6)
    assert float(r.sizes["biogas_kw"].value or 0.0) == pytest.approx(0.0, abs=1e-6)
    gens = {g["pool"]: g for g in r.biomass["gensets"]}
    assert gens["residues"]["held_kw"] == 20.0 and gens["dung"]["held_kw"] == 0.0
    assert gens["residues"]["used_kwh"] <= 3000.0 + 0.5
    assert "held at the whole units" in r.biomass["rule"]
