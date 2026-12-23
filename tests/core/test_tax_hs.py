"""Each catalogue line's HS code is a placeholder (D) table; a country's own rows by HS code are
empty until the GOGLA tracker's are compiled and checked. A line whose code has a row pays
that row's rates, every other line the country's flat ones, so with no rows block 8 is
the default's bytes and no run's key moves."""

from __future__ import annotations

import csv
import dataclasses
import json
from pathlib import Path

import pytest

from gisele.core.block8.costing import SOLAR_LINES, CostInputs, LineTax, Taxes, run_costs
from gisele.data import adapters, tax_hs
from tests.core.test_block8 import _inputs as _block8_inputs
from tests.core.test_block8 import _line, _v

TABLES = Path(adapters.__file__).parent / "tables"
COUNTRIES = ("MOZ", "UGA", "KEN", "RWA", "TZA", "NGA")
# These tests are about tax by HS code, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}


def _inputs(**kw: object) -> CostInputs:
    return _block8_inputs(asset_ageing=NO_AGEING, **kw)


def _taxes(**by_line: LineTax) -> Taxes:
    return Taxes(vat=_v(0.10), duty=_v(0.05), solar_exemption=_v(False), by_line=by_line)


def _dump(r: object) -> str:
    return json.dumps(r.model_dump(mode="json"), sort_keys=True)  # type: ignore[attr-defined]


def test_no_country_has_rows_yet_so_no_key_moves() -> None:
    for iso3 in COUNTRIES:
        assert tax_hs.line_taxes(iso3) == {}, iso3
        assert tax_hs.digest_rows(iso3) == [], iso3


def test_every_hs_code_is_a_placeholder_on_a_v9_line_and_the_solar_lines_have_one() -> None:
    cat = {r["id"]: r for r in csv.DictReader((TABLES / "cost_catalogue_v9.csv").open())}
    hs = tax_hs.hs_of()
    for line, row in hs.items():
        assert line in cat, line
        assert cat[line]["bought"] == "imported", line
        assert len(row["hs_code"]) == 6 and row["hs_code"].isdigit(), line
        assert row["note"].startswith("placeholder (D)"), line
    assert set(hs) >= SOLAR_LINES
    assert hs["pv_module"]["hs_code"] == "854143"
    assert hs["battery_lfp"]["hs_code"] == "850760"


def test_a_countrys_rows_reach_its_lines_by_hs_code() -> None:
    rows = [
        {"iso3": "KEN", "hs_code": "854143", "import_duty_rate": "0", "vat_rate": "",
         "exempt": "false", "note": "test row"},
        {"iso3": "KEN", "hs_code": "850760", "import_duty_rate": "", "vat_rate": "",
         "exempt": "true", "note": "test row"},
        {"iso3": "UGA", "hs_code": "854143", "import_duty_rate": "0.25", "vat_rate": "0.18",
         "exempt": "", "note": "other country"},
    ]  # fmt: skip
    got = tax_hs.line_taxes("ken", tax_rows=rows)
    assert set(got) == {"pv_module", "battery_lfp"}
    assert got["pv_module"]["duty"] == 0.0 and got["pv_module"]["vat"] is None
    assert got["battery_lfp"]["exempt"] is True
    assert "HS 854143" in got["pv_module"]["basis"]
    assert tax_hs.line_taxes("MOZ", tax_rows=rows) == {}


def test_no_rows_is_mains_bytes_and_the_record_stays_out() -> None:
    plain = run_costs(_inputs())
    empty = run_costs(_inputs(taxes=_taxes()))
    assert _dump(plain) == _dump(empty)
    assert "line_taxes" not in plain.model_dump(mode="json")


def test_a_row_at_the_flat_rates_changes_no_tax() -> None:
    plain = run_costs(_inputs())
    same = run_costs(_inputs(taxes=_taxes(pv_module=LineTax("854143", None, None, False, "t"))))
    for line in ("import_duty", "vat"):
        assert _line(same, line) == pytest.approx(_line(plain, line), abs=0.011)
    assert same.model_dump(mode="json")["line_taxes"][0]["line"] == "pv_module"


def test_a_zero_duty_row_takes_the_lines_duty_off_and_its_vat_on_the_duty() -> None:
    plain = run_costs(_inputs())
    free = run_costs(_inputs(taxes=_taxes(pv_module=LineTax("854143", 0.0, None, False, "t"))))
    # the modules (USD 2,000, imported) paid 5% duty, and 10% VAT on it
    assert _line(plain, "import_duty") - _line(free, "import_duty") == pytest.approx(100.0)
    assert _line(plain, "vat") - _line(free, "vat") == pytest.approx(10.0, abs=0.011)


def test_an_exempt_row_takes_both_off_its_line_alone() -> None:
    plain = run_costs(_inputs())
    ex = run_costs(_inputs(taxes=_taxes(battery_lfp=LineTax("850760", None, None, True, "t"))))
    assert _line(plain, "import_duty") - _line(ex, "import_duty") == pytest.approx(200.0)
    assert _line(plain, "vat") - _line(ex, "vat") == pytest.approx(420.0, abs=0.011)
    for x in plain.capex_lines:
        if x.group not in ("taxes", "soft"):
            assert _line(ex, x.line) == x.amount_usd.value
    # the battery's replacements are untaxed too
    rep = sum(r.amount_usd for r in plain.replacements)
    rep_ex = sum(r.amount_usd for r in ex.replacements)
    assert rep_ex < rep


def test_the_solar_exemption_still_covers_pv_batteries_and_inverters_whatever_the_rows() -> None:
    rows = {"pv_module": LineTax("854143", 0.30, 0.20, False, "t")}
    on = dataclasses.replace(_taxes(**rows), solar_exemption=_v(True))
    off = dataclasses.replace(_taxes(), solar_exemption=_v(True))
    a, b = run_costs(_inputs(taxes=on)), run_costs(_inputs(taxes=off))
    for line in ("import_duty", "vat"):
        assert _line(a, line) == pytest.approx(_line(b, line), abs=0.011)


def test_the_public_project_switch_removes_the_rows_with_the_rest() -> None:
    rows = {"pv_module": LineTax("854143", 0.30, 0.20, False, "t")}
    r = run_costs(_inputs(taxes=_taxes(**rows), assumptions={"block8.tax_exempt": True}))
    assert _line(r, "import_duty") == 0.0 and _line(r, "vat") == 0.0
    assert "line_taxes" not in r.model_dump(mode="json")


def test_a_country_with_rows_enters_the_key_and_one_without_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [{"iso3": "KEN", "hs_code": "854143", "import_duty_rate": "0", "vat_rate": "",
             "exempt": "", "note": "t"}]  # fmt: skip
    real = tax_hs._rows
    monkeypatch.setattr(tax_hs, "_rows", lambda t: rows if t is tax_hs.TAX_HS else real(t))
    assert [r[0] for r in tax_hs.digest_rows("KEN")] == ["hs-codes", "tax-hs"]
    assert tax_hs.digest_rows("MOZ") == []
