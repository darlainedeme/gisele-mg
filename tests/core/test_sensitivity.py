"""One-at-a-time and named-scenario studies the user chooses, as a finance-only rescore of the fixed
affordable-tariff design. Case numbers are the section 5."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import sensitivity as sa
from gisele.core.block9.model import BusinessInputs
from gisele.core.block9.rate_scenarios import financial_basis, read_basis
from gisele.core.params import resolve
from tests.core.test_block9 import TARIFF, _costs, _demand


def toy(f: Any) -> Any:
    def evaluate(values: Mapping[str, float]) -> dict[str, Any]:
        try:
            return {"status": "solved", "value": f(values)}
        except ZeroDivisionError as exc:
            return {"status": "failed", "value": None, "reason": str(exc)}

    return evaluate


def factor(fid: str, low: float, high: float, base: float) -> sa.Factor:
    return sa.Factor(id=fid, label=fid, unit="u", kind="value", low=low, high=high, base=base)


def test_case1_normalised_linear_model() -> None:
    b = {"u1": 3.0, "u2": -2.0, "u3": 0.5}
    f = toy(lambda v: 1.0 + sum(b[k] * v[k] for k in b))
    out = sa.one_at_a_time(f, [factor(k, 0.0, 1.0, 0.5) for k in b])
    swings = {r["id"]: r["swing"] for r in out["factors"]}
    assert swings == pytest.approx(b)  # signed: high minus low
    # sorted by the size of the swing, signs kept
    assert [r["id"] for r in out["factors"]] == ["u1", "u2", "u3"]
    assert out["counts"] == {"attempted": 7, "valid": 7, "failed": 0, "rejected": 0}


def test_case2_physical_linear_model_and_units() -> None:
    f = toy(lambda v: 10.0 + 4.0 * v["x"])
    got = sa.one_at_a_time(f, [factor("x", 2.0, 5.0, 3.0)])["factors"][0]
    assert got["swing"] == pytest.approx(4.0 * (5.0 - 2.0))
    assert got["low_minus_base"] == pytest.approx(-4.0)
    assert got["high_minus_base"] == pytest.approx(8.0)
    # the same physical range in other units (x' = 100 x, b' = b / 100) keeps the effect
    g = toy(lambda v: 10.0 + 0.04 * v["x"])
    same = sa.one_at_a_time(g, [factor("x", 200.0, 500.0, 300.0)])["factors"][0]
    assert same["swing"] == pytest.approx(got["swing"])


def test_case12_a_failed_endpoint_is_never_a_number() -> None:
    f = toy(lambda v: 1.0 / v["x"])
    out = sa.one_at_a_time(f, [factor("x", 0.0, 2.0, 1.0), factor("y", 0.0, 1.0, 0.5)])
    x = next(r for r in out["factors"] if r["id"] == "x")
    assert x["low"]["status"] == "failed" and x["low"]["value"] is None
    assert x["swing"] is None and "failed" in x["note"]
    # the failed factor sits after every valid one; counts reconcile
    assert [r["id"] for r in out["factors"]] == ["y", "x"]
    c = out["counts"]
    assert c["attempted"] == 5 and c["valid"] == 4 and c["failed"] == 1
    assert c["attempted"] == c["valid"] + c["failed"] + c["rejected"]


def test_a_failed_baseline_leaves_every_difference_unavailable() -> None:
    f = toy(lambda v: 1.0 / (v["x"] - 1.0))
    out = sa.one_at_a_time(f, [factor("x", 0.0, 2.0, 1.0)])
    assert out["baseline"]["status"] == "failed"
    row = out["factors"][0]
    assert row["low_minus_base"] is None and row["high_minus_base"] is None
    assert row["swing"] == pytest.approx(2.0)  # the endpoints themselves both solved


def test_named_scenarios_set_several_factors_at_once() -> None:
    f = toy(lambda v: v["a"] * 10.0 + v["b"])
    fs = [factor("a", 0.0, 1.0, 0.5), factor("b", 0.0, 1.0, 0.5)]
    out = sa.one_at_a_time(f, fs, [{"name": "both high", "set": {"a": 1.0, "b": 1.0}}])
    s = out["scenarios"][0]
    assert s["name"] == "both high" and s["point"]["value"] == pytest.approx(11.0)
    assert s["minus_base"] == pytest.approx(11.0 - 5.5)
    bad = sa.one_at_a_time(f, fs, [{"name": "typo", "set": {"c": 1.0}}])["scenarios"][0]
    assert bad["point"]["status"] == "rejected" and "unknown factor c" in bad["point"]["reason"]


# ---------------------------------------------------------------- the finance rescore


def basis() -> tuple[cf.Tariff, cf.Demand, cf.Case]:
    data = financial_basis(
        BusinessInputs(
            site_id="fixed-design",
            demand=_demand(),
            costs=_costs(),
            offer_tariff_usd_kwh=TARIFF.household,
        )
    )
    return read_basis(data)


def test_the_baseline_point_is_the_stored_designs_subsidy() -> None:
    tariff, demand, case = basis()
    point = sa.finance_point(tariff, demand, case, {})
    solved = cf.solve_tariff(tariff, demand, case)
    sub = cf.subsidy(tariff, demand, case, solved["tariff_usd_kwh"])
    assert point["status"] == "solved"
    assert point["value"] == pytest.approx(sub["pv_per_connection_usd"], rel=1e-12)
    assert point["numerator_pv_usd"] == pytest.approx(sub["pv_usd"], rel=1e-12)
    assert point["denominator_connections_year5"] == sub["connections_year5"]


def test_each_factor_moves_the_rescore_the_expected_way() -> None:
    tariff, demand, case = basis()
    base = sa.finance_point(tariff, demand, case, {})["value"]
    up = {
        "capex": 1.2,
        "opex": 1.2,
        "tax_rate": 0.1,
    }
    for fid, v in up.items():
        got = sa.finance_point(tariff, demand, case, {fid: v})
        assert got["status"] == "solved", fid
        assert got["value"] > base, fid  # dearer or riskier: more subsidy
    assert sa.finance_point(tariff, demand, case, {"payment_rate": 0.01})["value"] < base
    # the placeholder high, +0.05, takes this design's 0.98 past 1: rejected, where the
    # tornado clips it to 1
    assert sa.finance_point(tariff, demand, case, {"payment_rate": 0.05})["status"] == "rejected"
    # a higher WACC lifts the gap per kWh but discounts the kWh more at the investor's
    # rate: the per-connection figure moves, its sign is the model's, not assumed here
    w = sa.finance_point(tariff, demand, case, {"wacc": 0.03})
    assert (
        w["status"] == "solved"
        and w["gap_usd_kwh"] > sa.finance_point(tariff, demand, case, {})["gap_usd_kwh"]
    )


def test_an_impossible_value_is_rejected_not_clipped() -> None:
    tariff, demand, case = basis()
    got = sa.finance_point(tariff, demand, case, {"payment_rate": 0.5})
    assert got["status"] == "rejected" and got["value"] is None
    assert "payment rate" in got["reason"]
    assert sa.finance_point(tariff, demand, case, {"capex": -1.0})["status"] == "rejected"


def test_zero_connections_is_unavailable_with_its_numerator() -> None:
    tariff, demand, case = basis()
    nobody = replace(demand, connections=demand.connections * 0.0)
    got = sa.finance_point(tariff, nobody, case, {})
    assert got["status"] == "zero_connections" and got["value"] is None
    assert got["numerator_pv_usd"] is not None  # the total stays reported


def test_the_study_off_and_unchosen() -> None:
    off = resolve(sa.PARAMS, {}, "row11")
    assert off["sensitivity"].value is False
    assert sa.study(None, off) == {"status": "off"}
    on = resolve(sa.PARAMS, {"row11.sensitivity": True}, "row11")
    tariff, demand, case = basis()
    got = sa.finance_study(tariff, demand, case, on)
    assert got["status"] == "no_study"  # no default study: the user picks the factors


def test_the_finance_study_labels_itself_a_rescore() -> None:
    p = resolve(
        sa.PARAMS,
        {
            "row11.sensitivity": True,
            "row11.factors": ["capex", "wacc"],
            "row11.scenarios": [{"name": "dear money", "set": {"wacc": 0.03, "capex": 1.1}}],
        },
        "row11",
    )
    tariff, demand, case = basis()
    got = sa.finance_study(tariff, demand, case, p)
    assert got["status"] == "computed"
    assert got["design_mode"] == "finance_only_fixed_design"
    assert "rescore" in got["label"] and "never a redesign" in got["label"]
    assert [r["id"] for r in got["factors"]] == sorted(
        ["capex", "wacc"],
        key=lambda k: -abs(next(r for r in got["factors"] if r["id"] == k)["swing"]),
    )
    capex = next(r for r in got["factors"] if r["id"] == "capex")
    assert capex["low_value"]["tag"] == "default" and "placeholder" in capex["low_value"]["note"]
    assert got["scenarios"][0]["point"]["status"] == "solved"
    assert got["output"]["unit"] == "USD/connection"


def test_an_unknown_factor_is_named_not_dropped() -> None:
    p = resolve(sa.PARAMS, {"row11.sensitivity": True, "row11.factors": ["capex", "fx"]}, "row11")
    tariff, demand, case = basis()
    got = sa.finance_study(tariff, demand, case, p)
    assert got["unknown_factors"] == ["fx"]
    assert [r["id"] for r in got["factors"]] == ["capex"]


def test_every_range_is_a_declared_tagged_placeholder() -> None:
    for fid in sa.CATALOGUE:
        p = sa.PARAMS[f"range_{fid}"]
        assert p.tag == "default" and "placeholder" in p.basis, fid
        low, high = p.value
        assert low < high, fid


# ----------------------------------------------------------------


def test_morris_ships_off_and_both_off_is_the_step_off() -> None:
    p = resolve(sa.PARAMS, {}, "row11")
    assert p["morris"].value is False
    assert sa.study(basis(), p) == {"status": "off"}
    for k in ("morris_trajectories", "morris_levels", "morris_resamples", "morris_max_points"):
        assert sa.PARAMS[k].tag == "default" and "placeholder" in sa.PARAMS[k].basis, k


def test_with_morris_off_the_one_at_a_time_study_has_no_screen() -> None:
    p = resolve(sa.PARAMS, {"row11.sensitivity": True, "row11.factors": ["capex"]}, "row11")
    got = sa.study(basis(), p)
    assert got["status"] == "computed" and "morris" not in got


def test_morris_on_the_rescore() -> None:
    p = resolve(
        sa.PARAMS,
        {
            "row11.morris": True,
            "row11.factors": ["capex", "opex", "wacc"],
            "row11.morris_trajectories": 4,
            "row11.morris_resamples": 20,
        },
        "row11",
    )
    got = sa.study(basis(), p)
    assert got["status"] == "computed" and got["design_mode"] == sa.DESIGN_MODE
    assert got["one_at_a_time"] == {"status": "off"}
    m = got["morris"]
    assert m["status"] == "computed" and m["counts"]["points_attempted"] == 4 * 4
    rows = {r["id"]: r for r in m["factors"]}
    assert rows["capex"]["mu"] > 0 and rows["capex"]["mu_star"] >= abs(rows["capex"]["mu"])
    assert rows["opex"]["r_valid"] == 4
    assert rows["capex"]["low_value"]["value"] == 0.85
    assert rows["capex"]["mu_star_envelope"]["low"] is not None
    assert m["controls"]["morris_trajectories"]["tag"] == "user"
    assert any("not a share of variance" in x for x in m["limits"])


def test_morris_endpoints_are_the_declared_range() -> None:
    # u = 0 and u = 1 are the low and high: a one-factor screen's effects are the OAT swing
    # where the rescore is linear in the factor between them
    p = resolve(
        sa.PARAMS,
        {
            "row11.morris": True,
            "row11.sensitivity": True,
            "row11.factors": ["opex"],
            "row11.morris_levels": 2,
            "row11.morris_resamples": 0,
        },
        "row11",
    )
    got = sa.study(basis(), p)
    swing = got["factors"][0]["swing"]
    for e in got["morris"]["effects"]:
        assert abs(e["step"]) == 1.0  # p = 2: one step across the whole range
        assert e["ee"] == pytest.approx(swing, rel=1e-9)
