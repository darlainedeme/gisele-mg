"""The two VAT and revenue settings, on tagged placeholders.

The defaults keep both at today's values: model revenue is collected (`ws07.revenue_basis`), and VAT
recovery stays 0 (`ws07.vat_recoverable_share`). "These are accounting settings, not tax
entitlements. The reported conditional VAT deduction must not become an automatic refund or apply to
the whole block 8 adder." So:

- `vat_recoverable_share` takes that share of block 8's VAT out of the capex and the replacements,
  never the duty, and only for an operator that pays them (the public model already pays neither).
- `revenue_basis` `billed` books revenue as billed and the part never collected as a loss
  beside it. The cash, the tax and every metric are the collected basis's, since the loss
  is deductible as it is written off; only the record shows the two lines.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import numpy as np

from gisele.core.block9 import cashflow as cf
from gisele.core.params import Param, param, resolve, values

SOURCE = "docs/methods/11-business-model.md"
BASES = (
    ("collected", "Collected, as today"),
    ("billed", "Billed, with the uncollected part as a loss"),
)
PARAMS: dict[str, Param] = {
    "vat_recoverable_share": param(
        0.0,
        "share",
        f"placeholder (D): {SOURCE}, VAT recovery stays 0; the share of block 8's VAT "
        "on the capex and the replacements the operator recovers through its returns, never "
        "the duty and never the public model's",
    ),
    "revenue_basis": param(
        "collected",
        None,
        f"{SOURCE}: model revenue is collected, as today; billed shows the billed "
        "revenue and the uncollected part beside it, the cash unchanged",
        choices=BASES,
    ),
}


def settings(assumptions: Mapping[str, Any] | None) -> dict[str, Any]:
    return values(resolve(PARAMS, assumptions, "ws07"))


def recover(
    costs: cf.Costs, model: str, share: float, vat_share_of_capex: float
) -> tuple[cf.Costs, dict[str, Any] | None]:
    """The costs with the recovered VAT taken out, and its record; unchanged, with no
    record, at a share of 0, for the public model, or where block 8 charged no VAT."""
    if share <= 0 or model == "public" or vat_share_of_capex <= 0:
        return costs, None
    share = min(float(share), 1.0)
    keep = 1.0 - share * float(vat_share_of_capex)
    out = replace(costs, capex=costs.capex * keep, replacement=costs.replacement * keep)
    record = {
        "share": round(share, 6),
        "vat_share_of_capex": round(float(vat_share_of_capex), 6),
        "recovered_capex_usd": round(float(np.sum(costs.capex - out.capex)), 2),
        "recovered_replacement_usd": round(float(np.sum(costs.replacement - out.replacement)), 2),
        "rule": "the share of block 8's VAT on the capex and the replacements, in the years "
        "they are spent; the duty is never recovered",
        "tag": "user",
        "source": f"{SOURCE}",
    }
    return out, record


def billed(
    tariff: cf.Tariff, demand: cf.Demand, case: cf.Case, collected: cf.Annual
) -> dict[str, Any]:
    """Revenue as billed, with the uncollected part beside it, real USD by year 0..H."""
    full = replace(case.collection, household=1.0, productive=1.0, public=1.0)
    a = cf.evaluate(tariff, demand, replace(case, collection=full))[0]
    bill = np.asarray(a.real["revenue"], dtype=np.float64)
    got = np.asarray(collected.real["revenue"], dtype=np.float64)
    return {
        "basis": "billed",
        "billed_usd_real": [round(float(x), 2) for x in bill],
        "uncollected_usd_real": [round(float(x), 2) for x in bill - got],
        "collected_usd_real": [round(float(x), 2) for x in got],
        "rule": "billed at the collection rates of 1, the uncollected part a loss written off "
        "in its year; the cash, the tax and the metrics are the collected basis's",
        "source": f"{SOURCE}",
    }
