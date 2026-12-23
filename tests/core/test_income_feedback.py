"""Ownership, monthly cash, the lag, and the one-pass residual."""

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core.block3 import income, model
from gisele.core.block3.demand import DemandInputs, run_demand
from tests.core.test_block3 import _village


def test_owned_units_and_every_skipped_kind() -> None:
    buildings = _village(12)
    cases = [{"activity_id": "positive", "margin_usd": 1200, "parts": {"kind": "venture"}}]
    for kind in ("service", "dryer", "anchor", "public"):
        cases.append({"activity_id": kind, "margin_usd": None, "parts": {"kind": kind}})
    cases += [
        {"activity_id": "zero", "margin_usd": 0, "parts": {"kind": "venture"}},
        {"activity_id": "loss", "margin_usd": -120, "parts": {"kind": "venture"}},
    ]

    def load(act: str, bid: str = "b0003", status: str = "candidate_v2") -> dict[str, Any]:
        return {"type_id": act, "building_id": bid, "status": status}

    loads = [
        load("positive"),
        load("positive", status="existing"),
        *[load(k) for k in ("service", "dryer", "anchor", "public", "zero", "loss")],
        load("positive", "b0000"),
        load("positive", "missing"),
        load("positive", status="expected"),
        load("missing"),
    ]
    monthly, skipped = income.additions(buildings, loads, {"cases": cases}, 0.10)
    assert monthly == {"b0003": 20.0}  # two units, 0.10 * 1200 / 12 each
    assert skipped == {
        "not_in_run": 1,
        "non_residential": 2,
        "no_household": 0,
        "no_case": 1,
        "service": 1,
        "dryer": 1,
        "anchor": 1,
        "public": 1,
        "no_margin": 0,
        "non_positive_margin": 2,
    }
    assert income.additions(buildings, loads, {"cases": cases}, 0)[0] == {}


def test_only_the_monthly_draw_changes_and_first_year_is_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draws: list[np.ndarray] = []
    original = model.draw_monthly_wtp

    def capture(*args: Any, **kwargs: Any) -> np.ndarray:
        value = original(*args, **kwargs)
        draws.append(value.copy())
        return value

    monkeypatch.setattr(model, "draw_monthly_wtp", capture)
    inp = DemandInputs(
        site_id="s",
        aoi_hash="h",
        buildings=_village(25, public=0),
        offer=model.Offer(tariff_usd_per_kwh=0.9, connection_fee_usd=0),
        draws=16,
        curves=False,
    )
    first = run_demand(inp)
    budgets = {"b0005": 10.0}
    seen: list[np.ndarray] = []
    from gisele.core.block3 import demand

    decide = demand._decide_draws

    def decision(*args: Any, **kwargs: Any) -> Any:
        seen.append(args[2].copy())
        return decide(*args, **kwargs)

    monkeypatch.setattr(demand, "_decide_draws", decision)
    second = run_demand(replace(inp, income_monthly={"central": budgets}))
    np.testing.assert_array_equal(draws[0], draws[1])
    # The added amount belongs to slot zero of b0005. Every other slot is unchanged.
    diff = seen[1] - seen[0]
    slot = int(np.sum(inp.buildings.column("households")[:5] + 1))
    expected = np.zeros_like(diff)
    expected[:, slot] = 10.0
    np.testing.assert_allclose(diff, expected, atol=2e-14, rtol=0)
    others = np.arange(diff.shape[1]) != slot
    np.testing.assert_array_equal(seen[1][:, others], seen[0][:, others])
    a, b = first.bundles["central"], second.bundles["central"]
    assert a.by_year[0] == b.by_year[0]
    np.testing.assert_array_equal(
        first.draws["central"]["connected"][:, 0], second.draws["central"]["connected"][:, 0]
    )
    assert a.daily_profile_kw["year1_p50"] == b.daily_profile_kw["year1_p50"]
    # A zero share takes exactly the original path, including every array and output byte:
    # no additions at all, or none for this bundle (the low bundle's share is 0)
    for none in ({}, {"central": {}}, {"low": budgets}):
        zero = run_demand(replace(inp, income_monthly=none))
        assert first.model_dump_json() == zero.model_dump_json()
        for key in first.draws["central"]:
            np.testing.assert_array_equal(first.draws["central"][key], zero.draws["central"][key])


def test_each_bundle_reads_only_its_own_additions() -> None:
    inp = DemandInputs(
        site_id="s",
        aoi_hash="h",
        buildings=_village(80, public=0),
        offer=model.Offer(tariff_usd_per_kwh=0.9, connection_fee_usd=0),
        bundles=("low", "central"),
        draws=16,
        curves=False,
    )
    first = run_demand(inp)
    budgets = {f"b{i:04d}": 1000.0 for i in range(40)}
    second = run_demand(replace(inp, income_monthly={"low": {}, "central": budgets}))
    assert first.bundles["low"] == second.bundles["low"]
    for key in first.draws["low"]:
        np.testing.assert_array_equal(first.draws["low"][key], second.draws["low"][key])
    assert first.bundles["central"].by_year[0] == second.bundles["central"].by_year[0]
    assert first.bundles["central"].by_year[4] != second.bundles["central"].by_year[4]


@pytest.mark.parametrize(("delta", "flag"), [(0, False), (1, False), (2, True)])
def test_residual_threshold_is_strictly_above_one_percent(delta: int, flag: bool) -> None:
    def result(n: int) -> dict[str, Any]:
        return {
            "bundles": {
                "central": {
                    "by_year": [
                        {"year": 5, "connected": {"p50": n}, "connection_share": {"p50": n / 200}}
                    ]
                }
            }
        }

    row = income.comparison(result(100), result(100 + delta))[0]
    assert row["residual_share"] == delta / 100
    assert row["above_one_percent"] is flag


def test_large_owned_margins_move_real_demand_above_one_percent() -> None:
    buildings = _village(80, public=0)
    inp = DemandInputs(
        site_id="s",
        aoi_hash="h",
        buildings=buildings,
        offer=model.Offer(tariff_usd_per_kwh=0.9, connection_fee_usd=0),
        draws=16,
        curves=False,
    )
    first = run_demand(inp)
    monthly, _ = income.additions(
        buildings,
        [
            {"type_id": "venture", "building_id": f"b{i:04d}", "status": "existing"}
            for i in range(40)
        ],
        {"cases": [{"activity_id": "venture", "margin_usd": 120000, "parts": {"kind": "venture"}}]},
        0.10,
    )
    second = run_demand(replace(inp, income_monthly={"central": monthly}))
    rows = income.comparison(first.model_dump(mode="json"), second.model_dump(mode="json"))
    assert rows[0]["connections_delta"] == 0
    assert rows[4]["residual_share"] > 0.01
    assert rows[4]["note"] == "one pass does not settle it"
