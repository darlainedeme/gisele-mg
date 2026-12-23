"""Known answers on synthetic fixtures (not parameters), and one run on the synthetic site."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import productive_cases as pc
from gisele.api import productive_wiring as pw
from gisele.core.block4.appliance_finance import DECAY, SWITCH, UPLIFT, decay
from gisele.core.block4.finance_cash import instalments
from gisele.core.block4.v2.business import BusinessCase, Parts

# ------------------------------------------------------------------ T7, the finance scope


def test_t7_financed_users_only_with_the_shipped_decay() -> None:
    """Financed 100, unfinanced 40, central uplift 0.35: 175 in year 1, 157.5 in year 2,
    148.75 from year 3; with no matching user, 140 every year."""
    u = UPLIFT["central"]
    assert u == 0.35 and DECAY == {"1": 1.0, "2": 0.5, "3+": 0.25}
    totals = [100.0 * (1 + u * decay(y)) + 40.0 for y in (1, 2, 3, 4)]
    assert totals == pytest.approx([175.0, 157.5, 148.75, 148.75])
    assert [0.0 * (1 + u * decay(y)) + 140.0 for y in (1, 2, 3)] == [140.0] * 3


# ------------------------------------------------------------------ T8, the case and the load


def _venture(act: str = "mill") -> dict[str, Any]:
    parts = Parts(
        kind="venture",
        kwh_year=100.0,
        revenue_usd=300.0,
        labour_usd=30.0,
        maintenance_usd=10.0,
        capex_usd=100.0,
    )
    return BusinessCase(activity_id=act, name=act, model="processing", parts=parts).model_dump(
        mode="json"
    )


def _payload() -> bytes:
    rows = [
        {
            "id": "candidate:mill",
            "key": "mill",
            "name": "Mill",
            "kind": "candidate",
            "units": 1,
            "kwh": 100.0,
        },
        {
            "id": "found:shop",
            "key": "shop",
            "name": "Shop",
            "kind": "found",
            "units": 2,
            "kwh": 40.0,
        },
    ]
    payload = {
        "cases": [
            {**_venture("mill"), "in_run": {"found": 0, "candidate": 1}},
            {**_venture("shop"), "in_run": {"found": 2, "candidate": 0}},
        ],
        "kwh_by_activity": {"1": rows, "3": rows},
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def test_t8_a_financed_case_is_marked_and_its_bill_and_margin_withheld() -> None:
    """Demand moves 100 to 135 while the case's electricity is 100: the case says it is the
    pre-finance case, its electricity, margin, payback and bill are withheld, never shown as
    the financed user's, and no extra sales are inferred from the extra kWh."""
    extra = {"1": {"candidate:mill": 35.0}, "3": {"candidate:mill": 8.75}}
    out = json.loads(pw.with_finance(_payload(), extra, {"mill"}, "paygo", 0.35))
    mill = next(c for c in out["cases"] if c["activity_id"] == "mill")
    shop = next(c for c in out["cases"] if c["activity_id"] == "shop")
    assert mill["finance"]["status"] == "pre-finance case"
    assert mill["finance"]["uplift"] == 0.35 and mill["finance"]["model"] == "paygo"
    assert "finance" not in shop
    # the parts are untouched: no extra sales from extra kWh alone
    assert mill["parts"] == _venture("mill")["parts"]
    (m, s) = pc.cases_at(out, 0.20)
    for f in ("electricity_usd", "opex_usd", "margin_usd", "payback_months", "bill_usd_month"):
        assert m[f] is None, f
    assert m["payback_at_tariffs"] == {} and m["finance"]["status"] == "pre-finance case"
    assert m["parts"]["revenue_usd"] == 300.0  # revenue as built, never scaled with the kWh
    assert s["margin_usd"] == 240.0  # an unfinanced case keeps its figures


def test_t8_the_bills_carry_the_financed_kwh_and_reconcile() -> None:
    """The kWh by activity gain each financed row's own extra, so the bills add up to the
    load block 9 bills: 135 + 40 in year 1, no unallocated row."""
    extra = {"1": {"candidate:mill": 35.0}, "3": {"candidate:mill": 8.75}}
    out = json.loads(pw.with_finance(_payload(), extra, {"mill"}, "paygo", 0.35))
    rows = {r["id"]: r["kwh"] for r in out["kwh_by_activity"]["1"]}
    assert rows == pytest.approx({"candidate:mill": 135.0, "found:shop": 40.0})
    b = pc.bills(out, 1, 0.20, load_kwh=175.0)
    assert b["reconciliation"] == "reconciled within the display threshold"
    assert b["residual_kwh"] == pytest.approx(0.0)
    assert out["finance"] == {
        "model": "paygo",
        "uplift": 0.35,
        "decay": DECAY,
        "financed_activities": ["mill"],
        "source": pw.FINANCE_SOURCE,
        "tag": "D",
    }


def test_t8_the_report_says_why_a_case_is_withheld() -> None:
    from gisele.api import report as rp

    c = {"payback_months": None, "finance": {"status": "pre-finance case"}}
    assert rp.payback_words(c) == "withheld: the case is its pre-finance use"


# ------------------------------------------------------------------ T9, the finance cash


def test_t9_four_equal_payments_at_zero_interest() -> None:
    """K 100, deposit 0.20, j 0, n 4: principal 80 and four payments of 20. The deposit,
    principal and payments are each counted once: deposit plus payments is K at j = 0."""
    s = instalments(100.0, 0.20, 0.0, 4)
    assert s.deposit == 20.0 and s.principal == 80.0
    assert s.payments == pytest.approx((20.0, 20.0, 20.0, 20.0))
    assert s.deposit + sum(s.payments) == pytest.approx(100.0)
    assert s.interest == pytest.approx(0.0)


def test_t9_an_amortising_loan_and_its_refusals() -> None:
    """A = L j / (1 - (1 + j)^-n): L 80, j 0.10, n 4 gives about 25.24 a period."""
    s = instalments(100.0, 0.20, 0.10, 4)
    assert s.payments[0] == pytest.approx(80 * 0.1 / (1 - 1.1**-4))
    assert s.interest == pytest.approx(sum(s.payments) - 80.0)
    for bad in ((100.0, 1.2, 0.0, 4), (100.0, 0.2, -1.5, 4), (100.0, 0.2, 0.0, 0)):
        with pytest.raises(ValueError, match=r"must|least"):
            instalments(*bad)


# ------------------------------------------------------------------ the run


def test_on_a_run_finance_on_marks_the_financed_cases_and_the_bills_reconcile(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The synthetic site, blocks 1 to 4, finance paygo with a pinned mill: each financed
    activity's case is the pre-finance case, every other case is as built, and the stored kWh
    by activity add up to block 4's load every year. Off, the cases file has no finance."""
    from gisele.api.app import create_app
    from gisele.api.productive_wiring import CASES_FILE
    from gisele.core import graph
    from gisele.data.adapters import MEMO
    from tests.api.test_appliance_finance import FIXED, read
    from tests.fixtures import synthetic
    from tests.fixtures.golden import new_site, run

    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("coh_data"))
    client = TestClient(
        create_app(
            profile="test",
            ctx=ctx,
            home=tmp_path_factory.mktemp("coh_home"),
            skip=tuple(
                n.id for n in graph.nodes() if n.id not in {"block1", "block2", "block3", "block4"}
            ),
        )
    )
    site = new_site(client)
    params = {
        **FIXED,
        "bundles": ["central"],
        "pins": [{"kind": "milling", "kwh_day": 12, "source": "synthetic field visit"}],
    }
    off = run(client, site, params)
    on = run(client, site, {**params, "assumptions": {SWITCH: "paygo"}})
    off_cases = json.loads(read(client, off, "block4", CASES_FILE))
    assert "finance" not in off_cases
    assert not any("finance" in c for c in off_cases["cases"])
    payload = json.loads(read(client, on, "block4", CASES_FILE))
    marked = {c["activity_id"] for c in payload["cases"] if c.get("finance")}
    assert marked and marked == set(payload["finance"]["financed_activities"])
    t = pq.read_table(io.BytesIO(read(client, on, "block4", "load_8760.parquet")))
    years = t.column("year").to_numpy()
    kw = t.column("productive_kw").to_numpy()
    for y, rows in payload["kwh_by_activity"].items():
        want = float(kw[years == int(y)].sum())
        assert sum(r["kwh"] for r in rows) == pytest.approx(want, rel=1e-5, abs=1e-3), y


def test_a_finance_on_key_moves_and_the_off_key_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from gisele.api import graph_inputs as gi

    monkeypatch.setattr(pw, "v2_digest", lambda ctx, aoi: "digest")

    def key(mode: str, finance: str | None) -> object:
        assumptions = {} if finance is None else {SWITCH: finance}
        s = SimpleNamespace(
            params=SimpleNamespace(productive_v2=mode, assumptions=assumptions),
            data=SimpleNamespace(ctx=None),
            aoi=None,
        )
        return gi._productive_v2(s)

    assert key("off", None) == "off"
    assert key("on", None) == ["on", "digest"]
    assert key("on", "paygo") == ["on", "digest", pw.FINANCE_CASES_VERSION]
    assert key("off", "mfi") == ["off", "digest", pw.FINANCE_CASES_VERSION]


def test_a_pre_finance_case_has_no_discounted_payback() -> None:
    """The discounted payback obeys the same guard as the simple one."""
    extra = {"1": {"candidate:mill": 35.0}}
    out = json.loads(pw.with_finance(_payload(), extra, {"mill"}, "paygo", 0.35))
    m, s = pc.cases_at(out, 0.20, 0.10, "planner")
    assert m["discounted_payback"] is None
    assert s["discounted_payback"] is not None and s["discounted_payback"]["status"]
