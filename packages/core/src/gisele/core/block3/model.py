"""Block 3 decision model: parameters, the offer, households, willingness to pay, decide.

Every parameter is a `Param` with its tag and basis, and every one can be edited (`resolve`).
`decide` is the pure, vectorised function the affordability loop calls many times: given an offer
and a household population it returns who connects and at which service level.

The connection decision compares a household's latent connection willingness to
pay with the effective price, the connection fee plus in-house wiring. The
latent values come from the one revealed demand curve for connections in
Sub-Saharan Africa (Lee, Miguel and Wolfram 2020), a logistic in log(P + 10)
at the experiment's 2014 prices, capped at the uptake plateau. Instalments
multiply the latent value.

Block 3's money is at 2025 prices: the Kenya curve is the 2014 fit with its prices times 1.359924,
S25(P) = S14(P / 1.359924), and AMDA 2024's figures, at 2023 prices, are times d23 = 1.056583, the
monthly medians with the tariffs, ARPU targets and bounds they are calibrated on.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar, Literal, Protocol

import numpy as np
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from scipy.special import ndtri

from gisele.core.amda import AMDA_2024
from gisele.core.canonical import SIGNIFICANT_DIGITS
from gisele.core.draws import Draws
from gisele.core.params import Param, param, resolve, values
from gisele.core.types import Tag

CODE_VERSION = "block3/74"
CASH_CODE_VERSION = "block3/39"
OUTPUT_CODE_VERSION = "block3/42"
HOUSEHOLD_EDIT_OUTPUT_VERSION = "block3/50"
EVERYONE_OUTPUT_VERSION = "block3/43"
LIFELINE_OUTPUT_VERSION = "block3/45"
OVERRIDE_OUTPUT_VERSION = "block3/47"
FACILITIES_OUTPUT_VERSION = "block3/60"
FACILITIES_EVERYONE_OUTPUT_VERSION = "block3/51"
FACILITIES_LIFELINE_OUTPUT_VERSION = "block3/52"
FACILITIES_OVERRIDE_OUTPUT_VERSION = "block3/56"
FACILITIES_HOUSEHOLD_EDIT_OUTPUT_VERSION = "block3/61"
# the switch's key under block3: 0, the default, models who is likely to connect
EVERYONE_KEY = "everyone_connects_from_year"
CONNECTION_SHARE_KEY = "connection_share_override"
WEEKS_PER_MONTH = 52.0 / 12.0


def connection_share(value: Any) -> float:
    """Validate the optional share before importing it or computing demand."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not np.isfinite(value)
        or (value != -1 and not 0 <= value <= 1)
    ):
        raise ValueError(f"{CONNECTION_SHARE_KEY} must be off or a share from 0 to 1")
    return float(value)


EVIDENCE = "docs/methods/04-demand.md"
LIT1 = "docs/methods/04-demand.md"
LIT3 = "docs/methods/04-demand.md"
LMW = "Lee, Miguel and Wolfram (2020), JPE 128(4), doi 10.1086/705417"
# the four price arms, effective price in USD at the experiment's 2014 prices and take-up
KENYA_POINTS = ((0.0, 0.95), (171.0, 0.24), (284.0, 0.07), (398.0, 0.01))
METHOD = "docs/methods/04-demand.md"
USD2014_TO_USD2025 = 1.359924
USD2023_TO_USD2025 = 1.056583
LMW_AT_2025 = (
    "at 2025 prices: Lee, Miguel and Wolfram's 2014 prices times 1.359924 (USD2014 to "
    f"USD2025), {METHOD}"
)
AMDA_AT_2025 = (
    "at 2025 prices: AMDA 2024's 2023 prices times d23 = 1.056583 (USD2023 to USD2025) with "
    f"the medians, calibration tariffs, ARPU targets and bounds together, {METHOD}"
)
# the connection curves as fitted at 2014 prices (library/block3_calibration.py); the
# parameters are the same curves at 2025 prices, S25(P) = S14(P / 1.359924)
CONN_OFFSET_USD2014 = 10.0
CONN_LOG_MU_USD2014 = 4.8671
CONN_PRICE_SLOPE_USD2014 = 0.012485
CONN_PRICE_MID_USD2014 = 34.04


def as_stored(x: float) -> float:
    """A converted default at the precision every stored output keeps (9 significant
    digits, `canonical`), so a run reads it back as itself: the Assumptions CSV exported
    from a run imports back as the defaults, not as edits."""
    return float(f"{x:.{SIGNIFICANT_DIGITS}g}")


def usd2025_from_2023(usd2023: float) -> float:
    """An AMDA 2024 figure at 2025 prices, as stored."""
    return as_stored(usd2023 * USD2023_TO_USD2025)


DEFAULT_WIRING_USD = 145.0
# the other buildings of a homestead: wired at nothing by default, at this each as the named
# sensitivity, until an installer's quote
WIRING_EXTRA_SENSITIVITY_USD = 25.0
# named sensitivities: edits a run can take as a set, with their basis (as blocks 7 to 9)
SENSITIVITIES: dict[str, dict[str, Any]] = {
    "wiring_extra_building_25": {
        "label": f"The other buildings of a homestead wired at USD "
        f"{WIRING_EXTRA_SENSITIVITY_USD:g} each",
        "edits": {"block3.wiring_extra_building_usd": WIRING_EXTRA_SENSITIVITY_USD},
        "basis": "the default wires the main house only; a family that wires its kitchen or a "
        "second house pays more up front, the low end of the cost catalogue's household "
        "ready-board or indoor wiring row (USD 25 to 80, AMDA 2024) for each, a placeholder "
        "until an installer's quote",
        "sources": ["AMDA 2024, the cost catalogue's indoor wiring row"],
    },
}
# Use per connection does not grow by default (`growth_calibrated`); today's 8%
# a year is the named high-demand sensitivity
AMDA_T67 = (
    "AMDA 2024, Benchmarking Africa's Minigrids Report, Table 6 p.50 (Eastern and Southern "
    "Africa, 10 kWh a user a month) and Table 7 p.51 (residential 6 kWh, commercial 13.1 kWh a "
    "month), averages over grids of all ages"
)
LMW_2020 = (
    "Lee, Miguel and Wolfram 2020, Experimental Evidence on the Economics of Rural "
    "Electrification, Journal of Political Economy 128(4): very low consumption among newly "
    "connected households"
)
HIGH_DEMAND_GROWTH = 0.08
SENSITIVITIES["high_demand"] = {
    "label": "High demand: use per connection grows 8% a year to year 6",
    "edits": {"block3.central.growth": HIGH_DEMAND_GROWTH},
    "basis": "the central bundle's growth without `growth_calibrated`: the assumed midpoint of "
    "0, 8 and 20%, with no source of its own",
    "sources": ["docs/methods/04-demand.md"],
}
# take-up low and high: the Kenyan curve's location moved by log k, its slope, the ramp and the
# plateau as they are; a sensitivity on a curve transferred from Kenya, to check against the TERESA
# surveys
TAKEUP_K = {"takeup_low": 0.8, "takeup_high": 1.25}

PARAMS: dict[str, Param] = {
    "growth_calibrated": param(
        True,
        "on/off",
        "A connected household's use does not grow "
        "by default, the central bundle's growth is 0. The 8% it had has no source, and "
        "AMDA's averages cover grids of all ages, so growth on top would count maturity twice; "
        "newly connected households use very little (Lee, Miguel and Wolfram 2020). The gap left "
        "to AMDA's 6 kWh comes from the offer tariff, not from growth. On by default; "
        "off, the central bundle grows 8% a year to year 6 (the high-demand sensitivity).",
        sources=(AMDA_T67, LMW_2020),
    ),
    "all_public_facilities": param(
        False,
        "on/off",
        "Include every mapped public facility in demand, with a daily profile and its "
        "sources. This can change demand, system size and costs.",
        sources=("docs/methods/04-demand.md",),
    ),
    "health_energy_02": param(
        True,
        "on/off",
        "six sourced health-centre energies with confidence labels; off keeps "
        "the legacy class factors. On by default: each type's daily energy against a published "
        "range",
        sources=("docs/methods/04-demand.md", "docs/methods/04-demand.md"),
    ),
    "health_shape_by_class": param(
        True,
        "on/off",
        "listed Rural I/II and Urbano centres take HF_T2 "
        "(Urbano maternity or beds unknown); Posto and Mental take HF_T1. Hospitals keep "
        "HF_T3. Diploma Ministerial 127/2002, Arts 4 and 5, pp.157 to 159; "
        "off keeps centre footprint timing and selected energy never changes. On by default",
        sources=("docs/methods/04-demand.md", "docs/methods/04-demand.md"),
    ),
    "critical_screen": param(
        False,
        "on/off",
        "on, each health facility's load carries a critical subset C = r P on its own hourly "
        "shape, r IRENA's critical over total for five centre classes and 1 for the other nine, "
        "and block 6 reports the critical load exposed in shortage hours. A screen for "
        "exposure, not a clinical inventory; off keeps today's run",
        sources=("docs/methods/04-demand.md",),
    ),
    "critical_unclassed_health_share": param(
        1.0,
        "share",
        "placeholder (D): the critical share of a health facility with no listed class (a "
        "footprint or a pin), screened whole as the nine classes IRENA does not split; its "
        "class would do better",
    ),
    # Electric cooking as one selected case (off by default); every parameter below stays out of the
    # stored output while it is off
    "ecooking": param(
        False,
        "on/off",
        "on, the connected households a take-up reaches cook on electricity under one "
        "selected case, the day's energy over a 24-hour template, added to the "
        "load the supply serves. A sensitivity, not a forecast; off keeps today's run",
        sources=("docs/methods/04-demand.md",),
    ),
    "ecooking_case": param(
        "epc_stacking",
        None,
        "ws02.ecooking_case: one case at a time, never summed",
        choices=(
            ("epc_stacking", "EPC stacking: H x 0.155 kWh a person-day (Leach 2019)"),
            ("full_electric_mixed", "Full electric, mixed menu: 1.6 kWh a day"),
            ("measured_partial_use", "Measured partial use: Umeme's 9.84 kWh a month"),
            ("menu_events", "Menu events: admitted recipe records only (none yet)"),
        ),
    ),
    "ecooking_takeup_preset": param(
        "none",
        None,
        "offer-labelled presets, D, "
        "sensitivities and not forecasts; the Mozambique set stands for the other four "
        "countries as a stated proxy. None reads block3.ecooking_takeup",
        choices=(
            ("none", "None: the share entered below (0 until set)"),
            ("cash_retail", "5%: cash retail, no programme"),
            ("appliance_finance", "25%: appliance finance with training"),
            ("subsidised_epc", "50%: free or subsidised EPC with training"),
        ),
    ),
    "ecooking_takeup": param(
        0.0,
        "share",
        "ws02.ecooking_adoption: the user's own share of the eligible connected households "
        "that cook on electricity, 0 until entered (U once entered); read only when no preset "
        "is selected",
    ),
    "ecooking_eligible_share": param(
        1.0,
        "share",
        "placeholder (D): every connected household eligible",
    ),
    "ecooking_epc_kwh_person_day": param(
        0.155,
        "kWh/person-day",
        "ws02.epc_halfmeals_kwh_person_day: an EPC stacked with other fuels, Leach et al. 2019, "
        "eCook modelling working paper, Table 10 p. 44 (P); no further half-menu factor",
        tag=Tag.PROXY,
        sources=("Leach et al. 2019, eCook modelling working paper, Table 10 p. 44",),
    ),
    "ecooking_full_electric_kwh_day": param(
        1.6,
        "kWh/day",
        "a household-day's full electric cooking on a mixed menu (P, bounds 1 to 3 D); no extra H",
        tag=Tag.PROXY,
        sources=("docs/methods/04-demand.md",),
    ),
    "ecooking_partial_use_kwh_day": param(
        0.3235,
        "kWh/day",
        "measured partial use: Umeme's 9.84 kWh a month (Avila 2025, A2EI and Umeme EPC pilot, "
        "Table 2), times 12 over 365 (P); its exposure and active days are in it",
        tag=Tag.PROXY,
        sources=("Avila 2025, A2EI and Umeme EPC pilot summary, Table 2",),
    ),
    "ecooking_device_kw": param(
        1.0,
        "kW",
        "ws02.epc_input_power: an EPC's input power (P, upgraded from D); "
        "checks the template's busiest hour, never a constant cooking power",
        tag=Tag.PROXY,
        sources=("docs/methods/04-demand.md",),
    ),
    "ecooking_power_allowance": param(
        False,
        "on/off",
        "on, with block3.ecooking on, each participant keeps the service level the baseline "
        "chose and its power limit becomes max(that level, the device's input power), an "
        "allowance the offer must grant, not a level households chose; the cooking energy is "
        "billed at the energy charge only, with no fixed fee (D). Who connects, at which level, "
        "and the willingness to pay stay the baseline's; off, the capability reads not assessed",
        sources=("docs/methods/04-demand.md",),
    ),
    "draws": param(200, "draws", "200 vectorised Monte Carlo draws"),
    "seed": param(
        20260924,
        None,
        "fixed seed, recorded in the run manifest. Each building's and household's draws "
        "come from the seed and its id, not its position, so they stay the same whichever "
        "buildings run beside it",
    ),
    "conn_curve": param(
        "log",
        None,
        "connection demand curve: 'log', a logistic in log(P + c), P + 10 at the experiment's "
        "2014 prices and P + 13.6 at 2025's, the default, or 'price', the "
        "plain logistic in P kept as the named sensitivity",
    ),
    "conn_top": param(0.95, "share", f"take-up at an effective price of zero, 95% ({LMW}, {LIT3})"),
    "wealth_link_rho": param(
        0.0,
        "correlation",
        "link connection WTP quantiles to wealth rank; 0.3 is a labelled assumption. It "
        "ships at 0, the original draw unchanged",
    ),
    "conn_offset_usd": param(
        as_stored(CONN_OFFSET_USD2014 * USD2014_TO_USD2025),
        "USD",
        f"c in log(P + c), so the curve is defined at a zero price ({LIT3}): USD 10 at "
        f"2014 prices, times 1.359924 is USD 13.59924 {LMW_AT_2025}",
    ),
    "conn_log_slope": param(
        3.2556,
        None,
        f"fitted to {LMW} at the experiment's 2014 prices: 95% at USD 0, 24% at 171, 7% at "
        "284, about 1% at 398 (USD 0, 232.55, 386.22 and 541.25 at 2025 prices); fitted "
        "94.98%, 24.10%, 6.22%, 2.24%, largest miss 1.24 points "
        "(library/block3_calibration.py). A slope in log P, so the price year leaves it as it "
        f"is ({METHOD})",
    ),
    "conn_log_mu": param(
        as_stored(CONN_LOG_MU_USD2014 + float(np.log(USD2014_TO_USD2025))),
        "log USD",
        "location of the log curve: half of the zero-price take-up at P + c = e^mu, an "
        "effective price of about USD 163 at 2025 prices (USD 120 at 2014's, P + 10 = "
        f"e^4.8671, same fit); 4.8671 + ln 1.359924 = 5.174529 {LMW_AT_2025}",
    ),
    "conn_price_top": param(
        1.571,
        "share",
        "sensitivity, plain logistic a / (1 + exp(s (P - m))) fitted to the same four points "
        "at 2014 prices: 95.00%, 24.06%, 6.64%, 1.65%, largest miss 0.65 points (a above 1 is "
        "the curve's asymptote at negative prices, which never occur); a share, so the price "
        f"year leaves it as it is ({METHOD})",
    ),
    "conn_price_slope": param(
        as_stored(CONN_PRICE_SLOPE_USD2014 / USD2014_TO_USD2025),
        "per USD",
        f"sensitivity fit, s: 0.012485 per USD at 2014 prices over 1.359924 is 0.0091807 "
        f"{LMW_AT_2025}",
    ),
    "conn_price_mid": param(
        as_stored(CONN_PRICE_MID_USD2014 * USD2014_TO_USD2025),
        "USD",
        f"sensitivity fit, m: USD 34.04 at 2014 prices times 1.359924 is USD 46.2918 {LMW_AT_2025}",
    ),
    "plateau": param(
        0.80,
        "share",
        "take-up is capped at 80% of the households within the network's reach (Masselus et "
        "al. 2025, 82% under-grid in Rwanda; CrossBoundary densified sites over 80%), "
        "community-wide 50 to 60% by years 3 to 4 is the validation band",
    ),
    "instalment_wtp_multiplier": param(
        1.0,
        None,
        "neutral financed connection WTP, multiplier 1; "
        "1.5 is a legacy sensitivity, not the central offer",
    ),
    "instalment_full_months": param(
        12,
        "months",
        "the multiplier grows linearly with the term and reaches its value at 12 monthly "
        "instalments, the reference term; a design choice",
    ),
    # the share of instalments never paid is block 9's `instalment_default`, 18% (P, CrossBoundary
    # 2021, range 8.5 to 23%). The one number in one place: block 3 has none
    "upfront_share_with_instalments": param(
        0.2,
        "share",
        f"{EVIDENCE}: Kenya Last Mile, 20% upfront (block 9's cash flows, whose "
        "missed payments are block9.instalment_default)",
    ),
    "wiring_usd": param(
        DEFAULT_WIRING_USD,
        "USD",
        "in-house wiring per household, part of the effective price, USD 145 at 2025 prices, "
        "a placeholder; about USD 115 in rural "
        "Tanzania, about 8.8 times the connection fees households paid (Ruhinduka et al. "
        "2025, section 4.3)",
    ),
    "wiring_payer": param(
        "household",
        None,
        "who pays the house wiring: household (the default, part of the effective price), "
        "operator (nothing upfront for the household, a connection cost line in block 8) or "
        "subsidised (the subsidy pays a share, the household the rest)",
    ),
    "wiring_extra_building_usd": param(
        0.0,
        "USD",
        "house wiring for each more building of a homestead, run from the main house: none by "
        "default, the meter and the wiring on the main house only (at USD 0 take-up is 50.0% "
        "against the 52.3% Come Zebra et al. 2026 observed in their village, at USD 25 28.7%); USD "
        f"{WIRING_EXTRA_SENSITIVITY_USD:g} each, the low end of the cost catalogue's household "
        "ready-board or indoor wiring row (USD 25 to 80, AMDA 2024), is the named sensitivity, "
        "a placeholder until an installer's quote",
    ),
    "wiring_subsidy_share": param(
        0.5,
        "share",
        "share of the wiring a subsidy pays when the payer is 'subsidised'; a placeholder to "
        "set to the programme's own share",
    ),
    "monthly_sigma": param(
        0.6, None, "lognormal spread of monthly willingness to pay across households"
    ),
    "wealth_slope": param(
        0.8,
        None,
        "log of the monthly-WTP multiplier per unit of wealth score "
        "(x0.67 to x1.49 from the poorest to the richest)",
    ),
    "wealth_source": param(
        "rwi",
        None,
        "'rwi', the wealth score is the building's percentile among the "
        "country's rural people from the relative wealth index at its cell and its "
        "footprint's rank among every residential building of the cell (the percentile among "
        "rural people because the monthly medians were calibrated on AMDA's rural mini-grid "
        "customers, whose typical household now sits at 0.5); 'site', the footprint's rank "
        "within the site as without the wealth index (the score then depends on the polygon drawn)",
    ),
    "monthly_min_usd": param(
        usd2025_from_2023(0.5),
        "USD/month",
        f"bounds on the monthly draw: USD 0.50 at 2023 prices, USD 0.5283 {AMDA_AT_2025}",
    ),
    "monthly_max_usd": param(
        usd2025_from_2023(50.0),
        "USD/month",
        f"bounds on the monthly draw: USD 50 at 2023 prices, USD 52.83 {AMDA_AT_2025}",
    ),
    "realisation_factor": param(
        1.0,
        None,
        "sensitivity only; the medians are already calibrated on realised spend. It stays 1 "
        f"with the medians at 2025 prices ({METHOD})",
    ),
    "landlord_factor": param(
        0.7, None, "tenants' connection WTP x0.7 (a parameter, not a finding)"
    ),
    "tenant_share": param(0.0, "share", "tenure needs the archetype library (OWNERSHIP)"),
    "calibration_tariff_usd_kwh": param(
        {"ESA": usd2025_from_2023(0.40), "WCA": usd2025_from_2023(0.25)},
        "USD/kWh",
        f"AMDA's average residential tariff by region, {AMDA_2024}, p. 51 (Eastern and Southern "
        "USD 0.40, Western and Central USD 0.25, at 2023 prices), at which the monthly medians "
        "are calibrated (USD 0.33, the tariff implied by AMDA's residential figures, before); "
        f"USD 0.4226 and 0.2641 {AMDA_AT_2025}",
    ),
    "arpu_target_usd_month": param(
        {"ESA": usd2025_from_2023(2.5), "WCA": usd2025_from_2023(2.0)},
        "USD/month",
        f"AMDA's household ARPU by region, {AMDA_2024}, table 8, p. 51 (Eastern and Southern "
        "USD 2.5, Western and Central USD 2.0, at 2023 prices): one of the three figures the "
        "desired levels and the monthly medians are fitted to; USD 2.641 and "
        f"2.113 {AMDA_AT_2025}",
    ),
    "consumption_elasticity": param(
        0.0,
        None,
        "intensive margin, off by default: a connected household's kWh times (tariff / the "
        "region's calibration tariff)^elasticity. Lukuyu, Fetter, Krishnapriya, Williams and "
        "Taneja (2021), Development Engineering 6, 100058, s4.7 and Fig. 9: -1.2 from 2 sites "
        "and 116 existing customers with no control group, which the authors caution against "
        "relying on; a 75% tariff cut raised consumption per customer 240% and cut revenue per "
        "customer 19% at 9 months, a 50% cut +68% and -5%",
    ),
    "typical_kwh_month": param(
        3.0,
        "kWh/month",
        f'{AMDA_2024}, p. 53: "For example, a grain mill operator on a minigrid site uses '
        "approximately 300 kWh of electricity per month, equivalent to 100 typical residential "
        'customers who consume an average of just 3 kWh/month." Read as the median connected '
        "household: one of the three figures of the fit",
    ),
    "residential_kwh_month": param(
        {"ESA": 6.0, "WCA": 8.1},
        "kWh/month",
        f"AMDA's residential consumption per user by region, {AMDA_2024}, table 7, p. 51: one "
        "of the three figures of the fit",
    ),
    "households_jitter": param(
        0.15,
        "probability",
        "chance a building holds one household more, and one fewer, per draw (mean-preserving)",
    ),
    "safety_margin": param(0.10, "share", "default 10%, public source to find"),
    "technical_losses": param(0.10, "share", "default 10% until block 7 computes losses"),
    "adoption_ramp": param([0.60, 0.85, 1.00], "share by year", "60%, 85%, then 100%"),
    "growth_years": param(5, "years", "growth over years 1 to 5, flat after"),
    CONNECTION_SHARE_KEY: param(
        -1.0,
        "share",
        "Off uses modelled uptake. A user share from "
        "0 to 1 sets connections from year 1, without an adoption ramp, until the year "
        "everyone connects. Rounded to the nearest household in each draw, keeping "
        "surveyed and pinned connections, then modelled connections and the existing "
        "connection-WTP rank. This is a sizing "
        "assumption, not measured uptake or evidence that households can pay",
    ),
    EVERYONE_KEY: param(
        0,
        "year",
        "0, the default, models who is likely to connect; N from 1 connects every household "
        "from year N, at the service level it would choose or the lowest, with no adoption ramp "
        "from then on. Who would choose to connect is still computed and reported beside it, "
        "never enforced",
    ),
    "horizon_years": param(20, "years", "docs/methods/04-demand.md"),
    "population_growth": param(
        "ine",
        None,
        "ine by default. What the site's households "
        "grow by over the project: ine, the statistics office's projected population of the "
        "site's province (Mozambique: INE 2017-2050, rural), a proxy elsewhere; a number, a "
        "flat yearly rate (0.02 for 2%); 0, none. New households live in the mapped "
        "homesteads: each year's households, connections and residential energy are today's "
        "times the index, public facilities and businesses found on the ground stay. Reported "
        "only when on",
    ),
    "population_growth_residence": param(
        "rural",
        None,
        "which of INE's two series. rural, the default, for rural and peri-urban sites (INE's "
        "urban is its legally designated cities and towns); urban for a site in one",
        choices=(
            ("rural", "INE's rural projection for the province"),
            ("urban", "INE's urban projection for the province"),
        ),
    ),
    "migration_rate": param(0.0, "per year", "in-migration needs the archetype library (MIGRATE5)"),
    "household_peak_by_level": param(
        True,
        None,
        "A "
        "building's "
        "peak, which block 7 sizes the network on, is its households' mean energy over the draws "
        "times a service level's peak hour. Off, all of it at the one level it draws most often, "
        "nearly always the lowest, whose hour is the most peaked. On, each level's energy at that "
        "level's own peak hour, the household block 7's peak multiplier is derived for",
    ),
    "cooling_regime": param(
        "auto",
        None,
        "RAMP cooling regime: 'auto' (all year within 10 degrees of the equator, October to "
        "March south of it, April to September north of it), or NC, AY, OM, AS",
    ),
}
DEFAULTS: dict[str, Any] = values(PARAMS)
GROWTH_KEYS = ("population_growth", "population_growth_residence")
LEVEL_PEAK_KEY = "household_peak_by_level"
GROWTH_CALIBRATED_KEY = "growth_calibrated"
# Keep those bytes; financed offers and the Assumptions defaults use PARAMS above.
CASH_INSTALMENT_PARAM = param(
    1.5,
    None,
    "instalments multiply the latent connection WTP, default 1.5, range 1.1 (Grimm et al. "
    "2020) to 2.0 (Berkouwer and Dean 2022)",
)

MONTHLY_BASIS = (
    "monthly WTP median by AMDA region, {case}: fitted in library/block3_calibration.py with the "
    "desired-level shares. Eastern and Southern at USD 0.40: half of the "
    "connected on the 25 W level (AMDA 2024 p. 53, typical customer 3 kWh/month) and a mean "
    "of 6.12 kWh, which misses table 8's ARPU USD 2.5 (6.25 kWh at 0.40) and table 7's 6 kWh "
    "by about 2% each (they cannot both hold). Western and Central at USD 0.25, with its own "
    "desired shares and without the median target: its ARPU USD 2.0 (table "
    "8) and 8.1 kWh (table 7, p. 51) fix only the mean, 8.05 kWh (each missed by 0.6%), so "
    "the central median is held at the Eastern and Southern one and the split of its 77% "
    "follows. The low and high bundles keep their first ratios to the central (2.0 and 5.0 "
    "against 3.3). AMDA's figures and the fitted medians are at 2023 prices (USD "
    "4.69, 7.74 and 11.73 Eastern and Southern, 4.73, 7.80 and 11.82 Western and Central); "
    "the medians, tariffs, ARPU targets and bounds times d23 = 1.056583 leave every kWh of "
    "the fit as it is and its ARPU 5.66% higher, " + AMDA_AT_2025
)

# Scenario bundles: low, central, high. The connection curve is the same in all three (the Kenya
# fit); they differ in the monthly willingness to pay and in growth.
BUNDLES: dict[str, dict[str, Param]] = {
    "low": {
        "monthly_median_usd": param(
            {"ESA": usd2025_from_2023(4.69), "WCA": usd2025_from_2023(4.73)},
            "USD/month",
            MONTHLY_BASIS.format(case="low")
            + "; simulated at the regional tariff at 2025 prices: ARPU USD 2.18, 5.17 kWh a "
            "month (ESA), USD 1.90, 7.19 kWh (WCA)",
        ),
        "growth": param(0.0, "per year", "growth per connection, low"),
    },
    "central": {
        "monthly_median_usd": param(
            {"ESA": usd2025_from_2023(7.74), "WCA": usd2025_from_2023(7.80)},
            "USD/month",
            MONTHLY_BASIS.format(case="central")
            + "; simulated at the regional tariff at 2025 prices: ARPU USD 2.59, 6.12 kWh a "
            "month, median 3.03 kWh, 99.8% pass the monthly test (ESA; AMDA 2.5 at 2023 prices, "
            "2.64 at 2025's, 6.0 and 3); USD 2.13, 8.05 kWh (WCA; AMDA 2.0 at 2023 prices, 2.11 "
            "at 2025's, and 8.1)",
        ),
        "growth": param(0.08, "per year", "growth per connection, central"),
    },
    "high": {
        "monthly_median_usd": param(
            {"ESA": usd2025_from_2023(11.73), "WCA": usd2025_from_2023(11.82)},
            "USD/month",
            MONTHLY_BASIS.format(case="high")
            + "; simulated at the regional tariff at 2025 prices: ARPU USD 2.88, 6.82 kWh a "
            "month (ESA), USD 2.25, 8.52 kWh (WCA)",
        ),
        "growth": param(0.20, "per year", "growth per connection, high"),
    },
}


for _name, _k in TAKEUP_K.items():
    _mu = float(PARAMS["conn_log_mu"].value) + float(np.log(_k))
    SENSITIVITIES[_name] = {
        "label": f"Take-up {'low' if _k < 1 else 'high'}: every household's willingness to pay "
        f"for a connection times {_k:g}",
        "edits": {"block3.conn_log_mu": round(_mu, 6)},
        "basis": f"the Kenyan curve's location moved by log {_k:g} (symmetric in log with the "
        "other case), its slope, the adoption ramp and the plateau unchanged; a sensitivity on a "
        "curve transferred from Kenya (Lee, Miguel and Wolfram), to check against the TERESA "
        "surveys",
        "sources": ["docs/methods/04-demand.md"],
    }


def bundle_params(name: str, assumptions: Mapping[str, Any] | None = None) -> dict[str, Param]:
    """A bundle's parameters with the user's edits (`block3.<bundle>.<name>`)."""
    flat = {f"{name}.{k}": v for k, v in BUNDLES[name].items()}
    calibrated = resolve(PARAMS, assumptions, "block3")["growth_calibrated"].value is True
    if name == "central" and calibrated:
        # no growth in use per connection (an edit of the growth still wins)
        g = flat["central.growth"]
        flat["central.growth"] = g.model_copy(
            update={
                "value": 0.0,
                "basis": "no growth in use per connection; 8% is the high-demand sensitivity",
                "sources": (AMDA_T67, LMW_2020),
            }
        )
    out = resolve(flat, assumptions, "block3")
    return {k.split(".", 1)[1]: v for k, v in out.items()}


class Structure(StrEnum):
    BLOCKS = "blocks"
    PER_KWH = "per_kwh"
    HYBRID = "hybrid"


class WiringPayer(StrEnum):
    """Who pays the house wiring."""

    HOUSEHOLD = "household"  # part of the household's effective price (the default)
    OPERATOR = "operator"  # nothing upfront for the household, a block 8 connection line
    SUBSIDISED = "subsidised"  # a subsidy pays a share, the household the rest


class BlockRow(BaseModel):
    """One service level: power and weekly energy."""

    model_config = ConfigDict(frozen=True)

    power_w: float
    kwh_week: float


# Placeholder until the public operator menus are compiled.
DEFAULT_BLOCKS = (
    BlockRow(power_w=25, kwh_week=0.7),
    BlockRow(power_w=50, kwh_week=1.4),
    BlockRow(power_w=100, kwh_week=3.5),
    BlockRow(power_w=200, kwh_week=7.0),
    BlockRow(power_w=500, kwh_week=14.0),
)
BLOCKS_BASIS = (
    "sizes 25, 50, 100, 200, 500 W; 25 W is lights and phone charging, 100 Wh/day: MTF tier 1 "
    "(Bhatia and Angelou 2015, ESMAP: at least 3 W and 12 Wh/day, task lighting and phone "
    "charging) and the RAMP tier 1 household (two 20 W bulbs, two 7 W chargers; 38.0 to 39.8 "
    "kWh/yr, peak 25 to 28.5 W per household; Stevanato 2026, doi 10.5281/zenodo.22832973), "
    "weekly energy from the MTF tier floors (200 Wh/day tier 2, 1 kWh/day tier 3); placeholder "
    "until the operator menus are compiled"
)


class Offer(BaseModel):
    """The offer households face, decided at as a fixed price; the cost-reflective loop lives in the
    orchestrator, switched by the run's mode."""

    mode: Literal["fixed", "cost_reflective"] = "fixed"
    structure: Structure = Structure.HYBRID
    tariff_usd_per_kwh: float = Field(ge=0)
    connection_fee_usd: float = Field(default=0.0, ge=0)
    wiring_usd: float = Field(default=DEFAULT_WIRING_USD, ge=0)
    wiring_payer: WiringPayer = WiringPayer.HOUSEHOLD
    wiring_subsidy_share: float = Field(default=0.5, ge=0, le=1)
    instalment_months: int = Field(default=0, ge=0, le=60)
    upfront_share: float | None = Field(default=None, ge=0, le=1)
    blocks: tuple[BlockRow, ...] = DEFAULT_BLOCKS
    lifeline_kwh_month: float | None = None
    # entered by the user: a what-if (user), or measured when the user marks it as the
    # price actually charged; the placeholder default offer is tagged default
    tag: Tag = Tag.USER

    def monthly_kwh(self) -> np.ndarray:
        return np.array([b.kwh_week * WEEKS_PER_MONTH for b in self.blocks])

    def level_prices(self) -> np.ndarray:
        """Monthly price of each service level at the tariff."""
        return self.monthly_kwh() * self.tariff_usd_per_kwh

    def wiring_split(self) -> tuple[float, float, float]:
        """The wiring per connection paid by the household, the operator and a subsidy."""
        w = self.wiring_usd
        if self.wiring_payer == WiringPayer.OPERATOR:
            return 0.0, w, 0.0
        if self.wiring_payer == WiringPayer.SUBSIDISED:
            sub = w * self.wiring_subsidy_share
            return w - sub, 0.0, sub
        return w, 0.0, 0.0

    def household_wiring(self) -> float:
        return self.wiring_split()[0]

    def wiring_shares(self) -> tuple[float, float, float]:
        """The shares of any wiring the household, the operator and a subsidy pay."""
        if self.wiring_payer == WiringPayer.OPERATOR:
            return 0.0, 1.0, 0.0
        if self.wiring_payer == WiringPayer.SUBSIDISED:
            return 1.0 - self.wiring_subsidy_share, 0.0, self.wiring_subsidy_share
        return 1.0, 0.0, 0.0

    def effective_price(self) -> float:
        """What a household weighs against its connection WTP: the fee plus the wiring it pays
        itself."""
        return self.connection_fee_usd + self.household_wiring()

    @model_serializer(mode="wrap")
    def _set_fields_only(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Only the fields the user set: block 3 takes the wiring from its parameters
        where the offer leaves it unset and tags unset fields default, so a stored,
        keyed or exported offer must say which fields were set (read back, it sets the
        same ones)."""
        data: dict[str, Any] = handler(self)
        return {k: v for k, v in data.items() if k in self.model_fields_set}

    def field_tag(self, name: str, default_offer: bool = False) -> Tag:
        """The tag of one offer field: default unless the user set it."""
        if default_offer or name not in self.model_fields_set:
            return Tag.DEFAULT
        return self.tag

    def paid_upfront_share(self, p: Mapping[str, Any] = DEFAULTS) -> float:
        """The share of the fee and wiring paid at connection: all of it without
        instalments, else the offer's share or the parameter's (20%)."""
        if self.instalment_months == 0:
            return 1.0
        if self.upfront_share is not None:
            return self.upfront_share
        return float(p["upfront_share_with_instalments"])

    def upfront(self, p: Mapping[str, Any] = DEFAULTS, price: float | None = None) -> float:
        """Cash at connection: the upfront share of the fee and the household's wiring, the price
        the take-up decision weighs (instalments carry both). `price` is that price when it holds
        more than the offer's own wiring (a homestead's other buildings)."""
        e = self.effective_price() if price is None else price
        return self.paid_upfront_share(p) * e

    def instalment(self, p: Mapping[str, Any] = DEFAULTS, price: float | None = None) -> float:
        """The monthly payment on the rest of the fee and the wiring, before the payments
        never made (block 9's `instalment_default`)."""
        if self.instalment_months == 0:
            return 0.0
        e = self.effective_price() if price is None else price
        return (1 - self.paid_upfront_share(p)) * e / self.instalment_months


class CostReflectiveNotAvailable(RuntimeError):
    """The cost-reflective loop needs blocks 7, 8 and 9."""


# ------------------------------------------------------------------ households


@dataclass
class HouseholdDraw:
    """Per-household attributes for every draw, shape (draws, households)."""

    desired_level: np.ndarray  # index into the block table
    tenant: np.ndarray  # bool
    head_female: np.ndarray | None  # bool, None when the source has no census sex of head


class HouseholdSource(Protocol):
    """Where household attributes come from. Published defaults. The archetype library's synthetic
    households for the district and stratum."""

    id: str
    version: str
    tag: Tag

    def shares(self, region: str = "ESA") -> tuple[float, ...]:
        """The shares of households desiring each service level, in the region."""
        ...

    def draw(
        self,
        rng: Draws,
        draws: int,
        households: int,
        wealth: np.ndarray,
        stratum: str | None,
        tenant_share: float = 0.0,
        region: str = "ESA",
    ) -> HouseholdDraw: ...


MASSELUS_2025 = (
    "Masselus, Ankel-Peters, Gonzalez Sutil, Modi, Mugyenyi, Munyehirwe, Williams and Sievert "
    "(2025), Adoption of Electricity in Rural Rwanda 10 Years after Connection, Nature "
    "Communications 16, 10942, doi 10.1038/s41467-025-66986-0: Results, Household adoption, "
    "and Fig. 1b"
)


class DefaultHouseholdSource:
    """Appliance sets from one published share, the rest fitted or placeholders.

    Masselus et al. (2025, rural Rwanda, 2022 survey of 41 grid communities): "Only 23%
    own other appliances (mostly televisions)" than lamps, phones and radios. That 77/23
    split is the fit's identifying assumption; the 17/5/1 split of the 23% between the
    TV, fridge and heavier levels is a placeholder.
    """

    id = "household-defaults"
    version = "v0"
    tag = Tag.DEFAULT
    # the level a household's appliances can use, the cap on the level it takes, by AMDA region: 77%
    # own nothing beyond lamps, phone and radio (Masselus et al. 2025), split between lights and
    # phone only (25 W) and lamps, phone and radio (50 W) by the joint fit to AMDA 2024
    # (library/block3_calibration.py); 23% more, split 17, 5 and 1 (placeholder)
    shares_by_region: ClassVar[dict[str, tuple[float, ...]]] = {
        "ESA": (0.49, 0.28, 0.17, 0.05, 0.01),
        "WCA": (0.11, 0.66, 0.17, 0.05, 0.01),
    }
    basis = (
        "desired level by AMDA region, 25/50/100/200/500 W: Eastern and Southern 49/28/17/5/1%, "
        "Western and Central 11/66/17/5/1%. 77% own nothing beyond lamps, phone and radio and "
        f"23% more ({MASSELUS_2025}), the fit's identifying assumption; the 25 W/50 W split "
        "fitted with the monthly median to AMDA 2024 at the region's tariff (Eastern and "
        "Southern at USD 0.40 at 2023 prices, 0.4226 at 2025's: half of the connected on 25 W "
        "for p. 53's typical 3 kWh and a mean of 6.12 kWh between table 7's 6 and table 8's "
        "ARPU 2.5; the shares are the same at either price year; Western and Central at USD "
        "0.25 on its table 7 and 8 figures alone, which pin the mean but not the split, so its "
        "median is held at the Eastern and Southern one); the 17/5/1 split is a placeholder"
    )

    def __init__(self, level_shares: tuple[float, ...] | None = None) -> None:
        self._override = level_shares

    def shares(self, region: str = "ESA") -> tuple[float, ...]:
        if self._override is not None:
            return self._override
        return self.shares_by_region.get(region, self.shares_by_region["ESA"])

    def draw(
        self,
        rng: Draws,
        draws: int,
        households: int,
        wealth: np.ndarray,
        stratum: str | None,
        tenant_share: float = 0.0,
        region: str = "ESA",
    ) -> HouseholdDraw:
        u = rng.random((draws, households))
        cuts = np.cumsum(self.shares(region))[:-1]
        desired = np.searchsorted(cuts, u, side="right")
        tenant = rng.random((draws, households)) < tenant_share
        return HouseholdDraw(desired_level=desired, tenant=tenant, head_female=None)


# ------------------------------------------------------------------ willingness to pay


def connection_takeup(price: np.ndarray | float, p: Mapping[str, Any] = DEFAULTS) -> np.ndarray:
    """Share connecting at an effective price (fee plus wiring), before the plateau.

    The default is the logistic in log(P + c) fitted to Lee, Miguel and Wolfram
    (2020); `conn_curve = "price"` gives the plain logistic in P, the sensitivity.
    """
    x = np.maximum(np.asarray(price, dtype=np.float64), 0.0)
    if p["conn_curve"] == "price":
        a, s_, mid = (
            float(p["conn_price_top"]),
            float(p["conn_price_slope"]),
            float(p["conn_price_mid"]),
        )
        out: np.ndarray = a / (1.0 + np.exp(s_ * (x - mid)))
        return out
    a, s_, mu = float(p["conn_top"]), float(p["conn_log_slope"]), float(p["conn_log_mu"])
    c = float(p["conn_offset_usd"])
    out = a / (1.0 + np.exp(s_ * (np.log(x + c) - mu)))
    return out


def takeup_capped(price: np.ndarray | float, p: Mapping[str, Any] = DEFAULTS) -> np.ndarray:
    """Share connecting at an effective price, capped at the plateau."""
    out: np.ndarray = np.minimum(connection_takeup(price, p), float(p["plateau"]))
    return out


def wtp_at_quantile(u: np.ndarray, p: Mapping[str, Any] = DEFAULTS) -> np.ndarray:
    """The curve inverted: the effective price at which a household at uniform u
    stops connecting. Households at or above the plateau never connect (-inf)."""
    u = np.asarray(u, dtype=np.float64)
    cap = float(p["plateau"])
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        if p["conn_curve"] == "price":
            a, s_, mid = (
                float(p["conn_price_top"]),
                float(p["conn_price_slope"]),
                float(p["conn_price_mid"]),
            )
            wtp = mid + np.log(np.maximum(a / u - 1.0, 1e-300)) / s_
        else:
            a, s_, mu = float(p["conn_top"]), float(p["conn_log_slope"]), float(p["conn_log_mu"])
            c = float(p["conn_offset_usd"])
            wtp = np.exp(mu + np.log(np.maximum(a / u - 1.0, 1e-300)) / s_) - c
    out: np.ndarray = np.where((u >= cap) | (u >= a), -np.inf, wtp)
    return out


def wealth_linked_quantiles(
    u: np.ndarray,
    wealth: np.ndarray,
    rho: float,
    noise: np.ndarray,
    active: np.ndarray | None = None,
) -> np.ndarray:
    """Reassign each draw's active quantiles by wealth and noise.

    Higher scores take smaller quantiles, hence higher connection WTP. Stable ranks
    break wealth ties in slot order. At rho 0 the original draw is returned unchanged.
    """
    if not 0.0 <= rho <= 1.0:
        raise ValueError("wealth_link_rho must be between 0 and 1")
    if rho == 0.0:
        return u
    out = u.copy()
    for d in range(u.shape[0]):
        idx = np.flatnonzero(active[d]) if active is not None else np.arange(u.shape[1])
        k = len(idx)
        if k == 0:
            continue
        rank = np.empty(k, dtype=np.int64)
        rank[np.argsort(wealth[idx], kind="stable")] = np.arange(k)
        z = ndtri((rank + 0.5) / k)
        score = rho * z + np.sqrt(1 - rho**2) * noise[d, idx]
        out[d, idx[np.argsort(-score, kind="stable")]] = np.sort(u[d, idx])
    return out


def draw_connection_wtp(
    rng: Draws, shape: tuple[int, int], p: Mapping[str, Any] = DEFAULTS
) -> np.ndarray:
    """Latent connection WTP per household (USD, against fee plus wiring).

    The curve inverted at a uniform draw, so the share of households whose value
    clears a price P is the curve at P, never above the plateau.
    """
    return wtp_at_quantile(rng.random(shape), p)


def instalment_multiplier(months: int, p: Mapping[str, Any] = DEFAULTS) -> float:
    """What instalments do to the latent connection WTP: x1 when
    paid upfront, rising linearly to the multiplier at `instalment_full_months`."""
    if months <= 0:
        return 1.0
    full = max(int(p["instalment_full_months"]), 1)
    return 1.0 + (float(p["instalment_wtp_multiplier"]) - 1.0) * min(months, full) / full


def draw_monthly_wtp(
    rng: Draws,
    shape: tuple[int, int],
    median: float,
    wealth: np.ndarray,
    p: Mapping[str, Any] = DEFAULTS,
) -> np.ndarray:
    """Monthly WTP: lognormal around the scenario median, scaled by the wealth score."""
    sigma = float(p["monthly_sigma"])
    slope = float(p["wealth_slope"])
    mult = np.exp(slope * (np.asarray(wealth, dtype=np.float64) - 0.5))
    z = rng.standard_normal(shape)
    wtp = median * mult[None, :] * np.exp(sigma * z) * float(p["realisation_factor"])
    return np.clip(wtp, float(p["monthly_min_usd"]), float(p["monthly_max_usd"]))


# ------------------------------------------------------------------ decide


@dataclass
class Decision:
    connected: np.ndarray  # bool (draws, households)
    level: np.ndarray  # int (draws, households), -1 when not connected
    kwh_month: np.ndarray  # float (draws, households)
    financed: np.ndarray | None = None  # bool, only when instalments are offered


def decide(
    offer: Offer,
    conn_wtp: np.ndarray,
    monthly_wtp: np.ndarray,
    desired_level: np.ndarray,
    tenant: np.ndarray,
    p: Mapping[str, Any] = DEFAULTS,
    extra_price: np.ndarray | None = None,
) -> Decision:
    """Cash or scheduled instalments, whichever preserves more useful service.

    Cash has no observed liquidity constraint. Finance tests the same full connection
    price against WTP (neutral multiplier 1), and reserves each scheduled repayment
    before buying energy. Prefer finance on equal service, cash if debt reduces use.
    """
    if offer.instalment_months == 0:
        return _decide_cash(offer, conn_wtp, monthly_wtp, desired_level, tenant, p, extra_price)
    cash_offer = offer.model_copy(update={"instalment_months": 0})
    cash = _decide_cash(cash_offer, conn_wtp, monthly_wtp, desired_level, tenant, p, extra_price)
    price = offer.effective_price() + (0.0 if extra_price is None else extra_price[None, :])
    payment = (1 - offer.paid_upfront_share(p)) * price / offer.instalment_months
    finance = _decide_cash(
        cash_offer,
        conn_wtp * instalment_multiplier(offer.instalment_months, p),
        monthly_wtp - payment,
        desired_level,
        tenant,
        p,
        extra_price,
    )
    financed = finance.connected & (~cash.connected | (finance.kwh_month >= cash.kwh_month))
    return Decision(
        connected=cash.connected | finance.connected,
        level=np.where(financed, finance.level, cash.level),
        kwh_month=np.where(financed, finance.kwh_month, cash.kwh_month),
        financed=financed,
    )


def _decide_cash(
    offer: Offer,
    conn_wtp: np.ndarray,
    monthly_wtp: np.ndarray,
    desired_level: np.ndarray,
    tenant: np.ndarray,
    p: Mapping[str, Any] = DEFAULTS,
    extra_price: np.ndarray | None = None,
) -> Decision:
    """The original cash decision, also used with the debt-adjusted finance budget."""
    if offer.mode == "cost_reflective":
        raise CostReflectiveNotAvailable("the cost-reflective loop needs blocks 7, 8 and 9")
    landlord = float(p["landlord_factor"])
    desired_level = np.minimum(desired_level, len(offer.blocks) - 1)
    mult = instalment_multiplier(offer.instalment_months, p)
    wtp_c = np.where(tenant, conn_wtp * landlord, conn_wtp) * mult
    # a homestead of several buildings pays for wiring its other buildings too (its share,
    # by who pays the wiring): per household, the same in every draw
    price = offer.effective_price() + (0.0 if extra_price is None else extra_price[None, :])
    clears = wtp_c >= price
    prices = offer.level_prices()
    kwh = offer.monthly_kwh()

    if offer.structure == Structure.PER_KWH:
        lifeline = offer.lifeline_kwh_month or float(kwh[0])
        budget_kwh = np.where(
            offer.tariff_usd_per_kwh > 0, monthly_wtp / max(offer.tariff_usd_per_kwh, 1e-9), np.inf
        )
        desired_kwh = kwh[desired_level]
        connected = clears & (monthly_wtp >= lifeline * offer.tariff_usd_per_kwh)
        use = np.maximum(np.minimum(budget_kwh, desired_kwh), lifeline)
        # a use between a lifeline and the first level's energy is billed at that use and
        # shaped on the first level's profile (45): a connected household holds a level
        level = np.where(connected, np.maximum(np.searchsorted(kwh, use, side="right") - 1, 0), -1)
        return Decision(
            connected=connected,
            level=np.maximum(level, -1),
            kwh_month=np.where(connected, use, 0.0),
        )
    # blocks and hybrid (households on blocks): the level is the largest affordable row
    connected = clears & (monthly_wtp >= float(prices[0]))
    affordable = np.searchsorted(prices, monthly_wtp, side="right") - 1
    level = np.minimum(affordable, desired_level)
    level = np.where(connected, np.maximum(level, 0), -1)
    kwh_month = np.where(connected, kwh[np.maximum(level, 0)], 0.0)
    return Decision(connected=connected, level=level, kwh_month=kwh_month)


def lifeline_below_first_level(offer: Offer) -> bool:
    """A per-kWh offer whose lifeline lies above zero and below the first level's energy:
    the only offer under which a connected household's use can fall under the first level,
    and the only one whose run prints `LIFELINE_OUTPUT_VERSION` (45)."""
    lifeline = offer.lifeline_kwh_month
    return (
        offer.structure == Structure.PER_KWH
        and bool(lifeline)
        and float(lifeline or 0.0) < float(offer.monthly_kwh()[0])
    )


def arpu(offer: Offer, dec: Decision) -> np.ndarray:
    """Energy revenue per connected household per month, per draw (instalments excluded)."""
    bills = dec.kwh_month * offer.tariff_usd_per_kwh
    n = dec.connected.sum(axis=-1)
    out: np.ndarray = np.divide(bills.sum(axis=-1), n, out=np.zeros(bills.shape[:-1]), where=n > 0)
    return out


def mtf_tier(power_w: float, kwh_day: float) -> int:
    """MTF tier from capacity and daily energy (ESMAP multi-tier framework thresholds)."""
    tiers = ((5, 2000, 8.2), (4, 800, 3.4), (3, 200, 1.0), (2, 50, 0.2), (1, 3, 0.012))
    for tier, w, kwh in tiers:
        if power_w >= w and kwh_day >= kwh:
            return tier
    return 0
