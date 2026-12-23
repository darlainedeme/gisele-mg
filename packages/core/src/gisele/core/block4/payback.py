"""A venture's discounted payback over its machine's catalogue life.

Simple payback stays the headline, 12 K / M months for a positive annual margin M. The discounted
figure is extra:

- the rate is the run's own real lens rate, the planner's or the investor's, as block 9 stored it;
  it is not the business owner's own cost of capital, which the tool does not model;
- the horizon is the machine's catalogue `lifetime_years`, not the project's 20 years;
- C(0) = -K and C(t) = -K + sum over y = 1..t of (CF_y - R_y) / (1 + r)^y, at year end,
  with a documented replacement R_y counted once in its year inside the life; no debt
  service, no salvage, and no new machine at the end of the life;
- the result is the first year-end at which C(t) reaches zero; or "does not pay back within
  catalogue life" with the remaining balance; or "not computable" with the missing fields.
  A later year that falls back below zero after the first crossing is flagged.

No I/O.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

PAID = "pays back"
NOT_WITHIN = "does not pay back within catalogue life"
NOT_COMPUTABLE = "not computable"
RATE_LABEL = (
    "at the run's {lens} rate, not the business owner's own cost of capital, which the tool "
    "does not model"
)


def _ok(x: float | None) -> bool:
    return x is not None and not isinstance(x, bool) and math.isfinite(float(x))


def discounted_payback(
    capex: float | None,
    annual_cash: float | None,
    rate: float | None,
    life_years: float | None,
    replacements: Mapping[int, float] | None = None,
) -> dict[str, Any]:
    """The discounted payback of a capital `capex` earning `annual_cash` a year at year end,
    discounted at the real `rate`, over `life_years` whole years."""
    missing = [
        name
        for name, v in (
            ("capex_usd", capex),
            ("margin_usd", annual_cash),
            ("rate", rate),
            ("lifetime_years", life_years),
        )
        if not _ok(v)
    ]
    if not missing and float(life_years or 0.0) < 1.0:
        missing.append("lifetime_years")
    if not missing and float(rate or 0.0) <= -1.0:
        missing.append("rate")
    if missing:
        return {"status": NOT_COMPUTABLE, "year": None, "missing": missing, "balances": []}
    k, cf, r = float(capex or 0.0), float(annual_cash or 0.0), float(rate or 0.0)
    horizon = math.floor(float(life_years or 0.0))
    rep = {int(y): float(v) for y, v in (replacements or {}).items() if 1 <= int(y) <= horizon}
    balance = -k
    balances = []
    first: int | None = None
    later_deficit = False
    for y in range(1, horizon + 1):
        balance += (cf - rep.get(y, 0.0)) / (1.0 + r) ** y
        balances.append(balance)
        if first is None and balance >= 0.0:
            first = y
        elif first is not None and balance < 0.0:
            later_deficit = True
    return {
        "status": PAID if first is not None else NOT_WITHIN,
        "year": first,
        "missing": [],
        "balances": balances,
        "remaining_usd": None if first is not None else -balance,
        "later_deficit": later_deficit,
        "rate": r,
        "horizon_years": horizon,
    }
