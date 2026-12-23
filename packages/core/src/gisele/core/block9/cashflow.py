"""Block 9's annual model: revenue, costs, tax, debt and the metrics.

Year 0 is construction, years 1 to H operation. Blocks 3, 4 and 8 give demand and
costs in real USD at year-0 prices; this module carries them in both currencies at
once:

- the exchange rate follows purchasing-power parity from the inflation differential,
  with an extra real depreciation for the low and high bundles and an optional
  one-off devaluation;
- revenue is in local currency, its path set by the tariff indexation: indexed to
  local inflation (the default, `block9.tariff_indexation` = `local_cpi`), fixed in
  local currency, or indexed to the exchange rate (constant in nominal USD);
- each cost is split into its imported part (USD, growing with US inflation) and its
  local part (local currency, growing with local inflation);
- corporate tax is computed in local currency on historical-cost depreciation, with
  losses carried forward;
- the debt is hard-currency, in tranches with grace and a level annuity after it, on
  the initial capex net of any capital grant.

Everything is shown in nominal local currency, nominal USD and real USD; the metrics
are in real USD (the default display) and discount at real rates. Under parity and an
inflation-indexed tariff the real results in the two currencies coincide; divergence
between them is the currency risk.

A case's cash flows do not depend on the rate they are discounted at (a run's two views are two
cases, each with its own operating model, taxes and costs): the investor lens discounts them at the
WACC, the public lens at the social rate, and the viability gap is the grant at year
0 that brings the lens's NPV to zero (a non-taxable inflow). Grants (a capital grant,
results-based financing per connection) are non-taxable and leave tax depreciation
unchanged, so each lowers the gap by exactly its present value.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

NOT_VIABLE = "not viable at any subsidy below capex: the revenue does not cover the running costs"
NEVER_MEET = "price and uptake never meet"


@dataclass(frozen=True)
class Demand:
    """Years 1..H (index 0 is year 1)."""

    households: np.ndarray  # connected households
    kwh_residential: np.ndarray
    kwh_productive: np.ndarray
    kwh_public: np.ndarray
    connections: np.ndarray  # every connection: households, productive, public
    # the meters in `connections` that are not connections behind a per-connection figure: a placed
    # irrigation case's pumps. They stay in the cash flows (costs, sales, a programme's payment per
    # new connection); None: none
    uncounted: np.ndarray | None = None

    @property
    def years(self) -> int:
        return len(self.households)

    def counted(self) -> np.ndarray:
        """The connections the per-connection figures divide by: every connection but the
        uncounted meters, never fewer than the households."""
        if self.uncounted is None:
            return self.connections
        out: np.ndarray = np.maximum(self.connections - self.uncounted, self.households)
        return out

    def kwh(self) -> np.ndarray:
        out: np.ndarray = self.kwh_residential + self.kwh_productive + self.kwh_public
        return out

    def scaled(self, households: float = 1.0, kwh: float = 1.0) -> Demand:
        return Demand(
            households=self.households * households,
            kwh_residential=self.kwh_residential * kwh * households,
            kwh_productive=self.kwh_productive * kwh,
            kwh_public=self.kwh_public * kwh,
            connections=self.connections - self.households * (1.0 - households),
            uncounted=self.uncounted,
        )


@dataclass(frozen=True)
class Costs:
    """Real USD at year-0 prices, index 0..H."""

    capex: np.ndarray
    opex: np.ndarray
    replacement: np.ndarray
    capex_imported: float = 0.7
    opex_imported: float = 0.0
    replacement_imported: float = 1.0
    # each year's replacements' life, years (block 8's rows, weighted by amount): the grid-arrival
    # book value depreciates a replacement over it; None, or a year without one, takes the
    # compensation's asset life
    replacement_life: np.ndarray | None = None
    residual_usd: float = 0.0


@dataclass(frozen=True)
class Tariff:
    """Real USD at year-0 prices; the indexation turns them into a local path."""

    household: float  # USD/kWh
    productive: float
    public: float
    fixed_usd_month: float = 0.0  # per connected household
    connection_fee: float = 0.0  # USD per new household
    upfront_share: float = 1.0
    instalment_months: int = 0
    instalment_default: float = 0.0
    # the house wiring the household pays (block 3's offer): with instalments the schedule carries
    # it with the fee, the operator paying the installer
    wiring_usd: float = 0.0
    # public facilities billed at a fixed tariff that no scaling moves; False: they pay in
    # proportion to the household tariff
    public_fixed: bool = False

    def scaled(self, t: float) -> Tariff:
        """The same structure at household tariff t, the other classes in proportion (the
        public facilities too, unless their tariff is fixed)."""
        if self.household <= 0:
            return replace(
                self, household=t, productive=t, public=self.public if self.public_fixed else t
            )
        k = t / self.household
        return replace(
            self,
            household=t,
            productive=self.productive * k,
            public=self.public if self.public_fixed else self.public * k,
            fixed_usd_month=self.fixed_usd_month * k,
        )

    def moving_kwh(self, demand: Demand) -> np.ndarray:
        """The kWh a change of the household tariff moves, each class weighted by its
        tariff over the household one: households, productive users, and the public
        facilities unless their tariff is fixed (years 1..H)."""
        h = self.household if self.household > 0 else 1.0
        w_p = self.productive / h if self.household > 0 else 1.0
        w_pub = 0.0 if self.public_fixed else (self.public / h if self.household > 0 else 1.0)
        out: np.ndarray = (
            demand.kwh_residential + w_p * demand.kwh_productive + w_pub * demand.kwh_public
        )
        return out


@dataclass(frozen=True)
class Collection:
    household: float = 0.95  # payment rates
    productive: float = 0.95
    public: float = 0.85
    cost_share: float = 0.03  # collection cost, share of revenue


@dataclass(frozen=True)
class Currency:
    fx0: float = 1.0  # local per USD at year 0
    inflation_usd: float = 0.02
    inflation_differential: float = 0.0  # local over USD, per year
    extra_depreciation: float = 0.0  # real, per year, on top of parity
    devaluation: float = 0.0  # one-off, share of the rate
    devaluation_year: int | None = None
    indexation: str = "local_fixed"  # local_fixed, local_cpi, usd

    @property
    def inflation_local(self) -> float:
        return (1.0 + self.inflation_usd) * (1.0 + self.inflation_differential) - 1.0

    def fx(self, years: int) -> np.ndarray:
        t = np.arange(years + 1, dtype=np.float64)
        ppp = ((1.0 + self.inflation_local) / (1.0 + self.inflation_usd)) ** t
        out: np.ndarray = self.fx0 * ppp * (1.0 + self.extra_depreciation) ** t
        if self.devaluation and self.devaluation_year is not None:
            out = out * np.where(t >= self.devaluation_year, 1.0 + self.devaluation, 1.0)
        return out


@dataclass(frozen=True)
class Tranche:
    share: float  # of the initial capex net of the capital grant
    rate_real: float  # hard currency, real (local currency, real, for a local tranche)
    tenor: int  # years, grace included
    grace: int  # interest only
    # "hard" (USD) or "local": a local tranche is drawn and serviced in local currency at the local
    # nominal rate, so its service carries no exchange-rate exposure
    currency: str = "hard"


@dataclass(frozen=True)
class Finance:
    wacc_real: float
    social_rate_real: float
    lens: str = "investor"  # the headline rate: investor (WACC) or public (social)
    tax_rate: float = 0.3
    depreciation_years: int = 8
    loss_carry_years: int = 5
    tranches: tuple[Tranche, ...] = ()
    dscr_covenant: float = 1.3
    working_capital_share: float = 0.0
    regulatory_life_years: int = 20
    allowed_return_real: float | None = None  # the regulator's rule; WACC otherwise
    # The loan is that service's present value at the first tranche's rate, capped at its share of
    # the base
    sculpted_service_usd: tuple[float, ...] | None = None
    dsra_months: float = 0.0  # the debt service reserve, funded at close, released at maturity
    # The ramp-up years, 1..N, through which the sculpted loan's interest that the permitted service
    # does not cover is capitalised; 0 is cash-pay, interest paid in cash every year
    capitalised_years: int = 0

    @property
    def lens_rate(self) -> float:
        return self.social_rate_real if self.lens in ("planner", "public") else self.wacc_real


@dataclass(frozen=True)
class Support:
    capital_grant_share: float = 0.0  # of the initial capex, excluded from the asset base
    capital_grant_phased: float = 0.0  # of all capex, paid as it is spent (the capital gap)
    rbf_usd: float = 0.0  # per new connection, nominal USD in the year it connects
    buy_down_usd_kwh: float = 0.0  # real USD per kWh sold, paid by the public
    buy_down_years: int = 0
    fee_subsidy_usd: float = 0.0  # per new household, real USD, paid by the public
    arrival_year: int | None = None  # the grid arrives (operations end that year)
    compensation: str = "none"  # book_value, nigeria, npv_difference, none
    compensation_asset_life: int = 20


@dataclass
class Annual:
    """Arrays over years 0..H; `local` nominal local currency, `usd` nominal USD,
    `real` real USD at year-0 prices."""

    years: int
    fx: np.ndarray
    local: dict[str, np.ndarray]
    usd: dict[str, np.ndarray]
    real: dict[str, np.ndarray]
    debt: dict[str, np.ndarray]  # USD nominal
    kwh: np.ndarray  # sold, 0..H
    public_money_usd_real: np.ndarray  # grants, RBF, buy-down, fee subsidy
    notes: list[str] = field(default_factory=list)


def _pad(x: np.ndarray, n: int) -> np.ndarray:
    """Years 1..H into 0..H."""
    out = np.zeros(n + 1)
    out[1:] = x[:n]
    return out


def debt_schedule(
    base_usd: float, tranches: Sequence[Tranche], inflation_usd: float, years: int
) -> dict[str, np.ndarray]:
    """Hard-currency tranches drawn at year 0, each its share of `base_usd`: interest
    only through the grace years, then a level annuity to the end of the tenor, at the
    nominal USD rate (1 + real)(1 + US inflation) - 1."""
    n = years + 1
    interest = np.zeros(n)
    principal = np.zeros(n)
    balance = np.zeros(n)
    for tr in tranches:
        loan = base_usd * tr.share
        if loan <= 0:
            continue
        r = (1.0 + tr.rate_real) * (1.0 + inflation_usd) - 1.0
        bal = loan
        balance[0] += bal
        repay = max(tr.tenor - tr.grace, 1)
        ann = bal * r / (1.0 - (1.0 + r) ** -repay) if r > 0 else bal / repay
        for y in range(1, n):
            if bal <= 1e-9:
                break
            i = bal * r
            p = 0.0 if y <= tr.grace else min(ann - i, bal)
            if y >= tr.tenor:
                p = bal
            interest[y] += i
            principal[y] += p
            bal -= p
            balance[y] += bal
    return {"interest": interest, "principal": principal, "balance": balance}


def debt_base(costs: Costs, support: Support | None = None) -> float:
    """The base the tranches' shares are of: the initial capex net of the capital grant, in USD at
    year 0."""
    s = support or Support()
    return max(float(costs.capex[0]) - float(s.capital_grant_share * costs.capex[0]), 0.0)


def debt_capacity(
    permitted_usd: Sequence[float] | np.ndarray, rate: float, capitalised_years: int = 0
) -> np.ndarray:
    """The largest balance repayable from each year on: with interest paid in cash every year and no
    negative principal, a balance B before year t is repayable when its interest fits that year's
    permitted service a[t] and what is left fits the capacity after it: M[t-1] = min((a[t] + M[t]) /
    (1 + i), a[t] / i), with M at maturity 0. M[0] is the most debt the permitted service carries; a
    year with no permitted service must find the loan repaid before it.

    With `capitalised_years` N, interest the service does not cover in years 1..N is added to the
    balance, so the cash-interest bound a[t] / i is dropped there: M[t-1] = (a[t] + M[t]) / (1 + i).
    From year N + 1 on it holds again. N at the tenor or beyond is the plain present value of the
    permitted service."""
    a = np.maximum(np.asarray(permitted_usd, dtype=np.float64), 0.0)
    m = np.zeros(len(a))
    for t in range(len(a) - 1, 0, -1):
        repay = (a[t] + m[t]) / (1.0 + rate)
        cash_pay = rate > 0 and t > int(capitalised_years)
        m[t - 1] = min(repay, a[t] / rate) if cash_pay else repay
    return m


def sculpted_schedule(
    base_usd: float,
    permitted_usd: Sequence[float] | np.ndarray,
    tranches: Sequence[Tranche],
    inflation_usd: float,
    years: int,
    capitalised_years: int = 0,
) -> dict[str, np.ndarray]:
    """Single-site project finance: the most debt whose service stays within `permitted_usd` (the
    P90 cash flow over the covenant, year by year, 0..H in nominal USD), interest paid in cash each
    year, drawn at year 0 at the first tranche's nominal USD rate (`debt_capacity`). It is capped at
    the tranche's share of `base_usd`; a capped loan scales the permitted service down in
    proportion, so the cover only rises. Each year pays the permitted service until the balance is
    cleared: never negative principal, never capitalised interest, nothing owed at maturity.

    With `capitalised_years` N, a year 1..N whose service falls short of its interest adds the
    shortfall to the balance: `interest` is the interest accrued, `principal` is negative by the
    amount capitalised, and `capitalised` holds it, a key the schedule has only then. From year N +
    1 on the rule is cash-pay's."""
    n = years + 1
    zero = {"interest": np.zeros(n), "principal": np.zeros(n), "balance": np.zeros(n)}
    if not tranches:
        return zero
    tr = tranches[0]
    r = (1.0 + tr.rate_real) * (1.0 + inflation_usd) - 1.0
    a = np.zeros(n)
    got = np.maximum(np.asarray(permitted_usd, dtype=np.float64)[:n], 0.0)
    a[: len(got)] = got
    a[0] = 0.0
    accrue = max(int(capitalised_years), 0)
    capacity = float(debt_capacity(a, r, accrue)[0])
    cap = max(base_usd, 0.0) * tr.share
    loan = min(capacity, cap)
    if loan <= 1e-9:
        return zero if not accrue else {**zero, "capitalised": np.zeros(n)}
    k = loan / capacity
    interest = np.zeros(n)
    principal = np.zeros(n)
    balance = np.zeros(n)
    capitalised = np.zeros(n)
    bal = loan
    balance[0] = bal
    for y in range(1, n):
        if bal <= 1e-9:
            break
        i = bal * r
        service = min(k * a[y], bal + i)
        interest[y] = i
        principal[y] = service - i
        capitalised[y] = max(i - service, 0.0)
        bal = max(bal + i - service, 0.0)
        balance[y] = bal
    out = {"interest": interest, "principal": principal, "balance": balance}
    if accrue:
        out["capitalised"] = capitalised
    return out


def repay_at_arrival(debt: dict[str, np.ndarray], arrival: int) -> None:
    """The grid arrives in year `arrival`: the balance at that year's end is repaid from the
    compensation, and nothing accrues after it. In place. Interest capitalised in the arrival year
    itself stays capitalised and is extinguished by that repayment; none is capitalised after it."""
    debt["principal"][arrival] += debt["balance"][arrival]
    debt["principal"][arrival + 1 :] = 0.0
    debt["interest"][arrival + 1 :] = 0.0
    debt["balance"][arrival:] = 0.0
    if "capitalised" in debt:
        debt["capitalised"][arrival + 1 :] = 0.0


def dsra_flows(service_usd: np.ndarray, months: float) -> np.ndarray:
    """The debt service reserve: `months` of the first year's service, funded from equity at
    financial close and released to equity with the last payment. Nominal USD, 0..H; a placeholder
    rate of return of zero on the reserve."""
    out = np.zeros(len(service_usd))
    paying = np.flatnonzero(service_usd > 1e-9)
    if months <= 0 or not len(paying):
        return out
    fund = float(service_usd[paying[0]]) * months / 12.0
    out[0] -= fund
    out[int(paying[-1])] += fund
    return out


def _depreciation(spend: np.ndarray, life: int) -> np.ndarray:
    """Straight line over `life` years from the year after each spend."""
    n = len(spend)
    dep = np.zeros(n)
    for t, amount in enumerate(spend):
        if amount <= 0 or life <= 0:
            continue
        for y in range(t + 1, min(t + 1 + life, n)):
            dep[y] += amount / life
    return dep


def _tax(taxable: np.ndarray, rate: float, carry: int) -> np.ndarray:
    """Corporate tax with losses carried forward `carry` years, no carryback."""
    tax = np.zeros(len(taxable))
    losses: list[list[float]] = []  # [year, amount left]
    for y, x in enumerate(taxable):
        if x < 0:
            losses.append([y, -float(x)])
            continue
        base = float(x)
        for loss in losses:
            if y - loss[0] > carry or loss[1] <= 0:
                continue
            used = min(loss[1], base)
            loss[1] -= used
            base -= used
        tax[y] = rate * base
    return tax


def monthly_payment(tariff: Tariff) -> float:
    """What a household pays each month with instalments: the rest of the fee and its
    wiring after the upfront share, in equal months (real USD); 0 without instalments."""
    months = max(int(tariff.instalment_months), 0)
    if months == 0:
        return 0.0
    price = tariff.connection_fee + tariff.wiring_usd
    return price * (1.0 - tariff.upfront_share) / months


def _connection_payments(
    tariff: Tariff, new_hh: np.ndarray, rate_real: float
) -> dict[str, np.ndarray]:
    """What connecting households pay, real USD by year.

    Without instalments, the default: the fee when the household connects, and the
    household pays its wiring to the installer itself, as before.

    With instalments the schedule carries the fee and the wiring, as the take-up decision
    weighs them: the upfront share at connection, the rest in equal monthly payments. The
    operator pays the installer, so it fronts what the household has not paid yet, the
    financing gap, and carries it at block 9's rate for the lens (its real discount rate,
    monthly). The fee is revenue when the household connects; the wiring passes through.
    The two costs: the financing, the gap less the present value of the payments at that
    rate, on the payments collected; the defaults, the share of the payments never paid.
    """
    n = len(new_hh)
    fees = new_hh * tariff.connection_fee
    zero = np.zeros(n)
    months = max(int(tariff.instalment_months), 0)
    if months == 0:
        return {"fees": fees, "gap": zero, "financing": zero, "defaults": zero}
    gap_each = (tariff.connection_fee + tariff.wiring_usd) * (1.0 - tariff.upfront_share)
    pay = gap_each / months
    i = (1.0 + max(rate_real, 0.0)) ** (1.0 / 12.0) - 1.0
    pv = pay * (1.0 - (1.0 + i) ** -months) / i if i > 0 else gap_each
    paid = 1.0 - tariff.instalment_default
    return {
        "fees": fees,
        "gap": new_hh * gap_each,
        "financing": new_hh * (gap_each - pv) * paid,
        "defaults": new_hh * gap_each * tariff.instalment_default,
    }


def annual(
    demand: Demand,
    costs: Costs,
    tariff: Tariff,
    collection: Collection,
    currency: Currency,
    finance: Finance,
    support: Support | None = None,
) -> Annual:
    s = support or Support()
    h = demand.years
    n = h + 1
    t = np.arange(n, dtype=np.float64)
    fx = currency.fx(h)
    infl_u = (1.0 + currency.inflation_usd) ** t
    infl_l = (1.0 + currency.inflation_local) ** t
    # the tariff's path in local currency, per unit of its year-0 local value
    path = {
        "local_fixed": np.ones(n),
        "local_cpi": infl_l,
        "usd": fx / currency.fx0,
    }.get(currency.indexation, np.ones(n))
    to_local = currency.fx0 * path

    live = np.ones(n)
    arrival = s.arrival_year if s.arrival_year is not None and 0 < s.arrival_year <= h else None
    if arrival is not None:
        live[arrival + 1 :] = 0.0  # the grid takes over after its arrival year

    kwh_r = _pad(demand.kwh_residential, h) * live
    kwh_p = _pad(demand.kwh_productive, h) * live
    kwh_pub = _pad(demand.kwh_public, h) * live
    hh = _pad(demand.households, h) * live
    new_hh = np.maximum(np.diff(np.r_[0.0, _pad(demand.households, h)]), 0.0) * live
    new_conn = np.maximum(np.diff(np.r_[0.0, _pad(demand.connections, h)]), 0.0) * live

    energy = (
        kwh_r * tariff.household * collection.household
        + kwh_p * tariff.productive * collection.productive
        + kwh_pub * tariff.public * collection.public
    )
    fixed = hh * tariff.fixed_usd_month * 12.0 * collection.household
    pay = _connection_payments(tariff, new_hh, finance.lens_rate)
    fees = pay["fees"]
    sales_l = (energy + fixed + fees) * to_local
    # with instalments: the cost of carrying the financing gap, and the payments never made
    instalments_l = (pay["financing"] + pay["defaults"]) * to_local
    # public payments: the buy-down per kWh sold and the fee subsidy, real USD
    kwh_sold = kwh_r + kwh_p + kwh_pub
    in_buy = (t >= 1) & (t <= s.buy_down_years)
    buy = np.where(in_buy, s.buy_down_usd_kwh * kwh_sold, 0.0)
    fee_sub = new_hh * s.fee_subsidy_usd
    support_l = (buy + fee_sub) * currency.fx0 * infl_l
    revenue_l = sales_l + support_l
    collection_l = collection.cost_share * sales_l

    def split(real: np.ndarray, imported: float) -> np.ndarray:
        """Local nominal of a real-USD cost: its imported part in USD (US inflation) at
        the year's rate, its local part in local currency (local inflation)."""
        weight = imported * infl_u * fx + (1.0 - imported) * currency.fx0 * infl_l
        out: np.ndarray = real * weight
        return out

    capex_l = split(costs.capex[:n], costs.capex_imported)
    opex_l = split(costs.opex[:n] * live, costs.opex_imported)
    repl_l = split(costs.replacement[:n] * live, costs.replacement_imported)

    # grants: the capital grant at year 0, RBF per new connection (nominal USD)
    grant_usd = np.zeros(n)
    grant_usd[0] = s.capital_grant_share * costs.capex[0]
    rbf_usd = s.rbf_usd * new_conn
    grants_l = (grant_usd + rbf_usd) * fx + s.capital_grant_phased * capex_l

    receipts = getattr(s, "grant_receipt_by_year", ())
    loan = getattr(s, "loan_book", {})
    instrument_cash = getattr(s, "instrument_cash_by_year", ())
    if receipts:
        grants_l += np.asarray(receipts) * infl_u * fx
    cash_l = np.asarray(instrument_cash) * infl_u * fx if instrument_cash else np.zeros(n)
    loan_l = {k: np.asarray(v) * infl_u * fx for k, v in loan.items()}

    ebitda_l = revenue_l - opex_l - collection_l - instalments_l
    if instrument_cash:
        ebitda_l += cash_l
    wc_l = finance.working_capital_share * sales_l
    dwc_l = np.diff(np.r_[0.0, wc_l])
    dwc_l[-1] -= wc_l[-1]  # released at the end

    # the grid's arrival: the compensation in the arrival year
    comp_l = np.zeros(n)
    if arrival is not None:
        comp_l[arrival] = _compensation(s, costs, currency, infl_l, revenue_l, capex_l, repl_l)

    dep_l = _depreciation(capex_l + repl_l, finance.depreciation_years) * live
    base = debt_base(costs, s)
    # local-currency tranches: scheduled in local nominal at the local inflation, carried in the USD
    # book at each year's rate, and their service kept apart
    local_tr = tuple(t for t in finance.tranches if t.currency == "local")
    local_debt = None
    if finance.sculpted_service_usd is not None:
        # single-site project finance: one loan sculpted in hard currency; the model never sculpts a
        # local tranche (`model._project_finance` refuses it)
        debt = sculpted_schedule(
            base,
            finance.sculpted_service_usd,
            finance.tranches,
            currency.inflation_usd,
            h,
            finance.capitalised_years,
        )
    else:
        hard = tuple(t for t in finance.tranches if t.currency != "local")
        debt = debt_schedule(
            base, hard if local_tr else finance.tranches, currency.inflation_usd, h
        )
        local_debt = (
            debt_schedule(base * float(fx[0]), local_tr, currency.inflation_local, h)
            if local_tr
            else None
        )
        if local_debt is not None:
            for k in ("interest", "principal", "balance"):
                debt[k] = debt[k] + local_debt[k] / fx
    if arrival is not None:  # the balance is repaid from the compensation
        repay_at_arrival(debt, arrival)
        if local_debt is not None:
            repay_at_arrival(local_debt, arrival)
    interest_l = debt["interest"] * fx
    if loan_l:
        interest_l = interest_l + loan_l["interest"]
    tax_unlev_l = _tax(ebitda_l - dep_l, finance.tax_rate, finance.loss_carry_years)
    tax_lev_l = _tax(ebitda_l - dep_l - interest_l, finance.tax_rate, finance.loss_carry_years)
    invest_l = capex_l + repl_l + dwc_l
    project_l = ebitda_l - invest_l - tax_unlev_l + grants_l + comp_l
    # The assets' value at the end of the last year, in the project's and the equity's flow, never
    # in the cash available for debt service; the grid taking over pays its own compensation instead
    resid_l = np.zeros(n)
    if costs.residual_usd and arrival is None:
        resid_l[h] = costs.residual_usd * infl_u[h] * fx[h]
        project_l = project_l + resid_l
    ds_l = (debt["interest"] + debt["principal"]) * fx
    draw_l = np.zeros(n)
    draw_l[0] = debt["balance"][0] * fx[0]
    equity_l = ebitda_l - invest_l - tax_lev_l + grants_l + comp_l + draw_l - ds_l
    if resid_l[h]:
        equity_l = equity_l + resid_l
    if loan_l:
        equity_l += loan_l["draw"] - loan_l["interest"] - loan_l["principal"]
    dsra_l = None
    if finance.sculpted_service_usd is not None and finance.dsra_months > 0:
        dsra_l = dsra_flows(debt["interest"] + debt["principal"], finance.dsra_months) * fx
        equity_l = equity_l + dsra_l
    cfads_l = ebitda_l - tax_lev_l - repl_l - dwc_l
    imported_usd = (
        costs.capex[:n] * costs.capex_imported
        + costs.opex[:n] * live * costs.opex_imported
        + costs.replacement[:n] * live * costs.replacement_imported
    ) * infl_u

    local = {
        "revenue": revenue_l,
        "sales": sales_l,
        "public_support": support_l,
        "opex": opex_l,
        "collection": collection_l,
        # instalments: the gap the operator fronts each year, a memo line outside the flows, and the
        # two costs of carrying it, inside EBITDA
        "instalment_gap": pay["gap"] * to_local,
        "instalment_financing": pay["financing"] * to_local,
        "instalment_defaults": pay["defaults"] * to_local,
        "ebitda": ebitda_l,
        "capex": capex_l,
        "replacement": repl_l,
        "working_capital": dwc_l,
        "depreciation": dep_l,
        "tax_unlevered": tax_unlev_l,
        "tax": tax_lev_l,
        "grants": grants_l,
        "compensation": comp_l,
        "project": project_l,
        "debt_draw": draw_l,
        "debt_service": ds_l,
        "equity": equity_l,
        "cfads": cfads_l,
        "imported_costs": imported_usd * fx,
    }
    if resid_l[h]:
        local["residual"] = resid_l
    if loan_l:
        local.update({f"instrument_loan_{k}": v for k, v in loan_l.items()})
    if dsra_l is not None:
        local["dsra"] = dsra_l
    if instrument_cash:
        local["instrument_net_cash"] = cash_l
    if local_debt is not None:  # the service paid in local currency, no exchange exposure
        local["debt_service_local_currency"] = local_debt["interest"] + local_debt["principal"]
    usd = {k: v / fx for k, v in local.items()}
    real = {k: v / infl_u for k, v in usd.items()}
    public_money = (
        grant_usd / infl_u
        + rbf_usd / infl_u
        + buy
        + fee_sub
        + s.capital_grant_phased * capex_l / fx / infl_u
    )
    if receipts:
        public_money += np.asarray(receipts)
    return Annual(
        years=h,
        fx=fx,
        local=local,
        usd=usd,
        real=real,
        debt=debt,
        kwh=kwh_sold,
        public_money_usd_real=public_money,
    )


def _left(arrival: int, year: int, life: float) -> float:
    """The share of a vintage's value left at the end of the grid's arrival year: year 0 is
    construction, and a purchase in an operating year is used from that year, so the arrival year's
    own wear counts."""
    used = arrival - year + (1 if year > 0 else 0)
    return max(1.0 - used / max(life, 1.0), 0.0)


def _compensation(
    s: Support,
    costs: Costs,
    currency: Currency,
    infl_l: np.ndarray,
    revenue_l: np.ndarray,
    capex_l: np.ndarray,
    repl_l: np.ndarray,
) -> float:
    """What the operator receives when the grid arrives, local nominal, by the country's
    rule: book value (Mozambique); Nigeria's NERC 2026 formula (the higher of indexed
    historical cost net of depreciation and depreciated replacement cost, plus 12 months'
    revenue and the development cost within five years, 12 months' revenue within ten);
    the NPV of the lost net cash flows (Uganda) is left to the caller's scenario; nothing
    (Kenya).

    Mozambique's book value alone is a simplification. Decree 93/2021 art. 22 pays book value with
    lost profits on conversion to generation or termination with subcontracting (22(5)) and audited
    book value on a full transfer (22(6)). GISEle applies book value alone until the legal rule is
    integrated (accepted as a named switch with book value the default)."""
    a = int(s.arrival_year or 0)
    life = float(max(s.compensation_asset_life, 1))
    rl = costs.replacement_life
    # the capital at the compensation's one life; each replacement at its own
    left_c = [_left(a, y, life) for y in range(a + 1)]
    left_r = [
        _left(a, y, float(rl[y]) if rl is not None and y < len(rl) and rl[y] > 0 else life)
        for y in range(a + 1)
    ]

    def kept(cap: np.ndarray, rep: np.ndarray, y: int) -> float:
        return float(cap[y]) * left_c[y] + float(rep[y]) * left_r[y]

    if s.compensation == "book_value":
        return float(sum(kept(capex_l, repl_l, y) for y in range(a + 1)))
    if s.compensation == "nigeria":
        historical = sum(
            kept(capex_l, repl_l, y) * float(infl_l[a] / infl_l[y]) for y in range(a + 1)
        )
        replacement = sum(
            kept(costs.capex, costs.replacement, y) * currency.fx0 * float(infl_l[a])
            for y in range(a + 1)
        )
        base = max(historical, replacement)
        if a <= 5:
            return base + float(revenue_l[a]) + 0.05 * float(capex_l[0] + repl_l[0])
        if a <= 10:
            return base + float(revenue_l[a])
        return base
    return 0.0


# ------------------------------------------------------------------ metrics


def npv(x: np.ndarray, rate: float) -> float:
    t = np.arange(len(x), dtype=np.float64)
    return float(np.sum(x / (1.0 + rate) ** t))


def irr(x: np.ndarray) -> float | None:
    """The rate at which the NPV is zero, by bisection over -99% to 1000%, or None when
    the flows never change sign."""
    lo, hi = -0.99, 10.0
    f_lo, f_hi = npv(x, lo), npv(x, hi)
    if not (np.isfinite(f_lo) and np.isfinite(f_hi)) or f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2.0
        f = npv(x, mid)
        if abs(f) < 1e-9:
            break
        if f * f_lo > 0:
            lo, f_lo = mid, f
        else:
            hi = mid
    return (lo + hi) / 2.0


@dataclass
class Metrics:
    npv_wacc_usd: float
    npv_public_usd: float
    lens_rate: float
    npv_lens_usd: float
    project_irr_real: float | None
    equity_irr_real: float | None
    dscr_min: float | None
    dscr_avg: float | None
    covenant_breach_years: list[int]
    llcr: float | None  # the loan life cover ratio at year 0, the tranches only
    payback_year: int | None
    lcos_usd_kwh: float | None
    average_tariff_usd_kwh: float | None
    gap_pv_usd: float  # the year-0 grant that brings the lens's NPV to zero
    gap_per_connection_usd: float | None
    gap_share_of_capex: float | None
    gap_status: str  # viable, gap, not_viable
    public_money_pv_usd: float
    kwh_pv: float


def llcr(a: Annual, finance: Finance) -> float | None:
    """The loan life cover ratio at financial close: the cash flow available for debt
    service over the years the tranches are serviced, discounted at their share-weighted
    debt rate, over the balance drawn at year 0. In real USD at the real rate, which is the
    nominal ratio exactly (both discount the same inflation away). The instrument loan
    is not in it. None when nothing is drawn."""
    balance = float(a.debt["balance"][0])
    drawn = [t for t in finance.tranches if t.share > 0]
    serviced = np.flatnonzero(a.usd["debt_service"] > 1e-9)
    if balance <= 1e-9 or not drawn or not len(serviced):
        return None
    rate = sum(t.share * t.rate_real for t in drawn) / sum(t.share for t in drawn)
    last = int(serviced[-1])
    cfads = a.real["cfads"][1 : last + 1]
    t = np.arange(1, last + 1, dtype=np.float64)
    return float(np.sum(cfads / (1.0 + rate) ** t)) / balance


def metrics(a: Annual, finance: Finance, connections_year5: float, capex0: float) -> Metrics:
    r = a.real
    npv_w = npv(r["project"], finance.wacc_real)
    npv_p = npv(r["project"], finance.social_rate_real)
    rate = finance.lens_rate
    npv_l = npv(r["project"], rate)
    ds = a.usd["debt_service"]
    if "instrument_loan_interest" in a.usd:
        ds = ds + a.usd["instrument_loan_interest"] + a.usd["instrument_loan_principal"]
    paying = ds > 1e-9
    dscr = a.usd["cfads"][paying] / ds[paying] if paying.any() else np.array([])
    breach = [
        int(y) for y in np.flatnonzero(paying) if a.usd["cfads"][y] / ds[y] < finance.dscr_covenant
    ]
    cum = np.cumsum(r["project"])
    pay = next((int(y) for y in range(1, len(cum)) if cum[y] >= 0 and cum[y - 1] < 0), None)
    kwh_pv = npv(a.kwh, rate)
    cost_pv = npv(r["capex"] + r["opex"] + r["replacement"] + r["collection"], rate)
    if "residual" in r:
        cost_pv -= npv(r["residual"], rate)
    sales_pv = npv(r["sales"], rate)
    gap = max(-npv_l, 0.0)
    status = "viable" if gap <= 0 else "gap"
    # without the year-0 build, does the operation pay its way? if not, no capital grant
    # up to the capex makes it viable (and a higher rate would only shrink the losses)
    running = r["project"].copy()
    running[0] = 0.0
    if "residual" in r:  # what the assets are worth at the end is not the operation's
        running = running - r["residual"]
    if sales_pv <= 0 or (gap > 0 and npv(running, rate) < 0):
        status = "not_viable"
    return Metrics(
        npv_wacc_usd=npv_w,
        npv_public_usd=npv_p,
        lens_rate=rate,
        npv_lens_usd=npv_l,
        project_irr_real=irr(r["project"]),
        equity_irr_real=irr(r["equity"]),
        dscr_min=float(dscr.min()) if len(dscr) else None,
        dscr_avg=float(dscr.mean()) if len(dscr) else None,
        covenant_breach_years=breach,
        llcr=llcr(a, finance),
        payback_year=pay if cum[-1] >= 0 else None,
        lcos_usd_kwh=cost_pv / kwh_pv if kwh_pv > 0 else None,
        average_tariff_usd_kwh=sales_pv / kwh_pv if kwh_pv > 0 else None,
        gap_pv_usd=gap,
        gap_per_connection_usd=gap / connections_year5
        if connections_year5 > 0 and status != "not_viable"
        else None,
        gap_share_of_capex=gap / capex0 if capex0 > 0 and status != "not_viable" else None,
        gap_status=status,
        public_money_pv_usd=npv(a.public_money_usd_real, finance.social_rate_real),
        kwh_pv=kwh_pv,
    )


# ------------------------------------------------------------------ evaluate and solve


@dataclass(frozen=True)
class Case:
    """Everything `evaluate` needs besides the demand and the tariff."""

    costs: Costs
    collection: Collection
    currency: Currency
    finance: Finance
    support: Support = Support()


def evaluate(tariff: Tariff, demand: Demand, case: Case) -> tuple[Annual, Metrics]:
    a = annual(
        demand, case.costs, tariff, case.collection, case.currency, case.finance, case.support
    )
    y5 = float(demand.counted()[min(4, demand.years - 1)]) if demand.years else 0.0
    return a, metrics(a, case.finance, y5, float(case.costs.capex[0]))


# the bracket the cost-reflective tariff's bisection closes to, USD/kWh: the stopping rule is the
# tariff's width, never the NPV's size, so the answer depends only on the NPV's sign at each step
# and is the same on any machine. Before, the bisection stopped at the first step whose NPV was
# within 1e-6 of the capex, a band set by noise in the last bits, and CI's runner and a laptop
# parted by a cent per connection
TARIFF_PRECISION_USD_KWH = 1e-12


def solve_tariff(
    tariff: Tariff,
    demand: Demand | Callable[[float], Demand],
    case: Case,
    precision_usd_kwh: float = TARIFF_PRECISION_USD_KWH,
    max_tariff: float = 100.0,
    loop_iterations: int = 30,
    rate: str = "wacc",
    bisection_iterations: int = 200,
) -> dict[str, Any]:
    """The cost-reflective tariff: the household tariff (the other classes in proportion) at which
    the project NPV at the WACC (or at the lens's rate) is zero: the least tariff whose NPV is not
    negative, by bisection to `precision_usd_kwh`.

    With a demand function (block 3's `decide` behind it) the solve is a fixed point: solve on the
    demand at the last tariff, re-read the demand at the new tariff, until the tariff settles;
    a tariff that runs away or an uptake that collapses is reported as "price and uptake
    never meet". Exhausting either solve's passes is `not_converged`: the tariff is the solve's last
    candidate (the bisection's upper end, or the fixed point's last solved tariff), with `converged`
    false, the residual and the message beside it, so the run carries on with the number and shows
    the flag. `residual_usd_kwh` is the final bisection bracket width for fixed demand, or
    abs(solved tariff - input tariff) for the fixed point. It is None when no bracket or fixed-point
    iterate exists, and then there is no candidate either. The bisection's 200-pass safety limit
    leaves the normal fixed-width solve unchanged.
    """

    def value(x: float, d: Demand) -> float:
        m = evaluate(tariff.scaled(x), d, case)[1]
        return m.npv_wacc_usd if rate == "wacc" else m.npv_lens_usd

    def solve_fixed(d: Demand) -> tuple[float | None, bool, float | None]:
        lo, hi = 0.0, 0.5
        if value(lo, d) >= 0:
            return 0.0, True, 0.0
        while value(hi, d) < 0:
            hi *= 2.0
            if hi > max_tariff:
                return None, False, None
        # lo's NPV is negative and hi's is not, all the way down: from 64 to 1e-12 is 46
        # halvings, and a bracket past the floats' resolution stops on its own
        for _ in range(bisection_iterations):
            if hi - lo <= precision_usd_kwh:
                break
            mid = (lo + hi) / 2.0
            if mid <= lo or mid >= hi:
                break
            if value(mid, d) < 0:
                lo = mid
            else:
                hi = mid
        return hi, hi - lo <= precision_usd_kwh, hi - lo

    def not_converged(
        stage: str, residual: float | None, candidate: float | None
    ) -> dict[str, Any]:
        detail = "unavailable (no iterate)" if residual is None else f"{residual:g} USD/kWh"
        last = "" if candidate is None else "; the tariff is the solve's last candidate"
        return {
            "tariff_usd_kwh": candidate,
            "status": "not_converged",
            "converged": False,
            "residual_usd_kwh": residual,
            "message": f"not converged: {stage}; residual {detail}{last}",
        }

    if not callable(demand):
        if float(demand.kwh().sum()) <= 0:
            return {
                "tariff_usd_kwh": None,
                "status": "not_viable",
                "message": NOT_VIABLE,
                "converged": False,
                "residual_usd_kwh": None,
            }
        t, converged, residual = solve_fixed(demand)
        if t is not None and not converged:
            return {
                **not_converged("bisection reached its pass or floating-point limit", residual, t),
                "iterations": 1,
                "path": [t],
            }
        return {
            "tariff_usd_kwh": t,
            "status": "solved" if t is not None else "not_viable",
            "message": None
            if t is not None
            else f"no tariff up to USD {max_tariff:g}/kWh gives NPV zero",
            "iterations": 1,
            "path": [t],
            "converged": converged,
            "residual_usd_kwh": residual,
        }
    x = tariff.household
    path: list[float | None] = []
    residual = None
    for i in range(loop_iterations):
        d = demand(x)
        if float(d.kwh().sum()) <= 0:
            return {
                "tariff_usd_kwh": None,
                "status": "never_meet",
                "message": f"{NEVER_MEET}: nobody connects at the tariff the costs need",
                "iterations": i + 1,
                "path": path,
                "converged": False,
                "residual_usd_kwh": None,
            }
        t, converged, residual = solve_fixed(d)
        path.append(t)
        if t is None:
            return {
                "tariff_usd_kwh": None,
                "status": "never_meet",
                "message": f"{NEVER_MEET}: the tariff the costs need runs past USD "
                f"{max_tariff:g}/kWh as uptake falls",
                "iterations": i + 1,
                "path": path,
                "converged": False,
                "residual_usd_kwh": None,
            }
        if not converged:
            return {
                **not_converged("bisection reached its pass or floating-point limit", residual, t),
                "iterations": i + 1,
                "path": path,
            }
        residual = abs(t - x)
        if residual <= 1e-4:
            return {
                "tariff_usd_kwh": t,
                "status": "fixed_point",
                "message": None,
                "iterations": i + 1,
                "path": path,
                "converged": True,
                "residual_usd_kwh": residual,
            }
        x = 0.5 * x + 0.5 * t  # damped
    return {
        **not_converged(
            f"no fixed point in {loop_iterations} passes", residual, path[-1] if path else None
        ),
        "iterations": loop_iterations,
        "path": path,
    }


SUBSIDY_RULE = (
    "the gap per kWh (the cost-reflective tariff less the tariff) on every kWh sold whose "
    "tariff moves with the household one (households and productive users, and public "
    "facilities when their tariff tracks it), in present value at the lens's rate over the "
    "project's life, per connection in year 5"
)


def subsidy(
    tariff: Tariff, demand: Demand, case: Case, cost_reflective: float | None
) -> dict[str, Any]:
    """The subsidy that closes the gap at `tariff`: the gap per kWh times the kWh sold it applies
    to, discounted at the lens's rate, over the connections in year
    5. It is what the loop minimises where price and uptake never meet: a gap per kWh is
    smallest at the tariffs where little is sold, and a results-based grant clears per
    connection. None where no tariff recovers the cost."""
    h = demand.years
    rate = case.finance.lens_rate
    kwh_pv = npv(np.r_[0.0, tariff.moving_kwh(demand)[:h]], rate) if h else 0.0
    conn5 = float(demand.counted()[min(4, h - 1)]) if h else 0.0
    gap = None if cost_reflective is None else float(cost_reflective) - tariff.household
    pv = None if gap is None else gap * kwh_pv
    return {
        "gap_usd_kwh": gap,
        "kwh_pv": kwh_pv,
        "connections_year5": conn5,
        "pv_usd": pv,
        "pv_per_connection_usd": None if pv is None or conn5 <= 0 else pv / conn5,
        "rate": rate,
        "public_fixed": tariff.public_fixed,
        "rule": SUBSIDY_RULE,
    }


def regulator_tariff(tariff: Tariff, demand: Demand, case: Case) -> dict[str, Any]:
    """The regulator's method (s3.6a, NARUC 2020): the revenue requirement each year,
    operating cost plus depreciation plus the allowed return on the regulatory asset
    base (every grant excluded from it), over the sales it is billed on, levelised at
    the allowed return, real USD. Corporate tax is not in the requirement. Non-payment is
    the operator's to manage, not a cost passed on (RN 1/ARENE-CA/2022 Art. 15(1)(a));
    the collection channel's cost share stays a cost."""
    f = case.finance
    r = f.allowed_return_real if f.allowed_return_real is not None else f.wacc_real
    h = demand.years
    n = h + 1
    c = case.costs
    grant = np.zeros(n)
    grant[0] = case.support.capital_grant_share * c.capex[0]
    # every grant `annual` books leaves the asset base (RN 1/ARENE-CA/2022 Art. 10(5)(d) and (e)):
    # the RBF per new connection, nominal USD so deflated to year-0 USD, and the phased capital
    # grant on each year's capex. A grant paid after the assets were built takes their value out of
    # the base from that year on, and the base a return is earned on never goes below zero
    new_conn = np.maximum(np.diff(np.r_[0.0, _pad(demand.connections, h)]), 0.0)
    deflator = (1.0 + case.currency.inflation_usd) ** np.arange(n)
    grant = grant + case.support.rbf_usd * new_conn / deflator
    grant = grant + case.support.capital_grant_phased * c.capex[:n]
    receipts = getattr(case.support, "grant_receipt_by_year", ())
    if receipts:
        grant = grant + np.asarray(receipts)
    invest = c.capex[:n] + c.replacement[:n] - grant
    life = max(f.regulatory_life_years, 1)
    dep = _depreciation(invest, life)
    rab = np.cumsum(invest) - np.cumsum(dep)
    ret = np.zeros(n)
    ret[1:] = r * np.maximum(rab[:-1], 0.0)
    opex = c.opex[:n]
    rr = opex + dep + ret
    # billed sales, not collected ones
    kwh = np.zeros(n)
    kwh[1:] = (
        demand.kwh_residential
        + demand.kwh_productive
        + (0.0 if tariff.public_fixed else 1.0) * demand.kwh_public
    )[:h]
    net = 1.0 - case.collection.cost_share
    # public facilities at a fixed tariff: what they pay comes off the requirement, and the
    # tariff is over the other classes' billed sales
    fixed = np.zeros(n)
    if tariff.public_fixed:
        fixed[1:] = (demand.kwh_public * tariff.public)[:h]
    pv_rr = npv(rr, r) - npv(fixed, r) * net
    pv_kwh = npv(kwh, r) * net
    return {
        "tariff_usd_kwh": pv_rr / pv_kwh if pv_kwh > 0 else None,
        "allowed_return_real": r,
        "revenue_requirement_pv_usd": pv_rr,
        "parts_pv_usd": {
            "operating_cost": npv(opex, r),
            "depreciation": npv(dep, r),
            "return_on_assets": npv(ret, r),
        },
        "billed_kwh_pv": pv_kwh,
    }


NEEDS_OPERATING_SUBSIDY = "needs operating subsidy: the revenue does not cover the running costs"
NOT_REACHABLE = (
    "not reachable: even a grant of all the capex leaves the net present value below zero"
)

# what a run computed that block9/28 changed from 27: a support that does not close, or a table row
# whose "reaches" now reads the NPV at the WACC; block 9 prints 28 only when one is noted
_MOVED: ContextVar[list[str] | None] = ContextVar("block9_moved", default=None)


@contextmanager
def watch_moved() -> Iterator[list[str]]:
    """Collect, for one block 9 run, what its result holds that 28 computes differently."""
    token = _MOVED.set([])
    try:
        seen = _MOVED.get()
        assert seen is not None
        yield seen
    finally:
        _MOVED.reset(token)


def note_moved(what: str) -> None:
    seen = _MOVED.get()
    if seen is not None:
        seen.append(what)


@dataclass
class GapSplit:
    """The gap in two accounts: the operating account first (does the revenue cover the running
    costs: opex, collection, replacements, tax), with an operating subsidy per kWh where it does
    not; then the capital gap, the grant share of capex, paid as it is spent, that brings the lens's
    NPV to zero on top of a covered operating account. The capital gap never falls as the cost of
    capital rises: on a covered account the margins' present value falls faster than the capex's,
    and where the running costs need a subsidy the grant is all the capex."""

    status: str  # viable, capital_gap, needs_operating_subsidy, no_sales
    message: str | None
    operating_cost_usd_kwh: float | None  # levelised at the lens rate
    revenue_usd_kwh: float | None
    operating_margin_usd_kwh: float | None
    operating_subsidy_usd_kwh: float  # every year, per kWh sold
    operating_subsidy_per_connection_year_usd: float
    # of all capex, paid as it is spent; None when even all of it does not close the account
    capital_grant_share: float | None
    capital_gap_usd: float | None  # the grant, undiscounted real USD
    capital_gap_per_connection_usd: float | None
    capital_gap_pv_usd: float | None
    npv_lens_usd: float  # before any subsidy
    # the support returned closes the account at the lens rate: evaluated, never assumed
    reachable: bool = True
    # every kWh sold, years 1 to H, in present value at the lens rate (the operating subsidy is paid
    # on each of them), and the connections in year 5: the grant per connection's two other terms
    kwh_pv: float = 0.0
    connections_year5: float = 0.0

    @property
    def operating_subsidy_pv_usd(self) -> float:
        """The operating subsidy per kWh on every kWh sold, in present value at the lens
        rate; zero where the operating account is covered."""
        return self.operating_subsidy_usd_kwh * self.kwh_pv

    @property
    def grant_pv_usd(self) -> float | None:
        """The whole public money that brings the lens's NPV to zero: the capital gap in present
        value plus the operating subsidy's. None where not reachable."""
        if self.capital_gap_pv_usd is None:
            return None
        return self.capital_gap_pv_usd + self.operating_subsidy_pv_usd

    @property
    def grant_per_connection_usd(self) -> float | None:
        """`grant_pv_usd` over the connections in year 5. None where not reachable or with no
        connections."""
        g = self.grant_pv_usd
        return None if g is None or self.connections_year5 <= 0 else g / self.connections_year5


# the headline
GRANT_RULE = (
    "the grant per connection: the capital gap (the grant share of capex, paid as it is "
    "spent) in present value plus, where the running costs are not covered, the operating "
    "subsidy per kWh on every kWh sold in present value, both at the lens's rate over the "
    "project's life, over the connections in year 5; the whole public money that brings the "
    "lens's NPV to zero; not reachable where even a grant of all the capex leaves it below "
    "zero"
)


def _running_pv(a: Annual, rate: float) -> float:
    """The operating account's present value: the project cash flow without the capex
    and the grants (EBITDA less replacements, working capital and tax)."""
    r = a.real
    x = r["project"] + r["capex"] - r["grants"]
    if "residual" in r:  # the capital account's, like the capex
        x = x - r["residual"]
    return npv(x, rate)


def gap_split(tariff: Tariff, demand: Demand, case: Case, iterations: int = 60) -> GapSplit:
    rate = case.finance.lens_rate
    h = demand.years

    def run(c: Case) -> Annual:
        return annual(demand, c.costs, tariff, c.collection, c.currency, c.finance, c.support)

    a = run(case)
    r = a.real
    kwh_pv = npv(a.kwh, rate)
    sales_pv = npv(r["sales"], rate)
    npv0 = npv(r["project"], rate)
    conn = float(demand.counted()[min(4, h - 1)]) if h else 0.0
    capex_total = float(np.sum(case.costs.capex))
    capex_pv = npv(r["capex"], rate)
    # a shortfall below a hundred-thousandth of the capex is the tariff solver's tolerance,
    # not a gap (at the cost-reflective tariff both accounts close)
    tol = 1e-5 * max(capex_pv, 1.0)

    def closes_with_all_capex(c: Case) -> bool:
        return npv(run(with_changes(c, capital_grant_phased=1.0)).real["project"], rate) >= -tol

    if kwh_pv <= 0 or sales_pv <= 0:
        # with no sales a grant of all the capex leaves the running costs: evaluated, the
        # support is not reachable unless there are none
        reach = closes_with_all_capex(case)
        if not reach:
            note_moved("no sales, not reachable")
        return GapSplit(
            status="no_sales",
            message=NOT_VIABLE,
            operating_cost_usd_kwh=None,
            revenue_usd_kwh=None,
            operating_margin_usd_kwh=None,
            operating_subsidy_usd_kwh=0.0,
            operating_subsidy_per_connection_year_usd=0.0,
            capital_grant_share=1.0 if reach else None,
            capital_gap_usd=capex_total if reach else None,
            capital_gap_per_connection_usd=None,
            capital_gap_pv_usd=capex_pv if reach else None,
            npv_lens_usd=npv0,
            reachable=reach,
            kwh_pv=kwh_pv,
            connections_year5=conn,
        )
    op_cost = npv(r["opex"] + r["collection"] + r["replacement"], rate) / kwh_pv
    rev = sales_pv / kwh_pv
    # the operating subsidy: the buy-down per kWh, every year, that brings the operating
    # account (after tax) to zero; none where it is covered
    sub = 0.0
    if _running_pv(a, rate) < -tol:
        lo, hi = 0.0, max(op_cost - rev, 0.01) * 2.0
        while _running_pv(run(with_changes(case, buy_down_usd_kwh=hi, buy_down_years=h)), rate) < 0:
            hi *= 2.0
        for _ in range(iterations):
            mid = (lo + hi) / 2.0
            c = with_changes(case, buy_down_usd_kwh=mid, buy_down_years=h)
            if _running_pv(run(c), rate) < 0:
                lo = mid
            else:
                hi = mid
        sub = hi
    covered = with_changes(case, buy_down_usd_kwh=sub, buy_down_years=h) if sub else case
    # the capital gap: the grant share of capex, paid as it is spent, for NPV zero; the top
    # of the search, all the capex, is evaluated first, so a share is never returned that
    # does not close the account
    share: float | None = 0.0
    if npv(run(covered).real["project"], rate) < -tol:
        if not closes_with_all_capex(covered):
            share = None
            note_moved("not reachable")
        else:
            # the top of the search, all the capex, closes: the guard above evaluated it. The
            # bisection moves its top only to a midpoint that closes, so the share it returns always
            # closes, and a bisection whose top fails to close cannot be reached by construction (no
            # test reaches one)
            lo, hi = 0.0, 1.0
            for _ in range(iterations):
                mid = (lo + hi) / 2.0
                c = with_changes(covered, capital_grant_phased=mid)
                if npv(run(c).real["project"], rate) < 0:
                    lo = mid
                else:
                    hi = mid
            share = hi
    kwh_year = float(np.mean(demand.kwh())) if h else 0.0
    status = (
        "needs_operating_subsidy"
        if sub > 0
        else ("capital_gap" if share is None or share > 0 else "viable")
    )
    message = NEEDS_OPERATING_SUBSIDY if sub > 0 else None
    if share is None:
        message = NOT_REACHABLE
    return GapSplit(
        status=status,
        message=message,
        operating_cost_usd_kwh=op_cost,
        revenue_usd_kwh=rev,
        operating_margin_usd_kwh=rev - op_cost,
        operating_subsidy_usd_kwh=sub,
        operating_subsidy_per_connection_year_usd=sub * kwh_year / conn if conn > 0 else 0.0,
        capital_grant_share=share,
        capital_gap_usd=None if share is None else share * capex_total,
        capital_gap_per_connection_usd=(
            share * capex_total / conn if share is not None and conn > 0 else None
        ),
        capital_gap_pv_usd=None if share is None else share * capex_pv,
        npv_lens_usd=npv0,
        reachable=share is not None,
        kwh_pv=kwh_pv,
        connections_year5=conn,
    )


def support_reaches(tariff: Tariff, demand: Demand, case: Case, split: GapSplit) -> bool:
    """Whether a split's support closes the account at the WACC, the rate the subsidy
    table's rule reads: its operating subsidy on every kWh sold over the horizon and
    its grant of capex, the NPV at the WACC at zero or above, within the solver's tolerance.
    The split itself is sized at the lens rate, which under the planner lens is the social
    rate, so a split that closes there need not close at the WACC."""
    if not split.reachable or split.capital_grant_share is None:
        return False
    c = case
    if split.operating_subsidy_usd_kwh:
        c = with_changes(
            c, buy_down_usd_kwh=split.operating_subsidy_usd_kwh, buy_down_years=demand.years
        )
    if split.capital_grant_share:
        c = with_changes(c, capital_grant_phased=split.capital_grant_share)
    a, m = evaluate(tariff, demand, c)
    tol = 1e-5 * max(npv(a.real["capex"], case.finance.wacc_real), 1.0)
    return bool(m.npv_wacc_usd >= -tol)


def with_changes(case: Case, **changes: Any) -> Case:
    """The case with some support, finance, collection or currency terms changed (for
    the waterfall, the subsidy table and the tornado)."""
    parts: dict[str, Any] = {}
    for name in ("support", "finance", "collection", "currency", "costs"):
        obj = getattr(case, name)
        mine = {k: v for k, v in changes.items() if hasattr(obj, k)}
        if mine:
            parts[name] = replace(obj, **mine)
    return replace(case, **parts)


def isfinite(x: float | None) -> bool:
    return x is not None and math.isfinite(x)
