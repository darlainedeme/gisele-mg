"""Block 7's feeder search across worker processes gives the designs one process gives."""

from __future__ import annotations

import pytest

from gisele.api import network_run
from gisele.core import canonical
from gisele.core.block7.network import run_network
from tests.fixtures import network as vf


def test_worker_processes_match_one_process(monkeypatch: pytest.MonkeyPatch) -> None:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8)
    a = {"block7.mode": "underground", "block7.k_min": 3, "block7.k_max": 6}
    one = run_network(vf.village_inputs(r, cu, a))
    monkeypatch.setenv("GISELE_BLOCK7_WORKERS", "2")
    monkeypatch.delenv("GISELE_PROFILE", raising=False)
    how: dict[str, str] = {}
    mapper = network_run.search_mapper(how)
    many = run_network(vf.village_inputs(r, cu, a, mapper=mapper))
    assert "worker processes" in how["search"]
    assert canonical.canonical_json(one) == canonical.canonical_json(many)


def _bundle(growth: float, p90: float) -> dict:
    rows = [
        {"id": f"b{i}", "customer_class": "residential", "connection_probability": pc}
        | {"peak_kw": 0.2}
        for i, pc in enumerate((0.9, 0.6, 0.3))
    ]
    return {
        "parameters": {"growth": {"value": growth}},
        "buildings": rows,
        "by_year": [{"year": 20, "connected": {"p90": p90}}],
    }


def test_the_design_horizon_is_the_runs_own_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    """The design-horizon load is the run's own growth bundle (central by default) in its final
    design year at P90; the high demand-growth bundle is the named sensitivity horizon_high_growth,
    and block3_high runs only for it."""
    from types import SimpleNamespace

    import numpy as np

    from gisele.api import runner
    from gisele.api.runner import BlockOutput, RunParams, _Raw

    monkeypatch.setattr(runner, "run_tariff", lambda state: 0.14)
    b3 = {"parameters": {"growth_years": {"value": 5}}, "bundles": {"central": _bundle(0.1, 2)}}
    b3h = {"parameters": {"growth_years": {"value": 5}}, "bundles": {"high": _bundle(0.2, 3)}}
    ids = np.array(["b0", "b1", "b2"], dtype=object)

    def horizon(assumptions: dict, high: dict) -> tuple:
        state = SimpleNamespace(
            # the horizon on the preset list: the population plan off
            params=RunParams(assumptions={**assumptions, "block4.population_productive": False}),
            results={
                "block3": BlockOutput(output=_Raw(b3)),
                "block3_high": BlockOutput(output=_Raw(high)),
            },
        )
        zero, one = np.zeros(3), np.ones(3)
        return network_run._horizon_set(
            state,
            ids,
            {"b0": 0, "b1": 1, "b2": 2},
            zero,
            zero,
            one,
            np.ones(3, dtype=bool),
            np.zeros(3, dtype=bool),
            [],
            0.0,
        )

    members, kw, info = horizon({}, b3h)
    case = info["horizon_case"]
    assert case["bundle"] == "central" and case["sensitivity"] is None
    assert case["peak_growth_factor"] == pytest.approx(1.1**5, rel=1e-6)
    assert "the run's own growth bundle (central)" in case["label"]
    assert members.tolist() == [True, True, False]  # its P90, the likeliest first
    assert kw[0] == pytest.approx(0.2 / 0.9 * 1.1**5)
    edits = {"block7.horizon_bundle": "high"}
    members, kw, info = horizon(edits, b3h)
    case = info["horizon_case"]
    assert case["bundle"] == "high" and case["sensitivity"] == "horizon_high_growth"
    assert case["peak_growth_factor"] == pytest.approx(1.2**5, rel=1e-6)
    assert "the high demand-growth bundle" in case["label"] and members.all()
    # the high bundle's step, not run: no horizon rather than the wrong one
    assert horizon(edits, {"status": "not needed"}) == (None, None, {})
    # block3_high runs only under the sensitivity
    skipped = runner._block3_high(SimpleNamespace(params=RunParams()))  # type: ignore[arg-type]
    assert skipped.output.model_dump()["status"] == "not needed"
