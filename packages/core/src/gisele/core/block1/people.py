"""Block 1's people and wealth rows: the population as a number and a range, the two gridded counts
beside it, the province's household size, the relative wealth index of the site's cells with its
error against the spread between cells, and the site's households' consumption.

The population is the twin's: the households block 2's household rule counts (homesteads by default)
on the precomputed buildings, each household's size drawn from the DHS's distribution of households
by size in the province, keyed by building and household. The range covers those draws and nothing
else: not the rule that counts the households, whose national check the Community page shows.
WorldPop and GHS-POP stand beside it, never merged. Láng-Ritter, Keskinen and Tenkanen (2025) are
context for the gridded counts' rural bias, never a correction. Before the homesteads they were
given as the reason the twin sat above the gridded counts; the twin sat above because its rule
counted outbuildings as homes, and since the homesteads it is calibrated to the census by district,
so it no longer does.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from gisele.core import draws as keyed
from gisele.core import wealth as cw
from gisele.core.block2.household_rule import Precomputed
from gisele.core.types import Artefact, Band, FeatureSet, Tag, Value

# block 1's population draws: its own seed (block 1 does not read the run's seed), so the
# range is the same on every run of the site
POPULATION_SEED = 20260929
POPULATION_DRAWS = 200
# the countries with PIP's consumption distribution in the project's tables, named in the wealth
# rows' notes; another reads by its code
COUNTRY = {
    "MOZ": "Mozambique",
    "NGA": "Nigeria",
    "UGA": "Uganda",
    "RWA": "Rwanda",
    "KEN": "Kenya",
}


def distribution_words(dist: cw.ConsumptionDistribution) -> str:
    """'distribution for <the country> (<its survey>)', for the wealth rows' notes."""
    return f"distribution for {COUNTRY.get(dist.iso3, dist.iso3)} ({dist.survey})"


LANG_RITTER = (
    "Láng-Ritter, Keskinen and Tenkanen (2025), Global gridded population datasets "
    "systematically underrepresent rural population, Nature Communications 16, 2170 "
    "(doi:10.1038/s41467-025-56906-7): against resettlement records at 307 dams in 35 "
    "countries, rural population was undercounted by 53% on average in WorldPop's releases "
    "of 1975 to 2010 (32% in its 2010 release) and by 84% in GHS-POP's. A published reply "
    "questions how general the bias is (arXiv:2602.09248). Context for the gridded counts, "
    "never a correction to them"
)
# how the twin's count relates to the census, by the household rule that made it: homesteads are
# calibrated to the census by district, the building rules are not
TWIN_AND_CENSUS = {
    "homesteads": "The twin's households are calibrated to the 2017 census by district, grown "
    "to 2025, so the twin shares the census's count and cannot show an undercount the census "
    "shares; it differs from the gridded counts in where it puts a district's people (at its "
    "buildings) and in the persons per household",
    "buildings": "The twin's households here come from a building rule with no calibration, "
    "which the Community page's national check sets against the census",
}


def _fmt(x: float) -> str:
    return f"{x:,.0f}"


def people_rows(
    add: Callable[[str, str, str, Value], None],
    section: str,
    buildings: FeatureSet,
    bsrc: tuple[str, ...],
    worldpop_total: float | None,
    worldpop_src: tuple[str, ...],
    ghsl: Artefact[Any],
    ghsl_total: float | None,
    size: Artefact[Any],
    counted: Precomputed,
) -> None:
    """The population rows: the twin's number and range, the gridded counts and the
    province's household size. `counted` holds each building's households by block 2's
    household rule, before the run's edits of buildings and the official lists."""
    b = buildings
    n = len(b)
    hh = counted.households.astype(np.int64)
    res = hh > 0
    ids = b.column("id").astype(str)[res] if n else np.empty(0, str)
    hh_res = hh[res]
    hs: cw.HouseholdSize | None = size.payload if size.available else None
    size_src = tuple(size.sources) if size.available else ()
    if hs is not None:
        add(
            "people.persons_per_household",
            section,
            f"Persons per household ({hs.label}, DHS 2022-23)",
            Value(
                value=hs.mean,
                unit="persons",
                # the DHS's own figure, but its use over the census's (4.36 in Inhambane, what the
                # homestead calibration assumed) is a default choice
                tag=Tag.DEFAULT,
                sources=size_src,
                note=f"{hs.source}: the mean, and the share of households of each size the "
                "range draws from. A default: the DHS 2022-23 by province is used over the "
                "2017 census's size, which the homestead calibration assumed, until the 2027 "
                "census or one source for both",
            ),
        )
    pop: cw.PopulationRange | None = None
    if hs is not None and len(hh_res):
        slots = np.repeat(np.arange(len(hh_res)), hh_res)
        rank = np.concatenate([np.arange(k) for k in hh_res])
        slot_keys = keyed.sub_keys(np.repeat(keyed.keys(ids), hh_res), rank)
        u = keyed.KeyedDraws(POPULATION_SEED, 1, "persons", slot_keys).random(
            (POPULATION_DRAWS, len(slots))
        )
        pop = cw.population_range(hh_res, u, hs)
    if pop is not None:
        add(
            "people.population",
            section,
            "Population: the proposed number, P10 to P90 (the twin)",
            Value(
                value=round(pop.p50),
                unit="people",
                tag=Tag.PROXY,
                sources=(*bsrc, *size_src),
                band=Band(p10=round(pop.p10), p50=round(pop.p50), p90=round(pop.p90)),
                note=f"{_fmt(pop.households)} households ({counted.label.lower()}, before the "
                "run's edits of buildings and the official lists), each household's size drawn "
                f"from the DHS's households by size in {hs.label if hs else '-'} (mean "
                f"{pop.persons_per_household:g}), {POPULATION_DRAWS} draws keyed by building "
                "and household. The range covers the household sizes only, not the rule that "
                "counts the households: the Community page shows that rule and its national "
                "check.",
            ),
        )
    else:
        add(
            "people.population",
            section,
            "Population: the proposed number (the twin)",
            Value.unavailable(size.note or "no residential households or no household size"),
        )
    if ghsl_total is not None:
        add(
            "people.population_ghsl",
            section,
            "Population (GHS-POP 2025, 3 arc-seconds)",
            Value(value=round(ghsl_total, 1), unit="people", tag=Tag.PROXY, sources=ghsl.sources),
        )
    else:
        add(
            "people.population_ghsl",
            section,
            "Population (GHS-POP 2025)",
            Value.unavailable(ghsl.note or "no GHS-POP"),
        )
    if pop is not None and pop.p50 > 0:
        parts = []
        if worldpop_total:
            parts.append(f"WorldPop {worldpop_total / pop.p50:.2f}")
        if ghsl_total:
            parts.append(f"GHS-POP {ghsl_total / pop.p50:.2f}")
        if parts:
            add(
                "people.gridded_over_twin",
                section,
                "The gridded counts over the twin's number",
                Value(
                    value=round((worldpop_total or ghsl_total or 0.0) / pop.p50, 3),
                    unit="ratio",
                    tag=Tag.PROXY,
                    sources=(*worldpop_src, *ghsl.sources, *bsrc),
                    note=", ".join(parts)
                    + ". "
                    + TWIN_AND_CENSUS["homesteads" if counted.rule == "homesteads" else "buildings"]
                    + ". "
                    + LANG_RITTER
                    + ".",
                ),
            )


def wealth_rows(
    add: Callable[[str, str, str, Value], None],
    section: str,
    buildings: FeatureSet,
    wealth: Artefact[Any],
    consumption: Artefact[Any],
    size: Artefact[Any],
    rho2: float,
    counted: Precomputed,
    country_size: tuple[float, str, tuple[str, ...]] | None = None,
    fill_from_site: bool = False,
    run_tables: bool = False,
) -> dict[str, Any] | None:
    """The relative wealth index of the site's cells, its error against the spread between
    cells, and the site's households' consumption (before the run's edits: the precomputed
    classes, and the households block 2's rule counts on them). Returns the numbers the
    page's wealth panel shows.

    `country_size` is the site's own country's row of the country table (persons per household, the
    table's note on it, its source): the consumption read takes it only where the survey has no row
    for the country.

    `fill_from_site` (block 1's fill_wealth_from_site, 15 Dec 2026) counts each homestead once
    in the consumption, so the households a census fill adds take the site's spread.
    `run_tables` (wealth_rank_run_tables, 15 Dec 2026) ranks a homestead among its cell's
    homesteads of the tables the run reads, not the catalogue's."""
    w: cw.SiteWealthInputs | None = wealth.payload if wealth.available else None
    if w is None:
        add(
            "place.wealth_index",
            section,
            "Relative wealth index",
            Value.unavailable(wealth.note or "no relative wealth index"),
        )
        return None
    b = buildings
    n = len(b)
    hh = counted.households.astype(float)
    res = hh > 0
    ids = b.column("id").astype(str) if n else np.empty(0, str)
    pos = {str(k): i for i, k in enumerate(w.ids.tolist())}
    at = np.array([pos.get(str(k), -1) for k in ids.tolist()], dtype=np.int64)
    ok = res & (at >= 0)
    # a homestead's household is ranked on its homestead's roofed area in its cell
    home_at = np.zeros(len(w.ids), dtype=bool)
    home_at[at[ok & counted.homestead]] = True
    w = w.on_homesteads(home_at, run_tables)
    src = tuple(wealth.sources)
    rwi = w.rwi[at[ok]] if ok.any() else np.empty(0)
    err = w.err[at[ok]] if ok.any() else np.empty(0)
    spread = w.local_spread or {}
    med_rwi = float(np.nanmedian(rwi)) if len(rwi) else float("nan")
    med_err = float(np.nanmedian(err)) if len(err) else float("nan")
    add(
        "place.wealth_index",
        section,
        "Relative wealth index of the site's cells (median building)",
        Value(
            value=None if np.isnan(med_rwi) else round(med_rwi, 3),
            unit="index",
            tag=Tag.PROXY,
            sources=src,
            note=f"error {med_err:.2f} (Meta's estimate for the cell); "
            f"{len(w.tiles)} cell(s) under the site. CC BY-NC 4.0: fine for research, not for "
            "commercial use",
        ),
    )
    if spread.get("cells"):
        add(
            "place.wealth_index_error_over_spread",
            section,
            "The index's error over the spread between cells within 5 km",
            Value(
                value=spread.get("error_over_spread"),
                unit="ratio",
                tag=Tag.PROXY,
                sources=src,
                note=f"{spread['cells']} cells within 5 km range from {spread['rwi_min']} to "
                f"{spread['rwi_max']}, standard deviation {spread['rwi_sd_between_cells']}; one "
                f"cell's error is {spread['error_median']}. Above 1, one cell's error is larger "
                "than the differences between neighbouring cells, so the site's level of "
                "consumption is poorly pinned by the index even though the ranks within a cell "
                "are not",
            ),
        )
    dist: cw.ConsumptionDistribution | None = consumption.payload if consumption.available else None
    hs: cw.HouseholdSize | None = size.payload if size.available else None
    size_sources = tuple(size.sources) if size.available else ()
    own: str | None = None
    if hs is None and country_size is not None:
        value, basis, own_sources = country_size
        own = "the country table's persons per household for the site's country" + (
            f": {basis}" if basis else ""
        )
        hs = cw.HouseholdSize(mean=float(value), shares=(1.0,), label="national", source=own)
        size_sources = own_sources
    if dist is None or hs is None or not ok.any():
        add(
            "place.consumption",
            section,
            "Household consumption",
            Value.unavailable(consumption.note or size.note or "no consumption distribution"),
        )
        return None
    bw = cw.building_wealth(w, rho2, dist)
    per_person = bw.per_person_ppp_day[at[ok]]
    weights = (
        cw.first_household_weights(hh[ok], counted.homestead[ok]) if fill_from_site else hh[ok]
    )
    cons = cw.household_consumption(per_person, weights, dist, hs.mean)
    if not cw.consumption_usable(cons):
        # no building with a consumption per person, or no usable size: unavailable, never a
        # non-finite consumption
        add(
            "place.consumption",
            section,
            "Household consumption",
            Value.unavailable(
                "no building on the site has a consumption per person (none has a relative "
                "wealth index cell within two cells), so the households' consumption is unavailable"
            ),
        )
        return None
    if own is not None:
        # named only where the survey has no row, so a Mozambican site's record is as before
        cons = {**cons, "persons_source": own, "persons_tag": Tag.DEFAULT.value}
    lcu, usd = cons["household_month_lcu"], cons["household_month_usd"]
    uniq = np.unique(w.rwi[~np.isnan(w.rwi)])
    u = keyed.KeyedDraws(POPULATION_SEED, 1, "rwi-error", keyed.keys(uniq.tolist())).random(
        (POPULATION_DRAWS, len(uniq))
    )
    sub = cw.SiteWealthInputs(
        ids=w.ids[at[ok]],
        rwi=w.rwi[at[ok]],
        err=w.err[at[ok]],
        p_cell=w.p_cell[at[ok]],
        q=w.q[at[ok]],
        cell_note=w.cell_note[at[ok]],
        national=w.national,
        place=w.place,
    )
    band = cw.rwi_error_band(sub, rho2, dist, weights, hs.mean, u)
    cur = dist.currency
    per_day = cons["per_person_usd_2017ppp_day"]
    for label, key, i in (
        ("20th percentile household", "place.consumption_p20", 0),
        ("Median household", "place.consumption_median", 1),
        ("80th percentile household", "place.consumption_p80", 2),
    ):
        b_usd = band.get("median_household_month_usd") if i == 1 else None
        add(
            key,
            section,
            f"Consumption, {label} (a month)",
            Value(
                value=usd[i],
                unit="USD/month",
                tag=Tag.PROXY,
                sources=(*src, *consumption.sources, *size_sources),
                band=Band(p10=b_usd[0], p50=b_usd[1], p90=b_usd[2]) if b_usd else None,
                note=f"{cur} {lcu[i]:,.0f} a month at {dist.price_year} prices (USD {usd[i]:,.2f} "
                f"at {cur} {dist.fx_per_usd:g} per USD): {per_day[i]:.2f} "
                f"2017-PPP dollars a person a day times {hs.mean:g} persons"
                + (f" ({own}, a default)" if own else "")
                + ". The relative wealth "
                "index at the building's cell, adjusted by its footprint's rank among the "
                "cell's residential buildings (a homestead's household, its homestead's roofed "
                "area among the cell's homesteads), read against the World Bank's consumption "
                f"{distribution_words(dist)}. Consumption, not income: PIP measures "
                "consumption."
                + (
                    f" With each cell's index drawn within its error, the median household "
                    f"ranges USD {b_usd[0]:,.0f} to {b_usd[2]:,.0f} (P10 to P90)."
                    if b_usd
                    else ""
                ),
            ),
        )
    return {
        "tiles": list(w.tiles_run if run_tables and w.tiles_run else w.tiles),
        **({"ranked_among_tables": w.run_tables} if run_tables and w.run_tables else {}),
        "local_spread": spread,
        "consumption": cons,
        "rwi_error_band": band,
        "between_share": rho2,
        "national_percentile": [
            round(float(x), 4) for x in np.nanpercentile(bw.national[at[ok]], [10, 50, 90])
        ],
        "rural_percentile": [
            round(float(x), 4) for x in np.nanpercentile(bw.rural[at[ok]], [10, 50, 90])
        ],
    }
