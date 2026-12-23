"""Wealth per building and household consumption from the relative wealth index. Consumption, not
income: the World Bank's distribution (PIP) measures consumption, and every label says so.

The relative wealth index (RWI; Chi, Fang, Chatterjee and Blumenstock 2022, PNAS 119(3)
e2113658119) estimates the average asset wealth of the households in each 2.4 km cell, a
zoom-14 Bing tile, relative to the rest of the country. A building's wealth here combines two
ranks, and neither depends on the polygon drawn:

- its cell's national rank by the index, each cell weighted by the persons WorldPop puts in
  it (the national tile table; PIP's percentiles are per person), and
- its footprint area's rank among every residential building of its cell, inside the polygon or not,
  by the precomputed classes (so a building a run reclassifies, by an edit or an official list,
  moves no other building's score). Where households come from homesteads, a homestead's household
  is ranked on the homestead's roofed area among the kept homesteads of its cell instead, as block 3
  ranked it before the wealth index.

A Gaussian copula joins them: z = rho * probit(p_cell) + sqrt(1 - rho^2) * probit(q_building),
with rho^2 the share of household wealth variance that lies between cells. Over the
country's people z follows the mixture the national histogram describes, so F(z) is the
household's national percentile, and the World Bank's consumption distribution (PIP, per
capita, 2017 PPP) read at that percentile is its consumption. That is the rank-to-distribution
conversion of Chi et al.'s SM12, with PIP's measured distribution in place of their
parametric one; it treats wealth rank and consumption rank as the same, which overstates the
spread of consumption across households (the report says so).

Block 3's monthly willingness to pay was calibrated on AMDA's rural mini-grid customers with a
wealth score spread evenly from 0 to 1 and the central value at 0.5, so its score is the
percentile among the country's rural households (the same z against the rural households'
mixture): the rural median household gets the central value, as the calibration's typical
customer did.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from scipy.special import ndtr, ndtri

ZOOM = 14  # the RWI's 2.4 km cells are zoom-14 Bing tiles
DAYS_PER_MONTH = 365.25 / 12.0
# the percentiles PIP answers reliably: below 0.02 its search stops at USD 0.25 a day
P_MIN, P_MAX = 0.02, 0.995


# ------------------------------------------------------------------ tiles


def tile_xy(lon: np.ndarray, lat: np.ndarray, zoom: int = ZOOM) -> tuple[np.ndarray, np.ndarray]:
    """The Bing (web Mercator) tile of each point at `zoom`."""
    n = 2.0**zoom
    lon = np.asarray(lon, dtype=np.float64)
    lat = np.radians(np.clip(np.asarray(lat, dtype=np.float64), -85.05, 85.05))
    x = np.floor((lon + 180.0) / 360.0 * n).astype(np.int64)
    y = np.floor((1.0 - np.log(np.tan(lat) + 1.0 / np.cos(lat)) / math.pi) / 2.0 * n)
    return x, y.astype(np.int64)


def tile_bounds(x: int, y: int, zoom: int = ZOOM) -> tuple[float, float, float, float]:
    """A tile's lon, lat box (west, south, east, north)."""
    n = 2.0**zoom

    def lat_of(yy: float) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * yy / n))))

    return (x / n * 360.0 - 180.0, lat_of(y + 1), (x + 1) / n * 360.0 - 180.0, lat_of(y))


def tile_key(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """One integer per tile (x and y below 2^20 at zoom 14)."""
    return np.asarray(x, dtype=np.int64) * (1 << 20) + np.asarray(y, dtype=np.int64)


# ------------------------------------------------------------------ ranks


def mid_ranks(sorted_areas: np.ndarray, areas: np.ndarray) -> np.ndarray:
    """Each area's mid-rank among a cell's sorted residential footprints, as a share in
    (0, 1): a building of the set gets (rank + 0.5) / n, one outside it (a building the run
    made residential) the share of the set below it, so inserting it moves no other score."""
    n = len(sorted_areas)
    if n == 0:
        return np.full(len(areas), 0.5)
    left = np.searchsorted(sorted_areas, areas, side="left")
    right = np.searchsorted(sorted_areas, areas, side="right")
    q = (left + right) / (2.0 * n)
    return np.clip(q, 0.5 / n, 1.0 - 0.5 / n)


class MidPercentile:
    """Places a value on the weighted mid-percentile scale of sorted `v` with weights `w`. A class
    rather than a closure, so the country's wealth data pickles: a worker process handed the run's
    state needs it. The arithmetic is the closure's."""

    def __init__(self, v: np.ndarray, w: np.ndarray, total: float) -> None:
        self.v, self.w, self.total = v, w, total

    def __call__(self, x: np.ndarray) -> np.ndarray:
        lo = np.searchsorted(self.v, x, side="left")
        hi = np.searchsorted(self.v, x, side="right")
        cum = np.concatenate([[0.0], np.cumsum(self.w)])
        return np.asarray((cum[lo] + cum[hi]) / 2.0 / self.total, dtype=np.float64)


def weighted_mid_percentile(values: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, Any]:
    """Each value's weighted mid-percentile among all of them, and a function that places
    any other value on the same scale (for a cell whose index is drawn within its error)."""
    order = np.argsort(values, kind="stable")
    v, w = np.asarray(values, float)[order], np.asarray(weights, float)[order]
    total = float(w.sum())
    if total <= 0:
        raise ValueError("no weight")
    below = np.concatenate([[0.0], np.cumsum(w)[:-1]])
    mids = (below + w / 2.0) / total
    out = np.empty(len(v))
    out[order] = mids
    return out, MidPercentile(v, w, total)


# ------------------------------------------------------------------ the national mixture


@dataclass(frozen=True)
class NationalWealth:
    """The country's people as a histogram of their cells' probit rank, all of them and the
    rural ones (GHSL SMOD 13 or below), from the national tile table (WorldPop's persons,
    since PIP's percentiles are per person)."""

    m: np.ndarray  # bin centres, probit(p_cell)
    w_all: np.ndarray  # persons in each bin
    w_rural: np.ndarray  # rural persons in each bin
    persons: float
    rural_persons: float
    cells: int
    source: str = ""

    def cdfs(self, rho2: float, grid: np.ndarray | None = None) -> tuple[np.ndarray, Any, Any]:
        """F_all and F_rural of z on a grid, for a between-cell share rho2."""
        rho = math.sqrt(min(max(rho2, 0.0), 1.0))
        s = math.sqrt(max(1.0 - rho * rho, 1e-6))
        z = np.linspace(-6.0, 6.0, 2401) if grid is None else grid
        comp = ndtr((z[:, None] - rho * self.m[None, :]) / s)
        f_all = comp @ (self.w_all / max(self.w_all.sum(), 1e-12))
        f_rural = comp @ (self.w_rural / max(self.w_rural.sum(), 1e-12))
        return z, f_all, f_rural


def national_histogram(
    p_cell: np.ndarray, persons: np.ndarray, rural: np.ndarray, bins: int = 400
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bin the cells' probit ranks, weighted by all and by rural persons."""
    m = ndtri(np.clip(p_cell, 1e-6, 1 - 1e-6))
    edges = np.linspace(-5.0, 5.0, bins + 1)
    idx = np.clip(np.digitize(m, edges) - 1, 0, bins - 1)
    w_all = np.bincount(idx, weights=persons, minlength=bins)
    w_rural = np.bincount(idx, weights=rural, minlength=bins)
    return (edges[:-1] + edges[1:]) / 2.0, w_all, w_rural


# ------------------------------------------------------------------ scores


@dataclass
class Scores:
    z: np.ndarray
    national: np.ndarray  # national percentile, all households
    rural: np.ndarray  # percentile among rural households (block 3's wealth score)


def scores(p_cell: np.ndarray, q: np.ndarray, national: NationalWealth, rho2: float) -> Scores:
    """The copula's z for each building and its two percentiles."""
    rho = math.sqrt(min(max(rho2, 0.0), 1.0))
    s = math.sqrt(max(1.0 - rho * rho, 0.0))
    m = ndtri(np.clip(np.asarray(p_cell, float), 1e-6, 1 - 1e-6))
    u = ndtri(np.clip(np.asarray(q, float), 1e-6, 1 - 1e-6))
    z = rho * m + s * u
    grid, f_all, f_rural = national.cdfs(rho2)
    return Scores(z=z, national=np.interp(z, grid, f_all), rural=np.interp(z, grid, f_rural))


# ------------------------------------------------------------------ consumption


@dataclass(frozen=True)
class ConsumptionDistribution:
    """A country's consumption per person by percentile (PIP), and what carries it from
    2017 PPP dollars to the latest year's local prices and US dollars."""

    iso3: str
    p: np.ndarray
    ppp_day: np.ndarray  # consumption per person per day, 2017 PPP USD
    ppp_lcu_per_usd: float  # PPP conversion factor, private consumption, 2017
    cpi_ratio: float  # CPI of the price year over 2017
    price_year: int
    fx_per_usd: float  # the country table's exchange rate
    currency: str
    survey: str
    note: str = ""

    def per_person_day(self, percentile: np.ndarray) -> np.ndarray:
        """Consumption per person per day at each national percentile, 2017 PPP USD."""
        pc = np.clip(np.asarray(percentile, float), P_MIN, P_MAX)
        return np.asarray(np.interp(pc, self.p, self.ppp_day), dtype=np.float64)

    def household_month_lcu(self, percentile: np.ndarray, persons: float) -> np.ndarray:
        """A household's monthly consumption in local currency at the price year."""
        per_person = self.per_person_day(percentile) * self.ppp_lcu_per_usd * self.cpi_ratio
        return per_person * persons * DAYS_PER_MONTH

    def household_month_usd(self, percentile: np.ndarray, persons: float) -> np.ndarray:
        return self.household_month_lcu(percentile, persons) / self.fx_per_usd


def affordable_tariff_at(
    consumption_usd_month: float,
    share: float,
    package_kwh_year: float,
    fixed_usd_month: float = 0.0,
) -> float:
    """The highest tariff at which a package of `package_kwh_year` stays within `share` of a
    household's monthly consumption (the Multi-Tier Framework's test: the standard package of
    365 kWh a year under 5% of household income, read here against consumption, since PIP
    measures consumption)."""
    kwh_month = package_kwh_year / 12.0
    return max((share * consumption_usd_month - fixed_usd_month) / kwh_month, 0.0)


# ------------------------------------------------------------------ household size


@dataclass(frozen=True)
class HouseholdSize:
    """Persons per household where the site is: the survey's mean and its distribution of
    households by size (1 to 8 members, and 9 or more at the mean that closes the total)."""

    mean: float
    shares: tuple[float, ...]  # households with 1 .. 9+ members, summing to 1
    label: str  # "Inhambane", "rural", "national"
    source: str

    def sizes(self) -> np.ndarray:
        k = np.arange(1, len(self.shares) + 1, dtype=float)
        head = float(np.dot(k[:-1], self.shares[:-1]))
        last = self.shares[-1]
        k[-1] = (self.mean - head) / last if last > 0 else k[-1]
        return k


@dataclass
class PopulationRange:
    p10: float
    p50: float
    p90: float
    households: float
    persons_per_household: float
    note: str = ""
    per_draw: list[float] = field(default_factory=list)


def population_range(households: np.ndarray, u: np.ndarray, size: HouseholdSize) -> PopulationRange:
    """The twin's people: every household's size drawn from the survey's distribution.
    `households` holds the households of each residential building, `u` one uniform per
    draw and household slot (draws x slots, keyed by building and household)."""
    sizes = size.sizes()
    cdf = np.cumsum(np.asarray(size.shares, float))
    cdf = cdf / cdf[-1]
    total = int(np.asarray(households).sum())
    if total == 0 or u.size == 0:
        return PopulationRange(0.0, 0.0, 0.0, 0.0, size.mean)
    drawn = sizes[np.minimum(np.searchsorted(cdf, u[:, :total], side="right"), len(sizes) - 1)]
    people = drawn.sum(axis=1)
    p10, p50, p90 = (float(x) for x in np.percentile(people, [10, 50, 90]))
    return PopulationRange(
        p10, p50, p90, float(total), size.mean, per_draw=[float(x) for x in people]
    )


# ------------------------------------------------------------------ one site


@dataclass(frozen=True)
class SiteWealthInputs:
    """What a site's buildings need from the index before any parameter (the data layer
    assembles it): each building's cell index, error and national cell rank, and its
    footprint rank among its cell's residential buildings by the precomputed classes."""

    ids: np.ndarray
    rwi: np.ndarray  # nan where no cell within two tiles has a value
    err: np.ndarray
    p_cell: np.ndarray
    q: np.ndarray
    cell_note: np.ndarray  # "own cell", "nearest cell (k tiles away)", "no cell"
    national: NationalWealth
    place: Any  # an index value -> its national cell percentile (for the error band)
    tiles: tuple[dict[str, Any], ...] = ()
    local_spread: dict[str, Any] = field(default_factory=dict)
    sources: tuple[str, ...] = ()
    # the country's totals from the tile table: WorldPop's persons, the twin's households and
    # residential buildings
    totals: dict[str, float] = field(default_factory=dict)
    # a homestead's rank: its roofed area among the roofed areas of the kept homesteads whose head
    # is in the building's cell; nan where the building is in none
    q_home: np.ndarray | None = None
    # the same rank among the cell's homesteads of the run's own tables (`run_tables`, "h5"),
    # which the site's homesteads come from, and the cells with their count of them; None where
    # the run reads the catalogue's tables (`block1.wealth_rank_run_tables`, 15 Dec 2026)
    q_home_run: np.ndarray | None = None
    run_tables: str | None = None
    tiles_run: tuple[dict[str, Any], ...] = ()

    def on_homesteads(self, homestead: np.ndarray, run_tables: bool = False) -> SiteWealthInputs:
        """The same inputs with each building of `homestead` (aligned to `ids`) ranked on its
        homestead's roofed area in place of its own footprint, where a rank exists: among the
        homesteads of the run's own tables with `run_tables`, where they are not the
        catalogue's, else among the catalogue's."""
        q_home = self.q_home_run if run_tables and self.q_home_run is not None else self.q_home
        if q_home is None:
            return self
        use = np.asarray(homestead, dtype=bool) & ~np.isnan(q_home)
        if not use.any():
            return self
        return replace(self, q=np.where(use, q_home, self.q))


@dataclass
class BuildingWealth:
    """Per building of the site, aligned to the inputs' `ids`; nan where no cell has an
    index (the caller falls back to the footprint rank within the site)."""

    ids: np.ndarray
    national: np.ndarray  # national percentile (consumption's scale)
    rural: np.ndarray  # percentile among rural people (block 3's wealth score)
    per_person_ppp_day: np.ndarray  # consumption per person per day, 2017 PPP USD
    cell_note: np.ndarray


def building_wealth(
    inp: SiteWealthInputs, rho2: float, dist: ConsumptionDistribution | None
) -> BuildingWealth:
    ok = ~np.isnan(inp.p_cell)
    nat = np.full(len(inp.ids), np.nan)
    rur = np.full(len(inp.ids), np.nan)
    if ok.any():
        sc = scores(inp.p_cell[ok], inp.q[ok], inp.national, rho2)
        nat[ok], rur[ok] = sc.national, sc.rural
    per_person = np.full(len(inp.ids), np.nan)
    if dist is not None and ok.any():
        per_person[ok] = dist.per_person_day(nat[ok])
    return BuildingWealth(
        ids=inp.ids, national=nat, rural=rur, per_person_ppp_day=per_person, cell_note=inp.cell_note
    )


def weighted_quantiles(
    values: np.ndarray, weights: np.ndarray, qs: tuple[float, ...]
) -> list[float]:
    """Quantiles of `values` over units weighted by `weights` (households per building)."""
    v, w = np.asarray(values, float), np.asarray(weights, float)
    keep = ~np.isnan(v) & (w > 0)
    v, w = v[keep], w[keep]
    if not len(v):
        return [float("nan")] * len(qs)
    order = np.argsort(v, kind="stable")
    v, w = v[order], w[order]
    cum = (np.cumsum(w) - w / 2.0) / w.sum()
    return [float(np.interp(q, cum, v)) for q in qs]


def first_household_weights(households: np.ndarray, homestead: np.ndarray) -> np.ndarray:
    """The households behind each building's consumption, with a homestead counted once: the
    households a census fill puts on a homestead beyond its own take the site's spread, not
    their homestead's roof (`block1.fill_wealth_from_site`, 15 Dec 2026)."""
    hh = np.asarray(households, dtype=np.float64)
    return np.where(np.asarray(homestead, dtype=bool) & (hh > 1), 1.0, hh)


def spread_scores(own: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """A score for each added household (`keys`, one a household) from the site's homesteads'
    own scores `own`: the added households, in their keys' order, read at even quantiles of
    them, so together they have the homesteads' spread. No random draw."""
    n, s = len(keys), np.sort(np.asarray(own, dtype=np.float64))
    if n == 0 or len(s) == 0:
        return np.full(n, 0.5)
    at = np.minimum(((np.arange(n) + 0.5) / n * len(s)).astype(np.int64), len(s) - 1)
    out = np.empty(n, dtype=np.float64)
    out[np.argsort(np.asarray(keys), kind="stable")] = s[at]
    return out


def household_consumption(
    per_person_ppp_day: np.ndarray,
    households: np.ndarray,
    dist: ConsumptionDistribution,
    persons: float,
    qs: tuple[float, ...] = (0.2, 0.5, 0.8),
) -> dict[str, Any]:
    """The site's households' monthly consumption at the quantiles `qs` (households weighted
    by building), each household the building's consumption per person times the province's
    persons per household: local currency at the price year and USD."""
    pp = weighted_quantiles(per_person_ppp_day, households, qs)
    lcu = [x * dist.ppp_lcu_per_usd * dist.cpi_ratio * persons * DAYS_PER_MONTH for x in pp]
    return {
        "quantiles": list(qs),
        "per_person_usd_2017ppp_day": [round(x, 4) for x in pp],
        "household_month_lcu": [round(x, 2) for x in lcu],
        "household_month_usd": [round(x / dist.fx_per_usd, 2) for x in lcu],
        "persons_per_household": persons,
        "currency": dist.currency,
        "price_year": dist.price_year,
        "fx_per_usd": dist.fx_per_usd,
    }


def consumption_usable(cons: Mapping[str, Any] | None) -> bool:
    """A consumption read that can be used: every quantile's household consumption a finite number
    above zero, at a finite household size above zero. A site whose buildings all lack a consumption
    per person (no index cell within two cells) gives NaN quantiles (`weighted_quantiles`), which
    never count as one."""

    def finite_positive(x: Any) -> bool:
        return (
            isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0
        )

    if not cons:
        return False
    usd = cons.get("household_month_usd") or []
    return (
        len(usd) > 0
        and all(finite_positive(x) for x in usd)
        and finite_positive(cons.get("persons_per_household"))
    )


def rwi_error_band(
    inp: SiteWealthInputs,
    rho2: float,
    dist: ConsumptionDistribution,
    households: np.ndarray,
    persons: float,
    u_cells: np.ndarray,
) -> dict[str, Any]:
    """The site's median household consumption when each cell's index is drawn within its
    error (independently per cell, keyed by the cell): `u_cells` is draws x the site's
    distinct cells, in the order of `np.unique` over the cells' indexes. The footprint
    ranks stay as they are, so this is the cells' error alone."""
    ok = ~np.isnan(inp.p_cell)
    if not ok.any() or u_cells.size == 0:
        return {}
    cells, inv = np.unique(inp.rwi[ok], return_inverse=True)
    errs = np.array([float(inp.err[ok][inv == i][0]) for i in range(len(cells))])
    z = ndtri(np.clip(u_cells[:, : len(cells)], 1e-9, 1 - 1e-9))
    medians = []
    for d in range(z.shape[0]):
        drawn = cells + errs * z[d]
        p_cell = inp.place(drawn)[inv]
        sc = scores(p_cell, inp.q[ok], inp.national, rho2)
        pp = dist.per_person_day(sc.national)
        med = weighted_quantiles(pp, np.asarray(households, float)[ok], (0.5,))[0]
        medians.append(med * dist.ppp_lcu_per_usd * dist.cpi_ratio * persons * DAYS_PER_MONTH)
    arr = np.array(medians)
    p10, p50, p90 = (float(x) for x in np.percentile(arr, [10, 50, 90]))
    return {
        "draws": int(z.shape[0]),
        "median_household_month_lcu": [round(p10, 2), round(p50, 2), round(p90, 2)],
        "median_household_month_usd": [
            round(p10 / dist.fx_per_usd, 2),
            round(p50 / dist.fx_per_usd, 2),
            round(p90 / dist.fx_per_usd, 2),
        ],
        "rule": "each cell's index drawn from a normal around its value with its error "
        "(independent cells, keyed by cell), the footprint ranks held; P10, P50, P90 of the "
        "site's median household",
    }
