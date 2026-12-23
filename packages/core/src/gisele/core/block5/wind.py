"""Block 5's wind reading, behind `block5.wind_option`: each turbine class's output at the plot and
at the windiest cell nearby. It sizes no turbine, and wind never counts as firm power.

The atlas sets the level and the reanalysis the hours. Each turbine class's hub mean comes
from the Global Wind Atlas's own 10 m and 50 m means at a cell, through the power law
(alpha = ln(v50/v10)/ln 5), a D screening transform, computed for each class's own tower,
never one middle height for all. The hours are the solar typical year's (PVGIS `tmy`'s
`WS10m`, or NASA POWER's `WS50M` where the solar year is NASA POWER's), scaled so their mean
is each hub's mean. Missing or negative weather gives no hours, never calm ones.

Two placements, never substituted: the default puts the turbines at the power-house plot, on the
atlas cell that holds the plot's centre; the optimistic case on the windiest atlas cell within
`wind_search_m` of the plot, at least `wind_building_m` from any building, ranked at the middle
class's hub, then by distance, then by the cell's position. Where no such cell is windier than the
plot's own, the two are one case and only the default is written. Each class passes the entry rule
at a placement where its hub mean there reaches `wind_entry_ms`. The generic curve's capacity factor
is a "generic turbine scenario" (D) and shuts the turbine down at exactly cut-out.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

import numpy as np
import shapely
from pydantic import BaseModel

from gisele.core.geometry import WGS84, project, project_xy
from gisele.core.params import Param, param
from gisele.core.types import Artefact, FeatureSet, Tag, Value

DESIGN = "GISEle's wind screening design"
PLACEHOLDER = f"{DESIGN}: a placeholder (D) until it is validated"

CLASSES: tuple[tuple[str, float, str], ...] = (
    ("5 kW", 5.0, "wind_hub_5kw_m"),
    ("20 kW", 20.0, "wind_hub_20kw_m"),
    ("50 kW", 50.0, "wind_hub_50kw_m"),
)
# the class whose hub ranks the optimistic cell: the middle one, the design's 24 m
RANK_CLASS = "wind_hub_20kw_m"

PARAMS: dict[str, Param] = {
    "wind_option": param(
        True,
        None,
        "Wind reading, provisional and on by default. On, the tool reads the long-term "
        "mean wind at each turbine size's hub height at the power-house plot and at the "
        "windiest atlas cell nearby, each checked against the entry rule, and the "
        "hour-by-hour wind of the typical solar year. Off, nothing is read and the "
        "results are as before. Its sources and why it is on are in the methods record "
        "sources-on-by-default",
    ),
    "wind_hub_5kw_m": param(18.0, "m", f"{PLACEHOLDER}: the 5 kW class's 18 m tower"),
    "wind_hub_20kw_m": param(24.0, "m", f"{PLACEHOLDER}: the 20 kW class's 24 m tower"),
    "wind_hub_50kw_m": param(36.0, "m", f"{PLACEHOLDER}: the 50 kW class's 36 m tower"),
    "wind_entry_ms": param(
        4.5, "m/s", f"{PLACEHOLDER}: a class enters sizing where its hub mean reaches 4.5 m/s"
    ),
    "wind_search_m": param(
        2000.0, "m", f"{PLACEHOLDER}: the optimistic case's windiest cell within 2 km of the plot"
    ),
    "wind_building_m": param(
        150.0, "m", f"{PLACEHOLDER}: the optimistic case's cell at least 150 m from any building"
    ),
    "wind_cut_in_ms": param(3.0, "m/s", f"{PLACEHOLDER}: the generic curve's cut-in"),
    "wind_rated_ms": param(11.0, "m/s", f"{PLACEHOLDER}: the generic curve's rated speed"),
    "wind_cut_out_ms": param(
        25.0, "m/s", f"{PLACEHOLDER}: the generic curve's cut-out, shut down from it"
    ),
    "wind_losses_pct": param(10.0, "%", f"{PLACEHOLDER}: availability and electrical losses, 10%"),
}

OPTIMISTIC = "optimistic case"
GENERIC = "generic turbine scenario"
SOURCE_HEIGHTS = (10.0, 50.0)


def shear_alpha(v1: float, v2: float, h1: float = 10.0, h2: float = 50.0) -> float:
    """The power law's exponent through two means, v1 at h1 and v2 at h2 (the atlas's 10 m
    and 50 m by default): ln(v2/v1) / ln(h2/h1)."""
    return math.log(v2 / v1) / math.log(h2 / h1)


def at_height(v1: float, v2: float, height_m: float, h1: float = 10.0, h2: float = 50.0) -> float:
    """The mean speed at `height_m` by the power law through the two means: v1 at h1 and v2
    at h2 exactly."""
    return float(v1 * (height_m / h1) ** shear_alpha(v1, v2, h1, h2))


def net_energy_kwh(rated_kw: float, share: np.ndarray, retained: float, hours: np.ndarray) -> float:
    """A turbine's net energy: rated power times the curve's share in each interval times the
    retained output fraction, times each interval's length in hours, summed once (for the sizing;
    the losses are never applied twice)."""
    return float(np.sum(rated_kw * np.asarray(share, dtype=float) * retained * np.asarray(hours)))


def power_curve(v: np.ndarray, cut_in: float, rated: float, cut_out: float) -> np.ndarray:
    """The generic curve as a share of rated power: nothing below cut-in, nothing from cut-out on,
    rated from the rated speed to cut-out, and (v^3 - cut_in^3) / (rated^3 - cut_in^3) between."""
    v = np.asarray(v, dtype=float)
    out = (v**3 - cut_in**3) / (rated**3 - cut_in**3)
    out = np.where(v < cut_in, 0.0, out)
    out = np.where(v >= rated, 1.0, out)
    return np.asarray(np.where(v >= cut_out, 0.0, out), dtype=float)


def scale_hours(ws: np.ndarray, hub_mean: float) -> np.ndarray:
    """The hours scaled so their mean is `hub_mean` (equal hours, so the plain mean is the
    duration-weighted one)."""
    return np.asarray(ws, dtype=float) * (hub_mean / float(np.mean(ws)))


def height_basis(hub_m: float) -> str:
    """How a hub height stands to the atlas's two layers: between them, at one, or beyond."""
    lo, hi = SOURCE_HEIGHTS
    if hub_m in SOURCE_HEIGHTS:
        return "at a source height"
    return "interpolated" if lo < hub_m < hi else "extrapolated"


def atlas_release(versions: list[str]) -> str:
    """The atlas release named from the mirrored files' own folder (`country_tifs_v4` reads "Global
    Wind Atlas 4"), never relabelled."""
    names = []
    for v in versions:
        m = re.search(r"_v(\d+)$", v)
        names.append(f"Global Wind Atlas {m.group(1)}" if m else f"Global Wind Atlas ({v})")
    return names[0] if len(set(names)) == 1 else " and ".join(sorted(set(names)))


class EntryRule(BaseModel):
    threshold_ms: float
    passes: bool
    note: str


class ClassReading(BaseModel):
    """One turbine class at one placement: its hub, the mean there and how it was reached
    from the atlas's heights, the generic curve's capacity factor and the entry rule."""

    turbine_class: str
    rated_kw: float
    hub_m: float
    height_basis: str
    hub_mean_ms: Value
    capacity_factor: Value
    entry: EntryRule


class WindPlacement(BaseModel):
    """One placement's reading: where, the atlas's two means and the shear through them,
    and each turbine class's reading there."""

    placement: Literal["plot", "windiest"]
    label: str
    lon: float
    lat: float
    distance_m: float  # from the plot's centre to the cell's
    nearest_building_m: float | None
    v10_ms: float
    v50_ms: float
    alpha: float
    classes: list[ClassReading]


class WindReading(BaseModel):
    atlas: str  # the release, from the mirrored files' own folder
    rank_hub_m: float  # the hub the optimistic cell is ranked at
    placements: list[WindPlacement]
    # the hours: the solar typical year's speed at its source height, its months and its mean
    hours: Value
    hours_height_m: float | None
    curve: str
    note: str


def _cell_of(cells: dict[str, Any], lon: float, lat: float) -> int | None:
    """The atlas cell that holds a point: the nearest cell centre in degrees on the regular
    grid, within half a cell either way."""
    lons, lats = np.asarray(cells["lon"]), np.asarray(cells["lat"])
    if not len(lons):
        return None
    half = float(cells["cell_deg"]) / 2.0
    cheb = np.maximum(np.abs(lons - lon), np.abs(lats - lat))
    i = int(np.argmin(cheb))
    return i if cheb[i] <= half + 1e-12 else None


def _nearest_building(buildings: FeatureSet, x: np.ndarray, y: np.ndarray, crs: str) -> np.ndarray:
    """Each point's distance in metres to the nearest building footprint (inf with none)."""
    if not len(buildings):
        return np.full(len(x), np.inf)
    geoms = project(buildings.geometry, WGS84, crs)
    tree = shapely.STRtree(geoms)
    pts = shapely.points(x, y)
    idx = tree.nearest(pts)
    return np.asarray(shapely.distance(pts, geoms[idx]), dtype=float)


def _hours(point: Artefact[dict[str, Any]] | None) -> tuple[np.ndarray | None, Value, float | None]:
    """The hours to scale, their Value and their source height. Missing, non-finite or
    negative speeds, or a zero mean, give no hours: missing weather is never calm weather."""
    if point is None or not point.available:
        note = (point.note if point is not None else None) or "no typical year of wind"
        return None, Value.unavailable(f"no hourly wind: {note}", unit="m/s"), None
    pay = point.payload
    raw = pay.get("speed_ms")
    height = float(pay.get("height_m", 10.0))
    ws = np.asarray(raw if raw is not None else [], dtype=float)
    if not len(ws) or not np.isfinite(ws).all() or (ws < 0).any():
        bad = int((~np.isfinite(ws) | (ws < 0)).sum()) if len(ws) else 0
        why = f"{bad} hours missing or negative" if bad else "no hours"
        return None, Value.unavailable(f"no hourly wind: {why}, never read as calm", "m/s"), height
    if float(ws.mean()) <= 0:
        return None, Value.unavailable("no hourly wind: its mean is zero", unit="m/s"), height
    months = ", ".join(f"{m['year']}-{m['month']:02d}" for m in pay.get("tmy_months") or [])
    source = pay.get("source", "pvgis")
    what = (
        f"NASA POWER's hourly speed at {height:g} m (WS50M) in the solar year {pay.get('year')}, "
        "the fallback where the solar year is NASA POWER's, a separate proxy"
        if source == "nasa-power"
        else f"ERA5's hourly speed at {height:g} m in PVGIS's typical year ({months})"
    )
    return (
        ws,
        Value(
            value=round(float(ws.mean()), 3),
            unit="m/s",
            tag=Tag.PROXY,
            sources=point.sources,
            note=f"{what}, local standard time (UTC{int(pay['utc_offset_h']):+d}); its mean, "
            "before scaling to each hub's mean (the atlas sets the level, the reanalysis the "
            "hours, the solar year's own, so sun and wind keep their pairing)",
        ),
        height,
    )


def read_wind(
    cells: Artefact[dict[str, Any]],
    point: Artefact[dict[str, Any]] | None,
    plot: tuple[float, float],
    buildings: FeatureSet,
    crs: str,
    p: dict[str, Param],
) -> tuple[WindReading | None, dict[str, np.ndarray], list[str]]:
    """The two placements' readings, the hub-height hours of each class at each (for block
    6's file), and the warnings. None when the atlas has no cells for the site."""
    warnings: list[str] = []
    hubs_m = {name: float(p[name].value) for _, _, name in CLASSES}
    entry = float(p["wind_entry_ms"].value)
    search = float(p["wind_search_m"].value)
    gap = float(p["wind_building_m"].value)
    curve = (
        float(p["wind_cut_in_ms"].value),
        float(p["wind_rated_ms"].value),
        float(p["wind_cut_out_ms"].value),
    )
    losses = float(p["wind_losses_pct"].value)
    keep = 1.0 - losses / 100.0
    curve_ok = curve[0] < curve[1] < curve[2] and 0.0 <= keep <= 1.0
    if not curve_ok:
        warnings.append(
            "the generic curve needs cut-in < rated < cut-out and losses between 0 and 100%: "
            "no capacity factor"
        )
    if not cells.available or not len(cells.payload.get("lon", ())):
        warnings.append(cells.note or "no Global Wind Atlas 10 m and 50 m cells for the site")
        return None, {}, warnings
    c = cells.payload
    lons, lats = np.asarray(c["lon"], dtype=float), np.asarray(c["lat"], dtype=float)
    v10, v50 = np.asarray(c["v10"], dtype=float), np.asarray(c["v50"], dtype=float)
    alpha = np.log(v50 / v10) / np.log(5.0)
    x, y = project_xy(lons, lats, WGS84, crs)
    px, py = project_xy(np.array([plot[0]]), np.array([plot[1]]), WGS84, crs)
    dist = np.hypot(x - px[0], y - py[0])
    near_b = _nearest_building(buildings, x, y, crs)
    release = atlas_release([str(v) for v in c.get("releases") or ["unknown"]])

    ws, hours, hours_height = _hours(point)
    if ws is None:
        warnings.append(f"the wind reading has no hours ({hours.note}); its means stand")

    def hub_means(height: float) -> np.ndarray:
        return np.asarray(v10 * (height / 10.0) ** alpha, dtype=float)

    def class_reading(i: int, kind: str, name: str, kw: float, param_name: str) -> ClassReading:
        hub = hubs_m[param_name]
        label = "default" if kind == "plot" else OPTIMISTIC
        if not (math.isfinite(hub) and hub > 0):
            why = f"the {name} class's hub height ({hub:g} m) is not a height"
            return ClassReading(
                turbine_class=name,
                rated_kw=kw,
                hub_m=hub,
                height_basis="invalid",
                hub_mean_ms=Value.unavailable(why, unit="m/s"),
                capacity_factor=Value.unavailable(why),
                entry=EntryRule(threshold_ms=entry, passes=False, note=why),
            )
        h = float(hub_means(hub)[i])
        basis = height_basis(hub)
        factor: Value
        if ws is not None and curve_ok:
            cf = float(power_curve(scale_hours(ws, h), *curve).mean()) * keep
            factor = Value(
                value=round(cf, 4),
                unit=None,
                tag=Tag.DEFAULT,
                sources=cells.sources + (point.sources if point is not None else ()),
                note=f"{GENERIC} (D, no manufacturer's curve): cut-in {curve[0]:g}, rated "
                f"{curve[1]:g}, cut-out {curve[2]:g} m/s, cubic between, shut down from "
                f"cut-out, on the hours scaled to {h:.2f} m/s, less {losses:g}% losses; "
                "placeholders until they are validated",
            )
        else:
            factor = Value.unavailable(
                "no hourly wind to run the curve on"
                if ws is None
                else "the generic curve's settings are not a curve"
            )
        passes = h >= entry
        return ClassReading(
            turbine_class=name,
            rated_kw=kw,
            hub_m=hub,
            height_basis=basis,
            hub_mean_ms=Value(
                value=round(h, 3),
                unit="m/s",
                tag=Tag.PROXY,
                sources=cells.sources,
                note=f"{label}: {v10[i]:.2f} m/s at 10 m and {v50[i]:.2f} m/s at 50 m "
                f"({release}), alpha {alpha[i]:.3f}, to the {name} class's {hub:g} m hub by "
                f"the power law, {basis} (a D screening transform, not a measured hub mean)",
            ),
            capacity_factor=factor,
            entry=EntryRule(
                threshold_ms=entry,
                passes=passes,
                note=(
                    f"{h:.2f} m/s at {hub:g} m reaches {entry:g} m/s: the {name} class enters "
                    "the sizing"
                    if passes
                    else f"{h:.2f} m/s at {hub:g} m is under {entry:g} m/s: no {name} class in "
                    "the sizing"
                )
                + (f" ({OPTIMISTIC})" if kind == "windiest" else ""),
            ),
        )

    def placement(i: int, kind: Literal["plot", "windiest"]) -> WindPlacement:
        return WindPlacement(
            placement=kind,
            label="default" if kind == "plot" else OPTIMISTIC,
            lon=round(float(lons[i]), 6),
            lat=round(float(lats[i]), 6),
            distance_m=round(float(dist[i]), 1),
            nearest_building_m=round(float(near_b[i]), 1) if np.isfinite(near_b[i]) else None,
            v10_ms=round(float(v10[i]), 3),
            v50_ms=round(float(v50[i]), 3),
            alpha=round(float(alpha[i]), 4),
            classes=[class_reading(i, kind, n, kw, pn) for n, kw, pn in CLASSES],
        )

    rank_hub = hubs_m[RANK_CLASS]
    ranked = hub_means(rank_hub) if math.isfinite(rank_hub) and rank_hub > 0 else v50
    out: list[WindPlacement] = []
    at: dict[str, int] = {}
    home = _cell_of(c, plot[0], plot[1])
    if home is None:
        warnings.append("the atlas has no valid 10 m and 50 m means at the power-house plot")
    else:
        out.append(placement(home, "plot"))
        at["plot"] = home
    # the optimistic case: the windiest cell in reach, clear of buildings; ties to the
    # nearer, then by the cell's position, so the file's order never decides
    ok = (dist <= search) & (near_b >= gap)
    if ok.any():
        idx = np.flatnonzero(ok)
        best = int(idx[np.lexsort((lats[idx], lons[idx], dist[idx], -ranked[idx]))[0]])
        if home is None or (best != home and ranked[best] > ranked[home]):
            out.append(placement(best, "windiest"))
            at["windiest"] = best
    series: dict[str, np.ndarray] = {}
    if ws is not None:
        # each class's hours at each placement, scaled so their mean is its hub mean there
        for kind, i in at.items():
            for _, _, pn in CLASSES:
                hub = hubs_m[pn]
                if math.isfinite(hub) and hub > 0:
                    series[f"wind_ms_{kind}_{hub:g}m"] = scale_hours(ws, float(hub_means(hub)[i]))
    one = len(out) == 1 and out[0].placement == "plot"
    heights = ", ".join(f"{n} at {hubs_m[pn]:g} m" for n, _, pn in CLASSES)
    note = (
        f"{release}'s 10 m and 50 m means carried to each class's hub ({heights}) by the power "
        "law, the hours from the solar typical year; "
        + (
            "no cell in reach is windier than the plot's, so the default is the only case"
            if one
            # With no valid cell at the plot there is no default
            else "no valid cell at the plot, so there is no default; "
            + (
                f"the optimistic case on the windiest cell nearby (ranked at {rank_hub:g} m), "
                "labelled so wherever it shows"
                if "windiest" in at
                else "and no optimistic case"
            )
            if "plot" not in at
            else "the default at the plot, and the optimistic case on the windiest cell nearby "
            f"(ranked at {rank_hub:g} m), labelled so wherever it shows"
        )
        + ". Wind never counts as firm power."
    )
    return (
        WindReading(
            atlas=release,
            rank_hub_m=rank_hub,
            placements=out,
            hours=hours,
            hours_height_m=hours_height,
            curve=f"{GENERIC}: cut-in {curve[0]:g}, rated {curve[1]:g}, cut-out {curve[2]:g} m/s, "
            f"shut down from cut-out, less {losses:g}% losses (D)",
            note=note,
        ),
        series,
        warnings,
    )
