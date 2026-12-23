"""Step 2 of the sequence: PV's and the battery's O&M shares fall on their maintainable hardware,
block 8's base, in block 6's LP and in MicroGridsPy alike. The base is the catalogue's price before
installation labour, design, project development and contingency; the battery's inverter-charger
carries the battery's share with its cells."""

from __future__ import annotations

from pathlib import Path

import pytest

from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import supply as s6
from gisele.core.costs import parse_catalogue
from gisele.core.params import resolve

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = parse_catalogue(
    (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
)
P = {k: v.value for k, v in resolve(s6.PARAMS, {}, "block6").items()}
MONEY = s6.Money(rate=0.08, years=20, diesel_usd_l=1.2, peak_kw=50.0)
LIFE = s6.Lifetimes(battery_years=10.0, genset_years=8.0)


def _unit() -> tuple[s6.Prices, s6.lp.UnitNPC]:
    pr = s6.prices(CATALOGUE, P)
    return pr, s6.unit_npc(pr, LIFE, MONEY, P, 0.0)


def test_the_v9_shares_and_the_hardware_they_fall_on() -> None:
    """The v9 catalogue's figures this record quotes: a 1.33 markup, 1% and 2% shares, USD 420
    of array and 180 of inverter a kW, 324 a usable kWh and 300 an inverter-charger kW."""
    pr, _ = _unit()
    assert pr.markup == pytest.approx(1.33)
    assert (pr.om_pv, pr.om_battery) == (0.01, 0.02)
    assert (pr.pv_array_kwp, pr.pv_inverter_kw) == (420.0, 180.0)
    assert pr.battery_kwh == pytest.approx(324.0)
    assert pr.battery_inverter_kw == 300.0


def test_pv_and_the_battery_pay_their_share_on_the_hardware_alone() -> None:
    """Each column's NPC less its capital and replacements is its O&M: on the hardware, with
    no markup, USD 5.70 a kWp and 6.48 a usable kWh a year at v9 (7.58 and 8.62 before)."""
    pr, u = _unit()
    r, n = MONEY.rate, MONEY.years
    af = s6.annuity(r, n)
    dc_ac = float(P["pv_dc_ac_ratio"])
    m = pr.markup
    pv_capital = m * (
        pr.pv_array_kwp * s6.replacement_factor(pr.life_pv, n, r)
        + pr.pv_inverter_kw / dc_ac * s6.replacement_factor(pr.life_inverter, n, r)
    )
    pv_om = (u.pv_kwp - pv_capital) / af
    assert pv_om == pytest.approx((pr.pv_array_kwp + pr.pv_inverter_kw / dc_ac) * pr.om_pv)
    assert pv_om == pytest.approx(5.70)
    bat_om = (u.battery_kwh - m * pr.battery_kwh * s6.replacement_factor(10.0, n, r)) / af
    assert bat_om == pytest.approx(pr.battery_kwh * pr.om_battery)
    assert bat_om == pytest.approx(6.48)


def test_the_inverter_charger_pays_the_battery_s_share_on_its_hardware() -> None:
    """Block 8 counts the battery inverter in the battery's O&M base; block 6 now does too,
    USD 6.00 a kW a year at v9 (nothing before). It is the battery's own inverter, so no
    inverter is counted twice."""
    pr, u = _unit()
    r, n = MONEY.rate, MONEY.years
    capital = pr.markup * pr.battery_inverter_kw * s6.replacement_factor(pr.life_inverter, n, r)
    om = (u.battery_inverter_kw - capital) / s6.annuity(r, n)
    assert om == pytest.approx(pr.battery_inverter_kw * pr.om_battery)
    assert om == pytest.approx(6.00)


def test_micro_grids_py_s_share_is_the_catalogue_s_over_the_markup() -> None:
    """MicroGridsPy multiplies its O&M share by the marked-up price it invests at, so the
    share over the markup charges the same hardware amount as block 6."""
    pr, _ = _unit()
    assert mb.om_on_hardware(pr.om_pv, pr.markup) == pytest.approx(0.01 / 1.33)
    assert mb.om_on_hardware(pr.om_battery, pr.markup) == pytest.approx(0.02 / 1.33)
    pv_usd_w = pr.markup * (pr.pv_array_kwp + pr.pv_inverter_kw / float(P["pv_dc_ac_ratio"]))
    assert pv_usd_w * mb.om_on_hardware(pr.om_pv, pr.markup) == pytest.approx(5.70)
    assert pr.markup * pr.battery_kwh * mb.om_on_hardware(pr.om_battery, pr.markup) == (
        pytest.approx(6.48)
    )
    assert mb.om_on_hardware(0.02, 0.0) == 0.02


def test_every_run_prints_the_new_versions() -> None:
    assert s6.OFF_OUTPUT_VERSION == "block6/37" and s6.WIND_OUTPUT_VERSION == "block6/37"
    assert s6.CODE_VERSION == "block6/50"
    assert s6.BIOMASS_OUTPUT_VERSION == s6.GROUP3_OUTPUT_VERSION == "block6/40"
    assert s6.TIE_OUTPUT_VERSION == "block6/39"
    assert mb.OFF_OUTPUT_VERSION == "mgpy/29" and mb.WIND_OUTPUT_VERSION == "mgpy/29"
    # step 4 (biomass whole units held) keyed on mgpy/25, step 5 (its fuel by year) on 26 E7: a held
    # hydro scheme keys mgpy/28 (the power arriving after the tie); group 3 keys mgpy/30, printed
    # with a biomass genset; the floor held with a scheme prints mgpy/31; MicroGridsPy's pass keyed
    # mgpy/33; The grant on the verdict's points keyed 34; B1 keys 35, printed with a held scheme
    assert mb.FLOOR_OUTPUT_VERSION == "mgpy/31" and mb.BIOMASS_OUTPUT_VERSION == "mgpy/30"
    # the population plan keys 36; a held scheme still prints 35
    assert mb.CODE_VERSION == "mgpy/54" and mb.HYDRO_OUTPUT_VERSION == "mgpy/35"
    assert mb.SOURCES_OUTPUT_VERSION == "mgpy/29"
