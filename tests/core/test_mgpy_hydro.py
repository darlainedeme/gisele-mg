"""Its cost, the bill's and the tie line's NPC from block 6's held column, is a constant added to
the costed total, so the rest of the plant is sized around it as block 6 sizes it. With no scheme
held the model and the output are as before."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import lp
from gisele.core.block6 import mgpy_bridge as mb
from tests.core.test_mgpy import _village
from tests.core.test_mgpy_wind import _mix

HOURS = np.arange(8760)
# a 2 kW run-of-river scheme, flat all year (RiverATLAS's lowest month repeated daily)
FLAT = np.full(8760, 2.0)


def _held(kw: float = 2.0, npc: float = 30000.0, available: np.ndarray = FLAT) -> mb.HydroHeld:
    return mb.HydroHeld(
        reach_id=11300001,
        rating_kw=kw,
        available_kw=available,
        column_npc_usd=npc,
        record={"run_sizing": 11300001, "run": {"reach_id": 11300001, "column_npc_usd": npc}},
    )


def _size(r: mb.MgpyResult, key: str) -> float:
    return float(r.sizes[key].value or 0.0)


def _hydro(years: int = 2, **kw: object) -> mb.MgpyInputs:
    return dataclasses.replace(_village(years), hydro=_held(**kw))  # type: ignore[arg-type]


def _varied() -> mb.MgpyInputs:
    """The village with a load and a sun that follow the seasons, so no two days are alike."""
    v = _village()
    season = 1.0 + 0.2 * np.sin(2.0 * np.pi * (HOURS // 24) / 365.0)
    return dataclasses.replace(
        v,
        load_by_year={y: x * season for y, x in v.load_by_year.items()},
        pv_per_kwp=v.pv_per_kwp * (2.0 - season),
    )


def test_no_scheme_builds_the_payload_before_the_new_sources_hydro() -> None:
    pl, _, used, notes = mb.payload(_village())
    assert pl["params"]["RES_Sources"] == 1 and set(pl["res"]) == {"1,1"}
    assert "hydro_source" not in pl and "hydro_reach" not in used
    assert not any("hydro" in n for n in notes)


def test_the_held_scheme_is_a_source_of_one_unit_at_no_price() -> None:
    pl, _, used, notes = mb.payload(_hydro())
    p = pl["params"]
    assert p["RES_Sources"] == 2 and p["RES_Names"] == {1: "Solar PV", 2: "Hydro"}
    # one unit is the whole scheme, at its rating, priced at nothing in the solve
    assert p["RES_Nominal_Capacity"][2] == 2000.0
    assert p["RES_Specific_Investment_Cost"][2] == 0.0 and p["RES_Specific_OM_Cost"][2] == 0.0
    assert p["RES_Lifetime"][2] > p["Years"]
    assert pl["hydro_source"] == 2
    # its potential the whole scheme's available Wh each hour, on the full and reduced years
    assert pl["check"]["res"]["1,2"] == pytest.approx((FLAT * 1000.0).tolist())
    assert len(pl["res"]["1,2"]) == p["Periods"]
    assert used["hydro_column_npc_usd"] == 30000.0 and used["hydro_rating_kw"] == 2.0
    assert any("one unit of its 2.0 kW" in n for n in notes)


def test_the_reduced_year_keeps_the_dry_season() -> None:
    """The parity read's finding: with the scheme's shape left out of the clustering, a scheme with
    a dry season sized exactly as a flat one, its dry days dropped from the reduced year. Its shape
    is among the features after the PV (and the wind), as block 6 clusters on its held column, so
    the days change; a flat scheme leaves them as before."""
    day = HOURS // 24
    dry = np.where((day >= 152) & (day < 304), 0.6, 2.0)
    plain = mb.payload(_village())[0]["days"]["picked"]
    seasonal = mb.payload(_hydro(available=dry))[0]["days"]["picked"]
    assert seasonal != plain
    assert any(152 <= d < 304 for d in seasonal)
    # a flat shape scales to ones every hour: one constant block more, the same days. Read on a
    # village whose days differ: the test village's days are all alike, and clustering days that
    # are all alike starts from 0/0, so which of them it names is the machine's last bits
    varied = _varied()
    assert mb.payload(varied)[0]["days"]["picked"] == [52, 91, 184, 236]
    with_flat = dataclasses.replace(varied, hydro=_held())
    assert mb.payload(with_flat)[0]["days"]["picked"] == [52, 91, 184, 236]


def test_with_wind_the_scheme_is_the_third_source() -> None:
    inp = dataclasses.replace(_village(), wind=_mix(), hydro=_held())
    assert mb.hydro_source(inp) == 3
    pl, _, _, _ = mb.payload(inp)
    p = pl["params"]
    assert p["RES_Sources"] == 3 and p["RES_Names"] == {1: "Solar PV", 2: "Wind", 3: "Hydro"}
    assert set(pl["check"]["res"]) == {"1,1", "1,2", "1,3"}


def test_a_village_with_the_scheme_held_sizes_around_it_and_costs_it_once() -> None:
    plain, _ = mb.run_mgpy(_village())
    held, files = mb.run_mgpy(_hydro())
    assert plain.status == held.status == "computed", held.message
    # E7: a held scheme reaches MicroGridsPy as block 6 sized it, after the tie (mgpy/28);
    # B1: its cost is the provisional curve's, so a held scheme prints mgpy/35 (32 on its
    # branch; 33 and 34 landed first)
    assert held.code_version == mb.HYDRO_OUTPUT_VERSION == "mgpy/35"
    assert plain.code_version == mb.WORDS_OUTPUT_VERSION == "mgpy/29"
    fy = held.final_year
    # the scheme runs every hour at 2 kW: 17,520 kWh, what serves and what spills adding up
    assert fy["hydro_kwh"] == pytest.approx(2.0 * 8760, rel=1e-3)
    assert fy["hydro_used_kwh"] + fy["hydro_spilled_kwh"] == pytest.approx(fy["hydro_kwh"], abs=0.5)
    # the system's spill kept whole, its PV and hydro shares adding up to it, and the same total as
    # the exported final-year dispatch
    assert fy["pv_curtailed_kwh"] + fy["hydro_spilled_kwh"] == pytest.approx(
        fy["curtailed_kwh"], abs=0.2
    )
    import io

    import pyarrow.parquet as pq

    export = pq.read_table(io.BytesIO(files["dispatch_final_year.parquet"]))
    assert float(np.sum(export["curtailed_kw"].to_numpy())) == pytest.approx(
        fy["curtailed_kwh"], abs=0.2
    )
    assert all("hydro_used_kwh" in m for m in held.monthly_energy_kwh)
    # the rest of the plant shrinks around it
    assert _size(held, "pv_kwp") < _size(plain, "pv_kwp")
    assert _size(held, "battery_kwh_usable") <= _size(plain, "battery_kwh_usable") + 1e-6
    # its cost a constant part of the costed total, MicroGridsPy's own figures unmoved by it
    assert held.costed["parts"]["hydro"] == 30000.0
    # the tab's costed lines add up to the costed NPC, the scheme's one total among them
    assert held.costed["lines"]["hydro"] == {"total": 30000.0}
    assert sum(x["total"] for x in held.costed["lines"].values()) == pytest.approx(
        held.costed["npc_usd"], abs=0.1
    )
    # the tab's record: the reach, its rating, its cost and the final year's output
    h = held.hydro
    assert (h["reach_id"], h["rating_kw"], h["column_npc_usd"]) == (11300001, 2.0, 30000.0)
    assert h["available_kwh"] == fy["hydro_kwh"] and h["used_kwh"] == fy["hydro_used_kwh"]
    assert "none of the power floor" in h["note"]
    assert "hydro" not in plain.model_dump() and "hydro" not in plain.costed["parts"]
    for key, (rebuilt, reported) in held.costed["checks"].items():
        assert rebuilt == pytest.approx(reported, abs=0.05), key


def test_block_6s_shape_carries_the_scheme_for_block_8() -> None:
    inp = _hydro()
    result, _ = mb.run_mgpy(inp)
    out = mb.as_block6(result, inp, design_year=2)
    assert out["sizes"]["hydro_kw"]["value"] == pytest.approx(2.0)
    assert out["npc"]["hydro"]["value"] == pytest.approx(30000.0)
    assert out["hydro"]["run"]["column_npc_usd"] == 30000.0
    e = out["energy_kwh"]
    assert e["hydro_available"]["value"] == pytest.approx(2.0 * 8760, rel=1e-3)
    assert e["hydro_used"]["value"] + e["hydro_spilled"]["value"] == pytest.approx(
        e["hydro_available"]["value"], abs=0.5
    )
    # with none held, nothing of hydro
    plain_inp = _village()
    plain, _ = mb.run_mgpy(plain_inp)
    bare = mb.as_block6(plain, plain_inp, design_year=2)
    assert "hydro_kw" not in bare["sizes"] and "hydro" not in bare and "hydro" not in bare["npc"]


def test_the_spill_s_shares_add_up_to_the_system_total_with_three_sources() -> None:
    # PV, wind and hydro each take the hour's spill in proportion to their output, and the three
    # shares add up to the system's spill every hour
    rng = np.random.default_rng(7)
    pv = rng.uniform(0.0, 10.0, 8760) * (HOURS % 24 >= 6) * (HOURS % 24 <= 18)
    wind = rng.uniform(0.0, 4.0, 8760)
    hydro = np.full(8760, 2.0)
    curtailed = np.minimum(rng.uniform(0.0, 5.0, 8760), pv + wind + hydro)
    out = mb.spill_shares(curtailed, pv, wind, hydro)
    total = out["pv_curtailed"] + out["wind_curtailed"] + out["hydro_spilled"]
    assert np.allclose(total, curtailed, atol=1e-9)
    every = pv + wind + hydro
    assert np.allclose(out["hydro_spilled"], curtailed * hydro / every)
    assert np.allclose(out["wind_curtailed"], curtailed * wind / every)
    # hydro used is its output less its share, what charges the battery included
    assert np.allclose(out["hydro_used"], hydro - out["hydro_spilled"])
    assert (out["hydro_used"] >= 0).all()
    # with no wind there is no wind share, and PV and hydro still add up
    two = mb.spill_shares(curtailed, pv, None, hydro)
    assert "wind_curtailed" not in two
    assert np.allclose(two["pv_curtailed"] + two["hydro_spilled"], curtailed, atol=1e-9)


def _peaks(inp: mb.MgpyInputs, scale: float = 1.0) -> dict[int, float]:
    return {y: scale * float(v.max()) for y, v in mb.served_by_year(inp).items()}


def test_with_a_scheme_held_the_plant_carries_block_6s_power_floor() -> None:
    """Before, the village's re-cost fell 2.0 kW short of the floor and was a diagnostic only."""
    held = _hydro()
    floors = _peaks(held)
    inp = dataclasses.replace(held, power_floor_by_year=floors)
    assert mb.floor_held(inp)
    # the payload hands the solve the floor by model year, 1 for the first project year
    years = sorted(mb.served_by_year(inp))
    pl = mb.payload(inp)[0]
    assert pl["hydro_floor_kw"] == {str(i + 1): floors[y] for i, y in enumerate(years)}
    r, _ = mb.run_mgpy(inp)
    assert r.status == "computed", r.message
    assert r.code_version == mb.HYDRO_OUTPUT_VERSION == "mgpy/35"
    pf = r.power_floor
    assert pf["status"] == "pass" and pf["imposed"] is True and pf["shortfall_kw"] == 0.0
    assert "imposed with the held scheme" in pf["note"]
    c_rate = float(inp.block6["battery_c_rate"])
    bi = r.costed["battery_inverter"]
    for row, st in zip(pf["steps"], r.sizes_by_step, strict=True):
        # the solve's plant carries the floor: the battery's C-rate power and the generator
        assert c_rate * st["battery_kwh"] + st["genset_kw"] >= row["floor_kw"] - 0.01
        # and the inverter-charger is held at the floor less the generator
        assert float(bi["kw"]) >= row["floor_kw"] - st["genset_kw"] - 0.01
    hold = bi["floor_hold"]
    assert hold["held"] is True and hold["floor_less_generator_kw"] > hold["dispatch_rating_kw"]
    # the scheme stays held, one unit at every step, its cost a constant
    assert r.costed["parts"]["hydro"] == 30000.0
    # no hydro diagnostic: the plant passes the floor block 6 imposes
    from gisele.api.mgpy_run import hydro_diagnostic

    assert hydro_diagnostic(r) is None


def test_without_the_floor_switch_or_a_scheme_nothing_moves() -> None:
    """The hold applies only with a scheme held, the floor switch on and a floor handed in:
    otherwise the payload carries no floor and the version is the one before."""
    plain = _village()
    floors = _peaks(plain)
    off = dataclasses.replace(
        _hydro(), power_floor_by_year=floors, block6={**plain.block6, "power_floor": False}
    )
    no_floor = _hydro()
    # with power_floor_enforced off
    unforced = {**plain.assumptions, "mgpy.power_floor_enforced": False}
    no_scheme = dataclasses.replace(plain, power_floor_by_year=floors, assumptions=unforced)
    # on, the default, every run with a floor handed in carries it, a scheme or not
    assert mb.floor_held(dataclasses.replace(plain, power_floor_by_year=floors))
    for inp in (off, no_floor, no_scheme):
        assert not mb.floor_held(inp)
        assert "hydro_floor_kw" not in mb.payload(inp)[0]
    # B1: a held scheme's cost is the provisional curve's (mgpy/35); with no scheme, the
    # version before
    assert mb._printed_version(off) == mb._printed_version(no_floor) == mb.HYDRO_OUTPUT_VERSION
    assert mb._printed_version(no_scheme) == mb.WORDS_OUTPUT_VERSION == "mgpy/29"
    # with no scheme the floor is checked, not imposed, and the rating has no hold
    r, _ = mb.run_mgpy(no_scheme)
    assert r.status == "computed", r.message
    assert r.power_floor["imposed"] is False and "floor_hold" not in r.costed["battery_inverter"]


def test_the_hold_keeps_the_dispatch_s_rating_when_it_is_higher_and_stops_at_the_c_rate() -> None:
    steps = [
        {"step": 1, "from_year": 1, "to_year": 5, "battery_kwh": 20.0, "genset_kw": 4.0},
        {"step": 2, "from_year": 6, "to_year": 10, "battery_kwh": 40.0, "genset_kw": 6.0},
    ]
    floors = {y: 20.0 + y for y in range(1, 11)}  # step 1's largest 25, step 2's 30
    # the floor less the generator: 21 kW at step 1, capped at 0.5 x 20 = 10 kW of C-rate,
    # and 24 kW at step 2, capped at 0.5 x 40 = 20 kW: the hold is the larger, 20 kW
    got = mb.hold_inverter({"rating_kw": 8.0}, floors, steps, 0.5)
    assert got["rating_kw"] == 20.0
    hold = got["floor_hold"]
    assert hold["held"] is True
    assert (hold["dispatch_rating_kw"], hold["floor_less_generator_kw"]) == (8.0, 20.0)
    kept = mb.hold_inverter({"rating_kw": 30.0}, floors, steps, 0.5)
    assert kept["rating_kw"] == 30.0 and kept["floor_hold"]["held"] is False
    none = mb.hold_inverter({"rating_kw": 3.0}, None, steps, 0.5)
    assert none["rating_kw"] == 3.0 and none["floor_hold"]["floor_less_generator_kw"] == 0.0


# a fuel whose year keeps up 40,000 kWh / 8,760 h = 4.566 kW of credit with the switch on
FIRM_RESIDUES = bs.BiomassFuel("residues", 40000.0, 52.0, "t dry", 1.3)


def test_with_block_6s_biomass_credit_on_a_genset_counts_toward_the_floor_as_there() -> None:
    """MicroGridsPy counts it the same way in the solve, the hold and the check; off, the default,
    it counts for none, and the payload and the check are as before."""
    base = dataclasses.replace(_hydro(), biomass=bs.BiomassInputs(fuels=(FIRM_RESIDUES,)))
    floors = _peaks(base)
    off = dataclasses.replace(base, power_floor_by_year=floors)
    a = 0.85
    on = dataclasses.replace(
        off, block6={**off.block6, "biomass_floor_credit": True, "biomass_availability": a}
    )
    # off: no credit anywhere
    assert mb.floor_credit(off) == {} and mb.step_credit(off) is None
    assert "credit_w" not in mb.payload(off)[0]["biomass"]
    # on: block 6's own cap, its fuel's year over the conditional-availability hours
    cap = bs.firm_kw_max(FIRM_RESIDUES, on.block6)
    assert cap == pytest.approx(40000.0 / 8760.0)
    assert mb.floor_credit(on) == {2: ("gasifier_kw", cap)}
    assert mb.payload(on)[0]["biomass"]["credit_w"] == {"2": cap * 1000.0}
    r, _ = mb.run_mgpy(on)
    assert r.status == "computed", r.message
    assert r.code_version == mb.HYDRO_OUTPUT_VERSION == "mgpy/35"
    pf = r.power_floor
    assert pf["status"] == "pass" and pf["imposed"] is True
    c_rate = float(on.block6["battery_c_rate"])
    for row, st in zip(pf["steps"], r.sizes_by_step, strict=True):
        # the credit is block 6's for the same genset size (`lp.pool_credit`)
        six = lp.pool_credit(
            [st["gasifier_kw"]],
            [lp.CappedGenerator("gasifier", "residues", 40000.0, 0.0, 0.0, a, None, cap)],
        )
        assert row["biomass_credit_kw"] == pytest.approx(six[0], abs=1e-3)
        assert row["biomass_credit_kw"] == pytest.approx(min(a * st["gasifier_kw"], cap), abs=1e-3)
        # and the solve's plant carries the floor counting it
        firm = c_rate * st["battery_kwh"] + st["genset_kw"] + row["biomass_credit_kw"]
        assert firm >= row["floor_kw"] - 0.01
    assert "biomass_credit" in r.costed["battery_inverter"]["floor_hold"]
    # without the held scheme, the check still counts it and the version says so
    # (with power_floor_enforced off)
    unforced = {**on.assumptions, "mgpy.power_floor_enforced": False}
    plain = dataclasses.replace(on, hydro=None, assumptions=unforced)
    assert not mb.floor_held(plain) and mb._printed_version(plain) == "mgpy/31"
    assert mb.FLOOR_OUTPUT_VERSION == "mgpy/31"
    assert "credit_w" not in (mb.payload(plain)[0].get("biomass") or {})
    assert mb._printed_version(dataclasses.replace(off, hydro=None, assumptions=unforced)) == (
        "mgpy/30"
    )


def test_the_check_and_the_hold_count_the_credit_on_the_step_sizes() -> None:
    steps = [
        {
            "step": 1,
            "from_year": 1,
            "to_year": 5,
            "battery_kwh": 20.0,
            "genset_kw": 4.0,
            "gasifier_kw": 10.0,
        },
    ]
    floors = dict.fromkeys(range(1, 6), 25.0)
    credit = mb.StepCredit(caps_kw={"gasifier_kw": 6.0}, availability=0.8)
    # 0.8 x 10 kW = 8 kW available, capped at 6 kW by the fuel's year
    assert credit.kw(steps[0]) == pytest.approx(6.0)
    # the floor less the generator and the credit: 25 - 4 - 6 = 15, capped at 0.5 x 20 = 10
    got = mb.hold_inverter({"rating_kw": 3.0}, floors, steps, 0.5, credit)
    assert got["rating_kw"] == 10.0
    # the check: 10 + 4 + 6 = 20 kW of firm power against 25
    chk = mb.floor_check(floors, steps, 10.0, 0.5, True, imposed=True, credit=credit)
    row = chk["steps"][0]
    assert (row["biomass_credit_kw"], row["firm_kw"], row["shortfall_kw"]) == (6.0, 20.0, 5.0)
    # without the credit the check is as before, with no credit field
    before = mb.floor_check(floors, steps, 10.0, 0.5, True, imposed=True)
    assert "biomass_credit_kw" not in before["steps"][0]
    assert before["steps"][0]["shortfall_kw"] == 11.0
