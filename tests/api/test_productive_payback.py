"""The stored cases' discounted payback, read from block 9's lens rate, offline on synthetic
payloads. Synthetic numbers, not parameters."""

from __future__ import annotations

from typing import Any

import pytest

from gisele.api import productive_cases as pc
from gisele.api import report as rp
from gisele.core.block4.v2.business import BusinessCase, Parts


def _case(kind: str = "venture", life: float | None = 2.0, **parts: Any) -> dict[str, Any]:
    base = {"kwh_year": 0.0, "revenue_usd": 60.0, "capex_usd": 100.0}
    p = Parts(kind=kind, **{**base, **parts}) if kind == "venture" else Parts(kind=kind)
    return BusinessCase(
        activity_id="m", name="M", model="processing", parts=p, lifetime_years=life
    ).model_dump(mode="json")


B9 = {"metrics": {"headline": {"lens_rate": 0.10}}, "cost_of_capital": {"lens": "planner"}}


def test_t12_through_the_reader() -> None:
    assert pc.lens_rate(B9) == (0.10, "planner")
    dp = pc.discounted(_case(), 0.2, 0.10, "planner")
    assert dp is not None and dp["status"] == "pays back" and dp["year"] == 2
    assert dp["balances"] == pytest.approx([-45.4545, 4.1322], abs=1e-4)
    assert "the run's planner rate" in dp["label"]
    assert "not the business owner's own cost of capital" in dp["label"]
    # the margin is the case's at the tariff: 40 a year of electricity leaves 20, no crossing
    dp = pc.discounted(_case(kwh_year=200.0), 0.2, 0.10, "planner")
    assert dp is not None and dp["status"] == "does not pay back within catalogue life"


def test_t12_a_missing_rate_or_life_is_not_computable() -> None:
    assert pc.lens_rate(None) == (None, None)
    dp = pc.discounted(_case(), 0.2, None, None)
    assert dp is not None and dp["status"] == "not computable" and dp["missing"] == ["rate"]
    dp = pc.discounted(_case(life=None), 0.2, 0.1, "investor")
    assert dp is not None and dp["missing"] == ["lifetime_years"]


def test_only_a_venture_gets_one() -> None:
    for kind in ("service", "dryer", "anchor", "public"):
        assert pc.discounted(_case(kind), 0.2, 0.1, "planner") is None


def test_the_document_carries_the_rate_and_the_simple_payback_stays() -> None:
    shown = pc.document({"cases": [_case()]}, B9, None, None)
    (c,) = shown["business_cases"]
    assert shown["lens_rate"] == 0.10
    assert c["payback_months"] == pytest.approx(20.0)  # 12 K / M, the headline
    assert c["discounted_payback"]["year"] == 2


def test_the_report_words() -> None:
    c = {"discounted_payback": {"status": "pays back", "year": 2}}
    assert rp.discounted_words(c) == "year 2"
    c = {"discounted_payback": {"status": "not computable", "missing": ["rate"]}}
    assert rp.discounted_words(c) == "not computable (rate missing)"
    c = {
        "discounted_payback": {
            "status": "does not pay back within catalogue life",
            "horizon_years": 2,
            "remaining_usd": 30.58,
        }
    }
    assert rp.discounted_words(c).startswith("not within its 2-year life")
    assert rp.discounted_words({}) == "n/a"


def test_on_a_run_the_ventures_carry_it_at_the_lenss_rate(tmp_path_factory: Any) -> None:
    """The synthetic site's run: every venture's discounted payback is at its lens's rate as
    block 9 stored it, and the report prints the column and the label."""
    import shapely
    from fastapi.testclient import TestClient

    from gisele.api.app import create_app
    from gisele.data.adapters import MEMO
    from tests.fixtures import synthetic
    from tests.fixtures.runs import wait_finished

    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("payback_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("payback_home"))
    )
    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(site), "name": "p"})
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    for lens in ("planner", "investor"):
        body = client.get(f"/api/runs/{rid}/productive_cases?lens={lens}").json()
        rate = body["lens_rate"]
        assert rate is not None and 0 < rate < 1, lens
        ventures = [
            c for c in body["business_cases"] if (c["parts"] or {}).get("kind") == "venture"
        ]
        assert ventures
        for c in ventures:
            dp = c["discounted_payback"]
            assert dp["status"] != "not computable" or "lifetime_years" in dp["missing"]
            if dp["status"] != "not computable":
                assert dp["rate"] == rate and f"the run's {lens} rate" in dp["label"]
        for c in body["business_cases"]:
            if (c["parts"] or {}).get("kind") != "venture":
                assert c["discounted_payback"] is None
    page = client.get(f"/api/runs/{rid}/report.html").text
    assert "discounted payback" in page and "not the business owner" in page
