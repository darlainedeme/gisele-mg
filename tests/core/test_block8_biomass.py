"""With no biomass sized the costing is the default's, version and all."""

from __future__ import annotations

import dataclasses

import pytest

from gisele.core.block8.costing import (
    BIOMASS_HELD_OUTPUT_VERSION,
    BIOMASS_OUTPUT_VERSION,
    FUEL_OUTPUT_VERSION,
    STORE_OUTPUT_VERSION,
    UNSELECTED_OUTPUT_VERSION,
    WIND_OUTPUT_VERSION,
    CostResult,
    run_costs,
)
from gisele.core.canonical import canonical_json
from tests.core.test_block8 import NO_AGEING, _typical_site


def _with(**kw: float) -> CostResult:
    base = _typical_site(asset_ageing=NO_AGEING)
    q = dataclasses.replace(base.quantities, **kw)  # type: ignore[arg-type]
    return run_costs(dataclasses.replace(base, quantities=q))


BOTH = {
    "gasifier_kw": 20.0,
    "gasifier_usd_kw": 3000.0,
    "gasifier_om_share": 0.05,
    "gasifier_life_years": 10.0,
    "biogas_kw": 5.0,
    "biogas_usd_kw": 4000.0,
    "biogas_om_share": 0.03,
    "biogas_life_years": 15.0,
    "biomass_fuel_usd_year": 1234.5,
}


def _capex(r: CostResult) -> float:
    return sum(float(x.amount_usd.value or 0.0) for x in r.capex_lines)  # type: ignore[arg-type]


def test_no_biomass_is_mains_costing() -> None:
    off = run_costs(_typical_site(asset_ageing=NO_AGEING))
    zero = _with(**{**BOTH, "gasifier_kw": 0.0, "biogas_kw": 0.0})
    # Every run with staff prints block8/29, whatever it held before
    assert UNSELECTED_OUTPUT_VERSION == "block8/23" and off.code_version == "block8/29"
    assert zero.code_version == "block8/29"
    assert canonical_json(off) == canonical_json(zero)
    assert not any(ln.line in ("gasifier_genset", "biogas_plant") for ln in off.capex_lines)
    assert not any(ln.line == "biomass_fuel" for ln in off.opex_lines)


def test_each_package_is_its_own_line_per_kw_of_nameplate() -> None:
    r = _with(**BOTH)
    assert BIOMASS_OUTPUT_VERSION == "block8/23" and r.code_version == "block8/29"
    lines = {ln.line: ln for ln in r.capex_lines}
    gas, dig = lines["gasifier_genset"], lines["biogas_plant"]
    assert gas.quantity == pytest.approx(20.0) and dig.quantity == pytest.approx(5.0)
    assert float(gas.amount_usd.value) == pytest.approx(20.0 * 3000.0)  # type: ignore[arg-type]
    assert float(dig.amount_usd.value) == pytest.approx(5.0 * 4000.0)  # type: ignore[arg-type]
    assert gas.unit_cost.sources == ("block6",) and "placeholder (D)" in (gas.unit_cost.note or "")
    assert _capex(r) > _capex(run_costs(_typical_site(asset_ageing=NO_AGEING)))


def test_om_is_a_d_share_of_capex_not_calibrated_and_the_fuel_is_its_own_line() -> None:
    r = _with(**BOTH)
    opex = {ln.line: ln for ln in r.opex_lines}
    om = opex["om_gasifier_genset"]
    assert om.unit_cost.value == 0.05
    assert "not calibrated" in om.basis
    assert om.by_year[0] == pytest.approx(om.by_year[-1])
    assert opex["om_biogas_plant"].unit_cost.value == 0.03
    fuel = opex["biomass_fuel"]
    assert fuel.by_year[0] == pytest.approx(1234.5) and fuel.by_year[-1] == pytest.approx(1234.5)
    assert "consumed-only" in fuel.basis


def test_the_om_sits_on_the_installed_capex_as_block_6s_does() -> None:
    r = _with(**BOTH)
    labour = _typical_site().catalogue["installation_labour"].central / 100.0
    opex = {ln.line: ln for ln in r.opex_lines}
    assert opex["om_gasifier_genset"].by_year[0] == pytest.approx(
        20.0 * 3000.0 * (1 + labour) * 0.05
    )
    assert opex["om_biogas_plant"].by_year[0] == pytest.approx(5.0 * 4000.0 * (1 + labour) * 0.03)
    assert "installed capex" in opex["om_gasifier_genset"].basis
    assert opex["om_gasifier_genset"].unit_cost.unit == "share of installed capex a year"


def test_the_fuel_line_says_which_procurement_case_it_charges() -> None:
    """The case rides in Quantities and the line's basis follows it."""
    consumed = {ln.line: ln for ln in _with(**BOTH).opex_lines}["biomass_fuel"]
    assert "consumed-only" in consumed.basis
    committed = {ln.line: ln for ln in _with(**BOTH, biomass_procurement="committed").opex_lines}[
        "biomass_fuel"
    ]
    assert "consumed-only" not in committed.basis
    assert "committed fuel case (D)" in committed.basis
    assert "whatever the dispatch burns" in committed.basis
    assert "the sizes were chosen on the consumed ledger" in committed.basis
    # the amount is the one handed in, either way
    assert committed.by_year[0] == pytest.approx(1234.5)


def test_each_package_is_bought_again_at_its_own_life() -> None:
    r = _with(**BOTH)
    gas = [x.year for x in r.replacements if x.line == "gasifier_genset"]
    dig = [x.year for x in r.replacements if x.line == "biogas_plant"]
    assert gas and gas[0] == 10 and all(y % 10 == 0 for y in gas)
    assert dig and dig[0] == 15
    assert "gasifier genset life 10 years (D)" in next(
        x.reason for x in r.replacements if x.line == "gasifier_genset"
    )


def test_wind_alone_prints_the_earlier_version() -> None:
    r = _with(wind_kw=10.0, wind_om_share=0.02, wind_life_years=15.0)
    # Every run with staff prints block8/29, whatever it held before
    assert WIND_OUTPUT_VERSION == "block8/23" and r.code_version == "block8/29"


def test_the_seasonal_store_is_bought_once_at_its_rate_a_m2() -> None:
    """The store block 6's chosen gasifier buys, 570 m2 of open-sided roofed shed at USD 125 a m2
    before installation labour and tax, is its own line, bought once (never replaced) with no O&M,
    and prints block8/20. Without a gasifier no store is billed, whatever the quantities say."""
    store = {"biomass_store_m2": 570.0, "biomass_store_usd_m2": 125.0}
    r = _with(**BOTH, **store)
    # Every run with staff prints block8/29, whatever it held before
    assert STORE_OUTPUT_VERSION == "block8/23" and r.code_version == "block8/29"
    line = next(ln for ln in r.capex_lines if ln.line == "biomass_store")
    assert line.quantity == pytest.approx(570.0)
    assert float(line.amount_usd.value) == pytest.approx(570.0 * 125.0)  # type: ignore[arg-type]
    assert line.unit_cost.sources == ("block6",) and "provisional" in (line.unit_cost.note or "")
    assert not any(x.line == "biomass_store" for x in r.replacements)
    assert not any("store" in x.line for x in r.opex_lines)
    assert _capex(r) > _capex(_with(**BOTH))
    none = _with(**{**BOTH, "gasifier_kw": 0.0}, **store)
    assert not any(ln.line == "biomass_store" for ln in none.capex_lines)
    assert none.code_version == "block8/29"


def test_the_consumed_fuel_follows_each_years_load() -> None:
    """Block 6's series, each year's load over the design year's, is charged year by year, its last
    year held to the horizon; the committed case stays the whole year every year."""
    series = (600.0, 900.0, 1234.5)
    r = _with(**BOTH, biomass_fuel_usd_by_year=series)  # type: ignore[arg-type]
    # Every run with staff prints block8/29, whatever it held before
    assert BIOMASS_HELD_OUTPUT_VERSION == "block8/26" and r.code_version == "block8/29"
    whole = _with(**BOTH, biomass_fuel_usd_by_year=series + (1234.5,) * 17)  # type: ignore[arg-type]
    # Every run with staff prints block8/29, whatever it held before
    assert FUEL_OUTPUT_VERSION == "block8/23" and whole.code_version == "block8/29"
    assert [x.by_year for x in whole.opex_lines] == [x.by_year for x in r.opex_lines]
    fuel = next(x for x in r.opex_lines if x.line == "biomass_fuel")
    by_year = [float(v) for v in fuel.by_year]
    assert by_year[:3] == [600.0, 900.0, 1234.5] and set(by_year[3:]) == {1234.5}
    assert "at that year's load" in fuel.basis
    committed = _with(
        **BOTH,
        biomass_fuel_usd_by_year=series,
        biomass_procurement="committed",  # type: ignore[arg-type]
    )
    line = next(x for x in committed.opex_lines if x.line == "biomass_fuel")
    assert {float(v) for v in line.by_year} == {1234.5}


def test_a_fuel_series_shorter_than_the_horizon_holds_its_last_year() -> None:
    """An earlier version filled every year block 6 had not recorded with zero: recorded 40 and 80
    over a four-year horizon, it charged 40, 80, 0, 0; held, the series reads 40, 80, 80, 80."""
    from gisele.core.block8.costing import fuel_series, recorded_years

    by_year = {"1": 40.0, "2": 80.0}
    assert recorded_years(by_year, 4) == (40.0, 80.0)
    assert list(fuel_series(recorded_years(by_year, 4), 4)) == [40.0, 80.0, 80.0, 80.0]
    # a series to the horizon is read as it is, and one longer stops at the horizon
    full = {str(y): float(y) for y in range(1, 6)}
    assert recorded_years(full, 5) == (1.0, 2.0, 3.0, 4.0, 5.0)
    assert recorded_years(full, 3) == (1.0, 2.0, 3.0)
    assert recorded_years(None, 4) == () and recorded_years({}, 4) == ()


def test_the_runner_hands_block_8_only_the_years_block_6_recorded() -> None:
    """The runner's fuel series for block 8 (`biomass_fuel_years`): the recorded years, held
    by block 8, and none when no biomass genset is built."""
    from gisele.api.runner import biomass_fuel_years

    proc = {"consumed_usd_by_year": {"1": 40.0, "2": 80.0}}
    assert biomass_fuel_years(proc, 4, built=True) == (40.0, 80.0)
    assert biomass_fuel_years(proc, 4, built=False) == ()
    assert biomass_fuel_years({}, 4, built=True) == ()
    r = _with(**BOTH, biomass_fuel_usd_by_year=biomass_fuel_years(proc, 20, built=True))  # type: ignore[arg-type]
    fuel = next(x for x in r.opex_lines if x.line == "biomass_fuel")
    assert [float(v) for v in fuel.by_year][:3] == [40.0, 80.0, 80.0]
    assert {float(v) for v in fuel.by_year[2:]} == {80.0}
