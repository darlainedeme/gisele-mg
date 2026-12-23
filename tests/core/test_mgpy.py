"""MicroGridsPy as block 6's reported engine: the headless port solves on the run's inputs with
HiGHS, its results come back as block 6's typed output, and the agreement test reads against the
preview LP. A two-year village on a reduced year of eight days keeps the solve to seconds."""

from __future__ import annotations

import re
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6.supply import (
    MARGIN_OFF,
    Lifetimes,
    Money,
    annuity,
    battery_life_years,
    prices,
    unit_npc,
)
from gisele.core.block6.supply import PARAMS as P6
from gisele.core.costs import parse_catalogue
from gisele.core.params import resolve, values
from gisele.core.types import Tag, Value
from gisele.data import adapters

PORT = Path(mb.__file__).parent / "mgpy"
SMALL = {
    "mgpy.representative_days": 4,
    "mgpy.reduced_year_days": 8,
    "mgpy.step_duration_years": 1,
}


def _village(years: int = 2) -> mb.MgpyInputs:
    hours = np.arange(8760)
    day = (hours % 24).astype(float)
    # an evening peak over a daytime base, growing 20% a year
    shape = 2.0 + 3.0 * np.exp(-(((day - 19.0) / 2.0) ** 2)) + 1.0 * (day > 7) * (day < 17)
    load = {y: shape * (1.2 ** (y - 1)) for y in range(1, years + 1)}
    sun = np.clip(np.sin((day - 6.0) / 12.0 * np.pi), 0.0, None) * 0.8
    text, _ = adapters.COST_CATALOGUE.text(None)
    return mb.MgpyInputs(
        site_id="village",
        load_by_year=load,
        pv_per_kwp=sun,
        catalogue=parse_catalogue(text),
        diesel_usd_l=Value(value=1.5, unit="USD/l", tag=Tag.PROXY),
        discount_rate=Value(value=0.08, unit="per year", tag=Tag.DEFAULT),
        # whole units off, as the tests that predate their default (block6/26) were written;
        # tests/core/test_mgpy_genset_units.py turns them on by name
        block6=values(resolve(P6, {"block6.genset_units": False}, "block6")),
        project_years=years,
        preview={"pv_kwp": 20.0, "battery_kwh": 40.0, "genset_kw": 3.0, "npc_usd": 50000.0},
        tariff={"kind": "fixed_point", "tariff_usd_kwh": 0.4, "rule": "where they meet"},
        assumptions=SMALL,
    )


def test_the_port_runs_headless() -> None:
    """Nothing in the port imports a GUI or a plotting library."""
    for path in PORT.glob("*.py"):
        text = path.read_text()
        for lib in ("matplotlib", "tkinter", "spyder", "PyQt", "plotly"):
            assert not re.search(rf"^\s*(import|from)\s+{lib}", text, re.M), (path.name, lib)
        assert "Parameters.dat" not in re.sub(r'""".*?"""|#.*', "", text, flags=re.S), path.name


def test_the_payload_is_micro_gridspys_units_and_the_reduced_year() -> None:
    inp = _village()
    pl, params_in, used, notes = mb.payload(inp)
    p = pl["params"]
    # W, Wh and USD per watt: a kWp of PV is one unit of 1,000 W
    assert p["RES_Nominal_Capacity"] == {1: 1000.0}
    assert p["RES_Specific_Investment_Cost"][1] == pytest.approx(used["pv_usd_kwp"] / 1000.0)
    assert p["Real_Discount_Rate"] == 0.08 and p["Years"] == 2
    assert p["Grid_Connection"] == 0 and p["Multiobjective_Optimization"] == 0
    assert p["MILP_Formulation"] == 0 and p["Greenfield_Investment"] == 1
    # the reduced year: its periods stand for 365 / days each in the operating costs
    days = len(pl["days"]["reduced_year"])
    assert p["Periods"] == 24 * days and pl["scale"] == pytest.approx(365.0 / days)
    # (the price used is recorded to four decimals)
    assert p["Fuel_Specific_Start_Cost"][1] == pytest.approx(
        used["fuel_usd_l"] * pl["scale"], rel=1e-5
    )
    assert len(pl["demand"]["1,1"]) == p["Periods"] and len(pl["res"]["1,1"]) == p["Periods"]
    # the final year's check on its 8,760 hours
    assert len(pl["check"]["demand"]["1,1"]) == 8760 and pl["check"]["params"]["Years"] == 1
    assert params_in["milp"].value is False
    assert any("rides on the fuel price" in n for n in notes)


def test_a_small_village_solves_and_reads_back() -> None:
    result, files = mb.run_mgpy(_village())
    assert result.status == "computed", result.message
    assert result.solve["solver"].startswith("HiGHS")
    assert "optimal" in result.solve["termination"]
    # it stopped on convergence, on one thread with a fixed seed
    assert result.solve["stop_rule"] == "the LP's optimum"
    assert result.solve["highs_options"]["threads"] == 1
    assert result.solve["highs_options"]["random_seed"] == 0
    assert result.solve["safety_limit_s"] == 7200.0
    assert [r["step"] for r in result.sizes_by_step] == [1, 2]
    # capacity only grows from one step to the next
    a, b = result.sizes_by_step
    assert b["pv_kwp"] >= a["pv_kwp"] - 1e-6 and b["battery_kwh"] >= a["battery_kwh"] - 1e-6
    assert result.sizes["pv_kwp"].value == b["pv_kwp"]
    assert result.npc_usd is not None and result.npc_usd.value > 0
    assert result.lcoe_usd_kwh is not None and result.lcoe_usd_kwh.value > 0
    # every year, the final year's twelve months and typical days, the battery and the
    # generator, MicroGridsPy's own tables, the agreement test
    assert [r["year"] for r in result.yearly] == [1, 2]
    assert len(result.monthly_energy_kwh) == 12 and len(result.typical_days) == 12 * 24
    assert result.final_year["check"].startswith("the final year's 8,760 hours")
    fy = result.final_year
    assert fy["served_kwh"] + fy["unserved_kwh"] == pytest.approx(fy["demand_kwh"], abs=0.2)
    assert result.battery["degradation"].startswith("Asset ageing")
    assert result.generator["partial_load"]["status"] == "not computed"
    assert {"Costs", "Size", "Yearly cash flows"} <= set(result.tables)
    rows = {r["quantity"]: r for r in result.agreement["rows"]}
    assert rows["PV, kWp"]["preview"] == 20.0 and rows["PV, kWp"]["threshold"] == 0.15
    assert result.agreement["within"] in (True, False)
    assert {"dispatch_by_year.parquet", "dispatch_final_year.parquet"} <= set(files)
    dispatch = pq.read_table(BytesIO(files["dispatch_final_year.parquet"]))
    unserved = np.maximum(dispatch["unserved_kw"].to_numpy(), 0.0)
    report = result.service_continuity
    assert report.status == "computed" and report.period == "final year 2 (8,760 hours)"
    assert report.unserved_kwh.value == pytest.approx(float(unserved.sum()), rel=1e-6)
    assert report.hours_with_unserved_load.value == int((unserved > 0).sum())


def test_the_milp_sensitivity_solves_with_highs_and_lets_the_generator_stop() -> None:
    """The named sensitivity: whole units and the generator's part-load curve. Upstream's
    battery single-flow binary times a variable is a product HiGHS cannot take, and its
    part-load units are all on in every hour; the port's MILP is linear and a unit may be
    off (resolution.py, `gisele:`)."""
    inp = _village()
    inp.assumptions = {**SMALL, "mgpy.milp": True}
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    assert "optimal" in result.solve["termination"]
    assert result.solve["stop_rule"] == "within the MILP's relative gap of 0.01"
    # whole units: PV in 1 kW modules, the generator in units of the preview's size
    unit_kw = result.generator["partial_load"]["unit_kw"]
    assert unit_kw == 3.0
    assert result.sizes["pv_kwp"].value == round(result.sizes["pv_kwp"].value)
    assert result.sizes["genset_kw"].value % unit_kw == pytest.approx(0.0, abs=1e-6)
    # the generator stops under the midday sun rather than idling at its minimum
    assert result.generator["partial_load"]["status"] == "computed"
    assert result.generator["running_hours_final_year"] < 8760
    assert result.battery["hours_charging_and_discharging"] == 0
    assert any("the MILP departs from MicroGridsPy 2.1" in n for n in result.notes)


def test_an_infeasible_loop_leaves_nothing_to_size() -> None:
    out = mb.not_run("village", "the loop is infeasible at block9")
    assert out.status == "not_run" and "infeasible" in (out.message or "")


def test_the_agreement_test_reads_the_thresholds() -> None:
    preview = {"npc_usd": 100.0, "pv_kwp": 10.0, "battery_kwh": 20.0, "genset_kw": 2.0}
    near = mb.agreement(preview, {"npc_usd": 109.0, "pv_kwp": 11.4, "battery_kwh": 23.9})
    assert near["within"] is True
    far = mb.agreement(preview, {"npc_usd": 111.0, "pv_kwp": 10.0, "battery_kwh": 20.0})
    assert far["within"] is False and "MicroGridsPy's sizes are the ones" in far["statement"]
    none = mb.agreement(None, {"npc_usd": 1.0})
    assert none["within"] is None


def test_its_sizing_reads_back_in_block_6s_shape() -> None:
    """The preview-first design: MicroGridsPy's result in block 6's output shape, the
    fields block 8 prices and block 9 and the loop read, its NPC costed as block 6 costs
    the preview's, line by line under the preview's names."""
    inp = _village()
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    out = mb.as_block6(result, inp, design_year=2, network_losses={"share": {"value": 0.05}})
    assert out["status"] == "computed" and out["engine"] == result.engine
    assert out["service_continuity"] == result.service_continuity.model_dump(mode="json")
    sizes = out["sizes"]
    assert sizes["pv_kwp"]["value"] == pytest.approx(result.sizes["pv_kwp"].value, abs=1e-5)
    bat = result.sizes["battery_kwh_usable"].value
    assert sizes["battery_kwh_usable"]["value"] == pytest.approx(bat, abs=1e-5)
    assert sizes["genset_new_kw"]["value"] == pytest.approx(sizes["genset_kw"]["value"])
    # the inverter-charger on MicroGridsPy's largest discharge, at most the C-rate times
    # the usable capacity, checked on the final year capped at it: no unmet load added
    inv = result.costed["battery_inverter"]
    assert sizes["battery_inverter_kw"]["value"] == pytest.approx(inv["kw"], abs=1e-5)
    assert inv["kw"] >= inv["discharge_peak_kw"] - 1e-6
    if not inv["raised"]:
        assert inv["kw"] == pytest.approx(inv["discharge_peak_kw"], abs=1e-4)
    assert inv["kw"] <= 0.5 * float(bat) + 1e-6  # type: ignore[arg-type]
    check = inv["check"]
    assert check["capped"]["discharge_peak_kw"] <= inv["kw"] + 1e-3
    assert check["capped"]["charge_peak_kw"] <= inv["kw"] + 1e-3
    assert check["extra_unserved_kwh"] <= mb.UNMET_TOLERANCE_KWH
    shares = out["shares"]
    assert shares["renewable"]["value"] + shares["diesel"]["value"] == pytest.approx(1.0)
    assert shares["network_losses"]["value"] == 0.05
    npc = out["npc"]
    assert set(npc) == {
        "pv",
        "battery",
        "battery_inverter",
        "genset_new",
        "genset_existing",
        "fuel",
        "genset_running_om",
        "total",
        "lost_load_penalty",
    }
    lines = sum(v["value"] for k, v in npc.items() if k not in ("total", "lost_load_penalty"))
    assert npc["total"]["value"] == pytest.approx(lines, abs=0.05)
    assert npc["total"]["value"] == pytest.approx(result.costed["npc_usd"], abs=0.01)
    # MicroGridsPy's own objective stays beside it
    assert result.costed["objective_npc_usd"] == pytest.approx(
        mb.npc_without_lost_load(result), abs=0.01
    )
    # the fuel year by year, as block 8 prices it, and lives no longer than the calendar
    assert sorted(out["fuel"]["litres_by_year"]) == ["1", "2"]
    assert 0.5 <= out["battery"]["life_years_used"]["value"] <= 10.0
    assert out["genset"]["life_years_used"]["value"] >= 0.5
    assert out["design_year"] == 2 and out["lcoe_usd_kwh"]["value"] > 0


def test_block_6s_shape_carries_the_final_years_flows() -> None:
    """The report's energy balance draws block 6's flows: on MicroGridsPy they are its final year's,
    beside the load, served and unserved already there, so the balance is no longer the unserved
    energy alone. The PV used is the PV less what spills, and the months add up to the year."""
    inp = _village()
    losses = {y: np.full(8760, 0.25) for y in inp.load_by_year}
    inp = mb.MgpyInputs(**{**inp.__dict__, "losses_by_year": losses})
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    fy = result.final_year
    e = mb.as_block6(result, inp, design_year=2)["energy_kwh"]
    got = {k: e[k]["value"] for k in mb.energy_flows(fy, 0.0)}
    assert got["pv_available"] == pytest.approx(fy["pv_kwh"])
    assert got["pv_curtailed"] == pytest.approx(fy["curtailed_kwh"])
    assert got["pv_used"] == pytest.approx(fy["pv_kwh"] - fy["curtailed_kwh"])
    assert got["battery_discharge"] == pytest.approx(fy["battery_discharge_kwh"])
    assert got["genset"] == pytest.approx(fy["genset_kwh"])
    assert got["network_losses"] == pytest.approx(0.25 * 8760)
    assert all(e[k]["unit"] == "kWh/year" for k in got)
    months = result.monthly_energy_kwh
    for key, month_key in (("pv_used", "pv_used_kwh"), ("genset", "genset_kwh")):
        assert got[key] == pytest.approx(sum(m[month_key] for m in months), abs=0.5)


def test_the_re_cost_rebuilds_micro_gridspys_own_lines() -> None:
    """The re-cost reads MicroGridsPy's sizes as MicroGridsPy costs them: its investment,
    O&M and salvage rebuilt from the sizes at each step match what it reports."""
    result, _ = mb.run_mgpy(_village())
    assert result.status == "computed", result.message
    for key, (rebuilt, reported) in result.costed["checks"].items():
        assert rebuilt == pytest.approx(reported, abs=0.05), key


def test_both_engines_cost_the_same_sizing_alike() -> None:
    """One accounting: a MicroGridsPy sizing with one step, costed by the re-cost, equals the
    preview's unit NPCs times the same sizes, line by line, with the lives from the same cycles and
    running hours and the same fuel."""
    inp = _village(years=20)
    # This test is one accounting at fixed lives, not ageing, so it names ageing off
    inp.asset_ageing = {"ws05.asset_ageing_enabled": False}
    p6 = inp.block6
    pr = prices(inp.catalogue, p6)
    r, n = 0.08, 20
    pv, bat, binv, gen = 30.0, 60.0, 12.0, 4.0
    cycles, running = 300.0, 1200.0
    gen_kwh = 5000.0
    params, used, _ = mb.mgpy_parameters(inp, values(resolve(mb.PARAMS, {}, "mgpy")), pr, 8.0)
    af = annuity(r, n)
    litres = float(p6["genset_fuel_l_per_kwh"])
    diesel = float(inp.diesel_usd_l.value)  # type: ignore[arg-type]
    fuel_price = diesel / float(used["diesel_share_of_fuel_price"])
    main = {
        "discount_rate": r,
        "years_steps": [[y, 1] for y in range(1, n + 1)],
        "steps": [1],
        "pv_units": {1: pv},
        "battery_wh": {1: bat * 1000.0},
        "genset_w": {1: gen * 1000.0},
        # MicroGridsPy's fuel line: the energy's litres at the fuel price, each year
        "fuel": af * gen_kwh * litres * fuel_price,
        "lost_load": 0.0,
        "npc": 0.0,
        "investment": 0.0,
        "om": 0.0,
        "salvage": 0.0,
    }
    cc = mb.costed(inp, main, params, used, {"rating_kw": binv}, cycles, running, 1.0)
    life = cc["lives"]
    unit = unit_npc(
        pr,
        Lifetimes(battery_years=life["battery_years"], genset_years=life["genset_years"]),
        Money(rate=r, years=n, diesel_usd_l=diesel, peak_kw=8.0),
        p6,
        0.0,
    )
    parts = cc["parts"]
    assert parts["pv"] == pytest.approx(unit.pv_kwp * pv, rel=1e-6)
    assert parts["battery"] == pytest.approx(unit.battery_kwh * bat, rel=1e-6)
    assert parts["battery_inverter"] == pytest.approx(unit.battery_inverter_kw * binv, rel=1e-6)
    assert parts["genset_new"] == pytest.approx(unit.genset_kw * gen, rel=1e-6)
    assert parts["fuel"] == pytest.approx(af * gen_kwh * litres * diesel, rel=1e-5)
    assert parts["fuel"] + parts["genset_running_om"] == pytest.approx(
        unit.energy_genset_kwh * gen_kwh, rel=1e-5
    )
    assert life["battery_years"] == battery_life_years(pr, cycles)


def test_the_inverter_rating_rises_to_the_least_that_adds_no_unmet_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rating is MicroGridsPy's largest discharge; when the final year re-dispatched with charge
    and discharge capped at it adds unmet load, the rating rises to the least that adds none. A
    stand-in for the solve: 60 kWh of battery, a 12 kW discharge peak, and unmet load below 20 kW of
    charge."""
    e_wh, n = 60_000.0, 8760

    def one(part: dict, pl: object, fix: object, limit_s: float | None = None) -> dict:  # type: ignore[type-arg]
        rating_kw = e_wh / float(part["params"]["Maximum_Battery_Charge_Time"]) / 1000.0
        unmet_kwh = max(0.0, 20.0 - rating_kw) * 100.0
        zero = [0.0] * n
        series = {
            "unserved": [[unmet_kwh * 1000.0 / n] * n],
            "curtailed": [zero],
            "genset": [zero],
            "charge": [[min(rating_kw, 30.0) * 1000.0, *zero[1:]]],
            "discharge": [[12_000.0, *zero[1:]]],
        }
        return {"series": series}

    monkeypatch.setattr(mb, "_one", one)
    params = {
        "Maximum_Battery_Charge_Time": 2.0,  # 0.5 C: 30 kW
        "Maximum_Battery_Discharge_Time": 2.0,
        "Generator_Efficiency": {1: 0.3},
    }
    pl = {"check": {"params": params, "demand": {}, "res": {}}}
    fix = {"battery_wh": e_wh, "genset_w": 5000.0, "pv_units": 10.0}
    main = {"series": {"discharge": [[12_000.0]], "charge": [[30_000.0]]}}
    out = mb.inverter_check(pl, main, one({"params": params}, pl, fix), fix)
    assert out["discharge_peak_kw"] == 12.0 and out["cap_kw"] == 30.0
    assert out["tried"][0] == {"rating_kw": 12.0, "unserved_kwh": 800.0}
    assert out["raised"] is True and out["checked"] is True and out["stopped"] is None
    # the least, the bisection closed to 1% of the rating whatever the steps it took
    assert 19.9999 <= out["rating_kw"] <= 20.0 / (1.0 - mb.RATING_PRECISION_SHARE)
    tried = sorted(t["rating_kw"] for t in out["tried"])
    above = [r for r in tried if r >= 19.9999]
    below = [r for r in tried if r < 19.9999]
    assert max(above[0] - max(below), 0.0) <= mb.RATING_PRECISION_SHARE * above[0] + 1e-9
    assert out["capped"]["unserved_kwh"] <= out["uncapped"]["unserved_kwh"]


def _demand_stub(
    e_wh: float, demand_kwh: float, unmet_at: Callable[[float], float]
) -> Callable[..., dict]:  # type: ignore[type-arg]
    """A stand-in for the solve with a final year's demand: the unmet load (kWh a year) at a
    rating from `unmet_at`, the demand spread over the 8,760 hours."""
    n = 8760

    def one(part: dict, pl: object, fix: object, limit_s: float | None = None) -> dict:  # type: ignore[type-arg]
        rating_kw = e_wh / float(part["params"]["Maximum_Battery_Charge_Time"]) / 1000.0
        zero = [0.0] * n
        return {
            "series": {
                "demand": [[demand_kwh * 1000.0 / n] * n],
                "unserved": [[unmet_at(rating_kw) * 1000.0 / n] * n],
                "curtailed": [zero],
                "genset": [zero],
                "charge": [[min(rating_kw, 30.0) * 1000.0, *zero[1:]]],
                "discharge": [[12_000.0, *zero[1:]]],
            }
        }

    return one


def test_a_cap_that_adds_little_unmet_load_keeps_the_rating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A USD 0.0014 tariff move must not move the rating from 42.7 to 66.5 kW. The cap may now add
    up to `mgpy.inverter_unmet_share` of the final year's demand (0.1%, 139.6 kWh there): the rating
    stays the largest discharge, and the unmet load it adds is reported."""
    e_wh, demand = 60_000.0, 139_552.359
    one = _demand_stub(e_wh, demand, lambda r: 96.89 + (22.0 if r < 29.9 else 0.0))
    monkeypatch.setattr(mb, "_one", one)
    params = {
        "Maximum_Battery_Charge_Time": 2.0,
        "Maximum_Battery_Discharge_Time": 2.0,
        "Generator_Efficiency": {1: 0.3},
    }
    pl = {"check": {"params": params, "demand": {}, "res": {}}}
    fix = {"battery_wh": e_wh, "genset_w": 5000.0, "pv_units": 10.0}
    main = {"series": {"discharge": [[12_000.0]], "charge": [[30_000.0]]}}
    out = mb.inverter_check(pl, main, one({"params": params}, pl, fix), fix)
    assert out["unmet_tolerance_kwh"] == pytest.approx(139.552)
    assert out["raised"] is False and out["rating_kw"] == 12.0
    assert out["capped"]["unserved_kwh"] - out["uncapped"]["unserved_kwh"] == pytest.approx(22.0)
    # the same check held to the old 0.01 kWh raises it to the C-rate cap's neighbourhood
    strict = mb.inverter_check(
        {**pl, "inverter_unmet_share": 0.0}, main, one({"params": params}, pl, fix), fix
    )
    assert strict["raised"] is True and strict["rating_kw"] >= 29.9


def test_a_cap_that_adds_more_raises_the_rating_to_the_least_within_the_share(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Over the share the rating still rises, to the least whose cap adds no more than it:
    100,000 kWh of demand gives 100 kWh, and the unmet load (20 - rating) x 100 kWh a year
    is within it from 19 kW."""
    e_wh = 60_000.0
    one = _demand_stub(e_wh, 100_000.0, lambda r: max(0.0, 20.0 - r) * 100.0)
    monkeypatch.setattr(mb, "_one", one)
    params = {
        "Maximum_Battery_Charge_Time": 2.0,
        "Maximum_Battery_Discharge_Time": 2.0,
        "Generator_Efficiency": {1: 0.3},
    }
    pl = {"check": {"params": params, "demand": {}, "res": {}}}
    fix = {"battery_wh": e_wh, "genset_w": 5000.0, "pv_units": 10.0}
    main = {"series": {"discharge": [[12_000.0]], "charge": [[30_000.0]]}}
    out = mb.inverter_check(pl, main, one({"params": params}, pl, fix), fix)
    assert out["unmet_tolerance_kwh"] == pytest.approx(100.0)
    assert out["raised"] is True
    assert 18.9999 <= out["rating_kw"] <= 19.0 / (1.0 - mb.RATING_PRECISION_SHARE)
    assert out["capped"]["unserved_kwh"] - out["uncapped"]["unserved_kwh"] <= 100.0 + 1e-6


def test_the_inverter_rating_never_depends_on_the_time_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same inputs give the same rating however busy the machine. The time left in the step's
    safety limit is each re-dispatch's own limit, never a reason to stop: a lot or a little gives
    the same re-dispatches and the same rating, and none left fails the step with no rating rather
    than keep one from a check cut short."""
    e_wh, n = 60_000.0, 8760
    limits: list[float | None] = []

    def one(part: dict, pl: object, fix: object, limit_s: float | None = None) -> dict:  # type: ignore[type-arg]
        limits.append(limit_s)
        rating_kw = e_wh / float(part["params"]["Maximum_Battery_Charge_Time"]) / 1000.0
        zero = [0.0] * n
        unmet_wh = max(0.0, 17.3 - rating_kw) * 100_000.0
        return {
            "series": {
                "unserved": [[unmet_wh / n] * n],
                "curtailed": [zero],
                "genset": [zero],
                "charge": [[min(rating_kw, 30.0) * 1000.0, *zero[1:]]],
                "discharge": [[12_000.0, *zero[1:]]],
            }
        }

    monkeypatch.setattr(mb, "_one", one)
    params = {
        "Maximum_Battery_Charge_Time": 2.0,
        "Maximum_Battery_Discharge_Time": 2.0,
        "Generator_Efficiency": {1: 0.3},
    }
    pl = {"check": {"params": params, "demand": {}, "res": {}}}
    fix = {"battery_wh": e_wh, "genset_w": 5000.0, "pv_units": 10.0}
    main = {"series": {"discharge": [[12_000.0]], "charge": [[30_000.0]]}}
    base = one({"params": params}, pl, fix)
    plenty = mb.inverter_check(pl, main, base, fix, lambda: 7200.0)
    assert set(limits[1:]) == {7200.0}  # each re-dispatch held to the time left
    limits.clear()
    short = mb.inverter_check(pl, main, base, fix, lambda: 0.5)
    assert set(limits) == {0.5}
    assert short == plenty and plenty["checked"] is True

    def none_left() -> float:
        raise mb.SafetyLimit("MicroGridsPy had not finished at its safety limit")

    with pytest.raises(mb.SafetyLimit):
        mb.inverter_check(pl, main, base, fix, none_left)


def test_a_solve_stopped_by_its_safety_limit_keeps_no_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HiGHS at its safety limit with a feasible point in hand: the solve fails, with no answer and
    no GLPK in its place, since a solver's best at a deadline depends on the machine."""
    from pyomo.contrib.appsi import solvers

    from gisele.core.block6.mgpy import resolution

    seen: dict[str, object] = {}

    class Stopped:
        termination_condition = "TerminationCondition.maxTimeLimit"
        best_feasible_objective = 123.0

    class FakeHighs:
        def __init__(self) -> None:
            self.config = type("C", (), {})()
            self.highs_options: dict[str, object] = {}

        def available(self) -> bool:
            return True

        def solve(self, instance: object) -> Stopped:
            seen["options"] = dict(self.highs_options)
            seen["limit"] = self.config.time_limit
            return Stopped()

    def no_glpk(name: str) -> object:
        raise AssertionError("GLPK must not answer for a solve stopped by the clock")

    monkeypatch.setattr(solvers, "Highs", FakeHighs)
    monkeypatch.setattr("pyomo.environ.SolverFactory", no_glpk)
    with pytest.raises(resolution.SafetyLimit, match="safety limit of 60 s"):
        resolution.solve(object(), milp=True, safety_limit_s=60.0, highs_options={"threads": 8})
    assert seen["limit"] == 60.0
    # the fixed thread and seed win over anything passed
    assert seen["options"] == {"threads": 1, "random_seed": 0}


def test_one_set_of_battery_economics() -> None:
    """The battery's life is its calendar or cycle life, whichever comes first, in both
    engines; MicroGridsPy's wear per kWh cycled is the same cells' price over twice the
    same cycle life, and it prices no electronics."""
    inp = _village()
    pr = prices(inp.catalogue, inp.block6)
    assert battery_life_years(pr, 100.0) == pr.battery_calendar  # the calendar first
    assert battery_life_years(pr, 900.0) == pytest.approx(pr.battery_cycles / 900.0)
    assert battery_life_years(pr, 0.0) == pr.battery_calendar
    pl, _, used, notes = mb.payload(inp)
    cells = pr.markup * pr.battery_kwh
    assert used["battery_usd_kwh_usable"] == pytest.approx(cells, abs=1e-3)
    assert pl["check"]["params"]["Battery_Specific_Electronic_Investment_Cost"] == 0.0
    assert used["battery_wear_usd_per_kwh_cycled"] == pytest.approx(
        cells / (2.0 * pr.battery_cycles), abs=1e-6
    )
    assert any("inverter-charger is sized from its dispatch" in n for n in notes)


def test_micro_gridspy_serves_block3s_safety_margin_once() -> None:
    """MicroGridsPy serves what block 6 serves, the meters' load, block 3's safety margin on it and
    block 7's losses, which the margin does not mark up; the load at the meters in block 6's shape
    stays the meters'."""
    inp = _village()
    losses = {y: np.full(8760, 0.25) for y in inp.load_by_year}
    margin = Value(value=0.10, unit="share", tag=Tag.DEFAULT)
    plain = mb.served_by_year(mb.MgpyInputs(**{**inp.__dict__, "losses_by_year": losses}))
    on = mb.MgpyInputs(**{**inp.__dict__, "losses_by_year": losses, "safety_margin": margin})
    served = mb.served_by_year(on)
    for y, load in inp.load_by_year.items():
        assert served[y] == pytest.approx(load * 1.1 + 0.25)
        assert plain[y] == pytest.approx(load + 0.25)
    pl, _, _, _ = mb.payload(on)
    peak_w = max(max(v) for v in pl["check"]["demand"].values())
    assert peak_w == pytest.approx(float(served[2].max()) * 1000.0, rel=1e-6)


def test_blocks_8_and_9_take_the_fuel_the_final_years_check_burns() -> None:
    """The reduced year repeats each representative day in a row, so its fuel is the less exact
    figure. Each year's litres go to block 8 scaled by the final year's 8,760-hour check over the
    same year's reduced-year litres, with the ratio beside them, and the fuel and CO2 over the
    project on the same litres."""
    inp = _village()
    result, _ = mb.run_mgpy(inp)
    assert result.status == "computed", result.message
    # a reduced year that burns 100 and 200 litres, and a check that burns 150 in year 2
    yearly = [{**row, "fuel_l": 100.0 * (i + 1)} for i, row in enumerate(result.yearly)]
    emissions = {
        "fuel_project_l": Value(value=300.0, unit="l", tag=Tag.DEFAULT),
        "co2_project_t": Value(value=0.804, unit="t CO2", tag=Tag.DEFAULT),
        "co2_per_kwh_kg": Value(value=0.02, unit="kg CO2/kWh", tag=Tag.DEFAULT),
    }
    r = result.model_copy(
        update={
            "yearly": yearly,
            "final_year": {**result.final_year, "fuel_l": 150.0},
            "emissions": emissions,
        }
    )
    assert mb.fuel_check_ratio(r) == pytest.approx(0.75)
    out = mb.as_block6(r, inp, design_year=2)
    # no safety margin handed in (block 6's switch off, the default): the margin's line reads 0 and
    # says why, and the parameters carry no margin
    assert out["energy_kwh"]["safety_margin"]["value"] == 0.0
    assert out["energy_kwh"]["safety_margin"]["note"] == MARGIN_OFF
    assert "safety_margin" not in out["parameters"]
    fuel = out["fuel"]
    assert fuel["litres_by_year"] == {"1": 75.0, "2": 150.0}
    assert fuel["litres_by_year"]["2"] == fuel["litres_per_year"]["value"]
    assert fuel["check_ratio"]["value"] == pytest.approx(0.75)
    em = out["emissions"]
    assert em["fuel_project_l"]["value"] == pytest.approx(225.0)
    assert em["co2_project_t"]["value"] == pytest.approx(0.603)
    assert em["co2_per_kwh_kg"]["value"] == pytest.approx(0.015)
    # nothing to scale by: no fuel on the reduced year's final year
    dry = r.model_copy(update={"yearly": [{**row, "fuel_l": 0.0} for row in yearly]})
    assert mb.fuel_check_ratio(dry) is None
    assert mb.as_block6(dry, inp, design_year=2)["fuel"]["check_ratio"]["value"] == 1.0


def test_its_sizing_is_checked_against_block_6s_power_floor() -> None:
    """MicroGridsPy 2.1 prices no battery power and its inverter-charger is rated from its dispatch
    after the solve, so block 6's power floor is checked, not imposed: each expansion step's
    inverter-charger (at most the C-rate on the step's battery) and generator against the largest
    floor of the years it covers, pass or fail with the largest shortfall."""
    steps = [
        {"step": 1, "from_year": 1, "to_year": 5, "battery_kwh": 40.0, "genset_kw": 4.0},
        {"step": 2, "from_year": 6, "to_year": 10, "battery_kwh": 60.0, "genset_kw": 5.0},
    ]
    floors = {y: 20.0 + y for y in range(1, 11)}  # 21 to 30 kW
    # a 25 kW rating: step 1 at most 0.5 x 40 = 20 kW of it, 24 kW against year 5's 25
    fail = mb.floor_check(floors, steps, 25.0, 0.5, True)
    assert fail["status"] == "fail" and fail["imposed"] is False and fail["switch"] is True
    one, two = fail["steps"]
    assert (one["battery_inverter_kw"], one["firm_kw"], one["floor_kw"]) == (20.0, 24.0, 25.0)
    assert one["floor_year"] == 5 and one["shortfall_kw"] == 1.0 and not one["meets"]
    assert (two["firm_kw"], two["floor_kw"], two["shortfall_kw"]) == (30.0, 30.0, 0.0)
    assert fail["shortfall_kw"] == 1.0 and fail["worst_step"] == 1
    ok = mb.floor_check(dict.fromkeys(floors, 10.0), steps, 25.0, 0.5, False)
    assert ok["status"] == "pass" and ok["shortfall_kw"] == 0.0 and ok["switch"] is False
    assert mb.floor_check(None, steps, 25.0, 0.5, True)["status"] == "not checked"

    # on a solve: the village's sizing against floors at its own hourly peak and far above
    inp = _village()
    peaks = {y: float(v.max()) for y, v in mb.served_by_year(inp).items()}
    result, _ = mb.run_mgpy(mb.MgpyInputs(**{**inp.__dict__, "power_floor_by_year": peaks}))
    assert result.status == "computed", result.message
    pf = result.power_floor
    inv = float(result.costed["battery_inverter"]["kw"])
    for row, st in zip(pf["steps"], result.sizes_by_step, strict=True):
        firm = min(inv, 0.5 * st["battery_kwh"]) + st["genset_kw"]
        assert row["firm_kw"] == pytest.approx(firm, abs=1e-3)
        assert row["floor_kw"] == round(peaks[st["from_year"]], 3)
    assert pf["status"] == ("pass" if all(r["meets"] for r in pf["steps"]) else "fail")
    assert pf["switch"] is True  # block 6's default
    high = mb.floor_check(
        {y: 10 * p for y, p in peaks.items()}, result.sizes_by_step, inv, 0.5, True
    )
    assert high["status"] == "fail" and high["shortfall_kw"] > 0
    out = mb.as_block6(result, inp, design_year=2)
    assert out["power_floor_check"] == pf
