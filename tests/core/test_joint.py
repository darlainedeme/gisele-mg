"""MicroGridsPy chooses all sources jointly at the verdict's point, with the salvage sign, the cap
on the final year and each step's plant in its year. All off by default."""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pytest

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import mgpy_joint as mj
from gisele.core.block8 import costing
from tests.core.test_mgpy import SMALL, _village

RESIDUES = bs.BiomassFuel("residues", 30000.0, 39.0, "t dry", 1.3)
DUNG = bs.BiomassFuel("dung", 20000.0, 278.0, "t fresh", 13.9)
JOINT = {**SMALL, "mgpy.sources": "joint"}
JOINT_OFF = {
    "mgpy.sources": "held",
    "mgpy.signed_salvage": False,
    "mgpy.cap_final_year": False,
    "mgpy.steps_when_built": False,
}


def _with(assumptions: dict[str, Any], *fuels: bs.BiomassFuel, **block6: Any) -> mb.MgpyInputs:
    v = _village()
    return dataclasses.replace(
        v,
        assumptions=assumptions,
        block6={**v.block6, **block6},
        biomass=bs.BiomassInputs(fuels=fuels) if fuels else None,
    )


def _same(a: mb.MgpyResult, b: mb.MgpyResult) -> None:
    x, y = a.model_dump(mode="json"), b.model_dump(mode="json")
    for d in (x, y):
        d["solve"].pop("timings_s", None)
        d["parameters"].pop("sources", None)
        d.pop("joint", None)
    assert x == y


# --------------------------------------------------------------------------------- off


def test_off_the_payload_and_the_parameters_are_the_ones_before() -> None:
    pl, params, _, _ = mb.payload(_with({**SMALL, **JOINT_OFF}))
    assert not {"signed_salvage", "final_cap", "wind_sources", "stage"} & set(pl)
    # A run that names them off moves them from the defaults, so it prints them
    assert set(mb.JOINT_SWITCHES) & set(mb.shown(params)) == {
        "sources",
        "signed_salvage",
        "cap_final_year",
        "steps_when_built",
    }
    # a run that moves two prints those two: since the release defaults, it moves them off
    moved_two = {**SMALL, "mgpy.sources": "held", "mgpy.cap_final_year": False}
    _, moved, _, _ = mb.payload(_with(moved_two))
    assert set(mb.JOINT_SWITCHES) & set(mb.shown(moved)) == {"sources", "cap_final_year"}


def test_with_no_wind_biomass_or_hydro_joint_is_the_result_before() -> None:
    """Nothing to choose: the result is the one with the sources held."""
    inp = _with(JOINT)
    result, _, used = mj.run_joint(inp, mj.JointSources())
    _same(result, mb.run_mgpy(_village())[0])
    assert result.joint == {} and used is inp


# ---------------------------------------------------------------------------- the choice


@pytest.mark.parametrize(
    ("kw", "want"),
    [(0.0, [0.0]), (3.0, [0.0, 20.0]), (20.0, [20.0]), (31.0, [30.0, 32.0]), (140.0, [100.0])],
)
def test_the_neighbours_of_a_relaxed_size(kw: float, want: list[float]) -> None:
    assert mj.neighbours(kw, [0.0, *bs.UNITS_KWE["residues"]]) == want


def test_it_drops_a_unit_that_costs_more_than_it_saves() -> None:
    """Block 6 chose a 20 kWe gasifier for a 6 kW village; MicroGridsPy is free to buy none."""
    inp = _with(JOINT, RESIDUES)
    staged = mj.Choice(biomass=(("residues", 20.0),))
    result, _, used = mj.run_joint(inp, mj.JointSources(staged=staged))
    assert result.status == "computed", result.message
    j = result.joint
    assert j["staged"]["biomass_kw"] == {"residues": 20.0}
    assert j["chosen"]["biomass_kw"] == {"residues": 0.0} and not j["same"]
    assert used.biomass_held_kw == {"residues": 0.0}
    c = j["compare"]
    assert c["staged"]["gasifier_kw"] == 20.0 and c["joint"]["gasifier_kw"] == 0.0
    assert c["npc_change"] < -mj.FLAG_SHARE and c["flag"]
    assert sum(x["chosen"] for x in j["candidates"]) == 1


def test_it_lands_on_block_6s_choice_with_its_plant() -> None:
    """Where the two agree, the joint plant is the held one, to the byte."""
    none = mj.Choice(biomass=(("residues", 0.0),))
    inp = dataclasses.replace(_with(JOINT, RESIDUES), biomass_held_kw={"residues": 0.0})
    result, _, _ = mj.run_joint(inp, mj.JointSources(staged=none))
    assert result.joint["same"] and not result.joint["compare"]["flag"]
    _same(result, mb.run_mgpy(dataclasses.replace(inp, assumptions=SMALL))[0])


def test_a_choice_whose_bound_reaches_the_best_plant_is_not_solved_further() -> None:
    stages: list[str] = []

    def solver(pl: dict[str, Any]) -> dict[str, Any]:
        stages.append(pl["stage"])
        return mb.solve_payload(pl)

    # a gasifier the relaxed solve wants a little of: the choice is none or 20 kWe
    inp = _with({**JOINT, "mgpy.joint_prune": False}, RESIDUES, gasifier_genset_usd_kw=2400.0)
    none = mj.Choice(biomass=(("residues", 0.0),))
    result, _, _ = mj.run_joint(inp, mj.JointSources(staged=none), solver)
    rows = result.joint["candidates"]
    assert 0.0 < result.joint["relaxed"][0]["biomass_kw"]["residues"] < 20.0
    assert [r["biomass_kw"]["residues"] for r in rows if r["npc_usd"] is None] == [20.0]
    assert rows[-1]["ground"] == mj.SKIPPED
    assert stages == ["expand", "expand", "expand", "units", "finish"]


def test_with_ageing_on_it_still_lands_on_the_held_plant() -> None:
    """Each solve starts from its neighbour's battery health, and stops by the same rule."""
    none = mj.Choice(biomass=(("residues", 0.0),))
    inp = dataclasses.replace(
        _with(JOINT, RESIDUES),
        biomass_held_kw={"residues": 0.0},
        asset_ageing={"ws05.asset_ageing_enabled": True},
    )
    result, _, _ = mj.run_joint(inp, mj.JointSources(staged=none))
    assert result.status == "computed", result.message
    alone = mb.run_mgpy(dataclasses.replace(inp, assumptions=SMALL))[0]
    for k, v in alone.sizes.items():
        assert result.sizes[k].value == pytest.approx(v.value, rel=1e-6), k
    assert result.costed["npc_usd"] == pytest.approx(alone.costed["npc_usd"], rel=1e-6)


def _expanded(inp: mb.MgpyInputs, kw: float) -> dict[str, Any]:
    one = dataclasses.replace(inp, biomass_held_kw={"residues": kw})
    pl = mb.payload(one)[0]
    pl["bounds"] = True
    pl["biomass"] = {**pl["biomass"], "bounds": True}
    return mb.solve_payload({**pl, "stage": "expand"})


def test_a_held_units_slope_bounds_every_other_size_from_below() -> None:
    """The cost of a choice is convex in its held sizes, so the plane at one solved size, its
    reduced cost the slope, lies under the cost of every other size."""
    inp = _with({**JOINT, "mgpy.signed_salvage": True}, RESIDUES, gasifier_genset_usd_kw=1200.0)
    at20 = _expanded(inp, 20.0)["main"]
    slope = at20["report"]["slopes_usd_kw"]["bio:2"]
    assert slope != 0.0
    for kw in (0.0, 10.0, 30.0):
        other = _expanded(inp, kw)["main"]["npc"]
        assert other >= at20["npc"] + slope * (kw - 20.0) - 0.01, kw


def test_a_units_own_cost_on_the_rest_freed_is_a_lower_bound() -> None:
    """A unit's size enters the objective only through its own cost (investment, O&M, signed
    salvage), linear in it; the rest can only get cheaper as capacity grows. So the least the rest
    can cost, the units free, plus a choice's own unit cost never exceeds that choice's cost."""
    inp = _with({**JOINT, "mgpy.signed_salvage": True}, RESIDUES, gasifier_genset_usd_kw=1200.0)
    src = mj.JointSources()
    pl = mb.payload(dataclasses.replace(inp, biomass_held_kw=None))[0]
    per_kw = mj.unit_costs(pl, inp, src)
    pl["params"] = mj.free_units(pl["params"], inp, src)
    rest = mb.solve_payload({**pl, "stage": "expand"})["main"]["npc"]
    for kw in (0.0, 20.0, 30.0):
        held = _expanded(inp, kw)["main"]["npc"]
        assert rest + per_kw["bio:residues"] * kw <= held + 0.01, kw


@pytest.mark.parametrize("usd", [1200.0, 2400.0])
def test_the_pruned_search_finds_the_full_searchs_plant_with_fewer_solves(usd: float) -> None:
    stages: dict[bool, list[str]] = {True: [], False: []}
    results = {}
    for prune in (True, False):

        def solver(pl: dict[str, Any], prune: bool = prune) -> dict[str, Any]:
            stages[prune].append(pl["stage"])
            return mb.solve_payload(pl)

        inp = _with(
            {**JOINT, "mgpy.joint_prune": prune, "mgpy.signed_salvage": True},
            RESIDUES,
            DUNG,
            gasifier_genset_usd_kw=usd,
            biogas_plant_usd_kw=usd,
        )
        staged = mj.Choice(biomass=(("residues", 0.0), ("dung", 0.0)))
        results[prune] = mj.run_joint(inp, mj.JointSources(staged=staged), solver)[0]
    assert results[True].joint["chosen"] == results[False].joint["chosen"]
    assert results[True].costed["npc_usd"] == pytest.approx(results[False].costed["npc_usd"])
    assert stages[True].count("expand") <= stages[False].count("expand")
    pruned = [c for c in results[True].joint["candidates"] if c["ground"] == mj.PRUNED]
    for c in pruned:
        # what the full search found for a skipped choice: never below the plant chosen
        full = next(
            x for x in results[False].joint["candidates"] if x["biomass_kw"] == c["biomass_kw"]
        )
        assert full["bound_usd"] >= c["bound_usd"] - 0.01


def test_a_failed_search_is_a_failed_step() -> None:
    def broken(pl: dict[str, Any]) -> dict[str, Any]:
        raise TimeoutError("the solve ran out of time")

    result, files, _ = mj.run_joint(_with(JOINT, RESIDUES), mj.JointSources(), broken)
    assert result.status == "failed" and "ran out of time" in str(result.message) and not files


def test_two_wind_classes_are_two_sources_under_one_cap() -> None:
    inp = _with(JOINT)
    hours = np.arange(8760)
    mixes = tuple(
        mb.WindMix(
            profile=np.clip(0.5 + 0.4 * np.sin(hours / 37.0 + i), 0.0, 1.0),
            usd_kw=200.0,
            om_share=0.03,
            life_years=20.0,
            max_kw=4.0,
            largest_class=f"class {i}",
            largest_rated_kw=1.0 + i,
            price_installed=True,
        )
        for i in range(2)
    )
    result, _, used = mj.run_joint(inp, mj.JointSources(wind=mixes))
    assert result.status == "computed", result.message
    relaxed = result.joint["relaxed"][0]["wind_kw"]
    assert set(relaxed) == {"class 0", "class 1"} and 0.0 < sum(relaxed.values()) <= 4.0 + 1e-6
    assert used.wind is not None and used.wind.units >= 1
    assert used.wind.held_kw == used.wind.units * used.wind.largest_rated_kw <= 4.0


# ------------------------------------------------------------------------ the salvage sign


def test_a_short_lived_generator_no_longer_buys_pv_to_lift_the_salvage() -> None:
    """MicroGridsPy 2.1 gives a generator that dies before the project ends a negative salvage,
    and declares the sum non-negative: the plant then buys PV it does not need."""
    short = {"gasifier_life_years": 1.0}
    held = {"residues": 20.0}
    before, after = (
        mb.run_mgpy(
            dataclasses.replace(
                _with({**SMALL, "mgpy.signed_salvage": on}, RESIDUES, **short),
                biomass_held_kw=held,
            )
        )[0]
        for on in (False, True)
    )
    assert before.npc_parts["salvage"].value == 0.0
    assert float(after.npc_parts["salvage"].value or 0.0) < 0.0
    assert after.sizes["pv_kwp"].value < 0.5 * before.sizes["pv_kwp"].value


# ------------------------------------------------------------------------ the final year's cap


def _cloudy() -> mb.MgpyInputs:
    """A village with no affordable diesel, whose eight reduced days miss its cloudy ones."""
    rng = np.random.default_rng(4)
    v = _with({**SMALL}, cost_of_lost_load_usd_kwh=0.05)
    sun = v.pv_per_kwp * np.repeat(rng.choice([0.15, 0.6, 1.0], 365, p=[0.3, 0.2, 0.5]), 24)
    return dataclasses.replace(
        v, pv_per_kwp=sun, diesel_usd_l=v.diesel_usd_l.model_copy(update={"value": 400.0})
    )


def test_the_cap_is_held_on_the_final_years_hours() -> None:
    inp = _cloudy()
    free = mb.run_mgpy(
        dataclasses.replace(inp, assumptions={**SMALL, "mgpy.cap_final_year": False})
    )[0]
    assert not free.final_year["within_cap"]
    held = mb.run_mgpy(
        dataclasses.replace(inp, assumptions={**SMALL, "mgpy.cap_final_year": True})
    )[0]
    assert held.status == "computed", held.message
    assert held.final_year["within_cap"]
    rec = held.final_year["cap_held"]
    assert rec["share_before"] == pytest.approx(free.final_year["unserved_share"], abs=1e-5)
    assert rec["grown"]["pv_kwp"] + rec["grown"]["battery_kwh"] > 0
    # the inverter-charger keeps it inside too
    capped = held.costed["battery_inverter"]["check"]["capped"]
    assert capped["unserved_kwh"] <= rec["cap"] * capped["demand_kwh"] + 0.02


def test_a_final_year_inside_the_cap_is_left_alone() -> None:
    inp = _with({**SMALL, "mgpy.cap_final_year": True})
    result = mb.run_mgpy(inp)[0]
    assert result.final_year.pop("cap_held")["grown"] is None
    off = _with({**SMALL, "mgpy.cap_final_year": False})
    _same(
        result.model_copy(update={"parameters": {}}),
        mb.run_mgpy(off)[0].model_copy(update={"parameters": {}}),
    )


# ------------------------------------------------------------------------ the steps


def test_each_steps_pv_and_battery_is_bought_in_its_year() -> None:
    inp = _with({**SMALL, "mgpy.steps_when_built": True})
    result = mb.run_mgpy(inp)[0]
    step = mb.as_block6(result, inp)["second_step"]
    rows = result.sizes_by_step
    assert step["by_year"]["pv_kwp"]["0"] == pytest.approx(
        rows[0]["pv_kwp"] / rows[-1]["pv_kwp"], abs=1e-6
    )
    assert sum(step["by_year"]["pv_kwp"].values()) == pytest.approx(1.0, abs=1e-6)
    stages = costing._stages(step)
    assert set(stages["pv_module"]) == {0, 1} and stages["inverter_pv"] == stages["pv_module"]
    assert set(stages.get("battery_lfp", {0: 1.0})) <= {0, 1}
    assert "battery_inverter" not in stages and "genset" not in stages
    assert "second_step" not in mb.as_block6(
        result, _with({**SMALL, "mgpy.steps_when_built": False})
    )


# ------------------------------------------------------------------------ the re-run offer


def test_the_re_run_is_offered_where_the_plant_has_no_source_of_its_own() -> None:
    """The biomass reading is on in every run, so the offer was never made."""
    from gisele.api.mgpy_run import READINGS_OFF, SOURCES_NO_RERUN, rerun_offer

    inp = dataclasses.replace(_with(JOINT, RESIDUES), biomass_held_kw={"residues": 0.0})
    assert rerun_offer(inp, False) == {"rerun": None}
    assert rerun_offer(inp, True)["rerun"] == {
        "supply_engine": "mgpy",
        "assumptions": READINGS_OFF,
    }
    built = dataclasses.replace(inp, biomass_held_kw={"residues": 20.0})
    assert rerun_offer(built, True) == {"rerun": None, "rerun_note": SOURCES_NO_RERUN}
    off = dataclasses.replace(inp, assumptions={**SMALL, "mgpy.sources": "held"})
    assert rerun_offer(off, True) == {"rerun": None, "rerun_note": SOURCES_NO_RERUN}
