"""The Morris screen."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest

from gisele.core.block9 import morris as mo


def ok(f: Any) -> Any:
    def evaluate(u: Mapping[str, float]) -> dict[str, Any]:
        try:
            return {"status": "solved", "value": float(f(u))}
        except ZeroDivisionError as exc:
            return {"status": "failed", "value": None, "reason": str(exc)}

    return evaluate


def run(f: Any, ids: list[str], r: int = 8, levels: int = 4, seed: int = 7, **kw: Any) -> Any:
    return mo.screen(ok(f), ids, trajectories=r, levels=levels, seed=seed, **kw)


def test_the_design_is_admissible_and_never_clipped() -> None:
    out = run(lambda u: sum(u.values()), ["a", "b", "c"], r=20, levels=4)
    delta = 4 / (2 * 3)
    grid = {0.0, 1 / 3, 2 / 3, 1.0}
    for e in out["effects"]:
        assert abs(abs(e["step"]) - delta) < 1e-12
        assert any(abs(e["u_from"] - g) < 1e-12 for g in grid)
        assert 0.0 <= e["u_to"] <= 1.0
    assert out["delta"] == pytest.approx(delta)


def test_case1_normalised_linear() -> None:
    b = {"u1": 3.0, "u2": -2.0, "u3": 0.5}
    out = run(lambda u: 1.0 + sum(b[k] * u[k] for k in b), list(b), r=12)
    rows = {r["id"]: r for r in out["factors"]}
    for k, bk in b.items():
        assert rows[k]["mu"] == pytest.approx(bk)
        assert rows[k]["mu_star"] == pytest.approx(abs(bk))
        assert rows[k]["sigma"] == pytest.approx(0.0, abs=1e-12)
    # a reversed step gives the same signed effect
    signs = {np.sign(e["step"]) for e in out["effects"] if e["factor"] == "u1"}
    assert signs == {-1.0, 1.0}
    assert [r["id"] for r in out["factors"]] == ["u1", "u2", "u3"]


def test_case2_physical_linear() -> None:
    lo, hi, b = 2.0, 5.0, 4.0

    def f(u: Mapping[str, float]) -> float:
        return 10.0 + b * (lo + (hi - lo) * u["x"])

    row = run(f, ["x"])["factors"][0]
    assert row["mu"] == pytest.approx(b * (hi - lo))


def test_case3_one_input_curve_the_hand_check() -> None:
    out = run(lambda u: (u["u"] - 0.5) ** 2, ["u"], r=16)
    d = out["delta"]
    for e in out["effects"]:
        low = min(e["u_from"], e["u_to"])
        assert e["ee"] == pytest.approx(2 * low + d - 1)  # 2u + delta - 1 at the lower point
    row = out["factors"][0]
    assert row["sigma"] > 0  # dispersion with no interaction
    assert row["mu_star"] >= abs(row["mu"])


def test_case4_interaction_the_hand_check() -> None:
    out = run(lambda u: u["u1"] * u["u2"], ["u1", "u2"], r=16)
    for e in out["effects"]:
        other = "u2" if e["factor"] == "u1" else "u1"
        assert e["ee"] == pytest.approx(e["others"][other])  # EE1 = u2, EE2 = u1


def test_case12_failed_points_supply_no_effect() -> None:
    out = run(lambda u: 1.0 / (u["a"] - 1.0) if u["a"] > 0.9 else u["a"] + u["b"], ["a", "b"])
    c = out["counts"]
    assert c["points_failed"] > 0
    assert c["effects_attempted"] == c["effects_valid"] + c["effects_invalid"]
    assert all(e["ee"] is not None for e in out["effects"] if e["status"] == "valid")
    assert all(e["ee"] is None for e in out["effects"] if e["status"] != "valid")


def test_sigma_needs_two_effects() -> None:
    out = run(lambda u: u["a"], ["a"], r=1)
    assert out["factors"][0]["sigma"] is None


def test_case13_resampling_keeps_each_trajectory_whole() -> None:
    # two factors with the same effect in each trajectory: resampled jointly, their
    # envelopes are identical; resampled apart, they would not be
    ee = np.array([[1.0, 1.0], [5.0, 5.0], [2.0, 2.0], [9.0, 9.0]])
    env = mo.resample_mu_star(ee, ["a", "b"], resamples=200, seed=3)
    assert env["a"] == env["b"]
    assert env["a"]["low"] <= env["a"]["high"]


def test_case18_a_budget_stop_is_incomplete_with_its_ledger() -> None:
    out = run(lambda u: u["a"] + u["b"], ["a", "b"], r=10, max_points=7)
    assert out["status"] == "incomplete"
    assert out["counts"]["points_attempted"] == 7
    assert "max_points" in out["stop"]
    assert out["counts"]["trajectories_complete"] == 2  # 3 points each


def test_the_seed_reproduces_and_another_seed_differs() -> None:
    f = lambda u: (u["a"] - 0.3) ** 2 + u["a"] * u["b"]  # noqa: E731
    a, b = run(f, ["a", "b"], seed=1), run(f, ["a", "b"], seed=1)
    assert a == b
    assert run(f, ["a", "b"], seed=2)["effects"] != a["effects"]


def test_levels_must_be_even_and_at_least_two() -> None:
    with pytest.raises(ValueError, match="even"):
        run(lambda u: 0.0, ["a"], levels=3)
