"""Each line of the bill is an installed price (no installation or transport share), the track an
installed total (no soft share or contingency either); the turbine set and the board are imported
(D) and pay duty on their hardware part only; the tie line is its cable and poles, or its line and
two transformers, at the catalogue's rates; the bill's O&M a year; each item bought again at its
life. With no scheme held the costing is the default's, version and all."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from gisele.core.block7.pricing import transformer_cost
from gisele.core.block8.costing import (
    CODE_VERSION,
    HYDRO_IMPORTED,
    TIE_OUTPUT_VERSION,
    UNSELECTED_OUTPUT_VERSION,
    CostResult,
    HydroBillLine,
    run_costs,
)
from gisele.core.canonical import canonical_json
from gisele.core.types import Tag
from tests.core.test_block8 import NO_AGEING, _typical_site

# a 20 kW scheme's bill in round numbers: (item, quantity, unit, base, labour, O&M, life, markup)
BILL = (
    ("intake", 1.0, "scheme", 8000.0, 0.0, 40.0, 35.0, True),
    ("canal", 0.0, "m", 0.0, 0.0, 0.0, 35.0, True),
    ("powerhouse", 20.0, "m2", 4000.0, 480.0, 22.4, 35.0, True),
    ("turbine", 20.0, "kW", 20000.0, 2400.0, 448.0, 15.0, True),
    ("penstock", 300.0, "m", 15000.0, 0.0, 150.0, 25.0, True),
    ("board", 1.0, "scheme", 3000.0, 360.0, 67.2, 10.0, True),
    ("track", 0.25, "km", 5000.0, 0.0, 50.0, 25.0, False),
)
LINES = tuple(
    HydroBillLine(
        item=i,
        label=i,
        quantity=q,
        unit=u,
        installed_usd=b + lab,
        labour_usd=lab,
        om_usd_year=om,
        life_years=life,
        markup_eligible=m,
    )
    for i, q, u, b, lab, om, life, m in BILL
)
LV_TIE = {
    "kind": "LV",
    "length_m": 400.0,
    "rows": ["lv_abc_4x95", "pole_wood_9m", "pole_hardware"],
    "poles": 10,
    "transformers": 0,
    "installed_total_rows": [],
}


def _hydro(tie: dict[str, Any] | None = LV_TIE, **kw: object) -> CostResult:
    base = _typical_site(**kw)
    q = dataclasses.replace(
        base.quantities, hydro_bill=LINES, hydro_tie=tie, hydro_label="the reach confirmed"
    )
    return run_costs(dataclasses.replace(base, quantities=q))


def _amount(r: CostResult, line: str) -> float:
    return float(next(x for x in r.capex_lines if x.line == line).amount_usd.value)  # type: ignore[arg-type]


def _central(rid: str) -> float:
    return float(_typical_site().catalogue[rid].central)


def test_no_scheme_held_is_mains_costing() -> None:
    off = run_costs(_typical_site(asset_ageing=NO_AGEING))
    base = _typical_site(asset_ageing=NO_AGEING)
    empty = run_costs(
        dataclasses.replace(
            base, quantities=dataclasses.replace(base.quantities, hydro_bill=(), hydro_tie=None)
        )
    )
    assert UNSELECTED_OUTPUT_VERSION == "block8/23" and off.code_version == "block8/29"
    assert canonical_json(off) == canonical_json(empty)
    assert not any(x.line.startswith("hydro_") for x in off.capex_lines)
    assert not any(x.line == "om_hydro" for x in off.opex_lines)


def test_each_bill_line_is_its_installed_price() -> None:
    r = _hydro(asset_ageing=NO_AGEING)
    assert r.code_version == "block8/29" and CODE_VERSION == "block8/37"
    assert TIE_OUTPUT_VERSION == "block8/25"
    by = {x.line: x for x in r.capex_lines if x.line.startswith("hydro_")}
    for x in LINES:
        rid = f"hydro_{x.item}"
        if x.quantity == 0:
            assert rid not in by  # an empty line is left out
            continue
        assert by[rid].quantity == pytest.approx(x.quantity)
        assert float(by[rid].amount_usd.value) == pytest.approx(x.installed_usd)  # type: ignore[arg-type]
        assert by[rid].bought == ("imported" if x.item in HYDRO_IMPORTED else "local")
        assert by[rid].group == ("site" if x.item == "track" else "generation_storage")
        assert by[rid].unit_cost.tag == Tag.DEFAULT
    assert {"turbine", "board"} == HYDRO_IMPORTED


def test_the_bill_takes_no_installation_share_and_the_track_no_share_at_all() -> None:
    # the costing's mechanics: the development lines off, so contingency rides on
    # the five soft shares alone
    plain = {"block8.development_lines": False}
    off = run_costs(_typical_site(asset_ageing=NO_AGEING, assumptions=plain))
    r = _hydro(asset_ageing=NO_AGEING, assumptions=plain)
    cat = _typical_site().catalogue
    tie = 400.0 * _central("lv_abc_4x95") + 10 * (
        _central("pole_wood_9m") + _central("pole_hardware")
    )
    track = 5000.0
    bill = sum(x.installed_usd for x in LINES)

    def delta(line: str) -> float:
        return _amount(r, line) - _amount(off, line)

    # the installation and transport shares reach the tie's hardware only
    for rid in ("installation_labour", "transport_share"):
        assert delta(rid) == pytest.approx(tie * cat[rid].central / 100.0, abs=0.02)
    # design, development and spares reach the bill but the track, and the tie
    for rid in ("design_engineering", "project_development", "spare_parts"):
        assert delta(rid) == pytest.approx(
            (bill - track + tie) * cat[rid].central / 100.0, abs=0.02
        )
    # contingency on all of it and its soft costs, never on the installed track
    soft = sum(
        delta(rid)
        for rid in (
            "design_engineering",
            "project_development",
            "installation_labour",
            "transport_share",
            "spare_parts",
        )
    )
    assert delta("contingency") == pytest.approx(
        (bill + tie + soft - track) * cat["contingency"].central / 100.0, abs=0.05
    )


def test_duty_falls_on_the_imported_hardware_part_only() -> None:
    off, r = run_costs(_typical_site(asset_ageing=NO_AGEING)), _hydro(asset_ageing=NO_AGEING)
    # the turbine set's and the board's base, not their 12% labour; the tie's cable and pole
    # hardware are imported rows, its wooden poles local
    dutiable = 20000.0 + 3000.0 + 400.0 * _central("lv_abc_4x95") + 10 * _central("pole_hardware")
    assert _amount(r, "import_duty") - _amount(off, "import_duty") == pytest.approx(
        dutiable * 0.075, abs=0.05
    )
    # VAT on every line and on the duty, local or imported
    taxable = sum(x.installed_usd for x in LINES)
    assert _amount(r, "vat") - _amount(off, "vat") > (taxable + dutiable * 0.075) * 0.16


def test_the_bill_s_om_is_shares_every_year() -> None:
    r = _hydro(asset_ageing=NO_AGEING)
    om = next(x for x in r.opex_lines if x.line == "om_hydro")
    total = sum(x.om_usd_year for x in LINES if x.quantity > 0)
    assert total == pytest.approx(777.6)
    assert om.by_year == [pytest.approx(total)] * len(om.by_year)
    assert "not calibrated" in om.basis


def test_each_item_is_bought_again_at_its_life_with_its_taxes() -> None:
    r = _hydro(asset_ageing=NO_AGEING)
    reps = {x.line: x for x in r.replacements if x.line.startswith("hydro_")}
    assert set(reps) == {"hydro_turbine", "hydro_board"}  # the rest outlive the 20 years
    assert reps["hydro_turbine"].year == 15 and reps["hydro_board"].year == 10
    assert reps["hydro_turbine"].amount_usd == pytest.approx(
        (22400.0 + 20000.0 * 0.075) * 1.16, abs=0.01
    )
    assert reps["hydro_board"].amount_usd == pytest.approx(
        (3360.0 + 3000.0 * 0.075) * 1.16, abs=0.01
    )


def test_the_lv_tie_is_its_cable_and_poles_at_the_catalogue_s_rates() -> None:
    r = _hydro(asset_ageing=NO_AGEING)
    assert _amount(r, "hydro_tie_cable") == pytest.approx(400.0 * _central("lv_abc_4x95"))
    assert _amount(r, "hydro_tie_poles") == pytest.approx(10 * _central("pole_wood_9m"))
    assert _amount(r, "hydro_tie_pole_hardware") == pytest.approx(10 * _central("pole_hardware"))
    by = {x.line: x for x in r.capex_lines}
    assert {by[k].group for k in ("hydro_tie_cable", "hydro_tie_poles")} == {"network"}
    assert by["hydro_tie_cable"].bought == "imported" and by["hydro_tie_poles"].bought == "local"
    # the network's O&M share reaches the tie, as block 6 prices it
    off = run_costs(_typical_site(asset_ageing=NO_AGEING))
    om = {x.line: x.by_year[0] for x in r.opex_lines}
    om_off = {x.line: x.by_year[0] for x in off.opex_lines}
    assert om["om_network"] > om_off["om_network"]


def test_the_mv_tie_is_its_line_and_two_transformers() -> None:
    cat = _typical_site().catalogue
    row = "minigrid_mv_line_11kv"
    sourced = cat[row].status == "sourced"
    tie = {
        "kind": "MV",
        "length_m": 2500.0,
        "rows": [row, "transformer", "transformer_fixed"],
        "poles": 0,
        "transformers": 2,
        "transformer_kva": 23,
        "installed_total_rows": [row] if sourced else [],
    }
    r = _hydro(asset_ageing=NO_AGEING, tie=tie)
    assert _amount(r, "hydro_tie_mv_line") == pytest.approx(2.5 * _central(row))
    each = transformer_cost(23, {k: float(v.central) for k, v in cat.items()})
    assert _amount(r, "hydro_tie_transformers") == pytest.approx(2 * each)
    assert not any(x.line == "hydro_tie_cable" for x in r.capex_lines)
