"""All stores are supplied by the caller.

There is no acquisition on a page read. The timing/mirror job supplies immutable
canopy and Sentinel assets with their scene/version/rights metadata.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Executor
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

import numpy as np
import shapely
from affine import Affine
from pydantic import BaseModel, ConfigDict, Field
from pyproj import CRS, Transformer
from rasterio.features import geometry_mask, rasterize, shapes
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy.ndimage import binary_opening, label
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Point, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform, unary_union

from gisele.core import canonical
from gisele.core.costs import DEFAULT_CATALOGUE_MODE, apply_edits, apply_mode, parse_catalogue
from gisele.core.pv_connect import (
    CROSSING_STATUS,
    WATER_FLAG,
    ConnectGraph,
    build_graph,
    crossing_premium,
    road_crossings,
    route,
    wide_crossings,
)
from gisele.core.pv_layout import CompactSpec, MiniGridSpec, SpacingRules, plan_layout
from gisele.core.pv_layout.hydrology import derive_drainage
from gisele.core.pv_plot_costs import ASSUMPTIONS, connection_cost, plot_cost
from gisele.core.pv_siting import (
    ACCESS_SLACK_M,
    CELL_LIMIT,
    CODE_VERSION,
    REQUIRED_RASTERS,
    RULES,
    SCREENED_OUT,
    SOURCE_COMMIT,
    Capacity,
    Request,
    Source,
    Terrain,
    access_corridors,
    choose,
    crossing_checks,
    crown_peaks,
    field_check,
    polygons,
    reachable,
    regions,
    wet_classes,
    wet_observations,
)
from gisele.core.types import RasterWindow
from gisele.data import adapters
from gisele.data.storage import ObjectStore


class RasterAsset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    key: str
    band: int = Field(default=1, ge=1)
    source: Source
    scale: float = Field(default=1, allow_inf_nan=False)
    offset: float = Field(default=0, allow_inf_nan=False)


def load_rasters(store: ObjectStore, assets: Mapping[str, RasterAsset]) -> dict[str, RasterWindow]:
    windows = {}
    for name, asset in sorted(assets.items()):
        # A manifest contains store keys, never remote URLs or credentials.
        if ":" in asset.key or asset.key.startswith("/") or ".." in asset.key.split("/"):
            raise ValueError("PV raster assets require relative object-store keys")
        body = store.get_bytes(asset.key)
        if hashlib.sha256(body).hexdigest() != asset.source.checksum:
            raise ValueError("PV raster checksum does not match its source manifest")
        with MemoryFile(body) as memory, memory.open() as raster:
            if raster.crs is None:
                raise ValueError("PV raster requires a coordinate reference system")
            raw = raster.read(asset.band, masked=True).astype(float).filled(np.nan)
            windows[name] = RasterWindow(
                data=raw * asset.scale + asset.offset,
                transform=tuple(raster.transform)[:6],
                crs=raster.crs.to_string(),
                nodata=np.nan,
            )
    if ("wet_clear" in windows) != ("wet_count" in windows):
        raise ValueError("Supply wet and clear observations together, or leave both unavailable")
    if "wet_clear" in windows:
        a, b = windows["wet_clear"], windows["wet_count"]
        if a.transform != b.transform or a.crs != b.crs or a.data.shape != b.data.shape:
            raise ValueError("Wet and clear observations must share their native grid")
    return windows


@dataclass(frozen=True)
class SentinelScene:
    """Calibrated reflectance windows; SCL keeps its integer classes.

    RasterAsset scale/offset use the STAC raster:bands calibration. Where
    earthsearch:boa_offset_applied is true, the caller supplies offset zero.
    """

    identifier: str
    date: str
    bands: Mapping[str, RasterWindow]
    cloud_cover_pct: float = 100


def seasonal_composite(
    scenes: Sequence[SentinelScene],
    reference: RasterWindow,
    *,
    wet: bool,
    year: int,
) -> tuple[dict[str, RasterWindow], tuple[str, ...]]:
    """Port the prototype's distinct-date, >=20% clear, full-window selection.

    January-March uses MNDWI counts; July-October uses the median clear NDVI.
    SWIR and SCL are nearest sampled, without claiming extra source resolution.
    """
    dims = reference.data.shape
    affine = Affine(*reference.transform)
    selected: dict[str, tuple[str, dict[str, np.ndarray]]] = {}
    for scene in sorted(scenes, key=lambda s: (s.date, s.cloud_cover_pct, s.identifier)):
        observed = date.fromisoformat(scene.date)
        months = (1, 2, 3) if wet else (7, 8, 9, 10)
        if observed.year != year or observed.month not in months:
            raise ValueError("Sentinel scene falls outside the declared seasonal window")
        if scene.date in selected:
            continue
        needed = ("green", "swir", "scl") if wet else ("red", "nir", "scl")
        bands = {name: regrid(scene.bands[name], affine, dims, reference.crs) for name in needed}
        # Nodata in SCL is not full-window scene coverage. Clouds are real observations
        # of unavailable surface, retained only when >=20% of the window is clear.
        scl = bands["scl"]
        clear = np.isin(scl, [4, 5, 6, 7])
        if not np.isfinite(scl).all() or clear.mean() < 0.2:
            continue
        selected[scene.date] = (scene.identifier, bands)
    clear_count = np.zeros(dims, dtype="uint16")
    wet_count = np.zeros(dims, dtype="uint16")
    ndvi = []
    for _, bands in selected.values():
        if wet:
            valid, water = wet_observations(bands["green"], bands["swir"], bands["scl"])
            clear_count += valid
            wet_count += water
        else:
            red, nir = bands["red"], bands["nir"]
            valid = (
                np.isin(bands["scl"], [4, 5, 6, 7])
                & np.isfinite(red)
                & np.isfinite(nir)
                & (red >= 0)
                & (nir >= 0)
                & (red + nir > 0)
            )
            values = np.full(dims, np.nan)
            np.divide(nir - red, nir + red, out=values, where=valid)
            ndvi.append(values)
            clear_count += valid
    if wet:
        arrays = {"wet_clear": clear_count, "wet_count": wet_count}
    else:
        median = np.full(dims, np.nan)
        known = clear_count > 0
        if ndvi and known.any():
            median[known] = np.nanmedian(np.stack(ndvi)[:, known], axis=0)
        arrays = {"dry_ndvi": median}
    return (
        {
            name: RasterWindow(values, reference.transform, reference.crs)
            for name, values in arrays.items()
        },
        tuple(identifier for identifier, _ in selected.values()),
    )


def dem_screens(dem: RasterWindow) -> dict[str, RasterWindow]:
    """Native DEM terrain, with the prototype's 250,000 m2 drainage threshold.

    The acquisition job supplies a padded DEM in a metre-based projected CRS.
    Tile edges have unknown HAND if their flow leaves before reaching drainage.
    """
    crs = CRS(dem.crs)
    a, b, _, d, e, _ = dem.transform
    if (
        not crs.is_projected
        or any(axis.unit_conversion_factor != 1 for axis in crs.axis_info)
        or b
        or d
    ):
        raise ValueError("Terrain derivation needs a north-up DEM in projected metres")
    elevation = dem.data.astype(float)
    if dem.nodata is not None:
        elevation = np.where(elevation == dem.nodata, np.nan, elevation)
    north, east = np.gradient(elevation, e, a)
    hydrology = derive_drainage(elevation, abs(a), abs(e), threshold_area_m2=250_000)
    arrays = {
        "gradient_east": east,
        "gradient_north": north,
        "slope": np.degrees(np.arctan(np.hypot(east, north))),
        "hand": hydrology["hand_m"],
        "drainage": hydrology["drainage_mask"].astype(float),
    }
    return {name: RasterWindow(values, dem.transform, dem.crs) for name, values in arrays.items()}


def catalogue_rows(
    ctx: adapters.DataContext | None = None,
    assumptions: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Use the same versioned catalogue, mode and edits as the saved run."""
    assumptions = assumptions or {}
    text, prov = adapters.COST_CATALOGUE.text(ctx)
    mode = assumptions.get("catalogue.mode", DEFAULT_CATALOGUE_MODE)
    revised_adapter = adapters.COST_CATALOGUE_06
    revised = revised_adapter.package_text()
    revised_prov = prov.model_copy(
        update={
            "dataset_id": revised_adapter.id,
            "version": revised_adapter.version,
            "uri": "package:gisele/data/tables/" + revised_adapter.filename,
            "checksum": hashlib.sha256(revised.encode()).hexdigest(),
            "note": "Revised package rows applied by catalogue.mode, as in runner.cost_catalogue",
        }
    )
    if ctx is not None:
        ctx.ledger.record(revised_prov)
    rows = apply_edits(apply_mode(parse_catalogue(text), mode, revised), assumptions)
    return {
        key: {
            "id": row.id,
            "rate": row.central,
            "unit": row.unit,
            "version": prov.version,
            "revised_version": revised_prov.version,
            "mode": mode,
            "tag": row.tag.value,
            "status": row.status,
            "source": row.source,
            "basis": row.notes,
            "edit_note": row.edit_note,
            "catalogue": f"{prov.dataset_id}@{prov.version}",
            "revised_catalogue": f"{revised_prov.dataset_id}@{revised_prov.version}",
        }
        for key, row in rows.items()
    }


GEOMETRY_ERROR = "layout_geometry_error"


def search_cells(outline: dict[str, Any], metric_crs: str) -> int:
    """The one-metre cells `prepare` would allocate for this outline, before any read."""
    to_m = Transformer.from_crs(4326, metric_crs, always_xy=True).transform
    x0, y0, x1, y1 = transform(to_m, shape(outline)).buffer(RULES["search_buffer_m"]).bounds
    return (math.ceil(y1) - math.floor(y0)) * (math.ceil(x1) - math.floor(x0))


class WindowTooLarge(ValueError):
    """The complete one-metre search exceeds the worker's explicit memory budget."""


def vector(mask: np.ndarray, affine: Affine) -> BaseGeometry:
    return unary_union(
        [shape(g) for g, _ in shapes(mask.astype("uint8"), mask=mask, transform=affine)]
    )


def native_vector(window: RasterWindow, mask: np.ndarray, crs: str) -> BaseGeometry:
    to_m = Transformer.from_crs(window.crs, crs, always_xy=True).transform
    return transform(to_m, vector(mask, Affine(*window.transform)))


def raster_values(window: RasterWindow) -> np.ndarray:
    data = window.data.astype(float)
    if window.nodata is not None:
        data[data == window.nodata] = np.nan
    return data


def regrid(window: RasterWindow, affine: Affine, dims: tuple[int, int], crs: str) -> np.ndarray:
    data = window.data.astype(float)
    if window.nodata is not None:
        data = np.where(data == window.nodata, np.nan, data)
    out = np.full(dims, np.nan)
    reproject(
        data,
        out,
        src_transform=Affine(*window.transform),
        src_crs=window.crs,
        src_nodata=np.nan,
        dst_transform=affine,
        dst_crs=crs,
        dst_nodata=np.nan,
        resampling=Resampling.nearest,
    )
    return out


def touched(window: RasterWindow, fence: BaseGeometry, crs: str) -> np.ndarray:
    """Use every touched native cell, including unknown and off-raster coverage."""
    to_native = Transformer.from_crs(crs, window.crs, always_xy=True).transform
    native = transform(to_native, fence)
    affine = Affine(*window.transform)
    height, width = window.data.shape
    corners = [affine * xy for xy in ((0, 0), (width, 0), (width, height), (0, height))]
    if not Polygon(corners).covers(native):
        return np.array([np.nan])
    # GDAL's exact-edge convention can omit cells sharing a right/bottom edge.
    # Intersect native pixel squares explicitly, including boundary-only contact.
    inv = ~affine
    pixel_fence = affine_transform(native, [inv.a, inv.b, inv.d, inv.e, inv.c, inv.f])
    x0, y0, x1, y1 = pixel_fence.bounds
    cols = np.arange(max(0, math.floor(x0) - 1), min(width, math.floor(x1) + 1))
    rows = np.arange(max(0, math.floor(y0) - 1), min(height, math.floor(y1) + 1))
    xx, yy = np.meshgrid(cols, rows)
    mask = shapely.intersects(pixel_fence, shapely.box(xx, yy, xx + 1, yy + 1))
    data = window.data[yy[mask], xx[mask]].astype(float)
    if window.nodata is not None:
        data[data == window.nodata] = np.nan
    return data if data.size else np.array([np.nan])


@dataclass
class Prepared:
    crs: str
    to_ll: Any
    area: BaseGeometry
    affine: Affine
    dims: tuple[int, int]
    layers: dict[str, np.ndarray]
    land: BaseGeometry
    blocked: BaseGeometry
    roads: list[LineString]
    load: Point
    wet_geometry: BaseGeometry
    drainage: BaseGeometry
    mask_features: list[dict[str, Any]]
    crown_pixels: list[tuple[int, int]]
    # pv-siting/6: the water the line to the load centre may cross only on a mapped road or path:
    # the mapped water as the siting reads it, without the fences' setback
    water: BaseGeometry = field(default_factory=Polygon)
    lv_mode: str = "overhead"
    mv_allowed: bool = True


def prepare(request: Request, terrain: Terrain) -> Prepared:
    missing = REQUIRED_RASTERS - terrain.rasters.keys()
    if missing:
        raise ValueError("Missing siting rasters: " + ", ".join(sorted(missing)))
    if ("wet_clear" in terrain.rasters) != ("wet_count" in terrain.rasters):
        raise ValueError("Wet and clear observation grids must be supplied together")
    if "wet_clear" in terrain.rasters:
        a, b = terrain.rasters["wet_clear"], terrain.rasters["wet_count"]
        if a.transform != b.transform or a.crs != b.crs or a.data.shape != b.data.shape:
            raise ValueError("Wet and clear observations must share their native grid")
    outline = shape(request.outline)
    if (
        not outline.is_valid
        or outline.is_empty
        or outline.geom_type not in {"Polygon", "MultiPolygon"}
    ):
        raise ValueError("PV siting requires a valid polygon or multipolygon")
    centre = outline.centroid
    if not (-180 <= centre.x <= 180 and -80 <= centre.y <= 84):
        raise ValueError("PV siting requires a WGS84 outline within UTM coverage")
    zone = min(60, math.floor((centre.x + 180) / 6) + 1)
    crs = request.metric_crs or f"EPSG:{(32600 if centre.y >= 0 else 32700) + zone}"
    working = CRS(crs)
    if not working.is_projected or any(a.unit_conversion_factor != 1 for a in working.axis_info):
        raise ValueError("PV siting requires the run AOI CRS in projected metres")
    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    area = transform(to_m, outline).buffer(RULES["search_buffer_m"])
    x0, y0, x1, y1 = area.bounds
    affine = from_origin(math.floor(x0), math.ceil(y1), 1, 1)
    dims = (math.ceil(y1) - math.floor(y0), math.ceil(x1) - math.floor(x0))
    # Explicit memory limit, never silently coarsen the one metre mask.
    if dims[0] * dims[1] > CELL_LIMIT:
        raise WindowTooLarge(
            "This search needs more than 25 million one-metre cells; "
            "large-area PV siting awaits a reviewed search strategy."
        )
    layers = {
        k: regrid(v, affine, dims, crs)
        for k, v in terrain.rasters.items()
        if k not in {"gradient_east", "gradient_north", "drainage"}
    }
    inside = geometry_mask([mapping(area)], dims, affine, invert=True)
    buildings = [transform(to_m, b) for b in terrain.buildings]
    roads: list[LineString] = []
    for road in terrain.roads:
        projected = transform(to_m, road)
        roads.extend(
            [g for g in getattr(projected, "geoms", [projected]) if isinstance(g, LineString)]
        )
    # The prototype read every mapped OSM water feature 15 m wide (analyze.py osm_geometries: a
    # waterway's centreline, a water body's outline) before the 15 m setback, so mapped water stands
    # 30 m clear; WorldCover's water classes take the 15 m setback alone, as there.
    water = unary_union([transform(to_m, w) for w in terrain.water]).buffer(
        RULES["osm_water_reading_m"]
    )
    building_mask = (
        rasterize(
            [(g, 1) for g in buildings], out_shape=dims, transform=affine, all_touched=True
        ).astype(bool)
        if buildings
        else np.zeros(dims, dtype=bool)
    )
    known = inside & np.isfinite(layers["canopy"]) & np.isfinite(layers["dry_ndvi"])
    trees = layers["canopy"] > RULES["canopy_threshold_m"]
    woody = layers["dry_ndvi"] > RULES["ndvi_threshold"]
    opened = binary_opening(
        known & ~trees & ~woody & ~building_mask,
        structure=np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=bool),
    )
    clear = layers.get("wet_clear", np.full(dims, np.nan))
    wet = layers.get("wet_count", np.full(dims, np.nan))
    wet_known, recurrent = wet_classes(wet, clear)
    layers.update(wet_clear=clear, wet_count=wet, wet_known=wet_known)
    cover, slope, hand = (layers[k] for k in ("cover", "slope", "hand"))
    eligible = (
        opened
        & np.isfinite(cover)
        & (cover > 0)
        & (cover != 50)
        & np.isfinite(slope)
        & (slope <= RULES["maximum_slope_degrees"])
        & np.isfinite(hand)
        & (hand >= RULES["minimum_hand_m"])
        & ~recurrent
    )
    components, _ = label(eligible)
    sizes = np.bincount(components.ravel())
    keep = sizes >= RULES["minimum_region_m2"]
    keep[0] = False
    land = vector(keep[components], affine)
    mapped_water = unary_union([water, vector(np.isin(cover, [80, 90, 95]), affine)])
    civil = unary_union(
        [
            unary_union(buildings).buffer(RULES["building_setback_m"]),
            unary_union(roads).buffer(RULES["road_setback_m"]),
            mapped_water.buffer(RULES["water_setback_m"]),
        ]
    )
    # Unknown wet evidence remains traversable; all other unknown evidence stays blocked.
    blocked = unary_union(
        [
            vector(~known | trees | woody | recurrent, affine),
            unary_union(buildings).buffer(RULES["building_setback_m"]),
            mapped_water.buffer(RULES["water_setback_m"]),
        ]
    )
    wet_geometry: BaseGeometry = Polygon()
    if "wet_clear" in terrain.rasters:
        wet_native, clear_native = terrain.rasters["wet_count"], terrain.rasters["wet_clear"]
        native_known, native_wet = wet_classes(
            raster_values(wet_native), raster_values(clear_native)
        )
        wet_geometry = native_vector(wet_native, native_wet & native_known, crs)
    drainage_native = terrain.rasters["drainage"]
    drainage_mask = np.isfinite(drainage_native.data) & (drainage_native.data > 0)
    if drainage_native.nodata is not None:
        drainage_mask &= drainage_native.data != drainage_native.nodata
    drainage = native_vector(drainage_native, drainage_mask, crs)
    mask_features = [
        {"type": "Feature", "geometry": mapping(transform(to_ll, g)), "properties": {"role": role}}
        for role, g in (
            ("tree_mask", vector(inside & (trees | woody), affine)),
            ("wet_season_water", wet_geometry),
            ("wet_season_evidence_missing", vector(inside & ~wet_known, affine)),
        )
        if not g.is_empty
    ]
    return Prepared(
        crs,
        to_ll,
        area,
        affine,
        dims,
        layers,
        land.difference(civil),
        blocked,
        roads,
        transform(to_m, Point(*request.load_centre)),
        wet_geometry,
        drainage,
        mask_features,
        crown_peaks(layers["canopy"]),
        water=mapped_water,
        lv_mode=request.lv_mode,
        mv_allowed=request.mv_allowed,
    )


def fence_quantities(prepared: Prepared, fence: BaseGeometry) -> dict[str, Any]:
    """Prototype pixel-centre quantities, with the mask cropped to the fence."""
    inv = ~prepared.affine
    pixel_fence = affine_transform(fence, [inv.a, inv.b, inv.d, inv.e, inv.c, inv.f])
    x0, y0, x1, y1 = pixel_fence.bounds
    r0, r1 = max(0, math.floor(y0)), min(prepared.dims[0], math.ceil(y1))
    c0, c1 = max(0, math.floor(x0)), min(prepared.dims[1], math.ceil(x1))
    affine = prepared.affine * Affine.translation(c0, r0)
    pixels = geometry_mask([mapping(fence)], (r1 - r0, c1 - c0), affine, invert=True)
    canopy = prepared.layers["canopy"][r0:r1, c0:c1]
    slope = prepared.layers["slope"][r0:r1, c0:c1][pixels]
    if not pixels.any() or not np.isfinite(canopy[pixels]).all() or not np.isfinite(slope).all():
        raise ValueError("Fitted fence has incomplete canopy or slope coverage")
    count = sum(
        bool(pixels[r - r0, c - c0])
        for r, c in prepared.crown_pixels
        if r0 <= r < r1 and c0 <= c < c1
    )
    cell_area = abs(affine.a * affine.e)
    return {
        "trees_over_3m_estimate": count,
        "priced_canopy_area_m2": float(
            (pixels & (canopy > RULES["canopy_threshold_m"])).sum() * cell_area
        ),
        "canopy_area_over_3m_m2": float((pixels & (canopy > 3)).sum() * cell_area),
        "cropland_m2": float(
            (pixels & (prepared.layers["cover"][r0:r1, c0:c1] == 40)).sum() * cell_area
        ),
        "mean_slope_degrees": float(slope.mean()),
        "area_method": (
            "Raster pixel centres inside the fence; fractional boundary pixels are not weighted"
        ),
        "crown_peak_window_m": 5.0,
        "note": "Approximate crown peaks, not verified stems; field inventory is required",
    }


NO_CONNECTION = "no_connection_across_water"


# What every plot's line is priced to, as the result records it: the load centre, as pv-siting/5 had
# it.
CONNECTION_TARGET = {
    "kind": "load_centre",
    "source": "block5.load_centre",
    "note": "the line is priced to the load centre; each plot on its own network is option 3",
}


def _graph(prepared: Prepared) -> ConnectGraph:
    """The search's routing graph, built once per process on the first line that crosses
    water and kept on the search it was built from."""
    got = prepared.__dict__.get("_connect_graph")
    if got is None:
        got = build_graph(prepared.roads, [prepared.load], prepared.water)
        prepared.__dict__["_connect_graph"] = got
    return got


def connect(
    house: Point, prepared: Prepared, capacity: Capacity, rows: dict[str, Any]
) -> dict[str, Any] | None:
    """The plot's line (pv-siting/6): to the load centre, straight, on Block 7's cable for the
    village's design peak; over mapped water, the cheaper of an LV route on Block 7's graph
    (water a barrier, mapped roads and paths the crossings) and an MV long span with its
    crossing structures. None only over water with no LV route and no MV allowed."""
    end = prepared.load
    straight = LineString([(house.x, house.y), (end.x, end.y)])
    target = {
        "kind": CONNECTION_TARGET["kind"],
        "point": mapping(transform(prepared.to_ll, end)),
        "straight_m": straight.length,
    }
    load = capacity.peak_kw
    if not straight.intersects(prepared.water):
        line = connection_cost(straight.length, rows, load_kw=load, mode=prepared.lv_mode)
        return {**line, "route": "straight", "target": target, "water": {"crosses": False}}
    over = straight.intersection(prepared.water).length
    options: dict[str, dict[str, Any]] = {}
    routed = route(_graph(prepared), house)
    if routed is not None:
        lv = connection_cost(routed.length_m, rows, load_kw=load, mode=prepared.lv_mode)
        if lv["voltage"].startswith("LV"):
            line_m = LineString(routed.coords)
            options["lv_routed"] = {
                **lv,
                "route": "lv_routed",
                "route_road_m": routed.road_m,
                "route_line": mapping(transform(prepared.to_ll, line_m)),
                # each place the route crosses water on a mapped road or path, for the field check
                "crossings": [
                    {
                        "over_water_m": m,
                        "at": [round(v, 7) for v in transform(prepared.to_ll, at).coords[0]],
                    }
                    for m, at in road_crossings(line_m, prepared.water)
                ],
            }
    if prepared.mv_allowed:
        mv = connection_cost(straight.length, rows, load_kw=load, mode=prepared.lv_mode, lv=False)
        wide = wide_crossings(straight, prepared.water)
        premium, extra = crossing_premium(rows, len(wide))
        options["mv_long_span"] = {
            **mv,
            "route": "mv_long_span",
            "line_usd": mv["line_usd"] + premium,
            "crossing_usd": premium,
            "crossing_status": CROSSING_STATUS,
            "wide_crossings_m": wide,
            "quantities": {**mv["quantities"], **extra},
            "catalogue_ids": [*mv["catalogue_ids"], *extra],
        }
    if not options:
        return None
    name, best = min(
        options.items(), key=lambda kv: (kv[1]["line_usd"] + kv[1]["transformers_usd"], kv[0])
    )
    return {
        **best,
        "target": target,
        "water": {
            "crosses": True,
            "straight_over_water_m": over,
            "chosen": name,
            "options_usd": {k: v["line_usd"] + v["transformers_usd"] for k, v in options.items()},
            "routed_m": routed.length_m if routed is not None else None,
        },
    }


def fit_candidate(
    identifier: str,
    region: Polygon,
    prepared: Prepared,
    terrain: Terrain,
    capacity: Capacity,
    rows: dict[str, Any],
    capacity_basis: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    inner_parts = polygons(region.buffer(-RULES["export_guard_m"]))
    if not inner_parts or not prepared.roads:
        return {"candidate_id": identifier, "status": "no_access"}
    inner = max(inner_parts, key=lambda p: p.area)
    road = min(prepared.roads, key=inner.distance)
    envelope = unary_union(
        [inner, road.intersection(inner.buffer(RULES["max_track_m"]))]
    ).convex_hull.buffer(5)
    forbidden = prepared.blocked.intersection(envelope)
    slope_values = touched(terrain.rasters["slope"], inner, prepared.crs)
    gx = touched(terrain.rasters["gradient_east"], inner, prepared.crs)
    gy = touched(terrain.rasters["gradient_north"], inner, prepared.crs)
    if not all(np.isfinite(v).all() for v in (slope_values, gx, gy)):
        return {"candidate_id": identifier, "status": "unknown_slope"}
    geographic = transform(prepared.to_ll, inner)
    try:
        layout = plan_layout(
            plot=mapping(geographic),
            target_kwp=capacity.pv_kwp,
            latitude=geographic.centroid.y,
            road=mapping(transform(prepared.to_ll, road)),
            exclusions=[mapping(transform(prepared.to_ll, p)) for p in polygons(forbidden)],
            battery_usable_kwh=capacity.battery_usable_kwh,
            load_side=mapping(transform(prepared.to_ll, prepared.load)),
            mini_grid=MiniGridSpec(
                slope_pct=float(np.tan(np.radians(slope_values.mean())) * 100),
                downhill_bearing_deg=math.degrees(math.atan2(-float(gx.mean()), -float(gy.mean())))
                % 360,
            ),
            spacing=SpacingRules(
                track_width_m=RULES["track_width_m"],
                max_offsite_track_m=RULES["max_track_m"],
                exclusion_setback_m=0,
            ),
            compact=CompactSpec(
                placement_samples=int(RULES["placement_samples"]),
                positions_per_template=int(RULES["positions_per_template"]),
                enclose_plot_holes=False,
            ),
        )
    except shapely.errors.GEOSException:
        # A floating-point overlay failure inside the pinned fitter (advanced.py's walkway
        # difference): the region is recorded as not fitted, never dropped silently, and the other
        # candidates go on.
        return {"candidate_id": identifier, "status": GEOMETRY_ERROR}
    report = layout.to_dict()
    if report["status"] != "fits":
        return {"candidate_id": identifier, "status": report["status"]}
    report["provenance"]["parameters"]["battery_usable_kwh"] = {
        "value": capacity.battery_usable_kwh,
        "unit": "kWh usable",
        "tag": "P",
        "source_id": None,
        "note": "Maximum stored usable battery across the run's lenses; "
        + "; ".join(f"{k}: {v}" for k, v in sorted((capacity_basis or {}).items())),
    }
    to_m = Transformer.from_crs(4326, prepared.crs, always_xy=True).transform
    features = report["geojson"]["features"]
    by_role: dict[str, BaseGeometry] = {}
    for f in features:
        role = f["properties"]["role"]
        by_role[role] = unary_union(
            [by_role.get(role, Polygon()), transform(to_m, shape(f["geometry"]))]
        )
    fence, house = by_role["enclosure"], by_role["power_house"]
    if fence.difference(prepared.land).area > 0.001:
        return {"candidate_id": identifier, "status": "fence_outside_screen"}
    if by_role.get("access_track", Polygon()).intersection(prepared.blocked).area > 0.001:
        return {"candidate_id": identifier, "status": "access_obstructed"}
    hand = touched(terrain.rasters["hand"], fence, prepared.crs)
    slope = touched(terrain.rasters["slope"], fence, prepared.crs)
    if (
        not np.isfinite(hand).all()
        or hand.min() < RULES["minimum_hand_m"]
        or not np.isfinite(slope).all()
        or slope.max() > RULES["maximum_slope_degrees"]
    ):
        return {"candidate_id": identifier, "status": "terrain_screen_failed"}
    wet_missing = True
    clear_min: int | None = None
    if "wet_clear" in terrain.rasters and "wet_count" in terrain.rasters:
        clear = touched(terrain.rasters["wet_clear"], fence, prepared.crs)
        wet = touched(terrain.rasters["wet_count"], fence, prepared.crs)
        known, excluded = wet_classes(wet, clear)
        if excluded.any():
            return {"candidate_id": identifier, "status": "wet_screen_failed"}
        wet_missing = not bool(known.all())
        clear_min = int(clear.min()) if np.isfinite(clear).all() else None
    wet_distance = None if prepared.wet_geometry.is_empty else fence.distance(prepared.wet_geometry)
    allowance = (
        0
        if wet_missing or wet_distance is None or wet_distance > RULES["water_distance_m"]
        else RULES["water_allowance_usd"]
    )
    quantities = fence_quantities(prepared, fence)
    line = connect(house.centroid, prepared, capacity, rows)
    if line is None:
        # over mapped water with no LV route and no MV allowed (pv-siting/6): the one case
        # the river rule drops a plot, and it says why
        return {"candidate_id": identifier, "status": NO_CONNECTION}
    costs = plot_cost(
        connection=line,
        access_m=report["search"]["access_length_m"],
        fence_m=report["search"]["fence_perimeter_m"],
        area_m2=report["area_used_m2"],
        crop_m2=quantities["cropland_m2"],
        mean_slope_degrees=quantities["mean_slope_degrees"],
        minimum_hand_m=float(hand.min()),
        crowns=quantities["trees_over_3m_estimate"],
        canopy_m2=quantities["priced_canopy_area_m2"],
        rows=rows,
        load_kw=capacity.peak_kw,
        wet_allowance_usd=allowance,
    )
    keep_roles = {
        "enclosure",
        "pv_table",
        "power_house",
        "access_track",
        "access_centerline",
        "dc_cable",
        "dc_trench",
        "gate",
        "walkway",
        "drainage",
    }
    return {
        "candidate_id": identifier,
        "status": "fits",
        "region": mapping(region),
        "polygon": mapping(transform(prepared.to_ll, region)),
        "cost": costs,
        "fitted_kwp": report["fitted_kwp"],
        "target_kwp": capacity.pv_kwp,
        "fence_area_m2": report["area_used_m2"],
        "fence_length_m": report["search"]["fence_perimeter_m"],
        "clearing_inside_fence": quantities,
        "power_house": mapping(transform(prepared.to_ll, house.centroid)),
        "dc_trench_m": report["search"]["dc_trench_length_m"],
        "layout": {
            "type": "FeatureCollection",
            "features": [f for f in features if f["properties"]["role"] in keep_roles],
        },
        "layout_provenance": report["provenance"],
        "evidence": {
            "minimum_hand_m": float(hand.min()),
            "maximum_slope_degrees": float(slope.max()),
            "wet_season_evidence_missing": wet_missing,
            "clear_dates_min": clear_min,
            "wet_distance_m": wet_distance,
            "drainage_distance_m": None
            if prepared.drainage.is_empty
            else fence.distance(prepared.drainage),
        },
        "flags": (["wet-season evidence missing"] if wet_missing else [])
        + ([WATER_FLAG] if line["water"]["crosses"] else []),
    }


# A pool of worker processes, each running `initializer(*initargs)` once, that ends its
# workers on exit (the API layer's spawn pool). None fits in this process.
FitPool = Callable[[Callable[..., None], tuple[Any, ...]], AbstractContextManager[Executor]]
# The layers and native rasters `fit_candidate` reads: a worker receives only these.
_FIT_LAYERS = ("canopy", "slope", "cover")
_FIT_RASTERS = ("slope", "gradient_east", "gradient_north", "hand", "wet_clear", "wet_count")
_fit_state: tuple[Prepared, Terrain, Capacity, dict[str, Any], dict[str, str]] | None = None


def _fit_init(state: tuple[Prepared, Terrain, Capacity, dict[str, Any], dict[str, str]]) -> None:
    """In each worker, once: keep the fit's read-only inputs for its candidates."""
    global _fit_state
    _fit_state = state


def _fit_one(item: tuple[str, Polygon]) -> dict[str, Any]:
    if _fit_state is None:
        raise RuntimeError("PV fit worker started without its inputs")
    prepared, terrain, capacity, rows, basis = _fit_state
    return fit_candidate(item[0], item[1], prepared, terrain, capacity, rows, basis)


def fit_all(
    candidates: Sequence[tuple[str, Polygon]],
    prepared: Prepared,
    terrain: Terrain,
    capacity: Capacity,
    rows: dict[str, Any],
    capacity_basis: Mapping[str, str] | None = None,
    progress: Callable[[int, int], None] | None = None,
    pool: FitPool | None = None,
) -> list[dict[str, Any]]:
    """Fit each candidate, in the given order, in this process or on the pool's workers.

    Each candidate's fit reads only its own region and the shared read-only inputs, and
    results come back in candidate order, so the result never depends on the worker count.
    """
    reports: list[dict[str, Any]] = []

    def done(report: dict[str, Any]) -> None:
        reports.append(report)
        if progress is not None:
            progress(len(reports), len(candidates))

    basis = dict(capacity_basis or {})
    if pool is None or len(candidates) < 2:
        for identifier, region in candidates:
            done(fit_candidate(identifier, region, prepared, terrain, capacity, rows, basis))
        return reports
    view = replace(
        prepared,
        layers={k: prepared.layers[k] for k in _FIT_LAYERS},
        mask_features=[],
    )
    native = Terrain({k: v for k, v in terrain.rasters.items() if k in _FIT_RASTERS}, (), ())
    with pool(_fit_init, ((view, native, capacity, rows, basis),)) as executor:
        for report in executor.map(_fit_one, candidates):
            done(report)
    return reports


def compute(
    request: Request,
    terrain: Terrain,
    rows: dict[str, Any],
    progress: Callable[[int, int], None] | None = None,
    pool: FitPool | None = None,
) -> dict[str, Any]:
    lens, capacity = request.design()
    result: dict[str, Any] = {
        "code_version": CODE_VERSION,
        "source_commit": SOURCE_COMMIT,
        "status": "no_pv" if capacity.pv_kwp == 0 else "no_fit",
        "design_lens": lens,
        "capacity": capacity.model_dump(),
        "capacity_basis": request.capacity_basis,
        "seed": request.seed,
        "sources": [s.model_dump(mode="json") for s in request.sources],
        "rules": RULES,
        "rule_provenance": {
            name: {
                "value": value,
                "unit": "m2"
                if name.endswith("m2")
                else "m"
                if name.endswith("_m")
                else "USD2025"
                if name.endswith("usd")
                else "degrees"
                if name.endswith("degrees")
                else "count"
                if name in {"minimum_clear_dates", "placement_samples", "positions_per_template"}
                else "fraction",
                "tag": "D",
                "source": "GISEle-L's PV plot fitter",
                "note": "owner search rule"
                if name in {"search_buffer_m", "separation_m"}
                else "prototype planning assumption; not a surveyed design limit",
            }
            for name, value in RULES.items()
        },
        "cost_assumptions": ASSUMPTIONS,
        "activation": "held",
        "candidates": [],
        "chosen": None,
        "field_checks": [],
        "selection": "first complete triple by cost, not minimum summed cost",
    }
    if capacity.pv_kwp == 0:
        return result
    if capacity.pv_kwp >= 1000:
        return {
            **result,
            "status": "unsupported_capacity",
            "reason": (
                "The pinned mini-grid layout supports PV below 1,000 kWp; "
                "utility layout needs a separate integration review."
            ),
        }
    try:
        prepared = prepare(request, terrain)
    except WindowTooLarge as exc:
        return {**result, "status": "too_large", "reason": str(exc)}
    candidates = regions(prepared)
    # The necessary access-width screen, ahead of the layout: a region it
    # removes could never fit, so the fitted set and the choice are the full layout's.
    kept = reachable(candidates, access_corridors(prepared.area, prepared.blocked, prepared.roads))
    to_fit = [c for c, keep in zip(candidates, kept, strict=True) if keep]
    reports = iter(
        fit_all(to_fit, prepared, terrain, capacity, rows, request.capacity_basis, progress, pool)
    )
    fitted, attempts = [], []
    for (identifier, _), keep in zip(candidates, kept, strict=True):
        candidate = next(reports) if keep else {"candidate_id": identifier, "status": SCREENED_OUT}
        attempts.append({"candidate_id": identifier, "status": candidate["status"]})
        if candidate["status"] == "fits":
            fitted.append(candidate)
    chosen = choose(fitted, request.selected_candidate)
    checks = (
        [c for c in (field_check(chosen[0], fitted),) if c] + crossing_checks(chosen[0], fitted)
        if chosen
        else []
    )
    result.update(
        status="complete" if len(chosen) == 3 else "partial" if chosen else "no_fit",
        candidates=[{k: v for k, v in c.items() if k != "region"} for c in chosen],
        chosen=chosen[0]["candidate_id"] if chosen else None,
        field_checks=checks,
        connection_target=dict(CONNECTION_TARGET),
        attempts=attempts,
        access_screen={
            "rule": (
                "necessary only: free space eroded by half the track width less the slack, "
                "in components within that reach of a road, must come within it of the region"
            ),
            "track_width_m": RULES["track_width_m"],
            "slack_m": ACCESS_SLACK_M,
            "source": "docs/methods/06-site-and-resource.md",
            "regions": len(candidates),
            "fitted": len(to_fit),
            "screened_out": len(candidates) - len(to_fit),
        },
        metric_crs=prepared.crs,
        layers={"type": "FeatureCollection", "features": prepared.mask_features},
    )
    return canonical.normalise(result)  # type: ignore[no-any-return]


def cache_key(request: Request, terrain: Terrain, rows: dict[str, Any]) -> str:
    """Hash actual artefacts too, so incorrect caller version labels cannot reuse a fit."""
    rasters = {
        name: {
            "checksum": hashlib.sha256(np.ascontiguousarray(win.data).tobytes()).hexdigest(),
            "shape": win.data.shape,
            "dtype": str(win.data.dtype),
            "transform": win.transform,
            "crs": CRS(win.crs).to_string(),
            "nodata": win.nodata,
        }
        for name, win in sorted(terrain.rasters.items())
    }
    # Road samples start at a line's first point, and equal-distance ties follow
    # input order. Preserve both in the key without changing the pinned fitter.
    vectors = {
        name: [g.wkb_hex for g in terrain.roads]
        if name == "roads"
        else sorted(g.normalize().wkb_hex for g in getattr(terrain, name))
        for name in ("buildings", "roads", "water")
    }
    return canonical.digest(
        {
            "version": CODE_VERSION,
            "request": request.model_dump(mode="json"),
            "rasters": rasters,
            "vectors": vectors,
            "cost_rows": rows,
            "cost_assumptions": ASSUMPTIONS,
            "rules": RULES,
            "access_slack_m": ACCESS_SLACK_M,
        }
    )
