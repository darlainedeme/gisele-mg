"""The shared quantile routine.

Each result carries its estimator's id and this module's version, so a later change of a display
default can never silently change a loan test's estimator.

Estimators:

- `type7`, the equal-weight default (a D compatibility choice): sort the values, h = (n - 1) q
  counted from zero (the same as Hyndman and Fan's type 7, h = 1 + (n - 1) q counted from one, and
  numpy's default "linear"), and interpolate between the bracketing order statistics. q = 0 and q =
  1 are the minimum and the maximum exactly.
- `left_inverse`, the equal-weight empirical inverse: the smallest x with F(x) >= q. It is the
  pooling convention for a covenant test, named here so that such a test keeps it.
- `weighted_inverse`, the generalised inverse of F_w(x) = sum_j w_j 1(y_j <= x) / sum_j w_j:
  the smallest y with F_w(y) >= q. Weights must be finite and non-negative with a positive
  total; they are normalised. Unweighted interpolation is never applied to weighted data.

An energy yield's P_p is the threshold exceeded with probability p, the quantile at q = 1 - p, so
P99 <= P90 <= P50. A value that is not finite, or an empty sample, is refused with ValueError: a
failed point is never a number.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import NormalDist

import numpy as np

# 1: type 7, the left inverse and the weighted inverse, each result with its estimator id
QUANTILES_VERSION = "quantiles/1"
# a correlation matrix whose smallest eigenvalue is above minus this is taken as positive
# semidefinite (a D numerical tolerance)
PSD_TOLERANCE = 1e-12
# the generalised inverse's comparison allows this much rounding in a cumulative sum of
# normalised weights (a D implementation control, not a statistical choice)
CUM_TOLERANCE = 1e-12


class Estimator(StrEnum):
    TYPE7 = "type7"
    LEFT_INVERSE = "left_inverse"
    WEIGHTED_INVERSE = "weighted_inverse"


RULES: dict[Estimator, str] = {
    Estimator.TYPE7: (
        "sorted values, h = (n - 1) q from zero, linear between the bracketing order "
        "statistics (Hyndman and Fan type 7, numpy's linear)"
    ),
    Estimator.LEFT_INVERSE: "the smallest value with an empirical F(x) >= q, equal weights",
    Estimator.WEIGHTED_INVERSE: (
        "the smallest value with F_w(x) = sum w_j 1(y_j <= x) / sum w_j >= q, weights normalised"
    ),
}


@dataclass(frozen=True)
class Quantile:
    """One quantile with what it was computed by."""

    q: float
    value: float
    estimator: str
    n: int
    version: str = QUANTILES_VERSION


def _sample(values: Sequence[float] | np.ndarray) -> np.ndarray:
    xs = np.asarray(values, dtype=np.float64).ravel()
    if xs.size == 0:
        raise ValueError("no value to take a quantile of")
    if not np.all(np.isfinite(xs)):
        raise ValueError("a value is not finite: a failed point is never a number")
    return xs


def quantile(
    values: Sequence[float] | np.ndarray,
    q: float,
    estimator: Estimator | str = Estimator.TYPE7,
    weights: Sequence[float] | np.ndarray | None = None,
) -> Quantile:
    """The non-exceedance quantile Q(q) of `values` by the named estimator."""
    est = Estimator(estimator)
    if not (0.0 <= q <= 1.0) or math.isnan(q):
        raise ValueError(f"q must be within 0 and 1, not {q}")
    xs = _sample(values)
    n = int(xs.size)
    if est is Estimator.WEIGHTED_INVERSE:
        if weights is None:
            raise ValueError("the weighted inverse needs weights")
        w = np.asarray(weights, dtype=np.float64).ravel()
        if w.size != n:
            raise ValueError(f"{w.size} weights for {n} values")
        if not np.all(np.isfinite(w)) or np.any(w < 0):
            raise ValueError("weights must be finite and non-negative")
        total = float(w.sum())
        if total <= 0:
            raise ValueError("weights must have a positive total")
        order = np.argsort(xs, kind="stable")
        cum = np.cumsum(w[order] / total)
        i = int(np.argmax(cum >= q - CUM_TOLERANCE))
        return Quantile(q, float(xs[order][i]), est.value, n)
    if weights is not None:
        raise ValueError(f"{est.value} takes no weights; use the weighted inverse")
    xs = np.sort(xs)
    if est is Estimator.LEFT_INVERSE:
        k = max(math.ceil(n * q - CUM_TOLERANCE), 1)
        return Quantile(q, float(xs[k - 1]), est.value, n)
    h = (n - 1) * q
    lo = math.floor(h)
    if lo >= n - 1:
        return Quantile(q, float(xs[-1]), est.value, n)
    frac = h - lo
    value = float(xs[lo]) if frac == 0 else float(xs[lo] + frac * (xs[lo + 1] - xs[lo]))
    return Quantile(q, value, est.value, n)


def exceedance(
    values: Sequence[float] | np.ndarray,
    p: float,
    estimator: Estimator | str = Estimator.TYPE7,
    weights: Sequence[float] | np.ndarray | None = None,
) -> Quantile:
    """P_p, the value exceeded with probability p: the quantile at q = 1 - p."""
    return quantile(values, round(1.0 - p, 12), estimator, weights)


def short_record(n: int, p: float) -> bool:
    """Not a sufficiency theorem."""
    return n * (1.0 - p) < 1.0 - CUM_TOLERANCE


def sample_sd(values: Sequence[float] | np.ndarray) -> float:
    """The sample standard deviation (n - 1)."""
    xs = _sample(values)
    if xs.size < 2:
        raise ValueError("a standard deviation needs two values")
    return float(np.std(xs, ddof=1))


def normal_exceedance(mean: float, sd: float, p: float) -> float:
    """The named normal model's P_p = mean + Phi^-1(1 - p) sd. The caller decides what a negative
    result means; nothing here clips it."""
    if p == 0.5:
        return float(mean)
    return float(mean + NormalDist().inv_cdf(1.0 - p) * sd)


def n_year_mean_variance(v: float, rho: Sequence[float], n: int) -> float:
    """The variance of the mean of n stationary annual values with variance v and lag-k correlation
    rho[k - 1]: v / n^2 [n + 2 sum_{k=1}^{n-1} (n - k) rho_k]. Only independent variability falls as
    v / n."""
    if n < 1:
        raise ValueError("n must be a whole number of years, at least 1")
    if len(rho) < n - 1:
        raise ValueError(f"a correlation for each lag up to {n - 1}, got {len(rho)}")
    s = sum((n - k) * float(rho[k - 1]) for k in range(1, n))
    return float(v / n**2 * (n + 2.0 * s))


def combined_variance(sigmas: Sequence[float], correlation: float) -> float:
    """The variance of a sum of components with standard deviations `sigmas` and one common
    correlation between every pair: sum var + 2 sum cov. Refused with ValueError for a sigma that is
    negative or not finite, or a correlation whose matrix is not positive semidefinite (for k
    equally correlated components, rho must lie within -1/(k - 1) and 1): such a structure describes
    no joint distribution, and no other term added later may hide it."""
    s = np.asarray(sigmas, dtype=np.float64).ravel()
    if not np.all(np.isfinite(s)) or np.any(s < 0):
        raise ValueError("a component's sigma is negative or not finite")
    rho = float(correlation)
    if not math.isfinite(rho) or not -1.0 <= rho <= 1.0:
        raise ValueError(f"a correlation must lie within -1 and 1, not {rho}")
    k = int(s.size)
    if k == 0:
        return 0.0
    corr = np.full((k, k), rho)
    np.fill_diagonal(corr, 1.0)
    low = float(np.linalg.eigvalsh(corr).min())
    if low < -PSD_TOLERANCE:
        raise ValueError(
            f"correlation {rho:g} between {k} components is not positive semidefinite "
            f"(smallest eigenvalue {low:.4g}): it describes no joint distribution"
        )
    return float(s @ corr @ s)
