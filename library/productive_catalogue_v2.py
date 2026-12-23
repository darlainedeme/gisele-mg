"""Build the productive-use catalogue v2.

    uv run --group library python library/productive_catalogue_v2.py

Writes three tables under `packages/data/src/gisele/data/tables/`, which
`gisele catalogue publish-tables` puts in the public bucket as versioned artefacts:

- `productive_activities_v2.csv`, one row per activity: its sector, value-chain group
  (the weight set), business-case model, seasonality and whether it is a
  pin-only anchor.
- `productive_catalogue_v2.csv`, one row per activity and parameter, in long form: low, central and
  high in the unit given, the source and the quality tag of the literature review (measured SSA,
  reported industry, other region, ASSUMPTION). Where the review's summary and one of
  its annexes disagree, the summary wins.
- `productive_shapes_v2.csv`, each activity's 24-hour shape (shares of the day's energy
  summing to one), generated once with RAMP from the activity's appliance set at its
  central values. RAMP is pinned (`rampdemand==0.5.2`, EUPL-1.2, Politecnico di Milano)
  in the `library` dependency group, and the seed of each activity is recorded in the
  table, so the shapes regenerate byte for byte and runs never call RAMP.

Nothing here reads a network or a key.
"""

from __future__ import annotations

import csv
import io
import random
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "packages/data/src/gisele/data/tables"
VERSION = "v2"
SEED = 20260929
RAMP_VERSION = "rampdemand 0.5.2"

MS, RI, OR, AS = "measured SSA", "reported industry", "other region", "ASSUMPTION"

# id, name, sector, value-chain group, business-case model, seasonality id,
# pin only (an anchor the user confirms)
ACTIVITIES: list[tuple[str, str, str, str, str, str, bool]] = [
    (
        "hammer_mill",
        "Hammer mill (maize, sorghum)",
        "agro-processing",
        "village",
        "mill",
        "staple_harvest",
        False,
    ),
    ("cassava_grater", "Cassava grater", "agro-processing", "village", "grater", "flat", False),
    ("rice_huller", "Rice huller", "agro-processing", "village", "huller", "rice_harvest", False),
    (
        "oil_expeller",
        "Oil expeller",
        "agro-processing",
        "surplus",
        "expeller",
        "oilseed_harvest",
        False,
    ),
    (
        "grain_dryer",
        "Grain or crop dryer",
        "agro-processing",
        "village",
        "service",
        "harvest_weeks",
        False,
    ),
    (
        "thresher_sheller",
        "Thresher or sheller",
        "agro-processing",
        "village",
        "sheller",
        "harvest_weeks",
        False,
    ),
    ("feed_mill", "Feed mill", "livestock and dairy", "surplus", "service", "flat", False),
    (
        "cold_room",
        "Cold room (walk-in)",
        "fishing and cold chain",
        "surplus",
        "cold_room",
        "fish_catch",
        False,
    ),
    ("ice_maker", "Ice maker", "fishing and cold chain", "surplus", "ice", "fish_catch", False),
    (
        "chest_freezer",
        "Chest freezer (fish, drinks)",
        "fishing and cold chain",
        "local",
        "service",
        "fish_catch",
        False,
    ),
    (
        "fish_dryer",
        "Electric fish dryer",
        "fishing and cold chain",
        "surplus",
        "service",
        "fish_catch",
        False,
    ),
    (
        "milk_chiller",
        "Milk chiller or bulk cooler",
        "livestock and dairy",
        "surplus",
        "milk",
        "milk_flush",
        False,
    ),
    ("egg_incubator", "Egg incubator", "livestock and dairy", "local", "service", "flat", False),
    (
        "poultry_brooder",
        "Poultry brooder",
        "livestock and dairy",
        "local",
        "service",
        "flat",
        False,
    ),
    (
        "irrigation_pump",
        "Irrigation pump",
        "irrigation",
        "surplus",
        "irrigation",
        "dry_season",
        False,
    ),
    ("water_kiosk", "Water kiosk", "water", "local", "water_kiosk", "dry_season", False),
    ("welding", "Welding and metalwork", "manufacturing", "local", "service", "flat", False),
    ("carpentry", "Carpentry workshop", "manufacturing", "local", "service", "flat", False),
    ("sawmill", "Sawmill", "manufacturing", "surplus", "service", "flat", False),
    ("brick_press", "Brick press (electric)", "manufacturing", "local", "service", "flat", False),
    ("soap_making", "Soap making", "manufacturing", "local", "service", "flat", False),
    ("bakery", "Bakery oven", "manufacturing", "local", "service", "flat", False),
    ("barber", "Barber", "trade and services", "local", "service", "flat", False),
    ("hair_salon", "Hair salon", "trade and services", "local", "service", "flat", False),
    ("tailoring", "Tailoring", "trade and services", "local", "service", "flat", False),
    ("phone_charging", "Phone charging", "digital", "local", "service", "flat", False),
    ("mobile_money", "Mobile-money agent", "digital", "local", "service", "flat", False),
    ("bar_restaurant", "Bar or restaurant", "hospitality", "local", "service", "flat", False),
    ("shop", "Shop (fridge, lighting)", "trade and services", "local", "service", "flat", False),
    ("agro_input_shop", "Agro-input shop", "trade and services", "local", "service", "flat", False),
    ("cinema_tv", "Cinema or TV hall", "hospitality", "local", "service", "flat", False),
    ("guest_house", "Guest house", "hospitality", "hospitality", "service", "flat", False),
    (
        "school_ict",
        "School ICT room",
        "public and community",
        "public",
        "public",
        "school_terms",
        False,
    ),
    (
        "vaccine_fridge",
        "Vaccine fridge (health post)",
        "public and community",
        "public",
        "public",
        "flat",
        False,
    ),
    (
        "street_lighting",
        "Street lighting",
        "public and community",
        "public",
        "public",
        "flat",
        False,
    ),
    ("telecom_tower", "Telecom tower (anchor)", "digital", "anchor", "anchor", "flat", False),
    ("mine_anchor", "Mine (anchor, user pin only)", "mining", "anchor", "anchor", "flat", True),
]

ROWS: list[tuple] = []


# Meticais of a past year to today's, then to US dollars: a price is carried to today's meticais
# with Mozambique's CPI (INE's index), then converted at today's exchange rate, and shown in
# meticais beside the dollars. Both from the World Bank's Global Economic Monitor
# (api.worldbank.org, source 15, last updated 8 Sept 2026, retrieved 29 Sept 2026): CPTOTNSXN, CPI,
# not seasonally adjusted (annual means of the monthly values for a past year), and DPANUSSPB, MZN
# per USD, period average. "Today" is the latest month with both: July 2026. INE's and Banco de
# Mocambique's own sites are not reachable from the build.
MOZ_CPI = {2014: 130.0633, 2015: 134.6934, 2017: 184.6295}
MOZ_CPI_TODAY = ("2026-07", 293.5022)
FX_TODAY = ("2026-07", 63.2424)
GEM = "World Bank Global Economic Monitor, CPTOTNSXN and DPANUSSPB, retrieved 29 Sept 2026"


def mzn_today(mzn: float, year: int) -> tuple[float, float, str]:
    """Meticais of `year` in today's meticais and today's US dollars, and the chain."""
    month, cpi_now = MOZ_CPI_TODAY
    ratio = cpi_now / MOZ_CPI[year]
    now = mzn * ratio
    usd = now / FX_TODAY[1]
    note = (
        f"MZN {mzn:g} ({year}) x Mozambique CPI {month}/{year} {ratio:.4f} = MZN {now:.2f} "
        f"({month}) / {FX_TODAY[1]:.2f} MZN per USD ({FX_TODAY[0]}) = USD {usd:.4f}"
    )
    return round(now, 2), round(usd, 4), note


def _mzn_row(act: str, param: str, mzn: tuple, year: int, unit: str, src: str, q: str) -> None:
    """Two rows: the amount in today's meticais and in today's US dollars, side by side, each saying
    where it came from."""
    conv = [mzn_today(m, year) if m != "" else ("", "", "") for m in mzn]
    month = MOZ_CPI_TODAY[0]
    chain = "; ".join(n for _, _, n in conv if n)
    note = f"{src}. Carried to {month}: {chain} ({GEM})"
    r(
        act,
        param.replace("_usd_", "_mzn_"),
        *(m for m, _, _n in conv),
        unit.replace("USD", f"MZN ({month})"),
        note,
        q,
    )
    r(act, param, *(u for _, u, _n in conv), unit.replace("USD", f"USD ({month})"), note, q)


def r(act: str, param: str, lo, c, hi, unit: str, src: str, q: str) -> None:
    ROWS.append((act, param, lo, c, hi, unit, src, q))


# ----------------------------------------------------------------------------- milling
m = "hammer_mill"
r(m, "rated_kw", 5, 7.5, 10, "kW", "HB22 Table 3.4 p.121", RI)
r(m, "throughput_kg_h", 120, 135, 150, "kg/h maize", "EFA21 Table 1; E4I20 Table 1", RI)
r(
    m,
    "sec_kwh_t",
    25,
    50,
    85,
    "kWh/t grain",
    "CrossBoundary 2024 p.14 and p.22; NREL/E4I 2018 Tables 7 and 9 (RMI24 metered 39.1)",
    MS,
)
r(m, "hours_day", 2, 4.3, 8, "h/day", "E4I20 Annex 2", RI)
r(
    m,
    "window",
    "",
    "07-13;15-19",
    "",
    "local time",
    "E4I20 (demand peaks before meals); RMI24 (measured peak at 17:00)",
    MS,
)
r(
    m,
    "duty_cycle",
    0.6,
    0.75,
    0.9,
    "fraction of rated",
    "ASSUMPTION: grain fed in batches",
    AS,
)
r(
    m,
    "days_year",
    250,
    300,
    312,
    "days/yr",
    "ASSUMPTION; NREL/E4I 24 to 26 days/month p.25",
    AS,
)
r(
    m,
    "capex_usd",
    700,
    1279,
    2000,
    "USD 2020 to 2023",
    "HB22 Table 3.4; RMI24 pilot; E4I20 Table 1",
    RI,
)
r(
    m,
    "lifetime_years",
    10,
    12,
    15,
    "years",
    "E4I20 Annex 2 (10); RMI20 appendix (15)",
    RI,
)
r(m, "payback_ref_months", 6, "", 12, "months", "HB22 Table 3.4 p.121 (the sanity range)", RI)
r(
    m,
    "offseason_factor",
    0.80,
    0.825,
    0.85,
    "share of the harvest months' throughput",
    "E4I20 Annex 2 seasonality factor 80 to 85%; harvest months from FEWS NET's Mozambique seasonal calendar",
    RI,
)
r(m, "labour_persons", 1, 1, 2, "persons", "E4I20 Annex 2; PRO13 Benin Table 21", RI)
r(
    m,
    "maturity",
    "",
    "emerging",
    "",
    "",
    "EFA21 Box 1; PURE26 p.26: diesel incumbent mature, electric on mini-grids emerging",
    RI,
)
r(m, "three_phase", "", "yes", "", "", "NREL18 Table 5", RI)
r(
    m,
    "fee_usd_kg",
    0.034,
    0.045,
    0.06,
    "USD/kg",
    "NREL/E4I 2018 Table 7 p.27, generic East Africa (Mozambique placeholder); low CrossBoundary 2024 p.15 Kenya",
    RI,
)
r(
    m,
    "observed_kg_day",
    50,
    100,
    240,
    "kg/day, annual average",
    "CrossBoundary 2024 p.15 and p.22, 25 Kenyan diesel mills",
    MS,
)
r(
    m,
    "households_per_mill",
    80,
    250,
    300,
    "households",
    "CrossBoundary 2024 p.4; PRODUSE Benin s4.1",
    MS,
)
r(
    m,
    "staple_t_per_household",
    0.25,
    0.36,
    0.45,
    "t/household/yr",
    "Tegemeo Policy Brief 23, Kenya",
    MS,
)
r(
    m,
    "share_mill_ground",
    0.3,
    0.5,
    0.74,
    "share",
    "ASSUMPTION for Mozambique; high is Kenya's 74% (Tegemeo 2015)",
    AS,
)
r(
    m,
    "share_processed_locally",
    0.2,
    0.4,
    0.6,
    "share of production",
    "ASSUMPTION; Farthing et al. 2023 SI Table SI-1",
    AS,
)
r(m, "catchment_km", 2, 3, 5, "km", "Barrett and Browne 1993 (30 minutes on foot)", MS)
r(
    m,
    "labour_share_revenue",
    "",
    0.05,
    "",
    "share of revenue",
    "CrossBoundary 2024 p.15",
    RI,
)
r(
    m,
    "maintenance_share_capex",
    "",
    0.02,
    "",
    "share of capex per year",
    "ASSUMPTION",
    AS,
)
r(
    m,
    "diesel_parity_usd_kwh",
    0.32,
    0.32,
    0.55,
    "USD/kWh",
    "Handbook p.124 (Jumeme); CrossBoundary 2021 p.21",
    RI,
)
r(
    m,
    "breakeven_tariff_ref_usd_kwh",
    "",
    0.38,
    "",
    "USD/kWh",
    "NREL/E4I 2018 Table 9 p.29",
    RI,
)
r(m, "export_max", "", 0.3, "", "share", "ASSUMPTION", AS)
r(m, "genset_probability", "", 0.9, "", "share", "CrossBoundary 2024 p.4", RI)
r(
    m,
    "diesel_l_day",
    "",
    2,
    "",
    "litres/day",
    "derived: 100 kg/day at 50 kg per litre, CrossBoundary 2024 p.5 and p.15",
    RI,
)

g = "cassava_grater"
r(g, "rated_kw", 3.7, 5, 7.5, "kW", "RMI20 appendix", RI)
r(g, "throughput_kg_h", 600, 1000, 3300, "kg/h fresh roots", "RMI20 appendix", RI)
r(
    g,
    "sec_kwh_t",
    4,
    8.5,
    12,
    "kWh/t fresh roots",
    "Olutayo et al. 2025; Esteves et al. 2019",
    OR,
)
r(
    g,
    "hours_day",
    1,
    2.5,
    4,
    "h/day",
    "RMI20 (2,500 kg/day at 1,000 kg/h); range ASSUMPTION",
    RI,
)
r(g, "window", "", "08-16", "", "local time", "ASSUMPTION: daytime batch", AS)
r(g, "duty_cycle", 0.5, 0.7, 0.9, "fraction", "ASSUMPTION", AS)
r(g, "days_year", 250, 300, 312, "days/yr", "ASSUMPTION, as the mill", AS)
r(g, "capex_usd", 1100, 1930, 3940, "USD 2020", "RMI20 appendix and Table 5", RI)
r(g, "lifetime_years", "", 15, "", "years", "RMI20 appendix", RI)
r(g, "payback_ref_months", 24, "", 38, "months", "RMI20 Table 5", RI)
r(g, "labour_persons", 2, 3, 5, "persons", "ASSUMPTION", AS)
r(g, "maturity", "", "emerging", "", "", "RMI20; RMI24", RI)
r(g, "three_phase", "", "yes", "", "", "RMI20 appendix", RI)
r(
    g,
    "fee_usd_kg",
    0.005,
    0.01,
    0.02,
    "USD/kg roots",
    "ASSUMPTION scaled from the maize fee",
    AS,
)
r(g, "share_processed_locally", 0.2, 0.4, 0.6, "share of production", "ASSUMPTION, as the mill", AS)
r(g, "catchment_km", 2, 3, 5, "km", "as the mill", MS)
r(
    g,
    "labour_share_revenue",
    "",
    0.05,
    "",
    "share of revenue",
    "as the mill (CrossBoundary 2024 p.15)",
    RI,
)
r(
    g,
    "maintenance_share_capex",
    "",
    0.02,
    "",
    "share of capex per year",
    "ASSUMPTION, as the mill",
    AS,
)
r(g, "export_max", "", 0.3, "", "share", "ASSUMPTION", AS)

h = "rice_huller"
r(
    h,
    "rated_kw",
    0.375,
    2.2,
    11.2,
    "kW",
    "A2EI20 (375 W); RMI24 pilot (2.2 kW); RMI20 (11.2 kW)",
    MS,
)
r(
    h,
    "throughput_kg_h",
    70,
    200,
    1000,
    "kg/h paddy",
    "A2EI20; RMI24 measured 200; RMI20",
    MS,
)
r(
    h,
    "sec_kwh_t",
    14,
    25,
    39,
    "kWh/t paddy",
    "Goyal et al. 2008 (India); RMI24 25 stated, 39 implied",
    MS,
)
r(h, "hours_day", 1, 3, 6, "h/day", "ASSUMPTION", AS)
r(h, "window", "", "08-17", "", "local time", "ASSUMPTION", AS)
r(h, "duty_cycle", 0.6, 0.75, 0.9, "fraction", "ASSUMPTION", AS)
r(
    h,
    "days_year",
    150,
    200,
    250,
    "days/yr",
    "ASSUMPTION: paddy stored, milling spread over 4 to 8 months",
    AS,
)
r(
    h,
    "capex_usd",
    500,
    1023,
    1800,
    "USD 2020 to 2022",
    "A2EI20; RMI24; RMI20 Table 5",
    MS,
)
r(h, "lifetime_years", 3, 15, 15, "years", "A2EI20; RMI20", RI)
r(
    h,
    "payback_ref_months",
    3,
    "",
    8,
    "months",
    "RMI24 (fee-for-service 0.25 yr); RMI20 (0.7 yr)",
    MS,
)
r(h, "labour_persons", 1, 2, 3, "persons", "ASSUMPTION", AS)
r(h, "maturity", "", "emerging", "", "", "RMI24; RMI20", RI)
r(
    h,
    "three_phase",
    "",
    "no",
    "",
    "",
    "yes above 5 kW, RMI20; the central 2.2 kW huller is single-phase",
    RI,
)
r(h, "fee_usd_kg", "", 0.019, "", "USD/kg paddy", "RMI24 (USD 1.35 per 70 kg bag)", MS)
r(
    h,
    "share_processed_locally",
    0.5,
    0.9,
    0.9,
    "share of production",
    "Farthing et al. 2023 SI 1.2 (90% of rice hulled)",
    RI,
)
r(h, "catchment_km", 2, 3, 5, "km", "as the mill", MS)
r(h, "labour_share_revenue", "", 0.05, "", "share of revenue", "as the mill", RI)
r(
    h,
    "maintenance_share_capex",
    "",
    0.02,
    "",
    "share of capex per year",
    "ASSUMPTION, as the mill",
    AS,
)
r(h, "export_max", "", 0.3, "", "share", "ASSUMPTION", AS)

o = "oil_expeller"
r(o, "rated_kw", 1.5, 6, 20, "kW", "A2EI20; HB22 Table 3.4 (6 kW); GIS24", RI)
r(o, "throughput_kg_h", 5, 28, 200, "kg seed/h", "A2EI20; FAR23 SI Table SI-4", RI)
r(
    o,
    "sec_kwh_t",
    50,
    80,
    150,
    "kWh/t seed",
    "ASSUMPTION derived from 6 kW at 40 to 100 kg/h (Hussain 2013; Ojomo 2011)",
    AS,
)
r(o, "hours_day", 4, 6, 8, "h/day", "GIS24 (unsourced); ASSUMPTION", AS)
r(o, "window", "", "08-17", "", "local time", "GIS24 08:20 to 16:40, unsourced", AS)
r(o, "duty_cycle", 0.7, 0.8, 0.9, "fraction", "ASSUMPTION", AS)
r(o, "days_year", 100, 150, 210, "days/yr", "ASSUMPTION: 4 to 7 months a year", AS)
r(o, "capex_usd", 800, 2000, 5000, "USD 2020 to 2022", "HB22 Table 3.4; A2EI20", RI)
r(o, "lifetime_years", 5, 10, 15, "years", "ASSUMPTION", AS)
r(o, "payback_ref_months", 3, "", 6, "months", "HB22 Table 3.4 p.121", RI)
r(o, "labour_persons", 1, 2, 3, "persons", "ASSUMPTION", AS)
r(o, "maturity", "", "emerging", "", "", "PURE26 p.26", RI)
r(o, "three_phase", "", "yes", "", "", "NREL18 Table 5", RI)
r(
    o,
    "toll_fee_usd_kg",
    "",
    0.065,
    "",
    "USD/kg seed",
    "A2EI20 (150 TZS/kg, Tanzania)",
    RI,
)
r(
    o,
    "oil_yield",
    0.20,
    0.30,
    0.35,
    "share of seed mass",
    "Lazaro et al. 2014 (Tanzania)",
    MS,
)
r(o, "cake_yield", 0.55, 0.64, 0.70, "share of seed mass", "HAPA/AGRA 2022 p.11", RI)
r(
    o,
    "seed_price_usd_kg",
    0.30,
    0.41,
    0.52,
    "USD/kg",
    "HAPA/AGRA 2022 p.13, Tanzania",
    MS,
)
r(
    o,
    "oil_price_usd_l",
    "",
    2.30,
    "",
    "USD/L",
    "FAO GIEWS FPMA, Uganda national average, Aug 2025 to Jul 2026",
    MS,
)
r(
    o,
    "cake_price_usd_kg",
    0.10,
    0.15,
    0.25,
    "USD/kg",
    "ASSUMPTION: no cake price in the annexes (gap)",
    AS,
)
r(o, "oil_density_kg_l", "", 0.92, "", "kg/L", "physics: vegetable oil at 20 C", RI)
r(
    o,
    "share_processed_locally",
    0.2,
    0.3,
    0.5,
    "share of production",
    "ASSUMPTION (prototype s1: oilseed pressed locally 0.30)",
    AS,
)
r(o, "catchment_km", 3, 5, 10, "km", "Farthing et al. 2023 p.6, a convention", AS)
r(o, "labour_share_revenue", "", 0.05, "", "share of revenue", "as the mill", RI)
r(
    o,
    "maintenance_share_capex",
    "",
    0.02,
    "",
    "share of capex per year",
    "ASSUMPTION, as the mill",
    AS,
)
r(o, "export_max", "", 0.5, "", "share", "ASSUMPTION", AS)

d = "grain_dryer"
r(
    d,
    "rated_kw",
    0.5,
    1,
    6,
    "kW",
    "A2EI20; NREL18 Table 5; HB22 Table 3.4 read as 1 to 6 kW",
    RI,
)
r(d, "hours_day", 6, 10, 16, "h/day", "ASSUMPTION", AS)
r(d, "window", "", "07-19", "", "local time", "ASSUMPTION: daylight drying, heater assisted", AS)
r(d, "duty_cycle", "", 0.5, "", "fraction", "A2EI20 (heater duty)", RI)
r(d, "days_year", 30, 60, 90, "days/yr", "ASSUMPTION: harvest weeks only", AS)
r(d, "capex_usd", 400, 1000, 5000, "USD 2020 to 2022", "A2EI20; HB22 Table 3.4", RI)
r(d, "lifetime_years", 5, 8, 10, "years", "ASSUMPTION", AS)
r(d, "payback_ref_months", 12, "", 18, "months", "HB22 Table 3.4", RI)
r(d, "labour_persons", "", 1, "", "persons", "ASSUMPTION", AS)
r(d, "maturity", "", "nascent", "", "", "PURE26 p.29", RI)
r(d, "three_phase", "", "no", "", "", "NREL18 Table 5", RI)

s = "thresher_sheller"
r(s, "rated_kw", 0.5, 1.8, 14, "kW", "A2EI20; RMI20; HB22 Table 3.4", RI)
r(
    s,
    "throughput_kg_h",
    90,
    400,
    3000,
    "kg grain/h",
    "A2EI20; RMI20; FAR23 SI Table 6",
    RI,
)
r(
    s,
    "sec_kwh_t",
    0.33,
    0.46,
    4.85,
    "kWh/t grain",
    "FAR23 Table 3 and SI Table 6: 206 to 3,000 kg/kWh, central 2,177",
    RI,
)
r(s, "hours_day", 1, 3, 8, "h/day", "ASSUMPTION", AS)
r(s, "window", "", "08-17", "", "local time", "ASSUMPTION", AS)
r(s, "duty_cycle", 0.6, 0.75, 0.9, "fraction", "ASSUMPTION, as the mill", AS)
r(
    s,
    "days_year",
    30,
    50,
    70,
    "days/yr",
    "ASSUMPTION: 4 to 10 harvest weeks per season",
    AS,
)
r(s, "capex_usd", 150, 750, 1000, "USD 2020 to 2022", "A2EI20; HB22 Table 3.4", RI)
r(s, "lifetime_years", 3, 7, 10, "years", "A2EI20; ASSUMPTION", AS)
r(s, "payback_ref_months", 3, "", 6, "months", "HB22 Table 3.4", RI)
r(s, "labour_persons", 1, 1.5, 2, "persons", "ASSUMPTION", AS)
r(s, "maturity", "", "emerging", "", "", "A2EI20", RI)
r(s, "three_phase", "", "no", "", "", "RMI20: no at 1.8 kW", RI)
r(
    s,
    "fee_usd_kg",
    "",
    0.0049,
    "",
    "USD/kg grain",
    "A2EI20 (USD 0.44 per 90 kg sack, Tanzania)",
    RI,
)
r(s, "share_processed_locally", 0.2, 0.4, 0.6, "share of production", "ASSUMPTION, as the mill", AS)
r(s, "catchment_km", 2, 3, 5, "km", "as the mill", MS)
r(s, "labour_share_revenue", "", 0.05, "", "share of revenue", "as the mill", RI)
r(
    s,
    "maintenance_share_capex",
    "",
    0.02,
    "",
    "share of capex per year",
    "ASSUMPTION, as the mill",
    AS,
)
r(s, "export_max", "", 0.05, "", "share", "ASSUMPTION: a service", AS)

f = "feed_mill"
r(
    f,
    "rated_kw",
    7.5,
    11,
    22,
    "kW",
    "RMI20 (18.6 kW multipurpose mill); ASSUMPTION for the mixer",
    AS,
)
r(f, "throughput_kg_h", 200, 500, 2000, "kg/h", "RMI20; ASSUMPTION central", AS)
r(f, "hours_day", 2, 4, 8, "h/day", "ASSUMPTION", AS)
r(f, "window", "", "08-16", "", "local time", "ASSUMPTION", AS)
r(f, "duty_cycle", 0.6, 0.75, 0.9, "fraction", "ASSUMPTION, as the mill", AS)
r(f, "days_year", 150, 250, 300, "days/yr", "ASSUMPTION", AS)
r(f, "capex_usd", 2000, 6000, 15000, "USD", "ASSUMPTION", AS)
r(f, "lifetime_years", 10, 12, 15, "years", "ASSUMPTION", AS)
r(
    f,
    "payback_ref_months",
    6,
    "",
    24,
    "months",
    "ASSUMPTION anchored on HB22 hammer mill",
    AS,
)
r(f, "labour_persons", 2, 3, 4, "persons", "ASSUMPTION", AS)
r(f, "maturity", "", "emerging", "", "", "ASSUMPTION", AS)
r(f, "three_phase", "", "yes", "", "", "NREL18 Table 5", RI)

# ----------------------------------------------------------------------- cold chain
k = "cold_room"
r(
    k,
    "rated_kw",
    1.5,
    3,
    7,
    "kW electrical",
    "ASSUMPTION consistent with 34 kWh/day on a 3 kW input; monoblocs 1.5 to 22 kW cooling, IIR23",
    AS,
)
r(
    k,
    "daily_kwh",
    20,
    34,
    48,
    "kWh/day",
    "RMI24 measured average (34); IIR23 worked example (48)",
    MS,
)
r(k, "storage_t", 0.5, 3, 10, "t", "IIR23; RMI24; SDZ21", RI)
r(
    k,
    "sec_kwh_t_day",
    3,
    5,
    8,
    "kWh per t stored per day",
    "IIR23 Table 5.6 over an assumed 5 t load",
    RI,
)
r(
    k,
    "window",
    "",
    "00-24;09-17",
    "",
    "local time",
    "24 h load, compressor shifted to 09:00 to 17:00 on solar mini-grids, RMI24",
    MS,
)
r(k, "duty_cycle", 0.4, 0.5, 0.7, "fraction of rated over 24 h", "ASSUMPTION", AS)
r(k, "days_year", 300, 365, 365, "days/yr", "ASSUMPTION", AS)
r(k, "capex_usd", 10000, 27094, 40000, "USD 2021 to 2023", "SDZ21; RMI24 3 t unit", MS)
r(k, "lifetime_years", 10, 12, 15, "years", "ASSUMPTION", AS)
r(
    k,
    "payback_ref_months",
    54,
    "",
    120,
    "months",
    "RMI24 (7.83 yr at 8%, 4.5 yr at 45%); SDZ21",
    MS,
)
r(
    k,
    "fee_usd_kg_day",
    0.005,
    0.013,
    0.034,
    "USD per kg per day",
    "SDZ21 Table 1; IIR23 ColdHubs; RMI24",
    MS,
)
r(
    k,
    "utilisation",
    0.08,
    0.3,
    0.45,
    "share of capacity",
    "RMI24 (8% measured, 45% modelled); central ASSUMPTION",
    MS,
)
r(k, "days_held", 1, 3, 7, "days", "ASSUMPTION", AS)
r(k, "labour_persons", 2, 2, 29, "persons", "IIR23 ColdHubs; RMI24", MS)
r(k, "maturity", "", "nascent", "", "", "PURE26 p.29", RI)
r(k, "three_phase", "", "no", "", "", "ASSUMPTION: single-phase at 3 t", AS)
r(k, "maintenance_share_capex", "", 0.02, "", "share of capex per year", "ASSUMPTION", AS)
r(k, "export_max", "", 0.9, "", "share", "ASSUMPTION: fish at a gazetted site", AS)

i = "ice_maker"
# Each level is one machine (the old central paired HB22's USD 1,000 with a 1,000 kg a day capacity
# from the table's note; HB22's own revenue after payback, USD 146 a month, is about 40 kg a day
# sold at USD 0.12, a small unit's price)
ICE_PLACEHOLDER = (
    "PLACEHOLDER, not a source: a vendor listing, unverified, needs an installed-cost source "
    "(docs/parameters.md). A 1,000 kg a day, 4.5 kW machine listed at USD 6,700 ex-works, "
    "carried to a landed cost with a default factor of 1.35 for freight, import duty and VAT, "
    "tagged default; installation and an insulated ice store are not in it"
)
ICE_EX_WORKS, ICE_LANDED_FACTOR = 6700.0, 1.35
r(
    i,
    "rated_kw",
    0.18,
    4.5,
    4.5,
    "kW",
    f"low: NREL18 Table 6, a 90 L freezer making 25 kg a day (180 W); central and high: {ICE_PLACEHOLDER}",
    AS,
)
r(
    i,
    "capacity_kg_day",
    25,
    1000,
    1000,
    "kg ice/day",
    f"low: NREL18 Table 6; central and high: {ICE_PLACEHOLDER}",
    AS,
)
r(
    i,
    "sec_kwh_t",
    55,
    85,
    140,
    "kWh/t ice",
    "Myers 1981 FAO Fish. Circ. 735 s.4 Table 8; high from HB22",
    RI,
)
r(i, "hours_day", "", 24, "", "h/day", "NREL18 Table 6", RI)
r(i, "window", "", "00-24", "", "local time", "NREL18 Table 6", RI)
r(i, "duty_cycle", 0.6, 0.8, 1.0, "fraction", "ASSUMPTION", AS)
r(i, "days_year", "", 300, "", "days/yr", "NREL18 Table 6 (25 days/month)", RI)
r(
    i,
    "capex_usd",
    200,
    round(ICE_EX_WORKS * ICE_LANDED_FACTOR),
    round(ICE_EX_WORKS * ICE_LANDED_FACTOR),
    "USD",
    f"low: NREL18 Table 6, USD 200 for the 25 kg a day freezer; central and high: {ICE_PLACEHOLDER}. HB22 Table 3.4's USD 500 to 1,500 is dropped: its revenue after payback (USD 146 a month) is about 40 kg a day at USD 0.12, a small unit, not a 1,000 kg a day machine",
    AS,
)
r(i, "lifetime_years", 8, 10, 12, "years", "ASSUMPTION", AS)
r(i, "payback_ref_months", 6, "", 12, "months", "HB22 Table 3.4", RI)
r(
    i,
    "ice_price_usd_kg",
    0.05,
    0.12,
    0.20,
    "USD/kg",
    "NREL/E4I 2018 p.24; Uganda Radio Network 2015; central ASSUMPTION",
    RI,
)
r(i, "ice_per_kg_fish", 0.34, 1.0, 1.5, "kg ice/kg fish", "Myers 1981 s.6", RI)
r(i, "labour_persons", 1, 1, 2, "persons", "ASSUMPTION", AS)
r(i, "maturity", "", "nascent", "", "", "PURE26 p.29", RI)
r(i, "three_phase", "", "yes", "", "", "default rule, 4 to 6 kW", RI)
r(i, "labour_share_revenue", "", 0.05, "", "share of revenue", "ASSUMPTION, as the mill", AS)
r(i, "maintenance_share_capex", "", 0.02, "", "share of capex per year", "ASSUMPTION", AS)
r(i, "export_max", "", 0.9, "", "share", "ASSUMPTION", AS)

z = "chest_freezer"
r(z, "rated_kw", 0.06, 0.1, 0.2, "kW", "LUK21 Table 1; HB22 Table 3.4", MS)
r(
    z,
    "daily_kwh",
    0.74,
    1.25,
    2.5,
    "kWh/day",
    "EFA18 (0.74 at 32 C, 1.25 at 43 C); high ASSUMPTION",
    RI,
)
r(z, "window", "", "00-24", "", "local time", "physics", RI)
r(z, "duty_cycle", 0.3, 0.45, 0.6, "fraction", "ASSUMPTION", AS)
r(
    z,
    "capex_usd",
    150,
    207,
    800,
    "USD 2018 to 2022",
    "HB22 Table 3.4; LUK21 fn.9; EFA18",
    MS,
)
r(z, "lifetime_years", 5, 8, 10, "years", "ASSUMPTION", AS)
r(z, "payback_ref_months", 1, "", 3, "months", "HB22 Table 3.4 (fridge for cold drinks)", RI)
r(z, "labour_persons", 0, 1, 1, "persons", "ASSUMPTION", AS)
r(z, "maturity", "", "emerging", "", "", "PURE26 p.29", RI)
r(z, "three_phase", "", "no", "", "", "NREL18 Table 3", RI)
r(
    z,
    "revenue_usd_month",
    "",
    110,
    "",
    "USD/month",
    "NREL/E4I 2018 Table 6 p.25 (90 L freezer, ice and cold drinks)",
    RI,
)

y = "fish_dryer"
r(y, "rated_kw", 0.5, 1, 3, "kW", "A2EI20; high ASSUMPTION", RI)
r(
    y,
    "sec_kwh_kg",
    0.3,
    0.9,
    1.5,
    "kWh per kg fresh fish",
    "ASSUMPTION from latent heat and dryer efficiency",
    AS,
)
r(y, "hours_day", 6, 8, 10, "h/day", "ASSUMPTION: solar hours", AS)
r(y, "window", "", "08-18", "", "local time", "ASSUMPTION", AS)
r(y, "duty_cycle", "", 0.5, "", "fraction", "A2EI20 (heater duty)", RI)
r(y, "days_year", 100, 150, 250, "days/yr", "ASSUMPTION: catch season", AS)
r(y, "capex_usd", 400, 1500, 5000, "USD", "A2EI20; HB22 Table 3.4 crop dryer", RI)
r(y, "lifetime_years", 5, 8, 10, "years", "ASSUMPTION", AS)
r(
    y,
    "payback_ref_months",
    12,
    "",
    36,
    "months",
    "ASSUMPTION anchored on HB22 crop dryer",
    AS,
)
r(y, "labour_persons", 1, 2, 3, "persons", "ASSUMPTION", AS)
r(y, "maturity", "", "nascent", "", "", "ASSUMPTION; no SSA data found", AS)
r(y, "three_phase", "", "no", "", "", "default rule", AS)

# ----------------------------------------------------------------------- livestock
c = "milk_chiller"
r(c, "rated_kw", 0.8, 3, 7.5, "kW", "NREL18 Table 5; high ASSUMPTION", RI)
r(
    c,
    "capacity_l_day",
    200,
    1000,
    5000,
    "litres/day",
    "ASSUMPTION; 200 L/day is Muzzamal 2017 as cited by Farthing; vendor tanks 500 to 5,000 L",
    AS,
)
r(
    c,
    "sec_kwh_l",
    0.024,
    0.038,
    0.05,
    "kWh/L",
    "FAR23 eq.4 (0.024); FAO APH Paper 39 (0.035 to 0.040); high ASSUMPTION",
    RI,
)
r(
    c,
    "window",
    "",
    "07-11;17-20;00-24",
    "",
    "local time",
    "FAR23 (chill within 2 h, then hold); FOS15",
    RI,
)
r(c, "duty_cycle", 0.3, 0.5, 0.7, "fraction over 24 h", "ASSUMPTION", AS)
r(c, "days_year", "", 365, "", "days/yr", "milk every day", RI)
r(
    c,
    "capex_usd",
    8000,
    20000,
    40000,
    "USD, 1,000 to 5,000 L tank",
    "ASSUMPTION: no verified SSA price, flagged as a gap",
    AS,
)
r(c, "lifetime_years", 10, 15, 20, "years", "ASSUMPTION", AS)
r(
    c,
    "payback_ref_months",
    12,
    "",
    36,
    "months",
    "FOS15 (farm cooler return 1 to 3 years)",
    MS,
)
r(c, "labour_persons", 1, 2, 3, "persons", "ASSUMPTION", AS)
r(c, "maturity", "", "emerging", "", "", "PURE26 p.29", RI)
r(c, "three_phase", "", "yes", "", "", "ASSUMPTION: above about 1,000 L", AS)
r(
    c,
    "yield_l_cow_day",
    1.3,
    1.6,
    5.0,
    "L/cow in milk/day",
    "indigenous 1.3 to 1.8, crossbred 3 to 8; high is the crossbred central",
    MS,
)
r(c, "share_cows_in_milk", 0.10, 0.18, 0.25, "share of cattle head", "ASSUMPTION", AS)
r(
    c,
    "share_marketed",
    0.1,
    0.3,
    0.7,
    "share of production",
    "Ndambi 2007; Nakiganda 2017",
    MS,
)
r(c, "share_to_centre", 0.2, 0.3, 0.5, "share of marketed milk", "ASSUMPTION", AS)
r(
    c,
    "loss_avoided",
    0.05,
    0.15,
    0.30,
    "share of marketed milk",
    "ZEF WP 172; low and central ASSUMPTION",
    RI,
)
r(c, "price_uplift", 0.0, 0.05, 0.15, "share of farmgate price", "ASSUMPTION", AS)
r(c, "farmgate_usd_l", 0.07, 0.29, 0.57, "USD/L", "Nakiganda 2017, Uganda", MS)
r(
    c,
    "catchment_km",
    3,
    5,
    10,
    "km",
    "Draaijer 2002 (collect within four hours); radii ASSUMPTION",
    AS,
)
r(c, "maintenance_share_capex", "", 0.02, "", "share of capex per year", "ASSUMPTION", AS)
r(c, "export_max", "", 0.8, "", "share", "ASSUMPTION", AS)

e = "egg_incubator"
r(
    e,
    "rated_kw",
    0.06,
    0.1,
    0.16,
    "kW",
    "LUK21 Table 1; NREL18 Table 12; HB22 Table 3.4 read as 80 to 160 W",
    MS,
)
r(e, "daily_kwh", "", 2.4, "", "kWh/day per 100 eggs", "NREL18 Table 12", RI)
r(e, "window", "", "00-24", "", "local time", "NREL18 Table 12; FAR23 Fig.2", RI)
r(e, "duty_cycle", 0.4, 0.6, 1.0, "fraction", "ASSUMPTION", AS)
r(
    e,
    "capex_usd",
    50,
    122,
    500,
    "USD 2018 to 2022",
    "HB22 Table 3.4; NREL18 Table 12",
    RI,
)
r(e, "lifetime_years", 3, 5, 8, "years", "ASSUMPTION", AS)
r(e, "payback_ref_months", 1, "", 3, "months", "HB22 Table 3.4", RI)
r(e, "labour_persons", "", 0.5, "", "persons (part time)", "ASSUMPTION", AS)
r(e, "maturity", "", "emerging", "", "", "PURE26 p.29", RI)
r(e, "three_phase", "", "no", "", "", "NREL18 Table 5", RI)
r(e, "revenue_usd_month", "", 125, "", "USD/month", "NREL/E4I 2018 Table 12 p.31", RI)

b = "poultry_brooder"
r(b, "rated_kw", 0.1, 0.25, 1.0, "kW", "ASSUMPTION", AS)
r(b, "hours_day", 12, 24, 24, "h/day", "ASSUMPTION", AS)
r(b, "window", "", "00-24", "", "local time", "ASSUMPTION", AS)
r(b, "duty_cycle", 0.5, 0.8, 1.0, "fraction", "ASSUMPTION", AS)
r(
    b,
    "days_year",
    120,
    180,
    240,
    "days/yr",
    "ASSUMPTION: 2 to 4 weeks per batch, several batches",
    AS,
)
r(b, "capex_usd", 20, 60, 300, "USD", "ASSUMPTION", AS)
r(b, "lifetime_years", 1, 3, 5, "years", "ASSUMPTION", AS)
r(b, "payback_ref_months", 1, "", 6, "months", "ASSUMPTION", AS)
r(b, "labour_persons", "", 0.5, "", "persons (part time)", "ASSUMPTION", AS)
r(b, "maturity", "", "mature", "", "", "ASSUMPTION", AS)
r(b, "three_phase", "", "no", "", "", "default rule", AS)

# ---------------------------------------------------------------------------- water
p = "irrigation_pump"
r(p, "rated_kw", 0.075, 0.75, 3.7, "kW", "SWP19; FAR23; HB22 Table 3.4", RI)
r(p, "flow_m3_h", 2.5, 5.4, 31, "m3/h", "SARR21; FAR23", RI)
r(p, "area_ha_per_pump", 0.4, 0.6, 1.9, "ha", "SWP19; FAR23; SARR21", RI)
r(
    p,
    "water_m3_ha_day",
    40,
    50,
    70,
    "m3/ha/day",
    "Burney et al. 2010 (Benin, measured 50); range FAO-56",
    MS,
)
r(p, "head_m", 5, 10, 30, "m", "Burney 2010; Diarra 2021; Sakouvogui 2024", MS)
r(p, "wire_to_water", 0.25, 0.4, 0.55, "fraction", "ASSUMPTION", AS)
r(p, "hours_day", 4, 6, 8, "h/day", "FAR23 (6 h/day)", RI)
r(
    p,
    "window",
    "",
    "08-12;13-17",
    "",
    "local time",
    "FAR23 Fig.2, 08:00 to 17:00 with a midday dip",
    RI,
)
r(p, "duty_cycle", 0.8, 0.9, 1.0, "fraction", "ASSUMPTION", AS)
r(p, "days_year", 90, 150, 210, "days/yr", "ASSUMPTION: dry season and rainy-season gaps", AS)
r(p, "capex_usd", 200, 700, 3500, "USD 2019 to 2022", "HB22 Table 3.4; SWP19", RI)
r(p, "lifetime_years", 5, 8, 15, "years", "ASSUMPTION", AS)
r(p, "payback_ref_months", 3, "", 6, "months", "HB22 Table 3.4", RI)
r(
    p,
    "net_margin_usd_ha_yr",
    500,
    2000,
    20000,
    "USD/ha/yr",
    "high Burney 2010; low and central ASSUMPTION",
    AS,
)
r(p, "share_irrigated", 0.05, 0.1, 0.2, "share of qualifying cropland", "ASSUMPTION", AS)
r(p, "labour_persons", "", 1, "", "persons per farm", "ASSUMPTION", AS)
r(p, "maturity", "", "mature", "", "", "PURE26 p.8 and p.25", RI)
r(
    p,
    "three_phase",
    "",
    "no",
    "",
    "",
    "yes above 1 to 2 kW, NREL18 Table 5; the central 0.75 kW pump is single-phase",
    RI,
)
r(p, "maintenance_share_capex", "", 0.02, "", "share of capex per year", "ASSUMPTION", AS)
r(p, "export_max", "", 0.5, "", "share", "ASSUMPTION: horticulture", AS)

w = "water_kiosk"
r(w, "rated_kw", 0.5, 1.5, 3, "kW", "GIS24 (unsourced); ASSUMPTION", AS)
r(w, "capacity_m3_day", 1, 5, 20, "m3/day", "RICH09; ASSUMPTION", AS)
r(
    w,
    "sec_treatment_kwh_m3",
    0.15,
    0.22,
    0.4,
    "kWh/m3",
    "NREL/E4I 2018 Table 13 p.32 (UF kiosk)",
    RI,
)
r(w, "head_m", 5, 10, 30, "m", "as the irrigation pump", MS)
r(w, "wire_to_water", 0.25, 0.4, 0.55, "fraction", "ASSUMPTION", AS)
r(w, "hours_day", 3, 6, 10, "h/day", "ASSUMPTION", AS)
r(w, "window", "", "08-16", "", "local time", "ASSUMPTION: fill the tank in daylight", AS)
r(w, "duty_cycle", 0.6, 0.8, 1.0, "fraction", "ASSUMPTION", AS)
r(w, "days_year", "", 365, "", "days/yr", "water every day", AS)
r(w, "capex_usd", 3000, 10000, 30000, "USD", "ASSUMPTION", AS)
r(w, "lifetime_years", 8, 10, 15, "years", "ASSUMPTION", AS)
r(w, "payback_ref_months", 24, "", 96, "months", "ASSUMPTION", AS)
r(
    w,
    "lpcd",
    8,
    15,
    20,
    "L/person/day",
    "measured rural use: Mellor 2012 (15.4, Uganda), Kithuki 2021 (13.3, Kitui), Sugita 2006 (7.87, Mbale); the central 15 is also the Sphere Handbook 2018 minimum, water supply standard 2.1 (at least 15 L per person per day for drinking and domestic hygiene)",
    MS,
)
r(
    w,
    "share_buying",
    0.1,
    0.2,
    0.4,
    "share of households",
    "ASSUMPTION: the share of households that buy their water at a kiosk; no source for rural Mozambique (sourced, or tagged default)",
    AS,
)
_mzn_row(
    w,
    "price_usd_20l",
    (0.44, 1.1, 1.55),
    2014,
    "USD per 20 L",
    "URBAN PROXY for a rural kiosk. Price year 2014: World Bank (2018), Findings of the Mozambique Water Supply, Sanitation, and Hygiene Poverty Diagnostic, p.58 (PDF p.68), citing Jimenez-Redal, Parker and Jeffrey (2014), mostly FIPAG urban standpipe and resale data from peri-urban Maputo: low the regulator's tariff, MZN 22/m3, MZN 0.44 per 20 L; central standpipes, MZN 50 to 60/m3, MZN 1.1 per 20 L; high neighbourhood resale, MZN 75 to 80/m3, MZN 1.55 per 20 L",
    MS,
)
r(
    w,
    "bill_cap_share",
    "",
    0.03,
    "",
    "share of household spending",
    "UNDP Human Development Report 2006: water should cost no more than 3% of household income; tagged default",
    AS,
)
# PIP's median consumption per person (IOF 2022, 1.3501 USD 2017 PPP a day, the `pip-quantiles@v1`
# table the wealth step reads) in 2017 meticais a month, times the catalogue's persons per household. PIP is the
# right base: the WASH diagnostic's MZN 6,924 was IOF 2014/15's national mean, urban households in
# it, twice the median
PIP_MEDIAN_USD_PPP_DAY = 1.3501
PIP_PPP = 21.988
PIP_MZN_2017_PERSON_MONTH = PIP_MEDIAN_USD_PPP_DAY * PIP_PPP * 365.25 / 12
_mzn_row(
    w,
    "household_spending_usd_month",
    ("", round(PIP_MZN_2017_PERSON_MONTH * 4.4, 2), ""),
    2017,
    "USD per household per month",
    "World Bank PIP, release 20260922_2017_01_02_PROD, Mozambique IOF 2022, consumption: the median person's 1.3501 USD 2017 PPP a day (pip-quantiles@v1, as the wealth step reads it) times PIP's PPP factor 21.988 MZN per dollar and 365.25 / 12 days, in 2017 meticais, times 4.4 persons per household (_common.persons_per_household); the national median household, tagged default until 0b's site median household",
    MS,
)
r(w, "labour_persons", 1, 1, 2, "persons", "ASSUMPTION", AS)
r(w, "labour_share_revenue", "", 0.1, "", "share of revenue", "ASSUMPTION", AS)
r(
    w,
    "maintenance_share_capex",
    "",
    0.03,
    "",
    "share of capex per year",
    "ASSUMPTION: membranes 2 to 5 years",
    AS,
)
r(w, "maturity", "", "emerging", "", "", "ASSUMPTION", AS)
r(w, "three_phase", "", "no", "", "", "default rule", AS)
r(w, "export_max", "", 0.0, "", "share", "a local service", AS)


# ----------------------------------------------------------------- services (use only)
def service(
    act,
    rated,
    hours,
    window,
    duty,
    capex,
    lifetime,
    payback,
    labour,
    maturity,
    three,
    kwh_month=None,
    daily=None,
    extra=(),
):
    r(act, "rated_kw", *rated)
    if hours:
        r(act, "hours_day", *hours)
    r(act, "window", "", window[0], "", "local time", window[1], window[2])
    if duty:
        r(act, "duty_cycle", *duty)
    r(act, "capex_usd", *capex)
    r(act, "lifetime_years", *lifetime)
    r(act, "payback_ref_months", *payback)
    r(act, "labour_persons", *labour)
    r(act, "maturity", "", maturity[0], "", "", maturity[1], maturity[2])
    r(act, "three_phase", "", three[0], "", "", three[1], three[2])
    if kwh_month:
        r(act, "kwh_month_observed", *kwh_month)
    if daily:
        r(act, "daily_kwh", *daily)
    for x in extra:
        r(act, *x)


service(
    "welding",
    (1.04, 3.5, 7.5, "kW", "NREL18 Table 4; HB22 Table 3.4; LUK21 Table 1", RI),
    (1, 3, 5, "h/day arc-on", "ASSUMPTION consistent with PRO13", AS),
    ("08-18", "ASSUMPTION", AS),
    (0.2, 0.35, 0.6, "fraction", "ASSUMPTION", AS),
    (200, 250, 1000, "USD 2022", "HB22 Table 3.4", RI),
    (5, 7, 10, "years", "ASSUMPTION", AS),
    (6, "", 12, "months", "HB22 Table 3.4", RI),
    (1, 2, 3, "persons", "PRO13 Benin Table 21", MS),
    ("mature", "PRO13", MS),
    ("yes", "NREL18 Table 4; single-phase inverters common below 4 kW", RI),
    kwh_month=("", 227, "", "kWh/month", "PRO13 Benin Table 20 p.61", MS),
    extra=[("bill_usd_month", "", 45, "", "USD/month", "PRO13 Table 20 (20,000 FCFA)", MS)],
)
service(
    "carpentry",
    (1, 2.5, 3, "kW", "NREL18 Tables 4 and 11; HB22 Table 3.4", RI),
    (4, 6, 10, "h/day", "NREL18 Table 11", RI),
    ("08-17", "ASSUMPTION", AS),
    (0.3, 0.5, 1.0, "fraction", "ASSUMPTION", AS),
    (500, 1500, 3500, "USD 2018 to 2022", "HB22 Table 3.4; NREL18 Table 11", RI),
    (5, 7, 10, "years", "ASSUMPTION", AS),
    (3, "", 15, "months", "HB22 Table 3.4; NREL18 Table 11", RI),
    (1, 2, 3, "persons", "PRO13 Benin Table 21", MS),
    ("mature", "PRO13 Uganda", MS),
    ("yes", "NREL18 Table 4: table saw three-phase", RI),
    kwh_month=(
        15,
        18,
        450,
        "kWh/month",
        "PRO13 Table 20 (15, lighting only); NREL/E4I Table 11 p.30 (18); the high end reads the same table as 15 kWh/day (450 a month)",
        MS,
    ),
    extra=[
        (
            "revenue_usd_month",
            "",
            245,
            "",
            "USD/month",
            "NREL/E4I 2018 Table 11 p.30",
            RI,
        )
    ],
)
service(
    "sawmill",
    (
        1.5,
        7.5,
        22,
        "kW",
        "HB22 Table 3.4 (small bench unit); central and high ASSUMPTION",
        AS,
    ),
    (3, 5, 8, "h/day", "ASSUMPTION consistent with PRO13", AS),
    ("08-17", "ASSUMPTION", AS),
    (0.4, 0.6, 0.8, "fraction", "ASSUMPTION", AS),
    (500, 5000, 15000, "USD", "HB22 Table 3.4; ASSUMPTION", AS),
    (10, 12, 15, "years", "ASSUMPTION", AS),
    (12, "", 24, "months", "HB22 Table 3.4", RI),
    (2, 4, 6, "persons", "ASSUMPTION", AS),
    ("mature", "PRO13 Benin", MS),
    ("yes", "default rule", AS),
    kwh_month=(570, 855, 1140, "kWh/month", "PRO13 Benin, two sawmills", MS),
)
service(
    "brick_press",
    ("", 9, "", "kW", "HB22 Table 3.4 (C-brick maker)", RI),
    (4, 6, 8, "h/day", "ASSUMPTION", AS),
    ("08-16", "ASSUMPTION", AS),
    (0.5, 0.7, 0.9, "fraction", "ASSUMPTION", AS),
    (2000, 3500, 5000, "USD 2022", "HB22 Table 3.4", RI),
    (8, 10, 12, "years", "ASSUMPTION", AS),
    (3, "", 6, "months", "HB22 Table 3.4", RI),
    (3, 4, 6, "persons", "ASSUMPTION", AS),
    ("emerging", "ASSUMPTION", AS),
    ("yes", "default rule", RI),
)
service(
    "soap_making",
    (0.5, 1, 3, "kW", "ASSUMPTION: no source found", AS),
    (2, 4, 6, "h/day", "ASSUMPTION", AS),
    ("08-16", "ASSUMPTION", AS),
    (0.5, 0.7, 0.9, "fraction", "ASSUMPTION", AS),
    (300, 1000, 3000, "USD", "ASSUMPTION", AS),
    (5, 7, 10, "years", "ASSUMPTION", AS),
    (3, "", 12, "months", "ASSUMPTION", AS),
    (2, 3, 5, "persons", "ASSUMPTION", AS),
    ("nascent", "ASSUMPTION", AS),
    ("no", "default rule", AS),
)
service(
    "bakery",
    (1, 3, 5, "kW", "NREL18 Table 3; HB22 Table 3.4; GIS24", RI),
    (3, 5, 8, "h/day", "GIS24; ASSUMPTION", AS),
    (
        "04-10",
        "ASSUMPTION: bread baked before morning sales; GIS24's 00:00 to 08:00 replaced",
        AS,
    ),
    (0.5, 0.6, 0.8, "fraction", "ASSUMPTION", AS),
    (1000, 3500, 6500, "USD 2022", "HB22 Table 3.4 (biscuit maker); low ASSUMPTION", RI),
    (8, 10, 12, "years", "ASSUMPTION", AS),
    (6, "", 12, "months", "HB22 Table 3.4 (biscuit maker)", RI),
    (2, 3, 5, "persons", "ASSUMPTION", AS),
    ("emerging", "ASSUMPTION", AS),
    ("yes", "NREL18 Table 3: above about 3 kW", RI),
)
service(
    "barber",
    (
        0.06,
        0.15,
        0.3,
        "kW",
        "2 clippers at 11 W (LUK21 Table 1), 2 LED lights, TV or radio, phone charging: the set is ASSUMPTION",
        AS,
    ),
    (6, 9, 12, "h/day", "ASSUMPTION", AS),
    ("10-21", "ASSUMPTION; PRO13 (service firms work after sunset)", AS),
    (0.3, 0.5, 0.7, "fraction", "ASSUMPTION", AS),
    (15, 30, 100, "USD 2022", "HB22 Table 3.4 (clipper)", RI),
    (1, 2, 3, "years", "ASSUMPTION", AS),
    (1, "", 3, "months", "HB22 Table 3.4", RI),
    (1, 1, 2, "persons", "ASSUMPTION", AS),
    ("mature", "PURE26 p.26", RI),
    ("no", "NREL18 Table 3", RI),
)
service(
    "hair_salon",
    (0.5, 1.5, 2.5, "kW per dryer", "NREL18 Table 3; HB22 Table 3.4", RI),
    (1, 2, 4, "h/day dryer on", "ASSUMPTION", AS),
    ("09-20", "ASSUMPTION", AS),
    (0.3, 0.5, 0.8, "fraction", "ASSUMPTION", AS),
    (40, 50, 60, "USD 2022 per dryer", "HB22 Table 3.4", RI),
    (1, 2, 4, "years", "ASSUMPTION", AS),
    (1, "", 3, "months", "HB22 Table 3.4", RI),
    (1, 2, 3, "persons", "ASSUMPTION", AS),
    ("mature", "ASSUMPTION", AS),
    ("no", "NREL18 Table 3 lists the blow dryer three-phase, a flag only", RI),
    kwh_month=("", 30, "", "kWh/month", "PRO13 Benin Table 20 (hairdresser)", MS),
    extra=[("bill_usd_month", "", 6, "", "USD/month", "PRO13 Table 20", MS)],
)
service(
    "tailoring",
    (
        0.1,
        0.2,
        0.6,
        "kW",
        "HB22 Table 3.4; NREL18 Table 4; iron 1.1 kW companion (LUK21)",
        RI,
    ),
    (3, 6, 9, "h/day", "ASSUMPTION", AS),
    ("08-19", "ASSUMPTION", AS),
    (0.2, 0.4, 0.6, "fraction", "ASSUMPTION", AS),
    (30, 65, 100, "USD 2022", "HB22 Table 3.4", RI),
    (5, 8, 10, "years", "ASSUMPTION", AS),
    (3, "", 6, "months", "HB22 Table 3.4", RI),
    (1, 1, 3, "persons", "ASSUMPTION", AS),
    ("mature", "PRO13 Benin", MS),
    ("no", "NREL18 Table 4", RI),
    kwh_month=("", 26, "", "kWh/month", "PRO13 Benin Table 20", MS),
    extra=[("bill_usd_month", "", 5, "", "USD/month", "PRO13 Table 20", MS)],
)
service(
    "phone_charging",
    (
        0.0375,
        0.1125,
        0.3,
        "kW",
        "5 to 10 W per charger (HB22 Table 3.4) times 5, 15 or 30 ports (ASSUMPTION)",
        RI,
    ),
    (6, 10, 14, "h/day", "ASSUMPTION", AS),
    ("07-21", "ASSUMPTION", AS),
    (0.3, 0.5, 0.7, "fraction of ports in use", "ASSUMPTION", AS),
    (10, 150, 300, "USD 2022", "HB22 Table 3.4; ASSUMPTION", RI),
    (2, 3, 5, "years", "ASSUMPTION", AS),
    (1, "", 3, "months", "HB22 Table 3.4", RI),
    ("", 1, "", "persons, often a side activity", "ASSUMPTION", AS),
    ("mature", "PURE26 p.25", RI),
    ("no", "default rule", AS),
)
service(
    "mobile_money",
    (0.02, 0.04, 0.1, "kW", "ASSUMPTION", AS),
    None,
    ("07-20", "ASSUMPTION", AS),
    None,
    (20, 100, 800, "USD", "ASSUMPTION", AS),
    (2, 3, 5, "years", "ASSUMPTION", AS),
    (1, "", 6, "months", "ASSUMPTION", AS),
    ("", 1, "", "persons, often inside a shop", "ASSUMPTION", AS),
    ("mature", "ASSUMPTION", AS),
    ("no", "default rule", AS),
    daily=(0.1, 0.3, 0.6, "kWh/day", "ASSUMPTION", AS),
)
service(
    "bar_restaurant",
    (
        0.3,
        0.6,
        2.5,
        "kW peak",
        "derived from the appliance set, HB22 Table 3.4; NREL18 Table 3",
        RI,
    ),
    None,
    ("00-24;17-23", "fridge 24 h; lights and TV 17:00 to 23:00, ASSUMPTION", AS),
    None,
    (300, 700, 1500, "USD", "HB22 Table 3.4", RI),
    (5, 7, 10, "years", "ASSUMPTION", AS),
    (1, "", 12, "months", "HB22 Table 3.4 (fridge 1 to 3; fryer 6 to 12)", RI),
    (1, 2, 4, "persons", "ASSUMPTION", AS),
    ("mature", "PRO13", MS),
    ("no", "NREL18 Table 3", RI),
    kwh_month=(
        "",
        219,
        "",
        "kWh/month",
        "PRO13 Benin Table 20; above the assumed 1.5 to 6 kWh/day",
        MS,
    ),
    daily=(
        1.5,
        3,
        6,
        "kWh/day",
        "ASSUMPTION: fridge 1 to 2.5 kWh plus 4 to 6 h TV and lights",
        AS,
    ),
    extra=[("bill_usd_month", "", 43, "", "USD/month", "PRO13 Table 20", MS)],
)
service(
    "shop",
    (0.05, 0.15, 0.3, "kW peak", "derived", AS),
    None,
    (
        "00-24;07-21;18-21",
        "fridge 24 h, open 07:00 to 21:00, lights 18:00 to 21:00, ASSUMPTION",
        AS,
    ),
    None,
    (50, 250, 500, "USD", "HB22 Table 3.4 (fridge); ASSUMPTION lights", RI),
    (5, 7, 10, "years", "ASSUMPTION", AS),
    (1, "", 6, "months", "HB22 Table 3.4", RI),
    (1, 1, 2, "persons", "ASSUMPTION", AS),
    ("mature", "PRO13 Uganda", MS),
    ("no", "default rule", AS),
    daily=(
        0.2,
        1.2,
        3,
        "kWh/day",
        "ASSUMPTION: lights only to lights plus fridge; GIS24's 3 kW for 8 h is not credible for a village shop",
        AS,
    ),
)
service(
    "agro_input_shop",
    (
        0.05,
        0.15,
        0.3,
        "kW peak",
        "ASSUMPTION: as a shop (no source found)",
        AS,
    ),
    None,
    ("07-18", "ASSUMPTION: daytime trade", AS),
    None,
    (50, 250, 500, "USD", "ASSUMPTION: as a shop", AS),
    (5, 7, 10, "years", "ASSUMPTION", AS),
    (1, "", 6, "months", "ASSUMPTION: as a shop", AS),
    (1, 1, 2, "persons", "ASSUMPTION", AS),
    ("mature", "ASSUMPTION", AS),
    ("no", "default rule", AS),
    daily=(0.1, 0.5, 1.5, "kWh/day", "ASSUMPTION: lights, a phone and sometimes a fridge", AS),
)
service(
    "cinema_tv",
    (0.1, 0.3, 0.7, "kW peak", "derived from HB22 Table 3.4", RI),
    (3, 5, 8, "h/day", "ASSUMPTION", AS),
    ("18-23", "ASSUMPTION", AS),
    (0.7, 0.8, 1.0, "fraction", "ASSUMPTION", AS),
    (120, 300, 400, "USD 2022", "HB22 Table 3.4", RI),
    (3, 5, 7, "years", "ASSUMPTION", AS),
    (1, "", 3, "months", "HB22 Table 3.4 (TV)", RI),
    ("", 1, "", "persons", "ASSUMPTION", AS),
    ("mature", "PURE26 p.25", RI),
    ("no", "default rule", AS),
)
service(
    "guest_house",
    (
        0.5,
        1,
        2,
        "kW peak",
        "ASSUMPTION: lights, fridge, fans and TV for about ten rooms; no source found",
        AS,
    ),
    None,
    ("00-24;18-23;05-08", "ASSUMPTION: fridge 24 h, evening and early-morning use", AS),
    None,
    (500, 1500, 3000, "USD", "ASSUMPTION", AS),
    (5, 8, 10, "years", "ASSUMPTION", AS),
    (6, "", 24, "months", "ASSUMPTION", AS),
    (1, 2, 4, "persons", "ASSUMPTION", AS),
    ("mature", "ASSUMPTION", AS),
    ("no", "default rule", AS),
    daily=(2, 4, 8, "kWh/day", "ASSUMPTION", AS),
)

# ------------------------------------------------- how many a place carries (market room)
# Units of each local service per 1,000 households, so a score can say whether the
# "the score answers could this place have one; it needs a count beside it").
PRODUSE_BENIN = (
    "PRODUSE 2013 Benin village counts per 1,000 households: 12 tailors, 10 "
    "carpenters, 8 hairdressers, 2 bars"
)
AMDA_COMMERCIAL = "AMDA 2024 p.61: 5 / 15 / 35 commercial users per 100 households"
UNITS_PER_1000 = {
    "tailoring": ((6, 12, 24), f"{PRODUSE_BENIN}; the band halves and doubles it, ASSUMPTION", MS),
    "carpentry": ((5, 10, 20), f"{PRODUSE_BENIN}; the band halves and doubles it, ASSUMPTION", MS),
    "hair_salon": (
        (4, 8, 16),
        f"{PRODUSE_BENIN}; hairdressers, shared with the barber; band ASSUMPTION",
        MS,
    ),
    "barber": (
        (4, 8, 16),
        f"{PRODUSE_BENIN}; hairdressers, shared with the salon; band ASSUMPTION",
        MS,
    ),
    "bar_restaurant": (
        (1, 2, 4),
        f"{PRODUSE_BENIN}; the band halves and doubles it, ASSUMPTION",
        MS,
    ),
    "shop": (
        (25, 75, 175),
        f"derived: {AMDA_COMMERCIAL}, times half of them reselling goods (PRODUSE 2013 Uganda: more than half of firms resell goods)",
        MS,
    ),
    "phone_charging": (
        (5, 15, 35),
        f"derived: {AMDA_COMMERCIAL}, times block 4's placeholder share of phone charging, 10%; ASSUMPTION",
        AS,
    ),
}
for act in (
    "welding",
    "cinema_tv",
    "chest_freezer",
    "egg_incubator",
    "poultry_brooder",
    "brick_press",
    "soap_making",
    "bakery",
    "agro_input_shop",
    "mobile_money",
):
    UNITS_PER_1000[act] = (
        (1, 2, 5),
        "ASSUMPTION: one per 500 households, the PRODUSE Benin bar count; no count found for this type",
        AS,
    )
for act, ((lo, c, hi), src, q) in UNITS_PER_1000.items():
    r(act, "units_per_1000_households", lo, c, hi, "units per 1,000 households", src, q)


# ------------------------------------------------------------------ public and anchors
s_ = "school_ict"
r(
    s_,
    "rated_kw",
    0.3,
    1,
    3,
    "kW peak",
    "derived: 15 to 150 W per computer (HB22 Table 3.4; NREL18 Table 3; LUK21)",
    AS,
)
r(s_, "hours_day", 2, 3.5, 6, "h/day", "GIS24; ASSUMPTION", AS)
r(s_, "window", "", "08-16", "", "local time", "ASSUMPTION, weekdays", AS)
r(s_, "duty_cycle", 0.5, 0.7, 0.9, "fraction", "ASSUMPTION", AS)
r(s_, "days_year", 180, 200, 220, "days/yr", "ASSUMPTION: school terms", AS)
r(s_, "capex_usd", 250, 500, 800, "USD per computer, 2022", "HB22 Table 3.4", RI)
r(s_, "lifetime_years", 3, 5, 7, "years", "ASSUMPTION", AS)
r(s_, "labour_persons", "", 1, "", "teacher", "ASSUMPTION", AS)
r(s_, "maturity", "", "mature", "", "", "ASSUMPTION", AS)
r(s_, "three_phase", "", "no", "", "", "default rule", AS)
r(
    s_,
    "density_per_1000_people",
    "",
    0.4,
    "",
    "schools per 1,000 people",
    "FAR23 Table 4 (Kafita, Zambia)",
    MS,
)

v = "vaccine_fridge"
r(v, "rated_kw", 0.05, 0.1, 0.15, "kW", "ASSUMPTION; GIS24 150 W", AS)
r(
    v,
    "daily_kwh",
    "",
    0.51,
    "",
    "kWh/24 h at +43 C",
    "WHO-PQS E003/058 (Dulas VC110SDD)",
    RI,
)
r(v, "window", "", "00-24", "", "local time", "WHO-PQS", RI)
r(v, "duty_cycle", 0.15, 0.3, 0.5, "fraction", "ASSUMPTION", AS)
r(v, "capex_usd", 1870, 3500, 5704, "USD 2026 LTA", "UNI26 (solar direct drive)", RI)
r(v, "lifetime_years", 8, 10, 12, "years", "ASSUMPTION", AS)
r(v, "maturity", "", "mature", "", "", "UNI19", RI)
r(v, "three_phase", "", "no", "", "", "default rule", AS)
r(
    v,
    "density_per_1000_people",
    0.23,
    0.3,
    0.4,
    "clinics per 1,000 people",
    "FAR23 Table 4",
    MS,
)

l_ = "street_lighting"
r(l_, "rated_kw", 0.02, 0.04, 0.15, "kW per lamp", "GIS24 (unsourced); ASSUMPTION", AS)
r(l_, "hours_day", "", 11, "", "h/day", "GIS24 windows, dusk to dawn", AS)
r(l_, "window", "", "18-24;00-06", "", "local time", "GIS24 (18:30 to 05:36)", AS)
r(l_, "duty_cycle", "", 1.0, "", "fraction", "GIS24", AS)
r(l_, "capex_usd", 150, 300, 600, "USD per lamp and bracket", "ASSUMPTION", AS)
r(l_, "lifetime_years", 8, 10, 15, "years", "ASSUMPTION", AS)
r(l_, "maturity", "", "mature", "", "", "ASSUMPTION", AS)
r(l_, "three_phase", "", "no", "", "", "ASSUMPTION", AS)
r(
    l_,
    "density_per_1000_people",
    "",
    3.7,
    "",
    "lamps per 1,000 people",
    "FAR23 Table 4",
    RI,
)

t = "telecom_tower"
r(
    t,
    "rated_kw",
    1,
    1.5,
    3,
    "kW continuous",
    "GSMA14 (1 kW DC example); central and high ASSUMPTION",
    RI,
)
r(t, "window", "", "00-24", "", "local time", "GSMA14", RI)
r(t, "duty_cycle", 0.8, 0.9, 1.0, "fraction", "ASSUMPTION", AS)
r(t, "diesel_l_year", 6700, "", 13000, "litres/yr", "GSMA14 Executive Summary", RI)
r(t, "energy_opex_usd_year", "", 21000, "", "USD/yr", "GSMA14 Executive Summary", RI)
r(t, "maturity", "", "mature", "", "", "GSMA14", RI)
r(t, "three_phase", "", "no", "", "", "ASSUMPTION: 48 V DC rectifier", AS)
r(t, "contract", "", "energy PPA per kWh", "", "", "GSMA14", RI)

n_ = "mine_anchor"
r(n_, "rated_kw", "", "", "", "kW", "user pin only: the user gives the load", AS)
r(n_, "window", "", "00-24", "", "local time", "ASSUMPTION until the user gives the hours", AS)
r(n_, "maturity", "", "mature", "", "", "ASSUMPTION", AS)
r(n_, "three_phase", "", "yes", "", "", "ASSUMPTION", AS)
r(n_, "contract", "", "anchor contract", "", "", "to settle with the user", AS)


# payment models: no source gives one per activity (PURE Kenya 2026 is a local copy only),
# so a rule on the central capex, tagged ASSUMPTION
def payment_models(act: str) -> str:
    group = next(a[3] for a in ACTIVITIES if a[0] == act)
    if group == "public":
        return "public budget"
    if group == "anchor":
        return "contract or PPA"
    cap = next((row[3] for row in ROWS if row[0] == act and row[1] == "capex_usd"), "")
    if cap == "" or float(cap) < 300:
        return "cash; PAYGo"
    if float(cap) <= 5000:
        return "PAYGo; MFI"
    return "MFI; operator-owned"


for a in ACTIVITIES:
    r(
        a[0],
        "payment_models",
        "",
        payment_models(a[0]),
        "",
        "",
        "ASSUMPTION: a rule on the central capex (under USD 300 cash or PAYGo, to USD 5,000 PAYGo or MFI, above MFI or operator-owned); PURE Kenya 2026 not readable here",
        AS,
    )

# The fish a settlement lands (by settlement, not the national average fishing centre): its people
# over the people a boat supports in a landing community, times the catch per boat. No keyless catch
# dataset exists, so tagged default
r(
    "_fish",
    "people_per_vessel",
    20,
    42,
    100,
    "people per boat",
    "Medard et al. (Ihale, Lake Victoria, Tanzania): about 120 boats and 5,000 people, 42 people a boat, one landing community, measured SSA; the band ASSUMPTION. For scale: Mozambique's 2022 artisanal census counts nearly 400,000 people in artisanal fishing and 42,723 vessels, 9.4 fishers a vessel",
    MS,
)
# the national average fishing centre, used only when a site's households are unknown
r(
    "_fish",
    "vessels_per_centre",
    10,
    27,
    60,
    "vessels",
    "derived: 42,723 vessels over 1,600 fishing centres, 2022 artisanal census (MIMAIP, IDEPA, INE)",
    RI,
)
r(
    "_fish",
    "catch_t_per_vessel",
    5,
    9.6,
    15,
    "t/vessel/yr",
    "derived: about 411,000 t artisanal (2021) over 42,723 vessels",
    RI,
)
r(
    "_fish",
    "share_fresh",
    0.3,
    0.5,
    0.7,
    "share of catch",
    "ASSUMPTION: the rest dried or smoked",
    AS,
)
r(
    "_fish",
    "share_iced_potential",
    0.2,
    0.5,
    0.8,
    "share of fresh landings",
    "ASSUMPTION; 5% today (Mungai 2014)",
    AS,
)
r("_fish", "share_stored", 0.1, 0.3, 0.5, "share of fresh landings", "ASSUMPTION", AS)
r(
    "_fish",
    "post_harvest_loss",
    0.10,
    0.25,
    0.59,
    "share",
    "LVFO FMP III; Mungai 2014; Ibengwe 2012",
    MS,
)
r("_fish", "share_dried", 0.1, 0.3, 0.5, "share of catch", "ASSUMPTION", AS)

# the backup crop model, used only when MapSPAM is unreachable (a tagged backup for when a source is
# down, never the default): WorldCover cropland in the catchment times the DRE Atlas crop list
# (equal shares) times these yields
for crop, y_, why in (
    ("maize", 0.9, "prototype s1"),
    ("cassava", 9.0, "prototype s1, fresh roots"),
    ("groundnut", 0.6, "prototype s1"),
    ("cowpea", 0.5, "prototype s1"),
    ("sesame", 0.5, "prototype s1"),
    ("rice", 1.0, "no source"),
    ("sorghum", 0.7, "no source"),
    ("millet", 0.6, "no source"),
    ("sunflower", 0.7, "no source"),
    ("soybean", 0.8, "no source"),
):
    r(
        "_fallback",
        f"yield_t_ha_{crop}",
        "",
        y_,
        "",
        "t/ha",
        f"ASSUMPTION ({why}); backup crop model only",
        AS,
    )
r(
    "_fallback",
    "cassava_dry_share",
    "",
    0.35,
    "",
    "dry mass per fresh",
    "ASSUMPTION (prototype s1)",
    AS,
)

# the shared business-case parameters
r(
    "_common",
    "export_half_life_h",
    1,
    2,
    4,
    "hours to a town of 50,000 or more",
    "ASSUMPTION anchored on Dorosh 2012",
    AS,
)
r("_common", "export_min", "", 0.0, "", "share", "ASSUMPTION: s_min of the export split", AS)
r(
    "_common",
    "labour_usd_day",
    "",
    3.0,
    "",
    "USD/day",
    "ASSUMPTION: a rural wage where the labour share does not apply",
    AS,
)
r(
    "_common",
    "generator_spend_usd_month",
    45,
    75,
    100,
    "USD/month",
    "PRODUSE Table 56 p.101 (USD 46 diesel, 75 all energy, Uganda 2008); Babatunde 2020 (USD 100, Nigeria)",
    MS,
)
r(
    "_common",
    "persons_per_household",
    4.0,
    4.4,
    5.0,
    "persons",
    "the prototype's WorldPop divisor (pu-scoring-prototype s1), ASSUMPTION until block 2's own figure is read",
    AS,
)
r(
    "_common",
    "hydraulic_kwh_m3_m",
    "",
    0.002725,
    "",
    "kWh/(m3 m)",
    "physics, rho g H / 3.6e6",
    RI,
)


# ----------------------------------------------------------------------- RAMP shapes
# per activity: appliances as (power W at central duty, windows in hours, minutes on per
# day, func_cycle minutes, fixed); the power is the rated central times the duty cycle,
# the minutes the central hours; always-on loads are fixed over the day
def cv(act: str, param: str, default: float = 0.0) -> float:
    for row in ROWS:
        if row[0] == act and row[1] == param and row[3] != "":
            return float(row[3])
    return default


def windows(act: str) -> list[tuple[int, int]]:
    text = next(row[3] for row in ROWS if row[0] == act and row[1] == "window")
    out = []
    for part in str(text).split(";"):
        a_, b_ = part.split("-")
        out.append((int(a_), int(b_)))
    return out


def appliances(act: str) -> list[tuple[float, list[tuple[int, int]], int, int, str]]:
    ws = windows(act)
    rated = cv(act, "rated_kw") * 1000
    duty = cv(act, "duty_cycle", 1.0)
    daily = cv(act, "daily_kwh")
    always = [w for w in ws if w == (0, 24)]
    rest = [w for w in ws if w != (0, 24)]
    out = []
    if act == "mine_anchor":
        return [(1000.0, [(0, 24)], 1440, 1, "yes")]
    if always and not rest:
        power = (daily * 1000 / 24) if daily else rated * duty
        return [(power, [(0, 24)], 1440, 30, "yes")]
    if always and rest:
        # a 24 h base (a fridge, a compressor's holding) and the working window on top
        base_w = 60.0 if act in ("shop", "bar_restaurant", "guest_house") else rated * duty * 0.4
        out.append((base_w, [(0, 24)], 1440, 30, "yes"))
        span = sum(b_ - a_ for a_, b_ in rest)
        top = max(rated * duty - base_w, rated * 0.3)
        out.append((top, rest, int(span * 60 * 0.6), 20, "no"))
        return out
    hours = cv(act, "hours_day", sum(b_ - a_ for a_, b_ in rest))
    span = sum(b_ - a_ for a_, b_ in rest)
    minutes = int(min(hours, span) * 60)
    cycle = (
        15
        if act in ("hammer_mill", "cassava_grater", "rice_huller", "welding", "hair_salon")
        else 30
    )
    return [(rated * duty, rest, max(minutes, 10), cycle, "no")]


def ramp_shape(act: str, seed: int) -> list[float]:
    from ramp import UseCase, User

    random.seed(seed)
    np.random.seed(seed)
    user = User(user_name=act, num_users=1)
    for k, (power, ws, minutes, cycle, fixed) in enumerate(appliances(act)):
        kw = {f"window_{j + 1}": [a_ * 60, b_ * 60] for j, (a_, b_) in enumerate(ws)}
        user.add_appliance(
            name=f"{act}_{k}",
            number=1,
            power=float(power),
            num_windows=len(ws),
            func_time=int(minutes),
            time_fraction_random_variability=0.0 if fixed == "yes" else 0.2,
            func_cycle=int(cycle),
            fixed=fixed,
            **kw,
        )
    uc = UseCase(
        users=[user],
        date_start="2026-01-01",
        date_end="2026-12-31",
        peak_enlarge=0.15,
        random_seed=seed,
    )
    prof = np.asarray(uc.generate_daily_load_profiles(), dtype=np.float64)
    hourly = prof.reshape(-1, 24, 60).mean(axis=(0, 2))
    tot = hourly.sum()
    if tot <= 0:
        return [round(1 / 24, 6)] * 24
    sh = hourly / tot
    return [round(float(x), 6) for x in sh]


def fmt(x) -> str:
    if x == "" or x is None:
        return ""
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ids = [a[0] for a in ACTIVITIES]
    for row in ROWS:
        assert row[0] in ids or row[0] in ("_common", "_fish", "_fallback"), row
        assert row[7] in (MS, RI, OR, AS), row
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["activity_id", "name", "sector", "group", "model", "seasonality_id", "pin_only"])
    for a in ACTIVITIES:
        wr.writerow([a[0], a[1], a[2], a[3], a[4], a[5], "true" if a[6] else "false"])
    (OUT / f"productive_activities_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")

    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["activity_id", "parameter", "low", "central", "high", "unit", "source", "quality"])
    for row in ROWS:
        wr.writerow([row[0], row[1], fmt(row[2]), fmt(row[3]), fmt(row[4]), row[5], row[6], row[7]])
    (OUT / f"productive_catalogue_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")

    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["activity_id", *[f"h{h:02d}" for h in range(24)], "generator", "seed"])
    for k, a in enumerate(ACTIVITIES):
        seed = SEED + k
        wr.writerow([a[0], *ramp_shape(a[0], seed), RAMP_VERSION, seed])
    (OUT / f"productive_shapes_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")
    print(
        f"{len(ACTIVITIES)} activities, {len(ROWS)} parameter rows, "
        f"{sum(1 for r_ in ROWS if r_[7] == AS)} tagged ASSUMPTION"
    )


if __name__ == "__main__":
    main()
