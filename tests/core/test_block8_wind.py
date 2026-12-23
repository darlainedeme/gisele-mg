"""USD/kW of nameplate), its O&M a D share of its installed capex a year and not calibrated,
replaced at its D life; with no wind sized the costing is the default's, version and all."""

from __future__ import annotations

import dataclasses

import pytest

from gisele.core.block8.costing import (
    UNSELECTED_OUTPUT_VERSION,
    WIND_OUTPUT_VERSION,
    CostResult,
    run_costs,
)
from gisele.core.canonical import canonical_json
from tests.core.test_block8 import _typical_site

# These tests are about wind's lines, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}


def _with_wind(kw: float, om: float = 0.02, life: float = 15.0) -> CostResult:
    base = _typical_site(asset_ageing=NO_AGEING)
    q = dataclasses.replace(base.quantities, wind_kw=kw, wind_om_share=om, wind_life_years=life)
    return run_costs(dataclasses.replace(base, quantities=q))


def test_no_wind_is_mains_costing() -> None:
    off = run_costs(_typical_site(asset_ageing=NO_AGEING))
    zero = _with_wind(0.0)
    # Every run with staff prints block8/29, whatever it held before
    assert UNSELECTED_OUTPUT_VERSION == "block8/23" and off.code_version == "block8/29"
    assert canonical_json(off) == canonical_json(zero)
    assert not any(ln.line == "wind_small" for ln in off.capex_lines)
    assert not any(ln.line == "om_wind" for ln in off.opex_lines)


def test_wind_is_priced_per_kw_of_nameplate_with_its_om_and_its_replacement() -> None:
    """Here 10 kW on the catalogue's wind_small row (USD 3,500 a kW central)."""
    r = _with_wind(10.0)
    assert WIND_OUTPUT_VERSION == "block8/23" and r.code_version == "block8/29"
    line = next(ln for ln in r.capex_lines if ln.line == "wind_small")
    assert line.quantity == pytest.approx(10.0)
    hardware = 10.0 * 3500.0
    assert float(line.amount_usd.value) >= hardware  # type: ignore[arg-type]
    om = next(ln for ln in r.opex_lines if ln.line == "om_wind")
    # not calibrated: the D share of the package's installed capex (its hardware with its
    # installation labour), every year, the base block 6 sizes on
    assert om.by_year[0] == pytest.approx(om.by_year[-1])
    labour = _typical_site().catalogue["installation_labour"].central / 100.0
    assert om.by_year[0] == pytest.approx(hardware * (1 + labour) * 0.02)
    assert om.unit_cost.value == 0.02
    reps = [x for x in r.replacements if x.line == "wind_small"]
    assert [x.year for x in reps] == [15]
    assert "wind life 15 years" in reps[0].reason
    off = run_costs(_typical_site(asset_ageing=NO_AGEING))
    assert _capex(r) > _capex(off)


def _capex(r: CostResult) -> float:
    return sum(float(x.amount_usd.value or 0.0) for x in r.capex_lines)  # type: ignore[arg-type]


def _machines(units: int = 2, price: float = 11704.97) -> CostResult:
    base = _typical_site(asset_ageing=NO_AGEING)
    q = dataclasses.replace(
        base.quantities,
        wind_kw=20.0 * units,
        wind_om_share=0.02,
        wind_life_years=15.0,
        wind_usd_kw=price,
        wind_class="20 kW",
        wind_units=units,
    )
    return run_costs(dataclasses.replace(base, quantities=q))


def test_whole_machines_at_installed_class_price() -> None:
    """Two 20 kW machines at USD 11,704.97 a kW installed. The price holds its installation, so the
    line takes no installation share, but freight is outside it, so the transport share still
    applies; its O&M is the D share of the installed price as it stands, and the machines are bought
    again at their life, duty on the hardware part only."""
    from gisele.core.block8.costing import WIND_INSTALLED_OUTPUT_VERSION

    r = _machines()
    # Every run with staff prints block8/29, whatever it held before
    assert WIND_INSTALLED_OUTPUT_VERSION == "block8/23" and r.code_version == "block8/29"
    assert not any(ln.line == "wind_small" for ln in r.capex_lines)
    line = next(ln for ln in r.capex_lines if ln.line == "wind_turbines")
    assert line.quantity == pytest.approx(40.0)
    price = 40.0 * 11704.97
    assert "2 x 20 kW" in str(line.item)
    om = next(ln for ln in r.opex_lines if ln.line == "om_wind")
    assert om.by_year[0] == pytest.approx(price * 0.02)
    reps = [x for x in r.replacements if x.line == "wind_turbines"]
    assert [x.year for x in reps] == [15]
    # the transport share falls on the machines, the installation share does not: the soft
    # lines move by the transport share's part of the price alone, against a run whose wind
    # line is the same price with no share at all (a fixed-price total)
    off = run_costs(_typical_site(asset_ageing=NO_AGEING))
    soft = {ln.line: float(ln.amount_usd.value or 0.0) for ln in r.capex_lines}  # type: ignore[arg-type]
    soft_off = {ln.line: float(ln.amount_usd.value or 0.0) for ln in off.capex_lines}  # type: ignore[arg-type]
    cat = _typical_site().catalogue
    assert soft["transport_share"] - soft_off["transport_share"] == pytest.approx(
        price * cat["transport_share"].central / 100.0, rel=1e-6
    )
    assert soft["installation_labour"] == pytest.approx(soft_off["installation_labour"])
    # duty on the hardware part only: the price over one plus the installation share
    labour = cat["installation_labour"].central / 100.0
    assert soft["import_duty"] - soft_off["import_duty"] == pytest.approx(
        price / (1 + labour) * 0.075, rel=1e-6
    )


def test_the_legacy_price_keeps_its_line_and_version() -> None:
    r = _with_wind(20.0)
    # Every run with staff prints block8/29, whatever it held before
    assert WIND_OUTPUT_VERSION == "block8/23" and r.code_version == "block8/29"
    assert any(ln.line == "wind_small" for ln in r.capex_lines)
