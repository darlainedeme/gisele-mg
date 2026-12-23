"""The plot finder works on ESA WorldCover's 10 m grid over the site and a buffer.
A cell is suitable when its land cover allows a PV field (bare, grass, shrub,
moss; cropland and trees with a penalty; never built-up, water, wetland or
mangrove), its slope is under the threshold, it lies outside water, wetland and
protected areas, beyond the generator setback from every building and within
reach of a road but off it. A plot is a rectangle of the required area (first
guess of kWp times square metres per kWp times the spacing factor, plus the
power house) lying wholly on suitable cells; a summed-area table finds every
such position at once. Positions are scored by distance to the load centre, to
the anchor load if one is pinned, to the road, by slope and by the land-cover
penalty, and the best non-overlapping ones are ranked. The best is proposed;
its centre is block 7's root unless the user drags it (a run parameter that
block 7 reads, so dragging never re-runs this block or block 6).

The hydro and biomass flags still say "parked"; the readings below carry the sources. The wind flag
reads the mean speed at 50 m from the Global Wind Atlas mirror (`wind_flag` holds the rule). The
wind reading at the hub, behind `wind_option`, is `gisele.core.block5.wind`; the biomass reading,
behind `biomass_option`, is `gisele.core.block5.biomass`; the hydro reading, behind `hydro_option`,
is `gisele.core.block5.hydro`. With the biomass reading off, the biomass flag is the default's.
"""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer
from scipy.spatial import cKDTree

from gisele.core.block1.context import PROTECTED_CLASSES, WORLDCOVER_CLASSES
from gisele.core.block1.people import COUNTRY as COUNTRY_NAME
from gisele.core.block5.biomass import PARAMS as BIOMASS_PARAMS
from gisele.core.block5.biomass import BiomassReading, read_biomass
from gisele.core.block5.hydro import PARAMS as HYDRO_PARAMS
from gisele.core.block5.hydro import HydroReading, read_hydro
from gisele.core.block5.hydro_reaches import PARAMS as REACH_PARAMS
from gisele.core.block5.hydro_reaches import (
    Country,
    ReachesReading,
    read_reaches,
    with_access_roads,
)
from gisele.core.block5.residue_season import PARAMS as SEASON_PARAMS
from gisele.core.block5.solar_range import YieldRange, yield_range
from gisele.core.block5.wind import PARAMS as WIND_PARAMS
from gisele.core.block5.wind import WindReading, read_wind
from gisele.core.features import Feature
from gisele.core.geojson import Layer, feature_collection
from gisele.core.geometry import WGS84, project, project_xy
from gisele.core.params import Param, param, resolve
from gisele.core.solar import solar_source
from gisele.core.types import AOI, Artefact, FeatureSet, RasterWindow, Status, Tag, Value

CODE_VERSION = "block5/33"
UNSELECTED_OUTPUT_VERSION = "block5/25"
SOURCES_OUTPUT_VERSION = "block5/25"
SPEC = "docs/methods/06-site-and-resource.md"

PARAMS: dict[str, Param] = {
    "m2_per_kwp": param(8.0, "m2/kWp", f"{SPEC}: 8 m2 per kWp until the country row"),
    "spacing_factor": param(1.5, None, f"{SPEC}: row spacing factor 1.5"),
    "powerhouse_m2": param(
        60.0, "m2", "power house with batteries, inverters and a generator bay, placeholder"
    ),
    "max_slope_pct": param(10.0, "%", f"{SPEC}: slope under 10%"),
    "dwelling_setback_m": param(
        50.0,
        "m",
        f"{SPEC}: generator setback, a fixed default, open until a country rule",
    ),
    "max_road_distance_m": param(
        300.0,
        "m",
        "access: the plot within 300 m of a road, placeholder; read only with road_exclusion on",
    ),
    "road_exclusion": param(
        False,
        None,
        "the earlier road rule, kept as a named sensitivity: on, every cell more than "
        "max_road_distance_m from a mapped road is masked out and the score charges "
        "weight_road_per_100m, as before; off, the default, a road is a cost, not a bar: no cell "
        "is masked for its distance and the score drops it, and each plot's distance to the "
        "nearest mapped road is priced as an access track (block 8's access_track line, and block "
        "7's comparison of plots). Village maps miss the most roads, so the rule failed the "
        "least-mapped sites first",
    ),
    "access_track_min_m": param(
        0.0,
        "m",
        "placeholder (D): a plot this close to a mapped road needs no access track; whether the "
        "sources give such a distance is being checked",
    ),
    "access_search_m": param(
        5000.0,
        "m",
        "a plot's access is measured to the nearest mapped road within this distance, block "
        "2's road search (road_search_m); beyond it the plot reads 'no mapped road within "
        "5 km: access not priced' and block 10 reads the access risk as high",
    ),
    "road_clearance_m": param(10.0, "m", "the carriageway and its verge stay clear"),
    "water_line_clearance_m": param(15.0, "m", "rivers and streams stay clear"),
    "search_buffer_m": param(500.0, "m", "plots are searched over the site and 500 m around it"),
    "plot_fit_loop": param(
        True,
        None,
        "the plot-PV loop: on, the default, once block 6 has sized the PV on both lenses, a field "
        "and power house (the larger lens's PV x m2_per_kwp x spacing_factor + powerhouse_m2) "
        "larger than the chosen plot, or no plot at all, runs block 5 again once with that PV as "
        "the plot's hint, block 7 onward following in the run that continues it; off, the plot is "
        "sized for the first guess alone. The PV is never cut to fit the land: a shortfall is said",
    ),
    "wide_search_m": param(
        1000.0,
        "m",
        "placeholder (D): on the plot-PV loop's pass, where no cell within search_buffer_m is "
        "suitable, plots are searched this far around the site before the network roots at the "
        "load centre; a plot found there carries its longer access track like any other",
    ),
    "kwh_per_household_day": param(
        0.34,
        "kWh/day",
        "first guess of the PV size only: the DRE Atlas flat demand lands near 0.34 kWh a day "
        "per household, inside the range metered at public mini-grids",
    ),
    "public_kwh_day": param(4.0, "kWh/day", "first guess only: a public facility (block 3)"),
    "pv_oversize": param(1.3, None, "first guess only: PV sized 30% above the average load"),
    "plot_growth_margin": param(
        1.5,
        None,
        "the plot is sized for 1.5 times the first guess, so the system block 6 sizes usually "
        "fits; block 6 checks the real size against the plot",
    ),
    "weight_load_per_km": param(1.0, "per km", "score: distance to the load centre"),
    "weight_anchor_per_km": param(0.5, "per km", "score: distance to the anchor load"),
    "weight_road_per_100m": param(
        0.2,
        "per 100 m",
        "score: distance to the road, unsourced; read only with road_exclusion on (off, the "
        "distance is priced as an access track instead, so it is never counted twice)",
    ),
    "weight_slope_per_pct": param(0.05, "per %", "score: slope"),
    "penalty_cropland": param(0.3, None, f"{SPEC}: cropland allowed with a penalty"),
    "penalty_trees": param(0.6, None, f"{SPEC}: tree cover allowed with a clearing penalty"),
    "candidates": param(5, "plots", "ranked plots proposed"),
    "wind_threshold_ms": param(5.5, "m/s", f"{SPEC}: wind worth a study above 5.5 m/s"),
    "solar_fallback_nasa": param(
        False,
        None,
        "the solar year when PVGIS gives none, an outage past the fetch's ten minutes or a refusal "
        "of the point: off, the default, the run fails and says PVGIS gave no year; on, NASA "
        "POWER's hourly 2023 year through a simple PV model (isotropic sky, NOCT, 14% losses), "
        "tagged proxy, kept under its own key and never reused for a run with the switch off",
    ),
    "solar_uncertainty": param(
        True,
        None,
        "the one-year solar yield exceeded in 50, 90, 95 and 99% of years, beside the typical "
        "year: on, the default, block 5 reports them from PVGIS's years (empirical and normal from "
        "SD_y) and, labelled apart, with 5% satellite, 2% model and 2% loss uncertainty added; "
        "off, no probability label. Reports only: either way block 6 sizes on the typical year and "
        "no number moves",
    ),
    # the wind reading, behind wind_option, on by default
    **WIND_PARAMS,
    # the biomass reading, behind biomass_option, on by default
    **BIOMASS_PARAMS,
    # the hydro screening reading, behind hydro_option, on by default
    **HYDRO_PARAMS,
    # the hydro reaches and schemes, behind hydro_option, on by default
    **REACH_PARAMS,
    # the seasonal residue limit, behind residue_seasonal, on by default, read only with the biomass
    # reading on
    **SEASON_PARAMS,
}

COVER_OK = {60, 30, 20, 100}
COVER_PENALISED = {40: "penalty_cropland", 10: "penalty_trees"}
LAND_STATUS_CLASSES = ("education", "cemetery", "religious", "medical")
PUBLIC_SUBTYPES_OVERLAP = ("school", "religious", "health")
SETTLEMENT_SUBTYPES = ("locality", "neighborhood", "macrohood", "microhood", "localadmin")
SHADING_NOTE = (
    "the PVGIS horizon covers terrain; near-field shading by trees and buildings is not computed"
)


class ResourceSummary(BaseModel):
    source: str
    database: str
    tag: Tag
    annual_kwh_per_kwp: Value
    annual_kwh_per_kwp_longterm: Value
    monthly_kwh_per_kwp: list[float]
    monthly_kwh_per_kwp_longterm: list[float]
    peak_kw_per_kwp: float
    capacity_factor: float
    per_year_kwh_per_kwp: dict[str, float]
    # every year's annual yield of the database, 365 days each, and their spread
    annual_kwh_per_kwp_by_year: dict[str, float] = Field(default_factory=dict)
    yield_range: YieldRange | None = None
    tmy_months: list[dict[str, int]]
    horizon: list[dict[str, float]]
    mounting: dict[str, Any]
    utc_offset_h: int
    atlas_pvout_kwh_per_kwp: Value
    atlas_ghi_kwh_m2: Value
    ratio_to_atlas: Value
    note: str | None = None
    shading_note: str = SHADING_NOTE
    # which solar year the run sized on: `gisele.core.solar.solar_source`
    solar_source: dict[str, Any] = Field(default_factory=dict)
    # SARAH3's holes and what filled them: the rule, the database, the hours filled in every year
    # and in the typical year, and the typical year's days that had them
    holes: dict[str, Any] = Field(default_factory=dict)


class LandStatus(BaseModel):
    landcover: str
    overlaps: list[str]
    inside_study_area: bool
    inside_settlement: Value
    tenure: str = "a field item, always: the field plan carries it"


class Plot(BaseModel):
    rank: int
    lon: float
    lat: float
    area_m2: float
    width_m: float
    height_m: float
    score: float
    components: dict[str, float]
    landcover: str
    polygon: dict[str, Any]
    # the desk's land checks on this plot, on every plot: the pick step reads the chosen plot's, and
    # a plot that overlaps a land use or a public building is not one block 7 moves the power house
    # to
    land_status: LandStatus | None = None
    # the plot's edge to the nearest mapped road within access_search_m, None beyond it or with no
    # road mapped, and why; block 8 prices it as an access track
    access_road_m: float | None = None
    access_note: str | None = None


FitStep = Literal["fits", "largest", "wider", "wider_largest", "none"]


class PlotFit(BaseModel):
    """What the plot-PV loop's pass of block 5 found: the PV it searched for, the land the field and
    power house need, which search found the plot and how much land is short. Only a run the loop
    continues carries it."""

    kwp_hint: float
    lens: str | None = None
    from_run_id: str | None = None
    # the PV the plots are sized for: the hint, or block 5's first guess with its margin
    # where that is the larger (a site with no plot whose block 6 sized less)
    kwp_sized: float
    need_m2: float
    # fits: a plot of the full size within search_buffer_m; largest: none, the largest the
    # suitable ground there holds; wider and wider_largest: the same within wide_search_m,
    # since no cell within search_buffer_m was suitable; none: no suitable cell in either
    step: FitStep
    search_m: float
    plot_m2: float | None = None
    short_m2: float | None = None
    # the rule that keeps the most cells out of the last search, and its cells
    main_exclusion: str | None = None
    main_exclusion_cells: int | None = None
    text: str
    tag: Tag = Tag.DEFAULT


class SitingResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    site_id: str
    aoi_hash: str
    resource: ResourceSummary | None
    kwp_first_guess: Value
    required_area_m2: Value
    load_centre: dict[str, float]
    candidates: list[Plot]
    chosen: Plot | None
    root: dict[str, Any]
    land_status: LandStatus | None
    flags: dict[str, Value]
    secondary_substations: Value
    grid: dict[str, Any]
    warnings: list[str]
    parameters: dict[str, Value]
    # the plot-PV loop's pass only; None on every other run
    fit: PlotFit | None = None
    # the wind reading, with block5.wind_option on; off, the key is left out, so the output keeps
    # the default's bytes
    wind: WindReading | None = None
    # the biomass reading, with block5.biomass_option on; off, the key is left out, so the output
    # keeps the default's bytes
    biomass: BiomassReading | None = None
    # the hydro screening reading, with block5.hydro_option on; off, the key is left out, so the
    # output keeps the default's bytes
    hydro: HydroReading | None = None
    # the hydro reaches and schemes, with hydro_option on; off, left out
    hydro_reaches: ReachesReading | None = None
    code_version: str = CODE_VERSION
    layers: dict[str, Any] = Field(default_factory=dict, exclude=True)
    # the typical year and the per-year series, kW per kWp, for block 6's file
    series: dict[str, Any] = Field(default_factory=dict, exclude=True)

    @model_serializer(mode="wrap")
    def _wind_only_when_read(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.wind is None:
            data.pop("wind", None)
        if self.biomass is None:
            data.pop("biomass", None)
        if self.hydro is None:
            data.pop("hydro", None)
        if self.hydro_reaches is None:
            data.pop("hydro_reaches", None)
        return data


@dataclass
class SitingInputs:
    site_id: str
    aoi: AOI
    buildings: FeatureSet  # the twin's building table
    roads: FeatureSet
    water: FeatureSet
    land_use: FeatureSet
    landcover: Artefact[RasterWindow]
    dem: Artefact[RasterWindow]
    solar: Artefact[dict[str, Any]]
    solar_atlas: Artefact[dict[str, Any]]
    divisions: FeatureSet | None = None
    wind_atlas: Artefact[dict[str, Any]] | None = None
    # the wind reading's inputs, with wind_option on: the atlas's 10 m and 50 m cells around the
    # site and the hourly wind of the solar typical year
    wind_cells: Artefact[dict[str, Any]] | None = None
    wind_point: Artefact[dict[str, Any]] | None = None
    # the biomass reading's input, with biomass_option on: the MapSPAM 2020 and GLW4 cells around
    # the site
    biomass_cells: Artefact[dict[str, Any]] | None = None
    # the hydro reading's inputs, with hydro_option on: Overture's water lines and GLO-30 over the
    # reading's radius around the outline
    water_hydro: FeatureSet | None = None
    dem_hydro: Artefact[RasterWindow] | None = None
    # the HydroRIVERS reaches with RiverATLAS's discharge over the same radius, and
    # whether the run is part of a batch (a batch may size reaches that pass)
    reaches_hydro: Artefact[FeatureSet | None] | None = None
    batch: bool = False
    anchors: list[tuple[float, float]] = field(default_factory=list)
    kwp_hint: float | None = None
    # where the hint came from, on the plot-PV loop's pass: the lens whose PV it is and the run the
    # loop continues
    hint_from: dict[str, Any] = field(default_factory=dict)
    assumptions: dict[str, Any] = field(default_factory=dict)
    features: tuple[Feature, ...] = ()
    # the mapped roads within block 2's 5 km search of the plots: a plot's access is measured to
    # them; the site's own roads (`roads`) stand in when none are given
    roads_access: FeatureSet | None = None
    # the lon/lat box `roads_access` was read in: a scheme's road search knows how far around its
    # powerhouse the mapped roads were read. None: not known
    roads_access_bounds: tuple[float, float, float, float] | None = None


def wind_flag(mean_speed_ms: float | None, threshold_ms: float) -> bool | None:
    """Wind worth a study: mean speed at 50 m above the threshold."""
    if mean_speed_ms is None or not np.isfinite(mean_speed_ms):
        return None
    return bool(mean_speed_ms > threshold_ms)


def required_area(kwp: float, p: dict[str, Param]) -> float:
    return float(
        kwp * float(p["m2_per_kwp"].value) * float(p["spacing_factor"].value)
        + float(p["powerhouse_m2"].value)
    )


# --------------------------------------------------------------------------- resource


def summarise_resource(
    solar: Artefact[dict[str, Any]],
    atlas: Artefact[dict[str, Any]],
    uncertainty: bool = True,
) -> tuple[ResourceSummary | None, dict[str, np.ndarray]]:
    """The solar year's summary and its hourly series for block 6. `uncertainty`, the Study options
    switch, puts the P50 to P99 labels beside the typical year; it changes no series and no other
    field."""
    if not solar.available or not solar.payload:
        return None, {}
    p = solar.payload
    kw = np.asarray(p["pv_kw_per_kwp"], dtype=np.float64)
    months = np.cumsum([0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]) * 24
    monthly = [round(float(kw[a:b].sum()), 3) for a, b in itertools.pairwise(months)]
    tag = solar.tag
    src = solar.sources
    annual = float(kw.sum())
    atlas_pv = atlas.payload.get("PVOUT") if atlas.available else None
    atlas_ghi = atlas.payload.get("GHI") if atlas.available else None
    series = {"typical": kw}
    per_year = {}
    for y, vals in sorted(p.get("per_year", {}).items()):
        arr = np.asarray(vals, dtype=np.float64)
        series[f"y{y}"] = arr
        per_year[y] = round(float(arr.sum()), 2)
    summary = ResourceSummary(
        source=str(p["source"]),
        database=str(p.get("database", "")),
        # the year's record without when it was read: the run's manifest and ledger say that
        solar_source={
            k: v for k, v in solar_source(solar.provenance).items() if k != "retrieved_at"
        },
        tag=tag,
        annual_kwh_per_kwp=Value(
            value=round(annual, 2),
            unit="kWh/kWp/year",
            tag=tag,
            sources=src,
            note="typical year, PV output of 1 kWp at the site",
        ),
        annual_kwh_per_kwp_longterm=Value(
            value=round(float(p.get("annual_kwh_per_kwp_longterm", annual)), 2),
            unit="kWh/kWp/year",
            tag=tag,
            sources=src,
            note="long-term average over the database years",
        ),
        monthly_kwh_per_kwp=monthly,
        monthly_kwh_per_kwp_longterm=[
            round(float(v), 3) for v in p.get("monthly_kwh_per_kwp_longterm", [])
        ],
        peak_kw_per_kwp=round(float(kw.max()), 4),
        capacity_factor=round(annual / 8760.0, 4),
        per_year_kwh_per_kwp=per_year,
        annual_kwh_per_kwp_by_year={
            str(k): float(v) for k, v in (p.get("annual_kwh_per_kwp_by_year") or {}).items()
        },
        yield_range=yield_range(p, annual, tag, src, shown=uncertainty),
        tmy_months=[
            {"month": int(m["month"]), "year": int(m["year"])} for m in p.get("tmy_months", [])
        ],
        horizon=[{k: float(v) for k, v in h.items()} for h in p.get("horizon", [])],
        mounting=dict(p.get("mounting", {})),
        holes=dict(p.get("holes") or {}),
        utc_offset_h=int(p.get("utc_offset_h", 0)),
        atlas_pvout_kwh_per_kwp=(
            Value(value=atlas_pv, unit="kWh/kWp/year", tag=Tag.PROXY, sources=atlas.sources)
            if atlas_pv is not None
            else Value.unavailable(atlas.note or "no Global Solar Atlas value at the site")
        ),
        atlas_ghi_kwh_m2=(
            Value(value=atlas_ghi, unit="kWh/m2/year", tag=Tag.PROXY, sources=atlas.sources)
            if atlas_ghi is not None
            else Value.unavailable(atlas.note or "no Global Solar Atlas value at the site")
        ),
        ratio_to_atlas=(
            Value(
                value=round(annual / float(atlas_pv), 4),
                unit="ratio",
                tag=Tag.PROXY,
                note="typical-year PV output over the Global Solar Atlas PVOUT (spec test 1: "
                "within 5%)",
            )
            if atlas_pv
            else Value.unavailable("no atlas value to compare")
        ),
        note=solar.note,
    )
    return summary, series


# --------------------------------------------------------------------------- the plot finder


def _cell_grid(win: RasterWindow) -> tuple[np.ndarray, np.ndarray]:
    a, _b, c, _d, e, f = win.transform
    h, w = win.data.shape
    xs = c + (np.arange(w) + 0.5) * a
    ys = f + (np.arange(h) + 0.5) * e
    return np.meshgrid(xs, ys)


def _slope_pct(dem: RasterWindow, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Slope in percent at points, from the DEM's gradient in metres."""
    a, _b, _c, _d, e, _f = dem.transform
    lat0 = float(np.nanmean(lat)) if lat.size else 0.0
    dx = abs(a) * 111_320.0 * np.cos(np.radians(lat0))
    dy = abs(e) * 110_574.0
    z = dem.data.astype(np.float64)
    if z.shape[0] < 2 or z.shape[1] < 2:
        return np.zeros(lon.shape)
    gy, gx = np.gradient(z, dy, dx)
    slope = 100.0 * np.hypot(gx, gy)
    grid = RasterWindow(data=slope, transform=dem.transform, crs=dem.crs, nodata=None)
    return grid.sample(lon.ravel(), lat.ravel()).reshape(lon.shape)


def _nearest(tree: cKDTree | None, pts: np.ndarray) -> np.ndarray:
    if tree is None:
        return np.full(len(pts), np.inf)
    d, _ = tree.query(pts, k=1)
    out: np.ndarray = np.asarray(d, dtype=np.float64)
    return out


def _line_points(lines: np.ndarray, step: float) -> np.ndarray:
    if len(lines) == 0:
        return np.empty((0, 2))
    dense = shapely.segmentize(lines, step)
    return np.asarray(shapely.get_coordinates(dense))


def _mask_in(polys: list[Any], x: np.ndarray, y: np.ndarray) -> np.ndarray:
    out = np.zeros(x.shape, dtype=bool)
    for g in polys:
        if g is None or g.is_empty:
            continue
        out |= shapely.contains_xy(g, x, y)
    return out


def load_centre(
    buildings: FeatureSet, crs: str
) -> tuple[np.ndarray | None, np.ndarray, np.ndarray]:
    """Weighted centre of demand in metres (households, 3 per public facility, 2 per
    commercial or industrial building), and the building centroids in metres."""
    if len(buildings) == 0:
        return None, np.empty((0, 2)), np.empty(0)
    x, y = project_xy(
        buildings.column("lon").astype(float), buildings.column("lat").astype(float), WGS84, crs
    )
    klass = buildings.column("class").astype(str)
    w = np.where(klass == "residential", buildings.column("households").astype(float), 0.0)
    w = np.where(klass == "public", 3.0, w)
    w = np.where(np.isin(klass, ["commercial", "industrial"]), 2.0, w)
    xy = np.column_stack([x, y])
    if w.sum() <= 0:
        w = np.ones(len(buildings))
    centre = np.array([np.average(x, weights=w), np.average(y, weights=w)])
    return centre, xy, buildings.column("area_m2").astype(float)


def find_plots(
    inp: SitingInputs, p: dict[str, Param], need_m2: float, shrink: bool = False
) -> dict[str, Any]:
    """Suitability, feasible positions and ranked plots. With `shrink`, the plot-PV loop's pass:
    where no plot of `need_m2` fits on the suitable ground, the largest square one that does,
    `largest` set in the answer."""
    crs = inp.aoi.crs
    win = inp.landcover.payload
    out: dict[str, Any] = {"candidates": [], "warnings": [], "grid": {}}
    pv_areas = [shapely.geometry.shape(f.geometry) for f in inp.features if f.kind == "pv_area"]

    def no_pv_plot(reason: str) -> None:
        if pv_areas:
            raise ValueError(f"pv_area has no valid plot: {reason}")

    if not inp.landcover.available or win.data.size == 0:
        no_pv_plot("no land cover available to check cells")
        out["warnings"].append("no land cover for the site: plots cannot be searched")
        return out
    lon, lat = _cell_grid(win)
    xm, ym = project_xy(lon.ravel(), lat.ravel(), WGS84, crs)
    xm, ym = xm.reshape(lon.shape), ym.reshape(lon.shape)
    aoi_m = project(inp.aoi.shape(), WGS84, crs)
    search = aoi_m.buffer(float(p["search_buffer_m"].value))
    inside = shapely.contains_xy(search, xm, ym)
    excluded = np.zeros(inside.shape, dtype=bool)
    if inp.features:
        # Whole raster cells: a centre-only test could let a plot cross an exclusion
        # or protrude beyond a narrow or concave PV area.
        a, _b, c, _d, e, f0 = win.transform
        h, w = lon.shape
        # Match the affine edges of the plot polygons. Centre +/- half a cell can
        # round differently and reject an exactly matching PV area.
        xs = c + np.arange(w + 1) * a
        ys = f0 + np.arange(h + 1) * e
        cells = shapely.box(xs[:-1][None, :], ys[:-1][:, None], xs[1:][None, :], ys[1:][:, None])
        if pv_areas:
            # prepared: tested against every raster cell of the search window
            allowed = shapely.union_all(pv_areas)
            shapely.prepare(allowed)
            inside &= shapely.covers(allowed, cells)
            if not inside.any():
                no_pv_plot("too small for a whole land-cover cell within the search area")
        exclusions = [
            shapely.geometry.shape(f.geometry)
            for f in inp.features
            if f.kind == "land_class" and f.properties.get("land_class") in ("no_go_pv", "water")
        ]
        if exclusions:
            barrier = shapely.union_all(exclusions)
            shapely.prepare(barrier)
            excluded = shapely.intersects(barrier, cells)
    cover = win.data.astype(np.int64)
    penalty = np.zeros(cover.shape)
    ok = np.isin(cover, list(COVER_OK))
    for code, name in COVER_PENALISED.items():
        hit = cover == code
        ok |= hit
        penalty[hit] = float(p[name].value)
    reasons: Counter[str] = Counter()
    # each rule's own cells, whatever else they fail
    rules: dict[str, np.ndarray] = {}
    suitable = inside & ok
    reasons["land cover"] = int((inside & ~ok).sum())
    rules["land cover"] = inside & ~ok
    # slope
    if inp.dem.available and inp.dem.payload.data.size:
        slope = _slope_pct(inp.dem.payload, lon, lat)
        slope = np.where(np.isfinite(slope), slope, 0.0)
    else:
        slope = np.zeros(cover.shape)
        out["warnings"].append("no DEM: slope not checked")
    steep = slope >= float(p["max_slope_pct"].value)
    reasons["slope"] = int((suitable & steep).sum())
    rules["slope"] = inside & steep
    suitable &= ~steep
    # buildings: the setback from every footprint
    centre, bxy, barea = load_centre(inp.buildings, crs)
    pts = np.column_stack([xm.ravel(), ym.ravel()])
    if len(bxy):
        # distance to each of the nearest buildings less half its footprint's diagonal (a
        # conservative edge distance), the smallest over the eight nearest
        k = min(8, len(bxy))
        d_k, i_k = cKDTree(bxy).query(pts, k=k)
        d_k, i_k = np.asarray(d_k).reshape(len(pts), k), np.asarray(i_k).reshape(len(pts), k)
        radius = np.sqrt(np.where(np.isfinite(barea), barea, 0.0)) * 0.71
        d_edge = np.min(d_k - radius[i_k], axis=1).reshape(cover.shape)
        near = d_edge < float(p["dwelling_setback_m"].value)
        reasons["dwelling setback"] = int((suitable & near).sum())
        rules["dwelling setback"] = inside & near
        suitable &= ~near
    # roads: off the carriageway, within reach
    roads = inp.roads
    road_lines = (
        project(roads.geometry[roads.column("subtype") == "road"], WGS84, crs)
        if len(roads)
        else np.empty(0, dtype=object)
    )
    rpts = _line_points(np.asarray(road_lines, dtype=object), 10.0)
    d_road = _nearest(cKDTree(rpts) if len(rpts) else None, pts).reshape(cover.shape)
    on_road = d_road < float(p["road_clearance_m"].value)
    # the 300 m rule only as its sensitivity: by default a road is a cost, not a bar
    road_rule = bool(p["road_exclusion"].value)
    far = (
        d_road > float(p["max_road_distance_m"].value)
        if road_rule
        else np.zeros(d_road.shape, dtype=bool)
    )
    reasons["on a road"] = int((suitable & on_road).sum())
    rules["on a road"] = inside & on_road
    if road_rule:
        reasons["far from a road"] = int((suitable & ~on_road & far).sum())
        rules["far from a road"] = inside & ~on_road & far
    suitable &= ~on_road & ~far
    # water, wetland and protected areas (polygons), and a clearance from water lines
    water = inp.water
    wpolys, wlines = [], []
    if len(water):
        wg = project(water.geometry, WGS84, crs)
        for g in wg:
            if g.geom_type in ("Polygon", "MultiPolygon"):
                wpolys.append(g)
            elif g.geom_type in ("LineString", "MultiLinestring", "MultiLineString"):
                wlines.append(g)
    in_water = _mask_in([g for g in wpolys if g.intersects(search)], xm, ym)
    wl_pts = _line_points(np.asarray(wlines, dtype=object), 10.0)
    near_line = (
        _nearest(cKDTree(wl_pts), pts).reshape(cover.shape)
        < float(p["water_line_clearance_m"].value)
        if len(wl_pts)
        else np.zeros(cover.shape, dtype=bool)
    )
    reasons["water"] = int((suitable & (in_water | near_line)).sum())
    rules["water"] = inside & (in_water | near_line)
    suitable &= ~in_water & ~near_line
    lu = inp.land_use
    protected: list[Any] = []
    if len(lu):
        is_prot = (lu.column("subtype") == "protected") | np.isin(
            lu.column("class"), list(PROTECTED_CLASSES)
        )
        protected = [g for g in project(lu.geometry[is_prot], WGS84, crs) if g.intersects(search)]
    in_prot = _mask_in(protected, xm, ym)
    reasons["protected area"] = int((suitable & in_prot).sum())
    rules["protected area"] = inside & in_prot
    suitable &= ~in_prot
    if inp.features:
        reasons["user no_go_pv or water"] = int((suitable & excluded).sum())
        rules["user no_go_pv or water"] = inside & excluded
        suitable &= ~excluded
    fails, alone = rule_counts(rules)

    def pv_failure() -> None:
        checks = ", ".join(f"{k} ({v} cells)" for k, v in sorted(reasons.items()) if v)
        no_pv_plot(
            f"too small or fragmented for {need_m2:.0f} m2 after suitability checks"
            + (f": {checks}" if checks else "")
        )

    a_deg, _b, _c, _d, e_deg, _f = win.transform
    lat0 = float(np.mean(lat))
    cell_w = abs(a_deg) * 111_320.0 * np.cos(np.radians(lat0))
    cell_h = abs(e_deg) * 110_574.0
    out["grid"] = {
        "cells": int(inside.sum()),
        "suitable": int(suitable.sum()),
        "suitable_share": round(float(suitable.sum()) / max(int(inside.sum()), 1), 4),
        "cell_m": [round(cell_w, 2), round(cell_h, 2)],
        # each cell counted once, under the first rule above that excludes it
        "excluded_by": {k: v for k, v in sorted(reasons.items()) if v},
        # every rule a cell fails, whatever the order: the cells that fail each rule, and those that
        # fail it and no other, which that rule alone keeps out
        "fails_by": fails,
        "fails_only_by": alone,
    }
    side = float(np.sqrt(need_m2))
    sx, sy = max(1, int(np.ceil(side / cell_w))), max(1, int(np.ceil(side / cell_h)))
    h, w = suitable.shape
    full = (sx, sy)
    if shrink:  # the largest plot never exceeds the search window
        sx, sy = min(sx, w), min(sy, h)
    if h < sy or w < sx:
        pv_failure()
        out["warnings"].append("the search area is smaller than one plot")
        return out
    sat = np.pad(suitable.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    counts = sat[sy:, sx:] - sat[:-sy, sx:] - sat[sy:, :-sx] + sat[:-sy, :-sx]
    feasible = counts == sx * sy
    if not feasible.any() and shrink and suitable.any():
        # one cell off the side at a time, down to one cell, which a suitable cell holds
        step, edge = min(cell_w, cell_h), min(side, sx * cell_w, sy * cell_h)
        while not feasible.any():
            edge -= step
            sx, sy = max(1, int(np.ceil(edge / cell_w))), max(1, int(np.ceil(edge / cell_h)))
            counts = sat[sy:, sx:] - sat[:-sy, sx:] - sat[sy:, :-sx] + sat[:-sy, :-sx]
            feasible = counts == sx * sy
    if shrink and feasible.any() and (sx, sy) != full:
        out["largest"] = True
        out["warnings"].append(
            f"no plot of {need_m2:.0f} m2 fits on suitable ground within "
            f"{float(p['search_buffer_m'].value):.0f} m of the site: the largest suitable "
            f"plot holds {sx * sy * cell_w * cell_h:.0f} m2"
        )
    if not feasible.any():
        pv_failure()
        out["warnings"].append(
            f"no plot of {need_m2:.0f} m2 fits on suitable ground within "
            f"{float(p['search_buffer_m'].value):.0f} m of the site"
        )
        return out
    pen_sat = np.pad(penalty.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    pen_mean = (
        pen_sat[sy:, sx:] - pen_sat[:-sy, sx:] - pen_sat[sy:, :-sx] + pen_sat[:-sy, :-sx]
    ) / (sx * sy)
    r_idx, c_idx = np.nonzero(feasible)
    cr, cc = r_idx + sy // 2, c_idx + sx // 2
    cx, cy = xm[cr, cc], ym[cr, cc]
    d_load = (
        np.hypot(cx - centre[0], cy - centre[1]) / 1000.0
        if centre is not None
        else np.zeros(len(cx))
    )
    if inp.anchors:
        ax, ay = project_xy(
            np.array([a[0] for a in inp.anchors]), np.array([a[1] for a in inp.anchors]), WGS84, crs
        )
        d_anchor = (
            np.min(np.hypot(cx[:, None] - ax[None, :], cy[:, None] - ay[None, :]), axis=1) / 1000.0
        )
    else:
        d_anchor = np.zeros(len(cx))
    comp = {
        "load_km": d_load,
        "anchor_km": d_anchor,
        "road_m": d_road[cr, cc],
        "slope_pct": slope[cr, cc],
        "cover_penalty": pen_mean[r_idx, c_idx],
    }
    # the distance is charged in the score only under the 300 m rule's sensitivity, in its
    # old place in the sum so that rule's scores are the same to the last bit; by default it
    # is an exact 0.0 (an infinite distance, no road mapped, never reaches the score)
    road_term = (
        float(p["weight_road_per_100m"].value) * comp["road_m"] / 100.0 if road_rule else 0.0
    )
    score = (
        float(p["weight_load_per_km"].value) * comp["load_km"]
        + float(p["weight_anchor_per_km"].value) * comp["anchor_km"]
        + road_term
        + float(p["weight_slope_per_pct"].value) * comp["slope_pct"]
        + comp["cover_penalty"]
    )
    order = np.lexsort((c_idx, r_idx, score))  # ties: north-west first, deterministic
    chosen: list[int] = []
    for k in order:
        if all(abs(r_idx[k] - r_idx[j]) >= sy or abs(c_idx[k] - c_idx[j]) >= sx for j in chosen):
            chosen.append(int(k))
        if len(chosen) >= int(p["candidates"].value):
            break
    a, _b2, c0, _d2, e, f0 = win.transform
    plots = []
    for rank, k in enumerate(chosen, start=1):
        r0, col0 = int(r_idx[k]), int(c_idx[k])
        x0, x1 = c0 + col0 * a, c0 + (col0 + sx) * a
        y0, y1 = f0 + (r0 + sy) * e, f0 + r0 * e
        box = shapely.box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        cover_win = cover[r0 : r0 + sy, col0 : col0 + sx].ravel()
        major = Counter(cover_win.tolist()).most_common(1)[0][0]
        plots.append(
            Plot(
                rank=rank,
                lon=round(float(lon[cr[k], cc[k]]), 7),
                lat=round(float(lat[cr[k], cc[k]]), 7),
                area_m2=round(sx * sy * cell_w * cell_h, 1),
                width_m=round(sx * cell_w, 1),
                height_m=round(sy * cell_h, 1),
                score=round(float(score[k]), 4),
                # no mapped road near the cell: its distance is left out, not infinite
                components={n: round(float(v[k]), 4) for n, v in comp.items() if np.isfinite(v[k])},
                landcover=WORLDCOVER_CLASSES.get(int(major), str(major)),
                polygon=shapely.geometry.mapping(box),
            )
        )
    lines = access_lines(inp, crs)
    for plot in plots:
        plot.access_road_m, plot.access_note = plot_access(plot, lines, crs, p)
    out["candidates"] = plots
    return out


def rule_counts(rules: dict[str, np.ndarray]) -> tuple[dict[str, int], dict[str, int]]:
    """The cells that fail each rule whatever else they fail, and those that fail it and no other,
    by rule, the rules with none left out."""
    if not rules:
        return {}, {}
    n = np.sum([m.astype(np.int16) for m in rules.values()], axis=0)
    fails = {k: int(m.sum()) for k, m in sorted(rules.items())}
    alone = {k: int((m & (n == 1)).sum()) for k, m in sorted(rules.items())}
    return {k: v for k, v in fails.items() if v}, {k: v for k, v in alone.items() if v}


def site_country(inp: SitingInputs, crs: str) -> Country | None:
    """The site's country for the hydro border rule: Overture's land polygon of the country
    (division area of subtype country, class land) in the metric `crs`, named in English where
    the project's table names it. None where the divisions hold no such polygon."""
    div = inp.divisions
    if div is None or not len(div) or not {"subtype", "class"} <= set(div.columns):
        return None
    sub = div.column("subtype").astype(str)
    cls = div.column("class").astype(str)
    idx = np.flatnonzero((sub == "country") & (cls == "land"))
    if not len(idx):
        return None
    land = shapely.union_all(np.asarray(div.geometry)[idx])
    name = COUNTRY_NAME.get(inp.aoi.iso3 or "") or (
        str(div.column("name")[idx[0]]) if "name" in div.columns else (inp.aoi.iso3 or "")
    )
    return Country(name=name, land_m=project(land, WGS84, crs))


def access_coverage(inp: SitingInputs, crs: str) -> shapely.Geometry | None:
    """The area the access roads were read in, in the metric `crs`: their lon/lat box, its
    edges densified so the projected box follows them. None where the box is not known."""
    b = inp.roads_access_bounds
    if b is None or inp.roads_access is None:
        return None
    area: shapely.Geometry = project(shapely.segmentize(shapely.box(*b), 0.001), WGS84, crs)
    return area


def access_lines(inp: SitingInputs, crs: str) -> np.ndarray:
    """The mapped roads a plot's access is measured to, in the site's metric CRS: block 2's 5 km
    search, or the site's own roads when that is not given."""
    roads = inp.roads_access if inp.roads_access is not None else inp.roads
    if not len(roads):
        return np.empty(0, dtype=object)
    return np.asarray(
        project(roads.geometry[roads.column("subtype") == "road"], WGS84, crs), dtype=object
    )


def plot_access(
    plot: Plot, lines: np.ndarray, crs: str, p: dict[str, Param]
) -> tuple[float | None, str | None]:
    """The plot's edge to the nearest mapped road within access_search_m, metres, or None and why:
    the track an access road from the network of mapped roads to the plot would need, which block 8
    prices."""
    cap = float(p["access_search_m"].value)
    if not len(lines):
        return None, f"no mapped road within {cap / 1000:g} km: access not priced"
    box = project(shapely.geometry.shape(plot.polygon), WGS84, crs)
    d = float(np.min(shapely.distance(box, lines)))
    if not np.isfinite(d) or d > cap:
        return None, f"no mapped road within {cap / 1000:g} km: access not priced"
    return round(d, 1), None


def land_status(plot: Plot, inp: SitingInputs, crs: str) -> LandStatus:
    """What the desk can say about the plot."""
    box = shapely.geometry.shape(plot.polygon)
    overlaps: list[str] = []
    lu = inp.land_use
    if len(lu):
        cls = lu.column("subtype").astype(str)
        hit = np.isin(cls, list(LAND_STATUS_CLASSES)) & shapely.intersects(lu.geometry, box)
        for i in np.flatnonzero(hit):
            name = lu.column("name")[i]
            overlaps.append(f"{cls[i]}{f' ({name})' if name else ''} (Overture land use)")
    b = inp.buildings
    if len(b):
        pub = np.isin(b.column("subtype").astype(str), list(PUBLIC_SUBTYPES_OVERLAP)) & (
            b.column("class").astype(str) == "public"
        )
        near = shapely.intersects(box, b.geometry)
        for i in np.flatnonzero(pub & near):
            overlaps.append(f"{b.column('subtype')[i]} building {b.column('id')[i]}")
    settle: Value
    div = inp.divisions
    if div is not None and len(div):
        sub = div.column("subtype").astype(str)
        loc = np.isin(sub, list(SETTLEMENT_SUBTYPES))
        pt = shapely.Point(plot.lon, plot.lat)
        inside = [
            str(div.column("name")[i]) for i in np.flatnonzero(loc) if div.geometry[i].contains(pt)
        ]
        settle = Value(
            value=bool(inside),
            tag=Tag.PROXY,
            note=(", ".join(inside) if inside else "no Overture locality area holds the plot"),
        )
    else:
        settle = Value.unavailable("no Overture division areas for the site")
    return LandStatus(
        landcover=plot.landcover,
        overlaps=sorted(set(overlaps)),
        inside_study_area=bool(inp.aoi.shape().contains(shapely.Point(plot.lon, plot.lat))),
        inside_settlement=settle,
    )


# --------------------------------------------------------------------------- the block


def first_guess_kwp(buildings: FeatureSet, yield_kwh_per_kwp: float, p: dict[str, Param]) -> float:
    if len(buildings) == 0 or yield_kwh_per_kwp <= 0:
        return 10.0
    klass = buildings.column("class").astype(str)
    hh = buildings.column("households").astype(float)
    served = buildings.column("served").astype(bool) if "served" in buildings.columns else False
    res = (klass == "residential") & ~served
    pub = (klass == "public") & ~served
    kwh_day = float(hh[res].sum()) * float(p["kwh_per_household_day"].value) + float(
        pub.sum()
    ) * float(p["public_kwh_day"].value)
    return max(10.0, kwh_day * 365.0 * float(p["pv_oversize"].value) / yield_kwh_per_kwp)


def run_siting(inp: SitingInputs) -> SitingResult:
    p = resolve(PARAMS, inp.assumptions, "block5")
    warnings: list[str] = []
    resource, series = summarise_resource(
        inp.solar, inp.solar_atlas, uncertainty=bool(p["solar_uncertainty"].value)
    )
    if resource is None:
        warnings.append(inp.solar.note or "no solar resource for the site")
    yield_kwh = float(resource.annual_kwh_per_kwp.value) if resource else 1500.0  # type: ignore[arg-type]
    guess = first_guess_kwp(inp.buildings, yield_kwh, p)
    kwp_for_plot = max(guess * float(p["plot_growth_margin"].value), inp.kwp_hint or 0.0)
    need = required_area(kwp_for_plot, p)
    # the plot-PV loop's pass: block 6's PV is the hint, the switch on
    fit_pass = inp.kwp_hint is not None and bool(p["plot_fit_loop"].value)
    found = find_plots(inp, p, need, shrink=fit_pass)
    warnings.extend(found["warnings"])
    widened = False
    if fit_pass and not found["candidates"] and not found["grid"].get("suitable"):
        # no cell within the search is suitable at all: the wider search, before the load-centre
        # root
        found = find_plots(inp, {**p, "search_buffer_m": p["wide_search_m"]}, need, shrink=True)
        warnings.extend(found["warnings"])
        widened = True
    plots: list[Plot] = found["candidates"]
    crs = inp.aoi.crs
    # every plot's land checks, so the pick step and block 7 know each plot's
    plots = [pl.model_copy(update={"land_status": land_status(pl, inp, crs)}) for pl in plots]
    centre, _xy, _a = load_centre(inp.buildings, crs)
    if centre is not None:
        clon, clat = project_xy(np.array([centre[0]]), np.array([centre[1]]), crs, WGS84)
        centre_ll = {"lon": round(float(clon[0]), 7), "lat": round(float(clat[0]), 7)}
    else:
        c = inp.aoi.shape().centroid
        centre_ll = {"lon": round(float(c.x), 7), "lat": round(float(c.y), 7)}
    chosen = plots[0] if plots else None
    if chosen is not None:
        root = {
            "lon": chosen.lon,
            "lat": chosen.lat,
            "source": "proposed plot, rank 1",
            "tag": "proxy",
        }
        status: LandStatus | None = chosen.land_status
    else:
        root = {**centre_ll, "source": "load centre (no suitable plot found)", "tag": "default"}
        status = None
        warnings.append("the network root is the load centre until a plot is chosen")
    wind = inp.wind_atlas
    speed = wind.payload.get("mean_speed_ms") if wind is not None and wind.available else None
    height = wind.payload.get("height_m", 50) if wind is not None and wind.available else 50
    threshold = float(p["wind_threshold_ms"].value)
    flags = {
        "wind": (
            Value(
                value=wind_flag(float(speed), threshold),
                tag=Tag.PROXY,
                sources=wind.sources if wind is not None else (),
                note=f"mean speed {speed:.2f} m/s at {height} m "
                f"(Global Wind Atlas), flag above {threshold} m/s: a study, nothing more",
            )
            if speed is not None
            else Value.unavailable(
                (wind.note if wind is not None and wind.note else None)
                or "no Global Wind Atlas value at the site"
            )
        ),
        "hydro": Value.not_yet("hydro is parked in v1"),
        "biomass": Value.not_yet("biomass is parked in v1"),
    }
    # the wind reading, at the power-house plot and on the windiest cell nearby, only with the
    # switch on; the 50 m flag above is the same either way
    wind_on = bool(p["wind_option"].value)
    reading: WindReading | None = None
    if wind_on:
        if inp.wind_cells is None:
            warnings.append("the wind reading has no Global Wind Atlas cells for the site")
        else:
            reading, wind_series, wind_warnings = read_wind(
                inp.wind_cells,
                inp.wind_point,
                (chosen.lon, chosen.lat)
                if chosen is not None
                else (centre_ll["lon"], centre_ll["lat"]),
                inp.buildings,
                crs,
                p,
            )
            warnings.extend(wind_warnings)
            series = {**series, **wind_series}
    # the biomass reading, around the outline's centre, only with the switch on; the biomass flag
    # above is the same either way
    biomass_on = bool(p["biomass_option"].value)
    # the seasonal residue limit reads only with the biomass reading on
    season_on = biomass_on and bool(p["residue_seasonal"].value)
    biomass: BiomassReading | None = None
    if biomass_on:
        if inp.biomass_cells is None:
            warnings.append("the biomass reading has no MapSPAM 2020 or GLW4 cells for the site")
        else:
            outline = inp.aoi.shape()
            middle = outline.centroid
            biomass, biomass_warnings = read_biomass(
                inp.biomass_cells,
                (float(middle.x), float(middle.y)),
                float(project(outline, WGS84, crs).area) / 1e6,
                p,
            )
            warnings.extend(biomass_warnings)
            # with the reading made, the old flag no longer says the fuel is parked; off, the flag
            # is the default's, byte for byte
            flags["biomass"] = Value.not_yet(
                "read in 'Biomass around the site' above; block 6 sizes the gensets on it"
            )
    # the hydro screening reading, only with the switch on; the hydro flag above stays "parked"
    # either way, and the reading carries its own
    hydro_on = bool(p["hydro_option"].value)
    # E6: the reading proposes a reach only with the hydro reading on
    propose_on = hydro_on and bool(p["hydro_propose"].value)
    hydro: HydroReading | None = None
    if hydro_on:
        hydro, hydro_warnings = read_hydro(inp.water_hydro, inp.dem_hydro, inp.aoi.shape(), crs, p)
        warnings.extend(hydro_warnings)
    hydro_reaches: ReachesReading | None = None
    if hydro_on:
        # the border rule reads the country only to propose a reach or to note a confirmed one
        border = bool(p["hydro_propose"].value) or bool(p["hydro_reach"].value)
        hydro_reaches, reach_warnings = read_reaches(
            inp.reaches_hydro,
            inp.dem_hydro,
            inp.aoi.shape(),
            crs,
            p,
            batch=inp.batch,
            country=site_country(inp, crs) if border else None,
        )
        warnings.extend(reach_warnings)
        # E8: each scheme's nearest mapped road, on the plots' own roads and search
        hydro_reaches = with_access_roads(
            hydro_reaches,
            access_lines(inp, crs),
            crs,
            float(p["access_search_m"].value),
            access_coverage(inp, crs),
        )
    layers = _layers(plots, root, centre_ll)
    fit = (
        plot_fit(
            inp,
            p,
            kwp=kwp_for_plot,
            need=need,
            chosen=chosen,
            largest=bool(found.get("largest")),
            widened=widened,
            grid=found["grid"],
        )
        if fit_pass
        else None
    )
    return SitingResult(
        site_id=inp.site_id,
        aoi_hash=inp.aoi.hash,
        resource=resource,
        kwp_first_guess=Value(
            value=round(guess, 1),
            unit="kWp",
            tag=Tag.DEFAULT,
            note="households x 0.34 kWh a day plus 4 kWh a day per facility, x1.3, over the "
            "site's yield; sizes the plot only",
        ),
        required_area_m2=Value(
            value=round(need, 1),
            unit="m2",
            tag=Tag.DEFAULT,
            note=f"{kwp_for_plot:.1f} kWp x {p['m2_per_kwp'].value} m2/kWp x "
            f"{p['spacing_factor'].value} spacing + {p['powerhouse_m2'].value} m2 power house",
        ),
        load_centre=centre_ll,
        candidates=plots,
        chosen=chosen,
        root=root,
        land_status=status,
        flags=flags,
        secondary_substations=Value.not_yet(
            "k-medoids seeds for secondary substations wait for block 7's MV option"
        ),
        grid=found["grid"],
        warnings=warnings,
        # each switch and its parameters stay out while it is off, so the bytes are the default's
        parameters={
            k: v.as_value()
            for k, v in p.items()
            if (wind_on or k not in WIND_PARAMS)
            and (biomass_on or k not in BIOMASS_PARAMS)
            and (hydro_on or (k not in HYDRO_PARAMS and k not in REACH_PARAMS))
            and (season_on or k not in SEASON_PARAMS)
            and (propose_on or k != "hydro_propose")
        },
        fit=fit,
        wind=reading,
        biomass=biomass,
        hydro=hydro,
        hydro_reaches=hydro_reaches,
        # a run with a scheme, or with proposals on, records the switch's words
        code_version=CODE_VERSION
        if (hydro_reaches is not None and hydro_reaches.schemes) or propose_on
        else SOURCES_OUTPUT_VERSION
        if wind_on or biomass_on or hydro_on
        else UNSELECTED_OUTPUT_VERSION,
        layers=layers,
        series=series,
    )


def plot_fit(
    inp: SitingInputs,
    p: dict[str, Param],
    *,
    kwp: float,
    need: float,
    chosen: Plot | None,
    largest: bool,
    widened: bool,
    grid: dict[str, Any],
) -> PlotFit:
    """The plot-PV loop's pass in words and numbers: which search found the plot, and how much land
    is short of the field and power house."""
    search = float(p["wide_search_m"].value if widened else p["search_buffer_m"].value)
    near = float(p["search_buffer_m"].value)
    lens = inp.hint_from.get("lens")
    hint = float(inp.kwp_hint or 0.0)
    sized = f"the {hint:,.1f} kWp block 6 sized" + (f" on the {lens} lens" if lens else "")
    if round(kwp, 1) > round(hint, 1):
        sized = f"{kwp:,.1f} kWp (block 5's first guess with its margin, above {sized})"
    excluded = grid.get("excluded_by") or {}
    main = max(sorted(excluded), key=lambda k: excluded[k]) if excluded else None
    area = chosen.area_m2 if chosen is not None else None
    short = round(need - area, 1) if area is not None and largest else None
    if chosen is None:
        step: FitStep = "none"
        why = f" (the main exclusion: {main}, {excluded[main]:,} cells)" if main else ""
        text = (
            f"No land for the PV field was found within {search:,.0f} m of the site{why}: "
            f"the network roots at the load centre. The field and power house for {sized} "
            f"need {need:,.0f} m2; the Field plan has a row to find a plot."
        )
    else:
        assert area is not None
        step = (
            ("wider_largest" if largest else "wider")
            if widened
            else ("largest" if largest else "fits")
        )
        where = (
            f"No cell within {near:,.0f} m is suitable; the wider search, {search:,.0f} m "
            "(a placeholder), found the plot, with the longer access track and feeder that "
            "come with it. "
            if widened
            else ""
        )
        if largest:
            text = (
                f"{where}No plot of {need:,.0f} m2 fits within {search:,.0f} m for {sized}: "
                f"the field and power house need {need:,.0f} m2 and the plot found holds "
                f"{area:,.0f} m2, {short:,.0f} m2 short. The Field plan has a row to find the "
                "rest."
            )
        else:
            text = (
                f"{where}The plot is sized for {sized}: it holds the field and power house, "
                f"{need:,.0f} m2."
            )
    return PlotFit(
        kwp_hint=round(hint, 1),
        lens=lens,
        from_run_id=inp.hint_from.get("from_run_id"),
        kwp_sized=round(kwp, 1),
        need_m2=round(need, 1),
        step=step,
        search_m=search,
        plot_m2=area,
        short_m2=short,
        main_exclusion=main,
        main_exclusion_cells=int(excluded[main]) if main else None,
        text=text,
    )


def _layers(plots: list[Plot], root: dict[str, Any], centre: dict[str, float]) -> dict[str, Layer]:
    cand = feature_collection(
        [shapely.geometry.shape(pl.polygon) for pl in plots],
        {
            "rank": [pl.rank for pl in plots],
            "score": [pl.score for pl in plots],
            "area_m2": [pl.area_m2 for pl in plots],
            "landcover": [pl.landcover for pl in plots],
        },
    )
    points = feature_collection(
        [shapely.Point(root["lon"], root["lat"]), shapely.Point(centre["lon"], centre["lat"])],
        {"kind": ["root", "load_centre"], "source": [root["source"], "weighted by households"]},
    )
    return {"plots": cand, "points": points}


def status_of(result: SitingResult) -> Status:
    return Status.COMPUTED if result.chosen is not None else Status.UNAVAILABLE


def priced_access_m(road_m: float | None, parameters: dict[str, Any]) -> float | None:
    """The distance a plot's access track is priced on, from block 5's stored output: None when the
    300 m rule's sensitivity is on, no mapped road is within the search, or the plot is closer than
    access_track_min_m."""

    def value(name: str) -> Any:
        raw = parameters.get(name)
        return raw.get("value") if isinstance(raw, dict) else raw

    if value("road_exclusion") is True or road_m is None:
        return None
    if float(road_m) <= float(value("access_track_min_m") or 0.0):
        return None
    return float(road_m)
