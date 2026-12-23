"""The detailed pass (affordability/22): at a fixed point whose need on the full year lies outside
the loop's tolerance of its tariff, one more pass is sized on the full year, and it becomes the
point reported and the verdict's, with the search's point beside it. Blocks 3 to 9 are replaced by a
pass whose cost-reflective tariff is a line in the tariff, the full year needing `offset` more than
the representative days (and `bend` more per USD above the search's point), so only the loop's own
code runs."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import affordability as aff
from gisele.api import runner
from gisele.core.block9 import loop as lp
from gisele.core.block9 import rate_scenarios
from tests.api.test_affordable_beside_loop import _outputs, _state

T_OFFER = 0.14


def _patch(
    monkeypatch: pytest.MonkeyPatch, offset: float, bend: float = 0.0
) -> list[tuple[float, bool]]:
    calls: list[tuple[float, bool]] = []
    outputs = _outputs(T_OFFER)  # no affordable pass: the affordable tariff is the offer

    def run_pass(state: Any, design: Any, t: float, final: bool = False) -> Any:
        calls.append((t, final))
        days = "full" if final else "representative"
        return SimpleNamespace(**vars(state), days=days), {}, None, 0.0

    def point(state: Any, b9: dict[str, Any], t: float) -> dict[str, Any]:
        # representative days need 0.5 + 0.3 t (they meet at 0.7143); the full year, the
        # run's own pass at the offer among them, `offset` more
        full = getattr(state, "days", "full") == "full"
        return {
            "tariff_usd_kwh": round(t, 5),
            "cost_reflective_usd_kwh": round(
                0.5 + 0.3 * t + ((offset + bend * (t - 0.5 / 0.7)) if full else 0.0), 5
            ),
            "connection_share_p50": 0.5,
            "subsidy_pv_per_connection_usd": 10.0 if full else 0.0,
        }

    monkeypatch.setattr(aff, "run_pass", run_pass)
    monkeypatch.setattr(aff, "point", point)
    monkeypatch.setattr(aff, "_Design", lambda state: SimpleNamespace(serial=None, route=None))
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    monkeypatch.setattr(runner, "run_tariff", lambda state: T_OFFER)
    monkeypatch.setattr(runner, "block9_inputs", lambda state, lite=False: None)
    monkeypatch.setattr(rate_scenarios, "financial_basis", lambda inputs: b"{}")
    return calls


def test_a_full_year_outside_the_tolerance_moves_the_point_to_the_detailed_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch(monkeypatch, 0.03)
    result = aff.affordability(_state())
    out = result.output
    assert out.status == "fixed_point"
    fixed = out.fixed_point
    assert fixed is not None
    # the point reported is the detailed pass: one more full-year pass, at the full year's
    # own fixed point here (the line's slope is the loop's), within the tolerance there
    t_d = fixed["tariff_usd_kwh"]
    assert t_d == pytest.approx(0.53 / 0.7, abs=1e-4)
    assert fixed["basis"] == aff.DETAILED_BASIS
    assert fixed["cost_reflective_usd_kwh"] == pytest.approx(t_d, abs=1e-4)
    # the figure it settled on is its own full year's, so full years compare
    assert fixed["cost_reflective_loop_usd_kwh"] == fixed["cost_reflective_usd_kwh"]
    assert abs(fixed["gap_usd_kwh"]) < 1e-4 and fixed["within_tolerance"] is True
    assert fixed["tolerance_usd_kwh"] == pytest.approx(0.01 * t_d, abs=1e-5)
    assert fixed["rule"].startswith("the full year's gap over the slope of the loop's last two")
    assert fixed["subsidy_pv_per_connection_usd"] == 10.0
    # the search's point beside it: its tariff on representative days, its full year
    search = fixed["search_point"]
    t_f = search["tariff_usd_kwh"]
    assert t_f == pytest.approx(0.5 / 0.7, abs=0.008)
    assert search["basis"] == aff.SEARCH_BASIS
    assert search["cost_reflective_usd_kwh"] == pytest.approx(0.53 + 0.3 * t_f, abs=1e-5)
    assert search["cost_reflective_loop_usd_kwh"] == pytest.approx(0.5 + 0.3 * t_f, abs=1e-5)
    assert search["gap_usd_kwh"] == pytest.approx(0.53 + 0.3 * t_f - t_f, abs=1e-5)
    assert search["tolerance_usd_kwh"] == pytest.approx(0.01 * t_f, abs=1e-5)
    # the verdict is the detailed pass's: the supply MicroGridsPy sizes is sized at its tariff
    assert out.verdict_supply is not None
    assert out.verdict_supply["tariff_usd_kwh"] == pytest.approx(t_d, abs=1e-5)
    assert out.verdict_supply["kind"] == "fixed_point"
    full = [t for t, final in calls if final]
    assert full == [pytest.approx(t_f, abs=1e-5), pytest.approx(t_d, abs=1e-5)]
    # 22 keyed the detailed pass; since 23 every run prints it (B1's 24 prints only where block 6
    # sized a hydro scheme)
    assert out.code_version == lp.OUTPUT_VERSION == "affordability/23"
    assert any("the detailed pass" in n for n in out.notes)
    assert not any("still lies outside" in n for n in out.notes)
    assert "detailed_s" in json.loads(result.files["timings.json"])


def test_a_detailed_pass_still_outside_stops_there_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the full year bends away from the representative days above the search's point, so
    # one step along the loop's slope lands short: the pass stops there anyway
    _patch(monkeypatch, 0.03, bend=0.5)
    out = aff.affordability(_state()).output
    fixed = out.fixed_point
    assert fixed is not None and fixed["basis"] == aff.DETAILED_BASIS
    assert fixed["within_tolerance"] is False
    assert fixed["gap_usd_kwh"] > fixed["tolerance_usd_kwh"] > 0
    # the page says so, with the gap: the note carries the figures
    outside = [n for n in out.notes if "still lies outside" in n]
    assert len(outside) == 1
    assert f"USD {fixed['tariff_usd_kwh']:.3f}/kWh" in outside[0]
    assert f"a gap of USD {fixed['gap_usd_kwh']:+.4f}/kWh" in outside[0]
    assert f"a tolerance of USD {fixed['tolerance_usd_kwh']:.4f}/kWh" in outside[0]
    assert out.verdict_supply is not None
    assert out.verdict_supply["tariff_usd_kwh"] == fixed["tariff_usd_kwh"]


def test_a_full_year_within_the_tolerance_keeps_its_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch(monkeypatch, 0.004)  # inside 1% of 0.714
    result = aff.affordability(_state())
    out = result.output
    assert out.status == "fixed_point" and out.fixed_point is not None
    assert not {"search_point", "basis", "gap_usd_kwh", "within_tolerance"} & set(out.fixed_point)
    assert len([t for t, final in calls if final]) == 1
    # no detailed pass: 22 printed 21 here; since 23 every run's points move and print 23
    assert out.code_version == lp.OUTPUT_VERSION == "affordability/23"
    assert not any("detailed pass" in n for n in out.notes)
    assert "detailed_s" not in json.loads(result.files["timings.json"])


def test_without_a_fixed_point_there_is_no_detailed_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # every tariff covers cost on the representative days: no fixed point, no detailed pass
    _patch(monkeypatch, 0.03)
    monkeypatch.setattr(
        aff,
        "point",
        lambda state, b9, t: {
            "tariff_usd_kwh": round(t, 5),
            "cost_reflective_usd_kwh": 0.005,
            "connection_share_p50": 0.5,
        },
    )
    out = aff.affordability(_state()).output
    assert out.status != "fixed_point"
    assert out.code_version == lp.OUTPUT_VERSION
