"""An appliance contract's cash, counted once.

For an explicitly amortising loan only: the deposit is K d, the principal L = K (1 - d), and the
instalment A = L j / (1 - (1 + j)^-n), or L / n at j = 0. The deposit, the principal and each
instalment are counted once; debt principal is cash, not an operating expense. Pure; no I/O.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Schedule:
    capital: float
    deposit: float
    principal: float
    rate: float  # per period
    payments: tuple[float, ...]

    @property
    def interest(self) -> float:
        return sum(self.payments) - self.principal


def instalments(capital: float, deposit_share: float, rate: float, periods: int) -> Schedule:
    """The amortising schedule of a machine bought for `capital` with a deposit share, at a
    per-period rate over `periods` equal instalments."""
    if not (math.isfinite(capital) and capital >= 0.0):
        raise ValueError(f"capital must be finite and non-negative, got {capital}")
    if not 0.0 <= deposit_share <= 1.0:
        raise ValueError(f"the deposit share must lie in [0, 1], got {deposit_share}")
    if not (math.isfinite(rate) and rate > -1.0):
        raise ValueError(f"the rate must be finite and above -1, got {rate}")
    if periods < 1:
        raise ValueError(f"at least one instalment, got {periods}")
    deposit = capital * deposit_share
    principal = capital - deposit
    if rate == 0.0:
        a = principal / periods
    else:
        a = principal * rate / (1.0 - (1.0 + rate) ** (-periods))
    return Schedule(capital, deposit, principal, rate, (a,) * periods)
