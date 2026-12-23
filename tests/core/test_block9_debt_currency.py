"""Loans by currency (`finance.debt_currency`, hard by default).

`local` services the debt in local currency at the country table's real local lending rate,
refused with a note and kept hard where the country has none (every country today);
`hard_hedged` adds the hedge's priced cost, `finance.hedge_cost_points` (a placeholder), to
the hard-currency rate. When either is on, the legacy hedge toggle is ignored with a note.
The public model carries no debt under any value."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core import finance
from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import _finance, debt_terms, run_business
from tests.core.test_block9 import _inputs

KD, D, T = 0.08, 0.6, 0.32  # the test inputs' debt rate, debt share and tax
# block 9's debt terms, as `_finance` reads them
P9 = {
    "debt_tenor_years": 10,
    "debt_grace_years": 2,
    "dscr_covenant": 1.3,
    "working_capital_share": 0.0,
    "regulatory_life_years": 20,
}


def _country(**extra: str) -> dict[str, Any]:
    base: dict[str, Any] = dict(_inputs().country)  # type: ignore[attr-defined]
    return {**base, **extra}


def _run(**kw: object) -> dict[str, Any]:
    out: dict[str, Any] = run_business(_inputs(**kw)).model_dump(mode="json")  # type: ignore[arg-type]
    return out


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_the_switch_and_the_hedge_cost_are_declared() -> None:
    assert finance.PARAMS["debt_currency"].value == "hard"
    assert {c for c, _ in finance.PARAMS["debt_currency"].choices} == {
        "hard",
        "local",
        "hard_hedged",
    }
    assert finance.PARAMS["hedge_cost_points"].basis.startswith("placeholder (D)")


def test_hard_is_mains_bytes_and_the_record_stays_out() -> None:
    plain = _run()
    assert _same(plain, _run(debt_currency="hard"))
    assert "debt_currency" not in plain["toggles"]


def test_local_without_a_rate_refuses_with_the_note_and_runs_hard() -> None:
    plain = _run()
    refused = _run(debt_currency="local")
    rec = refused["toggles"].pop("debt_currency")
    assert rec["used"] == "hard" and "refused" in rec["note"]
    assert _same(plain, refused)


def test_local_with_a_rate_is_level_in_local_currency_and_leaves_the_open_position() -> None:
    inp = _inputs(debt_currency="local", country=_country(local_lending_rate_real="0.10"))
    f = _finance(inp, P9, "private_local")  # type: ignore[arg-type]
    assert f.tranches[0].currency == "local" and f.tranches[0].rate_real == 0.10
    # the WACC moves by the debt's share of the rate's change, after tax
    hard = _finance(_inputs(), P9, "private_local")  # type: ignore[arg-type]
    assert f.wacc_real - hard.wacc_real == pytest.approx(D * (0.10 - KD) * (1 - T))
    loc = _run(debt_currency="local", country=_country(local_lending_rate_real="0.10"))
    assert loc["toggles"]["debt_currency"]["used"] == "local"
    plain = _run()
    # the net open position no longer carries the debt service
    hard_np = np.asarray(plain["currency"]["net_open_position_usd"])
    loc_np = np.asarray(loc["currency"]["net_open_position_usd"])
    assert (loc_np <= hard_np + 0.01).all() and (hard_np - loc_np).sum() > 0


def test_a_local_tranche_is_serviced_level_in_local_currency() -> None:
    tr = cf.Tranche(share=1.0, rate_real=0.10, tenor=10, grace=2, currency="local")
    s = cf.debt_schedule(1_000_000.0, (tr,), 0.05, 20)
    service = s["interest"] + s["principal"]
    # interest only through the grace, then a level annuity to the end of the tenor
    assert service[3:11] == pytest.approx(np.full(8, service[3]))
    assert service[11:].sum() == 0.0


def test_hard_hedged_adds_exactly_the_hedge_cost_to_the_rate() -> None:
    inp: Any = _inputs(debt_currency="hard_hedged", hedge_cost_points=0.05)
    used, rate, rec = debt_terms(inp, "private_local", KD)
    assert used == "hard_hedged" and rate == pytest.approx(KD + 0.05)
    assert rec is not None and rec["hedge_cost_points"] == 0.05
    hedged = _run(debt_currency="hard_hedged", hedge_cost_points=0.05)
    assert hedged["toggles"]["debt_currency"]["rate_real"] == pytest.approx(KD + 0.05)


def test_the_legacy_hedge_toggle_works_with_hard_and_is_ignored_otherwise() -> None:
    a = {"block9.toggles": ["hedge"]}
    plain, toggled = _run(), _run(assumptions=a)
    assert toggled["metrics"] != plain["metrics"]  # hard: the toggle works as today
    hedged = _run(debt_currency="hard_hedged", hedge_cost_points=0.05)
    both = _run(debt_currency="hard_hedged", hedge_cost_points=0.05, assumptions=a)
    assert "ignored" in both["toggles"]["debt_currency"]["legacy_hedge_toggle"]
    assert both["metrics"] == hedged["metrics"]


def test_the_public_model_carries_no_debt_under_any_value() -> None:
    a = {"block9.operating_model": "public"}
    base = _run(assumptions=a)
    for value in ("local", "hard_hedged"):
        r = _run(
            assumptions=a,
            debt_currency=value,
            hedge_cost_points=0.05,
            country=_country(local_lending_rate_real="0.10"),
        )
        assert "debt_currency" not in r["toggles"]
        assert r["metrics"] == base["metrics"]


def test_project_finance_refuses_a_local_tranche_and_keeps_its_schedule() -> None:
    """Two rules meet: a loan sculpted in local currency is not modelled, so the
    structure's record says so and the run keeps the debt currency's own schedule."""
    kw: dict[str, Any] = {
        "offer_tariff_usd_kwh": 1.0,
        "debt_currency": "local",
        "country": _country(local_lending_rate_real="0.10"),
    }
    local = _run(**kw)
    both = _run(assumptions={"block9.finance_structure": "project"}, **kw)
    rec = both["toggles"]["finance_structure"]
    assert rec["status"] == "not_computed" and "local-currency debt" in rec["note"]
    assert both["toggles"]["debt_currency"]["used"] == "local"
    assert both["metrics"] == local["metrics"]
