"""Exact financial inputs, explicit rates, no plant sizing."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, replace

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import BusinessInputs, _setup
from gisele.core.block9.rate_scenarios import (
    LATER_FINANCE,
    LATER_TRANCHE,
    PARAMS,
    _without_later_defaults,
    financial_basis,
    rate_scenarios,
    read_basis,
)
from gisele.core.types import Tag
from tests.core.test_block9 import TARIFF, _costs, _demand

# id, real rate, label, tag
CASES = [
    ("planner", 0.06, "Planner", "default"),
    ("flat", 0.10, "Flat rate", "default"),
    ("investor", 0.1206, "Investor", "default"),
    ("stress", 0.156, "Stress case", "default"),
]
RATES = [rate for _, rate, _, _ in CASES]


def _inputs(lens: str = "investor", tariff: float = TARIFF.household) -> BusinessInputs:
    return BusinessInputs(
        site_id="fixed-design",
        demand=_demand(),
        costs=_costs(),
        offer_tariff_usd_kwh=tariff,
        lens=lens,
    )


def _explicit(basis: bytes) -> list[dict]:
    """Every case by hand: both rates overridden, the tariff solved, the subsidy and the
    project NPV at the design's own tariff, all on the unchanged design."""
    tariff, demand, case = read_basis(basis)
    out = []
    for _, rate, _, _ in CASES:
        explicit = cf.with_changes(case, wacc_real=rate, social_rate_real=rate)
        solved = cf.solve_tariff(tariff, demand, explicit)
        out.append(
            {
                "cost_reflective": solved,
                "subsidy": cf.subsidy(tariff, demand, explicit, solved["tariff_usd_kwh"]),
                "project_npv_usd": cf.evaluate(tariff, demand, explicit)[1].npv_lens_usd,
            }
        )
    return out


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_the_explicit_cases_on_unchanged_inputs(lens: str, monkeypatch: pytest.MonkeyPatch) -> None:
    inp = _inputs(lens)
    s = _setup(inp)
    basis = financial_basis(inp)
    tariff, demand, case = read_basis(basis)
    assert tariff == s.tariff
    for name in ("households", "connections", "kwh_residential", "kwh_productive", "kwh_public"):
        np.testing.assert_array_equal(getattr(demand, name), getattr(inp.demand, name))
    for name in ("capex", "opex", "replacement"):
        np.testing.assert_array_equal(getattr(case.costs, name), getattr(s.case.costs, name))
    seen = []
    real = cf.solve_tariff

    def solve(t: cf.Tariff, d: cf.Demand, c: cf.Case) -> dict:
        seen.append((c.finance.wacc_real, c.finance.lens_rate))
        assert t == tariff
        assert c.costs is not None
        np.testing.assert_array_equal(c.costs.capex, case.costs.capex)
        np.testing.assert_array_equal(d.connections, demand.connections)
        return real(t, d, c)

    monkeypatch.setattr(cf, "solve_tariff", solve)
    out = rate_scenarios(basis)
    # each case sets both the WACC and the lens rate, on the planner lens too
    assert seen == [(r, r) for r in RATES]
    assert [(r["id"], r["rate_real"], r["label"], r["tag"]) for r in out["rows"]] == CASES
    monkeypatch.setattr(cf, "solve_tariff", real)
    for row, want in zip(out["rows"], _explicit(basis), strict=True):
        assert row["cost_reflective"] == want["cost_reflective"]
        assert row["subsidy"] == want["subsidy"]
        assert row["project_npv_usd"] == want["project_npv_usd"]
        assert row["wacc_real"] == row["lens_rate_real"] == row["rate_real"]
        assert row["subsidy"]["connections_year5"] == inp.demand.connections[4]
    assert out["tariff_usd_kwh"] == tariff.household
    assert out["connections_year5"] == inp.demand.connections[4]
    assert out["offer"] is None
    assert financial_basis(inp) == basis


def test_the_country_rate_is_empty_until_the_user_fills_it() -> None:
    basis = financial_basis(_inputs())
    empty = PARAMS["country_rate_real"]
    assert empty.value is None
    without = rate_scenarios(basis, basis, empty)
    assert without == rate_scenarios(basis, basis)
    filled = empty.model_copy(
        update={"value": 0.13, "tag": Tag.USER, "basis": "the regulator's 2025 determination"}
    )
    out = rate_scenarios(basis, basis, filled)
    for point, plain in ((out, without), (out["offer"], without["offer"])):
        # the filled rate only adds its own row, with the user's tag and source
        assert point["rows"][:-1] == plain["rows"]
        row = point["rows"][-1]
        assert (row["id"], row["rate_real"], row["label"]) == ("country", 0.13, "Your country rate")
        assert row["tag"] == "user"
        assert row["source"] == "the regulator's 2025 determination"


def test_the_offer_is_rescored_beside_the_affordable_design() -> None:
    affordable = financial_basis(_inputs(tariff=TARIFF.household))
    offer = financial_basis(_inputs(tariff=0.8 * TARIFF.household))
    out = rate_scenarios(affordable, offer)
    assert out["status"] == "computed"
    assert out["design_mode"] == "finance_only_fixed_design"
    assert out["tariff_usd_kwh"] == read_basis(affordable)[0].household
    assert out["offer"]["tariff_usd_kwh"] == read_basis(offer)[0].household
    assert out["offer"]["tariff_usd_kwh"] != out["tariff_usd_kwh"]
    assert out["offer"]["connections_year5"] == out["connections_year5"]
    for point, basis in ((out, affordable), (out["offer"], offer)):
        assert [(r["id"], r["rate_real"], r["label"], r["tag"]) for r in point["rows"]] == CASES
        for row, want in zip(point["rows"], _explicit(basis), strict=True):
            assert row["subsidy"] == want["subsidy"]
            assert row["cost_reflective"] == want["cost_reflective"]
            assert row["project_npv_usd"] == want["project_npv_usd"]
    # the offer's rows are its own: a lower tariff, a larger gap at every rate
    for a, o in zip(out["rows"], out["offer"]["rows"], strict=True):
        assert o["subsidy"]["gap_usd_kwh"] > a["subsidy"]["gap_usd_kwh"]


def test_an_offer_without_an_affordable_design_still_has_its_rows() -> None:
    out = rate_scenarios(None, financial_basis(_inputs()))
    assert out["status"] == "computed"
    assert out["rows"] == []
    assert out["tariff_usd_kwh"] is None and out["connections_year5"] is None
    assert [r["id"] for r in out["offer"]["rows"]] == [k for k, _, _, _ in CASES]


def test_signed_subsidies_and_no_demand_are_preserved() -> None:
    inp = _inputs(tariff=20.0)
    assert all(
        r["subsidy"]["pv_per_connection_usd"] < 0
        for r in rate_scenarios(financial_basis(inp))["rows"]
    )
    empty = replace(inp, demand=_demand(0.0))
    rows = rate_scenarios(financial_basis(empty))["rows"]
    assert len(rows) == len(CASES)
    assert all(r["cost_reflective"]["status"] == "not_viable" for r in rows)
    assert all(r["subsidy"]["pv_per_connection_usd"] is None for r in rows)
    # the NPV stays signed and finite with nothing sold: the capex at each case's rate
    assert all(math.isfinite(r["project_npv_usd"]) and r["project_npv_usd"] < 0 for r in rows)


MAIN_BASIS = {
    ("investor", 1.0): "d3fce6b1d11680c8",
    ("investor", 0.8): "db82c49d5492f2a1",
    ("planner", 1.0): "fb532e74b89ee18b",
    ("planner", 0.8): "3b836cf84bfa28b7",
}


@pytest.mark.parametrize(("lens", "share"), sorted(MAIN_BASIS))
def test_the_sidecar_keeps_main_bytes_at_the_defaults(lens: str, share: float) -> None:
    inp = _inputs(lens, share * TARIFF.household)
    basis = financial_basis(inp)
    assert hashlib.sha256(basis).hexdigest()[:16] == MAIN_BASIS[(lens, share)]
    # and its finance reads back as the run evaluated it, the left-out fields at their defaults
    assert read_basis(basis)[2].finance == _setup(inp).case.finance


def test_a_later_field_away_from_its_default_is_kept_and_read_back() -> None:
    case = _setup(_inputs()).case
    f = case.finance
    moved = replace(
        case,
        finance=replace(
            f,
            tranches=(replace(f.tranches[0], currency="local"),),
            sculpted_service_usd=(0.0, 10.0, 12.5),
            dsra_months=6.0,
            capitalised_years=2,
        ),
    )
    raw = json.loads(financial_basis(_inputs()))
    raw["case"] = _without_later_defaults(asdict(moved))
    kept = raw["case"]["finance"]
    assert kept["dsra_months"] == 6.0 and list(kept["sculpted_service_usd"]) == [0.0, 10.0, 12.5]
    assert kept["tranches"][0]["currency"] == "local"
    back = read_basis(json.dumps(raw, default=lambda x: x.tolist()).encode())[2]
    assert back.finance.sculpted_service_usd == (0.0, 10.0, 12.5)
    assert back.finance.dsra_months == 6.0 and back.finance.tranches[0].currency == "local"
    assert kept["capitalised_years"] == 2 and back.finance.capitalised_years == 2
    # at the defaults the three are left out, and read back as the defaults
    lean = _without_later_defaults(asdict(case))["finance"]
    assert not set(LATER_FINANCE) & set(lean)
    assert not set(LATER_TRANCHE) & set(lean["tranches"][0])


def test_versions() -> None:
    from gisele.core.block9.loop import AFFORDABILITY_VERSION
    from gisele.core.block9.rate_scenarios import CODE_VERSION

    assert CODE_VERSION == "block9_rates/6"
    assert AFFORDABILITY_VERSION == "affordability/37"
