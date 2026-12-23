"""Block 5's biomass reading, behind `block5.biomass_option`: the crop residue and the cattle dung
within reach, as fuel a year. A proxy reading, which sizes nothing itself: block 6 buys the
generators (`block6.biomass_supply`).

- **Residues.** MapSPAM 2020 cereal production (maize, rice, sorghum and the millets) in the
  disk of `biomass_radius_km` plus the outline's equivalent radius around its centre, each
  crop's tonnes times its residue-to-product ratio, times the recoverable share, give the
  dry residue a year; a gasifier genset turns it into electricity at `gasifier_kg_per_kwh`.
- **Biogas.** GLW4 cattle heads in the same disk, times the dung a head a day, the share
  collected, the biogas a kilogram and the electricity a cubic metre, over 365 days.

Each gridded cell counts by the share of it inside the disk, sampled on a 5 x 5 grid in the cell:
the weight productive use v2 reads its catchments with (`productive_v2._circle_weight`), so a cell
half inside counts half. Every ratio and yield is a placeholder (D) until the rows replace them.
MapSPAM's tonnes are CC BY-SA 4.0, so the reading carries IFPRI's attribution and licence wherever
it shows.

**The feedstock contract**. Each fuel is one versioned record a consumer reads without
reconstructing anything from rounded totals:

- a stable `fuel_id` (`residues`, `dung`), its physical basis and mass a year at full
  precision (dry residue tonnes; fresh dung collected, tonnes, beside its raw biogas m3);
- the ratio's basis: dry residue tonnes per tonne of MapSPAM's reported product, with no
  second moisture correction;
- one combined recoverable or collected share (competing uses, access and collection), applied
  once;
- one named net conversion (`conversion`): the gasifier's dry kg per net electrical kWh, or the
  biogas genset's net kWh per raw biogas m3, with its boundary, both D scenarios;
- the source's reference year, and a 365-day typical year (D): an actual year's 366-day
  conversion is not supported;

**Inputs are checked**. A setting outside its domain (a share outside 0 to 1, a negative or
non-finite yield, a gasifier needing 0 kg a kWh) is refused with its name. A crop with tonnes in the
disk and no residue ratio is not evaluated, by name, while the other crops and the other fuel are
kept. A source cell with a missing or negative value is left out and counted, and columns of unequal
length leave that fuel not evaluated.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core.block5.residue_season import ResidueSeason, build_season
from gisele.core.params import Param, param
from gisele.core.types import Artefact, Tag

DESIGN = "GISEle's biomass screening design"
PLACEHOLDER = f"{DESIGN}: a placeholder (D) until it is validated"

# the cereals whose straw and stover a gasifier burns, and the MapSPAM columns each reads
# (cassava stems are not a gasifier fuel, so cassava is not counted)
CEREALS: dict[str, tuple[str, ...]] = {
    "maize": ("maize_t",),
    "rice": ("rice_t",),
    "sorghum": ("sorghum_t",),
    "millet": ("pearl_millet_t", "small_millet_t"),
}
# MapSPAM 2020 and GLW4 are on 5 arc-minute cells
CELL_DEG = 1.0 / 12.0
OUT_OF_REACH = "none of the cut's {dataset} cells lies in the disk, so nothing was measured there"
# the 5 x 5 sampler's error on a uniform field, measured over 1,500 disk centres a case at 15
# degrees south and at the equator (printed)
SAMPLER_ERROR = (
    "Each cell's share inside the disk is sampled on a 5 x 5 grid, an approximation. On a "
    "uniform field it reads a 5 km disk's area between 12% under and 13% over, depending on "
    "where the disk sits on the grid, and about right on average; a 10 km disk within 6% and a "
    "15 km disk within 3%"
)
DAYS = 365
CONTRACT = "feedstock/1"
YEAR_BASIS = "a 365-day typical year (D): an actual year's 366-day conversion is not supported"
CHRONOLOGY = {
    "status": "not evaluated",
    "reason": "an annual-only reading: release dates, storage and expiry are read with "
    "the seasonal residue limit",
}
RATIO_BASIS = (
    "t of dry residue per t of MapSPAM's reported product, with no second moisture correction"
)
RECOVERY_SCOPE = "one combined share for competing uses, access and collection, applied once (D)"
REFERENCE_YEAR = {"residues": 2020, "dung": 2015}  # MapSPAM 2020, GLW4 2015

PARAMS: dict[str, Param] = {
    "biomass_option": param(
        True,
        None,
        "Biomass reading, provisional and on by default. On, the tool reads the crop "
        "residues and the cattle dung around the site, as tonnes a year and as the "
        "electricity a gasifier and a biogas genset could make from them. Off, nothing "
        "is read and the results are as before. Its sources and why it is on are in the "
        "methods record sources-on-by-default",
    ),
    "biomass_radius_km": param(
        5.0,
        "km",
        f"{PLACEHOLDER}: the disk is the outline's equivalent radius plus 5 km around its "
        "centre, as productive use v2 reads its catchments",
    ),
    "residue_ratio": param(
        {"maize": 1.0, "rice": 1.0, "sorghum": 1.0, "millet": 1.0},
        "t dry residue/t reported product",
        f"{PLACEHOLDER}: one residue-to-product ratio of 1.0 for every cereal until each "
        "crop's own ratio is set; tonnes of dry residue per tonne of MapSPAM's reported "
        "product, with no second moisture correction",
    ),
    "residue_recoverable_share": param(
        0.25, "share", f"{PLACEHOLDER}: the share of the residue that can be collected, 0.25"
    ),
    "gasifier_kg_per_kwh": param(
        1.3, "kg/kWh", f"{PLACEHOLDER}: a gasifier genset's dry residue per kWh, 1.3 kg"
    ),
    "dung_kg_per_head_day": param(
        10.0, "kg/head/day", f"{PLACEHOLDER}: the dung a head of cattle gives a day, 10 kg"
    ),
    "dung_collected_share": param(
        0.25, "share", f"{PLACEHOLDER}: the share of the dung collected, 0.25"
    ),
    "biogas_m3_per_kg": param(
        0.04, "m3/kg", f"{PLACEHOLDER}: the biogas a kilogram of fresh dung gives, 0.04 m3"
    ),
    "biogas_kwh_per_m3": param(
        1.8,
        "kWh/m3",
        f"{PLACEHOLDER}: a biogas genset's electricity a cubic metre, 1.8 kWh (about 6 kWh of "
        "heat at 30%)",
    ),
}


def circle_weight(
    clon: float, clat: float, radius_km: float, lon: np.ndarray, lat: np.ndarray, cell_deg: float
) -> np.ndarray:
    """The share of each gridded cell (a square of `cell_deg` centred on lon, lat) inside a
    disk: sampled on a 5 x 5 grid inside the cell, the weight productive use v2 reads its
    catchments with (`gisele.api.productive_v2._circle_weight`, the same arithmetic)."""
    offs = (np.arange(5) + 0.5) / 5 - 0.5
    ox, oy = np.meshgrid(offs * cell_deg, offs * cell_deg)
    kx = 111.32 * math.cos(math.radians(clat))
    px = (lon[:, None] + ox.ravel()[None, :] - clon) * kx
    py = (lat[:, None] + oy.ravel()[None, :] - clat) * 110.57
    out: np.ndarray = (np.hypot(px, py) <= radius_km).mean(axis=1)
    return out


class BiomassFuel(BaseModel):
    """One fuel's reading: what the disk holds, what can be collected, and the electricity a
    genset could make from it in a year, as the versioned feedstock record (`CONTRACT`)."""

    fuel_id: str  # "residues" or "dung", stable across versions
    contract: str = CONTRACT
    fuel: str  # "crop residues" or "cattle dung"
    genset: str  # "gasifier genset" or "biogas genset"
    available: bool
    resource: float  # cereal tonnes a year, or cattle heads
    resource_unit: str
    fuel_amount: float  # dry residue t a year, or biogas m3 a year
    fuel_unit: str
    kwh_year: float
    by_crop: dict[str, float] = {}  # residues: each cereal's tonnes in the disk
    mass_t_year: float = 0.0  # dry residue, or fresh dung collected, t a year (full precision)
    mass_basis: str = ""
    gas_m3_year: float | None = None  # dung: raw biogas m3 a year
    ratio_basis: str = ""  # residues: what the residue ratio means
    recovery_scope: str = RECOVERY_SCOPE
    conversion: dict[str, Any] = {}  # the one net conversion: id, boundary, value, unit
    reference_year: int | None = None
    year_days: int = DAYS
    year_basis: str = YEAR_BASIS
    seasonal: dict[str, str] = dict(CHRONOLOGY)
    not_evaluated: list[dict[str, Any]] = []  # crops or cells left out, and why
    formula: str
    source: str  # the dataset id and version it read, or why it read none
    cells: int  # the gridded cells with any share in the disk
    tag: Tag = Tag.PROXY
    note: str
    # the residues as cohorts by season, only with residue_seasonal on
    season: ResidueSeason | None = Field(default=None, exclude_if=lambda v: v is None)


class BiomassReading(BaseModel):
    """The biomass reading at the site: the disk, the two fuels and the attribution and licence of
    each dataset read."""

    centre: dict[str, float]
    radius_km: float
    disk_km2: float
    residues: BiomassFuel
    biogas: BiomassFuel
    attributions: list[dict[str, str]]
    note: str
    sampler: str = SAMPLER_ERROR  # the cell-share approximation, printed on the panel


def _cols(payload: dict[str, Any], *names: str) -> dict[str, np.ndarray]:
    return {n: np.asarray(payload.get(n) or [], dtype=float) for n in names}


def _finite(v: Any) -> float:
    x = float(v)
    if not math.isfinite(x):
        raise ValueError
    return x


def check_params(p: dict[str, Param]) -> None:
    """Refuse a setting outside its domain, by name: shares in 0 to 1, yields and ratios finite and
    not negative, the gasifier's kg a kWh above 0."""
    rules: list[tuple[str, str, Any]] = [
        ("residue_recoverable_share", "a share from 0 to 1", lambda x: 0.0 <= x <= 1.0),
        ("dung_collected_share", "a share from 0 to 1", lambda x: 0.0 <= x <= 1.0),
        ("gasifier_kg_per_kwh", "above 0 kg a kWh", lambda x: x > 0.0),
        ("dung_kg_per_head_day", "0 or more", lambda x: x >= 0.0),
        ("biogas_m3_per_kg", "0 or more", lambda x: x >= 0.0),
        ("biogas_kwh_per_m3", "0 or more", lambda x: x >= 0.0),
        ("biomass_radius_km", "0 or more", lambda x: x >= 0.0),
    ]
    for name, rule, ok in rules:
        v = p[name].value
        try:
            good = ok(_finite(v))
        except (TypeError, ValueError):
            good = False
        if not good:
            raise ValueError(f"block5.{name} = {v!r} is refused: it must be {rule}")
    for crop, v in dict(p["residue_ratio"].value).items():
        try:
            good = _finite(v) >= 0.0
        except (TypeError, ValueError):
            good = False
        if not good:
            raise ValueError(
                f"block5.residue_ratio[{crop!r}] = {v!r} is refused: it must be 0 or more"
            )


def _clean(
    cols: dict[str, np.ndarray], values: tuple[str, ...]
) -> tuple[dict[str, np.ndarray] | None, int, str]:
    """The cells with finite coordinates and finite, non-negative values; None with the reason
    when the columns are not aligned. Returns the kept cells and how many were left out."""
    lengths = {len(v) for v in cols.values()}
    if len(lengths) > 1:
        return None, 0, "the source's columns are not aligned (unequal lengths)"
    ok = np.isfinite(cols["lon"]) & np.isfinite(cols["lat"])
    for name in values:
        ok &= np.isfinite(cols[name]) & (cols[name] >= 0.0)
    dropped = int((~ok).sum())
    return {k: v[ok] for k, v in cols.items()}, dropped, ""


def read_biomass(
    cells: Artefact[dict[str, Any]],
    centre: tuple[float, float],
    area_km2: float,
    p: dict[str, Param],
) -> tuple[BiomassReading, list[str]]:
    """The two fuels in the disk around `centre` (lon, lat): `biomass_radius_km` plus the
    outline's equivalent radius, as productive use v2 reads its catchments. `cells` holds the
    MapSPAM and GLW4 cells near the site (`mapspam` and `glw4` in its payload, each with its
    `lon`, `lat` and value columns) and a provenance per dataset read."""
    check_params(p)
    warnings: list[str] = []
    clon, clat = centre
    radius = float(p["biomass_radius_km"].value) + math.sqrt(max(area_km2, 0.0) / math.pi)
    disk_km2 = math.pi * radius**2
    payload = cells.payload if cells.available else {}
    prov = {pr.dataset_id: pr for pr in cells.provenance}
    ratios = {str(k): float(v) for k, v in dict(p["residue_ratio"].value).items()}
    recoverable = float(p["residue_recoverable_share"].value)
    kg_per_kwh = float(p["gasifier_kg_per_kwh"].value)

    spam = payload.get("mapspam")
    spam_cols, spam_dropped, spam_why = (None, 0, "")
    if spam:
        names_all = tuple(c for cs in CEREALS.values() for c in cs)
        spam_cols, spam_dropped, spam_why = _clean(_cols(spam, "lon", "lat", *names_all), names_all)
    by_crop: dict[str, float] = {}
    crops_out: list[dict[str, Any]] = []
    if spam_cols is not None:
        w = circle_weight(clon, clat, radius, spam_cols["lon"], spam_cols["lat"], CELL_DEG)
        if not (w > 0).any():
            # a cut that does not reach the disk measures nothing: not evaluated, never zero
            spam_cols, spam_why = None, OUT_OF_REACH.format(dataset="MapSPAM 2020")
    if spam_cols is not None:
        by_crop = {
            crop: float(sum((spam_cols[c] * w).sum() for c in names))
            for crop, names in CEREALS.items()
        }
        # a crop with tonnes and no ratio is not evaluated, never counted as no residue
        crops_out = [
            {"crop": c, "cereal_t": by_crop[c], "reason": "no residue ratio for this crop"}
            for c in CEREALS
            if by_crop[c] > 0 and c not in ratios
        ]
        if spam_dropped:
            crops_out.append(
                {
                    "cells": spam_dropped,
                    "reason": "MapSPAM cells with a missing or negative value, left out",
                }
            )
    evaluated = [c for c in CEREALS if c in ratios]
    positive = [c for c in CEREALS if by_crop.get(c, 0.0) > 0]
    if spam_cols is not None and (not positive or any(c in ratios for c in positive)):
        residue_t = sum(by_crop[c] * ratios[c] for c in evaluated) * recoverable
        for row in crops_out:
            what = row.get("crop") or f"{row.get('cells')} cells"
            warnings.append(f"the biomass reading leaves out {what}: {row['reason']}")
        src = prov.get("mapspam-2020")
        season = None
        if "residue_seasonal" in p and bool(p["residue_seasonal"].value):
            cal = prov.get("ggcmi-crop-calendar")
            season, season_warnings = build_season(
                spam_cols,
                w,
                CEREALS,
                payload.get("ggcmi"),
                f"{cal.dataset_id}@{cal.version}" if cal else "ggcmi-crop-calendar",
                ratios,
                recoverable,
                kg_per_kwh,
                p,
                # the cohorts and the residue not evaluated must add up to this reading's annual
                # physical residue
                annual_residue_t=residue_t,
            )
            warnings.extend(season_warnings)
        residues = BiomassFuel(
            fuel_id="residues",
            fuel="crop residues",
            genset="gasifier genset",
            available=True,
            resource=sum(by_crop.values()),
            resource_unit="t/yr of cereals",
            fuel_amount=residue_t,
            fuel_unit="t/yr of dry residue",
            kwh_year=residue_t * 1000.0 / kg_per_kwh,
            by_crop=by_crop,
            mass_t_year=residue_t,
            mass_basis="dry residue, t a year",
            ratio_basis=RATIO_BASIS,
            conversion={
                "id": "gasifier-net-electric",
                "boundary": "net electrical kWh at the genset terminals, after the gasifier's "
                "own use (a D scenario, not measured plant performance)",
                "value": kg_per_kwh,
                "unit": "kg dry residue per net kWh",
            },
            reference_year=REFERENCE_YEAR["residues"],
            not_evaluated=crops_out,
            formula=(
                "sum over maize, rice, sorghum and millets of the tonnes in the disk x the "
                f"crop's residue ratio, x {recoverable:g} recoverable, x 1,000 kg/t / "
                f"{kg_per_kwh:g} kg/kWh"
            ),
            source=f"{src.dataset_id}@{src.version}" if src else "mapspam-2020",
            cells=int((w > 0).sum()),
            note=(
                "MapSPAM 2020 production in the disk, area-weighted; cassava is not counted "
                "(its stems are not a gasifier fuel). Collection cost and logistics, not the "
                "resource, are the usual limit"
            ),
            season=season,
        )
    else:
        why = (
            spam_why
            or (
                "no crop with tonnes in the disk has a residue ratio"
                if spam_cols is not None
                else ""
            )
            or cells.note
            or "MapSPAM 2020 is not in the catalogue for this country"
        )
        warnings.append(
            f"the biomass reading has no residue reading: {why}"
            if spam
            else "the biomass reading has no MapSPAM 2020 cells for the site"
        )
        residues = BiomassFuel(
            fuel_id="residues",
            fuel="crop residues",
            genset="gasifier genset",
            available=False,
            resource=0.0,
            resource_unit="t/yr of cereals",
            fuel_amount=0.0,
            fuel_unit="t/yr of dry residue",
            kwh_year=0.0,
            by_crop=by_crop,
            ratio_basis=RATIO_BASIS,
            reference_year=REFERENCE_YEAR["residues"],
            not_evaluated=[*crops_out, {"reason": why}] if spam else [],
            formula="",
            source=why,
            cells=0,
            note=f"not evaluated: {why}",
        )

    glw = payload.get("glw4")
    dung = float(p["dung_kg_per_head_day"].value)
    collected = float(p["dung_collected_share"].value)
    m3_per_kg = float(p["biogas_m3_per_kg"].value)
    kwh_per_m3 = float(p["biogas_kwh_per_m3"].value)
    glw_cols, glw_dropped, glw_why = (None, 0, "")
    if glw:
        glw_cols, glw_dropped, glw_why = _clean(
            _cols(glw, "lon", "lat", "cattle_heads"), ("cattle_heads",)
        )
    if glw_cols is not None:
        w = circle_weight(clon, clat, radius, glw_cols["lon"], glw_cols["lat"], CELL_DEG)
        if not (w > 0).any():
            glw_cols, glw_why = None, OUT_OF_REACH.format(dataset="GLW4")
    if glw_cols is not None:
        heads = float((glw_cols["cattle_heads"] * w).sum())
        fresh_t = heads * dung * collected * DAYS / 1000.0
        m3 = fresh_t * 1000.0 * m3_per_kg
        dropped = (
            [
                {
                    "cells": glw_dropped,
                    "reason": "GLW4 cells with a missing or negative value, left out",
                }
            ]
            if glw_dropped
            else []
        )
        for row in dropped:
            warnings.append(f"the biomass reading leaves out {row['cells']} cells: {row['reason']}")
        src = prov.get("glw4")
        biogas = BiomassFuel(
            fuel_id="dung",
            fuel="cattle dung",
            genset="biogas genset",
            available=True,
            resource=heads,
            resource_unit="head of cattle",
            fuel_amount=m3,
            fuel_unit="m3/yr of biogas",
            kwh_year=m3 * kwh_per_m3,
            mass_t_year=fresh_t,
            mass_basis="fresh dung collected, t a year",
            gas_m3_year=m3,
            recovery_scope="one combined collected share, applied once (D)",
            conversion={
                "id": "biogas-net-electric",
                "boundary": "net electrical kWh at the genset terminals per m3 of raw biogas "
                "(a D scenario, not methane volume and not measured plant performance)",
                "value": kwh_per_m3,
                "unit": "net kWh per m3 of raw biogas",
                "m3_per_kg": m3_per_kg,
            },
            reference_year=REFERENCE_YEAR["dung"],
            not_evaluated=dropped,
            formula=(
                f"heads in the disk x {dung:g} kg/head/day x {collected:g} collected x "
                f"{m3_per_kg:g} m3/kg x {kwh_per_m3:g} kWh/m3 x {DAYS} days"
            ),
            source=f"{src.dataset_id}@{src.version}" if src else "glw4",
            cells=int((w > 0).sum()),
            note="GLW4 2015 cattle in the disk, area-weighted",
        )
    else:
        why = glw_why or cells.note or "GLW4 is not in the catalogue for this country"
        warnings.append(
            f"the biomass reading has no biogas reading: {why}"
            if glw
            else "the biomass reading has no GLW4 cells for the site"
        )
        biogas = BiomassFuel(
            fuel_id="dung",
            fuel="cattle dung",
            genset="biogas genset",
            available=False,
            resource=0.0,
            resource_unit="head of cattle",
            fuel_amount=0.0,
            fuel_unit="m3/yr of biogas",
            kwh_year=0.0,
            mass_basis="fresh dung collected, t a year",
            recovery_scope="one combined collected share, applied once (D)",
            reference_year=REFERENCE_YEAR["dung"],
            not_evaluated=[{"reason": why}] if glw else [],
            formula="",
            source=why,
            cells=0,
            note=f"not evaluated: {why}",
        )

    attributions = [
        {
            "dataset": f"{pr.dataset_id}@{pr.version}",
            "licence": pr.licence or "",
            "attribution": pr.attribution or "",
        }
        for pr in sorted(cells.provenance, key=lambda x: x.dataset_id)
    ]
    reading = BiomassReading(
        centre={"lon": round(clon, 6), "lat": round(clat, 6)},
        radius_km=round(radius, 3),
        disk_km2=round(disk_km2, 3),
        residues=residues,
        biogas=biogas,
        attributions=attributions,
        note=(
            "a screening reading at placeholder ratios (D), tagged proxy: the fuel is a "
            "yearly total here, block 6 sizes the gensets on it, and the seasonal "
            "residue limit, when on, reads the residues as dated cohorts"
        ),
    )
    return reading, warnings
