"""Known answers T2, T3, T4, T13 and T14's reader half, offline, on synthetic payloads: no block
runs.

The fixtures' numbers are synthetic, not parameters."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.api import productive_cases as pc
from gisele.core.block4.v2.business import BusinessCase, Line, Parts, priced


def _venture(**kw: Any) -> dict[str, Any]:
    parts = Parts(
        kind="venture",
        kwh_year=200.0,
        revenue_usd=300.0,
        labour_usd=30.0,
        maintenance_usd=10.0,
        capex_usd=100.0,
    )
    case = BusinessCase(activity_id="mill", name="Mill", model="processing", parts=parts, **kw)
    return case.model_dump(mode="json")


def _payload(rows: list[dict[str, Any]], cases: list[dict[str, Any]] | None = None) -> dict:
    return {"cases": cases or [], "kwh_by_activity": {"1": rows}}


def _row(key: str, kwh: float, units: int | None = 1) -> dict[str, Any]:
    return {
        "id": f"found:{key}",
        "key": key,
        "name": key,
        "kind": "found",
        "units": units,
        "kwh": kwh,
    }


def _load(by_year: dict[int, float]) -> bytes:
    """A block 4 load table whose productive kWh in each year is `by_year`'s, spread evenly."""
    years, kw = [], []
    for y, kwh in by_year.items():
        years += [y] * 8760
        kw += [kwh / 8760.0] * 8760
    t = pa.table({"year": years, "productive_kw": kw, "residential_public_kw": [0.0] * len(kw)})
    buf = io.BytesIO()
    pq.write_table(t, buf)
    return buf.getvalue()


def test_t2_a_pure_repricing_moves_only_the_electricity_and_runs_no_block() -> None:
    """T2: E 200, receipts 300, labour 30, maintenance 10, K 100. At 0.10 electricity 20 and
    margin 240; at 0.25 electricity 50 and margin 210; quantity and capital unchanged."""
    case = _venture()
    a = priced(case, 0.10)
    b = priced(case, 0.25)
    assert (a.electricity_usd, a.margin_usd) == (20.0, 240.0)
    assert (b.electricity_usd, b.margin_usd) == (50.0, 210.0)
    assert b.margin_usd - a.margin_usd == pytest.approx(-30.0)
    assert a.parts == b.parts and a.capex_usd == b.capex_usd == 100.0
    # the headline stays simple payback, 12 K / M months
    assert a.payback_months == pytest.approx(round(12 * 100 / 240, 2))


def test_t3_bills_reconcile_with_a_collected_amount_and_an_unallocated_row() -> None:
    """T3: two activity demands 100 and 50, kept 0.75, served 0.8: billed 60 + 30 = 90 kWh.
    At 0.20 the gross bills are 12 + 6 = 18; collection 0.9 gives 16.2 collected, not 18."""
    payload = _payload([_row("a", 100.0), _row("b", 50.0)])
    b = pc.bills(payload, 1, 0.20, kept=0.75, served=0.8, collection=0.9)
    assert [r["kwh"] for r in b["rows"]] == pytest.approx([60.0, 30.0])
    assert b["kwh"] == pytest.approx(90.0)
    assert b["usd_year"] == pytest.approx(18.0)  # gross, as before
    assert b["gross_usd_year"] == pytest.approx(18.0)
    assert b["collected_usd_year"] == pytest.approx(16.2)
    assert [r["collected_usd_year"] for r in b["rows"]] == pytest.approx([10.8, 5.4])
    assert b["collection"] == 0.9
    assert not any(r["kind"] == "unallocated" for r in b["rows"])

    # an unmapped productive unit: block 4's load holds 30 kWh no activity carries
    b = pc.bills(payload, 1, 0.20, kept=0.75, served=0.8, collection=0.9, load_kwh=180.0)
    un = [r for r in b["rows"] if r["kind"] == "unallocated"]
    assert len(un) == 1 and un[0]["name"] == pc.UNALLOCATED_NAME
    assert un[0]["kwh"] == pytest.approx(30.0 * 0.6)
    assert b["kwh"] == pytest.approx(180.0 * 0.6)  # block 9's productive kWh, all of it
    assert b["billed_kwh"] == pytest.approx(180.0 * 0.6)
    assert b["gross_usd_year"] == pytest.approx(180.0 * 0.6 * 0.20)
    assert b["collected_usd_year"] == pytest.approx(180.0 * 0.6 * 0.20 * 0.9)


def test_t3_rows_that_hold_more_than_the_load_are_flagged_not_hidden() -> None:
    payload = _payload([_row("a", 100.0)])
    b = pc.bills(payload, 1, 0.20, load_kwh=80.0)
    assert not any(r["kind"] == "unallocated" for r in b["rows"])
    assert b["unallocated_kwh"] == pytest.approx(-20.0)
    assert b["mismatch"] is True


def test_t3_a_residual_below_the_display_threshold_stays_in_the_totals() -> None:
    """No row for 0.4 kWh, but the totals are block 9's 100.4 kWh and USD 20.08, and the status says
    the residual is within the display threshold."""
    b = pc.bills(_payload([_row("a", 100.0)]), 1, 0.20, collection=0.9, load_kwh=100.4)
    assert not any(r["kind"] == "unallocated" for r in b["rows"])
    assert b["kwh"] == pytest.approx(100.4) and b["billed_kwh"] == pytest.approx(100.4)
    assert b["gross_usd_year"] == pytest.approx(20.08)
    assert b["collected_usd_year"] == pytest.approx(20.08 * 0.9)
    assert b["residual_kwh"] == pytest.approx(0.4)
    assert b["reconciliation"] == "reconciled within the display threshold"
    assert b["mismatch"] is False
    exact = pc.bills(_payload([_row("a", 100.0)]), 1, 0.20, load_kwh=100.0)
    assert exact["residual_kwh"] == 0.0 and exact["kwh"] == 100.0
    assert pc.bills(_payload([_row("a", 100.0)]), 1, 0.20)["reconciliation"] == "not checked"


def test_t3_without_a_collection_rate_nothing_is_called_collected() -> None:
    b = pc.bills(_payload([_row("a", 100.0)]), 1, 0.20)
    assert b["collection"] is None and b["collected_usd_year"] is None
    assert b["rows"][0]["collected_usd_year"] is None
    assert b["mismatch"] is False and b["billed_kwh"] is None


def test_t3_document_reads_block9s_payment_rate_and_block4s_load() -> None:
    """The document's bills carry block 9's payment rate (productive bills are collected at
    the household rate, `block9.model`) and the unallocated row from block 4's load."""
    payload = _payload([_row("a", 100.0), _row("b", 50.0)])
    payload["kwh_by_activity"] = {"5": payload["kwh_by_activity"]["1"]}
    b9 = {"offer": {"tariff_productive_usd_kwh": 0.20, "payment_rate_households": 0.9}}
    b6 = {"design_year": 5, "shares": {"unserved": 0.2}}
    cap = {"status": "computed", "kept_share": {"productive_load": 0.75}}
    shown = pc.document(payload, b9, b6, cap, load=_load({5: 180.0}))
    b = shown["bills"]
    assert b["year"] == 5 and b["collection"] == 0.9
    assert b["kwh"] == pytest.approx(108.0, rel=1e-6)
    assert b["unallocated_kwh"] == pytest.approx(18.0, rel=1e-5)
    # without the load, the reader claims no reconciliation it could not make
    b = pc.document(payload, b9, b6, cap)["bills"]
    assert b["billed_kwh"] is None and b["kwh"] == pytest.approx(90.0)


def test_t4_a_fixed_charge_is_billed_per_account_and_the_flat_reader_says_so() -> None:
    """T4: two accounts of 10 and 20 kWh at an energy rate of 1 and a fixed charge of 5 each
    pay 15 + 25 = 40, not the 35 of billing the aggregate as one account."""
    assert pc.account_bills([10.0, 20.0], 1.0, 5.0) == pytest.approx(40.0)
    assert pc.account_bills([30.0], 1.0, 5.0) == pytest.approx(35.0)
    assert pc.account_bills([], 1.0, 5.0) == 0.0
    # the bills table prices energy at a flat rate and says that is all it prices
    b = pc.bills(_payload([_row("a", 100.0)]), 1, 0.20)
    assert b["basis"] == "flat"
    assert "flat" in b["basis_note"] and "fixed" in b["basis_note"]


def test_t13_cases_without_a_sales_ledger_never_get_a_margin_or_a_payback() -> None:
    """T13: a service, the dryer, an anchor and a public case carry no margin or payback."""
    kinds = {
        "service": Parts(kind="service", month_kwh=10.0, fuel_usd_month=20.0),
        "dryer": Parts(kind="dryer", kwh_year=120.0),
        "anchor": Parts(kind="anchor", kwh_year=1000.0),
        "public": Parts(kind="public", kwh_year=500.0),
    }
    cases = [
        BusinessCase(
            activity_id=k, name=k, model=k, parts=p, margin_usd=99.0, payback_months=3.0
        ).model_dump(mode="json")
        for k, p in kinds.items()
    ]
    out = pc.cases_at({"cases": cases}, 0.30)
    for c in out:
        assert c["margin_usd"] is None and c["payback_months"] is None, c["activity_id"]
        assert c["payback_at_tariffs"] == {}
        cap = c["capability"]
        assert cap["status"] == "no sales ledger" and cap["margin"] is False


def test_t13_a_d_input_shows_as_a_d_dependent_case_and_a_missing_one_as_not_computable() -> None:
    d = _venture(
        inputs=[
            Line(name="fee", value=5.0, unit="USD/t", source="x", quality="VERIFIED"),
            Line(name="labour", value=0.3, source="engine default", quality="ASSUMPTION"),
        ]
    )
    (c,) = pc.cases_at({"cases": [d]}, 0.10)
    assert c["margin_usd"] == 240.0
    assert c["capability"] == {
        "status": "full",
        "margin": True,
        "missing": [],
        "placeholders": ["labour"],
    }
    # a venture whose revenue is not known: named, not computed, never a guessed zero
    bad = _venture()
    bad["parts"]["revenue_usd"] = None
    bad["margin_usd"] = None
    (c,) = pc.cases_at({"cases": [bad]}, 0.10)
    assert c["capability"]["status"] == "not computable"
    assert c["capability"]["missing"] == ["revenue_usd"]
    assert c["margin_usd"] is None and c["payback_months"] is None
    # a case the run did not compute keeps its words and says why
    nc = BusinessCase(activity_id="x", name="x", model="m", status="not_computed").model_dump(
        mode="json"
    )
    (c,) = pc.cases_at({"cases": [nc]}, 0.10)
    assert c["capability"]["status"] == "not computable"
    assert c["capability"]["missing"] == ["parts"]


def test_t13_a_legacy_case_without_parts_shows_none_of_its_old_figures() -> None:
    old = BusinessCase(
        activity_id="x",
        name="x",
        model="m",
        margin_usd=120.0,
        payback_months=10.0,
        payback_at_tariffs={"amda": 9.0},
        beyond_life=False,
    ).model_dump(mode="json")
    (c,) = pc.cases_at({"cases": [old]}, 0.10)
    assert c["capability"]["status"] == "not computable"
    assert c["margin_usd"] is None and c["payback_months"] is None
    assert c["payback_at_tariffs"] == {} and c["beyond_life"] is None


def test_t14_an_old_payload_is_read_as_it_is_and_nothing_is_made_up() -> None:
    """T14's reader half: a payload without the kWh by activity gives no rows and no year, a
    case without parts is not priced, and no file means no stored cases at all."""
    assert pc.stored(None) is None and pc.stored(b"") is None
    b = pc.bills({"cases": []}, 5, 0.2, collection=0.9, load_kwh=100.0)
    assert b["rows"] == [] and b["year"] is None and b["kwh"] == 0.0
    shown = pc.document({"cases": []}, None, None, None)
    assert shown["business_cases"] == [] and shown["bills"]["rows"] == []


# keys that would identify a household, its owner link, its budget or where it is
HOUSEHOLD_KEYS = {
    "household_id",
    "household",
    "owner",
    "owner_id",
    "building_id",
    "budget",
    "budget_usd_month",
    "wtp",
    "lat",
    "lon",
    "x",
    "y",
    "geometry",
}


def keys_of(o: Any) -> set[str]:
    if isinstance(o, dict):
        return set(o) | {k for v in o.values() for k in keys_of(v)}
    if isinstance(o, list):
        return {k for v in o for k in keys_of(v)}
    return set()


def test_t14_what_the_reader_shares_names_no_household() -> None:
    payload = _payload([_row("a", 100.0), _row("b", 50.0)], [_venture()])
    shown = pc.document(payload, None, None, None, load=_load({1: 200.0}))
    assert not keys_of(json.loads(json.dumps(shown))) & HOUSEHOLD_KEYS


def test_t13_the_report_names_what_a_case_misses() -> None:
    from gisele.api import report as rp

    c = {
        "payback_months": None,
        "capability": {"status": "not computable", "missing": ["revenue_usd"]},
    }
    assert rp.payback_words(c) == "not computable (revenue missing)"
    assert rp.payback_words({"payback_months": None}) == "does not pay back"
