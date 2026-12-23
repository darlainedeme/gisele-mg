"""Block 8, costing.

What the system costs to build and to run, line by line. Block 6's sizes, block 7's bill of
quantities and the connections of blocks 3 and 4 are priced on the unit-cost catalogue. For any line
the resolution order is a user quote, then a country row, then a regional row, then the global
default; The catalogue holds global placeholders only (tagged default), so a line resolves to the
user's quote or edit where there is one and to the placeholder otherwise. Old values would be
brought to the run year by the country's index; there is no index series yet, so escalation is the
identity and the output says so.

Capital lines by category: generation and storage, power house and site, the distribution
network, connections, soft costs as shares of the hardware, and VAT and import duty by line, with
the solar exemption removing both from PV modules, batteries and inverters where the country's flag
is on. Phasing: the initial build in year 0; connection capital (meters, drops,
installations, wiring the operator or a subsidy pays) in the year before its cohort first consumes,
following the connections of blocks 3 and 4; replacements when each component reaches its life
(block 6's battery and generator lives, the catalogue's for the rest). Operating lines by year
(s3.4): a staffing table by operating model, fuel from block 6, maintenance as shares of capex or
per running hour, insurance, land lease, transport and communication; the replacement reserve is the
annuity that, saved every month at the savings rate, funds the replacements, computed and never
typed. The placeholder lines are calibrated: the per-site staff, communication and transport scale
with the site's connections up to AMDA 2024's average site in Eastern and Southern Africa, and one
factor brings the placeholder lines other than staff to the level at which such a site costs AMDA
2024's USD 26 a connection a year. Staff are paid their catalogue rates unscaled, never below the
sector's minimum wage plus the employer's social security. The named sensitivity
opex_split_esmap_2019 puts the factor on the other lines in ESMAP 2019's proportion, fuel staying
block 6's. Headlines with AMDA's benchmarks beside them, and the spread from
triangular draws on every catalogue line, correlated within a category, with transport and
contingency drawn on their own.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from gisele.core.block6 import ageing
from gisele.core.block7.catalogue import MV_ACSR, tx_row
from gisele.core.block7.pricing import transformer_cost
from gisele.core.costs import CATALOGUE_MODES, V5_CATALOGUE_MODE, CostRow
from gisele.core.params import Param, param, resolve, values, with_defaults
from gisele.core.types import Band, Tag, Value

CODE_VERSION = "block8/37"
STAFF_OUTPUT_VERSION = "block8/29"
HELD_OUTPUT_VERSION = "block8/27"
# the biomass fuel held to the horizon
BIOMASS_HELD_OUTPUT_VERSION = "block8/26"
# the hydro tie, which a run that held a hydro scheme printed at first
TIE_OUTPUT_VERSION = "block8/25"
FUEL_OUTPUT_VERSION = "block8/23"
STORE_OUTPUT_VERSION = "block8/23"
WIND_INSTALLED_OUTPUT_VERSION = "block8/23"
BIOMASS_OUTPUT_VERSION = "block8/23"
UNSELECTED_OUTPUT_VERSION = "block8/23"
WIND_OUTPUT_VERSION = "block8/23"
SPEC = "docs/methods/09-costs.md"
CATALOGUE = "cost-catalogue"
MV_BASE_CONDUCTOR = "mv_conductor_acsr_25"  # the size the per-km MV line rows include
# the sizes a sourced MV line row's printed total covers, as block 7's pricing reads them (Uganda
# NES 2021's 33 kV package names a 100 mm2 AAAC conductor)
PACKAGE_CONDUCTORS = ("mv_conductor_acsr_25", "mv_conductor_acsr_50", "mv_conductor_acsr_100")
SCREEN_LINE_V = 400.0  # three-phase LV, line to line

GROUPS: dict[str, str] = {
    "generation_storage": "Generation and storage",
    "site": "Power house and site",
    "network": "Distribution network",
    "connections": "Connections",
    "soft": "Soft costs",
    "taxes": "VAT and import duty",
}
HARDWARE = ("generation_storage", "site", "network", "connections")
# the solar exemption covers PV modules, batteries and inverters and nothing else;
# mounting and DC cabling are not modules
SOLAR_LINES = frozenset(
    {
        "pv_module",
        "inverter_pv",
        "battery_lfp",
        "battery_leadacid",
        "battery_bms_enclosure",
        "battery_inverter",
    }
)
SOFT_SHARES = (
    "design_engineering",
    "project_development",
    "installation_labour",
    "transport_share",
    "spare_parts",
)
SOFT_FIXED = ("permitting", "community_engagement")
# Sourced development and logistics lines (block 8's `development_lines`, on by default).
T17 = (
    "SEforALL and BNEF 2020, State of the Global Mini-grids Market Report, Table 17 p.109: "
    "development costs of a typical PV, storage and diesel mini-grid (RECP), feasibility 19%, "
    "environmental impact assessment 14%, licence acquisition 10%, capital and due diligence 24%, "
    "company foundation 10%, land rights 5%, village and customer relationship 19%"
)
ESMAP22_MANAGEMENT = (
    "ESMAP 2022, Mini Grids for Half a Billion People, Figure 1.6 p.58: management + SG&A, 5.9% "
    "of total capital, 'including engineering, planning, permits, approvals, licenses, and "
    "community engagement'; land a category of its own (0.6%); 294 mini-grids"
)
F75 = (
    "SEforALL and BNEF 2020, Figure 75 p.108: logistics, transport and warehousing, 6% of capex "
    "in Southern and Eastern Africa"
)
EIA_QUOTE = (
    "SEforALL and BNEF 2020 p.110: USD 10,000 to 20,000 to hire a consultant for an "
    "environmental impact assessment in Tanzania (one developer), the cross-check: the share "
    "sits below it"
)
# the scale as built: the project development line taken as the table's feasibility, capital and
# company shares. Only the two items ESMAP 2022's management share does not hold are added:
# licences and the village relationship are inside it (permitting and community_engagement are 0
# for the same reason), land is a category of its own and the assessment is not named
DEV_REST = 19.0 + 24.0 + 10.0
DEV_LINES: dict[str, tuple[float, str]] = {
    "dev_land": (5.0, "Land rights"),
    "dev_environmental": (14.0, "Environmental impact assessment"),
}
WAREHOUSING_PCT = 2.0  # of the transported hardware: SEforALL's 6% logistics less the transport
EXTRA_SOFT = (*DEV_LINES, "warehousing")
# the shares that stand for the labour and transport an installed price already holds
LABOUR_TRANSPORT = ("installation_labour", "transport_share")
OPERATING_MODELS = ("public", "community", "private_local", "private_portfolio")
ROLES = ("staff_technician", "staff_sales", "staff_guard", "staff_manager")
# Each role's monthly rate is never below its sector's minimum wage, plus the employer's social
# security, at the run's exchange rate. Mozambique's INSS table in force from 1 April 2026 (OPEX.md,
# INSS 2026 table p. 1, ss5.1, 5.2 and 7.2): (currency, monthly wage, sector)
WAGE_FLOOR: dict[str, tuple[str, float, str]] = {
    "staff_technician": ("MZN", 10366.0, "electricity, gas and water, SMEs"),
    "staff_manager": ("MZN", 10366.0, "electricity, gas and water, SMEs"),
    "staff_sales": ("MZN", 10845.0, "non-financial services"),
    "staff_guard": ("MZN", 8690.0, "private security"),
}
# the placeholder operating lines the factor scales (`calibrated_line`); staff are not among them
CALIBRATED_LINES = (
    "om_pv",
    "om_battery",
    "om_genset",
    "om_network",
    "insurance",
    "land_lease",
    "communication",
    "transport_opex",
)
WAGE_FLOOR_EMPLOYER = 0.04  # the employer's INSS contribution on the wage
# the source as the reader sees it
WAGE_FLOOR_SOURCE = (
    "Mozambique's minimum wages by sector in force from 1 April 2026, as INSS publishes them "
    "(INSS 2026 table, p. 1, ss5.1, 5.2 and 7.2), plus the employer's 4% INSS"
)

# full-time staff by operating model: (per site, per 1,000 connections), placeholders until public
# operator data (AMDA benchmarking) replace them; the per-site part scales with the connections
# below the typical site, and the whole table is brought to AMDA 2024's level by OPEX_CALIBRATION
STAFFING: dict[str, dict[str, list[float]]] = {
    "public": {
        "staff_technician": [1.0, 1.0],
        "staff_sales": [0.5, 1.0],
        "staff_guard": [1.0, 0.0],
        "staff_manager": [0.25, 0.0],
    },
    "community": {
        "staff_technician": [1.0, 1.0],
        "staff_sales": [1.0, 2.0],
        "staff_guard": [1.0, 0.0],
        "staff_manager": [0.5, 0.0],
    },
    "private_local": {
        "staff_technician": [1.0, 1.0],
        "staff_sales": [1.0, 2.0],
        "staff_guard": [1.0, 0.0],
        "staff_manager": [0.5, 0.0],
    },
    "private_portfolio": {
        "staff_technician": [0.5, 1.0],
        "staff_sales": [0.5, 2.0],
        "staff_guard": [1.0, 0.0],
        "staff_manager": [0.1, 0.0],
    },
}

# AMDA 2024's average site in Eastern and Southern Africa: 209 connections (p. 22) and
# USD 26 a connection a year of opex, USD 120 a kW (figure 14, p. 46), so 45.3 kW
TYPICAL_CONNECTIONS = 209.0
TYPICAL_OPEX_USD_CONNECTION_YEAR = 26.0
TYPICAL_OPEX_USD_KW_YEAR = 120.0
# the factor that brings the placeholder operating lines to that level on the typical
# site; tests/core/test_block8.py rebuilds the site on the packaged catalogue and solves it
OPEX_CALIBRATION = 0.147
# Re-solved on 06's lines to AMDA 2024's target expressed in USD2025.
REVISED_OPEX_CALIBRATION = 0.168005
REVISED_TYPICAL_OPEX_USD2025 = 27.47


def mode_defaults(mode: str) -> dict[str, tuple[Any, str]]:
    """The catalogue's factor as a default, so a user's calibration still wins."""
    if mode not in CATALOGUE_MODES:
        raise ValueError(f"unknown catalogue mode {mode!r}")
    if mode == V5_CATALOGUE_MODE:
        return {}
    if mode == "revised_uncalibrated":
        return {"opex_calibration": (1.0, "06's sourced lines, uncalibrated")}
    return {
        "opex_calibration": (
            REVISED_OPEX_CALIBRATION,
            "re-solved on 06's lines to AMDA 2024, figure 14, p. 46: USD 26 a connection "
            f"a year in USD2025, {REVISED_TYPICAL_OPEX_USD2025:g}",
        )
    }


# ESMAP's split of mini-grid opex across 18 systems, as AMDA 2024 cites it (s5.2, p. 45):
# staff 76%, fuel 4.3%, other operation and maintenance (transport, community
# engagement) 20%
ESMAP_2019 = (
    "ESMAP (2019), Mini Grids for Half a Billion People: Market Outlook and Handbook for "
    "Decision Makers, as cited in AMDA and Odyssey (2024), Benchmarking Africa's Minigrids "
    "Report 2024, section 5.2, p. 45 (note 36)"
)
ESMAP_2019_SPLIT = {"staff": 0.76, "fuel": 0.043, "other": 0.20}
# the named sensitivity's factors: the typical site at the same AMDA 2024 total, fuel
# block 6's, the staff and the other placeholder lines in ESMAP's 76 to 20 of the rest;
# tests/core/test_block8.py solves them as it solves OPEX_CALIBRATION
OPEX_STAFF_ESMAP_2019 = 0.2067
OPEX_OTHER_ESMAP_2019 = 0.0699
OPEX_SPLITS = ("single", "esmap_2019")
# named sensitivities: edits a run can take as a set, with their basis
SENSITIVITIES: dict[str, dict[str, Any]] = {
    "house_mounted_meter_no_box": {
        "label": "House-mounted prepaid meter without an added outside box",
        "edits": {"block8.outside_meter_box": False},
        "basis": "the previous connection assembly; prepaid meter costs and replacements stay "
        "as before",
        "sources": ["ARENE consumer rule Art 17(5)"],
    },
    "protection_screen_only": {
        "label": "Informational protection screen without a remedy allowance",
        "edits": {"block8.failed_screen_rcd": False},
        "basis": "record the screen without an added RCD or relay cost, warning or note; the "
        "design stands under either choice",
        "sources": ["docs/methods/09-costs.md"],
    },
    "opex_split_esmap_2019": {
        "label": "Operating costs split as ESMAP 2019",
        "edits": {"block8.opex_split": "esmap_2019"},
        "basis": "the other placeholder lines at ESMAP 2019's share of the AMDA 2024 total "
        f"on the typical site: times {OPEX_OTHER_ESMAP_2019:g} against {OPEX_CALIBRATION:g}; "
        "staff are paid their rates unscaled either way; fuel is block 6's either "
        "way (ESMAP's 4.3% is its sample's, the typical site's generator burns 38.5% of the "
        "total)",
        "sources": [ESMAP_2019],
    },
}

PARAMS: dict[str, Param] = {
    "outside_meter_box": param(
        True,
        "on/off",
        "ARENE consumer rule Art 17(5): an outside prepaid meter box reachable from the public "
        "road, USD 30 per meter (15 to 60), a documented choice, placeholder recorded "
        "2026-10-20; off keeps the house-mounted meter without an added box; a shared pole "
        "cabinet remains a later option",
    ),
    "failed_screen_rcd": param(
        True,
        "on/off",
        "one RCD or relay per feeder that fails the islanded protection screen, USD 150 (50 to "
        "500), a documented choice, placeholder recorded 2026-10-20; warns and never blocks "
        "a design; off records the screen without remedy costs; omitting loop impedance can "
        "miss a failure but never invents one",
    ),
    "inverter_fault_multiple": param(
        1.2,
        "x rated current",
        "placeholder battery inverter short-circuit contribution; loop impedance is omitted, "
        "which can miss a failure but never invents one",
    ),
    "breaker_trip_multiple": param(
        10.0,
        "x rating",
        "placeholder top of the C curve's instantaneous band, IEC 60898-1: the current that "
        "trips a feeder breaker for sure",
    ),
    "operating_model": param(
        "private_local",
        None,
        "block 9's preset (public, community, private_local, private_portfolio); block 8's "
        "first pass uses a private developer based in the community until the country table "
        "names a default model, placeholder",
    ),
    "staffing": param(
        STAFFING,
        "FTE per site, FTE per 1,000 connections",
        "staffing table by operating model, placeholders until sourced from public operator "
        "data (AMDA benchmarking); the per-site part scales with the connections "
        "below typical_connections; the roles are paid their catalogue rates, never below the "
        "sector's minimum wage plus the employer's INSS, and opex_calibration does not "
        "scale them; a table the user edits is taken as it is",
    ),
    "typical_connections": param(
        TYPICAL_CONNECTIONS,
        "connections",
        "AMDA 2024's average site in Eastern and Southern Africa (Benchmarking Africa's Minigrids "
        "Report 2024, p. 22): below it the per-site staff, communication and transport scale with "
        "the site's connections, at and above it they are whole (staffing scaled to site size); 0 "
        "turns the scaling off",
    ),
    "opex_calibration": param(
        OPEX_CALIBRATION,
        "factor",
        "every placeholder operating line but staff (maintenance, insurance, land, "
        "communication, transport) times this, the factor solved so a typical private site in "
        "Eastern and Southern Africa costs USD 26 a connection a year to run (AMDA 2024, "
        "figure 14, p. 46): 209 connections (p. 22) and 45.3 kW (USD 26 over USD 120 a kW a "
        "year, figure 14), with the reference site's design per kW and per connection, priced "
        "on the catalogue; AMDA gives the total only, so the split between lines stays the "
        "placeholders'; staff (paid their rates, never below the sector's minimum "
        "wage), fuel (block 6) and collection fees (block 9) are not scaled, nor a line the "
        "user quoted or edited",
    ),
    "opex_split": param(
        "single",
        None,
        "how the calibration falls on the operating lines: 'single', opex_calibration on "
        "every placeholder line but staff (the default), or 'esmap_2019', the named "
        "sensitivity opex_split_esmap_2019: the other lines times "
        f"{OPEX_OTHER_ESMAP_2019:g} at the default calibration, ESMAP 2019's share of the rest "
        f"({ESMAP_2019}); staff are unscaled either way, and fuel is block 6's",
    ),
    "pole_material": param("wood", None, "9 m poles, wood or concrete, placeholder"),
    "powerhouse_m2_small": param(15.0, "m2", "power house up to 50 kWp of PV, placeholder"),
    "powerhouse_m2_medium": param(30.0, "m2", "power house up to 250 kWp of PV, placeholder"),
    "powerhouse_m2_large": param(60.0, "m2", "power house above 250 kWp of PV, placeholder"),
    "fence_margin_m": param(
        5.0, "m", "clearance inside the fence around the PV field and power house, placeholder"
    ),
    "savings_rate_real": param(
        0.03,
        "per year, real",
        "what the replacement reserve earns, placeholder until the country table carries a "
        "savings rate",
    ),
    "development_lines": param(
        True,
        None,
        "Land rights and the "
        "environmental assessment at SEforALL's Table 17 shares on top of the project "
        "development line, and warehousing at 2% of the transported hardware. Licences and the "
        "village relationship are not added: they are inside ESMAP 2022's management share, "
        "which the design and development lines carry. No customer system: house wiring is "
        "already charged in block 3 or block 8. On by default; off, block 8 as before.",
        sources=(T17, ESMAP22_MANAGEMENT, F75, EIA_QUOTE),
    ),
    "planner_tax_exempt": param(
        True,
        None,
        "The planner view is an economic analysis, so its capital carries no import duty and "
        "no VAT: block 8's tax_exempt is on for it by default, and the investor view keeps "
        "both. On by default; off, both views pay them.",
    ),
    "tax_exempt": param(
        False,
        None,
        "the public project switch: no VAT or duty on any line (block 9's public model turns "
        "it on)",
    ),
    # an edit, never a default: unset, every line is as the catalogue says
    "local_content_share": param(
        None,
        "share",
        "the user's local-content slider: this share of each imported hardware line is bought "
        "locally, paying VAT and no duty; unset, every line is as the catalogue's flag says "
        "",
        Tag.USER,
    ),
    "replacement_duty_hardware_only": param(
        True,
        None,
        ""
        "The first build charges import duty on an imported line's hardware and VAT on "
        "everything. Off, a replacement is charged duty on its hardware and its installation "
        "labour. On, on its hardware only, as the first build. Reported only when on",
        Tag.DEFAULT,
    ),
    "draws": param(200, "draws", "triangular draws for the spread"),
    "spread_user_edit": param(
        0.2, "share", "spread of a line the user edited as a what-if, placeholder"
    ),
    "spread_quote": param(0.05, "share", "spread of a line the user entered as a quote"),
}

# benchmarks printed beside the headlines
AMDA_2024 = "AMDA and Odyssey (2024), Benchmarking Africa's Minigrids Report 2024"


class Benchmark(BaseModel):
    headline: str
    name: str
    value: float | None = None
    low: float | None = None
    high: float | None = None
    unit: str
    source: str
    note: str | None = None


BENCHMARKS: tuple[Benchmark, ...] = (
    Benchmark(
        headline="cost_per_connection",
        name="AMDA 2024, capex per connection, Eastern and Southern Africa",
        value=1948.0,
        unit="USD/connection",
        source=f"{AMDA_2024}, figure 12, p. 45",
        note="from the figure's labels; the text on p. 44 says 46% above Western and Central, "
        "the labels give 86%, to check against the figure",
    ),
    Benchmark(
        headline="cost_per_connection",
        name="AMDA 2024, capex per connection, Western and Central Africa",
        value=1046.0,
        unit="USD/connection",
        source=f"{AMDA_2024}, figure 12, p. 45",
    ),
    Benchmark(
        headline="cost_per_connection",
        name="AMDA 2022, capex per connection",
        value=930.0,
        unit="USD/connection",
        source="AMDA Benchmarking Africa's Minigrids 2022, not re-read",
    ),
    Benchmark(
        headline="capex_per_kwp",
        name="AMDA 2024, capex per kWp, four-year rolling average",
        value=6807.0,
        unit="USD/kWp",
        source=f"{AMDA_2024}, p. 44",
        note="Eastern and Southern about USD 5,775, Western and Central USD 7,209 (p. 44)",
    ),
    Benchmark(
        headline="opex_per_customer_month",
        name="AMDA 2024, opex per connection",
        low=16.0 / 12.0,
        high=26.0 / 12.0,
        unit="USD/connection/month",
        source=f"{AMDA_2024}, p. 46",
        note="USD 16 (Western and Central) to 26 (Eastern and Southern) per connection a year",
    ),
    Benchmark(
        headline="opex_per_customer_month",
        name="ESMAP 2019, opex per connection",
        low=8.0 / 12.0,
        value=80.0 / 12.0,
        high=263.0 / 12.0,
        unit="USD/connection/month",
        source=f"ESMAP (2019) as cited in {AMDA_2024}, p. 45",
        note="USD 8 to 263 per connection a year, mean 80",
    ),
)


# ------------------------------------------------------------------ inputs


@dataclass(frozen=True)
class HydroBillLine:
    """One line of the hydro bill as block 6's run holds it: an installed price
    (`installed_usd`, its labour `labour_usd` in it), its O&M a year and its life."""

    item: str
    label: str
    quantity: float
    unit: str
    installed_usd: float
    labour_usd: float
    om_usd_year: float
    life_years: float
    markup_eligible: bool = True


@dataclass
class Quantities:
    """What the other blocks built, in the units block 8 prices."""

    pv_kwp: float = 0.0
    pv_inverter_kw: float = 0.0
    battery_kwh: float = 0.0
    battery_inverter_kw: float = 0.0
    battery_chemistry: str = "lfp"
    genset_new_kw: float = 0.0
    genset_existing_kw: float = 0.0
    existing_genset_remaining_years: float | None = None
    genset_equipment_usd: float | None = None
    genset_equipment_source: str | None = None
    cable_m: dict[str, float] = field(default_factory=dict)  # catalogue row id -> m
    cable_unpriced_m: dict[str, float] = field(default_factory=dict)  # conductor -> m
    poles: int = 0
    stays: int = 0
    earthing_sets: int = 0
    switches: int = 0
    breakers: int = 0
    feeder_breakers_a: dict[str, float] = field(default_factory=dict)
    trench_m: float = 0.0
    lv_m: float = 0.0  # cable per circuit, all types (the report's LV metres)
    drops: int = 0
    drop_m: float = 0.0
    meters_1ph: int = 0
    meters_3ph: int = 0
    meters_anchor: int = 0
    households: int = 0  # households in the connected set the network is sized for
    productive: int = 0  # productive users with their own installation
    pv_field_m2: float = 0.0
    # the power-house plot's edge to the nearest mapped road, None when it is not priced, and why:
    # no mapped road within block 2's 5 km search, a plot closer than block 5's access_track_min_m,
    # a power house not on block 5's plot, or the 300 m road rule's sensitivity
    access_road_m: float | None = None
    access_note: str | None = None
    # the MV option (block 7's MV+LV design)
    mv_line_row: str | None = None  # the system's per-km line row
    mv_km: float = 0.0  # MV circuit km
    mv_conductor_km: dict[str, float] = field(default_factory=dict)  # larger sizes, wire-km / 3
    transformers: int = 0  # priced per kVA plus a fixed cost each
    transformer_kva: float = 0.0
    transformer_units: dict[str, float] = field(default_factory=dict)  # row id -> units each
    step_up_kva: float = 0.0
    mv_reclosers: int = 0
    # What starts the motors block 7 flags, unit by unit (line, item, units, usd_each, year, tag,
    # note); empty with block7.motor_start_fixes off
    motor_equipment: tuple[Mapping[str, Any], ...] = ()
    # Block 6's default case's wind, kW of nameplate on the catalogue's wind_small row, with block
    # 6's D O&M share and life (`block6.wind_om_share`, `block6.wind_life_years`); 0 with the wind
    # switch off or no wind sized
    wind_kw: float = 0.0
    wind_om_share: float = 0.0
    wind_life_years: float = 20.0
    # Block 6's whole machines at the installed class price a kW, the class and the count; 0 keeps
    # the catalogue's wind_small row (the legacy equipment price)
    wind_usd_kw: float = 0.0
    wind_class: str | None = None
    wind_units: int = 0
    # Block 6's biomass gensets, kW of nameplate on the package rows, priced from block 6's D
    # parameters (not catalogue rows yet), with their D O&M share and life, and the fuel's
    # collection a year (block 6's consumed-only ledger); 0 with the biomass switch off or none
    # sized
    gasifier_kw: float = 0.0
    gasifier_usd_kw: float = 0.0
    gasifier_om_share: float = 0.0
    gasifier_life_years: float = 10.0
    biogas_kw: float = 0.0
    biogas_usd_kw: float = 0.0
    biogas_om_share: float = 0.0
    biogas_life_years: float = 15.0
    biomass_fuel_usd_year: float = 0.0
    # which of block 6's two procurement cases `biomass_fuel_usd_year` is, so its line says what it
    # charges: "consumed" or "committed"
    biomass_procurement: str = "consumed"
    # The consumed fuel each year 1..H as block 6 scales it with the load, as the diesel's litres;
    # empty keeps the flat year
    biomass_fuel_usd_by_year: tuple[float, ...] = ()
    # The seasonal store block 6's chosen gasifier buys, its gross m2 and the rate a m2 before
    # installation labour and tax (D); 0 with none bought
    biomass_store_m2: float = 0.0
    biomass_store_usd_m2: float = 0.0
    hydro_bill: tuple[HydroBillLine, ...] = ()
    hydro_tie: Mapping[str, Any] | None = None
    hydro_label: str | None = None


# The consumed case's fuel follows each year's load, as the diesel does
FUEL_FOLLOWS_LOAD = (
    "; each year's at that year's load, as the diesel's litres, at most each genset's whole year"
)


def fuel_series(by_year: tuple[float, ...], horizon: int) -> np.ndarray:
    """Years 1..`horizon` of a by-year fuel series, its last year held after it ends."""
    vals = [float(v) for v in by_year[:horizon]]
    vals += [vals[-1] if vals else 0.0] * (horizon - len(vals))
    return np.asarray(vals, dtype=np.float64)


def recorded_years(by_year: Mapping[str, Any] | None, horizon: int) -> tuple[float, ...]:
    """The years of a by-year series block 6 recorded, year 1 on, up to the horizon and stopping at
    the first year it did not record, which `fuel_series` holds at the last of them: a year block 6
    did not record is never charged at zero."""
    out: list[float] = []
    for y in range(1, horizon + 1):
        value = (by_year or {}).get(str(y))
        if value is None:
            break
        out.append(float(value))
    return tuple(out)


# what block 8's biomass fuel line charges, on each of block 6's procurement cases
BIOMASS_FUEL_BASIS = {
    "consumed": "block 6's consumed-only fuel ledger: the tonnes the design year's dispatch "
    "burns times the collection price a tonne, every year (the preview's convention); its "
    "price and the committed case are on Supply",
    "committed": "block 6's committed fuel case (D): each built genset's whole year of "
    "collectable fuel times the collection price a tonne, every year, whatever the dispatch "
    "burns; the sizes were chosen on the consumed ledger, which is on Supply",
}


@dataclass(frozen=True)
class LineTax:
    """A catalogue line's own tax row, read by its HS code from the country's rows: a rate left None
    is the country's flat one; an exempt row pays neither."""

    hs_code: str
    duty: float | None
    vat: float | None
    exempt: bool
    basis: str


@dataclass
class Taxes:
    vat: Value
    duty: Value
    solar_exemption: Value
    # the lines whose HS code has a row for the country (empty: every line at the flat rates)
    by_line: Mapping[str, LineTax] = field(default_factory=dict)


@dataclass
class CostInputs:
    site_id: str
    catalogue: Mapping[str, CostRow]
    quantities: Quantities
    connections_by_year: Sequence[float]  # years 1..H: households + productive + public
    design_year: int
    wiring_operator_usd: float  # per household connection, block 3's offer
    wiring_subsidy_usd: float
    wiring_note: str
    fuel_litres_by_year: Sequence[float]  # years 1..H
    diesel_usd_l: Value
    genset_hours_per_year: float  # the design year's, block 6
    battery_life_years: float  # block 6's, calendar or cycles whichever first
    genset_life_years: float
    kwh_sold_by_year: Sequence[float]  # years 1..H
    discount_rate: Value
    taxes: Taxes
    currency: str | None = None
    fx_per_usd: float | None = None
    fx_basis: str | None = None
    assumptions: Mapping[str, Any] | None = None
    seed: int = 20260924
    project_years: int = 20
    notes: list[str] = field(default_factory=list)
    asset_ageing: Mapping[str, Any] | None = None
    ageing_ledger: Mapping[str, Any] | None = None
    network_missing: str | None = None  # why block 7 gave no network to cost
    # defaults the run hands block 8 (block 9's operating model under the lens): name -> (value,
    # basis), tagged default; a user's edit still overrides them
    defaults: Mapping[str, tuple[Any, str]] = field(default_factory=dict)
    # the meters in `connections_by_year` the per-connection comparisons leave out: a placed
    # irrigation case's pumps, which stay in every cost
    uncounted: float = 0.0
    # The houses connected each year, which the service drops follow where the population grows in
    # the houses there are; None, the drops follow the connections
    buildings_by_year: Sequence[float] | None = None
    second_step: Mapping[str, Any] | None = None


# ------------------------------------------------------------------ outputs


class CostLine(BaseModel):
    line: str
    group: str
    item: str
    quantity: float
    unit: str
    unit_cost: Value  # what won the resolution: tag, source and note
    amount_usd: Value  # central, with the P10 to P90 band of the draws
    amount_local: float | None = None
    phasing: dict[int, float] = Field(default_factory=dict)  # year -> share of the amount
    bought: str = "n/a"
    # "user" when the line's flag was flipped (`catalogue.<id>.bought`); else left out
    bought_tag: str | None = Field(default=None, exclude_if=lambda v: v is None)
    solar: bool = False


class OpexLine(BaseModel):
    line: str
    item: str
    basis: str
    unit_cost: Value
    by_year: list[float]  # years 1..H, USD


class ReplacementRow(BaseModel):
    component: str
    line: str
    year: int
    amount_usd: float
    reason: str
    # the replaced asset's life, years: block 9 depreciates the vintage over it when the grid
    # arrives
    life_years: float | None = None


class ProtectionScreen(BaseModel):
    status: Literal["pass", "fail", "not_assessed"]
    inverter_kw: float
    breakers_a: dict[str, float]
    feeders: int
    failed: list[str] = Field(default_factory=list)
    fault_a: float | None = None
    trips_up_to_a: float | None = None
    message: str


def protection_screen(
    inverter_kw: float,
    breakers_a: Mapping[str, float],
    fault_multiple: float = 1.2,
    trip_multiple: float = 10.0,
) -> ProtectionScreen:
    """The warning screen, separate from whether its remedy is costed."""
    screen = ProtectionScreen(
        status="not_assessed",
        inverter_kw=inverter_kw,
        breakers_a=dict(breakers_a),
        feeders=len(breakers_a),
        message="islanded protection screen not assessed: needs a battery inverter and "
        "feeder breaker ratings; the design stands",
    )
    if inverter_kw <= 0 or not breakers_a:
        return screen
    screen.fault_a = inverter_kw * 1000.0 / (math.sqrt(3) * SCREEN_LINE_V) * fault_multiple
    screen.trips_up_to_a = screen.fault_a / trip_multiple
    screen.failed = [
        k for k, rating in breakers_a.items() if screen.fault_a < trip_multiple * rating
    ]
    screen.status = "fail" if screen.failed else "pass"
    screen.message = (
        f"islanded protection screen {screen.status}: {len(screen.failed)} of "
        f"{screen.feeders} feeders fail; inverter fault current {screen.fault_a:.1f} A "
        f"trips breakers up to {screen.trips_up_to_a:.1f} A for sure; loop impedance is "
        "omitted, so the screen can miss a failure but never invents one; the design stands"
    )
    return screen


class CostResult(BaseModel):
    site_id: str
    status: str  # computed, no_connections
    message: str | None = None
    currency: dict[str, Any] = Field(default_factory=dict)
    operating_model: Value | None = None
    taxes: dict[str, Value] = Field(default_factory=dict)
    # the lines taxed by their own HS row; left out of the output when none is
    line_taxes: list[dict[str, Any]] = Field(default_factory=list, exclude_if=lambda v: not v)
    capex: dict[str, Any] = Field(default_factory=dict)
    capex_lines: list[CostLine] = Field(default_factory=list)
    opex_lines: list[OpexLine] = Field(default_factory=list)
    opex_by_year: list[float] = Field(default_factory=list)
    replacements: list[ReplacementRow] = Field(default_factory=list)
    reserve: dict[str, Value] = Field(default_factory=dict)
    headlines: dict[str, Value] = Field(default_factory=dict)
    shares: dict[str, Value] = Field(default_factory=dict)
    benchmarks: list[Benchmark] = Field(default_factory=list)
    opex_split: dict[str, Any] = Field(default_factory=dict)
    streams: dict[str, list[float]] = Field(default_factory=dict)
    catalogue: list[dict[str, Any]] = Field(default_factory=list)
    escalation: str = (
        "identity: the catalogue's values are used as they are, no index series is mirrored yet"
    )
    warnings: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    parameters: dict[str, Value] = Field(default_factory=dict)
    protection_screen: ProtectionScreen | None = None
    code_version: str = CODE_VERSION


# ------------------------------------------------------------------ pricing


@dataclass(frozen=True)
class _Line:
    """A catalogue row times a quantity (or a share of another line's amount)."""

    line: str
    group: str
    quantity: float
    unit: str
    scale: float = 1.0  # quantity into the row's unit (kWp -> Wp)
    share_of: str | None = None  # a "% of" row: its share of that line's amount
    phased: bool = False  # connection capital, spent with the cohorts
    by_house: bool = False  # one to a house: phased with the houses, not the meters
    fixed: float | None = None  # a price that is not a catalogue row (block 3's wiring)
    item: str | None = None
    note: str | None = None
    tag: Tag | None = None
    source: str | None = None
    # an installed price (labour and transport in it): no installation or transport share on it, and
    # duty on its hardware part only
    installed: bool = False
    # an installed fixed-price total, a whole line's printed price: no design, development, spares
    # or contingency share on it either
    total: bool = False
    # a price outside the project's hardware (house wiring): no soft share or contingency
    outside_soft: bool = False
    # a line that is not a catalogue row but is bought imported (the hydro turbine set
    # and board, D); a catalogue row's own `bought` flag always decides its line
    imported: bool = False
    # the dutiable hardware part of an installed price, where its bill says it; None reads the
    # labour and transport shares
    hardware_share: float | None = None
    # an installed price that leaves freight out: no installation share, but the transport share
    # still applies
    freight_out: bool = False


def _tri(u: np.ndarray, a: float, c: float, b: float) -> np.ndarray:
    """Triangular quantiles: low a, mode c, high b."""
    if b <= a:
        return np.full_like(u, c)
    fc = (c - a) / (b - a)
    lo = a + np.sqrt(u * (b - a) * (c - a))
    hi = b - np.sqrt((1.0 - u) * (b - a) * (b - c))
    out: np.ndarray = np.where(u < fc, lo, hi)
    return out


def _bounds(row: CostRow, p: Mapping[str, Any]) -> tuple[float, float, float]:
    """The row's low, central and high: the catalogue's, or a spread around the user's."""
    c = row.central
    if row.tag == Tag.MEASURED:
        s = float(p["spread_quote"])
        return c * (1 - s), c, c * (1 + s)
    if row.tag == Tag.USER:
        s = float(p["spread_user_edit"])
        return c * (1 - s), c, c * (1 + s)
    return min(row.low, c), c, max(row.high, c)


def _draw_values(
    cat: Mapping[str, CostRow], ids: set[str], p: Mapping[str, Any], seed: int
) -> dict[str, np.ndarray]:
    """Unit values per draw: one uniform per category, transport and contingency apart."""
    n = int(p["draws"])
    rng = np.random.default_rng([seed, 8])
    cats = sorted({cat[i].category for i in ids} | {"transport", "contingency"})
    u = {c: rng.random(n) for c in cats}
    out = {}
    for i in sorted(ids):
        row = cat[i]
        key = (
            "transport"
            if i == "transport_share"
            else "contingency"
            if i == "contingency"
            else row.category
        )
        a, c, b = _bounds(row, p)
        out[i] = _tri(u[key], a, c, b)
    return out


def _phasing(connections: Sequence[float], design_year: int) -> dict[int, float]:
    """Share of the connection capital spent each year: the cohort connecting in year y
    is installed in year y - 1, and the set the network serves is the design year's."""
    c = np.asarray(connections, dtype=np.float64)
    if not len(c):
        return {0: 1.0}
    ref = float(c[min(max(design_year, 1), len(c)) - 1]) or float(c.max(initial=0.0))
    if ref <= 0:
        return {0: 1.0}
    frac = np.minimum(np.maximum.accumulate(c / ref), 1.0)
    steps = np.diff(np.concatenate([[0.0], frac]))
    out = {y: round(float(s), 12) for y, s in enumerate(steps) if s > 1e-12}
    rest = 1.0 - sum(out.values())
    if rest > 1e-9:  # never reached the design year's set (a shrinking site): year 0
        out[0] = out.get(0, 0.0) + rest
    return out


# block 8's lines of a plant bought in two steps, by the size each follows
STEP_LINES: dict[str, tuple[str, ...]] = {
    "pv_kwp": ("pv_module", "pv_mounting", "pv_dc_bos"),
    "pv_inverter_kw": ("inverter_pv",),
    "battery_kwh_usable": ("battery_lfp", "battery_leadacid", "battery_bms_enclosure"),
    "battery_inverter_kw": ("battery_inverter",),
}


def _stages(step: Mapping[str, Any] | None) -> dict[str, dict[int, float]]:
    """Each line's share of its capital by year, where the plant is bought in two steps, or in
    MicroGridsPy's expansion steps."""
    if not step or not step.get("applied"):
        return {}
    if step.get("by_year"):
        return {
            name: shares
            for size, names in STEP_LINES.items()
            for name in names
            if set(shares := {int(y): float(f) for y, f in step["by_year"][size].items()}) != {0}
        }
    year, shares = int(step["year"]), step["first_share"]
    out: dict[str, dict[int, float]] = {}
    for size, names in STEP_LINES.items():
        f = min(max(float(shares[size]), 0.0), 1.0)
        for name in names:
            if f < 1.0 - 1e-9:
                out[name] = {0: f, year: 1.0 - f} if f > 1e-9 else {year: 1.0}
    return out


def _plot(q: Quantities, p: Mapping[str, Any]) -> tuple[float, float]:
    """The power house's floor area by PV size class and the side of the fenced square
    around it and the PV field (m)."""
    if q.pv_kwp <= 50:
        ph = float(p["powerhouse_m2_small"])
    elif q.pv_kwp <= 250:
        ph = float(p["powerhouse_m2_medium"])
    else:
        ph = float(p["powerhouse_m2_large"])
    side = math.sqrt(max(q.pv_field_m2, 0.0) + ph) + 2 * float(p["fence_margin_m"])
    return ph, side


def access_km(q: Quantities) -> float:
    """The access track's length, km: the plot's distance to the nearest mapped road as block 5
    measured it, nothing when it is not priced."""
    return 0.0 if q.access_road_m is None else float(q.access_road_m) / 1000.0


def _lines(inp: CostInputs, p: Mapping[str, Any]) -> list[_Line]:
    q = inp.quantities
    cat = inp.catalogue
    chem = "battery_leadacid" if q.battery_chemistry == "leadacid" else "battery_lfp"
    pole = "pole_concrete_9m" if str(p["pole_material"]) == "concrete" else "pole_wood_9m"
    ph, fenced_side = _plot(q, p)
    gen = "generation_storage"
    generator = _Line("genset", gen, q.genset_new_kw, "kW")
    if q.genset_equipment_usd is not None and q.genset_new_kw > 0:
        generator = _Line(
            "genset",
            gen,
            q.genset_new_kw,
            "kW",
            fixed=q.genset_equipment_usd / q.genset_new_kw,
            item="Generator whole units",
            note=q.genset_equipment_source
            or "provisional installed cost estimates for commercial unit sizes",
            tag=Tag.DEFAULT,
            source="block6",
        )
    out = [
        _Line("pv_module", gen, q.pv_kwp, "kWp", scale=1000.0),
        _Line("pv_mounting", gen, q.pv_kwp, "kWp", scale=1000.0),
        _Line("pv_dc_bos", gen, q.pv_kwp, "kWp", scale=1000.0),
        _Line("inverter_pv", gen, q.pv_inverter_kw, "kW"),
        _Line(chem, gen, q.battery_kwh, "kWh usable"),
        _Line("battery_bms_enclosure", gen, 1.0, "share", share_of=chem),
        _Line("battery_inverter", gen, q.battery_inverter_kw, "kW"),
        # Only with wind sized, so a run without keeps the default's lines; the kW as sized,
        # continuous (the preview's fractional-class screen, or MicroGridsPy's fractional mix,
        # 10.11), never a rounded procurement allowance
        *(
            [
                _Line(
                    "wind_turbines",
                    gen,
                    q.wind_kw,
                    "kW",
                    fixed=q.wind_usd_kw,
                    item=f"Wind turbines, {q.wind_units} x {q.wind_class} machines, installed "
                    "(by machine class)",
                    note=WIND_PRICE_NOTE,
                    tag=Tag.DEFAULT,
                    source="block6",
                    installed=True,
                    freight_out=True,
                    imported=True,
                    hardware_share=1.0 / (1.0 + cat["installation_labour"].central / 100.0),
                )
            ]
            if q.wind_kw > 0 and q.wind_usd_kw > 0
            else [
                _Line(
                    "wind_small",
                    gen,
                    q.wind_kw,
                    "kW",
                    item="Small wind turbine, the kW sized (continuous, not whole turbines)",
                )
            ]
            if q.wind_kw > 0
            else []
        ),
        # Only with biomass sized, so a run without keeps the default's lines
        *_biomass_lines(q, gen),
        *_hydro_lines(q, cat),
        generator,
        _Line(
            "genset_existing",
            gen,
            q.genset_existing_kw,
            "kW",
            fixed=0.0,
            item="Existing generator (brownfield)",
            note="at zero capex and its remaining life; its fuel and maintenance are carried",
            tag=Tag.DEFAULT,
            source="block6",
        ),
        _Line("monitoring", gen, 1.0, "site"),
        _Line("earthing_protection", gen, 1.0, "site"),
        _Line("powerhouse", "site", ph, "m2"),
        _Line("fencing", "site", 4 * fenced_side, "m"),
        _Line("civil_works", "site", 1.0, "site"),
        # the track from the nearest mapped road to the plot: an installed total (design and
        # supervision in its price), so no transport, installation or soft share on it; inland
        # delivery stays in the transport share, so it is not counted twice
        _Line(
            "access_track",
            "site",
            access_km(q),
            "km",
            installed=True,
            total=True,
            note=q.access_note,
        ),
    ]
    for rid, m in sorted(q.cable_m.items()):
        out.append(_Line(rid, "network", m, "m"))
    if q.mv_km > 0 and q.mv_line_row:
        # the per-km row includes poles, insulators, labour and ACSR 25 (block 7's pricing); priced
        # from 06's sourced triples it is a printed total for a whole line, so it takes the
        # four-share skip as well (06's Required 3)
        line_row = cat.get(q.mv_line_row)
        total = line_row is not None and line_row.status == "sourced"
        out.append(_Line(q.mv_line_row, "network", q.mv_km, "km", installed=True, total=total))
        base = cat.get(MV_BASE_CONDUCTOR)
        for rid, km in sorted(q.mv_conductor_km.items()):
            row = cat.get(rid)
            name = row.item if row else rid
            if total and rid in PACKAGE_CONDUCTORS:
                # the package's printed total names a 100 mm2 AAAC conductor
                extra = 0.0
                item = f"{name}, included in the package rate"
                note = (
                    "the sourced MV line row is a printed total that covers ACSR 25 to 100: no "
                    "step over ACSR 25 and no downgrade credit"
                )
            elif total:
                extra = 0.0
                item = f"{name}, engineering required"
                note = (
                    "above the package's 100 mm2 only a matched incremental package price may be "
                    "added, and none is in the catalogue"
                )
            else:
                extra = max(row.central - base.central, 0.0) if row and base else 0.0
                item = f"{name}, over ACSR 25"
                note = (
                    "the conductor's difference over ACSR 25 at the catalogue's central "
                    "values; the per-km MV line row includes ACSR 25"
                )
            out.append(
                _Line(
                    rid,
                    "network",
                    km,
                    "km",
                    fixed=extra,
                    item=item,
                    note=note,
                    tag=Tag.DEFAULT,
                    source=CATALOGUE,
                )
            )
        out += [
            _Line("transformer", "network", q.transformer_kva, "kVA"),
            _Line("transformer_fixed", "network", q.transformers, "transformers"),
            *(  # the catalogue prices the small pole transformers installed
                _Line(rid, "network", k, "transformers", installed=True)
                for rid, k in sorted(q.transformer_units.items())
            ),
            _Line("step_up_transformer", "network", q.step_up_kva, "kVA"),
            _Line("mv_recloser", "network", q.mv_reclosers, "reclosers"),
        ]
    out += [
        _Line(pole, "network", q.poles, "poles"),
        _Line("pole_hardware", "network", q.poles, "poles"),
        _Line("stay", "network", q.stays, "stays"),
        _Line("earthing_pole", "network", q.earthing_sets, "sets"),
        _Line("switch_sectionaliser", "network", q.switches, "switches"),
        _Line("breaker_feeder", "network", q.breakers, "breakers"),
        _Line("trenching", "network", q.trench_m, "m"),
        _Line("meter_1ph", "connections", q.meters_1ph, "meters", phased=True),
        _Line("meter_3ph", "connections", q.meters_3ph, "meters", phased=True),
        _Line("meter_anchor", "connections", q.meters_anchor, "meters", phased=True),
        _Line("drop_cable", "connections", q.drop_m, "m", phased=True, by_house=True),
        _Line("drop_fittings", "connections", q.drops, "drops", phased=True, by_house=True),
        _Line("indoor_commercial", "connections", q.productive, "installations", phased=True),
    ]
    out += _motor_lines(q)
    if inp.wiring_operator_usd > 0:
        out.append(
            _Line(
                "wiring_operator",
                "connections",
                q.households,
                "households",
                phased=True,
                fixed=inp.wiring_operator_usd,
                item="House wiring paid by the operator",
                note=inp.wiring_note,
                tag=Tag.DEFAULT,
                source="block3",
                outside_soft=True,
            )
        )
    if inp.wiring_subsidy_usd > 0:
        out.append(
            _Line(
                "wiring_subsidy",
                "connections",
                q.households,
                "households",
                phased=True,
                fixed=inp.wiring_subsidy_usd,
                item="House wiring paid by a subsidy (block 9's funding)",
                note=inp.wiring_note,
                tag=Tag.DEFAULT,
                source="block3",
                outside_soft=True,
            )
        )
    kept = {ln.line for ln in out if ln.quantity > 0 and not ln.share_of}
    return [ln for ln in out if ln.line in kept or (ln.share_of and ln.share_of in kept)]


BIOMASS_LINES = {
    "gasifier_genset": (
        "Gasifier genset package (commercial unit sizes)",
        "the gasifier, its gas cleaning and cooling, the engine-generator and its controls; a "
        "provisional installed cost estimate a kW, a placeholder (D)",
    ),
    "biogas_plant": (
        "Biogas plant package (commercial unit sizes)",
        "the digester, its gas handling, the genset and its controls; a provisional installed "
        "cost estimate a kW, a placeholder (D), a per-kW digester proxy",
    ),
}


MOTOR_NOTE = (
    "what starts a machine whose start would dip its pole or the inverter past the limit (block "
    "7's motor-start check): list prices of the equipment alone, excluding VAT, with installation, "
    "freight, duty and VAT added here; bought the year before the machine runs, not replaced over "
    "the project"
)


def _motor_lines(q: Quantities) -> list[_Line]:
    """The bought starters, drives, motors and connections, one line a kind."""
    by: dict[str, list[Mapping[str, Any]]] = {}
    for x in q.motor_equipment:
        by.setdefault(str(x["line"]), []).append(x)
    out = []
    for rid, xs in sorted(by.items()):
        n = sum(float(x["units"]) for x in xs)
        if n <= 0:
            continue
        usd = sum(float(x["units"]) * float(x["usd_each"]) for x in xs)
        tags = sorted({str(x["tag"]) for x in xs if x["tag"]})
        notes = sorted({str(x["note"]) for x in xs if x["note"]})
        out.append(
            _Line(
                rid,
                "connections",
                n,
                "units",
                fixed=usd / n,
                item=str(xs[0]["item"]),
                note="; ".join([MOTOR_NOTE, *tags, *notes]),
                tag=Tag.REFERENCE if any(t.startswith("reference") for t in tags) else Tag.DEFAULT,
                source="block7",
                imported=True,
            )
        )
    return out


def _motor_stages(q: Quantities) -> dict[str, dict[int, float]]:
    """Each of those lines' share by the year it is bought in."""
    usd: dict[str, dict[int, float]] = {}
    for x in q.motor_equipment:
        years = usd.setdefault(str(x["line"]), {})
        year = int(x["year"])
        years[year] = years.get(year, 0.0) + float(x["units"]) * float(x["usd_each"])
    return {
        rid: {y: a / sum(d.values()) for y, a in sorted(d.items())}
        for rid, d in usd.items()
        if sum(d.values()) > 0
    }


BIOMASS_STORE_LINE = (
    "Seasonal fuel store (open-sided roofed shed)",
    "the store block 6's chosen gasifier buys for the fuel it burns later: the "
    "loose stack's peak volume at one common time, 2 m high on 60% of the floor, never below seven "
    "days at nameplate; a seasonal stack rate a gross m2 before installation labour and tax (D), "
    "bought once with no O&M, bought local; provisional",
)


def _biomass_lines(q: Quantities, group: str) -> list[_Line]:
    out = []
    if q.biomass_store_m2 > 0 and q.gasifier_kw > 0:
        item, note = BIOMASS_STORE_LINE
        out.append(
            _Line(
                "biomass_store",
                group,
                q.biomass_store_m2,
                "m2",
                fixed=q.biomass_store_usd_m2,
                item=item,
                note=note,
                tag=Tag.DEFAULT,
                source="block6",
            )
        )
    for rid, kw, usd in (
        ("gasifier_genset", q.gasifier_kw, q.gasifier_usd_kw),
        ("biogas_plant", q.biogas_kw, q.biogas_usd_kw),
    ):
        if kw > 0:
            item, note = BIOMASS_LINES[rid]
            out.append(
                _Line(
                    rid,
                    group,
                    kw,
                    "kW",
                    fixed=usd,
                    item=item,
                    note=note,
                    tag=Tag.DEFAULT,
                    source="block6",
                )
            )
    return out


HYDRO_IMPORTED = frozenset({"turbine", "board"})
WIND_PRICE_NOTE = (
    "block 6's whole machines at a provisional installed cost estimate by machine "
    "class, USD2025 (PNNL 2017, Table ES.1, four installed components at BLS CPI-U): installation "
    "in it, so no installation share; freight is outside it, so the transport share applies; duty "
    "on its hardware part only"
)
HYDRO_SOURCE = (
    "the hydro cost model, block 6's bill for the scheme the run holds: the provisional "
    "whole-scheme curve's total at its rating, shared out over the bill's lines, a "
    "placeholder (D), provisional: method under test against independent bills"
)
HYDRO_OM_BASIS = (
    "an O&M share of each item's installed cost a year, summed over the bill (D, not calibrated to "
    "AMDA: a new technology's O&M is not fitted to the calibration)"
)
HYDRO_TIE_BASIS = (
    "the tie line from the hydro powerhouse to the mini-grid power house's bus, where the "
    "network starts, at the catalogue's central rates on the sizing's quantities (straight-line "
    "length, a D approximate case, not a routed design)"
)


def _central(cat: Mapping[str, CostRow], rid: str) -> float:
    return float(cat[rid].central) if rid in cat else 0.0


def _bought(cat: Mapping[str, CostRow], rid: str) -> bool:
    return rid in cat and cat[rid].bought == "imported"


def _hydro_lines(q: Quantities, cat: Mapping[str, CostRow]) -> list[_Line]:
    """The hydro scheme the run holds, as block 8's lines. Each bill line is an
    installed price (no installation or transport share), the track an installed total too
    (no soft share or contingency, as block 6's markup never reaches it). The turbine set and
    the board pay duty on their hardware part only, the bill's labour left out. The tie line
    is its cable and poles (LV) or its line and two transformers (MV) at the catalogue's
    rates, each with its row's `bought` flag; a sourced MV line row is an installed total, as
    block 8 prices block 7's."""
    if not q.hydro_bill:
        return []
    out: list[_Line] = []
    label = q.hydro_label or "the run's hydro scheme"
    for x in q.hydro_bill:
        if x.quantity <= 0 or x.installed_usd <= 0:
            continue
        track = not x.markup_eligible
        out.append(
            _Line(
                f"hydro_{x.item}",
                "site" if x.item == "track" else "generation_storage",
                x.quantity,
                x.unit,
                fixed=x.installed_usd / x.quantity,
                item=f"Hydro: {x.label}",
                note=f"{label}; {HYDRO_SOURCE}",
                tag=Tag.DEFAULT,
                source="block6",
                installed=True,
                total=track,
                imported=x.item in HYDRO_IMPORTED,
                hardware_share=(x.installed_usd - x.labour_usd) / x.installed_usd,
            )
        )
    tie = q.hydro_tie or {}
    # the length block 6 priced, unrounded; the record's length_m is for display (USD 94,519.47
    # here against block 6's 94,519.40)
    length = float(tie.get("length_exact_m") or tie.get("length_m") or 0.0)
    rows = [str(r) for r in tie.get("rows") or ()]

    def tie_line(
        line: str,
        qty: float,
        unit: str,
        rid: str,
        item: str,
        *,
        fixed: float | None = None,
        package: bool = False,
    ) -> _Line:
        sourced = rid in (tie.get("installed_total_rows") or ())
        return _Line(
            line,
            "network",
            qty,
            unit,
            fixed=_central(cat, rid) if fixed is None else fixed,
            item=f"Hydro tie line: {item}",
            note=HYDRO_TIE_BASIS,
            tag=Tag.DEFAULT,
            source="block6",
            # a small unit priced installed on its own row: no installation share on it, as
            # block 7's network bills it; a sourced printed total: none of the soft shares
            installed=sourced or package,
            total=sourced,
            imported=_bought(cat, rid),
        )

    def name(rid: str) -> str:
        return cat[rid].item if rid in cat else rid

    if length > 0 and rows:
        if tie.get("kind") == "LV":
            poles = float(tie.get("poles") or 0.0)
            out.append(tie_line("hydro_tie_cable", length, "m", rows[0], name(rows[0])))
            if poles > 0:
                out.append(tie_line("hydro_tie_poles", poles, "poles", "pole_wood_9m", "LV poles"))
                out.append(
                    tie_line(
                        "hydro_tie_pole_hardware", poles, "poles", "pole_hardware", "pole hardware"
                    )
                )
        else:
            kva = float(tie.get("transformer_kva") or 0.0)
            n = float(tie.get("transformers") or 0.0)
            # block 6's price for each end's unit as its rated tie wrote it (a step-up
            # rating beyond the distribution ones is priced per kVA there), else a small unit
            # on its own row
            each = (
                float(tie["transformer_usd_each"])
                if tie.get("transformer_usd_each") is not None
                else transformer_cost(int(kva), {k: float(v.central) for k, v in cat.items()})
            )
            out.append(tie_line("hydro_tie_mv_line", length / 1000.0, "km", rows[0], name(rows[0])))
            # a larger conductor than the line row's adds its difference a km (block 7's
            # rule, as block 6's rated tie prices it); a sourced package adds nothing
            upgrade = [r for r in rows[1:] if r.startswith("mv_conductor_")]
            if upgrade and rows[0] not in (tie.get("installed_total_rows") or ()):
                base = _central(cat, str(MV_ACSR[0].cost_id))
                extra = max(_central(cat, upgrade[0]) - base, 0.0)
                if extra > 0:
                    out.append(
                        tie_line(
                            "hydro_tie_mv_conductor",
                            length / 1000.0,
                            "km",
                            upgrade[0],
                            f"{name(upgrade[0])}, its difference over the line row's",
                            fixed=extra,
                        )
                    )
            if n > 0 and each > 0:
                # a 10 or 16 kVA unit on its own installed row, a larger one as the per-kVA hardware
                # it is
                small = tx_row(int(kva)) if kva else None
                out.append(
                    tie_line(
                        "hydro_tie_transformers",
                        n,
                        "transformers",
                        small or "transformer",
                        f"{kva:g} kVA transformer at each end",
                        fixed=each,
                        package=small is not None,
                    )
                )
    return out


def _amounts(
    lines: Sequence[_Line], vals: Mapping[str, np.ndarray | float]
) -> dict[str, np.ndarray]:
    """Each line's amount, USD, for every draw (or the central value as one draw)."""
    n = max((np.size(v) for v in vals.values()), default=1)
    out: dict[str, np.ndarray] = {}
    for ln in lines:
        if ln.share_of:
            continue
        v = ln.fixed if ln.fixed is not None else vals[ln.line]
        a = np.asarray(v, dtype=np.float64) * ln.quantity * ln.scale
        out[ln.line] = np.broadcast_to(a, (n,)).astype(np.float64)
    for ln in lines:
        if ln.share_of:
            base = out.get(ln.share_of, np.zeros(n))
            out[ln.line] = base * np.asarray(vals[ln.line], dtype=np.float64) / 100.0
    return out


@dataclass
class _Capex:
    """Capital by line and year for one set of unit values (central or a draw)."""

    by_line: dict[str, np.ndarray]  # line -> amount (all years)
    by_line_year: dict[str, dict[int, np.ndarray]]
    by_group: dict[str, np.ndarray]
    by_year: dict[int, np.ndarray]
    soft: dict[str, np.ndarray]
    duty: np.ndarray
    vat: np.ndarray
    bases: dict[str, np.ndarray]  # what each share applies to: hardware, capex, dutiable, taxable


def _capex(
    lines: Sequence[_Line],
    cat: Mapping[str, CostRow],
    vals: Mapping[str, np.ndarray | float],
    phase: Mapping[int, float],
    taxes: Mapping[str, float],
    own: Mapping[str, LineTax] | None = None,
    houses: Mapping[int, float] | None = None,
    stages: Mapping[str, Mapping[int, float]] | None = None,
    development: bool = False,
) -> _Capex:
    amt = _amounts(lines, vals)
    n = max((np.size(v) for v in vals.values()), default=1)
    group = {ln.line: ln.group for ln in lines}
    phased = {ln.line: ln.phased for ln in lines}
    by_line_year: dict[str, dict[int, np.ndarray]] = {}
    by_house = {ln.line for ln in lines if ln.by_house}
    for rid, a in amt.items():
        ph = houses if houses is not None and rid in by_house else phase
        by_line_year[rid] = {y: a * s for y, s in ph.items()} if phased[rid] else {0: a}
        if stages and rid in stages:  # the plant bought in two steps
            by_line_year[rid] = {y: a * s for y, s in stages[rid].items()}
    years = sorted({y for d in by_line_year.values() for y in d})
    zero = np.zeros(n)
    installed = {ln.line for ln in lines if ln.installed}
    # installed prices that leave freight out take the transport share
    freight_out = {ln.line for ln in lines if ln.freight_out}
    totals = {ln.line for ln in lines if ln.total}
    outside = {ln.line for ln in lines if ln.outside_soft}
    # lines that are not catalogue rows but are bought imported, and the hardware part of an
    # installed price where its bill says it; empty on every run without hydro
    imported_lines = {ln.line for ln in lines if ln.imported}
    hw_share = {ln.line: ln.hardware_share for ln in lines if ln.hardware_share is not None}

    def year_sum(keep: Callable[[str], bool]) -> dict[int, np.ndarray]:
        return {
            y: sum(
                (d.get(y, zero) for rid, d in by_line_year.items() if keep(rid)),
                start=zero.copy(),
            )
            for y in years
        }

    hw_year = year_sum(lambda rid: True)
    # the soft shares apply to the project's hardware: never to house wiring, and the installation
    # and transport shares not to rows priced installed and design, development and spares not to an
    # installed fixed-price total
    in_base = year_sum(lambda rid: rid not in outside and rid not in totals)
    uninstalled = year_sum(lambda rid: rid not in outside and rid not in installed)
    untransported = (
        year_sum(lambda rid: rid not in outside and (rid not in installed or rid in freight_out))
        if freight_out
        else uninstalled
    )
    soft_line: dict[str, dict[int, np.ndarray]] = {}
    for rid in SOFT_SHARES:
        share = np.asarray(vals[rid], dtype=np.float64) / 100.0
        base = (
            (untransported if rid == "transport_share" else uninstalled)
            if rid in LABOUR_TRANSPORT
            else in_base
        )
        soft_line[rid] = {y: base[y] * share for y in years}
    for rid in SOFT_FIXED:
        soft_line[rid] = {0: zero + np.asarray(vals[rid], dtype=np.float64)}
    if development:
        # Table 17's shares on top of the project development line, phased as it is, and the
        # warehousing of the transported hardware
        dev = soft_line["project_development"]
        for rid, (pct, _item) in DEV_LINES.items():
            soft_line[rid] = {y: dev[y] * (pct / DEV_REST) for y in years}
        soft_line["warehousing"] = {y: untransported[y] * (WAREHOUSING_PCT / 100.0) for y in years}
    base_year = {
        y: hw_year[y] + sum((d.get(y, zero) for d in soft_line.values()), start=zero.copy())
        for y in years
    }
    outside_year = year_sum(lambda rid: rid in outside)
    total_year = year_sum(lambda rid: rid in totals)  # no contingency on a fixed-price total
    cont = np.asarray(vals["contingency"], dtype=np.float64) / 100.0
    soft_line["contingency"] = {
        y: (base_year[y] - outside_year[y] - total_year[y]) * cont for y in years
    }
    # an installed price's hardware part: the price over one plus the labour and transport
    # shares the other rows take, so its local labour pays no duty
    in_hw = 1.0 + sum(np.asarray(vals[rid], dtype=np.float64) / 100.0 for rid in LABOUR_TRANSPORT)
    # duty on imported hardware, VAT on everything including the duty; the solar
    # exemption removes both from the solar lines, the public switch from all
    exempt_solar = bool(taxes["solar_exemption"])
    duty_year = {y: zero.copy() for y in years}
    taxable_year = {y: zero.copy() for y in years}
    # a line with its own HS row pays its own rates, kept apart so the flat sums are the default's
    own = own or {}
    own_duty = {y: zero.copy() for y in years}
    own_vat = {y: zero.copy() for y in years}
    own_dutiable = {y: zero.copy() for y in years}
    own_taxable = {y: zero.copy() for y in years}

    def hardware(rid: str, a: np.ndarray) -> np.ndarray:
        """The dutiable hardware part of a line's amount."""
        if rid in hw_share:
            return a * float(hw_share[rid])
        return a / in_hw if rid in installed else a

    for rid, per_year in by_line_year.items():
        solar = rid in SOLAR_LINES and exempt_solar
        imported = cat[rid].bought == "imported" if rid in cat else rid in imported_lines
        row = own.get(rid)
        if row is not None:
            if solar or row.exempt:
                continue
            d_rate = taxes["duty"] if row.duty is None else row.duty
            v_rate = taxes["vat"] if row.vat is None else row.vat
            for y, a in per_year.items():
                dutiable = hardware(rid, a) * taxes["duty_kept"] if imported else zero
                d = dutiable * d_rate
                own_duty[y] = own_duty[y] + d
                own_dutiable[y] = own_dutiable[y] + dutiable
                own_vat[y] = own_vat[y] + (a + d) * v_rate
                own_taxable[y] = own_taxable[y] + a
            continue
        for y, a in per_year.items():
            if solar:
                continue
            if imported:
                # the local-content share's part pays no duty (1 when unset)
                dutiable = hardware(rid, a) * taxes["duty_kept"]
                duty_year[y] = duty_year[y] + dutiable * taxes["duty"]
            taxable_year[y] = taxable_year[y] + a
    for per_year in soft_line.values():
        for y, a in per_year.items():
            taxable_year[y] = taxable_year[y] + a
    vat_year = {y: (taxable_year[y] + duty_year[y]) * taxes["vat"] for y in years}
    flat_dutiable = None
    own_taxable_all = zero
    if own:
        rate = taxes["duty"]
        flat_dutiable = sum(
            ((duty_year[y] / rate if rate else zero) + own_dutiable[y] for y in years),
            start=zero.copy(),
        )
        own_taxable_all = sum(own_taxable.values(), start=zero.copy())
        vat_year = {y: vat_year[y] + own_vat[y] for y in years}
        duty_year = {y: duty_year[y] + own_duty[y] for y in years}
    by_year = {
        y: base_year[y] + soft_line["contingency"][y] + duty_year[y] + vat_year[y] for y in years
    }
    by_group = {g: zero.copy() for g in GROUPS}
    for rid, a in amt.items():
        by_group[group[rid]] = by_group[group[rid]] + a
    soft_tot = {rid: sum(d.values(), start=zero.copy()) for rid, d in soft_line.items()}
    by_group["soft"] = sum(soft_tot.values(), start=zero.copy())
    duty = sum(duty_year.values(), start=zero.copy())
    vat = sum(vat_year.values(), start=zero.copy())
    rate_duty = taxes["duty"]
    bases = {
        "hardware": sum(hw_year.values(), start=zero.copy()),
        "capex": sum(base_year.values(), start=zero.copy()),
        "dutiable": duty / rate_duty if rate_duty else zero.copy(),
        "taxable": sum(taxable_year.values(), start=zero.copy()) + duty,
    }
    if flat_dutiable is not None:  # own rows: the bases summed line by line
        bases["dutiable"] = flat_dutiable
        bases["taxable"] = bases["taxable"] + own_taxable_all
    by_group["taxes"] = duty + vat
    all_line_year = {**by_line_year, **soft_line}
    return _Capex(
        by_line={**amt, **soft_tot},
        by_line_year=all_line_year,
        by_group=by_group,
        by_year=by_year,
        soft=soft_tot,
        duty=duty,
        vat=vat,
        bases=bases,
    )


# ------------------------------------------------------------------ operating costs


def _extra_soft_line(rid: str, a: float, cx: _Capex, dx: _Capex, fx: float | None) -> CostLine:
    """One of the package's development or warehousing lines, priced as its share of its base,
    tagged reference with its page."""
    if rid == "warehousing":
        share, item, base_unit, src = WAREHOUSING_PCT, "Warehousing of equipment", "%", F75
    else:
        pct, item = DEV_LINES[rid]
        share, base_unit = round(100.0 * pct / DEV_REST, 4), "% of project development"
        src = T17 if rid != "dev_environmental" else f"{T17}; {EIA_QUOTE}"
    value = Value(value=share, unit=base_unit, tag=Tag.REFERENCE, sources=(src,))
    return CostLine(
        line=rid,
        group="soft",
        item=item,
        quantity=1.0,
        unit="site",
        unit_cost=value,
        amount_usd=Value(
            value=round(a, 2),
            unit="USD",
            tag=Tag.REFERENCE,
            sources=(src,),
            band=_band(dx.soft[rid]),
        ),
        amount_local=round(a * fx, 2) if fx else None,
        phasing={
            int(y): round(float(v[0]) / a, 12) if a else 0.0
            for y, v in cx.by_line_year[rid].items()
        },
        bought="local",
    )


def _staff_fte(
    table: Mapping[str, Any], model: str, connections: float, size: float = 1.0
) -> dict[str, float]:
    """FTE by role: the per-site part times the site's size (1 at and above the typical
    site) plus the per-1,000 part."""
    rows = table.get(model) or table["private_local"]
    return {
        role: float(rows[role][0]) * size + float(rows[role][1]) * connections / 1000.0
        for role in ROLES
        if role in rows
    }


def opex_factors(p: Mapping[str, Any]) -> tuple[float, float]:
    """The factors on the placeholder staff lines and on the other placeholder operating lines.
    Staff are unscaled: 1. The other lines take the calibration, or ESMAP 2019's share of it (the
    named sensitivity, in proportion to the calibration when the user edits it)."""
    k = float(p["opex_calibration"])
    if str(p.get("opex_split") or "single") == "esmap_2019":
        return 1.0, k * OPEX_OTHER_ESMAP_2019 / OPEX_CALIBRATION
    return 1.0, k


def staff_rate(
    role: str, row: CostRow, currency: str | None, fx_per_usd: float | None
) -> tuple[float, str | None]:
    """The role's monthly rate, USD: the catalogue's, never below the sector's minimum wage plus the
    employer's INSS at the run's exchange rate, where the run's currency is the floor's; a measured
    or user rate is taken as it is. The second item says when the floor sets the rate."""
    rate = float(row.central)
    floor = WAGE_FLOOR.get(role)
    if (
        floor is None
        or row.tag in (Tag.MEASURED, Tag.USER)
        or not fx_per_usd
        or (currency or "").upper() != floor[0]
    ):
        return rate, None
    cur, wage, sector = floor
    usd = wage * (1.0 + WAGE_FLOOR_EMPLOYER) / float(fx_per_usd)
    if usd <= rate:
        return rate, None
    return usd, (
        f"the {sector} minimum wage, {cur} {wage:,.0f} a month, plus the employer's "
        f"{WAGE_FLOOR_EMPLOYER:.0%} INSS, at {cur} {float(fx_per_usd):g} per USD: USD "
        f"{usd:.2f} a month, above the catalogue's {rate:g} ({WAGE_FLOOR_SOURCE})"
    )


def staff_costs(
    p: Mapping[str, Any],
    catalogue: Mapping[str, CostRow],
    model: str,
    connections: Sequence[float] | np.ndarray,
    edited: bool = False,
    currency: str | None = None,
    fx_per_usd: float | None = None,
) -> dict[str, np.ndarray]:
    """The staff cost a year by role, USD: the FTE of `model` (the per-site part scaled to the
    site's size) times the role's monthly rate (`staff_rate`: never below the sector's minimum
    wage), times 12, unscaled; a staffing table the user edited is taken as it is. Block 8's staff
    lines, and the staffing block 9 swaps between operating models."""
    conn = np.asarray(connections, dtype=np.float64)
    table = p["staffing"]
    size = np.ones_like(conn) if edited else size_scale(conn, float(p["typical_connections"]))
    out: dict[str, np.ndarray] = {}
    for role in ROLES:
        fte = np.array(
            [
                _staff_fte(table, model, float(c), float(z)).get(role, 0.0)
                for c, z in zip(conn, size, strict=True)
            ]
        )
        if fte.any() and role in catalogue:
            # Unscaled, at the catalogue's rate or the sector's minimum wage, whichever is higher; a
            # measured or user rate is taken as it is
            rate, _ = staff_rate(role, catalogue[role], currency, fx_per_usd)
            out[role] = fte * rate * 12.0
    return out


def size_scale(connections: np.ndarray, typical: float) -> np.ndarray:
    """The per-site lines' share at each year's connections: in proportion below the
    typical site, whole at and above it; ones when the scaling is off."""
    if typical <= 0:
        return np.ones_like(connections)
    out: np.ndarray = np.minimum(connections / typical, 1.0)
    return out


def _replacement_years(life: float, start: int, horizon: int) -> list[int]:
    """Years a component installed in `start` is replaced, before the horizon's end."""
    if life <= 0 or not math.isfinite(life):
        return []
    out: list[int] = []
    k = 1
    while True:
        y = start + round(k * life)
        if y >= horizon:
            return out
        out.append(int(y))
        k += 1


def reserve_monthly(schedule: Sequence[tuple[int, float]], rate: float, years: int) -> float:
    """The level monthly saving at `rate` (real, a year) whose present value equals the
    replacements': the annuity of the schedule, computed, never typed."""
    pv = sum(a / (1.0 + rate) ** y for y, a in schedule)
    n = 12 * years
    rm = (1.0 + rate) ** (1.0 / 12.0) - 1.0
    if pv <= 0 or n <= 0:
        return 0.0
    if rm <= 0:
        return pv / n
    return float(pv * rm / (1.0 - (1.0 + rm) ** (-n)))


def _v(value: float | None, unit: str | None, note: str | None = None, digits: int = 2) -> Value:
    return Value(
        value=None if value is None else round(float(value), digits),
        unit=unit,
        tag=Tag.DEFAULT,
        sources=(CATALOGUE,),
        note=note,
    )


def _band(x: np.ndarray, digits: int = 2) -> Band:
    p10, p50, p90 = np.percentile(x, [10, 50, 90])
    return Band(
        p10=round(float(p10), digits), p50=round(float(p50), digits), p90=round(float(p90), digits)
    )


def _pv(stream: Sequence[float], rate: float) -> float:
    return float(sum(v / (1.0 + rate) ** y for y, v in enumerate(stream)))


def _local_share(p: Mapping[str, Any]) -> float:
    """The local-content slider's share, 0 when unset, held to 0..1."""
    raw = p.get("local_content_share")
    return 0.0 if raw in (None, "") else min(max(float(raw), 0.0), 1.0)


def run_costs(inp: CostInputs) -> CostResult:
    params_in = resolve(with_defaults(PARAMS, inp.defaults), inp.assumptions, "block8")
    p = values(params_in)
    cat = inp.catalogue
    horizon = int(inp.project_years)
    q = inp.quantities
    model = str(p["operating_model"])
    notes = list(inp.notes)
    warnings: list[str] = []
    screen = protection_screen(
        q.battery_inverter_kw,
        q.feeder_breakers_a,
        fault_multiple=float(p["inverter_fault_multiple"]),
        trip_multiple=float(p["breaker_trip_multiple"]),
    )
    if model not in OPERATING_MODELS:
        warnings.append(f"unknown operating model {model!r}: the private_local staffing is used")

    tax_exempt = bool(p["tax_exempt"])
    taxes = {
        "vat": 0.0 if tax_exempt else float(inp.taxes.vat.value or 0.0),
        "duty": 0.0 if tax_exempt else float(inp.taxes.duty.value or 0.0),
        "solar_exemption": bool(inp.taxes.solar_exemption.value),
        # the share of each imported hardware line's dutiable part that still pays duty: the
        # local-content slider moves the rest to local, where it pays VAT and no duty (4.3)
        "duty_kept": 1.0 - _local_share(p),
    }
    lines = _lines(inp, p)
    if q.access_road_m is None and q.access_note:
        notes.append(f"access track not priced: {q.access_note}")
    beyond = [ln.line for ln in lines if str(ln.item or "").endswith("engineering required")]
    if beyond:
        notes.append(
            "The MV line's costing is incomplete, engineering required: "
            + ", ".join(beyond)
            + " lies beyond the sourced package's 100 mm2 conductor and no matched incremental "
            "package price is in the catalogue"
        )
    meters = q.meters_1ph + q.meters_3ph + q.meters_anchor
    if p["outside_meter_box"] and meters > 0:
        lines.append(_Line("meter_box_outside", "connections", meters, "meters", phased=True))
    if p["failed_screen_rcd"]:
        if screen.status == "fail":
            lines.append(_Line("rcd_feeder", "network", len(screen.failed), "feeders"))
            warnings.append(screen.message + "; one RCD or relay per failed feeder is costed")
        elif screen.status == "not_assessed":
            notes.append(screen.message)
    phase = _phasing(inp.connections_by_year, inp.design_year)
    houses = (
        None
        if inp.buildings_by_year is None
        else _phasing(inp.buildings_by_year, len(inp.buildings_by_year))
    )
    priced = {ln.line for ln in lines if ln.fixed is None} | set(SOFT_SHARES) | set(SOFT_FIXED)
    priced |= {"contingency"}
    central = {rid: cat[rid].central for rid in priced}
    # the lines' own HS rows; the public project switch removes them with the rest
    own = {} if tax_exempt else dict(inp.taxes.by_line)
    stages = _stages(inp.second_step)
    bought_in = {**stages, **_motor_stages(q)}
    dev_on = bool(p["development_lines"])
    cx = _capex(lines, cat, central, phase, taxes, own, houses, bought_in, dev_on)
    draws = _draw_values(cat, priced, p, inp.seed)
    dx = _capex(lines, cat, draws, phase, taxes, own, houses, bought_in, dev_on)

    fx = inp.fx_per_usd
    local = f"converted at {inp.currency} {fx:g} per USD ({inp.fx_basis})" if fx else None

    def unit_value(ln: _Line) -> Value:
        if ln.fixed is not None:
            return Value(
                value=round(ln.fixed, 6),
                unit=f"USD per {ln.unit[:-1] if ln.unit.endswith('s') else ln.unit}",
                tag=ln.tag or Tag.DEFAULT,
                sources=(ln.source or "block3",),
                note=ln.note,
            )
        row = cat[ln.line]
        how = {
            Tag.MEASURED: "a user quote",
            Tag.USER: "a user edit",
        }.get(row.tag, "the global default (no country or regional row in the catalogue)")
        v = row.as_value()
        return v.model_copy(update={"note": f"{how}; {v.note}"})

    def item_of(ln: _Line) -> str:
        if ln.item:
            return ln.item
        return cat[ln.line].item if ln.line in cat else ln.line

    capex_lines: list[CostLine] = []
    for ln in lines:
        a = float(cx.by_line[ln.line][0])
        capex_lines.append(
            CostLine(
                line=ln.line,
                group=ln.group,
                item=item_of(ln),
                quantity=round(ln.quantity, 3),
                unit=ln.unit,
                unit_cost=unit_value(ln),
                amount_usd=Value(
                    value=round(a, 2),
                    unit="USD",
                    tag=unit_value(ln).tag,
                    sources=unit_value(ln).sources,
                    band=_band(dx.by_line[ln.line]),
                ),
                amount_local=round(a * fx, 2) if fx else None,
                phasing={
                    int(y): s
                    for y, s in (houses if houses is not None and ln.by_house else phase).items()
                }
                if ln.phased
                else dict(bought_in.get(ln.line) or {0: 1.0}),
                bought=cat[ln.line].bought
                if ln.line in cat
                else ("imported" if ln.imported else "local"),
                bought_tag="user" if ln.line in cat and cat[ln.line].bought_edit else None,
                solar=ln.line in SOLAR_LINES,
            )
        )
    for rid in (*SOFT_SHARES, *SOFT_FIXED, *(EXTRA_SOFT if dev_on else ()), "contingency"):
        a = float(cx.soft[rid][0])
        if rid in EXTRA_SOFT:
            capex_lines.append(_extra_soft_line(rid, a, cx, dx, fx))
            continue
        row = cat[rid]
        base, base_unit = {
            **{k: (float(cx.bases["hardware"][0]), "USD of hardware") for k in SOFT_SHARES},
            "contingency": (float(cx.bases["capex"][0]), "USD of hardware and soft costs"),
        }.get(rid, (1.0, "site"))
        capex_lines.append(
            CostLine(
                line=rid,
                group="soft",
                item=row.item,
                quantity=round(base, 2),
                unit=base_unit,
                unit_cost=unit_value(_Line(rid, "soft", 1.0, row.unit)),
                amount_usd=Value(
                    value=round(a, 2),
                    unit="USD",
                    tag=row.tag,
                    sources=(CATALOGUE,),
                    band=_band(dx.soft[rid]),
                ),
                amount_local=round(a * fx, 2) if fx else None,
                phasing={
                    int(y): round(float(v[0]) / a, 12) if a else 0.0
                    for y, v in cx.by_line_year[rid].items()
                },
                bought=row.bought,
            )
        )
    tax_src = inp.taxes.vat.sources or ("country-table",)
    for rid, item, arr, darr, rate, base_key in (
        (
            "import_duty",
            "Import duty on imported hardware",
            cx.duty,
            dx.duty,
            inp.taxes.duty,
            "dutiable",
        ),
        ("vat", "VAT on the capex and the duty", cx.vat, dx.vat, inp.taxes.vat, "taxable"),
    ):
        a = float(arr[0])
        base = float(cx.bases[base_key][0])
        capex_lines.append(
            CostLine(
                line=rid,
                group="taxes",
                item=item,
                quantity=round(base, 2),
                unit="USD taxed",
                unit_cost=rate,
                amount_usd=Value(
                    value=round(a, 2),
                    unit="USD",
                    tag=rate.tag,
                    sources=tax_src,
                    band=_band(darr),
                    note="the public project switch is on: no tax" if tax_exempt else None,
                ),
                amount_local=round(a * fx, 2) if fx else None,
                bought="n/a",
            )
        )

    capex_by_year = [float(cx.by_year.get(y, np.zeros(1))[0]) for y in range(horizon + 1)]
    capex_total = sum(capex_by_year)
    capex_draws = sum(dx.by_year.values(), start=np.zeros(int(p["draws"])))

    # ------------------------------------------------------------ operating costs
    conn = np.asarray(inp.connections_by_year, dtype=np.float64)
    conn = np.concatenate(
        [conn, np.full(max(horizon - len(conn), 0), conn[-1] if len(conn) else 0.0)]
    )[:horizon]
    litres = np.asarray(inp.fuel_litres_by_year, dtype=np.float64)
    litres = np.concatenate(
        [litres, np.full(max(horizon - len(litres), 0), litres[-1] if len(litres) else 0.0)]
    )[:horizon]
    ref_litres = float(litres[min(max(inp.design_year, 1), horizon) - 1]) if horizon else 0.0
    hours = (
        inp.genset_hours_per_year * litres / ref_litres
        if ref_litres > 0
        else np.full(horizon, inp.genset_hours_per_year)
    )
    cum_capex = np.cumsum(capex_by_year)[:horizon]  # installed by the start of each year
    pv_capex = sum(
        float(cx.by_line[r][0])
        for r in ("pv_module", "pv_mounting", "pv_dc_bos", "inverter_pv")
        if r in cx.by_line
    )
    chem = "battery_leadacid" if q.battery_chemistry == "leadacid" else "battery_lfp"
    bat_capex = sum(
        float(cx.by_line[r][0])
        for r in (chem, "battery_bms_enclosure", "battery_inverter")
        if r in cx.by_line
    )
    net_capex = float(cx.by_group["network"][0])

    def in_service(names: Sequence[str]) -> np.ndarray:
        """Each year's capital in service on these lines: what was bought by the year before."""
        out = np.zeros(horizon)
        for r in names:
            for y0, arr in cx.by_line_year.get(r, {}).items():
                out[y0:] += float(arr[0])
        return out

    opex_lines: list[OpexLine] = []
    # the calibration: placeholders only, a user's quote or edit is theirs; one factor on every
    # line, or ESMAP 2019's split of it (the named sensitivity)
    split = str(p["opex_split"])
    if split not in OPEX_SPLITS:
        warnings.append(f"unknown opex split {split!r}: the single factor is used")
        split = "single"
    _, k_other = opex_factors({**p, "opex_split": split})
    typical = float(p["typical_connections"])
    size = size_scale(conn, typical)
    staff_default = params_in["staffing"].tag == Tag.DEFAULT
    by_size = f"scaled by the connections up to {typical:g}" if typical > 0 else "whole"
    k_basis = (
        inp.defaults.get("opex_calibration", (None, "calibrated to AMDA 2024, figure 14, p. 46"))[1]
        if params_in["opex_calibration"].tag == Tag.DEFAULT
        else "the user's calibration"
    )
    if split == "esmap_2019":
        k_basis += ", split as ESMAP 2019 (AMDA 2024, s5.2, p. 45)"

    def times(f: float) -> str:
        return "" if f == 1.0 else f", times {f:.4g} ({k_basis})"

    def placeholder(rid: str) -> bool:
        return rid in cat and cat[rid].tag not in (Tag.MEASURED, Tag.USER)

    def calibrated(rid: str) -> tuple[float, str]:
        """The factor on a line and what the basis says of it."""
        return (k_other, times(k_other)) if placeholder(rid) else (1.0, ", as the user entered it")

    def add(rid: str, basis: str, by_year: np.ndarray, uv: Value, item: str | None = None) -> None:
        opex_lines.append(
            OpexLine(
                line=rid,
                item=item or (cat[rid].item if rid in cat else rid),
                basis=basis,
                unit_cost=uv,
                by_year=[round(float(x), 2) for x in by_year],
            )
        )

    staff_basis = (
        f"{model} staffing: FTE per site ({by_size}) plus per 1,000 connections (placeholder "
        "table), times the monthly rate, unscaled"
        if staff_default
        else f"{model} staffing, the user's table: FTE per site plus per 1,000 connections, "
        "times the monthly rate"
    )
    staff_p = {**p, "opex_split": split}
    staffed = staff_costs(
        staff_p, cat, model, conn, not staff_default, inp.currency, inp.fx_per_usd
    )
    for role, usd in staffed.items():
        paid, floored = staff_rate(role, cat[role], inp.currency, inp.fx_per_usd)
        uv = cat[role].as_value()
        if floored:
            uv = uv.model_copy(update={"value": round(paid, 2), "note": floored})
        add(role, staff_basis + ("; " + floored if floored else ""), usd, uv)
    diesel = float(inp.diesel_usd_l.value or 0.0)
    if litres.any():
        add(
            "fuel",
            "block 6's litres by year times the diesel price",
            litres * diesel,
            inp.diesel_usd_l,
            "Diesel",
        )

    def calibrated_line(rid: str, basis: str, by_year: np.ndarray) -> None:
        f, says = calibrated(rid)
        add(rid, basis + says, by_year * f, cat[rid].as_value())

    if pv_capex:
        calibrated_line(
            "om_pv",
            "share of the PV capex a year",
            np.full(horizon, pv_capex * cat["om_pv"].central / 100.0)
            if not stages
            else in_service(("pv_module", "pv_mounting", "pv_dc_bos", "inverter_pv"))
            * (cat["om_pv"].central / 100.0),
        )
    if bat_capex:
        calibrated_line(
            "om_battery",
            "share of the battery capex a year",
            np.full(horizon, bat_capex * cat["om_battery"].central / 100.0)
            if not stages
            else in_service((chem, "battery_bms_enclosure", "battery_inverter"))
            * (cat["om_battery"].central / 100.0),
        )
    if hours.any() and (q.genset_new_kw > 0 or q.genset_existing_kw > 0):
        calibrated_line(
            "om_genset",
            "per running hour, block 6's hours scaled by each year's fuel",
            hours * cat["om_genset"].central,
        )
    wind_capex = float(cx.by_line["wind_small"][0]) if "wind_small" in cx.by_line else 0.0
    wind_priced = float(cx.by_line["wind_turbines"][0]) if "wind_turbines" in cx.by_line else 0.0
    if wind_priced:
        add(
            "om_wind",
            "share of the machines' installed price a year (by machine class), block 6's "
            "wind_om_share (D, not calibrated)",
            np.full(horizon, wind_priced * q.wind_om_share),
            Value(
                value=q.wind_om_share,
                unit="share of installed capex a year",
                tag=Tag.DEFAULT,
                note="a placeholder until it is validated",
            ),
        )
    if wind_capex:
        # A new technology's O&M is not fitted to the AMDA calibration. Its base is the package's
        # installed capex, its hardware with its installation labour, the base block 6 sizes on
        wind_installed = wind_capex * (1.0 + cat["installation_labour"].central / 100.0)
        add(
            "om_wind",
            "share of the wind package's installed capex (its hardware with its installation "
            "labour) a year, block 6's wind_om_share (D, not calibrated)",
            np.full(horizon, wind_installed * q.wind_om_share),
            Value(
                value=q.wind_om_share,
                unit="share of installed capex a year",
                tag=Tag.DEFAULT,
                note="a placeholder until it is validated",
            ),
            item="Wind maintenance",
        )
    for rid, share, item in (
        ("gasifier_genset", q.gasifier_om_share, "Gasifier genset maintenance"),
        ("biogas_plant", q.biogas_om_share, "Biogas plant maintenance"),
    ):
        package = float(cx.by_line[rid][0]) if rid in cx.by_line else 0.0
        if package:
            # A new technology's O&M is not fitted to the AMDA calibration; its base is the
            # installed capex, block 6's too
            package_installed = package * (1.0 + cat["installation_labour"].central / 100.0)
            add(
                f"om_{rid}",
                f"share of the {item.split(' maintenance')[0].lower()}'s installed capex (its "
                "package with its installation labour) a year, block 6's D share (not "
                "calibrated)",
                np.full(horizon, package_installed * share),
                Value(
                    value=share,
                    unit="share of installed capex a year",
                    tag=Tag.DEFAULT,
                    note="a placeholder until it is validated",
                ),
                item=item,
            )
    hydro_om = sum(x.om_usd_year for x in q.hydro_bill if f"hydro_{x.item}" in cx.by_line)
    if hydro_om > 0:
        add(
            "om_hydro",
            HYDRO_OM_BASIS,
            np.full(horizon, hydro_om),
            Value(
                value=round(hydro_om, 2),
                unit="USD/year",
                tag=Tag.DEFAULT,
                note="O&M shares, placeholders until they are validated",
            ),
            item="Hydro maintenance",
        )
    if q.biomass_fuel_usd_year > 0 and (q.gasifier_kw > 0 or q.biogas_kw > 0):
        follows = q.biomass_procurement != "committed" and len(q.biomass_fuel_usd_by_year) > 0
        add(
            "biomass_fuel",
            BIOMASS_FUEL_BASIS["committed" if q.biomass_procurement == "committed" else "consumed"]
            + (FUEL_FOLLOWS_LOAD if follows else ""),
            fuel_series(q.biomass_fuel_usd_by_year, horizon)
            if follows
            else np.full(horizon, q.biomass_fuel_usd_year),
            Value(
                value=round(q.biomass_fuel_usd_year, 2),
                unit="USD/year",
                tag=Tag.DEFAULT,
                note="placeholder collection prices until they are validated",
            ),
            item="Biomass fuel collection",
        )
    if net_capex:
        calibrated_line(
            "om_network",
            "share of the network capex a year",
            np.full(horizon, net_capex * cat["om_network"].central / 100.0),
        )
    calibrated_line(
        "insurance",
        "share of the capex installed a year",
        cum_capex * cat["insurance"].central / 100.0,
    )
    fenced_ha = _plot(q, p)[1] ** 2 / 10000.0
    calibrated_line(
        "land_lease",
        f"the fenced plot, {fenced_ha:.3f} ha, a year",
        np.full(horizon, fenced_ha * cat["land_lease"].central),
    )
    for rid in ("communication", "transport_opex"):
        # a site's own costs: scaled to its size like the per-site staff, placeholders only
        per_site = size if placeholder(rid) else np.ones(horizon)
        calibrated_line(
            rid,
            f"a month, times 12, {by_size}" if placeholder(rid) else "a month, times 12",
            np.full(horizon, cat[rid].central * 12.0) * per_site,
        )
    add(
        "collection_fees",
        "block 9 computes it on the revenue and returns it (zero on block 8's first pass)",
        np.zeros(horizon),
        cat["collection_fees"].as_value(),
    )
    opex_by_year = [0.0] + [
        round(float(sum(ln.by_year[y] for ln in opex_lines)), 2) for y in range(horizon)
    ]
    # year 5's operating costs in ESMAP 2019's three parts, whichever split the run uses
    y5 = min(5, horizon) - 1
    parts5 = {"staff": 0.0, "fuel": 0.0, "other": 0.0}
    for ol in opex_lines:
        if horizon and ol.line != "collection_fees":
            part = (
                "staff"
                if ol.line in ROLES
                else "fuel"
                if ol.line in ("fuel", "biomass_fuel")
                else "other"
            )
            parts5[part] += ol.by_year[y5]
    total5 = sum(parts5.values())
    opex_split = {
        "split": split,
        "factors": {
            "staff": 1.0,
            "other": round(k_other, 4),
        },
        "year5_usd": {k_: round(v_, 2) for k_, v_ in parts5.items()},
        "year5_shares": {
            k_: round(v_ / total5, 4) if total5 > 0 else None for k_, v_ in parts5.items()
        },
        "esmap_2019_shares": dict(ESMAP_2019_SPLIT),
        "esmap_2019_source": ESMAP_2019,
        "sensitivity": SENSITIVITIES["opex_split_esmap_2019"],
        "rule": "the placeholder operating lines other than staff times the factor (a "
        "user's quote, edit or staffing table as entered); staff at their rates, never below "
        "the sector's minimum wage plus the employer's INSS, unscaled; fuel is block "
        "6's and collection block 9's, never scaled; year 5's parts in ESMAP 2019's three",
    }

    # ------------------------------------------------------------ replacements
    labour = cat["installation_labour"].central / 100.0
    hardware_only = bool(p["replacement_duty_hardware_only"])
    # an installed price's hardware part, as the first build's
    priced_installed = {ln.line for ln in lines if ln.installed}
    in_price = 1.0 + sum(cat[x].central / 100.0 for x in LABOUR_TRANSPORT)

    def dutiable(rid: str, amount: float) -> float:
        """What of a replacement's amount, its labour in it, pays import duty."""
        if not hardware_only:
            return amount
        price = amount / (1.0 + labour)
        return price / in_price if rid in priced_installed else price

    def taxed(rid: str, amount: float) -> float:
        if rid in SOLAR_LINES and taxes["solar_exemption"]:
            return amount
        imported = rid in cat and cat[rid].bought == "imported"
        row = own.get(rid)
        if row is not None:  # the line's own HS row
            if row.exempt:
                return amount
            d_rate = taxes["duty"] if row.duty is None else row.duty
            v_rate = taxes["vat"] if row.vat is None else row.vat
            duty = dutiable(rid, amount) * taxes["duty_kept"] * d_rate if imported else 0.0
            return (amount + duty) * (1.0 + v_rate)
        duty = dutiable(rid, amount) * taxes["duty_kept"] * taxes["duty"] if imported else 0.0
        return (amount + duty) * (1.0 + taxes["vat"])

    reps: list[ReplacementRow] = []

    def replace_at(
        years: list[int], component: str, rid: str, amount: float, why: str, life: float
    ) -> None:
        for y in years:
            reps.append(
                ReplacementRow(
                    component=component,
                    line=rid,
                    year=y,
                    amount_usd=round(amount, 2),
                    reason=why,
                    life_years=round(float(life), 2),
                )
            )

    def installed(rid: str) -> float:
        return float(cx.by_line[rid][0]) if rid in cx.by_line else 0.0

    inv_life = cat["life_inverter"].central
    for rid, name in (("inverter_pv", "PV inverter"), ("battery_inverter", "battery inverter")):
        if installed(rid):
            a = taxed(rid, installed(rid) * (1 + labour))
            why = f"inverter life {inv_life:g} years"
            for y0, bought in stages.get(rid, {0: 1.0}).items():
                replace_at(
                    _replacement_years(inv_life, y0, horizon), name, rid, a * bought, why, inv_life
                )
    if installed(chem):
        a = sum(taxed(r, installed(r) * (1 + labour)) for r in (chem, "battery_bms_enclosure"))
        why = (
            f"block 6's battery life {inp.battery_life_years:.1f} years (calendar or cycles, "
            "whichever first)"
        )
        bat_life = inp.battery_life_years
        if ageing.enabled(inp.asset_ageing):
            if inp.ageing_ledger is None:
                raise ValueError("asset ageing requires block 6's battery SOH replacement ledger")
            for row in inp.ageing_ledger["replacements"]:
                year = int(row["year"])
                if 0 < year < horizon:  # none at the end of the last year
                    fraction = float(row["kwh"]) / max(q.battery_kwh, 1e-9)
                    replace_at(
                        [year],
                        "battery",
                        chem,
                        a * fraction,
                        "battery SOH reaches 0.80, age and EFC reset after replacement",
                        bat_life,
                    )
        else:
            for y0, bought in stages.get(chem, {0: 1.0}).items():
                replace_at(
                    _replacement_years(bat_life, y0, horizon),
                    "battery",
                    chem,
                    a * bought,
                    why,
                    bat_life,
                )
    gen_unit = cat["genset"].central
    gen_life = inp.genset_life_years
    if q.genset_new_kw > 0:
        new_unit = (
            q.genset_equipment_usd / q.genset_new_kw
            if q.genset_equipment_usd is not None
            else gen_unit
        )
        a = taxed("genset", q.genset_new_kw * new_unit * (1 + labour))
        why = f"block 6's generator life {gen_life:.1f} years at its running hours"
        replace_at(
            _replacement_years(gen_life, 0, horizon), "generator", "genset", a, why, gen_life
        )
    if q.genset_existing_kw > 0 and q.existing_genset_remaining_years is not None:
        a = taxed("genset", q.genset_existing_kw * gen_unit * (1 + labour))
        first = round(q.existing_genset_remaining_years)
        if first < horizon:
            years = [first, *_replacement_years(gen_life, first, horizon)]
            why = "the existing generator at the end of its remaining life, then block 6's life"
            replace_at(years, "existing generator", "genset", a, why, gen_life)
    if installed("wind_small"):
        a = taxed("wind_small", installed("wind_small") * (1 + labour))
        wl = q.wind_life_years
        why = f"block 6's wind life {wl:g} years (D)"
        replace_at(_replacement_years(wl, 0, horizon), "wind turbine", "wind_small", a, why, wl)
    if installed("wind_turbines"):
        # The machines bought again at their installed price (labour in it), duty on the hardware
        # part only, VAT on the whole
        a = installed("wind_turbines")
        duty = a / (1.0 + labour) * taxes["duty_kept"] * taxes["duty"]
        a = (a + duty) * (1.0 + taxes["vat"])
        wl = q.wind_life_years
        why = f"block 6's wind life {wl:g} years (D)"
        replace_at(_replacement_years(wl, 0, horizon), "wind machines", "wind_turbines", a, why, wl)
    for rid, life, name in (
        ("gasifier_genset", q.gasifier_life_years, "gasifier genset"),
        ("biogas_plant", q.biogas_life_years, "biogas plant"),
    ):
        if installed(rid):
            a = taxed(rid, installed(rid) * (1 + labour))
            why = f"block 6's {name} life {life:g} years (D)"
            replace_at(_replacement_years(life, 0, horizon), name, rid, a, why, life)
    hydro_ln = {ln.line: ln for ln in lines if ln.line.startswith("hydro_")}
    for x in q.hydro_bill:
        rid = f"hydro_{x.item}"
        if not installed(rid) or rid not in hydro_ln:
            continue
        ln = hydro_ln[rid]
        a = installed(rid)
        if ln.imported:
            share = 1.0 if ln.hardware_share is None else float(ln.hardware_share)
            duty = a * share * taxes["duty_kept"] * taxes["duty"]
        else:
            duty = 0.0
        a = (a + duty) * (1.0 + taxes["vat"])
        why = f"the {x.label} life {x.life_years:g} years (D)"
        replace_at(
            _replacement_years(x.life_years, 0, horizon),
            f"hydro {x.label}",
            rid,
            a,
            why,
            x.life_years,
        )
    meter_life = cat["life_meter"].central
    for rid in ("meter_1ph", "meter_3ph", "meter_anchor"):
        for y0, arr in cx.by_line_year.get(rid, {}).items():
            a = taxed(rid, float(arr[0]) * (1 + labour))
            if a > 0:
                why = f"meter life {meter_life:g} years, cohort installed in year {y0}"
                replace_at(
                    _replacement_years(meter_life, y0, horizon), "meters", rid, a, why, meter_life
                )
    reps.sort(key=lambda r: (r.year, r.component))
    rep_by_year = [0.0] * (horizon + 1)
    for rep in reps:
        rep_by_year[rep.year] += rep.amount_usd
    rate_s = float(p["savings_rate_real"])
    monthly = reserve_monthly([(x.year, x.amount_usd) for x in reps], rate_s, horizon)

    # ------------------------------------------------------------ headlines
    kwh = [0.0] + [float(x) for x in list(inp.kwh_sold_by_year)[:horizon]]
    kwh += [kwh[-1]] * (horizon + 1 - len(kwh))
    r = float(inp.discount_rate.value or 0.0)
    cost_stream = [capex_by_year[y] + opex_by_year[y] + rep_by_year[y] for y in range(horizon + 1)]
    pv_kwh = _pv(kwh, r)
    lcos = _pv(cost_stream, r) / pv_kwh if pv_kwh > 0 else None
    # the per-connection figures (and the AMDA and ESMAP comparisons) count no irrigation point;
    # every cost above keeps them
    c5 = float(conn[min(5, horizon) - 1]) - inp.uncounted if horizon else 0.0
    c1 = float(conn[0]) - inp.uncounted if horizon else 0.0
    initial = capex_by_year[0]
    status, message = "computed", None
    if inp.network_missing:
        warnings.append(
            f"the network and its connections are not costed ({inp.network_missing}): the "
            "capex and the cost per connection leave them out"
        )
    if c5 <= 0:
        status = "no_connections"
        message = (
            "no connections: generation and network are costed, per-connection figures are not"
        )
        warnings.append(message)
    hw = {g: float(cx.by_group[g][0]) for g in HARDWARE}
    hw_total = sum(hw.values())
    alloc = capex_total / hw_total if hw_total else 0.0
    shares = {
        "generation_storage": _v(
            (hw["generation_storage"] + hw["site"]) / hw_total if hw_total else None,
            "share",
            "generation, storage, power house and site, soft costs and taxes allocated pro rata",
            4,
        ),
        "network": _v(
            hw["network"] / hw_total if hw_total else None,
            "share",
            "soft costs and taxes allocated pro rata",
            4,
        ),
        "connections": _v(
            hw["connections"] / hw_total if hw_total else None,
            "share",
            "soft costs and taxes allocated pro rata",
            4,
        ),
    }
    capex_group = {
        g: Value(
            value=round(float(cx.by_group[g][0]), 2),
            unit="USD",
            tag=Tag.DEFAULT,
            sources=(CATALOGUE,),
            band=_band(dx.by_group[g]),
            note=GROUPS[g],
        )
        for g in GROUPS
    }
    opex5 = opex_by_year[min(5, horizon)]
    headlines = {
        "capex_total": Value(
            value=round(capex_total, 2),
            unit="USD",
            tag=Tag.DEFAULT,
            sources=(CATALOGUE,),
            band=_band(capex_draws),
            note="initial build and connection capital, replacements apart",
        ),
        "capex_initial": _v(initial, "USD", "year 0: the build and the first cohort's connections"),
        "cost_per_connection": _v(
            capex_total / c5 if c5 > 0 else None,
            "USD/connection",
            f"all capex over the connections in year 5 ({c5:g})"
            + (f"; no network costed ({inp.network_missing})" if inp.network_missing else ""),
        ),
        "cost_per_connection_initial": _v(
            initial / c1 if c1 > 0 else None,
            "USD/connection",
            f"year 0's capex over the first year's connections ({c1:g})",
        ),
        "capex_per_kwp": _v(
            capex_total / q.pv_kwp if q.pv_kwp > 0 else None,
            "USD/kWp",
            "all capex over the PV size",
        ),
        "opex_per_customer_month": _v(
            opex5 / c5 / 12.0 if c5 > 0 else None,
            "USD/connection/month",
            "year 5's operating costs over its connections, replacement reserve apart",
        ),
        "opex_per_customer_month_with_reserve": _v(
            (opex5 + 12.0 * monthly) / c5 / 12.0 if c5 > 0 else None,
            "USD/connection/month",
            "with the replacement reserve",
        ),
        "levelised_cost_of_service": _v(
            lcos,
            "USD/kWh",
            f"all costs over the kWh sold, both discounted at {r:.1%} ({inp.discount_rate.note})",
            4,
        ),
        "replacement_reserve_year": _v(12.0 * monthly, "USD/year", "twelve monthly savings"),
        "lv_m": _v(q.lv_m, "m", "LV cable per circuit, block 7", 1),
    }
    reserve = {
        "monthly": _v(
            monthly, "USD/month", "the level monthly saving that funds every replacement"
        ),
        "yearly": _v(12.0 * monthly, "USD/year"),
        "savings_rate": params_in["savings_rate_real"].as_value(),
        "replacements_total": _v(sum(rep_by_year), "USD", "undiscounted"),
    }
    opex_ids = {
        "om_pv",
        "om_battery",
        "om_genset",
        "om_network",
        "insurance",
        "land_lease",
        "communication",
        "transport_opex",
        "collection_fees",
        "life_inverter",
        "life_meter",
        *ROLES,
    }
    used = sorted(priced | (opex_ids & set(cat)))
    snapshot = [
        {
            "id": rid,
            "item": cat[rid].item,
            "unit": cat[rid].unit,
            "low": cat[rid].low,
            "central": cat[rid].central,
            "high": cat[rid].high,
            "tag": cat[rid].tag.value,
            "resolved_from": {Tag.MEASURED: "user quote", Tag.USER: "user edit"}.get(
                cat[rid].tag, "global default"
            ),
            "source": cat[rid].source,
            "status": cat[rid].status,
            "note": cat[rid].edit_note,
        }
        for rid in used
    ]
    if q.cable_unpriced_m:
        warnings.append(
            "conductors without a catalogue row are not priced: "
            + ", ".join(f"{k} {v:,.0f} m" for k, v in sorted(q.cable_unpriced_m.items()))
        )
    notes += [
        "every unit cost is a placeholder of the catalogue unless the user entered a quote "
        "or an edit; no country or regional rows exist yet",
        "transport as a placeholder share of the hardware until tonnage along the AfTS-Db "
        "route prices it",
        "connection capital is spent in the year before its cohort first consumes; the "
        "network, generation and site in year 0",
        "replacements cost the component, its installation labour and its taxes again; "
        "none falls in the last year",
    ]
    if alloc:
        notes.append(f"soft costs and taxes add {alloc - 1:.1%} to the hardware")
    return CostResult(
        code_version=(
            # the irrigation points move a run that has them, which prints block8/30
            CODE_VERSION
            if inp.uncounted > 0
            else STAFF_OUTPUT_VERSION
            if q.hydro_bill or staffed
            else HELD_OUTPUT_VERSION
            if 0 < len(inp.kwh_sold_by_year) < horizon or 0 < len(inp.fuel_litres_by_year) < horizon
            else BIOMASS_HELD_OUTPUT_VERSION
            if (
                q.biomass_procurement != "committed"
                and 0 < len(q.biomass_fuel_usd_by_year) < horizon
                and (q.gasifier_kw > 0 or q.biogas_kw > 0)
            )
            else FUEL_OUTPUT_VERSION
            if q.biomass_fuel_usd_by_year and (q.gasifier_kw > 0 or q.biogas_kw > 0)
            else STORE_OUTPUT_VERSION
            if q.biomass_store_m2 > 0 and q.gasifier_kw > 0
            else WIND_INSTALLED_OUTPUT_VERSION
            if q.wind_kw > 0 and q.wind_usd_kw > 0
            else BIOMASS_OUTPUT_VERSION
            if q.gasifier_kw > 0 or q.biogas_kw > 0
            else WIND_OUTPUT_VERSION
            if q.wind_kw > 0
            else UNSELECTED_OUTPUT_VERSION
        ),
        site_id=inp.site_id,
        status=status,
        message=message,
        currency={
            "usd": "USD",
            "local": inp.currency,
            "fx_per_usd": fx,
            "fx_basis": inp.fx_basis,
            "local_note": local,
            "capex_total_local": round(capex_total * fx, 2) if fx else None,
        },
        operating_model=params_in["operating_model"].as_value(),
        taxes={
            "vat_rate": inp.taxes.vat,
            "import_duty_rate": inp.taxes.duty,
            "solar_exemption": inp.taxes.solar_exemption,
            "public_project_exempt": params_in["tax_exempt"].as_value(),
        },
        line_taxes=[
            {
                "line": rid,
                "hs_code": row.hs_code,
                "duty_rate": row.duty,
                "vat_rate": row.vat,
                "exempt": row.exempt,
                "basis": row.basis,
            }
            for rid, row in sorted(own.items())
            if rid in {ln.line for ln in lines}
        ],
        capex={
            "total": headlines["capex_total"],
            "by_group": capex_group,
            "by_year": [round(x, 2) for x in capex_by_year],
        },
        capex_lines=capex_lines,
        opex_lines=opex_lines,
        opex_by_year=opex_by_year,
        replacements=reps,
        reserve=reserve,
        headlines=headlines,
        shares=shares,
        benchmarks=list(BENCHMARKS),
        opex_split=opex_split,
        streams={
            "capex": [round(x, 2) for x in capex_by_year],
            "opex": opex_by_year,
            "replacement": [round(x, 2) for x in rep_by_year],
            "kwh_sold": [round(x, 3) for x in kwh],
            "connections": [0.0] + [round(float(x), 3) for x in conn],
        },
        catalogue=snapshot,
        warnings=warnings,
        notes=notes,
        parameters={
            # the local-content slider is an edit: unset or 0, it stays out
            **{
                k: v.as_value()
                for k, v in params_in.items()
                if (k != "local_content_share" or _local_share(p) > 0)
                and (k != "replacement_duty_hardware_only" or bool(v.value))
                # the same for these two switches
                and (k not in ("development_lines", "planner_tax_exempt") or bool(v.value))
            },
            **ageing.parameters(inp.asset_ageing),
        },
        protection_screen=screen,
    )
