"""Bankability: what a site can honestly say to an investor, a lender and a grant programme.

Everything here is read-only on a stored run. It starts from a financial basis, the full- precision
tariff, demand, costs, collection, currency, finance and support of one design
(`block9.rate_scenarios.financial_basis`, which the affordability step stores at the affordable
tariff), and runs it through block 9's one cash-flow model (`block9.cashflow`): `annual` for the
itemised years, `gap_split` for the grant rule at another rate, `sculpted_schedule` for debt, `_tax`
for levered tax, `irr` and `npv`. No new cash-flow arithmetic: the debt and the equity line are put
together the way `annual` puts them together.

The sections:

- A, returns before support: the unlevered project flows with every public payment taken
  out (grants, buy-down, fee subsidy), their IRR in real and in nominal USD, their NPV at
  the run's WACC and at each hurdle;
- B, support to a hurdle: The rule (the capital gap paid as capex is spent, plus the operating
  subsidy where the running costs are not covered) at the hurdle's real rate in place of the WACC;
  at the WACC it is the investor headline itself;
- C, can it run itself: sales over the running costs by year, the margin, ARPU against the
  break-even ARPU;
- D, debt it can carry: one loan sculpted to the unlevered CFADS over the sizing DSCR over
  the tenor, interest paid in cash, capped at the gearing cap of the initial capex;
- F, sources and uses at the build, and the month-by-month cash gap of a grant paid after
  commissioning;
- G, stresses: the same basis with revenue or running costs rescaled, or a step devaluation,
  the grant and the loan held; no re-sizing, no re-dispatch;
- H, grid arrival: net book value plus months of net revenue over the debt outstanding, by
  year (a constructed test, ARENE RN 2/2022 Art. 8's formula in Mozambique).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

import numpy as np

from gisele.core.block9 import cashflow as cf
from gisele.core.params import Param, param, resolve
from gisele.core.types import Tag

CODE_VERSION = "bankability/1"
PREFIX = "bankability"

# ------------------------------------------------------------------ sources

CB2020 = (
    "CrossBoundary 2020, Open-Sourcing Infrastructure Finance for Mini-Grids, "
    "https://crossboundary.com/wp-content/uploads/2023/10/"
    "Open-Sourcing-Infrastructure-Finance-for-Mini-Grids-FINAL.pdf"
)
CB_LAB = (
    "CrossBoundary Mini-Grid Innovation Lab press release, 2023, https://nextbillion.net/news/"
    "press-release-distribution-network-infrastructure-drives-down-capex-and-boosts-irr-for-"
    "mini-grids-crossboundary-mini-grid-innovation-lab-finds"
)
CB_TARIFF = (
    "CrossBoundary 2020 tariff insight, https://crossboundary.com/tariff-reduction-innovation-"
    "insight-measuring-the-impact-of-reducing-mini-grid-tariffs-on-customer-consumption-and-"
    "grid-npv/"
)
AMDA2024 = (
    "AMDA 2024, Benchmarking Africa's Minigrids, https://www.africamda.org/wp-content/uploads/"
    "2025/04/Benchmarking-Africas-Minigrids-Report-2024-Online-version.pdf"
)
# The debt terms: each a cited reference beside the ratio the page shows; no figure changes
AFDB_NEP = (
    "AfDB 2018, Nigeria Electrification Project, project appraisal report, printed p. 11, "
    "Tables 3.1.3.1 and 3.1.4.1: a forecast, not a covenant, of a 1.30 minimum DSCR (2.01 "
    "average) at NGN 200/kWh and 1.10 minimum in its NGN 150/kWh base case; no contractual "
    "floor found, https://www.afdb.org/fileadmin/uploads/afdb/Documents/Project-and-Operations/"
    "PESR_NG_NIGERIA_ELECTRIFICATION_PROJECT_CORR_EN-final.pdf"
)
CBEA_SCULPT = (
    "CrossBoundary Energy Access 2020, Open-Sourcing Infrastructure Finance for Mini-Grids, "
    "p. 42, Exhibit 23: 2.0 as a worked debt-sculpting target for a sample mini-grid "
    "portfolio, debt service being the expected cash flow available for it over 2.0, "
    "https://crossboundary.com/wp-content/uploads/2023/10/"
    "Open-Sourcing-Infrastructure-Finance-for-Mini-Grids-FINAL.pdf#page=42"
)

# The page (`viewLines.ts`) and the report say the same words.
AFDB_MINIMUM_WORDS = (
    "the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public mini-grid "
    "loan discloses its covenant)"
)


def minimum_cover_words(value: float | None) -> str:
    """The minimum debt cover a run checks the loan against (block 9's `dscr_covenant`), with what
    it is: at 1.3x the words, at any other value the run's own check, with no source claimed."""
    if value is None:
        return "the minimum cover"
    x = f"{value:g}x"
    if math.isclose(value, 1.3):
        return f"{x}, {AFDB_MINIMUM_WORDS}"
    return f"{x}, the minimum cover this run checks the loan against"


REA_PBG = (
    "REA, Nigeria Electrification Project performance-based grant, "
    "https://www.dares.rea.gov.ng/assets/documents/minigrid-PBG.pdf"
)
UEF = (
    "SEforALL Universal Energy Facility, https://www.seforall.org/news/"
    "universal-energy-facility-opens-for-mini-grid-projects"
)
BROOKINGS = (
    "Brookings 2020, https://www.brookings.edu/articles/"
    "lessons-from-the-proliferating-mini-grid-incentive-programs-in-africa/"
)
KANANI = (
    "Kanani, ERRA 2022, https://erranet.org/wp-content/uploads/2022/04/04_C.Kanani_Mini-grid-"
    "procurement-approaches-generation-of-different-financing-options-and-determination-of-"
    "cost-benchmarks_ERRA_Africa2_Webinar_Nov2022.pdf"
)
SNV_KENYA = (
    "SNV/EnDev Kenya RBF factsheet, "
    "https://snv.org/assets/explore/download/rbf-mini-grids-factsheet_kenya.pdf"
)
CBN = (
    "Central Bank of Nigeria, Solar Connection Facility guidelines, pp. 5-10, "
    "https://www.cbn.gov.ng/Out/2020/DFD/Solar%20Connections%20Facility%20Guidelines%201.0.pdf"
)
UNDP_DREI = (
    "UNDP DREI 2018, https://www.undp.org/sites/g/files/zskgke326/files/publications/"
    "2018%20DREI%20Off-Grid%20Exec%20Sum%20Final%20(20190306).pdf"
)
IMPERIAL = (
    "Imperial College / BGFA 2026, Are Mini-Grids Financially Viable at Scale, "
    "https://mecs.org.uk/wp-content/uploads/2026/08/"
    "Are-Mini-Grids-Financially-Viable-at-Scale-Lessons-from-Zambia.pdf"
)
FORVIS = (
    "Forvis Mazars, debt service coverage ratio, "
    "https://financialmodelling.forvismazars.com/resources/debt-service-coverage-ratio-dscr/"
)
WILLIAMS = (
    "Williams et al. 2018, https://www.cmu.edu/ceic/assets/docs/publications/published-papers/"
    "2017-and-2018/williams-et-al-2018.pdf"
)
RMI_AMP = (
    "RMI/AMP 2026, Managing currency risk in Africa mini-grid finance, pp. 9-10, 22, "
    "https://africaminigrids.org/wp-content/uploads/2026/06/"
    "rmi-2026-june-managing-currency-risk-in-africa-minigrid-finance.pdf"
)
BDM = (
    "Banco de Moçambique, Q1 2026 markets bulletin, "
    "https://www.bancomoc.mz/media/53wj0y5o/q1-2026-markets-bulletin_v01.pdf"
)
CREVANI = (
    "Crevani et al. 2023, "
    "https://re.public.polimi.it/bitstream/11311/1247499/1/069564-0178open%20%281%29.pdf"
)
ARENE_RN2 = (
    "ARENE, Resolução Normativa 2/2022 (mini-grid interconnection), Arts. 6 and 8, "
    "https://www.lerenovaveis.org/contents/lerpublication/"
    "mocambique--resolucao-normativa-2-arene-ca-22_-interligacao-mini-redes.pdf"
)
DECREE_93 = (
    "Decree 93/2021, off-grid access regulation, "
    "https://mocambique.lerenovaveis.org/contents/lerpublication/"
    "decreto-93-2021_regulamento-de-acesso-a-energia-nas-zonas-fora-da-rede_6586.pdf"
)
BRILHO = (
    "SNV BRILHO 2024, pp. 38-41, https://www.snv.org/assets/downloads/f/191310/x/586ed907e4/"
    "brilho_transforming-off-grid-energy-access-in-mozambique-2024_final.pdf"
)
ARTICLE_8 = {
    "citation": "ARENE, Resolução Normativa 2/ARENE-CA/2022 of 19 December 2022, Boletim da "
    "República, I Série, no. 93, 16 May 2023, Artigo 8, p. 918",
    "book_value": "valor contabilístico auditado: the audited book value of the assets made "
    "idle or acquired; defined in Anexo I (p. 920) as original cost plus added expenses, "
    "less depreciation, amortisation and impairment",
    "lost_profits": "fixados na base do valor total das receitas líquidas auditadas: the "
    "audited net revenue of the 12 months before the concession ends; Anexo I does not "
    "define receitas líquidas, so sales is read as net revenue and EBITDA is the lower bound",
    "screen_30km": "Art. 5(2) and 5(3) use the same 30 km distance as the risk register's "
    "grid-proximity screen",
    "quoted_by": "quoted from the text; to check against the source",
}
ARENE_RN1 = (
    "ARENE, Resolução Normativa 1/ARENE-CA/2022, the mini-grid tariff regulation of 19 December "
    "2022 (article and page to cite)"
)
NERC = (
    "NERC 2026 Mini-Grid Regulations, five-year tariff control period, "
    "https://nerc.gov.ng/wp-content/uploads/2026/04/Mini-Grid-Regulations-2026.pdf"
)
ATMOSFAIR = "atmosfair PDD, https://atmosfair.de/wp-content/uploads/pdd-rural-elec-nigeria.pdf"
POWER_AFRICA = (
    "Power Africa 2023, carbon credits for off-grid solar companies, "
    "https://scms.usaid.gov/sites/default/files/2023-11/"
    "Power-Africa-Carbon-Credits-for-OGS-Companies.pdf"
)
RESEARCH = "docs/methods/11-business-model.md"
ILLUSTRATIVE = "illustrative, not sourced"

# ------------------------------------------------------------------ the assumptions

PARAMS: dict[str, Param] = {
    "hurdles_nominal": param(
        (0.11, 0.15, 0.20),
        "per year, nominal USD",
        "the support table's three hurdles: 11%, CrossBoundary 2020's levered "
        "equity IRR on one senior tranche (pp. 40, 45); 15%, the practitioner's equity rule "
        "(Kanani, ERRA 2022); 20%, inside the developer range of 15 to 25%",
        Tag.PROXY,
        (CB2020, KANANI),
    ),
    "dscr_sizing": param(
        2.0,
        "ratio",
        "the loan is sculpted to the cash flow available for debt service over this ratio: "
        "CrossBoundary Energy Access uses 2.0 as a worked debt-sculpting target for a sample "
        "mini-grid portfolio (also CrossBoundary 2020 pp. 40-45). A sizing ratio, not a "
        "lender's floor. For comparison: 1.3x, " + AFDB_MINIMUM_WORDS + ", with a 2.01x "
        "average at NGN 200/kWh",
        Tag.PROXY,
        (CBEA_SCULPT, CB2020, AFDB_NEP),
    ),
    "tenor_years": param(
        10,
        "years",
        "repaid over the first 10 years, CrossBoundary 2020 p. 40, Exhibit 21 (a sample "
        "portfolio's senior debt)",
        Tag.PROXY,
        (CB2020,),
    ),
    "debt_rate_real": param(
        None,
        "per year, real",
        "the loan's real rate; empty takes the run's own (finance.cost_of_debt_real, block "
        "9's first tranche, a placeholder), or with debt_currency local the country table's "
        "local lending rate. No DFI hard-currency mini-grid loan price is published",
    ),
    "debt_currency": param(
        "hard",
        None,
        "hard: a USD loan, as block 9's; local: in local currency at the country table's "
        "local lending rate, refused where the country has none",
        choices=(("hard", "Hard currency (USD)"), ("local", "Local currency")),
    ),
    "gearing_cap": param(
        0.70,
        "share of the initial capex",
        "the Central Bank of Nigeria's Solar Connection Facility lends up to 70% of project cost",
        Tag.PROXY,
        (CBN,),
    ),
    "build_months": param(
        12,
        "months",
        f"the build, capex spent evenly over it; {ILLUSTRATIVE} (the middle of the 6 to 18 "
        "months CrossBoundary 2020 prices construction capital over)",
    ),
    "grant_first_share": param(
        0.40,
        "share of the grant",
        "paid at commissioning, the rest later: Nigeria's performance-based grant pays 40% "
        "after commissioning and 60% after three months of verified connections",
        Tag.PROXY,
        (REA_PBG,),
    ),
    "grant_second_months": param(
        3,
        "months after commissioning",
        "the second payment, three months of verified connections (Nigeria's PBG)",
        Tag.PROXY,
        (REA_PBG,),
    ),
    "approval_lag_months": param(
        {"MOZ": 6},
        "months",
        "a country's wait before any grant is drawn. Mozambique: no BRILHO drawdown before "
        f"ARENE approves the concession (SNV BRILHO 2024); the length is {ILLUSTRATIVE}. "
        "Elsewhere none",
        sources=(BRILHO,),
    ),
    "bridge_rate": param(
        0.175,
        "per year, nominal",
        "the cost of the capital that pre-finances the build until the loan and the grant "
        "arrive: the middle of CrossBoundary 2020's 15 to 20% for construction finance",
        Tag.PROXY,
        (CB2020,),
    ),
    "stress_demand": param(
        -0.25,
        "share of kWh sold",
        "CrossBoundary 2020 p. 28's tornado: a 25% miss on consumption",
        Tag.PROXY,
        (CB2020,),
    ),
    "stress_tariff": param(
        -0.25,
        "share of the tariff",
        "CrossBoundary 2020 p. 28: tariff 25% lower",
        Tag.PROXY,
        (CB2020,),
    ),
    "stress_om": param(
        0.25,
        "share of the running costs",
        "CrossBoundary 2020 p. 28: O&M 25% higher",
        Tag.PROXY,
        (CB2020,),
    ),
    "stress_collection": param(
        -0.10,
        "share of the payment rates",
        f"every class pays 10% less of what it owes; {ILLUSTRATIVE}: no lender stress for "
        "collection is published",
    ),
    "devaluation_steps": param(
        (0.10, 0.20, 0.30),
        "share of the exchange rate",
        "one-off depreciation steps, RMI/AMP 2026's 10, 20 and 30% sensitivities; a step fits a "
        "currency held flat (the metical since mid-2021)",
        Tag.PROXY,
        (RMI_AMP,),
    ),
    "devaluation_year": param(
        1,
        "year",
        f"the step lands in the first operating year and the tariff does not follow it; "
        f"{ILLUSTRATIVE}",
    ),
    "tariff_periods": param(
        {"MOZ": (2, 4), "NGA": (5, 5), "other": (5, 5)},
        "years: the first tariff period, then each one after",
        "the catch-up case: the tariff is reset at each review, so a step is passed through "
        "from the start of the next tariff period. Mozambique: the first period lasts two "
        "years and each one after it four (ARENE Resolução Normativa 1/ARENE-CA/2022); "
        f"Nigeria: five-year control periods (NERC 2026); elsewhere five years, {ILLUSTRATIVE}",
        Tag.PROXY,
        (ARENE_RN1, NERC),
    ),
    "small_loan_share": param(
        0.10,
        "share of the initial capex",
        f"below it, D's loan is small and the grid-arrival cover says little; {ILLUSTRATIVE}",
    ),
    "arrival_revenue_months": param(
        12,
        "months",
        "grid arrival in Mozambique pays audited net book value plus 12 months of audited net "
        "revenue (ARENE RN 2/2022 Art. 8)",
        Tag.PROXY,
        (ARENE_RN2,),
    ),
    "carbon_t_per_household": param(
        0.30,
        "tCO2 per household a year",
        "the one documented mini-grid carbon project (atmosfair and PowerGen, Nigeria, Gold "
        "Standard, diesel baseline 0.8 tCO2/MWh)",
        Tag.PROXY,
        (ATMOSFAIR,),
    ),
    "carbon_price_usd_t": param(
        11.0,
        "USD per tCO2",
        "the middle of the USD 10 to 12 a credit seen in 2021-2022; registration costs USD "
        "100,000 to 200,000 and takes about three years",
        Tag.PROXY,
        (POWER_AFRICA,),
    ),
}

# ------------------------------------------------------------------ benchmarks, never applied


def _bench(label: str, unit: str, source: str, **values: float) -> dict[str, Any]:
    return {"label": label, "unit": unit, "tag": Tag.REFERENCE.value, "source": source, **values}


BENCHMARKS: dict[str, dict[str, Any]] = {
    "base_case_irr": _bench(
        "Measured base-case project IRR, five developers 2020-2023, against a 12% target",
        "per year",
        CB_LAB,
        value=0.05,
        target=0.12,
    ),
    "owner_hurdle": _bench(
        "Long-term owner of operating assets",
        "per year",
        f"{CB2020}, pp. 19-21",
        low=0.10,
        high=0.15,
    ),
    "developer_hurdle": _bench(
        "Developer equity", "per year", f"{CB2020}, pp. 19-21; {IMPERIAL}", low=0.15, high=0.25
    ),
    "kenya_cost_of_equity": _bench(
        "Cost of equity, solar-battery mini-grids, Kenya", "per year", UNDP_DREI, value=0.23
    ),
    "zambia_hurdle": _bench(
        "Hurdle, today's market, Zambia (after Agutu et al. 2022)",
        "per year",
        IMPERIAL,
        value=0.247,
    ),
    "equity_irr": _bench(
        "Levered equity IRR, one senior tranche (15% if regeared in years 5 and 10)",
        "per year",
        f"{CB2020}, pp. 40, 45",
        value=0.11,
        regeared=0.15,
    ),
    "grant_per_connection": _bench(
        "Results-based grants per connection (Nigeria NEP)",
        "USD",
        f"{AMDA2024}, p. 32; {REA_PBG}",
        low=350.0,
        high=600.0,
    ),
    "uef_grant": _bench(
        "Universal Energy Facility, first wave", "USD per connection", UEF, value=433.0
    ),
    "brookings_grant": _bench(
        "Results-based payments across 20 programmes",
        "USD per connection",
        BROOKINGS,
        low=350.0,
        high=500.0,
    ),
    "grant_share_cap": _bench(
        "Donor cap on the grant's share of project cost",
        "share",
        f"{KANANI}; {SNV_KENYA}",
        value=0.50,
    ),
    "operating_recovery": _bench(
        "Operating cost recovery: above 1.0; observed 0.07 to 1.64 in Zambia",
        "ratio",
        IMPERIAL,
        value=1.0,
        low=0.07,
        high=1.64,
    ),
    "operating_margin": _bench(
        "Operating margin target", "share of revenue", f"{CB2020}, p. 27", low=0.50, high=0.70
    ),
    "arpu": _bench(
        "ARPU, all sites (East and Southern Africa: residential 2.5, business 5.2)",
        "USD per connection a month",
        AMDA2024,
        value=3.16,
        residential=2.5,
        business=5.2,
    ),
    "capex_per_connection": _bench(
        "Capex per connection, baseline and target", "USD", CB_TARIFF, value=1000.0, target=500.0
    ),
    "opex_per_connection": _bench(
        "Opex per connection a year, East and Southern Africa", "USD", AMDA2024, value=26.0
    ),
    "tariff": _bench("Average tariff, East and Southern Africa", "USD/kWh", AMDA2024, value=0.40),
    "dscr_sizing": _bench(
        "Mini-grid sizing DSCR", "ratio", f"{CBEA_SCULPT}; {CB2020}, pp. 40-45", value=2.0
    ),
    # the label is the words without the figure, which the page prints after it (value)
    "dscr_covenant": _bench(
        AFDB_MINIMUM_WORDS[0].upper() + AFDB_MINIMUM_WORDS[1:],
        "ratio",
        AFDB_NEP,
        value=1.30,
        minimum=1.30,
        average=2.01,
    ),
    "dscr_contracted": _bench(
        "Contracted solar, strong counterparty", "ratio", FORVIS, low=1.20, high=1.35
    ),
    "dscr_pass": _bench("Pass or fail line, Rwanda study", "ratio", WILLIAMS, value=1.0),
    "debt_to_ebitda": _bench("Optimal band", "ratio", f"{CB2020}, pp. 42-45", low=2.0, high=4.5),
    "stress_deltas": _bench(
        "Project IRR points lost: consumption -25%, tariff -25%, O&M +25%",
        "points",
        f"{CB2020}, p. 28",
        demand=-4.7,
        tariff=-4.6,
        om=-2.3,
    ),
    "moz_lending_rate": _bench(
        "Mozambique, average bank lending rate (policy rate 9.25%)",
        "per year, nominal",
        BDM,
        value=0.226,
    ),
    "moz_debt_crevani": _bench(
        "Cost of debt in a Mozambican mini-grid study", "per year", CREVANI, value=0.26
    ),
    "payback": _bench("Payback", "years", f"{CB2020}, p. 12", low=7.0, high=10.0),
}

# what no source gives, with what the page uses instead
GAPS: tuple[tuple[str, str], ...] = (
    (
        "Lock-up and default DSCR, LLCR, reserve months in a mini-grid term sheet",
        "the sizing DSCR alone; no reserve",
    ),
    ("A DFI hard-currency mini-grid loan's price", "the run's cost of debt, a placeholder"),
    ("A collection-rate or bad-debt benchmark", "an illustrative 10% stress"),
    ("A currency hedge's price per currency", "not priced; the steps show the exposure"),
    ("Guarantee and insurance pricing", "not priced"),
    (
        "A Mozambique site-level capital stack or grant per connection",
        "programme benchmarks from other countries",
    ),
)
NOT_ASSESSED = (
    "track record",
    "audited accounts",
    "permits and the concession",
    "an environmental and social management system",
    "verified metered data",
    "guarantees",
    "insurance",
    "the cost of a currency hedge",
)

# H: a country's rules, cited (Mozambique first; other countries read the country table)
COUNTRY_RULES: dict[str, list[dict[str, str]]] = {
    "MOZ": [
        {
            "topic": "Tariff",
            "rule": "Tariffs rest on accepted costs and permitted revenues, a return on capital "
            "included, and may be capped in line with consumers' ability to pay; the decree "
            "itself fixes no review interval (Art. 23)",
            "source": DECREE_93,
        },
        {
            "topic": "Tariff review",
            "rule": "The first tariff period lasts two years and each one after it four; the "
            "tariff is reset at each review",
            "source": ARENE_RN1,
        },
        {
            "topic": "Grid arrival",
            "rule": "Compensation is the audited net book value of the stranded or acquired "
            "assets plus lost profits of 12 months of audited net revenue, with at least 180 "
            "days' written notice; ARENE sets the amount and the payer (Arts. 6 and 8)",
            "source": ARENE_RN2,
        },
        {
            "topic": "Grant drawdown",
            "rule": "A results-based grant is not drawn before ARENE formally approves the "
            "concession (BRILHO's only named mini-grid award)",
            "source": BRILHO,
        },
    ]
}

# ------------------------------------------------------------------ helpers


def rounded(x: float | None, digits: int = 2) -> float | None:
    """A figure rounded for the answer, None where it is missing or not finite."""
    return None if x is None or not np.isfinite(x) else round(float(x), digits)


_r = rounded


def real_rate(nominal: float, inflation: float) -> float:
    """The real rate of a nominal one: (1 + n) / (1 + inflation) - 1."""
    return (1.0 + nominal) / (1.0 + inflation) - 1.0


def nominal_rate(real: float, inflation: float) -> float:
    return (1.0 + real) * (1.0 + inflation) - 1.0


def before_support(case: cf.Case) -> cf.Case:
    """The case with every public payment taken out (grants, RBF, buy-down, fee subsidy,
    the grant and loan instruments); the grid's arrival and its rule kept."""
    s = case.support
    plain = cf.Support(
        arrival_year=s.arrival_year,
        compensation=s.compensation,
        compensation_asset_life=s.compensation_asset_life,
    )
    return replace(case, support=plain)


def unlevered(tariff: cf.Tariff, demand: cf.Demand, case: cf.Case) -> cf.Annual:
    """`annual` with no loan: the project and its unlevered tax, CFADS before any debt."""
    f = replace(
        case.finance, tranches=(), sculpted_service_usd=None, dsra_months=0.0, capitalised_years=0
    )
    return cf.annual(demand, case.costs, tariff, case.collection, case.currency, f, case.support)


def sign_changes(x: np.ndarray) -> int:
    s = np.sign(np.asarray(x, dtype=np.float64))
    s = s[s != 0]
    return int(np.sum(s[1:] != s[:-1]))


# the range the IRR's roots are reported in
IRR_LO, IRR_HI = -0.95, 3.0


def _polish(x: np.ndarray, r: float) -> float:
    """A few Newton steps on the NPV from a root of the polynomial, to full precision."""
    t = np.arange(len(x), dtype=np.float64)
    for _ in range(8):
        f = float(np.sum(x / (1.0 + r) ** t))
        df = float(np.sum(-t * x / (1.0 + r) ** (t + 1.0)))
        if df == 0.0:
            break
        step = f / df
        r -= step
        if abs(step) < 1e-14:
            break
    return r


# two polished roots closer than this are one root: Newton's method converges only linearly on a
# double root (flows that touch zero without crossing, e.g. -1, 2.2, -1.21 at 10%), so the
# polynomial's pair stays about 1e-8 apart; distinct roots lie much further apart (the close
# pair, -1, 2.204, -1.214403, at 10.1% and 10.3%)
ROOT_SAME = 1e-6


def roots(x: np.ndarray) -> list[float]:
    """Every rate between -95% and 300% at which the NPV is zero, lowest first: the real roots v of
    the discount polynomial sum x_t v^t (v = 1 / (1 + r), so v > 0), each turned into r = 1 / v - 1
    and polished by Newton's method (so close roots are never missed)."""
    x = np.asarray(x, dtype=np.float64)
    nz = np.flatnonzero(x != 0.0)
    if len(nz) < 2:
        return []
    vs = np.roots(x[: int(nz[-1]) + 1][::-1])  # highest power first
    found: list[float] = []
    for v in vs:
        if abs(v.imag) > 1e-6 * max(1.0, abs(v.real)) or v.real <= 0.0:
            continue
        r = 1.0 / float(v.real) - 1.0
        if not IRR_LO - 1e-9 <= r <= IRR_HI + 1e-9:
            continue
        r = _polish(x, r)
        if all(abs(r - q) > ROOT_SAME for q in found):
            found.append(r)
    return sorted(found)


def irr(x: np.ndarray) -> float | None:
    """The IRR where it is unique: flows with one sign change have exactly one (block 9's bisection,
    `cf.irr`). None otherwise: with more than one sign change the IRR is not unique, and `_irr_pair`
    lists the roots instead."""
    return cf.irr(x) if sign_changes(x) == 1 else None


NO_IRR = "no IRR: no rate brings the value to zero"
ONE_FOUND = "one IRR found (flows change sign more than once, so another may exist)"


def _inflation(real: np.ndarray, usd: np.ndarray) -> float:
    """The US inflation the two series carry (nominal = real x (1 + i)^t), read off the year
    with the largest flow; 0 where every year after the first is zero."""
    real, usd = np.asarray(real, dtype=np.float64), np.asarray(usd, dtype=np.float64)
    if len(real) < 2:
        return 0.0
    k = int(np.argmax(np.abs(real[1:]))) + 1
    if real[k] == 0.0 or usd[k] / real[k] <= 0.0:
        return 0.0
    return float((usd[k] / real[k]) ** (1.0 / k) - 1.0)


def _irr_pair(real: np.ndarray, usd: np.ndarray) -> dict[str, Any]:
    """The IRR in real and nominal USD, with a status a reader can see:

    - `unique`: one sign change, so exactly one IRR;
    - `one_found`: more than one sign change, one root found between -95% and 300%, given
      with the words "one IRR found (flows change sign more than once, so another may
      exist)";
    - `not_unique`: more than one root found: no single figure, every root listed, and the
      reader leads with the NPV at the named rates;
    - `none`: no rate brings the value to zero.

    Each nominal root is the real one carried at the series' US inflation, (1 + r)(1 + i) - 1,
    so the real and the nominal statuses always agree."""
    n = sign_changes(real)
    if n <= 1:
        r = irr(real)
        if r is None:
            return {"status": "none", "real": None, "nominal_usd": None, "label": NO_IRR}
        return {"status": "unique", "real": _r(r, 6), "nominal_usd": _r(irr(usd), 6)}
    i = _inflation(real, usd)
    found = roots(real)
    nominal = [nominal_rate(r, i) for r in found]
    listed = {
        "sign_changes": n,
        "roots_real": [_r(x, 6) for x in found],
        "roots_nominal_usd": [_r(x, 6) for x in nominal],
    }
    if not found:
        return {"status": "none", "real": None, "nominal_usd": None, "label": NO_IRR, **listed}
    if len(found) == 1:
        return {
            "status": "one_found",
            "real": _r(found[0], 6),
            "nominal_usd": _r(nominal[0], 6),
            "label": ONE_FOUND,
            **listed,
        }
    return {
        "status": "not_unique",
        "real": None,
        "nominal_usd": None,
        "label": f"IRR not unique ({n} sign changes): {len(found)} rates found between -95% "
        "and 300%",
        **listed,
    }


def _counted(demand: cf.Demand) -> np.ndarray:
    """The connections every per-connection figure divides by: every connection but a placed
    irrigation case's pumps (`Demand.counted`), as the headline grant does. The pumps stay in the
    costs and the sales."""
    return np.asarray(demand.counted(), dtype=np.float64)


def _year5(demand: cf.Demand) -> float:
    return float(_counted(demand)[min(4, demand.years - 1)]) if demand.years else 0.0


def _points5(demand: cf.Demand) -> float:
    """The irrigation points in year 5: the meters a per-connection figure does not count."""
    if not demand.years:
        return 0.0
    y = min(4, demand.years - 1)
    return float(demand.connections[y] - _counted(demand)[y])


# ------------------------------------------------------------------ the terms and the loan


@dataclass(frozen=True)
class Terms:
    dscr: float
    tenor: int
    rate_real: float
    currency: str  # hard or local
    gearing_cap: float


# the editable loan terms' bounds: a DSCR under 1.0 sizes a service above the cash available for it,
# which no lender does
TERM_BOUNDS: dict[str, tuple[float, float]] = {
    "dscr_sizing": (1.0, 10.0),
    "tenor_years": (1, 40),
    "debt_rate_real": (-0.5, 1.0),
    "gearing_cap": (0.0, 1.0),
}
CURRENCIES = ("hard", "local")


def check_term(name: str, value: Any) -> float | int | None:
    """A loan term inside its bounds, finite, an integer for the tenor; else ValueError with
    the rule in words. None passes for the rate (the run's own)."""
    if value is None and name == "debt_rate_real":
        return None
    lo, hi = TERM_BOUNDS[name]
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number between {lo:g} and {hi:g}") from None
    if not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}, not {value!r}")
    if name == "tenor_years":
        if not x.is_integer():
            raise ValueError(f"tenor_years must be a whole number of years, not {value!r}")
        return int(x)
    return x


def terms_of(
    p: Mapping[str, Param], case: cf.Case, country: Mapping[str, Any]
) -> tuple[Terms, str]:
    """The loan's terms and a note on its rate: the user's, else the run's first tranche
    (hard), else the country's local lending rate (local). Every term is checked against
    `TERM_BOUNDS` first, whoever passes it."""
    from gisele.core.finance import PARAMS as FINANCE

    for name in TERM_BOUNDS:
        check_term(name, p[name].value)
    if str(p["debt_currency"].value) not in CURRENCIES:
        raise ValueError(f"debt_currency must be hard or local, not {p['debt_currency'].value!r}")

    currency = str(p["debt_currency"].value)
    raw = p["debt_rate_real"].value
    if raw is not None:
        rate, note = float(raw), p["debt_rate_real"].basis
    elif currency == "local":
        local = country.get("local_lending_rate_real")
        if local in (None, ""):
            raise ValueError("no local lending rate for this country in the country table")
        rate, note = float(local), "the country table's local lending rate, real"
    elif case.finance.tranches:
        rate = float(case.finance.tranches[0].rate_real)
        note = "the run's cost of debt (block 9's first tranche), real"
    else:
        rate = float(FINANCE["cost_of_debt_real"].value)
        note = f"finance.cost_of_debt_real's default: {FINANCE['cost_of_debt_real'].basis}"
    return (
        Terms(
            dscr=float(p["dscr_sizing"].value),
            tenor=int(p["tenor_years"].value),
            rate_real=rate,
            currency=currency,
            gearing_cap=float(p["gearing_cap"].value),
        ),
        note,
    )


@dataclass
class Loan:
    """A loan in its own currency, nominal, years 0..H."""

    currency: str
    interest: np.ndarray
    principal: np.ndarray
    balance: np.ndarray
    rate_nominal: float
    capacity: float  # the most the permitted service carries, in the loan's currency
    cap: float

    def local(self, fx: np.ndarray) -> dict[str, np.ndarray]:
        """The loan in local currency nominal at each year's rate."""
        k = fx if self.currency == "hard" else np.ones(len(fx))
        return {
            "interest": self.interest * k,
            "service": (self.interest + self.principal) * k,
            "balance": self.balance * k,
        }

    def usd(self, fx: np.ndarray) -> dict[str, np.ndarray]:
        k = np.ones(len(fx)) if self.currency == "hard" else 1.0 / fx
        return {
            "interest": self.interest * k,
            "service": (self.interest + self.principal) * k,
            "balance": self.balance * k,
        }


def sculpted(a: cf.Annual, case: cf.Case, terms: Terms, cap_usd: float) -> Loan:
    """One loan sculpted to `a`'s CFADS over the sizing DSCR through the tenor, interest paid
    in cash every year, at most `cap_usd` (block 9's `sculpted_schedule`, in USD for a hard
    loan, in local currency for a local one); repaid from the compensation if the grid
    arrives (`repay_at_arrival`)."""
    h = a.years
    n = h + 1
    hard = terms.currency != "local"
    cfads = a.usd["cfads"] if hard else a.local["cfads"]
    inflation = case.currency.inflation_usd if hard else case.currency.inflation_local
    permitted = np.zeros(n)
    last = min(terms.tenor, h)
    permitted[1 : last + 1] = np.maximum(cfads[1 : last + 1], 0.0) / terms.dscr
    cap = max(cap_usd, 0.0) * (1.0 if hard else float(a.fx[0]))
    tr = cf.Tranche(share=1.0, rate_real=terms.rate_real, tenor=terms.tenor, grace=0)
    r = nominal_rate(terms.rate_real, inflation)
    debt = cf.sculpted_schedule(cap, permitted, (tr,), inflation, h)
    capacity = float(cf.debt_capacity(permitted, r)[0])
    arrival = case.support.arrival_year
    if arrival is not None and 0 < arrival <= h:
        cf.repay_at_arrival(debt, arrival)
    return Loan(
        currency="hard" if hard else "local",
        interest=debt["interest"],
        principal=debt["principal"],
        balance=debt["balance"],
        rate_nominal=r,
        capacity=capacity,
        cap=cap,
    )


def levered(a: cf.Annual, case: cf.Case, loan: Loan | None) -> dict[str, np.ndarray]:
    """The equity's flows and the lender's cover with `loan` on `a`, put together as `annual`
    does: tax on EBITDA less depreciation less interest, equity = project + unlevered tax -
    levered tax + draw - service, CFADS = EBITDA - levered tax - replacements - working
    capital. Local nominal, and USD nominal and real."""
    f = case.finance
    n = a.years + 1
    if loan is None:
        lo = {"interest": np.zeros(n), "service": np.zeros(n), "balance": np.zeros(n)}
    else:
        lo = loan.local(a.fx)
    loc = a.local
    taxable = loc["ebitda"] - loc["depreciation"] - lo["interest"]
    tax = cf._tax(taxable, f.tax_rate, f.loss_carry_years)
    draw = np.zeros(n)
    draw[0] = lo["balance"][0]
    equity = loc["project"] + loc["tax_unlevered"] - tax + draw - lo["service"]
    cfads = loc["ebitda"] - tax - loc["replacement"] - loc["working_capital"]
    infl_u = (1.0 + case.currency.inflation_usd) ** np.arange(n, dtype=np.float64)
    out = {
        "equity_local": equity,
        "cfads_local": cfads,
        "service_local": lo["service"],
        "balance_local": lo["balance"],
        "tax_local": tax,
        "equity_usd": equity / a.fx,
        "cfads_usd": cfads / a.fx,
        "service_usd": lo["service"] / a.fx,
        "balance_usd": lo["balance"] / a.fx,
    }
    out["equity_real"] = out["equity_usd"] / infl_u
    return out


def cover(a: cf.Annual, flows: Mapping[str, np.ndarray], loan: Loan | None) -> dict[str, Any]:
    """DSCR by year, its minimum and average over the years serviced, the LLCR at drawdown
    (CFADS over the serviced years at the loan's nominal rate, over the amount drawn, in the
    loan's currency), and debt over EBITDA by year."""
    if loan is None or flows["balance_local"][0] <= 1e-9:
        return {"drawn": False}
    hard = loan.currency == "hard"
    cfads = flows["cfads_usd"] if hard else flows["cfads_local"]
    service = loan.interest + loan.principal
    paying = np.flatnonzero(service > 1e-9)
    dscr: list[float | None] = [None] * (a.years + 1)
    for y in paying:
        dscr[int(y)] = float(cfads[y] / service[y])
    vals = [float(cfads[y] / service[y]) for y in paying]
    last = int(paying[-1]) if len(paying) else 0
    t = np.arange(1, last + 1, dtype=np.float64)
    llcr = float(np.sum(cfads[1 : last + 1] / (1.0 + loan.rate_nominal) ** t)) / float(
        loan.balance[0]
    )
    ebitda = a.usd["ebitda"] if hard else a.local["ebitda"]
    d_e = [
        None if ebitda[y] <= 0 or loan.balance[y] <= 1e-9 else float(loan.balance[y] / ebitda[y])
        for y in range(a.years + 1)
    ]
    return {
        "drawn": True,
        "dscr_by_year": [_r(x, 4) for x in dscr],
        "dscr_min": _r(min(vals), 4) if vals else None,
        "dscr_avg": _r(float(np.mean(vals)), 4) if vals else None,
        "llcr": _r(llcr, 4),
        "debt_to_ebitda_by_year": [_r(x, 4) for x in d_e],
        "repaid_year": last if len(paying) else None,
    }


# ------------------------------------------------------------------ the sections


def rates(
    case: cf.Case, terms: Terms, rate_note: str, country: Mapping[str, Any], loan: Loan
) -> list[dict[str, Any]]:
    """Every rate the page shows, with its currency and basis and a real equivalent at the inflation
    that basis carries, so 8% real USD is never read against 22.6% nominal metical."""
    iu, il = case.currency.inflation_usd, case.currency.inflation_local
    cur = str(country.get("currency") or "local currency")
    out: list[dict[str, Any]] = [
        {
            "rate": "The loan (D)",
            "value": _r(terms.rate_real, 6),
            "currency": "USD" if terms.currency != "local" else cur,
            "basis": "real",
            "nominal": _r(loan.rate_nominal, 6),
            "source": rate_note,
        },
        {
            "rate": "The run's cost of capital (WACC, investor lens)",
            "value": _r(case.finance.wacc_real, 6),
            "currency": "USD",
            "basis": "real",
            "nominal": _r(nominal_rate(case.finance.wacc_real, iu), 6),
            "source": "the investor rate, a placeholder until a published rate is entered",
        },
    ]
    local = country.get("local_lending_rate_real")
    if local not in (None, ""):
        out.append(
            {
                "rate": "The country table's local lending rate",
                "value": _r(float(local), 6),
                "currency": cur,
                "basis": "real",
                "nominal": _r(nominal_rate(float(local), il), 6),
                "source": "country table",
            }
        )
    if str(country.get("iso3") or "") == "MOZ":
        out.append(
            {
                "rate": "Mozambique, average bank lending rate",
                "value": 0.226,
                "currency": "MZN",
                "basis": "nominal",
                "real_equivalent": _r(real_rate(0.226, il), 6),
                "inflation_used": _r(il, 6),
                "source": BDM,
            }
        )
        out.append(
            {
                "rate": "Cost of debt in a Mozambican mini-grid study",
                "value": 0.26,
                "currency": "not stated in the research report (to check)",
                "basis": "not stated in the research report (to check)",
                "real_equivalent": _r(real_rate(0.26, il), 6),
                "inflation_used": _r(il, 6),
                "real_equivalent_if": "nominal metical",
                "source": CREVANI,
            }
        )
    return out


def returns(a: cf.Annual, case: cf.Case, hurdles: Sequence[float]) -> dict[str, Any]:
    """A: the unlevered project before support: IRR, NPV at the WACC and at each hurdle (the
    nominal hurdle on nominal USD flows, which is the real flows at its real rate), simple
    and discounted payback."""
    r, u = a.real["project"], a.usd["project"]
    w = case.finance.wacc_real
    cum = np.cumsum(r)
    disc = np.cumsum(r / (1.0 + w) ** np.arange(len(r), dtype=np.float64))

    def payback(c: np.ndarray) -> int | None:
        return (
            next((y for y in range(1, len(c)) if c[y] >= 0 > c[y - 1]), None)
            if c[-1] >= 0
            else None
        )

    return {
        "irr": _irr_pair(r, u),
        "wacc_real": _r(w, 6),
        "npv_wacc_usd": _r(cf.npv(r, w)),
        "npv_at_hurdles": [{"hurdle_nominal": h, "npv_usd": _r(cf.npv(u, h))} for h in hurdles],
        "payback_year": payback(cum),
        "discounted_payback_year": payback(disc),
        "rule": "the unlevered project flows (EBITDA less capex, replacements, working capital "
        "and unlevered tax, plus the grid-arrival compensation) with every public payment "
        "taken out; IRR in real USD and in nominal USD; a hurdle as published (nominal) "
        "discounts the nominal USD flows",
    }


def support_split(
    tariff: cf.Tariff, demand: cf.Demand, case: cf.Case, rate_real: float
) -> cf.GapSplit:
    """The rule (`gap_split`) at `rate_real` in place of the lens's rate."""
    c = cf.with_changes(case, wacc_real=rate_real, social_rate_real=rate_real)
    return cf.gap_split(tariff, demand, c)


def with_grant(case: cf.Case, split: cf.GapSplit, years: int) -> cf.Case | None:
    """The before-support case with a split's support: its capital grant share paid as capex
    is spent, and its operating subsidy per kWh sold every year (`support_reaches`'s form).
    None where the split is not reachable."""
    if not split.reachable or split.capital_grant_share is None:
        return None
    c = before_support(case)
    if split.operating_subsidy_usd_kwh:
        c = cf.with_changes(
            c, buy_down_usd_kwh=split.operating_subsidy_usd_kwh, buy_down_years=years
        )
    if split.capital_grant_share:
        c = cf.with_changes(c, capital_grant_phased=split.capital_grant_share)
    return c


# below this share of the build, the equity's return says nothing: the grant and the loan
# pay the build, and its IRR rises when the flows worsen (a loan-shaped stream)
EQUITY_FLOOR = 0.01
NO_EQUITY = {
    "real": None,
    "nominal_usd": None,
    "reason": "no equity at risk: the grant and the loan pay at least 99% of the build",
}


def equity_at_risk(equity0: float, capex0: float) -> bool:
    return capex0 > 0 and equity0 >= EQUITY_FLOOR * capex0


def grant_year0_usd(case: cf.Case, split: cf.GapSplit) -> float:
    """The part of a split's capital grant paid on the build, year 0 (real = nominal USD)."""
    return float(split.capital_grant_share or 0.0) * float(case.costs.capex[0])


def financed(
    tariff: cf.Tariff,
    demand: cf.Demand,
    case: cf.Case,
    split: cf.GapSplit,
    terms: Terms,
    sizing: cf.Annual,
) -> dict[str, Any]:
    """E (and B's equity column): the flows with a split's grant and D's loan, sized on the
    before-support CFADS (`sizing`) and capped at the gearing cap and at the capex the grant
    leaves on the build."""
    c = with_grant(case, split, demand.years)
    if c is None:
        return {"status": "not_reachable", "message": cf.NOT_REACHABLE}
    a = unlevered(tariff, demand, c)
    capex0 = float(case.costs.capex[0])
    g0 = grant_year0_usd(case, split)
    gearing = min(max(terms.gearing_cap, 0.0), 1.0)  # a backstop to the bounds
    cap = max(min(gearing * capex0, capex0 - g0), 0.0)
    loan = sculpted(sizing, case, terms, cap)
    flows = levered(a, c, loan)
    debt0 = float(flows["balance_usd"][0])
    equity0 = -float(flows["equity_usd"][0])
    gearing, left = min(max(terms.gearing_cap, 0.0), 1.0) * capex0, max(capex0 - g0, 0.0)
    if debt0 < min(gearing, left) - 1e-6:
        limited = "cash flow"
    else:
        limited = "the capex the grant leaves" if left <= gearing else "gearing cap"
    at_risk = equity_at_risk(equity0, capex0)
    return {
        "status": "computed",
        "grant_pv_usd": _r(split.grant_pv_usd),
        "grant_per_connection_usd": _r(split.grant_per_connection_usd),
        "capital_grant_share": _r(split.capital_grant_share, 6),
        "operating_subsidy_usd_kwh": _r(split.operating_subsidy_usd_kwh, 6),
        "grant_year0_usd": _r(g0),
        "debt_usd": _r(debt0),
        "debt_limited_by": limited,
        "equity_year0_usd": _r(equity0),
        "equity_at_risk": at_risk,
        "project_irr": _irr_pair(a.real["project"], a.usd["project"]),
        "equity_irr": _irr_pair(flows["equity_real"], flows["equity_usd"])
        if at_risk
        else NO_EQUITY,
        "cover": cover(a, flows, loan),
        "_annual": a,
        "_flows": flows,
        "_loan": loan,
        "_case": c,
    }


def operating(a: cf.Annual, demand: cf.Demand, case: cf.Case) -> dict[str, Any]:
    """C: the running costs are sales less EBITDA before support (opex, collection and the
    instalment costs); recovery = sales over them, margin = EBITDA over sales, by year; ARPU
    = sales over connections over 12; the break-even ARPU levelises capex, replacements and
    the running costs over the connection-months at the WACC (before tax)."""
    r = a.real
    sales, ebitda = r["sales"], r["ebitda"]
    running = sales - ebitda
    conn = np.zeros(a.years + 1)
    conn[1:] = _counted(demand)[: a.years]  # without irrigation points
    conn = np.where(a.kwh > 0, conn, 0.0)
    years = range(1, a.years + 1)
    recovery = [None if running[y] <= 0 else float(sales[y] / running[y]) for y in years]
    margin = [None if sales[y] <= 0 else float(ebitda[y] / sales[y]) for y in years]
    arpu = [None if conn[y] <= 0 else float(sales[y] / conn[y] / 12.0) for y in years]
    w = case.finance.wacc_real
    months_pv = 12.0 * cf.npv(conn, w)
    capital_pv = cf.npv(r["capex"] + r["replacement"], w)
    running_pv = cf.npv(running, w)
    sales_pv = cf.npv(sales, w)
    y5 = min(5, a.years)
    kwh_pv = cf.npv(a.kwh, w)
    return {
        "recovery_by_year": [_r(x, 4) for x in recovery],
        "margin_by_year": [_r(x, 4) for x in margin],
        "arpu_by_year": [_r(x, 3) for x in arpu],
        "recovery_year5": _r(recovery[y5 - 1], 4) if a.years else None,
        "margin_year5": _r(margin[y5 - 1], 4) if a.years else None,
        "years_covered": sum(1 for x in recovery if x is not None and x >= 1.0),
        "arpu_levelised_usd_month": _r(sales_pv / months_pv if months_pv > 0 else None, 3),
        "break_even_arpu_usd_month": _r(
            (capital_pv + running_pv) / months_pv if months_pv > 0 else None, 3
        ),
        "running_only_arpu_usd_month": _r(running_pv / months_pv if months_pv > 0 else None, 3),
        "unit_economics": {
            "capex_per_connection_usd": _r(float(np.sum(r["capex"])) / conn[y5])
            if conn[y5] > 0
            else None,
            "running_cost_per_connection_year5_usd": _r(running[y5] / conn[y5])
            if conn[y5] > 0
            else None,
            "revenue_per_kwh_usd": _r(sales_pv / kwh_pv if kwh_pv > 0 else None, 4),
        },
        "rule": "running costs = sales less EBITDA before support (opex with fuel, collection, "
        "instalment costs); recovery = sales / running costs; margin = EBITDA / sales; ARPU = "
        "sales / connections / 12; break-even ARPU = PV(capex + replacements + running "
        "costs) / PV(12 x connections) at the WACC, before tax; the connections leave out a "
        "placed irrigation case's pumps, whose sales and costs stay in",
    }


def debt(sizing: cf.Annual, case: cf.Case, terms: Terms, rate_note: str) -> dict[str, Any]:
    """D: the most debt the before-support cash flow carries at the sizing DSCR, capped at
    the gearing cap of the initial capex; the site's share of a portfolio facility."""
    capex0 = float(case.costs.capex[0])
    cap = min(max(terms.gearing_cap, 0.0), 1.0) * capex0  # a backstop to the bounds
    loan = sculpted(sizing, case, terms, cap)
    flows = levered(sizing, case, loan)
    drawn = float(flows["balance_usd"][0])
    capacity_usd = loan.capacity if loan.currency == "hard" else loan.capacity / float(sizing.fx[0])
    return {
        "debt_usd": _r(drawn),
        "share_of_capex": _r(drawn / capex0 if capex0 > 0 else None, 6),
        "capacity_uncapped_usd": _r(capacity_usd),
        "limited_by": "gearing cap" if capacity_usd > cap + 1e-6 else "cash flow",
        "terms": {
            "dscr": terms.dscr,
            "tenor_years": terms.tenor,
            "rate_real": _r(terms.rate_real, 6),
            "rate_nominal": _r(loan.rate_nominal, 6),
            "rate_basis": rate_note,
            "currency": terms.currency,
            "gearing_cap": terms.gearing_cap,
        },
        "cover": cover(sizing, flows, loan),
        "rule": "sculpted: each year's service is the CFADS before support (EBITDA less "
        "unlevered tax, replacements and working capital) over the DSCR, through the tenor; "
        "the loan is that service's present value at the loan's nominal rate with interest "
        "paid in cash every year (block 9's debt_capacity), capped at the gearing cap of the "
        "initial capex. DSCR and LLCR read the levered CFADS, so a tax shield lifts them "
        "above the sizing ratio. The site's share of a portfolio facility, not a standalone "
        "loan: one site is below any lender's ticket",
        "_loan": loan,
        "_flows": flows,
    }


def cash_gap(
    capex0: float,
    grant0: float,
    debt0: float,
    p: Mapping[str, Param],
    iso3: str | None,
) -> dict[str, Any]:
    """F's timeline, by month: capex spent evenly over the build and pre-financed by the
    developer; the loan drawn at commissioning; the grant in two payments after it (and after
    a country's approval lag). Equity is spent first; the rest is bridge capital at the
    bridge rate until the loan and the grant repay it. The cost of a month is the balance at
    the end of the month before it, at the monthly rate."""
    build = max(int(p["build_months"].value), 1)
    lags = p["approval_lag_months"].value or {}
    lag = int(lags.get(iso3 or "", 0)) if isinstance(lags, Mapping) else int(lags)
    first = float(p["grant_first_share"].value)
    second_m = int(p["grant_second_months"].value)
    equity = max(capex0 - grant0 - debt0, 0.0)
    pay1, pay2 = build + lag, build + lag + second_m
    last = max(pay2 if grant0 > 0 else build, build)
    monthly = (1.0 + float(p["bridge_rate"].value)) ** (1.0 / 12.0) - 1.0
    spend = capex0 / build
    rows = []
    cum_spend = cum_in = 0.0
    bridge_cost = grant_cost = 0.0
    prev_bridge = prev_grant_out = 0.0
    peak = 0.0
    for m in range(1, last + 1):
        bridge_cost += prev_bridge * monthly
        grant_cost += prev_grant_out * monthly
        s = spend if m <= build else 0.0
        receipts = (debt0 if m == build else 0.0) + (
            (grant0 * first if m == pay1 else 0.0) + (grant0 * (1.0 - first) if m == pay2 else 0.0)
        )
        cum_spend += s
        need = cum_spend - cum_in  # before this month's receipts: the peak lands here
        peak = max(peak, need)
        cum_in += receipts
        bridge = max(cum_spend - cum_in - equity, 0.0)
        grant_out = (
            grant0
            - grant0 * ((first if m >= pay1 else 0.0) + ((1.0 - first) if m >= pay2 else 0.0))
            if m >= build
            else 0.0
        )
        rows.append(
            {
                "month": m,
                "spend_usd": _r(s),
                "receipts_usd": _r(receipts),
                "need_usd": _r(cum_spend - cum_in),
                "bridge_usd": _r(bridge),
            }
        )
        prev_bridge, prev_grant_out = bridge, grant_out
    return {
        "months": rows,
        "peak_funding_need_usd": _r(peak),
        "equity_usd": _r(equity),
        "bridge_cost_usd": _r(bridge_cost),
        "grant_delay_cost_usd": _r(grant_cost),
        "grant_paid_month": pay2 if grant0 > 0 else None,
        "approval_lag_months": lag,
        "rule": "capex evenly over the build, pre-financed in full; equity spent first; the "
        "loan drawn at commissioning (the build's last month); the grant paid "
        f"{first:.0%} at commissioning plus the approval lag and the rest {second_m} months "
        "later; bridge cost = the bridge balance at each month's end times the monthly bridge "
        "rate, over the next month; the grant's delay cost is the same on the grant still "
        "unpaid after commissioning",
    }


def sources_and_uses(
    case: cf.Case,
    e: Mapping[str, Any],
    p: Mapping[str, Param],
    iso3: str | None,
    groups: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """F: the build's uses (block 8's capex groups as shares of this design's initial capex,
    where given) and its sources (grant, loan, equity), and the cash gap."""
    capex0 = float(case.costs.capex[0])
    later = float(np.sum(case.costs.capex[1:]))
    uses: list[dict[str, Any]] = []
    total = sum(float(v) for v in (groups or {}).values() if v and v > 0)
    if total > 0:
        for k, v in (groups or {}).items():
            if v and v > 0:
                uses.append({"use": k, "usd": _r(capex0 * float(v) / total)})
    else:
        uses.append({"use": "initial capex", "usd": _r(capex0)})
    if e.get("status") != "computed":
        return {"status": e.get("status"), "uses": uses, "later_capex_usd": _r(later)}
    g0, d0 = float(e["grant_year0_usd"] or 0.0), float(e["debt_usd"] or 0.0)
    eq = max(capex0 - g0 - d0, 0.0)
    gap = cash_gap(capex0, g0, d0, p, iso3)
    return {
        "status": "computed",
        "uses": uses,
        "uses_total_usd": _r(capex0),
        "groups_are_shares": total > 0,
        "later_capex_usd": _r(later),
        "sources": [
            {"source": "grant", "usd": _r(g0), "share": _r(g0 / capex0 if capex0 else None, 4)},
            {"source": "debt", "usd": _r(d0), "share": _r(d0 / capex0 if capex0 else None, 4)},
            {"source": "equity", "usd": _r(eq), "share": _r(eq / capex0 if capex0 else None, 4)},
        ],
        "cash_gap": gap,
        "equity_with_timing": timed_equity(case, e, gap, int(p["build_months"].value)),
    }


def timed_equity(
    case: cf.Case, e: Mapping[str, Any], gap: Mapping[str, Any], build: int
) -> dict[str, Any]:
    """E against F: E's equity flows assume the grant paid as the capex is spent. Here bridge
    capital funds the build until the loan and the grant arrive, and the equity pays its cost, in
    the year the grant's last payment arrives (months 1 to 12 are year 0). The equity IRR with that
    cost, beside E's."""
    if e.get("status") != "computed" or not e.get("equity_at_risk"):
        return {"equity_irr": NO_EQUITY}
    flows = e["_flows"]
    usd = np.array(flows["equity_usd"], dtype=np.float64)
    month = int(gap.get("grant_paid_month") or build)
    year = min((month - 1) // 12, len(usd) - 1)
    cost = float(gap.get("bridge_cost_usd") or 0.0)
    usd[year] -= cost
    infl_u = (1.0 + case.currency.inflation_usd) ** np.arange(len(usd), dtype=np.float64)
    return {
        "equity_irr": _irr_pair(usd / infl_u, usd),
        "bridge_cost_usd": _r(cost),
        "year": year,
        "rule": "E's equity flows less the bridge cost, paid in the year the grant's last "
        "payment arrives; bridge capital funds the build until the loan and the grant arrive",
    }


def periods_of(p: Mapping[str, Param], iso3: str | None) -> tuple[int, int]:
    table = p["tariff_periods"].value or {}
    first, every = table.get(iso3 or "", table.get("other", (5, 5)))
    return int(first), int(every)


def catch_up_year(step_year: int, first: int, every: int) -> int:
    """The first operating year of the tariff period after the one the step lands in: the
    first period is years 1 to `first`, each one after it `every` years long."""
    start = first + 1
    while start <= step_year:
        start += max(every, 1)
    return start


def stressed_inputs(
    kind: str,
    x: float,
    tariff: cf.Tariff,
    demand: cf.Demand,
    case: cf.Case,
    year: int,
    review: int = 0,
) -> tuple[cf.Tariff, cf.Demand, cf.Case]:
    """G: one stress on the basis. Revenue and running costs are rescaled; nothing is
    re-sized or re-dispatched (fuel does not fall with demand)."""
    if kind == "demand":
        return tariff, demand.scaled(kwh=1.0 + x), case
    if kind == "tariff":
        return tariff.scaled(tariff.household * (1.0 + x)), demand, case
    if kind == "om":
        costs = replace(case.costs, opex=np.asarray(case.costs.opex) * (1.0 + x))
        return tariff, demand, replace(case, costs=costs)
    if kind == "collection":
        c = case.collection
        k = 1.0 + x
        coll = replace(
            c, household=c.household * k, productive=c.productive * k, public=c.public * k
        )
        return tariff, demand, replace(case, collection=coll)
    if kind in ("devaluation", "catch_up"):
        cur = replace(case.currency, devaluation=x, devaluation_year=year)
        d = demand
        if kind == "catch_up":
            # from the review on, the tariff in local currency rises by the step: every
            # class's revenue, as more kWh at the same tariff would give, nothing re-dispatched
            f = np.ones(demand.years)
            f[max(review - 1, 0) :] = 1.0 + x
            d = replace(
                demand,
                kwh_residential=demand.kwh_residential * f,
                kwh_productive=demand.kwh_productive * f,
                kwh_public=demand.kwh_public * f,
            )
        return tariff, d, replace(case, currency=cur)
    raise ValueError(kind)


def stresses(
    tariff: cf.Tariff,
    demand: cf.Demand,
    case: cf.Case,
    p: Mapping[str, Param],
    base: Mapping[str, Any],
    e: Mapping[str, Any],
    loan: Loan | None,
    iso3: str | None = None,
) -> list[dict[str, Any]]:
    """Each stress's project IRR before support and its NPV at the WACC (defined where no
    IRR is, as on a site whose revenue does not cover its running costs), each against `base`;
    the minimum DSCR of the loan, held, on the stressed cash flow before support;
    and, where equity is at risk at the build, the equity IRR with the grant and loan held
    (each loan's service fixed, levered tax again)."""
    base_irr = base["irr"]
    w = case.finance.wacc_real
    year = int(p["devaluation_year"].value)
    first, every = periods_of(p, iso3)
    # `review` is the first year the caught-up tariff applies (stressed_inputs' argument)
    review = catch_up_year(year, first, every)
    cases: list[tuple[str, str, float]] = [
        ("demand", "kWh sold", float(p["stress_demand"].value)),
        ("tariff", "Tariff", float(p["stress_tariff"].value)),
        ("om", "Operating and maintenance costs (opex)", float(p["stress_om"].value)),
        ("collection", "Payment rates", float(p["stress_collection"].value)),
    ]
    steps = [float(d) for d in p["devaluation_steps"].value]
    cases += [("devaluation", "Step devaluation", d) for d in steps]
    # a tariff indexed to the US dollar follows the exchange rate already (`annual`), so the step is
    # passed through at once and no catch-up applies
    usd_tariff = case.currency.indexation == "usd"
    if not usd_tariff:
        cases += [("catch_up", "Step devaluation, tariff catches up", d) for d in steps]
    rules = {
        "devaluation": "the tariff is indexed to the US dollar, so it follows the step at once"
        if usd_tariff
        else "worst case: the tariff never follows the step",
        "catch_up": f"the tariff catches up with the step at the next review, from year "
        f"{review}: tariff periods of {first} years, then {every}"
        + (" (ARENE Resolução Normativa 1/2022)" if iso3 == "MOZ" else "")
        + (" (NERC 2026)" if iso3 == "NGA" else "")
        + ("" if iso3 in ("MOZ", "NGA") else f" ({ILLUSTRATIVE})")
        + "; the energy charges catch up, fixed charges and connection fees do not",
        "om": "opex alone; collection and instalment costs, which C counts as running costs, "
        "stay as they are",
        "demand": "fuel does not fall with demand (no re-dispatch), so this is conservative",
    }
    published = BENCHMARKS["stress_deltas"]
    rows = []
    for kind, label, x in cases:
        t, d, c = stressed_inputs(kind, x, tariff, demand, before_support(case), year, review)
        a = unlevered(t, d, c)
        irr = _irr_pair(a.real["project"], a.usd["project"])
        row: dict[str, Any] = {
            "stress": kind,
            "label": label,
            "change": x,
            "project_irr": irr,
            "project_irr_points": _points(irr["nominal_usd"], base_irr.get("nominal_usd")),
            "published_points": published.get(kind),
            "rule": rules.get(kind),
            "npv_wacc_usd": _r(cf.npv(a.real["project"], w)),
            "npv_change_usd": _r(cf.npv(a.real["project"], w) - float(base["npv_wacc_usd"])),
            "dscr_min": cover(a, levered(a, c, loan), loan).get("dscr_min"),
        }
        per_kwh = bool(e.get("operating_subsidy_usd_kwh"))
        if kind == "catch_up" and per_kwh:
            row["equity_irr"] = {
                "real": None,
                "nominal_usd": None,
                "reason": "not computed: the operating subsidy is paid per kWh and would rise "
                "with the catch-up",
            }
        elif e.get("status") == "computed" and e.get("equity_at_risk"):
            ce = e["_case"]
            t2, d2, c2 = stressed_inputs(kind, x, tariff, demand, ce, year, review)
            a2 = unlevered(t2, d2, c2)
            flows = levered(a2, c2, e["_loan"])
            row["equity_irr"] = _irr_pair(flows["equity_real"], flows["equity_usd"])
        else:
            row["equity_irr"] = NO_EQUITY
        rows.append(row)
    return rows


def _points(x: float | None, base: float | None) -> float | None:
    return None if x is None or base is None else _r(100.0 * (x - base), 2)


def arrival_cover(
    case: cf.Case,
    a: cf.Annual,
    flows: Mapping[str, np.ndarray],
    p: Mapping[str, Param],
    capex0: float,
    iso3: str | None = None,
) -> dict[str, Any]:
    """H: by year, while D's loan is outstanding, net book value (block 9's book value: capex and
    each replacement left at the year's end over the compensation's asset life) plus months of "net
    revenue", over the loan's balance at that year's end. "Net revenue" is read two ways: sales, our
    reading of Art. 8's *receita líquida* (revenue net of indirect taxes), the default; and EBITDA,
    the profit reading, the lower bound beside it, a loss counting as no lost profit. A constructed
    test, not a regulatory threshold."""
    months = float(p["arrival_revenue_months"].value)
    infl_l = (1.0 + case.currency.inflation_local) ** np.arange(a.years + 1, dtype=np.float64)
    rows = []
    for y in range(1, a.years + 1):
        bal = float(flows["balance_usd"][y])
        if bal <= 1e-9:
            continue
        s = cf.Support(
            arrival_year=y,
            compensation="book_value",
            compensation_asset_life=case.support.compensation_asset_life,
        )
        nbv = cf._compensation(
            s,
            case.costs,
            case.currency,
            infl_l,
            a.local["revenue"],
            a.local["capex"],
            a.local["replacement"],
        ) / float(a.fx[y])
        sales = float(a.usd["sales"][y]) * months / 12.0
        ebitda = float(a.usd["ebitda"][y]) * months / 12.0
        rows.append(
            {
                "year": y,
                "book_value_usd": _r(nbv),
                "sales_usd": _r(sales),
                "ebitda_usd": _r(ebitda),
                "debt_usd": _r(bal),
                "cover_sales": _r((nbv + sales) / bal, 4),
                "cover_ebitda": _r((nbv + max(ebitda, 0.0)) / bal, 4),
            }
        )

    def lowest(key: str) -> float | None:
        xs = [r[key] for r in rows]
        return min((float(x) for x in xs if isinstance(x, float)), default=None)

    drawn = float(flows["balance_usd"][0])
    small = drawn < float(p["small_loan_share"].value) * capex0
    return {
        "status": "computed" if rows else "no_debt",
        "years": rows,
        "min_cover_sales": lowest("cover_sales"),
        "min_cover_ebitda": lowest("cover_ebitda"),
        "reading": "sales is our reading of Art. 8 (receita líquida: revenue net of indirect "
        "taxes); EBITDA, the profit reading, is the lower bound beside it",
        "loan_basis": "D's loan, the debt the site's own cash could carry before support, as "
        "an illustration; the funded structure (E, F) may hold less or none",
        "small_loan": small,
        "small_loan_note": "D's loan is small against the build, so this cover says little "
        "about the site"
        if small and rows
        else None,
        "applies": iso3 == "MOZ",
        "scope_note": None
        if iso3 == "MOZ"
        else "Mozambique's rule (ARENE RN 2/2022 Art. 8), shown as an illustration on another "
        "country's run; the country's own grid-arrival rule is in its panel",
        "book_value_owner": "who keeps the book value of grant-paid assets at grid arrival is "
        "not sourced; the cover reads the formula as written",
        "article": ARTICLE_8,
        "rule": "(net book value + months of net revenue) / the balance of the loan the site "
        "can carry (D) at the year's end. Below 1.0 marks debt the compensation would not "
        "repay. A constructed test, not a regulatory threshold; the payer is likely the "
        "national utility",
    }


def carbon(demand: cf.Demand, p: Mapping[str, Param]) -> dict[str, Any]:
    """Optional, small: credits a year per connection at year 5, never in any figure."""
    conn = _year5(demand)
    hh = float(demand.households[min(4, demand.years - 1)]) if demand.years else 0.0
    t = float(p["carbon_t_per_household"].value) * hh
    usd = t * float(p["carbon_price_usd_t"].value)
    return {
        "t_co2_year5": _r(t, 1),
        "usd_year5": _r(usd),
        "usd_per_connection_year": _r(usd / conn if conn > 0 else None),
        "note": "optional revenue, in no figure on this page; it works only at portfolio scale",
    }


# ------------------------------------------------------------------ one column


def run_support(case: cf.Case) -> dict[str, Any]:
    """The support the run's own case carries (the community model's capital grant, a
    selected results-based payment, buy-down or grant or loan instrument), named so the reader knows
    what the investor headline sits on top of."""
    s = case.support
    items: list[dict[str, Any]] = []
    if s.capital_grant_share:
        items.append(
            {
                "support": "capital grant, share of the initial capex",
                "value": _r(s.capital_grant_share, 6),
            }
        )
    if s.capital_grant_phased:
        items.append(
            {
                "support": "capital grant, share of capex as spent",
                "value": _r(s.capital_grant_phased, 6),
            }
        )
    if s.rbf_usd:
        items.append({"support": "results-based payment, USD a connection", "value": _r(s.rbf_usd)})
    if s.buy_down_usd_kwh:
        items.append({"support": "buy-down, USD a kWh sold", "value": _r(s.buy_down_usd_kwh, 6)})
    if s.fee_subsidy_usd:
        items.append({"support": "fee subsidy, USD a household", "value": _r(s.fee_subsidy_usd)})
    for name in ("grant_receipt_by_year", "loan_book", "instrument_cash_by_year"):
        if getattr(s, name, None):
            items.append({"support": f"instrument ({name.replace('_', ' ')})", "value": None})
    return {"carried": bool(items), "items": items}


def support_row(
    split: cf.GapSplit, h: float | None, rate_real: float, fin: Mapping[str, Any]
) -> dict[str, Any]:
    """One row of B. Where the revenue does not cover the running costs (block 9's operating
    account, `gap_split`), no capital grant reaches the hurdle: the row says so and gives the yearly
    operating support needed, never a grant figure."""
    row: dict[str, Any] = {"hurdle_nominal": h, "rate_real": _r(rate_real, 6)}
    if split.operating_subsidy_usd_kwh > 0:
        return {
            **row,
            "status": "operating_not_covered",
            "reaches": False,
            "message": "No capital grant reaches this hurdle: the revenue does not cover the "
            "running costs. The site needs yearly operating support first.",
            "operating_support_usd_kwh": _r(split.operating_subsidy_usd_kwh, 6),
            "operating_support_per_connection_year_usd": _r(
                split.operating_subsidy_per_connection_year_usd
            ),
        }
    if not split.reachable or split.capital_grant_share is None:
        return {**row, "status": "not_reachable", "reaches": False, "message": cf.NOT_REACHABLE}
    return {
        **row,
        "status": split.status,
        "reaches": True,
        "grant_pv_usd": _r(split.grant_pv_usd),
        "grant_per_connection_usd": _r(split.grant_per_connection_usd),
        "capital_grant_share": _r(split.capital_grant_share, 6),
        "capital_gap_per_connection_usd": _r(split.capital_gap_per_connection_usd),
        "equity_irr": fin.get("equity_irr"),
        "debt_usd": fin.get("debt_usd"),
    }


def support_summary(rows: Sequence[Mapping[str, Any]]) -> str | None:
    """B in one sentence where the revenue does not cover the running costs: a capital grant alone
    does not make the site investable."""
    xs = [
        float(r["operating_support_usd_kwh"])
        for r in rows
        if r.get("status") == "operating_not_covered"
    ]
    if not xs:
        return None
    lo, hi = round(min(xs), 2), round(max(xs), 2)
    amount = f"USD {lo:.2f}" if lo == hi else f"USD {lo:.2f} to {hi:.2f}"
    return (
        "A capital grant alone does not make this site investable; it also needs about "
        f"{amount} per kWh of operating support every year."
    )


def devaluation_note(rows: Sequence[Mapping[str, Any]], indexation: str) -> str | None:
    """G's sentence where a devaluation raises the value in dollars: with a tariff in local currency
    it happens when the local-currency running costs exceed the revenue. A tariff indexed to the US
    dollar moves with the rate, so the sentence would name the wrong cause there and is not
    given."""
    if indexation == "usd":
        return None
    up = any(
        r["stress"] in ("devaluation", "catch_up") and (r.get("npv_change_usd") or 0.0) > 0
        for r in rows
    )
    if not up:
        return None
    return (
        "A devaluation raises this site's value in dollars: its running costs are paid in "
        "local currency and exceed its revenue, so the losses shrink in dollars, while its "
        "imported replacements keep their dollar price."
    )


def tax_note(case: cf.Case) -> str:
    f = case.finance
    return (
        f"Tax is {f.tax_rate:.0%} of EBITDA less straight-line depreciation over "
        f"{f.depreciation_years} years (historical cost, local currency) less the loan's "
        f"interest, losses carried {f.loss_carry_years} years. A grant is not taxed and leaves "
        "the depreciable base unchanged (block 9's rule). D sizes the loan on CFADS with "
        "unlevered tax, so interest's tax shield lifts the DSCR and LLCR above the sizing ratio"
    )


def terms_note(case: cf.Case, terms: Terms) -> str:
    """Where the loan terms differ from block 9's investor case, and why."""
    f = case.finance
    tr = f.tranches[0] if f.tranches else None
    share = f"{tr.share:.0%} debt share" if tr is not None else "no loan"
    grace = f"a level annuity after {tr.grace} years' grace" if tr is not None else "no loan"
    return (
        f"This loan differs from block 9's investor case on purpose: a {terms.gearing_cap:.0%} "
        f"cap (the CBN facility) against block 9's {share}; sculpted at {terms.dscr:g}x "
        f"(CrossBoundary Energy Access's worked debt-sculpting target) against block 9's "
        f"minimum cover of {minimum_cover_words(f.dscr_covenant)}; "
        f"repaid from year 1 as the cash allows against {grace}. Block 9 models one company's "
        "corporate loan; this page measures what the site's cash could carry inside a "
        "portfolio facility"
    )


def column(
    tariff: cf.Tariff,
    demand: cf.Demand,
    case: cf.Case,
    p: Mapping[str, Param],
    country: Mapping[str, Any],
    groups: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Every section at one design (the affordable tariff's, or the cost-covering one)."""
    iso3 = str(country.get("iso3") or "") or None
    infl = case.currency.inflation_usd
    hurdles = tuple(float(h) for h in p["hurdles_nominal"].value)
    terms, rate_note = terms_of(p, case, country)
    plain = before_support(case)
    sizing = unlevered(tariff, demand, plain)
    a_out = returns(sizing, plain, hurdles)
    capex0 = float(case.costs.capex[0])

    # B: The rule at each hurdle from no support, and at the WACC twice: on the case as stored, with
    # the run's own support (the investor headline, what the self-check rebuilds), and from no
    # support (what E and F fund); the two are the same on a run that carries no support of its own
    w = case.finance.wacc_real
    own = run_support(case)
    at_wacc = support_split(tariff, demand, plain, w)
    # with no support of its own the stored case is the before-support one: one split serves
    headline = support_split(tariff, demand, case, w) if own["carried"] else at_wacc
    e = financed(tariff, demand, case, at_wacc, terms, sizing)
    b_rows = []
    for h in hurdles:
        rr = real_rate(h, infl)
        split = support_split(tariff, demand, plain, rr)
        fin = financed(tariff, demand, case, split, terms, sizing)
        b_rows.append(support_row(split, h, rr, fin))
    b_out = {
        "rows": b_rows,
        "at_wacc": {
            "rate_real": _r(w, 6),
            "grant_pv_usd": _r(headline.grant_pv_usd),
            "grant_per_connection_usd": _r(headline.grant_per_connection_usd),
            "capital_grant_share": _r(headline.capital_grant_share, 6),
            "operating_support_usd_kwh": _r(headline.operating_subsidy_usd_kwh, 6),
            "reachable": headline.reachable,
            "label": "the investor headline, on the run as stored: the further capital "
            "grant and, where the running costs are not covered, the operating subsidy, in "
            "present value at the WACC"
            + (", on top of the run's own support" if own["carried"] else ""),
        },
        "before_support_at_wacc": {
            "rate_real": _r(w, 6),
            "grant_pv_usd": _r(at_wacc.grant_pv_usd),
            "grant_per_connection_usd": _r(at_wacc.grant_per_connection_usd),
            "capital_grant_share": _r(at_wacc.capital_grant_share, 6),
            "operating_support_usd_kwh": _r(at_wacc.operating_subsidy_usd_kwh, 6),
            "reachable": at_wacc.reachable,
            "label": "the whole support that brings the value to zero at the WACC, from none; "
            "the same as the headline where the run carries no support of its own",
        },
        "run_support": own,
        "connections_year5": _r(_year5(demand), 1),
        "rule": cf.GRANT_RULE.replace("lens's rate", "hurdle's real rate")
        + "; the hurdle as published (nominal USD) at its real equivalent, (1 + h) / (1 + US "
        "inflation) - 1. Where the revenue does not cover the running costs, no capital grant "
        "reaches the hurdle and the row gives the yearly operating support instead. Where the "
        "grant is all the capex, a higher hurdle discounts the later capex and replacements "
        "more, so the grant's present value can fall as the hurdle rises; the share of capex "
        "and the undiscounted grant per connection say the same at every hurdle",
    }
    b_out["summary"] = support_summary(b_rows)
    e_out = {k: v for k, v in e.items() if not k.startswith("_")}
    if e.get("status") == "computed":
        e_out["grant_timing"] = (
            "the equity IRR assumes the grant paid as the capex is spent; F "
            "shows it paid after commissioning, with the equity IRR there"
        )
        e_out["grant_basis"] = (
            "the whole support that brings the value to zero at the WACC, from none (B's "
            "before-support figure)"
            + (
                ", which takes the place of the run's own support"
                if own["carried"]
                else ", the investor headline on this run, which carries no support of its own"
            )
        )
        if e.get("equity_at_risk"):
            e_out["equity_npv_at_hurdles"] = [
                {"hurdle_nominal": h, "npv_usd": _r(cf.npv(e["_flows"]["equity_usd"], h))}
                for h in hurdles
            ]
    d_out = debt(sizing, plain, terms, rate_note)
    d_loan, d_flows = d_out.pop("_loan"), d_out.pop("_flows")
    d_out["terms_note"] = terms_note(case, terms)
    funded_debt = float(e.get("debt_usd") or 0.0) if e.get("status") == "computed" else 0.0
    structure = {
        "d": "D is what the site's own cash could carry before any support.",
        "e_f": "E and F are the funded structure with the investor grant: "
        + (
            "the grant pays the whole build, so it holds no debt and no equity."
            if e.get("status") == "computed" and not e.get("equity_at_risk") and not funded_debt
            else "the grant, then D's loan up to the capex the grant leaves, then equity."
        ),
        "g_h": "G's DSCR and H's cover read D's loan, held, as an illustration"
        + (" that the funded structure does not hold." if not funded_debt else "."),
    }
    return {
        "tariff_usd_kwh": _r(tariff.household, 5),
        "connections_year5": _r(_year5(demand), 1),
        # on their own line, never in a per-connection figure
        "irrigation_points_year5": _r(_points5(demand), 1),
        "inflation_usd": infl,
        "inflation_local": _r(case.currency.inflation_local, 6),
        "structure": structure,
        "rates": rates(case, terms, rate_note, country, d_loan),
        "tax_note": tax_note(case),
        "a_returns": a_out,
        "b_support": b_out,
        "c_operating": operating(sizing, demand, plain),
        "d_debt": d_out,
        "e_equity": e_out,
        "f_sources_uses": sources_and_uses(case, e, p, iso3, groups),
        "g_stresses": (g := stresses(tariff, demand, case, p, a_out, e, d_loan, iso3)),
        "g_note": devaluation_note(g, case.currency.indexation),
        "h_arrival_cover": arrival_cover(plain, sizing, d_flows, p, capex0, iso3),
        "carbon": carbon(demand, p),
    }


# ------------------------------------------------------- the gap between the two lenses

# How the planner's stored design differs from the investor's: block 9 builds the planner's case
# from the same design with the public operating model, each change a swap of fields here, investor
# to planner.
# - rate: the social rate for the WACC (`Finance.lens_rate`);
# - tax: no corporate tax;
# - vat_duty: the capex and replacements without VAT and duty (`model.py`, "the public
#   project pays no VAT or duty");
# - operating: the public operating model's staffing in the running costs (block 8's table);
# - collection: the public operator's metering and payment rates, which differ only where the
#   country table gives a public operator no prepaid metering. The loan's tranches differ too, but
#   move neither figure: The grant and the cost-covering tariff are the project's, before debt.
LENS_FACTORS: dict[str, str] = {
    "rate": "the cost of capital",
    "tax": "corporate tax",
    "vat_duty": "VAT and duty, which a public project does not pay",
    "operating": "the operator's staff",
    "collection": "how customers pay, the public operator's metering and payment rates",
}
# a part under this share of the gap is named in the hover only
LENS_MINOR = 0.05
# both ends must give back the stored figures: the grant to the cent (both rounded to
# cents), the tariff to its fifth place
LENS_MATCH = {"grant_per_connection_usd": 0.011, "cost_covering_usd_kwh": 1.1e-5}
LENS_RULE = (
    "Each lens's stored design at the affordable tariff through block 9's own model: the grant "
    "per connection is `gap_split`'s and the cost-covering tariff the one at which the investor's "
    "value is zero on that design (`solve_tariff`), demand held. The investor's design is moved "
    "to the planner's one factor at a time (one at a time), and over every order of the factors "
    "(the Shapley split, which sums to the gap exactly). A factor that does not differ on the run "
    "is left out, at nothing. What the factors do not explain is shown as other"
)


def lens_case(investor: cf.Case, planner: cf.Case, factors: Iterable[str]) -> cf.Case:
    """The investor's case with the named factors taken from the planner's."""
    on = set(factors)
    unknown = on - set(LENS_FACTORS)
    if unknown:
        raise ValueError(f"unknown factors: {sorted(unknown)}")
    c = investor
    f, pf = c.finance, planner.finance
    if "rate" in on:
        f = replace(f, wacc_real=pf.wacc_real, social_rate_real=pf.social_rate_real, lens=pf.lens)
    if "tax" in on:
        f = replace(f, tax_rate=pf.tax_rate)
    k, pk = c.costs, planner.costs
    if "vat_duty" in on:
        k = replace(
            k,
            capex=pk.capex,
            replacement=pk.replacement,
            capex_imported=pk.capex_imported,
            replacement_imported=pk.replacement_imported,
            replacement_life=pk.replacement_life,
        )
    if "operating" in on:
        k = replace(k, opex=pk.opex, opex_imported=pk.opex_imported)
    col = planner.collection if "collection" in on else c.collection
    return replace(c, finance=f, costs=k, collection=col)


def _same_case(a: cf.Case, b: cf.Case) -> bool:
    return all(
        _same(getattr(a, part), getattr(b, part)) for part in ("finance", "costs", "collection")
    )


def shapley(value: Callable[[frozenset[str]], float], factors: Sequence[str]) -> dict[str, float]:
    """Each factor's part of `value(none) - value(all)`, averaged over every order in which
    the factors can be switched; the parts sum to that difference exactly."""
    n = len(factors)
    out: dict[str, float] = {}
    for f in factors:
        others = [x for x in factors if x != f]
        total = 0.0
        for size in range(n):
            w = math.factorial(size) * math.factorial(n - size - 1) / math.factorial(n)
            for subset in itertools.combinations(others, size):
                s = frozenset(subset)
                total += w * (value(s) - value(s | {f}))
        out[f] = total
    return out


def _same(a: Any, b: Any) -> bool:
    """Two tariffs or demands with the same fields (arrays to rounding noise)."""
    x, y = asdict(a), asdict(b)
    if set(x) != set(y):
        return False
    for key, va in x.items():
        vb = y[key]
        if isinstance(va, np.ndarray) or isinstance(vb, np.ndarray):
            ya, yb = np.asarray(va, dtype=float), np.asarray(vb, dtype=float)
            if ya.shape != yb.shape or not np.allclose(ya, yb, rtol=1e-12, atol=1e-9):
                return False
        elif va != vb:
            return False
    return True


def _z(x: float | None, digits: int) -> float | None:
    """`rounded`, with no negative zero (a part of exactly nothing reads 0)."""
    v = _r(x, digits)
    return None if v is None else v + 0.0


def _measures(tariff: cf.Tariff, demand: cf.Demand, case: cf.Case) -> dict[str, float | None]:
    solved = cf.solve_tariff(tariff, demand, case).get("tariff_usd_kwh")
    return {
        "grant_per_connection_usd": cf.gap_split(tariff, demand, case).grant_per_connection_usd,
        "cost_covering_usd_kwh": None if solved is None else float(solved),
    }


def _details(investor: cf.Case, planner: cf.Case) -> dict[str, str]:
    """What each factor is on this run, in plain words."""
    i, p = investor, planner
    staff_i = float(np.sum(i.costs.opex))
    staff_p = float(np.sum(p.costs.opex))
    years = max(1, len(i.costs.opex))
    keep = float(p.costs.capex[0]) / float(i.costs.capex[0]) if float(i.costs.capex[0]) else None
    return {
        "rate": f"{p.finance.lens_rate:.2%} real on the planner lens against "
        f"{i.finance.lens_rate:.2%} on the investor's",
        "tax": f"{p.finance.tax_rate:.0%} against {i.finance.tax_rate:.0%}",
        "vat_duty": "the build at USD "
        f"{float(p.costs.capex[0]):,.0f} against {float(i.costs.capex[0]):,.0f}"
        + ("" if keep is None else f" ({1 - keep:.1%} less)"),
        "operating": f"running costs of USD {staff_p / years:,.0f} a year on average against "
        f"{staff_i / years:,.0f}",
        "collection": f"{p.collection.household:.0%} of household bills paid against "
        f"{i.collection.household:.0%}",
    }


def lens_gap(
    investor: tuple[cf.Tariff, cf.Demand, cf.Case],
    planner: tuple[cf.Tariff, cf.Demand, cf.Case],
    stored: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """The gap between the lenses' grant per connection and cost-covering tariff, split into the
    four factors: each factor's Shapley part with its sign, its share of the gap and its effect one
    at a time. `stored` holds each lens's stored figures (`grant_per_connection_usd`,
    `cost_covering_usd_kwh`), which the two ends must give back. Read only, as the rest of the
    route."""
    ti, di, ci = investor
    tp, dp, cp = planner
    if not (_same(ti, tp) and _same(di, dp)):
        return {
            "status": "not_comparable",
            "message": "The two lenses' designs at the affordable tariff differ in their "
            "tariff or demand, so the gap between them is not only the four factors.",
            "rule": LENS_RULE,
        }
    # a factor whose fields are the same on both designs moves nothing (its Shapley part
    # is exactly zero), so it is left out of the cases computed
    factors = tuple(f for f in LENS_FACTORS if not _same_case(lens_case(ci, cp, {f}), ci))
    memo: dict[frozenset[str], dict[str, float | None]] = {}

    def at(subset: frozenset[str]) -> dict[str, float | None]:
        if subset not in memo:
            memo[subset] = _measures(ti, di, lens_case(ci, cp, subset))
        return memo[subset]

    own = _measures(tp, dp, cp)  # the planner's own design, the end the four must reach
    out: dict[str, Any] = {}
    for name, digits in (("grant_per_connection_usd", 2), ("cost_covering_usd_kwh", 5)):
        x_i, x_p = at(frozenset())[name], own[name]
        values = [
            at(frozenset(s))[name]
            for k in range(len(factors) + 1)
            for s in itertools.combinations(factors, k)
        ]
        if x_i is None or x_p is None or any(v is None for v in values):
            out[name] = {
                "status": "unavailable",
                "investor": _r(x_i, digits),
                "planner": _r(x_p, digits),
            }
            continue

        def value(s: frozenset[str], key: str = name) -> float:
            v = at(s)[key]
            assert v is not None
            return float(v)

        parts = shapley(value, factors)
        gap = float(x_i) - float(x_p)
        other = value(frozenset(factors)) - float(x_p)
        rows = []
        for f in factors:
            share = parts[f] / gap if gap else None
            rows.append(
                {
                    "id": f,
                    "label": LENS_FACTORS[f],
                    "shapley": _z(parts[f], digits),
                    "share": _z(share, 4),
                    "one_at_a_time": _z(float(x_i) - value(frozenset({f})), digits),
                    "against": share is not None and share < 0,
                    "minor": share is None or abs(share) < LENS_MINOR,
                }
            )
        rows.sort(key=lambda r: -abs(float(r["shapley"] or 0.0)))
        tol = LENS_MATCH[name]
        mine = (stored or {}).get("investor", {}).get(name)
        theirs = (stored or {}).get("planner", {}).get(name)
        out[name] = {
            "status": "computed",
            "investor": _r(x_i, digits),
            "planner": _r(x_p, digits),
            "gap": _z(gap, digits),
            "parts": rows,
            "other": _z(other, digits),
            "other_share": _z(other / gap, 4) if gap else None,
            "explained": abs(other) <= tol,
            # the gap's sign says which lens is higher (investor less planner); `largest` lists the
            # parts behind it, largest first, and `against` those working the other way, each 5% of
            # the gap or more
            "largest": [r["id"] for r in rows if not r["minor"] and not r["against"]],
            "against": [r["id"] for r in rows if not r["minor"] and r["against"]],
            "stored": {"investor": mine, "planner": theirs},
            "ends_match": mine is not None
            and theirs is not None
            and abs(float(x_i) - float(mine)) <= tol
            and abs(float(x_p) - float(theirs)) <= tol,
        }
    details = _details(ci, cp)
    return {
        "status": "computed",
        "factors": [
            {"id": f, "label": LENS_FACTORS[f], "detail": details[f], "differs": f in factors}
            for f in LENS_FACTORS
        ],
        "minor_share": LENS_MINOR,
        "rule": LENS_RULE,
        **out,
    }


def params(assumptions: Mapping[str, Any] | None = None) -> dict[str, Param]:
    return resolve(PARAMS, assumptions, PREFIX)


NOTES = (
    "Every figure is computed from the run's stored design at that tariff, read only: "
    "nothing is re-sized or re-dispatched, and no stored figure moves",
    "Stresses rescale the stored revenue and running costs; with no re-dispatch, fuel does "
    "not fall when demand does, which makes the demand stress conservative",
    "Where the flows change sign more than once another IRR may exist: one found is given "
    "with that warning; several found are listed, no single figure, and the page leads with "
    "the value at the named rates",
    "After a grant sized to bring the value to zero at a rate, the return equals that rate "
    "and the value is zero at every site, by construction; the returns before support and "
    "the grant against programme benchmarks are what tell sites apart",
    "Debt figures are the site's share of a portfolio facility: one site (USD 100k to 500k) "
    "is below any lender's ticket",
    "Every figure per connection counts the connections without a placed irrigation case's "
    "pumps, as the headline grant does; the pumps' sales and costs stay in every cash flow, "
    "and their count is shown on its own line",
)
