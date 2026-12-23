"""MicroGridsPy's pass: at the verdict's fixed point, where MicroGridsPy's compared figure lies
outside the loop's tolerance of the tariff, MicroGridsPy runs once more at the tariff its gap gives,
on the load that tariff brings, and stops there; both are reported, and the outcome sentence reads
on the pass. The headline stays on the loop's point."""

from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gisele.api import mgpy_run
from gisele.core.block9 import loop as lp

P = lp.LoopParams()


def _first(
    t: float = 0.547,
    compared: float = 0.558,
    cr_m: float = 0.5594,
    kind: str = "fixed_point",
    status: str = "computed",
) -> dict[str, Any]:
    tol = lp.tolerance(t, P)
    flips = compared > t + tol
    outcome = (
        f"At USD {t:.3f}/kWh, where the preview's loop met, MicroGridsPy's system needs "
        f"USD {cr_m:.3f}/kWh against the preview's 0.550: on its sizing price and uptake "
        "would not meet there."
        if flips
        else f"The outcome holds on MicroGridsPy's sizing: at USD {t:.3f}/kWh price and uptake "
        "meet."
    )
    return {
        "status": status,
        "kind": kind,
        "tariff_usd_kwh": t,
        "mgpy": {"cost_reflective_usd_kwh": cr_m},
        "preview": {"cost_reflective_usd_kwh": 0.550},
        "rows": [{"key": "npc_usd"}],
        "outcome": {
            "preview": "meets",
            "mgpy": "does not meet" if flips else "meets",
            "flips": flips,
            "tolerance_usd_kwh": round(tol, 6),
            "compared_usd_kwh": compared,
            "statement": outcome,
        },
        "banner": flips,
        "statement": (
            outcome
            if flips
            else "MicroGridsPy's sizing moves no headline by more than 3% and the outcome holds."
        ),
    }


def test_the_pass_runs_only_at_a_fixed_point_whose_compared_figure_lies_outside() -> None:
    assert mgpy_run.pass_needed(_first())  # 0.558 against 0.547, tolerance 0.00547
    assert mgpy_run.pass_needed(_first(compared=0.536))  # below, on the other side
    assert not mgpy_run.pass_needed(_first(compared=0.550))  # inside
    assert not mgpy_run.pass_needed(_first(kind="least_subsidy"))
    assert not mgpy_run.pass_needed(_first(status="diagnostic"))
    no_figure = _first()
    no_figure["outcome"]["compared_usd_kwh"] = None
    assert not mgpy_run.pass_needed(no_figure)


def test_the_pass_tariff_is_the_plain_step_without_a_falling_slope() -> None:
    t, rule = mgpy_run.pass_tariff([], 0.547, 0.558, 1.5, P)
    assert t == pytest.approx(0.558) and rule == mgpy_run.PASS_PLAIN
    # a rising gap gives no slope to follow
    rising = [
        {"tariff_usd_kwh": 0.50, "cost_reflective_usd_kwh": 0.51},
        {"tariff_usd_kwh": 0.54, "cost_reflective_usd_kwh": 0.56},
    ]
    assert mgpy_run.pass_tariff(rising, 0.547, 0.558, 1.5, P)[1] == mgpy_run.PASS_PLAIN


def test_the_pass_tariff_follows_the_loops_slope_damped_and_held() -> None:
    # representative days needing 0.5 + 0.3 t: the gap falls 0.7 per USD of tariff
    passes = [
        {"tariff_usd_kwh": 0.70, "cost_reflective_usd_kwh": 0.5 + 0.3 * 0.70},
        {"tariff_usd_kwh": 0.71, "cost_reflective_usd_kwh": 0.5 + 0.3 * 0.71},
    ]
    t, rule = mgpy_run.pass_tariff(passes, 0.7143, 0.7443, 1.5, P)
    assert rule == mgpy_run.PASS_SLOPE
    assert t == pytest.approx(0.7143 + 0.03 / 0.7, abs=1e-6)  # the line's own fixed point
    # held under the ceiling, and above the lowest tariff
    assert mgpy_run.pass_tariff([], 1.49, 1.6, 1.5, P) == (
        1.5,
        mgpy_run.PASS_PLAIN + ", held at the ceiling",
    )
    assert mgpy_run.pass_tariff([], 0.02, 0.001, 1.5, P)[0] == pytest.approx(P.min_tariff)


def test_a_pass_within_the_tolerance_reads_meet_at_its_tariff_beside_the_first() -> None:
    first = _first()
    mg2 = {"cost_reflective_usd_kwh": 0.5612, "connections_year5": 690.0}
    out = mgpy_run.with_pass(
        first, 0.558, mgpy_run.PASS_PLAIN, mg2, lp.tolerance(0.558, P), {"pv_kwp": 100.0}
    )
    p = out["outcome"]["pass"]
    # the pass's figure moves as the first comparison's did: 0.558 - 0.5594 = -0.0014
    assert p["compared_usd_kwh"] == pytest.approx(0.5612 - 0.0014, abs=1e-5)
    assert p["need_usd_kwh"] == 0.5612 and p["within_tolerance"] is True and p["meets"] is True
    assert p["gap_usd_kwh"] == pytest.approx(0.5598 - 0.558, abs=1e-5)
    assert p["sizes"] == {"pv_kwp": 100.0} and p["point"] is mg2
    # the sentence quotes MicroGridsPy's own needs, as the first comparison's does
    assert out["outcome"]["statement"] == (
        "On MicroGridsPy's sizing price and uptake meet at USD 0.558/kWh. At USD 0.547/kWh, "
        "where the preview's loop met, MicroGridsPy's system needs USD 0.559/kWh against the "
        "preview's 0.550, outside the loop's tolerance, so MicroGridsPy ran once more at the "
        "tariff that gap gives, where it needs USD 0.561/kWh, within the tolerance."
    )
    assert out["statement"] == out["outcome"]["statement"]  # the turned outcome, replaced
    # the first comparison stands beside it, unchanged
    for key in ("mgpy", "rows", "tariff_usd_kwh", "banner", "kind"):
        assert out[key] == first[key]
    assert out["outcome"]["flips"] is True and out["outcome"]["compared_usd_kwh"] == 0.558
    assert out["outcome"]["gap_usd_kwh"] == pytest.approx(0.011)


def test_a_pass_still_outside_stops_there_and_gives_its_gap() -> None:
    out = mgpy_run.with_pass(
        _first(),
        0.558,
        mgpy_run.PASS_PLAIN,
        {"cost_reflective_usd_kwh": 0.5794},
        lp.tolerance(0.558, P),
    )
    p = out["outcome"]["pass"]
    assert p["within_tolerance"] is False and p["meets"] is False
    s = out["outcome"]["statement"]
    assert "One more MicroGridsPy pass at USD 0.558/kWh needs USD 0.579/kWh" in s
    assert "a gap of USD +0.0200/kWh on the loop's basis against a tolerance of USD 0.0056/kWh" in s
    assert s.endswith("it is not iterated further.")


def test_a_pass_where_the_outcome_held_adds_its_sentence() -> None:
    # MicroGridsPy needs less than the tolerance allows: the outcome holds, the pass still runs
    first = _first(compared=0.536, cr_m=0.5374)
    out = mgpy_run.with_pass(
        first,
        0.536,
        mgpy_run.PASS_PLAIN,
        {"cost_reflective_usd_kwh": 0.5372},
        lp.tolerance(0.536, P),
    )
    assert out["statement"].startswith("MicroGridsPy's sizing moves no headline")
    assert out["statement"].endswith(out["outcome"]["statement"])
    assert out["outcome"]["pass"]["within_tolerance"] is True


def _load(t: float) -> bytes:
    table = pa.table(
        {
            "year": pa.array(np.array([1, 1, 2, 2], dtype=np.int16)),
            "hour": pa.array(np.array([0, 1, 0, 1], dtype=np.int16)),
            "meters_kw": pa.array([10.0 * t, 11.0 * t, 12.0 * t, 13.0 * t]),
            "losses_kw": pa.array([0.1, 0.1, 0.2, 0.2]),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()


def test_the_pass_sizes_on_the_load_its_tariff_brings(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.api import affordability as aff_mod
    from gisele.api import runner
    from gisele.core.block6 import mgpy_bridge

    calls: dict[str, Any] = {}

    def run_pass(state: Any, design: Any, t: float, final: bool = False, supply: Any = None) -> Any:
        calls["pass"] = (round(t, 5), final, supply)
        return SimpleNamespace(t=t), {}, None, 0.0

    def inputs(state: Any, load: Any, losses: Any, **kw: Any) -> Any:
        calls["inputs"] = (load, losses, kw)
        return SimpleNamespace(hydro=None, wind=None, biomass=None)

    def solve(inp: Any, solver: Any) -> Any:
        calls["solve"] = inp
        return SimpleNamespace(
            status="computed",
            message=None,
            sizes={
                "pv_kwp": SimpleNamespace(value=101.234),
                "battery_kwh_usable": SimpleNamespace(value=204.97),
                "pv_kwp_first": SimpleNamespace(value=95.0),
            },
        ), {}

    def costed(state: Any, result: Any, inp: Any, t: float, on: Any = "pass") -> Any:
        calls["costed"] = round(t, 5)
        return None, None, None, {"cost_reflective_usd_kwh": 0.5612}

    monkeypatch.setattr(aff_mod, "_base", lambda state: (None, {}))
    monkeypatch.setattr(lp, "loop_params", lambda v: P)
    monkeypatch.setattr(aff_mod, "_Design", lambda state: None)
    monkeypatch.setattr(aff_mod, "run_pass", run_pass)
    monkeypatch.setattr(aff_mod, "supply_load", lambda ps, ref: _load(ps.t))
    monkeypatch.setattr(
        aff_mod, "supply_preview", lambda ps: {"pv_kwp": 99.0, "power_floor_by_year": {"1": 5.0}}
    )
    monkeypatch.setattr(
        runner, "output_json", lambda state, block: {"network_losses": {"reference_peak_kw": 40.0}}
    )
    monkeypatch.setattr(mgpy_run, "mgpy_inputs", inputs)
    monkeypatch.setattr(mgpy_bridge, "run_mgpy", solve)
    monkeypatch.setattr(mgpy_run, "costed_on", costed)
    aff = {"passes": [], "ceiling_usd_kwh": 1.5}
    verdict = {
        "kind": "fixed_point",
        "tariff_usd_kwh": 0.547,
        "rule": "the loop's",
        "on": "pass",
        "preview": {},
    }
    spent: dict[str, Any] = {}
    out = mgpy_run.mgpy_pass(SimpleNamespace(), aff, verdict, _first(), timings=spent)
    assert out is not None
    # the seconds of each part, for timings.json beside the output, never in it
    assert set(spent) == {"preview_s", "solve_s", "cost_s"}
    assert "preview_s" not in str(out)
    # the preview's pass at the pass's tariff on the full year gives the load
    assert calls["pass"] == (0.558, True, None)
    load, _losses, kw = calls["inputs"]
    assert set(load) == {1, 2} and load[2].tolist() == pytest.approx([12.0 * 0.558, 13.0 * 0.558])
    assert kw["tariff"]["tariff_usd_kwh"] == 0.558 and kw["tariff"]["on"] == "pass"
    assert kw["preview"]["pv_kwp"] == 99.0 and kw["power_floor_by_year"] == {1: 5.0}
    # MicroGridsPy's point is costed at that tariff, on its sizing
    assert calls["costed"] == 0.558
    assert out["outcome"]["pass"]["sizes"] == {"pv_kwp": 101.234, "battery_kwh_usable": 204.97}
    assert out["outcome"]["pass"]["within_tolerance"] is True


def test_no_pass_where_the_compared_figure_lies_inside() -> None:
    assert mgpy_run.mgpy_pass(SimpleNamespace(), {}, {}, _first(compared=0.550)) is None


def test_only_a_run_with_the_pass_prints_its_version() -> None:
    from gisele.core.block6 import mgpy_bridge

    # B1's mgpy/35 is printed with a held scheme, above both; the population plan keys 36
    assert mgpy_bridge.CODE_VERSION == "mgpy/54" and mgpy_run.GRANT_OUTPUT_VERSION == "mgpy/34"
    assert mgpy_bridge.HYDRO_OUTPUT_VERSION == "mgpy/35"
    assert mgpy_run.PASS_OUTPUT_VERSION == "mgpy/33"
    assert mgpy_bridge.BIOMASS_OUTPUT_VERSION == "mgpy/30"
    assert mgpy_bridge.WORDS_OUTPUT_VERSION == "mgpy/29"


def test_a_failed_pass_is_named_so_its_output_is_not_stored() -> None:
    """A pass that raised or did not solve leaves the first comparison standing, and the step's
    output is not stored, so the next run tries the pass again."""
    failed = {**_first(), "outcome": {**_first()["outcome"], "pass": {"status": "failed"}}}
    assert mgpy_run.pass_failed(failed)
    inside = {**_first(), "outcome": {**_first()["outcome"], "pass": {"status": "computed"}}}
    assert not mgpy_run.pass_failed(inside)
    assert not mgpy_run.pass_failed(_first()) and not mgpy_run.pass_failed(None)
