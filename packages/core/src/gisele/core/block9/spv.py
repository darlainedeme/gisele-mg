"""The portfolio SPV: one borrower for a batch's sites, its debt sized on their pooled cash flow.

Common shocks stay common. No portfolio discount is invented, and no ordering of the pooled debt
against the single sites' sum is presumed: the quantile of a sum is not the sum of the quantiles.

Each site's run under `block9.finance_structure = portfolio` stores its cash flow
available for debt service on every draw, the terms it would borrow on and the debt
cap (`model._project_finance`). A joint path is draw i at every site: one study seed
draws block 9's capex and payment shocks, so those are the same shocks at every site of
path i, and each site's block 3 households come from its own draw i. The pool then sizes
one sculpted loan the way 4.6 sizes a single site's: the P90 cash flow (the 10th
percentile, year by year) over the covenant, interest paid in cash every year, capped at
the sum of the sites' debt-share caps. The fixed schedule is then run on every complete
path, and the paths with a year whose cash falls short of the service are counted: an
annual quantile is no whole-loan assurance.

Pure: it reads the sites' stored records and returns the SPV's record."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.block9 import cashflow as cf

QUANTILE = 10.0  # the P90 cash flow: the 10th percentile, numpy's type 7

RULE = (
    "the portfolio SPV: the sites' cash flows available for debt service "
    "summed within each joint path (draw i at every site), the shared overhead taken off "
    "once, then the 10th percentile year by year (P90); each year of the tenor the "
    "permitted service is that over the covenant, and the debt is the most it repays with "
    "interest paid in cash every year, capped at the sum of the sites' debt-share caps"
)
PATHS = (
    "a joint path is draw i at every site, on one study seed: block 9's capex and payment "
    "shocks are the same at every site of a path, and each site's households are its own "
    "block 3 draw i"
)
ORDER = (
    "no ordering is presumed: the quantile of the pooled cash is not the sum of the sites' "
    "quantiles, and either can be larger"
)
OVERHEAD_UNSET = (
    "the SPV's shared overhead: not set (D), so none is taken off; it is the borrower's own "
    "running cost (accounts, audit, the lenders' agent), a placeholder with no value yet"
)


@dataclass(frozen=True)
class SitePaths:
    """One site's stored record under the portfolio structure (`model._project_finance`)."""

    site: str
    paths_usd: np.ndarray  # draws x (years + 1), nominal USD, the cash available for service
    cap_usd: float  # its debt share of the capex net of grants
    rate_real: float
    inflation_usd: float
    tenor_years: int
    grace_years: int
    dscr_target: float
    dsra_months: float
    seed: int
    # The ramp-up years whose unpaid interest is capitalised; 0 is cash-pay
    capitalised_years: int = 0

    @classmethod
    def of(cls, site: str, rec: Mapping[str, Any]) -> SitePaths:
        return cls(
            site=site,
            paths_usd=np.asarray(rec["paths_usd"], dtype=np.float64),
            cap_usd=float(rec["cap_usd"]),
            rate_real=float(rec["rate_real"]),
            inflation_usd=float(rec["inflation_usd"]),
            tenor_years=int(rec["tenor_years"]),
            grace_years=int(rec.get("grace_years", 0)),
            dscr_target=float(rec["dscr_target"]),
            dsra_months=float(rec["dsra_months"]),
            seed=int(rec["seed"]),
            capitalised_years=int(rec.get("capitalised_years", 0)),
        )


def p90(paths: np.ndarray) -> np.ndarray:
    """The P90 cash flow, year by year: numpy's percentile at 10, linear (type 7)."""
    return np.asarray(np.percentile(paths, QUANTILE, axis=0))


def permitted(cash: np.ndarray, tenor: int, dscr: float) -> np.ndarray:
    """Each year of the tenor, the P90 cash over the covenant; nothing in year 0 or after."""
    years = len(cash) - 1
    out = np.zeros(years + 1)
    t = min(int(tenor), years)
    out[1 : t + 1] = np.maximum(cash[1 : t + 1], 0.0) / float(dscr)
    return out


def size(
    cash: np.ndarray,
    cap_usd: float,
    tranche: cf.Tranche,
    inflation_usd: float,
    dscr: float,
    capitalised_years: int = 0,
) -> dict[str, Any]:
    """One sculpted loan on a P90 cash flow.6 sizes a single site's: the schedule, the capacity
    before the cap and the reserve's flows are left to the caller. With `capitalised_years` N, the
    ramp-up's unpaid interest is capitalised through years 1..N, as a site's own loan is."""
    years = len(cash) - 1
    a = permitted(cash, tranche.tenor, dscr)
    one = cf.Tranche(
        share=1.0, rate_real=tranche.rate_real, tenor=tranche.tenor, grace=tranche.grace
    )
    debt = cf.sculpted_schedule(cap_usd, a, (one,), inflation_usd, years, capitalised_years)
    r = (1.0 + tranche.rate_real) * (1.0 + inflation_usd) - 1.0
    capacity = float(cf.debt_capacity(a, r, capitalised_years)[0])
    service = debt["interest"] + debt["principal"]
    return {"debt": debt, "service": service, "capacity": capacity, "rate": r}


def short_paths(paths: np.ndarray, service: np.ndarray) -> int:
    """The complete paths with at least one year whose cash falls short of the fixed
    schedule's service: a cash-shortfall screen at a cover of 1.0, never a legal default."""
    due = service > 1e-9
    if not due.any():
        return 0
    return int(np.any(paths[:, due] < service[due] - 1e-9, axis=1).sum())


def _terms(s: SitePaths) -> tuple[Any, ...]:
    return (
        s.paths_usd.shape,
        s.rate_real,
        s.inflation_usd,
        s.tenor_years,
        s.grace_years,
        s.dscr_target,
        s.dsra_months,
        s.seed,
        s.capitalised_years,
    )


TERM_NAMES = (
    "draws and years",
    "real debt rate",
    "USD inflation",
    "tenor",
    "grace",
    "debt cover",
    "reserve months",
    "seed",
    "capitalised interest years",
)


def _not_assessed(reason: str, sites: Sequence[SitePaths]) -> dict[str, Any]:
    return {
        "structure": "portfolio",
        "status": "not_assessed",
        "reason": reason,
        "sites": len(sites),
        "site_ids": [s.site for s in sites],
    }


def pool(sites: Sequence[SitePaths], overhead_usd_year: float | None = None) -> dict[str, Any]:
    """The SPV's record: its debt on the pooled paths beside the sum of each site sized on
    its own paths under the same terms, with the screen on complete paths for both.

    `overhead_usd_year` is the SPV's shared running cost in real USD a year, inflated and
    taken off every year from 1 on, once for the pool. None leaves it unset (D)."""
    if len(sites) < 2:
        return _not_assessed("a portfolio SPV needs two sites or more with stored paths", sites)
    first = _terms(sites[0])
    for s in sites[1:]:
        other = _terms(s)
        if other != first:
            differ = [n for n, a, b in zip(TERM_NAMES, first, other, strict=True) if a != b]
            return _not_assessed(
                f"one loan needs one set of terms: {sites[0].site} and {s.site} differ in "
                + ", ".join(differ),
                sites,
            )
    head = sites[0]
    draws, n = head.paths_usd.shape
    years = n - 1
    tranche = cf.Tranche(
        share=1.0, rate_real=head.rate_real, tenor=head.tenor_years, grace=head.grace_years
    )
    pooled = np.sum([s.paths_usd for s in sites], axis=0)
    if overhead_usd_year is not None:
        t = np.arange(n, dtype=np.float64)
        cost = float(overhead_usd_year) * (1.0 + head.inflation_usd) ** t
        cost[0] = 0.0
        pooled = pooled - cost
    cap = float(sum(s.cap_usd for s in sites))
    cash = p90(pooled)
    accrue = head.capitalised_years
    sized = size(cash, cap, tranche, head.inflation_usd, head.dscr_target, accrue)
    svc = sized["service"]
    drawn = float(sized["debt"]["balance"][0])
    paying = svc[1:] > 1e-9
    cover = cash[1:][paying] / svc[1:][paying]

    def reserve(service: np.ndarray) -> float:
        flows = cf.dsra_flows(service, head.dsra_months)
        # + 0.0: no reserve reads 0, never -0
        return round(float(-flows[0]), 2) + 0.0

    singles: list[dict[str, Any]] = []
    single_service = np.zeros(n)
    single_short = np.zeros(draws, dtype=bool)
    single_reserve = 0.0
    for s in sites:
        own = size(
            p90(s.paths_usd), s.cap_usd, tranche, head.inflation_usd, head.dscr_target, accrue
        )
        own_svc = own["service"]
        single_service += own_svc
        single_reserve += reserve(own_svc)
        due = own_svc > 1e-9
        if due.any():
            single_short |= np.any(s.paths_usd[:, due] < own_svc[due] - 1e-9, axis=1)
        singles.append(
            {
                "site": s.site,
                "debt_usd": round(float(own["debt"]["balance"][0]), 2),
                "capped": bool(own["capacity"] > float(own["debt"]["balance"][0]) + 1e-6),
            }
        )
    single_debt = float(sum(float(x["debt_usd"]) for x in singles))

    placeholders = [
        "the 10th percentile of the paths (P90), a D convention, not a lender's requirement",
        f"the reserve, {head.dsra_months:g} months of the first year's service, a D placeholder",
        "the terms (rate, tenor, grace, cover, debt share) are each site's block 9 "
        "placeholders, the same at every site",
    ]
    if overhead_usd_year is None:
        placeholders.insert(0, OVERHEAD_UNSET)
    return {
        "structure": "portfolio",
        "status": "computed",
        "rule": RULE,
        "paths": PATHS,
        "order": ORDER,
        "sites": len(sites),
        "site_ids": [s.site for s in sites],
        "draws": int(draws),
        "years": int(years),
        "overhead_usd_year": overhead_usd_year,
        "placeholders": placeholders,
        "terms": {
            "rate_real": head.rate_real,
            "inflation_usd": head.inflation_usd,
            "debt_rate_nominal": round(float(sized["rate"]), 6),
            "tenor_years": min(head.tenor_years, years),
            "grace_years": head.grace_years,
            "dscr_target": head.dscr_target,
            "dsra_months": head.dsra_months,
            # Only when the ramp-up's interest is capitalised
            **({"capitalised_years": accrue} if accrue > 0 else {}),
        },
        "pooled": {
            "debt_usd": round(drawn, 2),
            "capacity_usd": round(sized["capacity"], 2),
            "cap_usd": round(cap, 2),
            "capped": bool(sized["capacity"] > drawn + 1e-6),
            "cfads_p90_usd": [round(float(x), 2) for x in cash],
            "service_usd": [round(float(x), 2) for x in svc],
            "dscr_p90_min": round(float(cover.min()), 4) if len(cover) else None,
            "short_paths": short_paths(pooled, svc),
            "dsra_usd": reserve(svc),
        },
        "single_sites": {
            "debt_usd": round(single_debt, 2),
            "service_usd": [round(float(x), 2) for x in single_service],
            "short_paths": int(single_short.sum()),
            "dsra_usd": round(single_reserve, 2),
            "by_site": singles,
        },
        "difference_usd": round(drawn - single_debt, 2),
    }
