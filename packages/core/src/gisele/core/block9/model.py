"""Block 9, revenue, tariff and business model.

Does this system pay for itself at the offered price, and if not, what is the gap per
connection at the country's cost of capital, under each operating model, and which
instruments close it. Built on the annual model of `cashflow` (both currencies at
once, tax, hard-currency debt), from blocks 3, 4 and 8 and the country table:

- 3.1 the offer as tariffs by class (households, productive users, public facilities)
  and the connection fee with its instalments, checked against the country's cap
  with a breach flag rather than clipped;
- 3.2 revenue by class times the payment rate of the collection channel less the
  operating model's non-technical losses; the collection cost is a share of revenue
  (it goes back to block 8's collection line);
- 3.3 the four operating models side by side, each with its staffing (block 8's
  table), channel, tax treatment and cost of capital;
- 3.4 the financing structure, the WACC from the country row (its rate when the
  country table has it, a placeholder until then, printed on every output) and the six
  de-risking toggles with placeholder deltas, each moving a cash flow or a rate
  component, never both, the mapping printed;
- 3.5 the twenty-year model in both currencies and the metrics, under both lenses;
- 3.6 the cost-reflective tariff (NPV zero at the WACC), the regulator's method, the
  affordable tariff read from block 3's curve, the subsidy table and the benchmarks;
- 3.7 grid arrival with the country's compensation rule;
- 3.8 the Monte Carlo and the tornado.

The affordability loop (cost-reflective mode alternating `solve_tariff` and block 3's `decide`)
belongs to the orchestrator; here the demand is block 3's at the offer and the cost-reflective
tariff is solved on it (fixed-offer mode).
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import instruments, spv
from gisele.core.block9 import vat as vatm
from gisele.core.params import Param, param, resolve, values, with_defaults
from gisele.core.types import Band, Tag, Value

CODE_VERSION = "block9/37"
# 32's, a project that outlasts the load's recorded years
SERVED_OUTPUT_VERSION = "block9/32"
# 31's, a currency bundle that no grant can close, where the load's years reach the horizon
REACHABLE_OUTPUT_VERSION = "block9/31"
# The unselected result keeps its envelope, its version field included.
# 30 changes every run's envelope (the headline's label), so its version moves with it.
UNSELECTED_OUTPUT_VERSION = "block9/30"
# what a run prints where a switch is on or 28's ceiling moved something, with no currency
# bundle that cannot close: 30's bytes, as before 31
MOVED_OUTPUT_VERSION = "block9/30"
# switches left out of the stored parameters while off, so an off run's bytes stay the default's
OFF_SWITCHES = (
    "shs_eligibility",
    "price_arrival_rules",
    "grid_comparison_same_basis",
    "residual_value",
    "residual_value_investor",
)
# the finance structure's parameters stay out of the stored output while it is corporate, so a run
# that leaves it there is the default's bytes
STRUCTURE_PARAMS = ("finance_structure", "dsra_months")
# The interest through a ramp-up stays out of the stored parameters while it is cash-pay, the
# default, so a project or portfolio run that leaves it keeps its bytes
RAMP_PARAMS = ("debt_interest_ramp", "capitalised_interest_years")
CASH_PAY = "paid in cash each year; no capitalised interest, no negative principal"
SPEC = "docs/methods/11-business-model.md"
UNSOURCED = "placeholder until an instrument table is sourced"
OPERATING_MODELS = ("public", "community", "private_local", "private_portfolio")

PARAMS: dict[str, Param] = {
    "shs_eligibility": param(
        False,
        "switch",
        "on compares only kits with sourced product facts and passing tests for the exact "
        "reference service; missing facts mean not established. Off keeps today's nearest-label "
        "proxy. Default off (D).",
    ),
    "operating_model": param(
        "private_local",
        None,
        f"{SPEC}: public, community, private_local or private_portfolio; a private "
        "developer based in the community until the country table names a default (block 8's)",
    ),
    "productive_tariff_ratio": param(
        1.0, "ratio", f"{SPEC}: the productive per-kWh tariff over the household one"
    ),
    "public_billing": param(
        "regulated",
        None,
        "public facilities (schools, health units) are billed at a fixed tariff, the country's "
        "regulated one, whatever tariff the loop tries (regulated); track bills them at the "
        "household tariff times public_tariff_ratio, moving with it",
    ),
    "public_tariff_usd_kwh": param(
        0.15,
        "USD/kWh",
        "the public facilities' fixed tariff, the country's regulated tariff (the run hands it "
        "from the country table); USD 0.15 where the table has none, a placeholder with no "
        "source",
    ),
    "public_tariff_ratio": param(
        1.0,
        "ratio",
        f"{SPEC}: the public-facility tariff over the household one, when public_billing is track",
    ),
    "fixed_charge_usd_month": param(
        0.0, "USD/month", f"{SPEC}: a fixed charge per household, none by default"
    ),
    # the one missed-payment rate: block 3 points here, no number of its own.
    "instalment_default": param(
        0.18,
        "share",
        "share of financed value not repaid when the term has elapsed, of the fee and the "
        "wiring the operator fronts: 18%, CrossBoundary 2021 p. 26, mini-grid appliance "
        "credit in East Africa (20% deposit, 12 months); range 8.5%, the top of Kenya's "
        "Stima connection loans not recovered (1.6 to 8.5% of disbursed value, Kimiti 2023 "
        "p. 13), to 23%, CrossBoundary 2021 p. 26 for Nigeria; a proxy, appliance credit "
        "for connection credit",
        Tag.PROXY,
    ),
    "metering": param(
        "by_model",
        None,
        "collection depends on the metering, prepaid or postpaid; by_model: prepaid for private "
        "and community developers, and for the public model where the country table says its "
        "public mini-grids are prepaid (Mozambique: FUNAE's, Come Zebra et al. 2026 p. 6, "
        "'based on a pre-paid system'), postpaid for the public model elsewhere; editable",
    ),
    "channel": param(
        "prepaid_mobile",
        None,
        f"{SPEC}: how prepaid credit is sold, prepaid_mobile or agent (a postpaid system "
        "bills, channel postpaid); mobile money where block 1 finds coverage, agents otherwise; "
        "block 1's coverage is not computed yet, so mobile money until it is",
    ),
    "payment_rate": param(
        {"prepaid": 0.98, "postpaid_public": 0.8, "postpaid_private": 0.95},
        "share",
        "prepaid 98% (bypass and theft only, whoever operates it); postpaid 80% for a public "
        "operator and 95% for a private or community one, less the operating model's "
        "non-technical loss; placeholders until AMDA's collection rates are in the table",
    ),
    "public_payment_rate": param(
        0.75,
        "share",
        "public facilities on postpaid bills pay this share of them from the ministry's or the "
        f"facility's budget, with no non-technical loss; a placeholder with no source ({SPEC} "
        "lower and slower is known and no source gives a number; 0.75 was set with block 9's first "
        "cut). On prepaid meters they pay as households do: a facility cannot owe, and a tight "
        "budget shows as less use, not unpaid bills",
    ),
    "collection_cost_share": param(
        {"prepaid_mobile": 0.03, "agent": 0.07, "postpaid": 0.05},
        "share of revenue",
        f"{SPEC}: collection cost by channel, placeholders",
    ),
    "non_technical_loss": param(
        {"public": 0.05, "community": 0.05, "private_local": 0.02, "private_portfolio": 0.01},
        "share",
        f"{SPEC}: the non-technical risk register (theft, mismanagement, low collection) "
        "by operating model, off a postpaid payment rate (prepaid's 98% already nets bypass "
        "and theft); placeholders",
    ),
    "community_grant_share": param(
        0.5,
        "share of capex",
        f"{SPEC}: the community model takes the private cost "
        "of capital and a capital grant, 50% of capex by default",
    ),
    "debt_tenor_years": param(10, "years", f"{SPEC}: hard-currency loan, placeholder"),
    "debt_grace_years": param(2, "years", f"{SPEC}: interest only, placeholder"),
    "dscr_covenant": param(1.3, "ratio", f"{SPEC}: minimum DSCR, placeholder"),
    # Both stay out of the stored output while the structure is corporate
    "finance_structure": param(
        "corporate",
        None,
        "corporate (one company and its gearing, a level annuity); project (single-site project "
        "finance: the debt is the most that the P90 cash flow over the covenant repays with "
        "interest paid in cash every year, sculpted to that cover, capped at the debt share, "
        "with a reserve); portfolio (a batch's sites in one SPV, the debt sized the same way on "
        "their cash pooled within each joint path; each site's run stores its paths and keeps "
        "the corporate case, and Portfolio sizes the SPV). The public model carries no debt "
        "under any. The structure moves the equity view (equity IRR, cover, LLCR), never the "
        "capital gap or the subsidy, which stay the unlevered project's",
        choices=(
            ("corporate", "Corporate: one company, its gearing"),
            ("project", "Project finance: debt sized on the P90 cover, sculpted"),
            ("portfolio", "Portfolio SPV: a batch's sites pooled, sized on Portfolio"),
        ),
    ),
    "debt_interest_ramp": param(
        "cash_pay",
        None,
        "how a sculpted loan meets its interest through the ramp-up, under project or portfolio "
        "finance. cash_pay (the default): interest paid in cash every year, so a ramping site's "
        "first year caps the whole loan; capitalised: through the first "
        "block9.capitalised_interest_years years, interest the permitted service does not cover "
        "is added to the balance, and from then on it is paid in cash",
        choices=(
            ("cash_pay", "Cash-pay: interest paid in cash every year"),
            ("capitalised", "Capitalised through the ramp-up years"),
        ),
    ),
    "capitalised_interest_years": param(
        2,
        "years",
        "the ramp-up years, from year 1, through which unpaid interest is capitalised when "
        "block9.debt_interest_ramp is capitalised; placeholder (D): block 9's two-year grace "
        "(block9.debt_grace_years) taken as the length, no lender's term sourced",
    ),
    "dsra_months": param(
        6.0,
        "months",
        "the debt service reserve under project finance, months of the first year's service "
        "funded from equity at close and released at maturity; placeholder (D), no return on "
        "the reserve",
    ),
    "working_capital_share": param(
        0.0,
        "share of revenue",
        f"{SPEC}: none until the country table holds one",
    ),
    "regulatory_life_years": param(
        20, "years", f"{SPEC}: straight-line depreciation in the revenue requirement"
    ),
    "inflation_usd": param(
        0.0235,
        "per year",
        f"{SPEC}: USD inflation, the mean of the IMF World Economic Outlook's projections "
        "for the United States over 2026 to 2031 (April 2026: 3.2, 2.1, 2.2, 2.2, 2.2, 2.2%)",
        Tag.PROXY,
        ("IMF World Economic Outlook, April 2026, PCPIPCH",),
    ),
    "tariff_indexation": param(
        "local_cpi",
        None,
        "local_cpi (indexed to local inflation), local_fixed (fixed in nominal local currency, "
        "the named sensitivity tariff_fixed_nominal) or usd",
    ),
    "depreciation_low": param(
        -0.01,
        "per year",
        f"{SPEC}: the low bundle's real depreciation on top of parity, placeholder",
    ),
    "depreciation_high": param(
        0.03,
        "per year",
        f"{SPEC}: the high bundle's real depreciation on top of parity, placeholder",
    ),
    "devaluation_high": param(
        0.2, "share", f"{SPEC}: the high bundle's one-off devaluation, placeholder"
    ),
    "devaluation_year": param(3, "year", "the high bundle's devaluation year, placeholder"),
    "affordable_share_of_offer": param(
        0.9,
        "share of the offer's take-up",
        "the take-up rule, a sensitivity line: the highest tariff that loses no more "
        "than a tenth of the households who would connect at the offer, the highest on block "
        "3's take-up curve at which take-up (P50) is still at least this share of take-up at "
        f"the offer ({SPEC})",
    ),
    "affordability_rule": param(
        "consumption",
        None,
        "'consumption', the affordable tariff is the highest at which the standard package "
        "costs no more than the share below of the site's median household's monthly "
        "consumption; 'take_up'",
    ),
    "affordability_share": param(
        0.05,
        "share of household consumption",
        "the Multi-Tier Framework's affordability test: the standard consumption package of "
        "365 kWh a year for less than 5% of household income (ESMAP, Bhatia and Angelou "
        "2015, Beyond Connections: Energy Access Redefined, Technical Report 008/15), read "
        "here against consumption, which PIP measures; a placeholder until a Mozambican "
        "threshold is chosen",
    ),
    "affordability_package_kwh_year": param(
        365.0,
        "kWh a year",
        "the Multi-Tier Framework's standard consumption package, 1 kWh a day (ESMAP, Bhatia "
        "and Angelou 2015)",
    ),
    "buy_down_years": param(5, "years", f"{SPEC}: the tariff buy-down's term"),
    "arrival_probability": param(
        0.2,
        "share",
        f"{SPEC}: the grid arrives within the horizon; block 1's grid-arrival risk "
        "is not computed yet (the World Bank grid map is blocked), placeholder",
    ),
    "arrival_year": param(10, "year", f"{SPEC}: the arrival year, placeholder"),
    "price_arrival_rules": param(
        False,
        "switch",
        "on prices each grid-arrival compensation rule GISEle knows (none, book value, "
        "Nigeria's NERC 2026 formula and the NPV of the lost net cash flows) at the arrival "
        "year and probability above, beside the country's own rule; the NPV rule's reading is a "
        "placeholder. Off keeps the country's rule alone. Default off (D).",
    ),
    "toggles": param(
        [],
        None,
        f"{SPEC}: the de-risking toggles switched on for the headline, in the waterfall's "
        "order; none by default",
    ),
    "rbf_placeholder_usd": param(
        400.0,
        "USD per connection",
        f"{SPEC}: a placeholder, the RBF toggle's rate where the country table has none, with "
        "no programme source: no DARES rate is USD 400 (the DARES programme manual's Table 1.7, "
        "p. 43, lists USD 350 to 600 per connection for AC, 500 for group B and 300 for DC)",
    ),
    "vgf_share": param(0.2, "share of capex", f"the viability-gap grant toggle; {UNSOURCED}"),
    "concessional_share": param(
        0.5, "share of the debt", f"the concessional tranche's share; {UNSOURCED}"
    ),
    "concessional_rate_real": param(
        0.01, "per year, real", f"the concessional tranche's rate; {UNSOURCED}"
    ),
    "guarantee_spread_cut": param(
        0.015, "per year", f"the partial credit guarantee's cut in the debt spread; {UNSOURCED}"
    ),
    "hedge_fx_cut": param(
        0.02,
        "per year",
        f"the currency hedge or local lending: the FX component of the debt's country "
        f"premium removed; {UNSOURCED}",
    ),
    "arrival_rule_cut": param(
        0.02,
        "per year",
        f"a clear grid-arrival rule: the stranded-asset premium off the equity cost; {UNSOURCED}",
    ),
    "draws": param(200, "draws", f"{SPEC}: Monte Carlo draws"),
    "grid_predicted_flag_text": param(
        "Predicted grid (gridfinder, an estimate) is {gridfinder} away, against {mapped} on the "
        "mapped line; the reading against it is {reading}.",
        None,
        "the flag's wording",
    ),
    "grid_predicted_flag_country_notes": param(
        {
            "MOZ": "In Mozambique the mapped layers miss most of EDM's 33 kV network, and EDM "
            "lines have been confirmed near several towns where gridfinder draws one, so check on "
            "the ground before relying on the headline distance."
        },
        None,
        "the country's note, from the mapped layers checked against press reports",
    ),
    "grid_predicted_flag_lit_text": param(
        "The settlement shows night lights (VIIRS {year}): it may already be electrified.",
        None,
        "the flag's wording, from VIIRS",
    ),
    "grid_settlement_lit_year": param(
        None,
        "year",
        "set per site from VIIRS over the settlement",
    ),
    "grid_site_note": param(
        "",
        None,
        "what is known about the grid's real supply at this site, such as a line cut for "
        "years; empty unless the user writes it",
    ),
    "grid_detour_factor": param(
        1.3,
        "ratio",
        "the MV route over the straight line where no route along the roads was "
        "found (the grid route step failed or had no roads), placeholder",
    ),
    "grid_offroad_multiplier": param(
        1.5,
        "ratio",
        "the grid extension's MV route runs along the roads; a "
        "km across country is priced at this multiple of a km beside a road (clearing, access, "
        "right of way), which also decides when the route leaves the road; placeholder until "
        "the cost surface has a source",
    ),
    "utility_rate_real": param(
        0.08,
        "per year, real",
        "the utility's rate for the grid option under the investor lens, placeholder",
    ),
    "residual_value": param(
        True,
        "switch",
        ""
        "On, the assets' value at the end of the project (each at its purchase cost times the "
        "share of its life left, straight line; lives from the catalogue, network cable 30 "
        "years) enters the planner's cash flow in the last year. It is never in the cash "
        "available for debt service",
    ),
    "residual_value_investor": param(
        False,
        "switch",
        "the same value in the investor's cash flow, with residual_value on. Off: the country "
        "table records no payment for the assets when a concession ends in its own time "
        "(Mozambique's row covers the grid's arrival alone, Decree 93/2021 Art. 22)",
    ),
    "grid_comparison_same_basis": param(
        True,
        "switch",
        ""
        "Off, the investor lens discounts the mini-grid at the WACC and the grid at "
        "utility_rate_real, and lost energy is charged to the grid alone. On, both options are "
        "discounted at the view's own rate (utility_rate_real is not read) and both pay the cost "
        "of lost load for the energy they do not serve: the grid its outage hours, the mini-grid "
        "block 6's unserved share",
    ),
    "grid_distances_named": param(
        [],
        None,
        "published distances carried as named sensitivities, each {label, km, source}",
    ),
}

# named sensitivities: edits a run can take as a set, with their basis
SENSITIVITIES: dict[str, dict[str, Any]] = {
    "tariff_fixed_nominal": {
        "label": "Tariff fixed in nominal local currency",
        "edits": {"block9.tariff_indexation": "local_fixed"},
        "basis": "the tariff indexed to local inflation by default; fixed in nominal local "
        "currency its real value falls with inflation every year",
    },
}

TOGGLES = (
    ("rbf", "Results-based financing per connection", "cash flow"),
    ("vgf", "Viability-gap grant, a share of the initial capex", "cash flow"),
    ("concessional", "Concessional debt for a tranche", "rate: cost of debt"),
    ("guarantee", "Partial credit guarantee", "rate: debt spread"),
    ("hedge", "Currency hedge or local-currency lending", "rate: FX premium of the debt"),
    ("arrival_rule", "Grid-arrival compensation rule", "rate: stranded-asset premium of equity"),
)


# ------------------------------------------------------------------ inputs and outputs


@dataclass
class BusinessInputs:
    site_id: str
    demand: cf.Demand  # block 3 and 4 at the offer, P50, less the customers left out
    costs: cf.Costs  # block 8's streams
    offer_tariff_usd_kwh: float
    connection_fee_usd: float = 0.0
    upfront_share: float = 1.0
    instalment_months: int = 0
    # the house wiring the household pays (block 3's offer), carried with the fee in the instalments
    # when there are any
    wiring_household_usd: float = 0.0
    lens: str = "investor"
    discount_rate: Value | None = None  # finance.discount_rate: the lens's, with its label
    # the years block 4's load records before the runner holds its last to the horizon; 0, every
    # year
    served_years: int = 0
    wacc: Value | None = None  # the investor lens's rate, whatever the lens
    social_rate: float = 0.06
    finance_components: Mapping[str, float] = field(default_factory=dict)
    country: Mapping[str, Any] = field(default_factory=dict)
    country_source: str = "country-table"
    # block 8: capex band, the taxes' share of capex, staffing cost by operating model
    capex_band: tuple[float, float, float] | None = None
    tax_share_of_capex: float = 0.0
    vat_share_of_capex: float = 0.0  # block 8's VAT alone, for the VAT recovery
    # the debt's currency (finance.debt_currency) and the hedge's cost, real points
    debt_currency: str = "hard"
    hedge_cost_points: float = 0.0
    staff_by_model: Mapping[str, np.ndarray] = field(default_factory=dict)  # 0..H
    block8_model: str | None = None  # the model block 8's opex used
    # block 3: the site's households' consumption at the 20th, 50th and 80th percentile
    # (household_month_usd and _lcu, the currency and the rate)
    consumption: Mapping[str, Any] | None = None
    # block 3: the take-up curve (tariff -> share of households at P50) and the draws
    curve_x: Sequence[float] = ()
    curve_share: Sequence[float] = ()
    offer_share: float | None = None  # block 3's P50 take-up at the offer (its own draws)
    household_draws: np.ndarray | None = None  # draws x years, connected households
    service_levels: Sequence[tuple[float, float]] = ()  # (W, kWh/month)
    monthly_spend_usd: float | None = None  # block 3's central monthly WTP median
    # block 4: the generator baseline
    diesel_usd_l: float | None = None
    genset_kwh_per_litre: float | None = None
    # catalogue rows for the benchmarks and the grid comparison (central values)
    catalogue: Mapping[str, float] = field(default_factory=dict)
    catalogue_bands: Mapping[str, tuple[float, float, float]] = field(default_factory=dict)
    shs_product_facts: Mapping[str, Any] = field(default_factory=dict)
    grid: Any = None  # grid.GridInputs, built by the caller
    # The site's population grows, so the support is also given per connection of the final year,
    # beside the headline's year 5
    growing: bool = False
    # The assets' value at the end (`residual.residual`), with the switch on
    residual: Mapping[str, Any] | None = None
    assumptions: Mapping[str, Any] | None = None
    seed: int = 20260924
    # block 6: the network's technical losses it serves: annual_kwh, share, generation_cost_usd_kwh,
    # meter_kwh and year, for the line that prices them
    technical_losses: Mapping[str, Any] | None = None
    # the affordability loop's passes need the tariffs and the gap only
    lite: bool = False
    # defaults the run hands block 9: name -> (value, basis), tagged default; a user's edit still
    # overrides them
    defaults: Mapping[str, tuple[Any, str]] = field(default_factory=dict)


class BusinessResult(BaseModel):
    site_id: str
    status: str  # computed, no_demand, not_computed
    message: str | None = None
    lens: str
    cost_of_capital: dict[str, Any] = Field(default_factory=dict)
    offer: dict[str, Any] = Field(default_factory=dict)
    cap: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    tariffs: dict[str, Any] = Field(default_factory=dict)
    gap: dict[str, Any] = Field(default_factory=dict)
    currency: dict[str, Any] = Field(default_factory=dict)
    operating_models: list[dict[str, Any]] = Field(default_factory=list)
    toggles: dict[str, Any] = Field(default_factory=dict)
    subsidies: dict[str, Any] = Field(default_factory=dict)
    benchmarks: list[dict[str, Any]] = Field(default_factory=list)
    grid_arrival: dict[str, Any] = Field(default_factory=dict)
    tornado: list[dict[str, Any]] = Field(default_factory=list)
    distributions: dict[str, Band] = Field(default_factory=dict)
    grid_comparison: dict[str, Any] = Field(default_factory=dict)
    technical_losses: dict[str, Any] = Field(default_factory=dict)
    sensitivities: dict[str, Any] = Field(default_factory=dict)
    portfolio_row: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    parameters: dict[str, Value] = Field(default_factory=dict)
    code_version: str = CODE_VERSION
    annual: Any = Field(default=None, exclude=True)  # the table, written as Parquet


def _usable(xs: Any) -> bool:
    """Every value a finite number above zero."""
    return bool(xs) and all(
        isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x) and x > 0
        for x in xs
    )


def _r(x: float | None, digits: int = 2) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), digits)


def _v(x: float | None, unit: str, tag: Tag, note: str, digits: int = 4) -> Value:
    if x is None or not np.isfinite(x):
        return Value.unavailable(note, unit=unit)
    return Value(value=round(float(x), digits), unit=unit, tag=tag, note=note)


TECHNICAL_LOSSES_RULE = (
    "block 7's lines and transformers lose this energy between the power house and the "
    "meters; block 6 serves it, so the supply block 8 costs is sized and "
    "fuelled for it and every tariff here carries it, none added again; revenue is on "
    "the meters' kWh, the cost here at block 6's generation cost in its design year"
)


def technical_losses(tl: Mapping[str, Any] | None) -> dict[str, Any]:
    """The network's losses block 6 serves, priced at its generation cost: the energy,
    its share of what the supply serves, the cost a year and per kWh sold."""
    if not tl:
        return {}
    kwh = float(tl.get("annual_kwh") or 0.0)
    lcoe = float(tl.get("generation_cost_usd_kwh") or 0.0)
    meters = float(tl.get("meter_kwh") or 0.0)
    cost = kwh * lcoe
    return {
        "annual_kwh": _r(kwh, 1),
        "share_of_supply": _r(float(tl.get("share") or 0.0), 6),
        "generation_cost_usd_kwh": _r(lcoe, 4),
        "cost_usd_year": _r(cost, 2),
        "usd_per_kwh_sold": _r(cost / meters, 5) if meters > 0 else None,
        "year": int(tl.get("year") or 0) or None,
        "rule": TECHNICAL_LOSSES_RULE,
    }


# ------------------------------------------------------------------ the case


@dataclass
class _Setup:
    p: dict[str, Any]
    model: str
    tariff: cf.Tariff
    case: cf.Case
    rbf_rate: float
    rbf_source: str
    cap: float | None
    cap_note: str
    collection: dict[str, Any] = field(default_factory=dict)
    instrument: dict[str, Any] | None = None
    vat: dict[str, Any] | None = None  # the VAT recovery, when a share is set
    debt: dict[str, Any] | None = None  # the debt currency's record, when it isn't hard (4.4)
    structure: dict[str, Any] | None = None  # the finance structure's record, when not corporate


def _country_float(row: Mapping[str, Any], key: str) -> float | None:
    raw = row.get(key)
    try:
        return float(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


def debt_terms(
    inp: BusinessInputs, model: str, kd: float
) -> tuple[str, float, dict[str, Any] | None]:
    """The debt's currency, its real rate and the record: hard currency at `kd` by default; local at
    the country table's real local lending rate, refused with a note and kept hard where the country
    has none; or hard with the priced hedge on the rate. The public model carries no debt, so it has
    no record."""
    asked = str(inp.debt_currency or "hard")
    if asked == "hard" or model == "public":
        return "hard", kd, None
    record: dict[str, Any] = {
        "asked": asked,
        "hard_rate_real": round(kd, 6),
        "source": "docs/methods/11-business-model.md",
    }
    if asked == "hard_hedged":
        hedge = float(inp.hedge_cost_points)
        record.update(
            used="hard_hedged",
            rate_real=round(kd + hedge, 6),
            hedge_cost_points=round(hedge, 6),
            note="hard-currency debt with a priced hedge: the hedge's cost on the debt rate",
        )
        return "hard_hedged", kd + hedge, record
    local = _country_float(inp.country, "local_lending_rate_real")
    if asked == "local" and local is not None:
        record.update(
            used="local",
            rate_real=round(local, 6),
            note="the debt drawn and serviced in local currency at the country's real local "
            "lending rate: its service carries no exchange-rate exposure",
        )
        return "local", local, record
    where = inp.country.get("iso3") or "the country"
    why = (
        f"the country table has no local lending rate for {where}"
        if asked == "local"
        else f"unknown debt currency {asked!r}"
    )
    record.update(
        used="hard",
        rate_real=round(kd, 6),
        note=f"local-currency debt refused: {why}; the debt stays in hard currency",
    )
    return "hard", kd, record


def _finance(inp: BusinessInputs, p: Mapping[str, Any], model: str) -> cf.Finance:
    fc = dict(inp.finance_components)
    wacc = float(inp.wacc.value) if inp.wacc is not None and inp.wacc.value is not None else 0.12
    tax = float(fc.get("corporate_tax_rate", 0.3))
    if model == "public":  # the public project: the social rate, no corporate tax
        wacc_m, tax = inp.social_rate, 0.0
    else:
        wacc_m = wacc
    row = inp.country
    dep = _country_float(row, "tax_depreciation_years")
    carry = _country_float(row, "tax_loss_carry_years")
    debt_share = float(fc.get("debt_share", 0.6))
    kd = float(fc.get("cost_of_debt_real", 0.08))
    used, rate, _record = debt_terms(inp, model, kd)
    if used != "hard":  # the debt's rate moves the WACC through its share, after tax
        wacc_m = wacc_m + debt_share * (rate - kd) * (1.0 - tax)
    return cf.Finance(
        wacc_real=wacc_m,
        social_rate_real=inp.social_rate,
        lens=inp.lens,
        tax_rate=tax,
        depreciation_years=int(dep) if dep else 8,
        loss_carry_years=int(carry) if carry else 5,
        tranches=(
            cf.Tranche(
                share=debt_share,
                rate_real=rate,
                tenor=int(p["debt_tenor_years"]),
                grace=int(p["debt_grace_years"]),
                currency="local" if used == "local" else "hard",
            ),
        )
        if model != "public"
        else (),
        dscr_covenant=float(p["dscr_covenant"]),
        working_capital_share=float(p["working_capital_share"]),
        regulatory_life_years=int(p["regulatory_life_years"]),
    )


def metering(model: str, p: Mapping[str, Any], row: Mapping[str, Any]) -> tuple[str, str]:
    """The run's metering, prepaid or postpaid, and where it came from."""
    chosen = str(p["metering"])
    if chosen in ("prepaid", "postpaid"):
        return chosen, "the run's choice"
    if model != "public":
        return "prepaid", "default for a private or community developer"
    public = str(row.get("public_metering") or "").strip().lower()
    if public in ("prepaid", "postpaid"):
        return public, f"country table: {row.get('public_metering_note') or public}"
    return "postpaid", "default for a public operator, none on record for the country"


def _collection(model: str, p: Mapping[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
    """Payment rates and the collection channel from the metering and the model."""
    meter, basis = metering(model, p, row)
    rates = dict(p["payment_rate"])
    ntl = float(dict(p["non_technical_loss"]).get(model, 0.02))
    if meter == "prepaid":
        channel = str(p["channel"]) if str(p["channel"]) in ("prepaid_mobile", "agent") else "agent"
        if model == "community" and channel == "prepaid_mobile":
            channel = "agent"
        household = float(rates.get("prepaid", 0.98))
        # a prepaid facility cannot owe: a tight budget shows as less use, not unpaid bills, so it
        # pays as households do
        public = household
    else:
        channel = "postpaid"
        key = "postpaid_public" if model == "public" else "postpaid_private"
        household = float(rates.get(key, 0.9)) * (1.0 - ntl)
        # postpaid bills paid from a budget at the public payment rate, a placeholder, with no
        # non-technical loss
        public = float(p["public_payment_rate"])
    return {
        "metering": meter,
        "metering_basis": basis,
        "channel": channel,
        "household": household,
        "public": public,
        "non_technical_loss": 0.0 if meter == "prepaid" else ntl,
    }


def _setup(inp: BusinessInputs, model: str | None = None) -> _Setup:
    params_in = resolve(with_defaults(PARAMS, inp.defaults), inp.assumptions, "block9")
    p = values(params_in)
    model = model or str(p["operating_model"])
    col = _collection(model, p, inp.country)
    channel = str(col["channel"])
    rate = float(col["household"])
    t = float(inp.offer_tariff_usd_kwh)
    # public facilities at the country's regulated tariff, fixed, unless they track the household
    # tariff
    fixed = str(p["public_billing"]) != "track"
    tariff = cf.Tariff(
        household=t,
        productive=t * float(p["productive_tariff_ratio"]),
        public=float(p["public_tariff_usd_kwh"]) if fixed else t * float(p["public_tariff_ratio"]),
        fixed_usd_month=float(p["fixed_charge_usd_month"]),
        connection_fee=float(inp.connection_fee_usd),
        upfront_share=float(inp.upfront_share),
        instalment_months=int(inp.instalment_months),
        instalment_default=float(p["instalment_default"]),
        wiring_usd=float(inp.wiring_household_usd),
        public_fixed=fixed,
    )
    row = inp.country
    costs = inp.costs
    # the operating model's staffing (block 8's table) in place of block 8's default
    default = inp.staff_by_model.get(inp.block8_model or str(p["operating_model"]))
    mine = inp.staff_by_model.get(model)
    if default is not None and mine is not None:
        costs = replace(costs, opex=costs.opex - default + mine)
    if model == "public" and inp.tax_share_of_capex:  # the public project pays no VAT or duty
        keep = 1.0 - float(inp.tax_share_of_capex)
        costs = replace(costs, capex=costs.capex * keep, replacement=costs.replacement * keep)
    # the VAT recovery: 0 by default, and never the public model's
    share = float(vatm.settings(inp.assumptions)["vat_recoverable_share"] or 0.0)
    costs, vat_record = vatm.recover(costs, model, share, float(inp.vat_share_of_capex))
    social = inp.lens in ("planner", "public")
    if (
        p["residual_value"]
        and inp.residual is not None
        and (social or p["residual_value_investor"])
    ):
        costs = replace(costs, residual_usd=float(inp.residual["total_usd"]))
    grant = float(p["community_grant_share"]) if model == "community" else 0.0
    arrival_rule = str(row.get("grid_arrival_compensation") or "none")
    currency = cf.Currency(
        fx0=_country_float(row, "fx_per_usd") or 1.0,
        inflation_usd=float(p["inflation_usd"]),
        inflation_differential=_country_float(row, "inflation_differential") or 0.0,
        # the user's edit, else the country table's, else the default (local inflation)
        indexation=str(
            p["tariff_indexation"]
            if "block9.tariff_indexation" in (inp.assumptions or {})
            else (row.get("tariff_indexation") or p["tariff_indexation"])
        ),
    )
    rbf = _country_float(row, "rbf_usd_per_connection")
    rbf_source = (
        f"country table: {row.get('rbf_note')}"
        if rbf is not None
        else f"placeholder, no rate on record ({row.get('rbf_note') or 'country table'})"
    )
    cap = _country_float(row, "tariff_cap_usd_kwh")
    cap_note = "the country table's regulated cap"
    if cap is None:
        cap = _country_float(row, "minigrid_tariff_usd_kwh")
        cap_note = (
            "no numeric cap on record; the tariff mini-grids charge today stands in as the de "
            f"facto cap ({row.get('minigrid_tariff_source') or 'country table'})"
        )
    case = cf.Case(
        costs=costs,
        collection=cf.Collection(
            household=rate,
            productive=rate,
            public=float(col["public"]),
            cost_share=float(dict(p["collection_cost_share"]).get(channel, 0.05)),
        ),
        currency=currency,
        finance=_finance(inp, p, model),
        support=cf.Support(capital_grant_share=grant, compensation=arrival_rule),
    )
    case, instrument = instruments.select(case, inp.demand.years, inp.assumptions)
    case, structure = _project_finance(case, tariff, inp, p, model)
    return _Setup(
        p=p,
        model=model,
        tariff=tariff,
        case=case,
        rbf_rate=rbf if rbf is not None else float(p["rbf_placeholder_usd"]),
        rbf_source=rbf_source,
        cap=cap,
        cap_note=cap_note,
        collection=col,
        instrument=instrument,
        vat=vat_record,
        debt=debt_terms(
            inp, model, float(dict(inp.finance_components).get("cost_of_debt_real", 0.08))
        )[2],
        structure=structure,
    )


PROJECT_RULE = (
    "single-site project finance: each year of the tenor the permitted "
    "service is the P90 cash flow available for debt service over the covenant; the debt "
    "is the most that service repays with interest paid in cash every year, capped at the "
    "debt share of the capex net of grants (a capped loan scales the service down); the "
    "reserve is funded at close and released at maturity"
)


def _p90_cfads(case: cf.Case, tariff: cf.Tariff, inp: BusinessInputs, draws: int) -> np.ndarray:
    """The P90 cash flow available for debt service, year by year in nominal USD: the 10th
    percentile across draws of block 9's own uncertainties (block 3's households, block 8's
    capex band, the payment rate; `_monte_carlo`'s draws on their own stream), each draw's
    cash flow taxed as the unlevered project is, so the sizing does not lean on its own tax
    shield."""
    return np.asarray(np.percentile(_cfads_paths(case, tariff, inp, draws), 10, axis=0))


def _cfads_paths(case: cf.Case, tariff: cf.Tariff, inp: BusinessInputs, draws: int) -> np.ndarray:
    """The cash flow available for debt service on every draw, draws x (years + 1) in nominal USD
    (`_p90_cfads`'s paths)."""
    rng = np.random.default_rng([inp.seed, 46])
    d = inp.demand
    hh = inp.household_draws
    band = inp.capex_band
    rows = []
    for i in range(draws):
        k_hh = 1.0
        if hh is not None and len(hh):
            row = hh[i % len(hh)]
            med = np.median(hh[:, -1]) if hh.shape[1] else 0.0
            k_hh = float(row[-1] / med) if med > 0 else 1.0
        u = rng.random(2)
        if band and band[1] > 0:
            lo, mid, hi = band
            k_c = (
                (lo + (mid - lo) * u[0] * 2) / mid
                if u[0] < 0.5
                else (mid + (hi - mid) * (u[0] - 0.5) * 2) / mid
            )
        else:
            k_c = 0.85 + 0.35 * u[0]
        pay = float(np.clip(case.collection.household + (u[1] - 0.5) * 0.1, 0.5, 1.0))
        c = cf.with_changes(case, capex=case.costs.capex * k_c, household=pay, productive=pay)
        a = cf.evaluate(tariff, d.scaled(households=k_hh), c)[0]
        u_ = a.usd
        rows.append(u_["ebitda"] - u_["tax_unlevered"] - u_["replacement"] - u_["working_capital"])
    return np.vstack(rows)


def _project_finance(
    case: cf.Case, tariff: cf.Tariff, inp: BusinessInputs, p: Mapping[str, Any], model: str
) -> tuple[cf.Case, dict[str, Any] | None]:
    """The finance structure: the case as it is under corporate, and under project the private
    models' debt sculpted on the P90 cover, with its record."""
    structure = str(p["finance_structure"])
    # the affordability loop's lite passes keep the tariffs and the gap, which the
    # structure never moves, so they skip its draws
    if structure == "corporate" or inp.lite:
        return case, None
    f = case.finance
    if model == "public" or not f.tranches:
        return case, {
            "structure": structure,
            "status": "no_debt",
            "note": "the public model carries no debt under any finance structure",
        }
    if any(t.currency == "local" for t in f.tranches):
        return case, {
            "structure": structure,
            "status": "not_computed",
            "note": f"{structure} finance with local-currency debt is not modelled yet: the "
            "run keeps the debt currency's corporate schedule",
        }
    tr = f.tranches[0]
    draws = int(p["draws"])
    accrue = _capitalised_years(p, int(tr.tenor))
    if structure == "portfolio":
        return case, _portfolio_paths(case, tariff, inp, p, draws, accrue)
    cfads = _p90_cfads(case, tariff, inp, draws)
    years = len(cfads) - 1
    tenor = min(int(tr.tenor), years)
    service = np.zeros(years + 1)
    service[1 : tenor + 1] = np.maximum(cfads[1 : tenor + 1], 0.0) / float(f.dscr_covenant)
    sized = replace(
        f,
        sculpted_service_usd=tuple(float(x) for x in service),
        dsra_months=float(p["dsra_months"]),
        capitalised_years=min(accrue, tenor),
    )
    c = replace(case, finance=sized)
    # the debt as the headline evaluation draws it: the cap and the base are its own
    a = cf.evaluate(tariff, inp.demand, c)[0]
    drawn = float(a.debt["balance"][0])
    r = (1.0 + tr.rate_real) * (1.0 + case.currency.inflation_usd) - 1.0
    capacity = float(cf.debt_capacity(service, r, sized.capitalised_years)[0])
    paid = a.debt["interest"] + a.debt["principal"]
    ramp = _ramp_record(sized.capitalised_years, a.debt)
    return c, {
        "structure": "project",
        "status": "computed",
        "rule": PROJECT_RULE,
        "debt_usd": round(drawn, 2),
        "capacity_usd": round(capacity, 2),
        "capped": bool(capacity > drawn + 1e-6),
        "debt_share_cap": float(tr.share),
        "dscr_target": float(f.dscr_covenant),
        "tenor_years": tenor,
        "debt_rate_nominal": round(r, 6),
        "sized_on": f"the 10th percentile of {draws} draws (P90) of the cash flow available for "
        "debt service, taxed as the unlevered project",
        # the cash quantile's definition, stored with the case
        "quantile": "numpy.percentile, linear interpolation (type 7), q 0.10, equal weights, "
        "year by year",
        "interest": CASH_PAY if not ramp else ramp["interest"],
        **({} if not ramp else {k: v for k, v in ramp.items() if k != "interest"}),
        "maturity_residual_usd": round(float(a.debt["balance"][-1]), 6),
        "cfads_p90_usd": [round(float(x), 2) for x in cfads],
        "service_usd": [round(float(x), 2) for x in paid],
        "dsra_months": float(p["dsra_months"]),
        "dsra_usd": [round(float(x), 2) for x in a.usd.get("dsra", np.zeros(years + 1))],
    }


PORTFOLIO_NOTE = (
    "the portfolio SPV: this site's cash flow available for debt service "
    "on every draw is stored for its batch, and the batch's Portfolio page sizes one loan on "
    "the sites' pooled cash. This run keeps the corporate case for its own figures; a site "
    "run outside a batch has no pool"
)


def _capitalised_years(p: Mapping[str, Any], tenor: int) -> int:
    """The ramp-up years through which unpaid interest is capitalised: none under cash-pay, the
    default; otherwise `block9.capitalised_interest_years`, at most the tenor."""
    if str(p["debt_interest_ramp"]) != "capitalised":
        return 0
    return max(min(int(p["capitalised_interest_years"]), int(tenor)), 0)


def _ramp_record(years: int, debt: Mapping[str, np.ndarray]) -> dict[str, Any] | None:
    """The record's words for a loan whose ramp-up interest is capitalised; None under cash-pay, so
    the record keeps its bytes. Under capitalisation the schedule's own `principal` is the balance's
    net movement (negative in a year that capitalises), so the record also carries the typed cash
    ledger: the interest accrued, the part of it paid in cash, and the principal paid, the last two
    adding up to `service_usd`."""
    if years <= 0:
        return None
    added = np.asarray(debt.get("capitalised", np.zeros(1)), dtype=np.float64)
    accrued = np.asarray(debt["interest"], dtype=np.float64)
    signed = np.asarray(debt["principal"], dtype=np.float64)
    cap = added if added.shape == accrued.shape else np.zeros_like(accrued)
    return {
        "interest": f"capitalised through the first {years} years "
        "(block9.capitalised_interest_years, a D placeholder): interest the permitted service "
        f"does not cover is added to the balance; paid in cash every year from year "
        f"{years + 1}, never negative principal after",
        "interest_mode": "capitalised",
        "capitalised_years": int(years),
        "capitalised_interest_usd": [round(float(x), 2) for x in added],
        "interest_accrued_usd": [round(float(x), 2) for x in accrued],
        "cash_interest_usd": [round(float(x), 2) for x in accrued - cap],
        "principal_paid_usd": [round(float(x), 2) for x in signed + cap],
        "ledger": "interest accrued less interest capitalised is the interest paid in cash; "
        "the schedule's principal plus interest capitalised is the principal paid; the two "
        "paid lines add up to service_usd. Capitalised interest is repaid as principal, and "
        "after the grid's arrival nothing accrues or is capitalised",
    }


def _portfolio_paths(
    case: cf.Case,
    tariff: cf.Tariff,
    inp: BusinessInputs,
    p: Mapping[str, Any],
    draws: int,
    capitalised_years: int = 0,
) -> dict[str, Any]:
    """The portfolio structure's record: the site's cash paths and the terms it borrows on, for
    `spv.pool`. The case stays corporate: the SPV's loan is the batch's, not this site's."""
    f = case.finance
    tr = f.tranches[0]
    paths = _cfads_paths(case, tariff, inp, draws)
    return {
        "structure": "portfolio",
        "status": "paths",
        "note": PORTFOLIO_NOTE,
        "rule": spv.RULE,
        "paths": spv.PATHS,
        "cap_usd": round(cf.debt_base(case.costs, case.support) * float(tr.share), 2),
        "debt_share_cap": float(tr.share),
        "rate_real": float(tr.rate_real),
        "inflation_usd": float(case.currency.inflation_usd),
        "tenor_years": int(tr.tenor),
        "grace_years": int(tr.grace),
        "dscr_target": float(f.dscr_covenant),
        "dsra_months": float(p["dsra_months"]),
        "seed": int(inp.seed),
        "draws": int(draws),
        # Only when the ramp-up's interest is capitalised
        **({"capitalised_years": int(capitalised_years)} if capitalised_years > 0 else {}),
        "paths_usd": [[round(float(x), 2) for x in row] for row in paths],
    }


def _toggle_case(s: _Setup, inp: BusinessInputs, name: str, case: cf.Case) -> cf.Case:
    """One de-risking toggle on the case: a cash flow or a rate component, never both."""
    p = s.p
    fc = dict(inp.finance_components)
    f = case.finance
    if name == "rbf":
        return cf.with_changes(case, rbf_usd=case.support.rbf_usd + s.rbf_rate)
    if name == "vgf":
        return cf.with_changes(
            case, capital_grant_share=case.support.capital_grant_share + float(p["vgf_share"])
        )
    if s.model == "public":
        return case  # the public model borrows at the sovereign rate: no rate toggles
    kd = f.tranches[0].rate_real if f.tranches else float(fc.get("cost_of_debt_real", 0.08))
    d = sum(t.share for t in f.tranches)
    ke = float(fc.get("cost_of_equity_real", 0.22))
    t = f.tax_rate
    if name == "concessional":
        share = float(p["concessional_share"])
        tr = (
            replace(f.tranches[0], share=d * (1 - share)),
            replace(f.tranches[0], share=d * share, rate_real=float(p["concessional_rate_real"])),
        )
        kd_eff = (1 - share) * kd + share * float(p["concessional_rate_real"])
        return cf.with_changes(
            case, tranches=tr, wacc_real=f.wacc_real - d * (kd - kd_eff) * (1 - t)
        )
    if name == "hedge" and s.debt is not None and s.debt.get("used") != "hard":
        return case  # the debt currency switch wins over the legacy toggle
    if name in ("guarantee", "hedge"):
        cut = float(p["guarantee_spread_cut" if name == "guarantee" else "hedge_fx_cut"])
        cut_tr = tuple(replace(x, rate_real=max(x.rate_real - cut, 0.0)) for x in f.tranches)
        return cf.with_changes(case, tranches=cut_tr, wacc_real=f.wacc_real - d * cut * (1 - t))
    if name == "arrival_rule":
        cut = float(p["arrival_rule_cut"])
        _ = ke
        return cf.with_changes(case, wacc_real=f.wacc_real - (1 - d) * cut)
    return case


# ------------------------------------------------------------------ the parts


def share_at(xs: Sequence[float], shares: Sequence[float], t: float) -> float | None:
    """Block 3's P50 take-up at tariff `t`, read from its curve by linear interpolation."""
    if not len(xs):
        return None
    return float(
        np.interp(t, np.asarray(xs, dtype=np.float64), np.asarray(shares, dtype=np.float64))
    )


def affordable_words(keep: float) -> str:
    """The affordable tariff's rule in words: 0.9 reads "a tenth"."""
    lost = 1.0 - float(keep)
    part = "a tenth" if abs(lost - 0.1) < 1e-9 else f"{lost:.0%}"
    return (
        f"the highest tariff that loses no more than {part} of the households who would "
        "connect at the offer"
    )


def consumption_tariffs(
    consumption: Mapping[str, Any] | None, p: Mapping[str, Any]
) -> dict[str, dict[str, Any]] | None:
    """The tariff the site's 20th, 50th and 80th percentile households could afford: the highest at
    which the standard package costs no more than the share of their monthly consumption."""
    if not consumption or not consumption.get("household_month_usd"):
        return None
    if not _usable(consumption.get("household_month_usd")):
        # a non-finite or non-positive consumption is no read
        return None
    share = float(p["affordability_share"])
    package = float(p["affordability_package_kwh_year"])
    kwh_month = package / 12.0
    usd = list(consumption["household_month_usd"])
    lcu = list(consumption.get("household_month_lcu") or [None] * len(usd))
    qs = list(consumption.get("quantiles") or [0.2, 0.5, 0.8])
    cur = consumption.get("currency") or ""
    fx = consumption.get("fx_per_usd")
    out: dict[str, dict[str, Any]] = {}
    for q, u, loc in zip(qs, usd, lcu, strict=True):
        name = f"p{round(float(q) * 100)}"
        who = "median" if name == "p50" else f"{name[1:]}th percentile"
        tariff = max(share * float(u) / kwh_month, 0.0)
        local = f" ({cur} {tariff * float(fx):.2f}/kWh)" if fx and cur and cur != "USD" else ""
        out[name] = {
            "tariff_usd_kwh": _r(tariff, 4),
            "household": f"the site's {who} household",
            "consumption_usd_month": _r(float(u), 2),
            "consumption_lcu_month": None if loc is None else _r(float(loc), 2),
            "currency": cur,
            "share_of_consumption": share,
            "package_kwh_year": package,
            "rule": f"the highest tariff at which {package:g} kWh a year costs no more than "
            f"{share:.0%} of the site's {who} household's consumption (USD {float(u):,.2f} a "
            f"month): USD {tariff:.3f}/kWh{local}, the Multi-Tier Framework's test read "
            "against consumption",
        }
    return out


def affordable_tariff(xs: Sequence[float], shares: Sequence[float], target: float) -> float | None:
    """The highest tariff at which the P50 take-up is at least the target share, read
    from block 3's curve by linear interpolation (the curve falls with the price)."""
    if not len(xs):
        return None
    x = np.asarray(xs, dtype=np.float64)
    y = np.asarray(shares, dtype=np.float64)
    if y[0] < target:
        return None
    for i in range(1, len(x)):
        if y[i] < target <= y[i - 1]:
            w = (y[i - 1] - target) / max(y[i - 1] - y[i], 1e-12)
            return float(x[i - 1] + w * (x[i] - x[i - 1]))
    return float(x[-1])  # above the target over the whole curve


def _metrics_dict(m: cf.Metrics) -> dict[str, Any]:
    return {
        "npv_wacc_usd": _r(m.npv_wacc_usd),
        "npv_public_usd": _r(m.npv_public_usd),
        "lens_rate": _r(m.lens_rate, 6),
        "npv_lens_usd": _r(m.npv_lens_usd),
        "project_irr_real": _r(m.project_irr_real, 5),
        "equity_irr_real": _r(m.equity_irr_real, 5),
        "dscr_min": _r(m.dscr_min, 4),
        "dscr_avg": _r(m.dscr_avg, 4),
        "covenant_breach_years": m.covenant_breach_years,
        "llcr": _r(m.llcr, 4),
        "payback_year": m.payback_year,
        "lcos_usd_kwh": _r(m.lcos_usd_kwh, 4),
        "average_tariff_usd_kwh": _r(m.average_tariff_usd_kwh, 4),
        "gap_pv_usd": _r(m.gap_pv_usd),
        "gap_per_connection_usd": _r(m.gap_per_connection_usd),
        "gap_share_of_capex": _r(m.gap_share_of_capex, 4),
        "gap_status": m.gap_status,
        "public_money_pv_usd": _r(m.public_money_pv_usd),
    }


OPERATING_RULE = (
    "the running costs (opex with fuel, collection, replacements) levelised at the lens "
    "rate against the revenue per kWh sold; where they are not covered, the subsidy per kWh "
    "sold, every year, that brings the operating account after tax to zero"
)
CAPITAL_RULE = (
    "the grant share of capex, paid as it is spent, that brings the lens's NPV to zero on "
    "top of a covered operating account; per connection in year 5; it never falls as the "
    "cost of capital rises"
)


def grant_point(g: cf.GapSplit, rate: float) -> dict[str, Any]:
    """The grant per connection at a split, with its parts and rule: the capital gap's present value
    and the operating subsidy's on every kWh sold, over the connections in year 5. The affordability
    loop's lite passes write it beside the gap, and `offer_grant` gives it at the run's own offer;
    block 9's own output does not carry it, so its bytes are kept."""
    return {
        "per_connection_usd": _r(g.grant_per_connection_usd),
        "pv_usd": _r(g.grant_pv_usd),
        "capital_pv_usd": _r(g.capital_gap_pv_usd),
        "operating_pv_usd": _r(g.operating_subsidy_pv_usd),
        "operating_subsidy_usd_kwh": _r(g.operating_subsidy_usd_kwh, 6),
        "kwh_pv": _r(g.kwh_pv, 1),
        "connections_year5": _r(g.connections_year5, 1),
        "rate": _r(rate, 6),
        "reachable": g.reachable,
        "rule": cf.GRANT_RULE,
    }


def offer_grant(inp: BusinessInputs) -> dict[str, Any] | None:
    """The grant per connection at the offer on block 9's own case, as a lite pass writes it
    (`grant_point`): the affordability loop's first pass is the run's own, whose stored block 9
    output does not carry it. The split is block 9's at the offer, the same case and demand; the
    finance structure never moves it (the lite passes skip it for that reason). None where block 9
    computes no gap (no demand, an instrument not computed)."""
    s = _setup(inp)
    if float(inp.demand.kwh().sum()) <= 0:
        return None
    if s.instrument is not None and s.instrument["status"] == "not_computed":
        return None
    g = cf.gap_split(s.tariff, inp.demand, s.case)
    return {
        **grant_point(g, s.case.finance.lens_rate),
        **(_per_final_connection(g, inp.demand) if inp.growing else {}),
    }


def _per_final_connection(g: cf.GapSplit, demand: cf.Demand) -> dict[str, Any]:
    """The same support over the connections of the project's last year."""
    n = float(demand.counted()[demand.years - 1]) if demand.years else 0.0
    pv = g.grant_pv_usd
    return {
        "connections_final": _r(n, 1),
        "per_connection_final_usd": None if pv is None or n <= 0 else _r(pv / n),
    }


def _split(
    tariff: cf.Tariff,
    demand: cf.Demand,
    case: cf.Case,
    iterations: int = 60,
    grant: bool = False,
    growing: bool = False,
) -> dict[str, Any]:
    g = cf.gap_split(tariff, demand, case, iterations)
    final = _per_final_connection(g, demand) if growing else {}
    return {
        # the grant per connection, only where asked: the lite passes'
        **({"grant": {**grant_point(g, case.finance.lens_rate), **final}} if grant else {}),
        "tariff_usd_kwh": _r(tariff.household, 5),
        "status": g.status,
        "message": g.message,
        "operating": {
            "cost_usd_kwh": _r(g.operating_cost_usd_kwh, 4),
            "revenue_usd_kwh": _r(g.revenue_usd_kwh, 4),
            "margin_usd_kwh": _r(g.operating_margin_usd_kwh, 4),
            "subsidy_usd_kwh": _r(g.operating_subsidy_usd_kwh, 4),
            "subsidy_per_connection_year_usd": _r(g.operating_subsidy_per_connection_year_usd),
        },
        "capital": {
            "grant_share_of_capex": _r(g.capital_grant_share, 4),
            "gap_usd": _r(g.capital_gap_usd),
            "per_connection_usd": _r(g.capital_gap_per_connection_usd),
            "pv_usd": _r(g.capital_gap_pv_usd),
        },
        "npv_lens_usd": _r(g.npv_lens_usd),
        # written only when it is false, so a run whose support closes keeps its bytes
        **({} if g.reachable else {"reachable": False}),
    }


PUBLIC_PAYER = "the ministry's or the facility's budget"
PUBLIC_KEYS = (
    "public_billing",
    "public_tariff_usd_kwh",
    "public_tariff_ratio",
    "public_payment_rate",
)


def public_billing(
    s: _Setup, params_in: Mapping[str, Param], row: Mapping[str, Any]
) -> dict[str, Any]:
    """How public facilities are billed and who pays, in the words "public loads billed at X, paid
    by Y", tagged default until the user edits one of the parameters it reads."""
    tags = {params_in[k].tag for k in PUBLIC_KEYS if k in params_in}
    tag = Tag.MEASURED if Tag.MEASURED in tags else Tag.USER if Tag.USER in tags else Tag.DEFAULT
    rate = float(s.case.collection.public)
    fx = float(s.case.currency.fx0 or 1.0)
    cur = str(row.get("currency") or "").strip()
    fixed = s.tariff.public_fixed
    ratio = float(s.p["public_tariff_ratio"])
    t = float(s.tariff.public)
    if fixed:
        local = f" ({cur} {t * fx:.2f})" if cur and fx != 1.0 else ""
        whose = (
            "the country's regulated tariff"
            if params_in["public_tariff_usd_kwh"].tag == Tag.DEFAULT
            else "set by the user"
        )
        billed = f"USD {t:.3f}/kWh{local}, {whose}, fixed whatever tariff the loop tries"
    else:
        times = f" times {ratio:g}" if abs(ratio - 1.0) > 1e-12 else ""
        billed = f"the household tariff{times}, moving with it"
    # prepaid, the rate households pay; postpaid, the public payment rate
    if s.collection.get("metering") == "prepaid":
        paid = f"on prepaid meters, {rate:.0%} collected as from households"
    else:
        placeholder = (
            ", a placeholder" if params_in["public_payment_rate"].tag == Tag.DEFAULT else ""
        )
        paid = f"on postpaid bills, {rate:.0%} of them collected{placeholder}"
    return {
        "text": f"Public loads billed at {billed}, paid by {PUBLIC_PAYER} {paid}.",
        "billing": "fixed" if fixed else "track",
        "tariff_usd_kwh": _r(t, 5) if fixed else None,
        "tariff_local_kwh": _r(t * fx, 4) if fixed and cur else None,
        "currency": cur or None,
        "ratio": None if fixed else ratio,
        "payer": PUBLIC_PAYER,
        "payment_rate": round(rate, 4),
        "tag": tag.value,
        "basis": params_in["public_tariff_usd_kwh" if fixed else "public_tariff_ratio"].basis,
        "keys": [f"block9.{k}" for k in PUBLIC_KEYS],
    }


def _subsidy(tariff: cf.Tariff, d: cf.Demand, case: cf.Case, t_cr: float | None) -> dict[str, Any]:
    sub = cf.subsidy(tariff, d, case, t_cr)
    return {
        "gap_usd_kwh": _r(sub["gap_usd_kwh"], 5),
        "pv_per_connection_usd": _r(sub["pv_per_connection_usd"]),
        "pv_usd": _r(sub["pv_usd"]),
        "kwh_pv": _r(sub["kwh_pv"], 1),
        "connections_year5": _r(sub["connections_year5"], 1),
        "rate": _r(sub["rate"], 6),
        "public_fixed": sub["public_fixed"],
        "rule": sub["rule"],
    }


def _residual_record(inp: BusinessInputs, s: _Setup) -> dict[str, Any]:
    """The assets' value at the end and whether this view counts it, for the output with the switch
    on; nothing with it off."""
    if not s.p["residual_value"] or inp.residual is None:
        return {}
    used = float(s.case.costs.residual_usd)
    note = (
        "in this view's cash flow in the last year, outside the cash available for debt service"
        if used
        else "not in this view: the country table records no payment for the assets when a "
        "concession ends in its own time (block9.residual_value_investor is off)"
    )
    return {"residual_value": {**dict(inp.residual), "applied_usd": _r(used), "note": note}}


def _annual_table(a: cf.Annual) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {"year": list(range(a.years + 1)), "fx": a.fx.tolist()}
    for cur, block in (("real_usd", a.real), ("usd", a.usd), ("local", a.local)):
        for k, v in block.items():
            out[f"{k}_{cur}"] = [round(float(x), 2) for x in v]
    out["kwh_sold"] = [round(float(x), 3) for x in a.kwh]
    out["debt_balance_usd"] = [round(float(x), 2) for x in a.debt["balance"]]
    return out


# ------------------------------------------------------------------ run


def run_business(inp: BusinessInputs) -> BusinessResult:
    """Block 9 for one site. It prints `MOVED_OUTPUT_VERSION` where a switch is on or where
    28's support ceiling moved something the result holds, and
    `UNSELECTED_OUTPUT_VERSION` otherwise; since 30 the two are the same, as the
    headline's label moved on every run. A run with a currency bundle that no grant closes
    holds 31's `reachable: false` there and prints it. A run whose project outlasts the load's
    recorded years, their last held, prints 32. A run with irrigation points prints 33,
    `CODE_VERSION`."""
    with cf.watch_moved() as moved:
        result = _run_business(inp)
    if moved and result.code_version != MOVED_OUTPUT_VERSION:
        result = result.model_copy(update={"code_version": MOVED_OUTPUT_VERSION})
    if bundle_not_reachable(result.currency):
        result = result.model_copy(update={"code_version": REACHABLE_OUTPUT_VERSION})
    if 0 < inp.served_years < len(inp.demand.households):
        result = result.model_copy(update={"code_version": SERVED_OUTPUT_VERSION})
    if inp.demand.uncounted is not None:
        result = result.model_copy(update={"code_version": CODE_VERSION})
    return result


def bundle_not_reachable(currency: Mapping[str, Any]) -> bool:
    """Whether a currency bundle says no grant closes its account (31)."""
    bundles = currency.get("bundles") or {}
    return any(isinstance(b, Mapping) and b.get("reachable") is False for b in bundles.values())


def _run_business(inp: BusinessInputs) -> BusinessResult:
    from gisele.core.block9 import grid as gridmod

    params_in = resolve(with_defaults(PARAMS, inp.defaults), inp.assumptions, "block9")
    s = _setup(inp)
    p = s.p
    d = inp.demand
    # how public facilities are billed, in words, on the page and in the drawer's row
    billing = public_billing(s, params_in, inp.country)
    pb = params_in["public_billing"]
    params_in["public_billing"] = pb.model_copy(update={"basis": f"{billing['text']} {pb.basis}"})
    rate_value = inp.discount_rate
    cost_of_capital = {
        "rate": rate_value,
        "lens": inp.lens,
        "wacc": inp.wacc,
        "social_rate_real": inp.social_rate,
        "components": dict(inp.finance_components),
        "placeholder": bool(
            inp.wacc is not None
            and inp.wacc.tag == Tag.DEFAULT
            and "placeholder" in (inp.wacc.note or "")
        ),
        "label": (inp.wacc.note if inp.wacc is not None else None),
    }
    base = BusinessResult(
        site_id=inp.site_id,
        status="computed",
        lens=inp.lens,
        cost_of_capital=cost_of_capital,
        parameters={
            k: v.as_value()
            for k, v in params_in.items()
            if (k not in OFF_SWITCHES or v.value)
            and (k not in STRUCTURE_PARAMS or p["finance_structure"] != "corporate")
            and (k not in RAMP_PARAMS or p["debt_interest_ramp"] != "cash_pay")
        },
        code_version=(
            MOVED_OUTPUT_VERSION
            if s.instrument is not None or s.p["price_arrival_rules"]
            else UNSELECTED_OUTPUT_VERSION
        ),
        toggles={
            **({} if s.instrument is None else {"instrument_scenario": s.instrument}),
            **({} if s.structure is None else {"finance_structure": s.structure}),
            **_residual_record(inp, s),
        },
        warnings=[s.instrument["message"]]
        if s.instrument is not None and s.instrument["status"] == "not_computed"
        else [],
    )
    notes = [
        "fixed-offer mode: the demand is block 3's at the offer; the affordability loop "
        "(the cost-reflective tariff with block 3's response inside) comes with the "
        "orchestrator",
        "households and productive users pay per kWh at the offer's tariff (productive users "
        "in proportion), the block table's prices at the same rate; "
        f"{billing['text'][0].lower()}{billing['text'][1:]}",
    ]
    if cost_of_capital["placeholder"] and inp.wacc is not None:
        notes.insert(
            0,
            f"cost of capital {float(inp.wacc.value or 0.0):.2%} real is a placeholder "
            "(components, not a published country rate)",
        )
    if float(d.kwh().sum()) <= 0:
        return base.model_copy(
            update={"status": "no_demand", "message": cf.NOT_VIABLE, "notes": notes}
        )

    if s.instrument is not None and s.instrument["status"] == "not_computed":
        return base.model_copy(
            update={"status": "not_computed", "message": s.instrument["message"]}
        )

    # 3.5: the offer
    a, m = cf.evaluate(s.tariff, d, s.case)
    conn5 = float(d.counted()[min(4, d.years - 1)])
    # 3.1: the cap
    breach = s.cap is not None and s.tariff.household > s.cap + 1e-12
    cap = {
        "cap_usd_kwh": s.cap,
        "basis": s.cap_note,
        "breach": bool(breach),
    }
    # 3.6: the tariffs
    solved = cf.solve_tariff(s.tariff, d, s.case)
    regulated = cf.regulator_tariff(s.tariff, d, s.case)
    keep = float(p["affordable_share_of_offer"])
    at_offer = (
        inp.offer_share
        if inp.offer_share is not None
        else share_at(inp.curve_x, inp.curve_share, s.tariff.household)
    )
    target = None if at_offer is None else keep * at_offer
    take_up = None if target is None else affordable_tariff(inp.curve_x, inp.curve_share, target)
    by_consumption = consumption_tariffs(inp.consumption, p)
    # the consumption rule only with a usable median tariff; else the take-up rule
    use_consumption = (
        str(p["affordability_rule"]) == "consumption"
        and by_consumption is not None
        and by_consumption.get("p50", {}).get("tariff_usd_kwh") is not None
    )
    affordable = (
        by_consumption["p50"]["tariff_usd_kwh"] if by_consumption and use_consumption else take_up
    )
    t_cr = solved.get("tariff_usd_kwh")
    cr_breach = t_cr is not None and s.cap is not None and t_cr > s.cap
    tariffs = {
        "offered_usd_kwh": s.tariff.household,
        "cost_reflective": {
            **solved,
            "rule": "the household tariff (other classes in proportion) at which the project "
            "NPV at the WACC is zero, on block 3's demand at the offer",
            "breach": bool(cr_breach),
        },
        "regulator": {
            **{k: (_r(v, 6) if isinstance(v, float) else v) for k, v in regulated.items()},
            "rule": "revenue requirement (operating cost, depreciation, allowed return on "
            "the asset base, grants excluded) over billed sales, NARUC 2020",
        },
        "affordable": {
            "tariff_usd_kwh": _r(affordable, 4),
            "basis": "consumption" if use_consumption else "take_up",
            "share_of_offer": keep,
            "offer_share": _r(at_offer, 4),
            "target_share": _r(target, 4),
            **(by_consumption["p50"] if by_consumption and use_consumption else {}),
            "rule": by_consumption["p50"]["rule"]
            if by_consumption and use_consumption
            else f"{affordable_words(keep)}: the highest tariff on block 3's curve at which "
            f"take-up (P50) is still at least {keep:.0%} of take-up at the offer",
        },
        # the sensitivity lines beside the headline's bound
        "affordable_sensitivities": [
            *(
                [
                    {"name": "consumption_p20", **by_consumption["p20"]},
                    {"name": "consumption_p80", **by_consumption["p80"]},
                ]
                if by_consumption
                else []
            ),
            {
                "name": "take_up_90",
                "tariff_usd_kwh": _r(take_up, 4),
                "share_of_offer": keep,
                "rule": f"{affordable_words(keep)}: the highest tariff on block 3's curve at "
                f"which take-up (P50) is still at least {keep:.0%} of take-up at the offer "
                "",
            },
            *(
                [{"name": "consumption_p50", **by_consumption["p50"]}]
                if by_consumption and not use_consumption
                else []
            ),
        ],
        "cap": cap,
    }
    # the gap in two accounts: the offer, the affordable, the regulated and the cost-reflective
    # (where both accounts close by definition, on the WACC lens)
    gap = {
        # the lite passes carry the grant per connection at their tariff, which the affordability
        # loop minimises; block 9's own output keeps its bytes without it
        **_split(s.tariff, d, s.case, grant=inp.lite, growing=inp.growing),
        # the subsidy that closes the gap at the offer, per connection
        "subsidy": _subsidy(s.tariff, d, s.case, t_cr),
        "connections_year5": _r(conn5, 1),
        # the irrigation points, in the cash flows and not in the per-connection figures
        **(
            {}
            if d.uncounted is None
            else {"irrigation_points_year5": _r(float(d.uncounted[min(4, d.years - 1)]), 1)}
        ),
        "rbf_on_offer_usd": s.rbf_rate,
        "rbf_source": s.rbf_source,
        "operating_rule": OPERATING_RULE,
        "capital_rule": CAPITAL_RULE,
        "at_affordable": None
        if affordable is None
        else _split(s.tariff.scaled(affordable), d, s.case),
        "at_regulated": None
        if regulated.get("tariff_usd_kwh") is None
        else _split(s.tariff.scaled(float(regulated["tariff_usd_kwh"])), d, s.case),
        "at_cost_reflective": None
        if t_cr is None
        else _split(s.tariff.scaled(float(t_cr)), d, s.case),
    }
    if inp.lite:
        return base.model_copy(
            update={
                "offer": {
                    "tariff_household_usd_kwh": s.tariff.household,
                    "public_billing": billing,
                },
                "cap": cap,
                "metrics": {"headline": _metrics_dict(m)},
                "tariffs": tariffs,
                "gap": gap,
                "notes": ["lite: the affordability loop's pass (the tariffs and the gap only)"],
            }
        )
    # the indexation both ways: the real revenue per kWh sold, the two accounts and the
    # cost-reflective tariff, indexed to local inflation and fixed in nominal local currency (the
    # named sensitivity tariff_fixed_nominal)
    indexation: dict[str, Any] = {}
    for how in ("local_cpi", "local_fixed"):
        c_ = cf.with_changes(s.case, indexation=how)
        gi = cf.gap_split(s.tariff, d, c_, 40)
        si = cf.solve_tariff(s.tariff, d, c_)
        indexation[how] = {
            "base": how == s.case.currency.indexation,
            "revenue_usd_kwh_real": _r(gi.revenue_usd_kwh, 4),
            "operating_cost_usd_kwh": _r(gi.operating_cost_usd_kwh, 4),
            "status": gi.status,
            "operating_subsidy_usd_kwh": _r(gi.operating_subsidy_usd_kwh, 4),
            "operating_subsidy_per_connection_year_usd": _r(
                gi.operating_subsidy_per_connection_year_usd
            ),
            "capital_grant_share": _r(gi.capital_grant_share, 4),
            "capital_gap_per_connection_usd": _r(gi.capital_gap_per_connection_usd),
            "cost_reflective_usd_kwh": _r(si.get("tariff_usd_kwh"), 4),
        }
    sensitivities = {
        name: {**spec, **({"figures": indexation["local_fixed"]} if "tariff" in name else {})}
        for name, spec in SENSITIVITIES.items()
    }
    # 3.5a: the currency bundles
    bundles = {}
    for name, extra, deval in (
        ("central", 0.0, 0.0),
        ("low", float(p["depreciation_low"]), 0.0),
        ("high", float(p["depreciation_high"]), float(p["devaluation_high"])),
    ):
        c_ = cf.with_changes(
            s.case,
            extra_depreciation=extra,
            devaluation=deval,
            devaluation_year=int(p["devaluation_year"]) if deval else None,
        )
        gs = cf.gap_split(s.tariff, d, c_, 40)
        bundles[name] = {
            "extra_depreciation": extra,
            "devaluation": deval,
            "status": gs.status,
            "operating_subsidy_usd_kwh": _r(gs.operating_subsidy_usd_kwh, 4),
            "capital_gap_per_connection_usd": _r(gs.capital_gap_per_connection_usd),
            "npv_lens_usd": _r(gs.npv_lens_usd),
            # 31: written only when it is false, as the split's own (`_split`), so a run whose
            # bundles all close keeps its bytes
            **({} if gs.reachable else {"reachable": False}),
        }
    imported = a.usd["imported_costs"] + a.usd["debt_service"]
    if "debt_service_local_currency" in a.usd:  # local debt carries no exchange exposure (4.4)
        imported = imported - a.usd["debt_service_local_currency"]
    currency = {
        "currency": inp.country.get("currency"),
        "fx0": s.case.currency.fx0,
        "inflation_usd": s.case.currency.inflation_usd,
        "inflation_differential": s.case.currency.inflation_differential,
        "inflation_note": inp.country.get("inflation_note"),
        "indexation": s.case.currency.indexation,
        "fx_path": [round(float(x), 4) for x in a.fx],
        "net_open_position_usd": [round(float(x), 2) for x in imported],
        "tariff_path_local": [
            round(float(x), 4)
            for x in (
                s.tariff.household
                * s.case.currency.fx0
                * {
                    "local_fixed": np.ones(d.years + 1),
                    "local_cpi": (1 + s.case.currency.inflation_local) ** np.arange(d.years + 1),
                    "usd": a.fx / s.case.currency.fx0,
                }[s.case.currency.indexation]
            )
        ],
        "bundles": bundles,
    }

    # 3.3: the operating models side by side
    models = []
    for name in OPERATING_MODELS:
        sm = _setup(inp, name)
        mm = cf.evaluate(sm.tariff, d, sm.case)[1]
        gs = cf.gap_split(sm.tariff, d, sm.case, 40)
        sol = cf.solve_tariff(sm.tariff, d, sm.case)
        models.append(
            {
                "model": name,
                "metering": sm.collection.get("metering"),
                "payment_rate": round(sm.case.collection.household, 4),
                "collection_cost_share": sm.case.collection.cost_share,
                "discount_rate": round(sm.case.finance.wacc_real, 6),
                "tax_rate": sm.case.finance.tax_rate,
                "capital_grant_share": sm.case.support.capital_grant_share,
                "staff_usd_year1": _r(float(inp.staff_by_model[name][1]))
                if name in inp.staff_by_model
                else None,
                "status": gs.status,
                "operating_subsidy_usd_kwh": _r(gs.operating_subsidy_usd_kwh, 4),
                "operating_subsidy_per_connection_year_usd": _r(
                    gs.operating_subsidy_per_connection_year_usd
                ),
                "capital_gap_per_connection_usd": _r(gs.capital_gap_per_connection_usd),
                "npv_usd": _r(mm.npv_wacc_usd),
                "cost_reflective_usd_kwh": _r(sol.get("tariff_usd_kwh"), 4),
            }
        )

    # 3.4: the toggles, a waterfall in the order of the list
    order = [t[0] for t in TOGGLES]
    steps = []
    case = s.case
    g0 = cf.gap_split(s.tariff, d, case, 40)
    t0 = t_cr
    for key, label, moves in TOGGLES:
        nxt = _toggle_case(s, inp, key, case)
        g1 = cf.gap_split(s.tariff, d, nxt, 40)
        t1 = cf.solve_tariff(s.tariff, d, nxt).get("tariff_usd_kwh")
        steps.append(
            {
                "toggle": key,
                "label": label,
                "moves": moves,
                "status_after": g1.status,
                "operating_subsidy_before_usd_kwh": _r(g0.operating_subsidy_usd_kwh, 4),
                "operating_subsidy_after_usd_kwh": _r(g1.operating_subsidy_usd_kwh, 4),
                "capital_gap_before_usd": _r(g0.capital_gap_per_connection_usd),
                "capital_gap_after_usd": _r(g1.capital_gap_per_connection_usd),
                "cost_reflective_before_usd_kwh": _r(t0, 5),
                "cost_reflective_after_usd_kwh": _r(t1, 5),
                "wacc_before": round(case.finance.wacc_real, 6),
                "wacc_after": round(nxt.finance.wacc_real, 6),
                "placeholder": True,
            }
        )
        case, g0, t0 = nxt, g1, t1
    on = [t for t in dict.fromkeys(list(p["toggles"])) if t in order]
    toggles = {
        "order": order,
        "on": on,
        "waterfall": steps,
        "mapping": {k: moves for k, _, moves in TOGGLES},
        "note": f"each toggle moves a cash flow or a rate component, never both; the gap in "
        "two accounts (operating subsidy per kWh, capital gap per connection) and the "
        "cost-reflective tariff before and after each; deltas are "
        f"{UNSOURCED}",
    }
    if s.instrument is not None:
        toggles["instrument_scenario"] = s.instrument
    # the two VAT settings, recorded only when set
    if s.vat is not None:
        toggles["vat_recovery"] = s.vat
    if s.debt is not None:  # the debt currency switch, when set
        debt_rec = dict(s.debt)
        if "hedge" in on and debt_rec.get("used") != "hard":
            debt_rec["legacy_hedge_toggle"] = (
                "ignored: the debt currency switch sets the debt's currency and rate"
            )
        toggles["debt_currency"] = debt_rec
    if s.structure is not None:
        toggles["finance_structure"] = s.structure
    toggles.update(_residual_record(inp, s))
    head_case = s.case
    for t in on:
        head_case = _toggle_case(s, inp, t, head_case)
    if on:
        a, m = cf.evaluate(s.tariff, d, head_case)
    if vatm.settings(inp.assumptions)["revenue_basis"] == "billed":
        toggles["revenue_basis"] = vatm.billed(s.tariff, d, head_case, a)

    # 3.6b: the subsidy table, reaching the affordable tariff
    subsidies = _subsidy_table(s, inp, affordable, t_cr)

    # 3.6c: the benchmarks
    benchmarks = _benchmarks(s, inp, t_cr, conn5)

    # 3.7: grid arrival
    arrival = _arrival(s, d)

    # 3.8: tornado and Monte Carlo
    tornado = _tornado(s, inp)
    dist, not_reached, held = _monte_carlo(s, inp)

    # the grid comparison
    grid_out: dict[str, Any] = {}
    row: dict[str, Any] = {}
    if inp.grid is not None:
        grid_out = gridmod.compare(inp.grid, s, inp)
        row = gridmod.portfolio_row(inp, grid_out, gap, t_cr)
    if "rules" in arrival:  # the batch table's columns for P5, with the switch on
        row = {
            **row,
            "arrival_rules": {r["rule"]: r["value_against_none_usd"] for r in arrival["rules"]},
        }

    return base.model_copy(
        update={
            "offer": {
                "tariff_household_usd_kwh": s.tariff.household,
                "tariff_productive_usd_kwh": s.tariff.productive,
                "tariff_public_usd_kwh": s.tariff.public,
                "public_billing": billing,
                "fixed_charge_usd_month": s.tariff.fixed_usd_month,
                "connection_fee_usd": s.tariff.connection_fee,
                "operating_model": s.model,
                "metering": s.collection.get("metering"),
                "metering_basis": s.collection.get("metering_basis"),
                "channel": s.collection.get("channel"),
                "non_technical_loss": s.collection.get("non_technical_loss"),
                "payment_rate_households": round(s.case.collection.household, 4),
                "payment_rate_public": round(s.case.collection.public, 4),
                "collection_cost_share": s.case.collection.cost_share,
                "toggles_on": on,
            },
            "cap": cap,
            "metrics": {
                "headline": _metrics_dict(m),
                "without_toggles": _metrics_dict(cf.evaluate(s.tariff, d, s.case)[1]),
            },
            "tariffs": tariffs,
            # beside the band: the draws no grant closes, written only where there are any, so a run
            # whose every draw closes keeps its bytes
            "gap": gap
            if not not_reached
            else {**gap, "band_not_reachable": _band_not_reachable(not_reached, held, s)},
            "currency": {**currency, "indexation_both_ways": indexation},
            "sensitivities": sensitivities,
            "operating_models": models,
            "toggles": toggles,
            "subsidies": subsidies,
            "benchmarks": benchmarks,
            "grid_arrival": arrival,
            "tornado": tornado,
            "distributions": dist,
            "grid_comparison": grid_out,
            "technical_losses": technical_losses(inp.technical_losses),
            "portfolio_row": row,
            "notes": notes,
            "annual": _annual_table(a),
        }
    )


def _subsidy_table(
    s: _Setup, inp: BusinessInputs, affordable: float | None, t_cr: float | None
) -> dict[str, Any]:
    """What it takes to bring the tariff to the affordable one. Each
    instrument is sized to reach NPV zero at the WACC at the affordable tariff, alone and
    in pairs; the table is sorted by public cost (present value at the social rate)."""
    d = inp.demand
    if affordable is None:
        return {"status": "no_target", "note": "block 3's curve never reaches the target share"}
    tar = s.tariff.scaled(affordable)
    split = cf.gap_split(tar, d, s.case, 40)
    if split.status == "viable":
        return {
            "status": "not_needed",
            "affordable_usd_kwh": affordable,
            "note": "the affordable tariff already pays for the system",
        }
    if split.status in ("needs_operating_subsidy", "no_sales"):
        conn = max(float(d.counted()[min(4, d.years - 1)]), 1.0)
        # the row reaches when its support, evaluated, brings the NPV at the WACC to zero,
        # the rule every other row of this table reads; the status alone said so
        # for every operating-subsidy split, and the split is sized at the lens rate
        reaches = cf.support_reaches(tar, d, s.case, split)
        if reaches != (split.status == "needs_operating_subsidy"):
            cf.note_moved("reaches at the WACC")
        return {
            "status": split.status,
            "affordable_usd_kwh": round(affordable, 4),
            "cost_reflective_usd_kwh": _r(t_cr, 4),
            "message": split.message,
            "rows": [
                {
                    "instruments": ["operating_subsidy", "capital_grant"],
                    "amount": {
                        "operating_subsidy_usd_kwh": _r(split.operating_subsidy_usd_kwh, 4),
                        "capital_grant_share_of_capex": _r(split.capital_grant_share, 4),
                    },
                    "unit": "USD per kWh sold every year, and a share of all capex",
                    "reaches": reaches,
                    "operating_subsidy_per_connection_year_usd": _r(
                        split.operating_subsidy_per_connection_year_usd
                    ),
                    "capital_gap_per_connection_usd": _r(split.capital_gap_per_connection_usd),
                    "per_connection_usd": (
                        None if split.capital_gap_usd is None else _r(split.capital_gap_usd / conn)
                    ),
                }
            ],
            "note": "the affordable tariff does not cover the running costs: an operating "
            "subsidy per kWh comes first, and no capital instrument alone reaches the target",
            "rule": "the operating account first, then the capital grant on top of it",
        }
    capex0 = float(s.case.costs.capex[0])

    def size(make: Any, lo: float, hi: float) -> tuple[float | None, cf.Metrics | None]:
        """The smallest amount of an instrument that brings NPV at the WACC to zero."""
        f_hi = cf.evaluate(tar, d, make(hi))[1]
        if f_hi.npv_wacc_usd < 0:
            return None, None
        for _ in range(80):
            mid = (lo + hi) / 2.0
            if cf.evaluate(tar, d, make(mid))[1].npv_wacc_usd < 0:
                lo = mid
            else:
                hi = mid
        return hi, cf.evaluate(tar, d, make(hi))[1]

    kwh_total = float(d.kwh().sum())
    instruments = {
        "capital_grant": (
            lambda x: cf.with_changes(s.case, capital_grant_share=x),
            0.0,
            1.0,
            "share of the initial capex, excluded from the asset base",
        ),
        "rbf": (
            lambda x: cf.with_changes(s.case, rbf_usd=x),
            0.0,
            50_000.0,
            "USD per connection, phased with connections",
        ),
        "buy_down": (
            lambda x: cf.with_changes(
                s.case, buy_down_usd_kwh=x, buy_down_years=int(s.p["buy_down_years"])
            ),
            0.0,
            20.0,
            f"USD per kWh sold for {int(s.p['buy_down_years'])} years",
        ),
    }
    rows = []
    for key, (make, lo, hi, unit) in instruments.items():
        amount, mm = size(make, lo, hi)
        if amount is None or mm is None:
            rows.append({"instruments": [key], "reaches": False, "unit": unit})
            continue
        rows.append(
            {
                "instruments": [key],
                "amount": round(amount, 4),
                "unit": unit,
                "reaches": True,
                "public_cost_pv_usd": _r(mm.public_money_pv_usd),
                "per_connection_usd": _r(
                    mm.public_money_pv_usd / max(float(d.counted()[min(4, d.years - 1)]), 1)
                ),
                "share_of_capex": _r(mm.public_money_pv_usd / capex0, 4) if capex0 else None,
            }
        )
    # combinations: half the grant with the rest in RBF, half the grant with a buy-down
    for a_key, b_key in itertools.combinations(("capital_grant", "rbf", "buy_down"), 2):
        a_make = instruments[a_key][0]
        b_make, b_lo, b_hi, b_unit = instruments[b_key]
        first = next((r for r in rows if r["instruments"] == [a_key] and r["reaches"]), None)
        if first is None:
            continue
        half = float(first["amount"]) / 2.0  # type: ignore[arg-type]

        def combo(x: float, a_make: Any = a_make, b_make: Any = b_make, half: float = half) -> Any:
            c1 = a_make(half)
            c2 = b_make(x)
            return cf.Case(
                costs=c1.costs,
                collection=c1.collection,
                currency=c1.currency,
                finance=c1.finance,
                support=replace(
                    c1.support,
                    **{
                        k: getattr(c2.support, k)
                        for k in ("rbf_usd", "buy_down_usd_kwh", "buy_down_years")
                        if getattr(c2.support, k) != getattr(s.case.support, k)
                    },
                ),
            )

        amount, mm = size(combo, b_lo, b_hi)
        if amount is None or mm is None:
            continue
        rows.append(
            {
                "instruments": [a_key, b_key],
                "amount": {a_key: round(half, 4), b_key: round(amount, 4)},
                "unit": f"half of the {a_key} alone, the {b_key} in {b_unit}",
                "reaches": True,
                "public_cost_pv_usd": _r(mm.public_money_pv_usd),
                "per_connection_usd": _r(
                    mm.public_money_pv_usd / max(float(d.counted()[min(4, d.years - 1)]), 1)
                ),
                "share_of_capex": _r(mm.public_money_pv_usd / capex0, 4) if capex0 else None,
            }
        )
    reached = sorted(
        (r for r in rows if r.get("reaches")),
        key=lambda r: float(r["public_cost_pv_usd"]),  # type: ignore[arg-type]
    )
    return {
        "status": "computed",
        "affordable_usd_kwh": round(affordable, 4),
        "cost_reflective_usd_kwh": _r(t_cr, 4),
        "rows": reached + [r for r in rows if not r.get("reaches")],
        "not_priced": [
            "connection-fee subsidy (moves block 3's upfront hurdle, not the tariff: priced "
            "in the affordability loop)",
            "cross-subsidy between classes (bounded by block 4's generator baseline)",
        ],
        "rule": "each instrument sized to reach NPV zero at the WACC at the affordable tariff; "
        "public cost is the present value at the social rate; sorted by it",
        "kwh_total": round(kwh_total, 1),
    }


def _benchmarks(
    s: _Setup, inp: BusinessInputs, t_cr: float | None, conn5: float
) -> list[dict[str, Any]]:
    """Five references, never targets."""
    row = inp.country
    src = inp.country_source
    out: list[dict[str, Any]] = []
    for key, label in (
        ("utility_lifeline_usd_kwh", "National grid lifeline tariff"),
        ("utility_standard_usd_kwh", "National grid standard residential tariff"),
    ):
        v = _country_float(row, key)
        out.append(
            {
                "benchmark": key,
                "label": label,
                "usd_kwh": v,
                "source": f"{src}: {row.get('utility_standard_note') or ''}".strip(": "),
                "tag": "proxy" if v is not None else None,
            }
        )
    out.append(
        {
            "benchmark": "cap",
            "label": "Regulated cap",
            "usd_kwh": s.cap,
            "source": s.cap_note,
            "tag": "proxy" if s.cap is not None else None,
        }
    )
    # what households spend today, per kWh-equivalent of the smallest service
    spend = inp.monthly_spend_usd
    smallest = min((k for _, k in inp.service_levels), default=None)
    out.append(
        {
            "benchmark": "household_spend",
            "label": "What households spend today per kWh-equivalent (kerosene, candles, cells, "
            "phone charging)",
            "usd_kwh": round(spend / smallest, 4) if spend and smallest else None,
            "source": "block 3's central monthly willingness to pay (calibrated on realised "
            "spend) over the smallest service level's monthly kWh",
            "tag": "default",
        }
    )
    dies = inp.diesel_usd_l
    kwhl = inp.genset_kwh_per_litre
    om = 0.05  # small generator O&M per kWh, placeholder
    out.append(
        {
            "benchmark": "diesel_generator",
            "label": "A small diesel generator (fuel and upkeep)",
            "usd_kwh": round(dies / kwhl + om, 4) if dies and kwhl else None,
            "source": f"the country's pump price over block 4's {kwhl} kWh per litre, plus USD "
            f"{om} per kWh upkeep (placeholder)",
            "tag": "default",
        }
    )
    # the solar home system, per service level (50, 100, 200 W)
    from gisele.core.block9 import shs as eligibility

    matrix = (
        eligibility.matrix(inp.service_levels, inp.shs_product_facts)
        if s.p["shs_eligibility"]
        else []
    )
    cat = inp.catalogue
    life = float(cat.get("life_shs", 5.0))
    uplift = float(cat.get("shs_payg_uplift", 1.6))
    r = s.case.finance.wacc_real
    crf = r / (1 - (1 + r) ** -life) if r > 0 else 1 / life
    shs = []
    for watts, kwh_month in inp.service_levels:
        if s.p["shs_eligibility"]:
            service = next(
                r for r in matrix if (r["service_w"], r["kwh_month"]) == (watts, kwh_month)
            )
            rid = eligibility.established(service, cat)
            if rid is None:
                shs.append(
                    {
                        "service_w": watts,
                        "kwh_month": round(kwh_month, 3),
                        "status": "not established",
                        "kit_usd": None,
                        "kit_monthly_usd": None,
                        "payg_monthly_usd": None,
                        "cheaper": None,
                    }
                )
                continue
        else:
            rid = {50: "shs_kit_50", 100: "shs_kit_100", 200: "shs_kit_200"}.get(int(watts))
        if rid is None or rid not in cat:
            continue
        kit = float(cat[rid])
        # an established kit says what its price is: a PAYG total takes no uplift
        basis = (
            next((c.get("price_basis") for c in service["kits"] if c["kit_row"] == rid), None)
            if s.p["shs_eligibility"]
            else None
        )
        monthly_kit = kit * crf / 12.0
        monthly_payg = kit * (1.0 if basis == "payg_total" else uplift) / (life * 12.0)
        grid_bill = kwh_month * s.tariff.household + s.tariff.fixed_usd_month
        cr_bill = kwh_month * t_cr if t_cr is not None else None
        if cr_bill is None:
            # with no cost-covering tariff there is no mini-grid bill to beat
            cf.note_moved("kit not compared")
        shs.append(
            {
                **(
                    {"status": "established", "kit_row": rid, "price_basis": basis}
                    if s.p["shs_eligibility"]
                    else {}
                ),
                "service_w": watts,
                "kwh_month": round(kwh_month, 3),
                "kit_usd": kit,
                "kit_monthly_usd": round(monthly_kit, 2),
                "payg_monthly_usd": round(monthly_payg, 2),
                "minigrid_bill_offer_usd": round(grid_bill, 2),
                "minigrid_bill_cost_reflective_usd": _r(cr_bill),
                "cheaper": "not compared"
                if cr_bill is None
                else ("solar home system" if monthly_kit < cr_bill else "mini-grid"),
            }
        )
    out.append(
        {
            "benchmark": "solar_home_system",
            "label": "Solar home system, per service level (levelised kit cost at the WACC; "
            "PAYG payments beside it)",
            "rows": shs,
            "source": "exact reference service against revisioned catalogue product facts; "
            "missing facts or tests mean not established"
            if s.p["shs_eligibility"]
            else f"catalogue rows shs_kit_50/100/200, shs_payg_uplift {uplift}, life_shs "
            f"{life:g} years (placeholders); a kit serves no mill and does not grow with the "
            "household, so the comparison is per service level; above 200 W none",
            "tag": "default",
        }
    )
    _ = conn5
    return out


# the grid-arrival compensation rules block9.price_arrival_rules prices: each rule's name and where
# it comes from, as the country table states it.
ARRIVAL_RULES: dict[str, tuple[str, str]] = {
    "none": (
        "No compensation",
        "Kenya's draft rule names no compensation formula (country table)",
    ),
    "book_value": (
        "Book value",
        "Mozambique, Decree 93/2021 art. 22, applied as book value alone, with the arrival "
        "year's wear and each replacement's own life",
    ),
    "nigeria": (
        "NERC 2026 formula",
        "Nigeria, NERC Mini-Grid Regulations 2026: the higher of indexed depreciated "
        "historical cost and depreciated replacement cost, plus 12 months' revenue and 5% "
        "development cost within five years, 12 months' revenue within ten (country table)",
    ),
    "npv_difference": (
        "NPV of the lost net cash flows",
        "Uganda, the country table's rule (the NPV of the difference in net cash flows). A "
        "placeholder reading: the converted business earns nothing, so the operator is owed the "
        "project's net cash flows after the arrival year, discounted to it at the lens's rate, "
        "never below zero; the rule's upper end",
    ),
}


def _lost_flows(a: cf.Annual, year: int, rate: float) -> float:
    """The project's net cash flows after the arrival year without the grid, valued in the
    arrival year at `rate`, real USD at year-0 prices and never below zero: the placeholder
    reading of Uganda's rule (ARRIVAL_RULES)."""
    flows = a.real["project"]
    pv = sum(float(flows[t]) / (1.0 + rate) ** (t - year) for t in range(year + 1, len(flows)))
    return max(pv, 0.0)


def _arrival(s: _Setup, d: cf.Demand) -> dict[str, Any]:
    """NPV without, with the grid's arrival (the country's compensation rule) and
    probability-weighted. With block9.price_arrival_rules on, each rule in ARRIVAL_RULES priced
    beside it."""
    year = int(s.p["arrival_year"])
    prob = float(s.p["arrival_probability"])
    base, m0 = cf.evaluate(s.tariff, d, s.case)
    without = m0.npv_lens_usd
    rule = s.case.support.compensation
    with_ = cf.evaluate(s.tariff, d, cf.with_changes(s.case, arrival_year=year))[1].npv_lens_usd
    none = cf.evaluate(
        s.tariff, d, cf.with_changes(s.case, arrival_year=year, compensation="none")
    )[1].npv_lens_usd
    priced = bool(s.p["price_arrival_rules"])
    rules: list[dict[str, Any]] = []
    if priced:
        rate = s.case.finance.lens_rate
        within = 0 < year < len(base.real["project"])
        for key, (label, source) in ARRIVAL_RULES.items():
            if key == "npv_difference":
                # the cash-flow model leaves this rule to the caller (cashflow._compensation):
                # the compensation enters the project's flows once, untaxed, in the arrival
                # year, so the lens NPV is the no-compensation one plus its present value
                paid = _lost_flows(base, year, rate) if within else 0.0
                npv = none + paid / (1.0 + rate) ** year
            else:
                a_k, m_k = cf.evaluate(
                    s.tariff, d, cf.with_changes(s.case, arrival_year=year, compensation=key)
                )
                paid = float(a_k.real["compensation"][year]) if within else 0.0
                npv = m_k.npv_lens_usd
            if key == rule:  # the country's own rule as priced here, the NPV rule's included
                with_ = npv
            rules.append(
                {
                    "rule": key,
                    "label": label,
                    "source": source,
                    "country": key == rule,
                    "compensation_real_usd": _r(paid),
                    "npv_with_usd": _r(npv),
                    "npv_weighted_usd": _r((1 - prob) * without + prob * npv),
                    "value_against_none_usd": _r(npv - none),
                    "tag": "default",
                }
            )
    out = {
        "arrival_year": year,
        "probability": prob,
        "rule": rule,
        "npv_without_usd": _r(without),
        "npv_with_usd": _r(with_),
        "npv_with_no_compensation_usd": _r(none),
        "npv_weighted_usd": _r((1 - prob) * without + prob * with_),
        "value_of_the_rule_usd": _r(with_ - none),
        "note": "arrival year and probability are placeholders until block 1's grid-arrival "
        "risk exists; the rule is the country table's",
    }
    if priced:
        out["rules"] = rules
        out["rules_note"] = (
            "each rule at the same arrival year and probability, on the lens's NPV; "
            "compensation is paid in the arrival year, real USD at year-0 prices; the rows are "
            "not legal advice"
        )
    return out


def _tornado(s: _Setup, inp: BusinessInputs) -> list[dict[str, Any]]:
    """One-at-a-time swings on the P50 case: the NPV and the gap in two
    accounts (operating subsidy per kWh, capital gap per connection), sorted by the
    NPV's swing."""
    d = inp.demand
    band = inp.capex_band
    lo_c, hi_c = (band[0] / band[1], band[2] / band[1]) if band and band[1] else (0.85, 1.2)
    f = s.case.finance
    kd = f.tranches[0].rate_real if f.tranches else 0.08
    swings: list[tuple[str, str, Any, Any]] = [
        (
            "capex",
            f"block 8's P10 to P90 ({lo_c:.2f} to {hi_c:.2f})",
            lambda: (cf.with_changes(s.case, capex=s.case.costs.capex * lo_c), d),
            lambda: (cf.with_changes(s.case, capex=s.case.costs.capex * hi_c), d),
        ),
        (
            "opex",
            "-20% to +20%",
            lambda: (cf.with_changes(s.case, opex=s.case.costs.opex * 0.8), d),
            lambda: (cf.with_changes(s.case, opex=s.case.costs.opex * 1.2), d),
        ),
        (
            "demand",
            "kWh -20% to +20%",
            lambda: (s.case, d.scaled(kwh=0.8)),
            lambda: (s.case, d.scaled(kwh=1.2)),
        ),
        (
            "connections",
            "households -20% to +20%",
            lambda: (s.case, d.scaled(households=0.8)),
            lambda: (s.case, d.scaled(households=1.2)),
        ),
        (
            "payment_rate",
            "-0.10 to +0.05",
            lambda: (
                cf.with_changes(
                    s.case,
                    household=s.case.collection.household - 0.1,
                    productive=s.case.collection.productive - 0.1,
                ),
                d,
            ),
            lambda: (
                cf.with_changes(
                    s.case,
                    household=min(s.case.collection.household + 0.05, 1.0),
                    productive=min(s.case.collection.productive + 0.05, 1.0),
                ),
                d,
            ),
        ),
        (
            "wacc",
            "-3 to +3 points",
            lambda: (cf.with_changes(s.case, wacc_real=max(f.wacc_real - 0.03, 0.0)), d),
            lambda: (cf.with_changes(s.case, wacc_real=f.wacc_real + 0.03), d),
        ),
        (
            "cost_of_debt",
            "-2 to +2 points",
            lambda: (
                cf.with_changes(
                    s.case,
                    tranches=tuple(replace(t, rate_real=max(kd - 0.02, 0)) for t in f.tranches),
                ),
                d,
            ),
            lambda: (
                cf.with_changes(
                    s.case, tranches=tuple(replace(t, rate_real=kd + 0.02) for t in f.tranches)
                ),
                d,
            ),
        ),
        (
            "inflation_differential",
            # low: no differential; high: today's plus 3 points (the label read "0 to +6
            # points" until block9/27; the code has always added 3)
            "none to +3 points",
            lambda: (cf.with_changes(s.case, inflation_differential=0.0), d),
            lambda: (
                cf.with_changes(
                    s.case,
                    inflation_differential=s.case.currency.inflation_differential + 0.03,
                ),
                d,
            ),
        ),
        (
            "tax_rate",
            "-10 to +10 points",
            lambda: (cf.with_changes(s.case, tax_rate=max(f.tax_rate - 0.1, 0)), d),
            lambda: (cf.with_changes(s.case, tax_rate=f.tax_rate + 0.1), d),
        ),
        (
            "tariff",
            "offer -20% to +20%",
            lambda: (s.case, d, s.tariff.scaled(s.tariff.household * 0.8)),
            lambda: (s.case, d, s.tariff.scaled(s.tariff.household * 1.2)),
        ),
    ]
    base = cf.evaluate(s.tariff, d, s.case)[1]
    rows = []
    for key, rng, low, high in swings:
        vals = []
        for make in (low, high):
            got = make()
            case, dd = got[0], got[1]
            tar = got[2] if len(got) > 2 else s.tariff
            vals.append(cf.gap_split(tar, dd, case, 40))
        rows.append(
            {
                "parameter": key,
                "range": rng,
                "npv_low_usd": _r(vals[0].npv_lens_usd),
                "npv_high_usd": _r(vals[1].npv_lens_usd),
                "operating_subsidy_low_usd_kwh": _r(vals[0].operating_subsidy_usd_kwh, 4),
                "operating_subsidy_high_usd_kwh": _r(vals[1].operating_subsidy_usd_kwh, 4),
                "capital_gap_low_usd": _r(vals[0].capital_gap_per_connection_usd),
                "capital_gap_high_usd": _r(vals[1].capital_gap_per_connection_usd),
                "swing_npv_usd": _r(abs(vals[1].npv_lens_usd - vals[0].npv_lens_usd)),
            }
        )
    rows.sort(key=lambda r: -float(r["swing_npv_usd"] or 0.0))
    _ = base
    return rows


BAND_NOT_REACHABLE_RULE = (
    "the Monte Carlo draws in which even a grant of all the capex leaves the net present "
    "value at the lens rate below zero; they carry no capital gap, so the band of the capital "
    "gap per connection holds the other draws"
)


def _band_not_reachable(count: int, held: int, s: _Setup) -> dict[str, Any]:
    """How many of the Monte Carlo's draws no grant closes, beside the capital gap's band,
    and how many draws the band holds."""
    n = int(s.p["draws"])
    return {"draws": count, "of": n, "band_holds": held, "rule": BAND_NOT_REACHABLE_RULE}


def _monte_carlo(s: _Setup, inp: BusinessInputs) -> tuple[dict[str, Band], int, int]:
    """Draws on block 3's connected households (its own draws), block 8's
    capex band, the payment rate and the cost of capital; the NPV and the gap, with the
    number of draws whose support is not reachable and the number the gap's band holds.

    Every draw is valued at the lens's rate (`cf.gap_split`). Under the investor lens that is the
    WACC, so the cost-of-capital draw moves the band. Under the planner lens (and the public one) it
    is the social rate, so the WACC draw moves no output kept here: the planner's band holds the
    capex, payment and household draws only. The draws are left as they are; a draw of the social
    rate would be a normative choice, the rate scenarios' to make.

    A draw in which even a grant of all the capex leaves the NPV below zero carries no capital gap
    (`cf.gap_split`), so the capital gap's band holds the other draws. The count of such
    draws is returned beside the bands, for the result to print beside the band: a band of the
    reachable draws alone would look better than the site is."""
    n = int(s.p["draws"])
    rng = np.random.default_rng([inp.seed, 9])
    d = inp.demand
    hh = inp.household_draws
    band = inp.capex_band
    f = s.case.finance
    npvs: list[float] = []
    gaps: list[float] = []
    subs: list[float] = []
    not_reached = 0
    for i in range(n):
        k_hh = 1.0
        if hh is not None and len(hh):
            row = hh[i % len(hh)]
            med = np.median(hh[:, -1]) if hh.shape[1] else 0.0
            k_hh = float(row[-1] / med) if med > 0 else 1.0
        u = rng.random(4)
        if band and band[1] > 0:
            lo, mid, hi = band
            q = u[0]
            k_c = (
                (lo + (mid - lo) * q * 2) / mid
                if q < 0.5
                else (mid + (hi - mid) * (q - 0.5) * 2) / mid
            )
        else:
            k_c = 0.85 + 0.35 * u[0]
        pay = float(np.clip(s.case.collection.household + (u[1] - 0.5) * 0.1, 0.5, 1.0))
        dw = (u[2] - 0.5) * 0.04
        case = cf.with_changes(
            s.case,
            capex=s.case.costs.capex * k_c,
            household=pay,
            productive=pay,
            wacc_real=max(f.wacc_real + dw, 0.0),
        )
        gs = cf.gap_split(s.tariff, d.scaled(households=k_hh), case, 30)
        npvs.append(gs.npv_lens_usd)
        not_reached += not gs.reachable
        gaps.append(
            gs.capital_gap_per_connection_usd
            if gs.capital_gap_per_connection_usd is not None
            else np.nan
        )
        subs.append(gs.operating_subsidy_usd_kwh)

    def pct(x: np.ndarray) -> Band:
        q = np.percentile(x, [10, 50, 90]).round(4).tolist()
        return Band(p10=q[0], p50=q[1], p90=q[2])

    out = {"npv_lens_usd": pct(np.asarray(npvs))}
    gap_a = np.asarray(gaps, dtype=np.float64)
    ok = gap_a[np.isfinite(gap_a)]
    if len(ok):
        out["capital_gap_per_connection_usd"] = pct(ok)
    out["operating_subsidy_usd_kwh"] = pct(np.asarray(subs))
    return out, not_reached, len(ok)
