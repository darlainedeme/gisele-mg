"""The PV plot search. The result is kept apart from block 5's own siting."""

from __future__ import annotations

import hashlib
import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field
from scipy.ndimage import find_objects, label, maximum_filter
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.geometry.base import BaseGeometry

from gisele.core.params import Param, param, resolve
from gisele.core.types import RasterWindow

# Separate artefact version: activation must bump blocks 5, 6, 7, 8 and 11. v3 uses the run
# catalogue, native fitter quantities and separate mask artefacts. v4 screens regions on the access
# width before the layout (attempts name the screen). v5 (activation part 2): mapped OSM water is
# read 15 m wide, as the prototype read it, so its setback is 30 m from a stream's centreline or a
# water body's outline; the two transformer ends are sized and priced by Block 7's rule. v6: the
# line is priced to the load centre, as v5 priced it; a straight line over mapped water falls back
# to the cheaper of an LV route on Block 7's graph and an MV long span (flagged), and the LV
# conductor is Block 7's for the village's design peak (gisele.core.pv_connect,
# gisele.core.pv_plot_costs.lv_check).
CODE_VERSION = "pv-siting/6"
SOURCE_COMMIT = "82a8b6a6"
RULES = {
    "search_buffer_m": 500,
    "building_setback_m": 15,
    "road_setback_m": 10,
    "water_setback_m": 15,
    "osm_water_reading_m": 15,
    "canopy_threshold_m": 1,
    "ndvi_threshold": 0.35,
    "maximum_slope_degrees": 8,
    "minimum_hand_m": 2,
    "opening_radius_m": 1,
    "minimum_region_m2": 400,
    "whole_component_m2": 20000,
    "window_radius_m": 100,
    "grid_spacing_m": 100,
    "separation_m": 300,
    "export_guard_m": 0.05,
    "placement_samples": 8,
    "positions_per_template": 8,
    "track_width_m": 3,
    "max_track_m": 600,
    "minimum_clear_dates": 3,
    "wet_share": 0.5,
    "water_distance_m": 30,
    "water_allowance_usd": 5000,
    "waterlogging_hand_m": 5,
}
# Activation part 2b: the Study options switch, under its own prefix so no block reads it. Off,
# nothing runs and no run's key, output or lock entry moves. On, a finished run starts the PV job,
# and the plots landing start a continuation run that takes the chosen plot through blocks 5 to 8.
PREFIX = "pv_siting"
SWITCH = f"{PREFIX}.activation"
# the continuation's marker: the run whose PV plots it takes, and the plot
FROM_RUN = f"{PREFIX}.from_run"
PLOT = f"{PREFIX}.plot"
# the search's memory bound in one-metre cells (`gisele.data.pv_siting.prepare`): above it
# the answer is "too large for PV siting" and the preview's plot stands
CELL_LIMIT = 25_000_000
PARAMS: dict[str, Param] = {
    "activation": param(
        False,
        None,
        "PV siting: on, after the run a separate job fits the PV field, its "
        "fence, tables, power house and access track on mapped open land and ranks three "
        "plots by cost; once they land, the run continues on the first plot through blocks 5 "
        "to 8. Off, the default, the run is as before and the PV layout page says the "
        "preview's plot stands",
    )
}


def activation_on(assumptions: Mapping[str, Any] | None) -> bool:
    return bool(resolve(PARAMS, assumptions or {}, PREFIX)["activation"].value)


REQUIRED_RASTERS = frozenset(
    {
        "canopy",
        "dry_ndvi",
        "cover",
        "slope",
        "hand",
        "drainage",
        "gradient_east",
        "gradient_north",
    }
)


class Source(BaseModel):
    """Exact inputs to the catalogue digest; no signed URLs or household records."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset: str
    version: str
    checksum: str
    licence: str
    attribution: str
    scenes: tuple[str, ...] = ()
    retrieved_at: str | None = None


class Capacity(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False, extra="forbid")
    pv_kwp: float = Field(ge=0)
    battery_usable_kwh: float = Field(ge=0)
    peak_kw: float = Field(gt=0)


class Request(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    outline: dict[str, Any]
    load_centre: tuple[float, float]
    capacities: dict[str, Capacity]
    sources: tuple[Source, ...]
    selected_candidate: str | None = None
    seed: int = 20260924
    capacity_basis: dict[str, str] = Field(default_factory=dict)
    metric_crs: str | None = None
    # pv-siting/6: Block 7's LV mode and whether the run allows MV (Block 7's mv_option is
    # not lv_only), for the line's cable and the river rule
    lv_mode: str = "overhead"
    mv_allowed: bool = True

    def design(self) -> tuple[str, Capacity]:
        if not self.capacities:
            raise ValueError("PV layout requires a capacity for at least one lens")
        lens = max(sorted(self.capacities), key=lambda k: self.capacities[k].pv_kwp)
        # Reserve enough indoor space and check the line against both lenses too.
        return lens, Capacity(
            pv_kwp=self.capacities[lens].pv_kwp,
            battery_usable_kwh=max(c.battery_usable_kwh for c in self.capacities.values()),
            peak_kw=max(c.peak_kw for c in self.capacities.values()),
        )


@dataclass(frozen=True)
class Terrain:
    """Source windows may have different CRSs/resolutions; vectors are WGS84.

    Only footprint geometry is accepted, never building/household attributes.
    HAND and drainage must come from the same declared DEM hydrology product.
    """

    rasters: Mapping[str, RasterWindow]
    buildings: tuple[BaseGeometry, ...]
    roads: tuple[BaseGeometry, ...]
    water: tuple[BaseGeometry, ...] = ()


def polygons(geometry: BaseGeometry) -> list[Polygon]:
    if geometry.is_empty:
        return []
    if isinstance(geometry, Polygon):
        return [geometry]
    return [p for g in getattr(geometry, "geoms", ()) for p in polygons(g)]


def wet_observations(
    green: np.ndarray, swir: np.ndarray, scl: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """MNDWI > 0 on clear, finite reflectances; clouds never enter the denominator."""
    denominator = green + swir
    valid = (
        np.isin(scl, [4, 5, 6, 7])
        & np.isfinite(green)
        & np.isfinite(swir)
        & (green >= 0)
        & (swir >= 0)
        & (denominator > 0)
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        index = (green - swir) / denominator
    return valid, valid & (index > 0)


def wet_classes(wet: np.ndarray, clear: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if wet.shape != clear.shape:
        raise ValueError("Wet and clear counts must share a grid")
    finite = np.isfinite(wet) & np.isfinite(clear)
    if np.any(
        finite & ((wet < 0) | (clear < wet) | (wet != np.floor(wet)) | (clear != np.floor(clear)))
    ):
        raise ValueError("Wet observations must be integer counts between zero and clear counts")
    known = finite & (clear >= RULES["minimum_clear_dates"])
    return known, known & (wet >= RULES["wet_share"] * clear)


class SearchArea(Protocol):
    area: BaseGeometry
    land: BaseGeometry
    roads: list[LineString]


def regions(prepared: SearchArea) -> list[tuple[str, Polygon]]:
    x0, y0, x1, y1 = prepared.area.bounds
    step = RULES["grid_spacing_m"]
    windows = [
        Point(x, y).buffer(RULES["window_radius_m"])
        for x in np.arange(math.floor(x0 / step) * step, x1 + step, step)
        for y in np.arange(math.floor(y0 / step) * step, y1 + step, step)
        if prepared.area.distance(Point(x, y)) < RULES["window_radius_m"]
    ]
    for road in prepared.roads:
        windows.extend(
            road.interpolate(float(d)).buffer(RULES["window_radius_m"])
            for d in np.arange(0, road.length + 1, step)
        )
    unique: dict[str, Polygon] = {}
    for component in polygons(prepared.land):
        pieces = (
            [component]
            if component.area <= RULES["whole_component_m2"]
            else [component.intersection(w) for w in windows if component.intersects(w)]
        )
        for piece in pieces:
            for p in polygons(piece):
                if p.area >= RULES["minimum_region_m2"]:
                    key = hashlib.sha256(p.normalize().wkb).hexdigest()[:12]
                    unique["P" + key] = p
    return sorted(unique.items())


# The access-width screen's slack: 1 cm in the first version, widened so the screen stays a
# necessary condition under the port's own check, which accepts a track overlapping the
# blocked mask by up to 0.001 m2 (a 1 m pixel's corner reaches 3.2 cm into it at that area).
ACCESS_SLACK_M = 0.05
SCREENED_OUT = "no_road_connection"


def access_corridors(
    area: BaseGeometry, blocked: BaseGeometry, roads: Sequence[LineString]
) -> list[Polygon]:
    """Free space a full-width track's centre can use, in the parts that reach a road.

    The necessary 3 m access-width screen. A fitted track is its
    centreline buffered by half the track width with flat ends, ends on a road, starts
    at a door inside the plot and overlaps the blocked mask by at most 0.001 m2. Every
    centreline point at least a half width from both ends carries a disc of that radius
    inside the track, so those points lie in one component of the free space eroded by
    the radius less the slack, and that component comes within the radius of both the
    road and the plot. A region no such component comes near can never fit. A kept
    region may still fail the layout: the screen is necessary, never sufficient.

    The free space is not clipped to the search area, unlike the first version's: the
    blocked mask covers only the search window, so a track may leave through its edge.
    Buffers approximate arcs by inscribed chords, so the eroded space is never smaller
    than the exact one, and distances are exact.
    """
    if not roads:
        return []
    radius = RULES["track_width_m"] / 2
    erode = radius - ACCESS_SLACK_M
    reach = RULES["max_track_m"] + RULES["track_width_m"] + 1 - erode
    x0, y0, x1, y1 = area.bounds
    # The eroded free space is the eroded universe less the blocked mask dilated by the
    # same distance. Each blocked part is dilated on its own and the parts merged: GEOS
    # buffers one large multipolygon about ten times slower.
    grown = shapely.union_all(shapely.buffer(shapely.get_parts(blocked), erode))
    eroded = polygons(box(x0 - reach, y0 - reach, x1 + reach, y1 + reach).difference(grown))
    tree = STRtree(list(roads))
    near = radius + ACCESS_SLACK_M
    return [p for p in eroded if len(tree.query(p, predicate="dwithin", distance=near))]


def reachable(
    candidates: Sequence[tuple[str, BaseGeometry]], corridors: Sequence[Polygon]
) -> list[bool]:
    """Whether each region comes within a half track width (plus slack) of a corridor."""
    if not corridors:
        return [False] * len(candidates)
    tree = STRtree(list(corridors))
    near = RULES["track_width_m"] / 2 + ACCESS_SLACK_M
    return [
        bool(len(tree.query(region, predicate="dwithin", distance=near)))
        for _, region in candidates
    ]


def choose(
    candidates: Sequence[dict[str, Any]], selected: str | None = None
) -> list[dict[str, Any]]:
    """First complete triple by cost, not minimum summed cost. Keep smaller sets explicit."""
    ranked = sorted(candidates, key=lambda c: (c["cost"]["total_usd"], c["candidate_id"]))
    geometries = {c["candidate_id"]: shape(c["region"]) for c in ranked}
    compatible = {
        (a["candidate_id"], b["candidate_id"]): geometries[a["candidate_id"]].distance(
            geometries[b["candidate_id"]]
        )
        >= RULES["separation_m"] - 1e-6
        for a, b in itertools.combinations(ranked, 2)
    }
    pinned = next((c for c in ranked if c["candidate_id"] == selected), None)
    if selected is not None and pinned is None:
        raise ValueError("Selected PV plot does not fit this capacity and evidence")
    for size in range(min(3, len(ranked)), 0, -1):
        for combination in itertools.combinations(ranked, size):
            if pinned is not None and not any(c["candidate_id"] == selected for c in combination):
                continue
            if all(
                compatible[a["candidate_id"], b["candidate_id"]]
                for a, b in itertools.combinations(combination, 2)
            ):
                result = list(combination)
                if pinned is not None:
                    result = [pinned, *[c for c in result if c["candidate_id"] != selected]]
                return result
    return []


def _next_plot(
    chosen: dict[str, Any], candidates: Sequence[dict[str, Any]]
) -> dict[str, Any] | None:
    alternatives = sorted(
        [
            c
            for c in candidates
            if c["candidate_id"] != chosen["candidate_id"]
            and shape(c["region"]).distance(shape(chosen["region"])) >= RULES["separation_m"] - 1e-6
        ],
        key=lambda c: (c["cost"]["total_usd"], c["candidate_id"]),
    )
    return alternatives[0] if alternatives else None


def crossing_checks(
    chosen: dict[str, Any], candidates: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """pv-siting/6: the chosen plot's line crosses mapped water, and each crossing goes to the field
    plan (the river rule flags a crossing, never drops it). On a routed LV line, one check for each
    place a mapped road or path crosses the water, naming what to verify; on an MV long span, one
    check for the span, its price a placeholder not yet sourced (point 3)."""
    line = chosen["cost"]["connection"]
    water = line.get("water") or {}
    if not water.get("crosses"):
        return []
    alternative = _next_plot(chosen, candidates)
    common = {
        "tag": "D",
        "alternative": alternative["candidate_id"] if alternative else None,
        "effect_usd": max(0.0, alternative["cost"]["total_usd"] - chosen["cost"]["total_usd"])
        if alternative
        else None,
        "basis": "Cost of moving to the next separated fitted plot; the crossing is priced from "
        "the map, not surveyed",
    }
    if line.get("route") == "lv_routed":
        crossings = line.get("crossings") or []
        return [
            {
                "id": "pv_connection_crossing" + (f"_{i + 1}" if len(crossings) > 1 else ""),
                "question": "Confirm what carries the mapped road or path over the water here: "
                "a bridge, a ford or a culvert, and whether a line can follow it",
                "reasons": ["connection crosses mapped water on a mapped road or path"],
                "crossing": "lv_routed",
                "metres_over_water": c["over_water_m"],
                "at": c["at"],
                **common,
            }
            for i, c in enumerate(crossings)
        ]
    return [
        {
            "id": "pv_connection_crossing",
            "question": "Confirm the line can span the water: a long-span structure on each bank",
            "reasons": ["connection crosses mapped water on a long span"],
            "crossing": "mv_long_span",
            "metres_over_water": water.get("straight_over_water_m"),
            "wide_crossings_m": line.get("wide_crossings_m"),
            "crossing_usd": line.get("crossing_usd"),
            "crossing_status": line.get("crossing_status"),
            **common,
        }
    ]


def field_check(
    chosen: dict[str, Any], candidates: Sequence[dict[str, Any]]
) -> dict[str, Any] | None:
    evidence = chosen["evidence"]
    distance = evidence["drainage_distance_m"]
    reasons = []
    if evidence["wet_season_evidence_missing"]:
        reasons.append("wet-season evidence missing")
    if evidence["minimum_hand_m"] < RULES["waterlogging_hand_m"]:
        reasons.append("minimum HAND under 5 m")
    if distance is not None and distance <= RULES["water_distance_m"]:
        reasons.append("fence within 30 m of drainage cells")
    if not reasons:
        return None
    alternatives = sorted(
        [
            c
            for c in candidates
            if c["candidate_id"] != chosen["candidate_id"]
            and shape(c["region"]).distance(shape(chosen["region"])) >= RULES["separation_m"] - 1e-6
        ],
        key=lambda c: (c["cost"]["total_usd"], c["candidate_id"]),
    )
    alternative = alternatives[0] if alternatives else None
    return {
        "id": "pv_waterlogging",
        "question": "Confirm the plot does not waterlog in the rains",
        "reasons": reasons,
        "tag": "D",
        "alternative": alternative["candidate_id"] if alternative else None,
        "effect_usd": max(0.0, alternative["cost"]["total_usd"] - chosen["cost"]["total_usd"])
        if alternative
        else None,
        "basis": "Cost of moving to the next separated fitted plot; not a probability of flooding",
    }


def crown_peaks(
    height: np.ndarray,
    resolution_m: float = 1.0,
    threshold_m: float = 3.0,
    separation_m: float = 5.0,
) -> list[tuple[int, int]]:
    """One peak per connected plateau, local maximum in a 5 m window.

    This proxy can merge touching crowns or split large crowns. Count uncertainty
    cannot be inferred from the height raster alone; field inventory is required.
    """
    valid = np.isfinite(height) & (height > threshold_m)
    size = max(3, round(separation_m / resolution_m) | 1)
    terrain = np.where(valid, height, -np.inf)
    peaks = valid & (terrain == maximum_filter(terrain, size=size, mode="constant", cval=-np.inf))
    groups, _ = label(peaks, np.ones((3, 3)))
    result = []
    for group, window in enumerate(find_objects(groups), 1):
        if window is None:
            continue
        rr, cc = np.where(groups[window] == group)
        rr, cc = rr + window[0].start, cc + window[1].start
        # Deterministic central pixel for a plateau, with no individual tree IDs.
        index = np.argmin((rr - rr.mean()) ** 2 + (cc - cc.mean()) ** 2)
        result.append((int(rr[index]), int(cc[index])))
    return result
