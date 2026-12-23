"""Block 8, costing.

The fixture is a small catalogue of round unit costs (tests/fixtures/costs_catalogue.csv)
and known quantities, so every figure below is worked out by hand.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from gisele.core.block8.costing import (
    ESMAP_2019_SPLIT,
    OPEX_CALIBRATION,
    OPEX_OTHER_ESMAP_2019,
    OPEX_STAFF_ESMAP_2019,
    PARAMS,
    ROLES,
    SENSITIVITIES,
    SOLAR_LINES,
    STAFFING,
    TYPICAL_CONNECTIONS,
    TYPICAL_OPEX_USD_CONNECTION_YEAR,
    TYPICAL_OPEX_USD_KW_YEAR,
    CostInputs,
    CostResult,
    Quantities,
    Taxes,
    reserve_monthly,
    run_costs,
    staff_costs,
)
from gisele.core.canonical import canonical_json
from gisele.core.costs import apply_edits, parse_catalogue, parse_quotes
from gisele.core.params import resolve, values
from gisele.core.types import Tag, Value
from gisele.data.adapters import COST_CATALOGUE

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = parse_catalogue((ROOT / "tests/fixtures/costs_catalogue.csv").read_text())


def _v(x: float | bool, unit: str | None = None) -> Value:
    return Value(value=x, unit=unit, tag=Tag.DEFAULT, sources=("country-table",))


QUANTITIES = Quantities(
    pv_kwp=10,  # modules, mounting and DC at 0.20, 0.10 and 0.05 USD/Wp: 3,500
    pv_inverter_kw=8,  # 800
    battery_kwh=20,  # 4,000, BMS and enclosure 10%: 400
    battery_inverter_kw=5,  # 750
    genset_new_kw=5,  # 1,500
    cable_m={"lv_abc_4x35": 1000},  # 5,000
    poles=25,  # 2,500 and 500 of hardware
    stays=5,  # 150
    earthing_sets=5,  # 50
    switches=1,  # 500
    breakers=2,  # 400
    lv_m=1000,
    drops=50,  # 500 of fittings
    drop_m=1000,  # 1,000
    meters_1ph=50,  # 2,500
    households=48,
    productive=2,  # 200
    pv_field_m2=85,  # with the 15 m2 power house a 10 m square, fenced 20 m a side
)


D2223_OFF = {"block8.outside_meter_box": False, "block8.failed_screen_rcd": False}


def _off(kw: dict[str, object]) -> dict[str, object]:
    given = kw.get("assumptions") or {}
    # the sourced development lines off too: these tests are about the
    # costing's mechanics (tests/core/test_block8_development.py is about the lines)
    off = {**D2223_OFF, "block8.development_lines": False}
    return {**kw, "assumptions": {**off, **given}}  # type: ignore[dict-item]


# These fixtures cost block 8 alone, with no block 6 run and so no ledger, and these tests are about
# block 8's costing, not ageing (tests/core/test_asset_ageing.py is), so the runs they make set
# ageing off. The helpers below are shared with other test files and keep the package's default
NO_AGEING = {"ws05.asset_ageing_enabled": False}


def _inputs(**kw: object) -> CostInputs:
    kw = _off(kw)
    base = CostInputs(
        site_id="fixture",
        catalogue=CATALOGUE,
        quantities=QUANTITIES,
        connections_by_year=[50.0] * 20,
        design_year=1,
        wiring_operator_usd=0.0,
        wiring_subsidy_usd=0.0,
        wiring_note="",
        fuel_litres_by_year=[1000.0] * 20,
        diesel_usd_l=_v(1.5, "USD/l"),
        genset_hours_per_year=500.0,
        battery_life_years=10.0,
        genset_life_years=8.0,
        kwh_sold_by_year=[20000.0] * 20,
        discount_rate=_v(0.10),
        taxes=Taxes(vat=_v(0.10), duty=_v(0.05), solar_exemption=_v(False)),
    )
    return dataclasses.replace(base, **kw)  # type: ignore[arg-type]


# the hand-computed tests below work on the placeholders as they are
RAW = {"block8.opex_calibration": 1.0, "block8.typical_connections": 0}


def _typical_site(**kw: object) -> CostInputs:
    """AMDA 2024's average site in Eastern and Southern Africa, 209 connections (p. 22) and 45.3 kW
    (USD 26 a connection over USD 120 a kW a year, figure 14, p. 46), with the reference site's
    private design at the national offer scaled to it (49.4 kWp, 41.1 kW of PV inverter, 58.8 kWh,
    12.5 kW of battery inverter, a 2.8 kW generator running 1,887 hours on 1,253 litres, 4,575 m of
    LV on 136 poles), generation by the kW and the network and connections by the connections;
    Mozambique's taxes and diesel price; the packaged catalogue."""
    q = Quantities(
        pv_kwp=45.3,
        pv_inverter_kw=37.7,
        battery_kwh=53.9,
        battery_inverter_kw=11.5,
        genset_new_kw=2.6,
        cable_m={"lv_abc_4x16": 4394.0, "lv_abc_4x35": 992.0, "lv_abc_4x50": 771.0},
        poles=183,
        stays=50,
        earthing_sets=38,
        switches=5,
        breakers=1,
        lv_m=6157.0,
        drops=195,
        drop_m=9542.0,
        meters_1ph=197,
        households=202,
        productive=7,
        pv_field_m2=543.6,  # 8 m2 a kWp, spacing 1.5
    )
    base = CostInputs(
        site_id="typical",
        catalogue=parse_catalogue(COST_CATALOGUE.package_text()),
        quantities=q,
        connections_by_year=[TYPICAL_CONNECTIONS] * 20,
        design_year=1,
        wiring_operator_usd=0.0,
        wiring_subsidy_usd=0.0,
        wiring_note="",
        fuel_litres_by_year=[1150.0] * 20,
        diesel_usd_l=_v(1.82, "USD/l"),
        genset_hours_per_year=1887.0,
        battery_life_years=10.0,
        genset_life_years=15.0,
        kwh_sold_by_year=[56000.0] * 20,
        discount_rate=_v(0.121),
        taxes=Taxes(vat=_v(0.16), duty=_v(0.075), solar_exemption=_v(False)),
    )
    return dataclasses.replace(base, **kw)  # type: ignore[arg-type]


def _line(r: CostResult, line: str) -> float:
    return float(next(x for x in r.capex_lines if x.line == line).amount_usd.value)  # type: ignore[arg-type]


def test_known_quantities_reproduce_the_hand_computed_costs() -> None:
    r = run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=RAW))
    group = {g: v.value for g, v in r.capex["by_group"].items()}
    # hardware: generation and storage 3,500 + 800 + 4,000 + 400 + 750 + 1,500 + 1,000
    # (monitoring) + 500 (earthing) = 12,450; site 1,500 (15 m2) + 800 (80 m of fence) +
    # 2,000 = 4,300; network 5,000 + 2,500 + 500 + 150 + 50 + 500 + 400 = 9,100;
    # connections 2,500 + 1,000 + 500 + 200 = 4,200; 30,050 in all
    assert group["generation_storage"] == 12450.0
    assert group["site"] == 4300.0
    assert group["network"] == 9100.0
    assert group["connections"] == 4200.0
    # soft: 5 + 5 + 10 + 5 + 2% of 30,050 = 8,113.50, permits and engagement 2,000,
    # contingency 10% of 40,163.50 = 4,016.35
    assert _line(r, "installation_labour") == 3005.0
    assert _line(r, "contingency") == 4016.35
    assert group["soft"] == 14129.85
    # duty 5% of the imported hardware (all but site, poles, stays, earthing sets and the
    # commercial installation: 22,850) = 1,142.50; VAT 10% of 45,322.35 = 4,532.235
    assert _line(r, "import_duty") == 1142.5
    assert r.capex["total"].value == pytest.approx(49854.585, abs=0.006)
    assert r.capex["by_year"][0] == r.capex["total"].value  # one cohort, all in year 0
    # shares of the hardware, soft costs and taxes pro rata
    assert r.shares["generation_storage"].value == pytest.approx(16750 / 30050, abs=1e-4)
    assert r.shares["network"].value == pytest.approx(9100 / 30050, abs=1e-4)
    assert r.shares["connections"].value == pytest.approx(4200 / 30050, abs=1e-4)
    # opex in year 1 (private_local, 50 connections): technician 1.05 FTE x 300, sales
    # 1.1 x 200, guard 1 x 100, manager 0.5 x 500, a month: 10,620 a year; diesel 1,500;
    # PV 1% of 4,300 = 43; battery 2% of 5,150 = 103; generator 500 h x 1 = 500; network
    # 2% of 9,100 = 182; insurance 1% of 49,854.585 = 498.55; land 0.04 ha x 100 = 4;
    # communication 600; transport 1,200
    opex = {x.line: x.by_year[0] for x in r.opex_lines}
    assert sum(opex[k] for k in opex if k.startswith("staff_")) == 10620.0
    assert opex["insurance"] == pytest.approx(498.55, abs=0.006)
    assert opex["land_lease"] == 4.0
    assert r.opex_by_year[1] == pytest.approx(15250.55, abs=0.01)
    reps = [(x.component, x.year, x.amount_usd) for x in r.replacements]
    assert reps == [
        ("generator", 8, 1897.5),
        ("PV inverter", 10, 1012.0),
        ("battery", 10, 5566.0),
        ("battery inverter", 10, 948.75),
        ("meters", 10, 3162.5),
        ("generator", 16, 1897.5),
    ]
    assert r.headlines["cost_per_connection"].value == pytest.approx(49854.585 / 50, abs=0.01)
    assert r.status == "computed" and not r.warnings


def test_the_reserve_funds_every_replacement() -> None:
    """The reserve is the annuity of the schedule at the savings rate: saved every
    month, it pays each replacement when due and ends the horizon at zero."""
    r = run_costs(_inputs(asset_ageing=NO_AGEING))
    schedule = [(x.year, x.amount_usd) for x in r.replacements]
    rate, years = 0.03, 20
    monthly = reserve_monthly(schedule, rate, years)
    assert r.reserve["monthly"].value == pytest.approx(monthly, abs=0.005)
    rm = (1 + rate) ** (1 / 12) - 1
    balance, due = 0.0, dict[int, float]()
    for y, a in schedule:
        due[12 * y] = due.get(12 * y, 0.0) + a
    for month in range(1, 12 * years + 1):
        balance = balance * (1 + rm) + monthly - due.get(month, 0.0)
    total = sum(a for _, a in schedule)
    assert abs(balance) < 0.01 * total
    # against the yearly annuity of the same schedule, within 1% once
    # the monthly savings are valued at the year's end
    pv = sum(a / (1 + rate) ** y for y, a in schedule)
    yearly = pv * rate / (1 - (1 + rate) ** -years)
    assert monthly * ((1 + rm) ** 12 - 1) / rm == pytest.approx(yearly, rel=0.01)


def test_every_line_carries_a_source() -> None:
    r = run_costs(
        _inputs(asset_ageing=NO_AGEING, wiring_operator_usd=115.0, wiring_note="block 3's offer")
    )
    assert any(x.line == "wiring_operator" for x in r.capex_lines)
    for x in r.capex_lines:
        assert x.unit_cost.sources and all(x.unit_cost.sources), x.line
        assert x.amount_usd.sources and all(x.amount_usd.sources), x.line
        assert x.unit_cost.tag is not None, x.line
    for o in r.opex_lines:
        assert o.unit_cost.sources and all(o.unit_cost.sources), o.line
    for row in r.catalogue:
        assert row["source"], row["id"]


def test_capex_grows_with_the_network_and_the_connections() -> None:
    base = run_costs(_inputs(asset_ageing=NO_AGEING)).capex["total"].value
    longer = dataclasses.replace(QUANTITIES, cable_m={"lv_abc_4x35": 1500}, poles=35)
    more = dataclasses.replace(QUANTITIES, meters_1ph=70, drops=70, drop_m=1400, households=68)
    assert run_costs(_inputs(asset_ageing=NO_AGEING, quantities=longer)).capex["total"].value > base  # type: ignore[operator]
    assert run_costs(_inputs(asset_ageing=NO_AGEING, quantities=more)).capex["total"].value > base  # type: ignore[operator]


def test_the_solar_exemption_touches_pv_batteries_and_inverters_only() -> None:  # test 6, B5
    taxed = run_costs(_inputs(asset_ageing=NO_AGEING))
    exempt = run_costs(
        _inputs(
            asset_ageing=NO_AGEING,
            taxes=Taxes(vat=_v(0.10), duty=_v(0.05), solar_exemption=_v(True)),
        )
    )
    solar = sum(_line(taxed, x) for x in SOLAR_LINES if any(c.line == x for c in taxed.capex_lines))
    assert solar == 7950.0  # modules 2,000, inverters 800 and 750, battery 4,000 and BMS 400
    # duty falls by 5% of the solar lines, all imported, and by nothing else
    assert _line(taxed, "import_duty") - _line(exempt, "import_duty") == pytest.approx(397.5)
    # VAT by 10% of the solar lines and their duty
    vat_drop = _line(taxed, "vat") - _line(exempt, "vat")
    assert vat_drop == pytest.approx(0.1 * (7950 + 397.5), abs=0.011)  # both rounded to cents
    # mounting and DC cabling are not modules: they keep their duty
    assert "pv_mounting" not in SOLAR_LINES and "pv_dc_bos" not in SOLAR_LINES
    # the lines themselves do not change
    for x in taxed.capex_lines:
        if x.group not in ("taxes", "soft"):
            assert _line(exempt, x.line) == x.amount_usd.value


def test_zero_connections_and_a_brownfield_generator() -> None:
    empty = dataclasses.replace(
        QUANTITIES, meters_1ph=0, drops=0, drop_m=0, households=0, productive=0
    )
    r = run_costs(_inputs(asset_ageing=NO_AGEING, quantities=empty, connections_by_year=[0.0] * 20))
    assert r.status == "no_connections" and r.warnings
    assert r.headlines["cost_per_connection"].value is None
    assert r.capex["by_group"]["generation_storage"].value == 12450.0
    old = dataclasses.replace(
        QUANTITIES, genset_new_kw=0.0, genset_existing_kw=10.0, existing_genset_remaining_years=4
    )
    b = run_costs(_inputs(asset_ageing=NO_AGEING, quantities=old, assumptions=RAW))
    line = next(x for x in b.capex_lines if x.line == "genset_existing")
    assert line.amount_usd.value == 0.0 and line.quantity == 10.0
    opex = {x.line: x.by_year[0] for x in b.opex_lines}
    assert opex["fuel"] == 1500.0 and opex["om_genset"] == 500.0  # still carried
    # replaced at the end of its remaining life, then every eight years
    assert [x.year for x in b.replacements if x.component == "existing generator"] == [4, 12]


def test_connection_capital_follows_the_cohorts() -> None:
    ramp = [30.0, 42.5, 50.0] + [50.0] * 17
    r = run_costs(_inputs(asset_ageing=NO_AGEING, connections_by_year=ramp, design_year=3))
    meters = next(x for x in r.capex_lines if x.line == "meter_1ph")
    assert meters.phasing == {0: 0.6, 1: 0.25, 2: 0.15}
    assert r.capex["by_year"][1] > 0 and r.capex["by_year"][2] > 0
    assert sum(r.capex["by_year"]) == pytest.approx(r.capex["total"].value, abs=0.01)  # type: ignore[arg-type]
    # the meters of each cohort are replaced ten years after they went in
    years = sorted({x.year for x in r.replacements if x.component == "meters"})
    assert years == [10, 11, 12]


def test_determinism() -> None:
    a = canonical_json(run_costs(_inputs(asset_ageing=NO_AGEING)))
    b = canonical_json(run_costs(_inputs(asset_ageing=NO_AGEING)))
    assert a == b


def test_a_quote_file_overrides_as_measured() -> None:
    text = (
        "line_id,value,unit,currency,supplier\n"
        "pv_module,0.18,USD/Wp,USD,Supplier A\n"
        "meter_1ph,3191,MZN/each,MZN,Supplier B\n"
        "genset,350,USD/kWp,USD,Supplier C\n"
        "unknown_line,1,USD/m,USD,Supplier D\n"
    )
    edits, errors = parse_quotes(text, CATALOGUE, currency="MZN", fx_per_usd=63.82)
    assert set(edits) == {"catalogue.pv_module", "catalogue.meter_1ph"}
    assert edits["catalogue.meter_1ph"]["value"] == pytest.approx(3191 / 63.82)
    assert "MZN 63.82 per USD" in edits["catalogue.meter_1ph"]["note"]
    assert len(errors) == 2  # the unit that is not the row's, the line that does not exist
    cat = apply_edits(CATALOGUE, edits)
    assert cat["pv_module"].tag == Tag.MEASURED and cat["pv_module"].central == 0.18
    r = run_costs(_inputs(asset_ageing=NO_AGEING, catalogue=cat))
    line = next(x for x in r.capex_lines if x.line == "pv_module")
    assert line.amount_usd.value == 1800.0 and line.unit_cost.tag == Tag.MEASURED
    assert "a user quote" in (line.unit_cost.note or "")
    snap = {x["id"]: x for x in r.catalogue}
    assert snap["pv_module"]["resolved_from"] == "user quote"


def test_the_typical_site_costs_amda_2024s_opex_per_connection() -> None:
    """The factor was solved so a typical private site reproduced AMDA 2024's opex per connection,
    USD 26 a year in Eastern and Southern Africa (figure 14, p. 46), with the placeholders as they
    were, fuel apart, and pinned: a change to the catalogue or to the typical site shows here. The
    factor stays as solved and falls on the lines other than staff; staff are paid their rates
    unscaled, so the typical site now costs its staff at their rates plus the factor's share of the
    rest."""
    raw = run_costs(
        _typical_site(
            asset_ageing=NO_AGEING, **_off({"assumptions": {"block8.opex_calibration": 1.0}})
        )
    )
    before = {o.line: o.by_year[4] for o in raw.opex_lines}
    fuel = before["fuel"]
    target = TYPICAL_OPEX_USD_CONNECTION_YEAR * TYPICAL_CONNECTIONS
    solved = (target - fuel) / (raw.opex_by_year[5] - fuel)
    assert abs(OPEX_CALIBRATION - solved) < 5e-4
    r = run_costs(_typical_site(asset_ageing=NO_AGEING, **_off({})))
    assert r.operating_model is not None and r.operating_model.value == "private_local"
    staff = sum(v for k, v in before.items() if k in ROLES)
    other = sum(v for k, v in before.items() if k not in (*ROLES, "fuel", "collection_fees"))
    after = {o.line: o.by_year[4] for o in r.opex_lines}
    assert {k: after[k] for k in ROLES} == {k: before[k] for k in ROLES}  # unscaled
    assert r.opex_by_year[5] == pytest.approx(staff + OPEX_CALIBRATION * other + fuel, abs=0.05)
    assert r.opex_by_year[5] / TYPICAL_CONNECTIONS > TYPICAL_OPEX_USD_CONNECTION_YEAR
    # the typical site's 45.3 kW is still the ratio of AMDA's two figures (USD 120 a kW)
    per_kw = TYPICAL_OPEX_USD_CONNECTION_YEAR * TYPICAL_CONNECTIONS / 45.3
    assert abs(per_kw - TYPICAL_OPEX_USD_KW_YEAR) < 1.2
    assert after["fuel"] == fuel  # block 6's litres, not scaled
    for line in before.keys() - {"fuel", "collection_fees", *ROLES}:
        assert after[line] == pytest.approx(before[line] * OPEX_CALIBRATION, abs=0.01)
    om = next(o for o in r.opex_lines if o.line == "om_network")
    assert "calibrated to AMDA 2024" in om.basis
    assert r.parameters["opex_calibration"].value == OPEX_CALIBRATION
    # today's defaults carry the box: its upkeep is on top of AMDA's 26
    today = run_costs(_typical_site(asset_ageing=NO_AGEING))
    extra = today.opex_by_year[5] / TYPICAL_CONNECTIONS - r.opex_by_year[5] / TYPICAL_CONNECTIONS
    assert 0.0 < extra < 0.5


def test_the_per_site_staff_and_overheads_scale_with_the_site() -> None:
    """Staffing by operating model, scaled to site size. Below the typical site's 209 connections
    the per-site staff, communication and transport are in proportion to the connections, at and
    above it they are whole, so the staff per connection is flat below it and falls above it."""

    def opex(n: float, model: str = "private_local") -> dict[str, float]:
        edits = {"block8.opex_calibration": 1.0, "block8.operating_model": model}
        r = run_costs(
            _inputs(asset_ageing=NO_AGEING, connections_by_year=[n] * 20, assumptions=edits)
        )
        return {o.line: o.by_year[0] for o in r.opex_lines}

    salary = {role: CATALOGUE[role].central for role in STAFFING["private_local"]}
    for model in ("public", "private_local", "private_portfolio"):
        for n in (50.0, 209.0, 400.0):
            size = min(n / TYPICAL_CONNECTIONS, 1.0)
            want = sum(
                12.0 * salary[role] * (fte[0] * size + fte[1] * n / 1000.0)
                for role, fte in STAFFING[model].items()
            )
            got = opex(n, model)
            assert sum(v for k, v in got.items() if k.startswith("staff_")) == pytest.approx(
                want, abs=0.05
            )
            assert got["communication"] == pytest.approx(50.0 * 12.0 * size, abs=0.01)
            assert got["transport_opex"] == pytest.approx(100.0 * 12.0 * size, abs=0.01)

    def per_connection(n: float) -> float:
        return sum(v for k, v in opex(n).items() if k.startswith("staff_")) / n

    assert per_connection(50.0) == pytest.approx(per_connection(150.0), rel=1e-4)
    assert per_connection(400.0) < 0.75 * per_connection(209.0)


def test_a_line_the_user_quoted_or_edited_is_taken_as_it_is() -> None:
    """The calibration and the size scaling touch placeholders only: a quoted line, an
    edited line or an edited staffing table is the user's figure."""
    table = {m: {r: [1.0, 0.0] for r in STAFFING[m]} for m in STAFFING}
    cat = apply_edits(
        CATALOGUE,
        {
            "catalogue.transport_opex": {"value": 80.0, "measured": True},
            "catalogue.om_network": 3.0,
        },
    )
    r = run_costs(
        _inputs(asset_ageing=NO_AGEING, catalogue=cat, assumptions={"block8.staffing": table})
    )
    got = {o.line: o for o in r.opex_lines}
    assert got["transport_opex"].by_year[0] == 960.0
    assert "as the user entered it" in got["transport_opex"].basis
    assert got["om_network"].by_year[0] == pytest.approx(9100.0 * 0.03, abs=0.01)
    # one FTE a role, whole at 50 connections, at the fixture's rates
    staff = sum(o.by_year[0] for k, o in got.items() if k.startswith("staff_"))
    assert staff == pytest.approx(12.0 * (300 + 200 + 100 + 500), abs=0.01)
    assert "the user's table" in got["staff_guard"].basis
    # the placeholders beside them are calibrated and scaled
    size = 50.0 / TYPICAL_CONNECTIONS
    assert got["communication"].by_year[0] == pytest.approx(
        600.0 * size * OPEX_CALIBRATION, abs=0.01
    )
    assert got["insurance"].by_year[0] == pytest.approx(
        next(
            o
            for o in run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=RAW)).opex_lines
            if o.line == "insurance"
        ).by_year[0]
        * OPEX_CALIBRATION,
        abs=0.01,
    )


def test_installed_rows_take_no_labour_or_transport_share() -> None:
    """The small pole transformers are priced installed, so adding them adds no installation
    labour or transport share, the other soft shares still apply, and the duty falls on their
    hardware part only."""
    v9 = (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
    cat = {**CATALOGUE, **parse_catalogue(v9)}
    mv = dataclasses.replace(
        QUANTITIES, mv_line_row="grid_mv_line_33kv", mv_km=2.0, transformers=1, transformer_kva=25.0
    )
    q = dataclasses.replace(mv, transformer_units={"transformer_1ph_5kva": 2.0})
    before = run_costs(
        _inputs(asset_ageing=NO_AGEING, quantities=mv, catalogue=cat, assumptions=RAW)
    )
    after = run_costs(_inputs(asset_ageing=NO_AGEING, quantities=q, catalogue=cat, assumptions=RAW))
    units = 2 * 1800.0
    assert _line(after, "installation_labour") == _line(before, "installation_labour")
    assert _line(after, "transport_share") == _line(before, "transport_share")
    assert _line(after, "design_engineering") - _line(before, "design_engineering") == (
        pytest.approx(0.05 * units, abs=0.01)
    )
    in_hw = 1.0 + (cat["installation_labour"].central + cat["transport_share"].central) / 100.0
    assert _line(after, "import_duty") - _line(before, "import_duty") == pytest.approx(
        units / in_hw * 0.05, abs=0.01
    )


def test_house_wiring_is_outside_the_soft_cost_base() -> None:
    before = run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=RAW))
    after = run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=RAW, wiring_operator_usd=115.0))
    for rid in ("installation_labour", "transport_share", "design_engineering", "contingency"):
        assert _line(after, rid) == _line(before, rid)
    households = QUANTITIES.households
    assert after.capex["total"].value - before.capex["total"].value == pytest.approx(
        115.0 * households * 1.10, abs=0.02
    )


def test_the_calibrated_lines_are_the_ones_the_factor_scales() -> None:
    """The list Assumptions reads to show the applied rate is every line the factor scales on a run
    that holds them all, and no staff line."""
    from gisele.core.block8.costing import CALIBRATED_LINES

    r = run_costs(_typical_site(asset_ageing=NO_AGEING))
    scaled = {o.line for o in r.opex_lines if "times 0." in o.basis}
    assert scaled <= set(CALIBRATED_LINES) and not scaled & set(ROLES)
    assert {"om_pv", "om_battery", "om_network", "insurance", "communication"} <= scaled


def test_a_sourced_staff_rate_takes_no_calibration() -> None:
    """A placeholder staff rate is no longer calibrated either, so the same rate costs the same."""
    measured = apply_edits(
        CATALOGUE, {"catalogue.staff_technician": {"value": 300.0, "measured": True}}
    )
    plain = {o.line: o.by_year[0] for o in run_costs(_inputs(asset_ageing=NO_AGEING)).opex_lines}
    mine = {
        o.line: o.by_year[0]
        for o in run_costs(_inputs(asset_ageing=NO_AGEING, catalogue=measured)).opex_lines
    }
    assert CATALOGUE["staff_technician"].central == 300.0
    assert plain["staff_technician"] == mine["staff_technician"]
    assert plain["staff_sales"] == mine["staff_sales"]


def test_staff_are_paid_at_least_the_sector_minimum_wage() -> None:
    """Each role's monthly rate is the larger of the catalogue's and its sector's minimum wage in
    the INSS table in force from 1 April 2026, plus the employer's 4%, at the run's exchange rate.
    On the revised catalogue only the guard's rate (USD 137.94) is below its floor: MZN 8,690 x 1.04
    at MZN 63.82 is USD 141.61. A measured or user rate, and a run in another currency, are taken as
    they are."""
    from gisele.core.block8.costing import WAGE_FLOOR, staff_rate
    from gisele.core.costs import apply_mode
    from gisele.data.adapters import COST_CATALOGUE_06

    base = parse_catalogue(COST_CATALOGUE.package_text())
    revised = apply_mode(base, "revised_recalibrated", COST_CATALOGUE_06.package_text())
    floors = {r: WAGE_FLOOR[r][1] * 1.04 / 63.82 for r in ROLES}
    assert floors["staff_guard"] == pytest.approx(141.61, abs=0.01)
    assert floors["staff_technician"] == floors["staff_manager"] == pytest.approx(168.93, abs=0.01)
    assert floors["staff_sales"] == pytest.approx(176.73, abs=0.01)
    paid = {r: staff_rate(r, revised[r], "MZN", 63.82) for r in ROLES}
    assert paid["staff_guard"][0] == pytest.approx(floors["staff_guard"])
    assert "private security minimum wage, MZN 8,690" in (paid["staff_guard"][1] or "")
    for r in ("staff_technician", "staff_sales", "staff_manager"):
        assert paid[r] == (revised[r].central, None)  # above their floors
    assert staff_rate("staff_guard", revised["staff_guard"], "USD", 1.0)[1] is None
    assert staff_rate("staff_guard", revised["staff_guard"], "MZN", None)[1] is None
    mine = apply_edits(revised, {"catalogue.staff_guard": {"value": 100.0, "measured": True}})
    assert staff_rate("staff_guard", mine["staff_guard"], "MZN", 63.82) == (100.0, None)
    # in block 8 (the fixture's catalogue, the guard at USD 100): the guard's line is paid at
    # the floor and says so; in USD, or with no rate, the catalogue's rate stands
    r = run_costs(_inputs(asset_ageing=NO_AGEING, currency="MZN", fx_per_usd=63.82))
    guard = next(o for o in r.opex_lines if o.line == "staff_guard")
    assert guard.unit_cost.value == pytest.approx(141.61, abs=0.01)
    assert "minimum wage" in guard.basis and "minimum wage" in (guard.unit_cost.note or "")
    plain = next(
        o for o in run_costs(_inputs(asset_ageing=NO_AGEING)).opex_lines if o.line == "staff_guard"
    )
    assert plain.unit_cost.value == CATALOGUE["staff_guard"].central == 100.0
    assert guard.by_year[0] == pytest.approx(plain.by_year[0] * 141.61 / 100.0, abs=0.05)
    tech = next(o for o in r.opex_lines if o.line == "staff_technician")
    assert tech.unit_cost.value == CATALOGUE["staff_technician"].central
    assert "unscaled" in tech.basis and r.code_version == "block8/29"


def test_the_small_single_phase_units_are_priced_each() -> None:
    v9 = (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
    cat = {**CATALOGUE, **parse_catalogue(v9)}
    q = dataclasses.replace(
        QUANTITIES,
        mv_line_row="grid_mv_line_33kv",
        mv_km=2.0,
        transformers=1,
        transformer_kva=25.0,
        transformer_units={"transformer_1ph_5kva": 2.0, "transformer_1ph_16kva": 1.0},
        step_up_kva=50.0,
        mv_reclosers=1,
    )
    r = run_costs(_inputs(asset_ageing=NO_AGEING, quantities=q, catalogue=cat))
    amount = {x.line: x.amount_usd.value for x in r.capex_lines}
    assert amount["transformer_1ph_5kva"] == pytest.approx(2 * 1800.0)
    assert amount["transformer_1ph_16kva"] == pytest.approx(2600.0)
    assert amount["transformer"] == pytest.approx(25 * 80.0)
    assert amount["transformer_fixed"] == pytest.approx(2500.0)
    assert "transformer_1ph_10kva" not in amount


def test_the_mv_option_is_priced() -> None:
    """Block 7's MV+LV quantities at the catalogue's central values: the per-km line
    row on every circuit km, a larger conductor at its difference over ACSR 25, the
    transformers per kVA and each, the step-up per kVA, a recloser per MV feeder."""
    v9 = (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
    cat = {**CATALOGUE, **parse_catalogue(v9)}
    q = dataclasses.replace(
        QUANTITIES,
        mv_line_row="grid_mv_line_33kv",
        mv_km=4.7,
        mv_conductor_km={"mv_conductor_acsr_50": 1.0},
        transformers=4,
        transformer_kva=200.0,
        step_up_kva=100.0,
        mv_reclosers=1,
    )
    r = run_costs(_inputs(asset_ageing=NO_AGEING, quantities=q, catalogue=cat))
    amount = {x.line: x.amount_usd.value for x in r.capex_lines}
    assert amount["grid_mv_line_33kv"] == pytest.approx(4.7 * 15000.0)
    assert amount["mv_conductor_acsr_50"] == pytest.approx(1.0 * (2500.0 - 1500.0))
    assert amount["transformer"] == pytest.approx(200 * 80.0)
    assert amount["transformer_fixed"] == pytest.approx(4 * 2500.0)
    assert amount["step_up_transformer"] == pytest.approx(100 * 100.0)
    assert amount["mv_recloser"] == pytest.approx(15000.0)
    groups = {x.line: x.group for x in r.capex_lines}
    assert all(groups[k] == "network" for k in ("grid_mv_line_33kv", "transformer"))
    # an LV-only design has none of these lines
    plain = {x.line for x in run_costs(_inputs(asset_ageing=NO_AGEING, catalogue=cat)).capex_lines}
    assert not plain & {"grid_mv_line_33kv", "transformer", "mv_recloser"}


def test_a_site_without_a_network_says_so() -> None:
    """A site whose LV design is infeasible: block 8 costs the rest and says the network is left
    out, in the warnings and on the headline."""
    none = dataclasses.replace(
        QUANTITIES, cable_m={}, poles=0, stays=0, earthing_sets=0, switches=0, breakers=0
    )
    r = run_costs(
        _inputs(asset_ageing=NO_AGEING, quantities=none, network_missing="block 7: infeasible")
    )
    assert any("not costed" in w for w in r.warnings)
    assert "no network costed" in (r.headlines["cost_per_connection"].note or "")
    assert r.capex["by_group"]["network"].value == 0.0


def test_the_esmap_2019_split_keeps_amda_2024s_total() -> None:
    """The single factor stays the default; the named sensitivity splits the same AMDA 2024 total on
    the typical site as ESMAP 2019 does (AMDA 2024, s5.2, p. 45: staff 76%, fuel 4.3%, other 20%),
    staff to the other lines 76 to 20, fuel staying block 6's. Its two factors are solved here and
    pinned."""
    raw = run_costs(
        _typical_site(
            asset_ageing=NO_AGEING, **_off({"assumptions": {"block8.opex_calibration": 1.0}})
        )
    )
    y5 = {o.line: o.by_year[4] for o in raw.opex_lines}
    staff = sum(v for k, v in y5.items() if k in ROLES)
    other = sum(v for k, v in y5.items() if k not in (*ROLES, "fuel", "collection_fees"))
    rest = TYPICAL_OPEX_USD_CONNECTION_YEAR * TYPICAL_CONNECTIONS - y5["fuel"]
    share = ESMAP_2019_SPLIT["staff"] / (ESMAP_2019_SPLIT["staff"] + ESMAP_2019_SPLIT["other"])
    assert abs(OPEX_STAFF_ESMAP_2019 - rest * share / staff) < 5e-4
    assert abs(OPEX_OTHER_ESMAP_2019 - rest * (1 - share) / other) < 5e-4
    edits = dict(SENSITIVITIES["opex_split_esmap_2019"]["edits"])
    assert edits == {"block8.opex_split": "esmap_2019"}
    single = run_costs(_typical_site(asset_ageing=NO_AGEING, **_off({})))
    esmap = run_costs(_typical_site(asset_ageing=NO_AGEING, **_off({"assumptions": edits})))
    # Staff are unscaled under either split; the sensitivity moves the other lines only
    for r in (single, esmap):
        assert r.opex_split["year5_usd"]["staff"] == pytest.approx(staff, abs=0.05)
    a = esmap.opex_split
    assert a["split"] == "esmap_2019" and single.opex_split["split"] == "single"
    assert a["factors"] == {"staff": 1.0, "other": OPEX_OTHER_ESMAP_2019}
    assert single.opex_split["factors"] == {"staff": 1.0, "other": OPEX_CALIBRATION}
    parts = a["year5_usd"]
    assert parts["other"] == pytest.approx(OPEX_OTHER_ESMAP_2019 * other, abs=0.05)
    assert parts["fuel"] == single.opex_split["year5_usd"]["fuel"] == y5["fuel"]
    tech = next(o for o in esmap.opex_lines if o.line == "staff_technician")
    assert "unscaled" in tech.basis and "times 0." not in tech.basis
    om = next(o for o in esmap.opex_lines if o.line == "om_network")
    assert "split as ESMAP 2019" in om.basis and "times 0.0699" in om.basis
    assert "Minigrids Report 2024, section 5.2, p. 45" in a["esmap_2019_source"]
    odd = run_costs(
        _typical_site(asset_ageing=NO_AGEING, assumptions={"block8.opex_split": "halves"})
    )
    assert odd.opex_split["split"] == "single" and any("opex split" in w for w in odd.warnings)


def test_block9_swaps_staffing_as_block8_costs_it() -> None:
    """The operating models block 9 compares swap the staff block 8 costs, calibrated
    and scaled to the site (the calibration's merge left block 9 on the raw table): the
    shared helper gives block 8's own staff lines for its model, under either split."""
    for split in ("single", "esmap_2019"):
        edits = {"block8.opex_split": split}
        r = run_costs(
            _typical_site(
                asset_ageing=NO_AGEING, connections_by_year=[150.0] * 20, assumptions=edits
            )
        )
        mine = sum(o.by_year[0] for o in r.opex_lines if o.line in ROLES)
        p = values(resolve(PARAMS, edits, "block8"))
        cat = parse_catalogue(COST_CATALOGUE.package_text())
        helper = staff_costs(p, cat, "private_local", [150.0] * 20)
        assert sum(float(v[0]) for v in helper.values()) == pytest.approx(mine, abs=0.05)
        raw = staff_costs(
            {**p, "opex_calibration": 1.0, "opex_split": "single"}, cat, "public", [150.0]
        )
        public = staff_costs(p, cat, "public", [150.0])
        # The staff are unscaled, whatever the calibration or the split
        assert sum(float(v[0]) for v in public.values()) == pytest.approx(
            sum(float(v[0]) for v in raw.values()), rel=1e-6
        )
