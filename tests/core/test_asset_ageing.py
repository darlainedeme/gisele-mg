"""Tests of asset ageing."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from gisele.core.block6 import ageing, mgpy_bridge, supply
from gisele.core.block8.costing import run_costs
from gisele.core.canonical import canonical_json
from gisele.core.types import Value
from tests.core.test_block8 import _inputs as cost_inputs
from tests.core.test_mgpy import _village

ON = {ageing.KEY: True}


def test_pv_cohort_age_and_source() -> None:
    assert ageing.pv_factor(0) == 1.0
    for a in range(20):
        assert ageing.pv_factor(a) == (1 - 0.006) ** a
    assert ageing.pv_factor(19) == pytest.approx(0.892, abs=0.0001)
    rules = ageing.parameters(ON)
    assert rules["ws05.pv_ageing_rule"].tag.value == "default"
    # off prints no rule.
    assert ageing.parameters({ageing.KEY: False}) == {}


def test_battery_calendar_cycles_resets_and_expansion_are_separate() -> None:
    calendar = ageing.battery_cohorts({1: 100.0}, [1000.0] * 20)
    assert [r["year"] for r in calendar["replacements"]] == [10, 20]
    assert calendar["annual"][9]["usable_kwh"] == 80.0
    assert calendar["annual"][10]["cohorts"][0]["age"] == 1
    assert calendar["annual"][10]["cohorts"][0]["efc"] == 10.0
    cycling = ageing.battery_cohorts({1: 100.0}, [150000.0] * 7)
    assert [r["year"] for r in cycling["replacements"]] == [3, 6]
    assert cycling["replacements"][0]["soh"] == 0.8
    # Equal-size new cells in year 6 do not rejuvenate the first cohort.
    expansion = ageing.battery_cohorts({1: 50.0, 6: 50.0}, [1000.0] * 20)
    assert [(r["from_year"], r["year"]) for r in expansion["replacements"]] == [
        (1, 10),
        (6, 15),
        (1, 20),
    ]


@pytest.fixture(scope="module")
def preview() -> supply.SupplyResult:
    inp = _village(20)
    # A flat project isolates the design-year change from the demand growth rule.
    loads = dict.fromkeys(inp.load_by_year, inp.load_by_year[1])
    return supply.run_supply(
        supply.SupplyInputs(
            site_id=inp.site_id,
            load_by_year=loads,
            pv_per_kwp=inp.pv_per_kwp,
            catalogue=inp.catalogue,
            diesel_usd_l=Value(value=5.0),
            discount_rate=inp.discount_rate,
            # These tests check each year's PV against the one cohort bought in year 1 and the
            # battery bought once, so the step is set off here (test_second_step.py
            # covers it)
            assumptions={"block6.design_year": 1, "block6.second_plant_step_year": 0},
            asset_ageing=ON,
            lite=True,
            resolution="representative",
        )
    )


def test_preview_year_20_pv_fade_and_actual_fuel(preview: supply.SupplyResult) -> None:
    assert preview.status == "computed"
    assert preview.design_year == 20
    ledger = preview.fuel["asset_ageing"]
    for row in ledger["pv_cohorts"]:
        assert row["factor"] == ageing.pv_factor(row["age"])
    assert len(preview.fuel["litres_by_year"]) == 20
    assert all(v >= 0 for v in preview.fuel["litres_by_year"].values())
    assert ledger["pv_cohorts"][-1]["available_kwh"] < ledger["pv_cohorts"][0]["available_kwh"]
    # No replacement at the end of the project's last year, where block 8 buys none; the cohort
    # still reaches 0.80 there
    assert [r["year"] for r in ledger["replacements"]] == [10]
    last = ledger["annual"][-1]["cohorts"]
    assert any(c["soh"] <= ageing.REPLACE_SOH + 1e-9 for c in last)
    assert not any(c["replace"] for c in last)
    assert "ws05.battery_soh_rule" in preview.parameters


def test_replacements_reach_block8_streams_once(preview: supply.SupplyResult) -> None:
    inp = cost_inputs(asset_ageing=ON, ageing_ledger=preview.fuel["asset_ageing"])
    nominal = float(preview.sizes["battery_kwh_usable"].value)
    inp = replace(inp, quantities=replace(inp.quantities, battery_kwh=nominal))
    result = run_costs(inp)
    batteries = [r for r in result.replacements if r.component == "battery"]
    # the ledger's second battery is due as the project ends, and is not bought
    assert [r.year for r in batteries] == [10]
    for year in range(21):
        assert result.streams["replacement"][year] == round(
            sum(r.amount_usd for r in result.replacements if r.year == year), 2
        )
    assert len([k for k in result.parameters if k.startswith("ws05.")]) == 4
    # Cycle-driven dates are taken from SOH, rather than a repeated average lifetime.
    cycled = ageing.battery_cohorts({1: nominal}, [nominal * 1500] * 20)
    cycling_result = run_costs(replace(inp, ageing_ledger=cycled))
    assert [r.year for r in cycling_result.replacements if r.component == "battery"] == [
        3,
        6,
        9,
        12,
        15,
        18,
    ]
    with pytest.raises(ValueError, match="replacement ledger"):
        run_costs(replace(inp, ageing_ledger=None))


@pytest.fixture(scope="module")
def microgrid() -> tuple:
    inp = _village(20)
    inp = replace(
        inp,
        load_by_year=dict.fromkeys(inp.load_by_year, inp.load_by_year[1]),
        diesel_usd_l=Value(value=5.0),
        asset_ageing=ON,
        assumptions={
            "mgpy.representative_days": 2,
            "mgpy.reduced_year_days": 4,
            "mgpy.step_duration_years": 5,
        },
    )
    pl, params, used, notes = mgpy_bridge.payload(inp)
    raw = mgpy_bridge.solve_payload(pl)
    result, files = mgpy_bridge.build_result(inp, raw, pl, params, used, notes)
    return inp, pl, raw, result, files


def test_microgrid_pv_expansion_cohorts_and_final_year(microgrid: tuple) -> None:
    inp, pl, raw, result, files = microgrid
    main = raw["main"]
    starts = {int(u): int(y) for y, u in reversed(main["years_steps"])}
    source = np.asarray(pl["res"]["1,1"])
    for y, _u in main["years_steps"]:
        expected = np.zeros(len(source))
        for cohort, start in starts.items():
            if start <= y:
                added = main["pv_units"][cohort] - (
                    main["pv_units"][cohort - 1] if cohort > 1 else 0
                )
                expected += source * added * ageing.pv_factor(y - start)
        np.testing.assert_allclose(main["series"]["pv"][y - 1], expected, atol=1e-6)
    ledger = result.battery["asset_ageing"]
    final_pv = sum(r["kwp"] * r["factor"] for r in ledger["pv_cohorts"] if r["year"] == 20)
    np.testing.assert_allclose(
        raw["check"]["series"]["pv"][0], inp.pv_per_kwp * 1000 * final_pv, atol=1e-5
    )
    assert mgpy_bridge.as_block6(result, inp, design_year=1)["design_year"] == 20
    assert {"dispatch_by_year.parquet", "dispatch_final_year.parquet"} <= files.keys()
    assert canonical_json(result.parameters["ws05.design_year_rule"])


def test_microgrid_battery_soh_limits_and_cost_ledger(microgrid: tuple) -> None:
    _, _, raw, result, _ = microgrid
    ledger = result.battery["asset_ageing"]
    assert ledger["replacements"], "the fixture must exercise storage and replacement"
    for row in ledger["annual"]:
        assert max(raw["main"]["series"]["soc"][row["year"] - 1]) / 1000 <= row["usable_kwh"] + 1e-4
    for replacement in ledger["replacements"]:
        assert replacement["soh"] <= 0.80 + 1e-12
    inp = cost_inputs(asset_ageing=ON, ageing_ledger=ledger)
    inp = replace(
        inp,
        quantities=replace(
            inp.quantities, battery_kwh=float(result.sizes["battery_kwh_usable"].value)
        ),
    )
    cost = run_costs(inp)
    assert [r.year for r in cost.replacements if r.component == "battery"] == [
        r["year"] for r in ledger["replacements"] if r["year"] < 20
    ]


def test_preview_whole_unit_replay_uses_aged_storage() -> None:
    inp = _village(2)
    result = supply.run_supply(
        supply.SupplyInputs(
            site_id=inp.site_id,
            load_by_year=inp.load_by_year,
            pv_per_kwp=inp.pv_per_kwp,
            catalogue=inp.catalogue,
            diesel_usd_l=inp.diesel_usd_l,
            discount_rate=inp.discount_rate,
            project_years=2,
            assumptions={"block6.genset_units": True},
            asset_ageing=ON,
            lite=True,
            resolution="representative",
        )
    )
    assert result.status == "computed"
    assert result.design_year == 2
    assert len(result.fuel["asset_ageing"]["annual"]) == 2
    assert result.genset_units["on"].value is True
