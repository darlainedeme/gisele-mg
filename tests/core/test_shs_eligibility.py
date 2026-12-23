"""Exact legacy bytes, missing evidence, and one established service."""

from __future__ import annotations

import csv
import io
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from gisele.core.block9 import grid, shs
from gisele.core.block9.model import PARAMS, _setup, run_business
from gisele.core.costs import apply_edits, apply_mode, parse_catalogue
from tests.core.test_block9 import _inputs
from tests.fixtures.same import assert_same

BASELINE = Path(__file__).parents[1] / "fixtures" / "shs_eligibility_off.json"
RELEASE_OFF = {"block9.grid_comparison_same_basis": False, "block9.residual_value": False}


def facts(watts: float = 50, kwh: float = 6) -> dict[str, Any]:
    return {
        "product_revision": "synthetic-v1",
        "source": "synthetic product test, no production product claim",
        "price_basis": "cash",
        "output": "AC",
        "continuous_power_w": 80,
        "usable_storage_wh": 400,
        "service_tests": [
            {
                "service_w": watts,
                "kwh_month": kwh,
                "delivered_kwh_month": kwh,
                "checks": {
                    name: {
                        "status": "pass",
                        "source": "synthetic test",
                        "note": "passes the declared reference service in this test",
                    }
                    for name in shs.CHECKS
                },
            }
        ],
    }


def catalogue() -> str:
    """A kit's label deliberately differs from the service it establishes."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "category",
            "item",
            "unit",
            "bought",
            "low",
            "central",
            "high",
            "status",
            "source_to_check",
            "notes",
            "product_facts",
        ]
    )
    writer.writerow(
        [
            "shs_kit_200",
            "shs",
            "Synthetic kit",
            "USD/kit",
            "imported",
            650,
            700,
            750,
            "synthetic",
            "test only",
            "not a product price",
            json.dumps(facts()),
        ]
    )
    return buf.getvalue()


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_off_changes_nothing(lens: str) -> None:
    assert PARAMS["shs_eligibility"].value is False
    before = json.loads(BASELINE.read_text())[lens]
    for assumptions in (None, {"block9.shs_eligibility": False}):
        result = run_business(
            _inputs(500.0, lens=lens, assumptions={**RELEASE_OFF, **(assumptions or {})})
        )
        # every computed value and stored field but the code version
        assert_same(result.model_dump(mode="json", exclude={"code_version"}), before)


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_missing_facts_leave_every_kit_unestablished(lens: str) -> None:
    inp = _inputs(500.0, lens=lens, assumptions={"block9.shs_eligibility": True})
    out = run_business(inp)
    gc = out.grid_comparison
    assert all(c["status"] == "not established" for r in gc["shs_eligibility"] for c in r["kits"])
    assert all(r["per_household_usd"] is None for r in gc["shs_eligibility"])
    assert gc["options"]["shs"]["kit_usd"] is None
    assert gc["options"]["shs"]["per_household_usd"] is None
    assert gc["chart"]["shs_per_household_usd"] is None
    assert all(r["shs_usd"] is None for r in gc["table"])
    assert out.portfolio_row["shs_per_household_usd"] is None
    bench = next(b for b in out.benchmarks if b["benchmark"] == "solar_home_system")
    assert len(bench["rows"]) == len(inp.service_levels)
    assert all(r["kit_usd"] is None and r["cheaper"] is None for r in bench["rows"])


def test_catalogue_facts_establish_only_the_exact_service_at_the_catalogue_price() -> None:
    rows = parse_catalogue(catalogue())
    rows = apply_edits(rows, {"catalogue.shs_kit_200": 710})
    assert apply_mode(rows, "current_v5_0147", "")["shs_kit_200"].product_facts == facts()
    inp = _inputs(
        500.0,
        assumptions={"block9.shs_eligibility": True},
        service_levels=((50, 6), (50, 6.1), (100, 15.2)),
        shs_product_facts={rid: r.product_facts for rid, r in rows.items()},
    )
    inp.catalogue = {**inp.catalogue, **{rid: r.central for rid, r in rows.items()}}
    out = run_business(inp)
    option = out.grid_comparison["options"]["shs"]
    assert option["kit_row"] == "shs_kit_200" and option["kit_usd"] == 710
    rate = _setup(inp).case.finance.wacc_real
    pv = round(sum(710 / (1 + rate) ** y for y in range(0, inp.demand.years, 5)), 2)
    assert option["per_household_usd"] == pv
    matrix = out.grid_comparison["shs_eligibility"]
    assert matrix[0]["per_household_usd"] == pv
    assert all(r["per_household_usd"] is None for r in matrix[1:])
    assert out.portfolio_row["shs_per_household_usd"] == pv
    bench = next(b for b in out.benchmarks if b["benchmark"] == "solar_home_system")["rows"]
    assert bench[0]["kit_usd"] == 710
    assert all(r["status"] == "not established" and r["kit_usd"] is None for r in bench[1:])
    inp.grid = deepcopy(inp.grid)
    inp.grid.service_w, inp.grid.service_kwh_month = 100, 15.2
    assert grid.compare(inp.grid, _setup(inp), inp)["options"]["shs"]["kit_usd"] is None


@pytest.mark.parametrize(
    "missing",
    [
        "product_revision",
        "source",
        "price_basis",
        "output",
        "continuous_power_w",
        "usable_storage_wh",
        "service_tests",
    ],
)
def test_each_missing_product_fact_prevents_establishment(missing: str) -> None:
    product = facts()
    product.pop(missing)
    assert (
        shs.matrix([(50, 6)], {"shs_kit_200": product})[0]["kits"][2]["status"] == "not established"
    )


@pytest.mark.parametrize("check", shs.CHECKS)
def test_each_service_check_is_independent(check: str) -> None:
    for status in ("fail", "not established", None):
        product = facts()
        checks = product["service_tests"][0]["checks"]
        if status is None:
            checks.pop(check)
        else:
            checks[check]["status"] = status
        cell = shs.matrix([(50, 6)], {"shs_kit_200": product})[0]["kits"][2]
        assert cell["status"] == ("fail" if status == "fail" else "not established")


def test_energy_or_power_cannot_be_waived_by_passing_assessments() -> None:
    for field, value in (("continuous_power_w", 49), ("delivered_kwh_month", 5.9)):
        product = facts()
        if field == "continuous_power_w":
            product[field] = value
        else:
            product["service_tests"][0][field] = value
        assert shs.matrix([(50, 6)], {"shs_kit_200": product})[0]["kits"][2]["status"] == "fail"


def test_no_price_fallback_and_cheapest_passing_kit() -> None:
    row = shs.matrix([(50, 6)], {rid: facts() for rid in shs.KITS})[0]
    assert shs.established(row, {}) is None
    assert shs.established(row, {"shs_kit_100": 321, "shs_kit_200": 210}) == "shs_kit_200"


@pytest.mark.parametrize(("basis", "uplift"), [("cash", 1.6), ("payg_total", 1.0)])
def test_the_payg_uplift_applies_to_a_cash_price_only(basis: str, uplift: float) -> None:
    """A kit's price is cash or a PAYG total; the uplift turns a cash price into PAYG payments and
    leaves a PAYG total as it is (a USD 90 PAYG price stays USD 90)."""
    product = {**facts(), "price_basis": basis}
    assert shs.matrix([(50, 6)], {"shs_kit_200": product})[0]["kits"][2]["price_basis"] == basis
    inp = _inputs(
        500.0,
        assumptions={"block9.shs_eligibility": True},
        service_levels=((50, 6),),
        shs_product_facts={"shs_kit_200": product},
    )
    inp.catalogue = {**inp.catalogue, "shs_kit_200": 90.0, "shs_payg_uplift": 1.6}
    out = run_business(inp)
    row = next(b for b in out.benchmarks if b["benchmark"] == "solar_home_system")["rows"][0]
    life = float(inp.catalogue.get("life_shs", 5.0))
    assert row["status"] == "established" and row["price_basis"] == basis
    assert row["payg_monthly_usd"] == round(90.0 * uplift / (life * 12.0), 2)


def test_a_kit_without_a_price_basis_is_not_established() -> None:
    product = facts()
    product.pop("price_basis")
    assert shs.matrix([(50, 6)], {"shs_kit_200": product})[0]["kits"][2]["status"] == (
        "not established"
    )
