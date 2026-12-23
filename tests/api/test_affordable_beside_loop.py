"""The affordable tariff's full-year pass runs beside the loop's passes (find the slow step of the
loop and fix it). It needs nothing from the loop, so it starts before the first pass on a thread of
its own, and the loop's result is the one it gave in a row. Blocks 3 to 9 are replaced by a pass
whose cost-reflective tariff is a line in the tariff, so only the loop's own code runs."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import affordability as aff
from gisele.api import runner
from gisele.core.block9 import model as b9model
from gisele.core.block9 import rate_scenarios

T_OFFER, T_AFFORDABLE = 0.14, 0.30
CURVE = {"x": [0.1, 0.5, 1.0, 1.5], "share": [{"p50": s} for s in (0.6, 0.5, 0.4, 0.3)]}


def _state() -> Any:
    params = SimpleNamespace(mode="cost_reflective", for_block=lambda block: {})
    # every step the loop waits for has a result (the loop checks before its first pass)
    results = {step: object() for step in aff.LOOP_AFTER}
    return SimpleNamespace(params=params, card=SimpleNamespace(site_id="s"), results=results)


def _outputs(t_affordable: float) -> dict[str, dict[str, Any]]:
    return {
        "block9": {
            "status": "computed",
            "tariffs": {"affordable": {"tariff_usd_kwh": t_affordable, "target_share": 0.5}},
        },
        "block3": {"bundles": {"central": {"affordability_tariff": CURVE}}},
    }


def _point(state: Any, b9: dict[str, Any], t: float) -> dict[str, Any]:
    # cost-reflective 0.5 + 0.3 t: price and uptake meet at 0.714
    return {
        "tariff_usd_kwh": round(t, 5),
        "cost_reflective_usd_kwh": round(0.5 + 0.3 * t, 5),
        "connection_share_p50": 0.5,
    }


def _patch(
    monkeypatch: pytest.MonkeyPatch, t_affordable: float, fail: bool = False
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    outputs = _outputs(t_affordable)

    def run_pass(state: Any, design: Any, t: float, final: bool = False) -> Any:
        t0 = time.perf_counter()
        affordable = final and abs(t - t_affordable) < 1e-9
        if affordable and fail:
            # the real pass names the step that raised
            raise aff.PassFailed("block9", t, RuntimeError("the affordable pass failed"))
        time.sleep(0.4 if affordable else 0.02)  # a full year against a pass's days
        calls.append(
            {
                "tariff": t,
                "final": final,
                "thread": threading.current_thread().name,
                "start": t0,
                "end": time.perf_counter(),
            }
        )
        return state, {}, None, time.perf_counter() - t0

    monkeypatch.setattr(aff, "run_pass", run_pass)
    monkeypatch.setattr(aff, "point", _point)
    monkeypatch.setattr(aff, "_Design", lambda state: SimpleNamespace(serial=None, route=None))
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    monkeypatch.setattr(runner, "run_tariff", lambda state: T_OFFER)
    # the headline's finance inputs for block 9's rate scenarios come from blocks 3 to 9, which this
    # test replaces
    monkeypatch.setattr(runner, "block9_inputs", lambda state, lite=False: None)
    monkeypatch.setattr(rate_scenarios, "financial_basis", lambda inputs: b"{}")
    # block 9's grant at the offer reads the inputs this test replaces
    monkeypatch.setattr(b9model, "offer_grant", lambda inputs: None)
    return calls


def test_the_affordable_pass_runs_beside_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch(monkeypatch, T_AFFORDABLE)
    result = aff.affordability(_state())
    out = result.output
    assert out.status == "fixed_point"
    assert out.fixed_point is not None
    assert out.fixed_point["tariff_usd_kwh"] == pytest.approx(0.714, abs=0.01)
    assert out.at_affordable is not None
    assert out.at_affordable["tariff_usd_kwh"] == T_AFFORDABLE
    assert out.at_affordable["target_share"] == 0.5
    side = [c for c in calls if c["final"] and c["tariff"] == T_AFFORDABLE]
    loop = [c for c in calls if not c["final"]]
    assert len(side) == 1 and loop
    # on a thread of its own, started before the loop's first pass ended and still going
    # while the loop's passes ran
    assert side[0]["thread"].startswith("affordable")
    assert all(not c["thread"].startswith("affordable") for c in calls if c is not side[0])
    assert side[0]["start"] < loop[0]["end"]
    assert any(c["end"] < side[0]["end"] for c in loop)
    timings = json.loads(result.files["timings.json"])
    assert timings["affordable_s"] >= 0.4


def test_an_affordable_tariff_at_the_offer_needs_no_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch(monkeypatch, T_OFFER)
    result = aff.affordability(_state())
    assert result.output.at_affordable is not None
    assert result.output.at_affordable["same_as"] == "the offer"
    assert all(not c["thread"].startswith("affordable") for c in calls)
    assert json.loads(result.files["timings.json"])["affordable_s"] is None


def test_a_failed_affordable_pass_keeps_the_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    # the affordable tariff's pass is beside the verdict (the loop always ends in one of its three
    # outcomes), so its failure is named on the page, not thrown
    _patch(monkeypatch, T_AFFORDABLE, fail=True)
    out = aff.affordability(_state()).output
    assert out.status == "fixed_point"
    assert out.at_affordable is not None
    assert out.at_affordable["tariff_usd_kwh"] == T_AFFORDABLE
    assert "the affordable pass failed" in out.at_affordable["failed"]
    assert any("affordable tariff's full-year pass could not compute" in n for n in out.notes)


def _sidecars(
    monkeypatch: pytest.MonkeyPatch, t_affordable: float, fail: bool = False
) -> dict[str, bytes]:
    """Which design each finance sidecar was taken from (block9_rates/2): the affordable pass's
    state is told apart from the run's own, which is the offer's, and from the fixed point's
    full-year pass (affordability/27)."""
    _patch(monkeypatch, t_affordable, fail)
    run_pass = aff.run_pass

    def tagged(state: Any, design: Any, t: float, final: bool = False) -> Any:
        ps, *rest = run_pass(state, design, t, final)
        if final and abs(t - t_affordable) < 1e-9 and abs(t - T_OFFER) > 1e-9:
            ps = SimpleNamespace(**vars(ps), design="affordable")
        elif final:
            ps = SimpleNamespace(**vars(ps), design="fixed point")
        return (ps, *rest)

    monkeypatch.setattr(aff, "run_pass", tagged)
    monkeypatch.setattr(
        runner, "block9_inputs", lambda state, lite=False: getattr(state, "design", "offer")
    )
    monkeypatch.setattr(rate_scenarios, "financial_basis", lambda inputs: inputs.encode())
    files = aff.affordability(_state()).files
    return {k: v for k, v in files.items() if k.endswith("_finance.json")}


def test_the_offer_and_the_affordable_designs_each_keep_their_finance_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _sidecars(monkeypatch, T_AFFORDABLE) == {
        rate_scenarios.BASIS_FILE: b"affordable",
        rate_scenarios.OFFER_FILE: b"offer",
        aff.COST_COVERING_FILE: b"fixed point",
    }


def test_an_affordable_tariff_at_the_offer_keeps_one_design_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _sidecars(monkeypatch, T_OFFER) == {
        rate_scenarios.BASIS_FILE: b"offer",
        rate_scenarios.OFFER_FILE: b"offer",
        aff.COST_COVERING_FILE: b"fixed point",
    }


def test_a_failed_affordable_pass_keeps_the_offers_finance_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _sidecars(monkeypatch, T_AFFORDABLE, fail=True) == {
        rate_scenarios.OFFER_FILE: b"offer",
        aff.COST_COVERING_FILE: b"fixed point",
    }


def test_the_cost_covering_design_is_the_detailed_pass_where_one_ran(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fixed point whose full year needs a tariff outside the loop's tolerance takes one
    more pass, the detailed one (affordability/22), and that is the point reported: the
    stored design is that pass's, at its tariff, never the search's (affordability/27)."""
    _patch(monkeypatch, T_AFFORDABLE)
    run_pass = aff.run_pass

    def tagged(state: Any, design: Any, t: float, final: bool = False) -> Any:
        ps, *rest = run_pass(state, design, t, final)
        if final and abs(t - T_AFFORDABLE) > 1e-9:
            ps = SimpleNamespace(**vars(ps), design=f"{t:.6f}", full_year=True)
        return (ps, *rest)

    def point(state: Any, b9: dict[str, Any], t: float) -> dict[str, Any]:
        # the full year needs USD 0.05/kWh more than the representative days
        extra = 0.05 if getattr(state, "full_year", False) else 0.0
        return {**_point(state, b9, t), "cost_reflective_usd_kwh": round(0.5 + 0.3 * t + extra, 5)}

    monkeypatch.setattr(aff, "run_pass", tagged)
    monkeypatch.setattr(aff, "point", point)
    monkeypatch.setattr(
        runner, "block9_inputs", lambda state, lite=False: getattr(state, "design", "offer")
    )
    monkeypatch.setattr(rate_scenarios, "financial_basis", lambda inputs: inputs.encode())
    result = aff.affordability(_state())
    fixed = result.output.fixed_point
    assert fixed is not None and fixed["basis"] == aff.DETAILED_BASIS
    t_d = fixed["tariff_usd_kwh"]
    assert t_d != fixed["search_point"]["tariff_usd_kwh"]
    assert float(result.files[aff.COST_COVERING_FILE].decode()) == pytest.approx(t_d, abs=1e-5)


def test_a_run_where_price_and_uptake_never_meet_stores_no_cost_covering_design(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.api.test_grant_headline import _patch as never_meet

    never_meet(monkeypatch)
    result = aff.affordability(_state())
    assert result.output.status == "never_meet"
    assert aff.COST_COVERING_FILE not in result.files
    assert rate_scenarios.BASIS_FILE in result.files


def test_a_design_that_cannot_be_read_keeps_the_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Beside the verdict, never a reason to lose it: the step answers and names it."""
    _patch(monkeypatch, T_AFFORDABLE)
    calls = {"n": 0}

    def inputs(state: Any, lite: bool = False) -> Any:
        calls["n"] += 1
        if getattr(state, "design", None) == "fixed point":
            raise KeyError("block9")
        return None

    run_pass = aff.run_pass

    def tagged(state: Any, design: Any, t: float, final: bool = False) -> Any:
        ps, *rest = run_pass(state, design, t, final)
        if final and abs(t - T_AFFORDABLE) > 1e-9:
            ps = SimpleNamespace(**vars(ps), design="fixed point")
        return (ps, *rest)

    monkeypatch.setattr(aff, "run_pass", tagged)
    monkeypatch.setattr(runner, "block9_inputs", inputs)
    result = aff.affordability(_state())
    assert result.output.status == "fixed_point"
    assert aff.COST_COVERING_FILE not in result.files
    assert any("price and uptake meet could not be stored" in n for n in result.output.notes)
