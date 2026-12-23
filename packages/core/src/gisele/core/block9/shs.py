"""Evidence for an exact reference service and product revision, never Wp as load W.

The optional cost-catalogue product_facts column is JSON. No production catalogue has these facts
yet.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

KITS = ("shs_kit_50", "shs_kit_100", "shs_kit_200")
CHECKS = (
    "load",
    "energy",
    "hours",
    "evening",
    "planned_outages",
    "unplanned_outages",
    "voltage",
    "resource",
    "reliability",
    "output_compatibility",
)


class Evidence(BaseModel):
    status: Literal["pass", "fail", "not established"]
    source: str = Field(min_length=1)
    note: str = Field(min_length=1)


class ServiceTest(BaseModel):
    service_w: float = Field(gt=0, allow_inf_nan=False)
    kwh_month: float = Field(gt=0, allow_inf_nan=False)
    delivered_kwh_month: float = Field(ge=0, allow_inf_nan=False)
    checks: dict[str, Evidence]


class ProductFacts(BaseModel):
    product_revision: str = Field(min_length=1)
    source: str = Field(min_length=1)
    # what the catalogue price is: a cash price, or the total paid over a PAYG plan: required, so a
    # kit without it is not established; block 9's shs_payg_uplift applies to cash prices only
    price_basis: Literal["cash", "payg_total"]
    output: Literal["AC", "DC"]
    continuous_power_w: float = Field(gt=0, allow_inf_nan=False)
    usable_storage_wh: float = Field(gt=0, allow_inf_nan=False)
    service_tests: list[ServiceTest]


def matrix(levels: Sequence[tuple[float, float]], facts: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for watts, kwh in levels:
        cells = []
        for rid in KITS:
            cell: dict[str, Any] = {"kit_row": rid, "status": "not established"}
            try:
                product = ProductFacts.model_validate(facts.get(rid))
            except ValidationError:
                cells.append(cell)
                continue
            cell.update(
                product_revision=product.product_revision,
                source=product.source,
                price_basis=product.price_basis,
            )
            tests = [t for t in product.service_tests if (t.service_w, t.kwh_month) == (watts, kwh)]
            if len(tests) == 1:
                test = tests[0]
                cell["checks"] = {k: v.model_dump() for k, v in test.checks.items()}
                if all(k in test.checks for k in CHECKS):
                    statuses = [test.checks[k].status for k in CHECKS]
                    if "not established" not in statuses:
                        cell["status"] = (
                            "pass"
                            if all(s == "pass" for s in statuses)
                            and product.continuous_power_w >= watts
                            and test.delivered_kwh_month >= kwh
                            else "fail"
                        )
            cells.append(cell)
        rows.append({"service_w": watts, "kwh_month": kwh, "kits": cells})
    return rows


def established(row: Mapping[str, Any], catalogue: Mapping[str, float]) -> str | None:
    """Least-cost passing kit, with its actual catalogue price, no price fallback."""
    import math

    candidates = [
        c["kit_row"]
        for c in row["kits"]
        if c["status"] == "pass"
        and c["kit_row"] in catalogue
        and math.isfinite(catalogue[c["kit_row"]])
        and catalogue[c["kit_row"]] >= 0
    ]
    return min(candidates, key=lambda rid: (catalogue[rid], rid)) if candidates else None
