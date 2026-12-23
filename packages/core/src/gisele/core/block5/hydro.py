"""Block 5's hydro screening, behind `block5.hydro_option`: is there a mapped stream with a fall
near the site. It reads Overture's water lines and the Copernicus DEM, and sizes nothing.

- **Streams.** Overture's water lines within `hydro_radius_km` of the outline, class river or
  stream, not marked intermittent. A river Overture draws as a polygon is counted and not read:
  a big river with little head is a low-head case, outside micro run-of-river.
- **The fall.** Each line's part within the radius sampled every `hydro_sample_m` on GLO-30,
  smoothed with a running median over `hydro_median_m`, and the largest drop over at most
  `hydro_path_m` along it, in the line's own direction (Overture's lines are drawn
  downstream). One line at a time, so two tributaries never make a head; never the reverse, so
  an uphill stretch never reads as head; a sample with no elevation breaks the line, never
  reads as zero.
- **No flow, no power.** A mapped line carries no discharge. The reaches with their flow are
  read on HydroRIVERS and RiverATLAS (`hydro_reaches`); without them no kW is estimated.
- **Missing is not "no stream"**. The flag is three-valued: true, a stream's unrounded fall reaches
  the threshold; false, either no mapped stream is in reach of a water read that worked (a supported
  empty search) or every stream in reach was read and none reaches it (assessed below the
  threshold); none, not evaluated, with its reason, when the water lines are missing, the DEM is
  missing or holds no elevation (every tile read failed), or a stream in reach could not be read and
  none passes. Only displayed numbers are rounded.
- **Near the threshold.** A largest fall within `hydro_near_threshold_m` of the threshold says
  "near the threshold, survey needed", a labelled placeholder (D) band, not a confidence
  interval: GLO-30's vertical error can exceed it.

GLO-30 is a surface model, so a stream under trees reads the canopy: the fall is a mapped head,
never a surveyed one.
"""

from __future__ import annotations

from typing import Any, Final, Literal

import numpy as np
import shapely
from pydantic import BaseModel

from gisele.core.geometry import WGS84, project, project_xy
from gisele.core.params import Param, param
from gisele.core.types import Artefact, FeatureSet, RasterWindow, Status, Tag, Value

DESIGN = "the power sources pass"
PLACEHOLDER = f"{DESIGN}: a placeholder (D) until it is validated"
STREAM_CLASSES = ("river", "stream")
# the most streams the reading lists, the largest falls first
LISTED = 12
# the reading's outcome: a stream at or above the threshold; every stream in reach read and none at
# it; no stream in reach of a water read that worked; or not evaluated, an input missing
Outcome = Literal["flagged", "below_threshold", "no_stream", "not_evaluated"]
FLAGGED: Final = "flagged"
BELOW: Final = "below_threshold"
NO_STREAM: Final = "no_stream"
NOT_EVALUATED: Final = "not_evaluated"

PARAMS: dict[str, Param] = {
    "hydro_option": param(
        True,
        None,
        "Hydro reading, provisional and on by default. On, the tool reads the mapped "
        "streams near the site and the largest drop along each, a screening flag with "
        "no flow and no power; a hydro plant is sized only on a scheme the user "
        "confirms. Off, nothing is read and the results are as before. Its sources and "
        "why it is on are in the methods record sources-on-by-default",
    ),
    "hydro_radius_km": param(5.0, "km", f"{PLACEHOLDER}: the streams within 5 km of the outline"),
    "hydro_path_m": param(
        1000.0,
        "m",
        f"{PLACEHOLDER}: the longest stretch of one stream a fall is measured over, 1 km",
    ),
    "hydro_median_m": param(
        90.0,
        "m",
        f"{PLACEHOLDER}: the running median along the stream that damps the surface model's "
        "noise, 90 m (three GLO-30 cells)",
    ),
    "hydro_sample_m": param(
        30.0, "m", f"{PLACEHOLDER}: the spacing of the elevation samples along a stream, 30 m"
    ),
    "hydro_min_head_m": param(
        10.0,
        "m",
        f"{PLACEHOLDER}: the fall a stream needs for the flag, 10 m, a screening threshold, "
        "not a turbine's eligibility",
    ),
    "hydro_near_threshold_m": param(
        2.5,
        "m",
        f"{PLACEHOLDER}: the band either side of the threshold within which the largest fall "
        "reads 'near the threshold, survey needed', 2.5 m, so 7.5 to 12.5 m at the 10 m "
        "threshold. "
        "A screening note, not a confidence interval: GLO-30's vertical error "
        "can exceed it",
    ),
}


class Stream(BaseModel):
    """One mapped stream near the site and its largest fall."""

    name: str | None
    stream_class: str
    distance_m: float  # from the outline, 0 inside it
    length_m: float  # within the radius
    fall_m: float | None  # None when no stretch has elevations at both ends; rounded to 0.1 m
    over_m: float | None  # the length of that stretch
    top: dict[str, float] | None  # lon, lat, elevation of the stretch's upper end
    bottom: dict[str, float] | None
    passes: bool  # the unrounded fall at least the threshold, never the rounded one
    tag: Tag = Tag.PROXY
    note: str


class HydroReading(BaseModel):
    """The hydro screening reading at the site (its first part)."""

    radius_km: float
    # flagged, below_threshold, no_stream (both supported falses) or not_evaluated
    status: Outcome
    reason: str | None  # why it is not evaluated; None otherwise
    flag: Value  # true, false, or None (unavailable) when not evaluated
    # the labelled D note: the largest fall read within hydro_near_threshold_m of the
    # threshold says "near the threshold, survey needed"
    near_threshold: Value
    streams: list[Stream]
    streams_read: int
    intermittent: int  # river or stream lines marked intermittent, not read
    polygons: int  # rivers Overture draws as polygons, not read
    flow: Value  # input required: no discharge on a mapped line
    power: Value  # not evaluated without a flow
    source: str
    note: str


def running_median(h: np.ndarray, k: int) -> np.ndarray:
    """A centred running median over `k` samples (odd), NaN where the window holds one; the
    ends use the samples there are."""
    n = len(h)
    if k <= 1 or n == 0:
        return h.astype(float).copy()
    half = k // 2
    out = np.full(n, np.nan)
    for i in range(n):
        w = h[max(0, i - half) : i + half + 1]
        if not np.isnan(w).any():
            out[i] = float(np.median(w))
    return out


def largest_fall(h: np.ndarray, s: np.ndarray, path_m: float) -> tuple[float, int, int] | None:
    """The largest drop h[i] - h[j] with j after i and s[j] - s[i] at most `path_m`, over
    stretches with an elevation at every sample (a NaN breaks the line). The drop is taken in
    the line's own direction only, so an uphill stretch never reads as head. None when no
    stretch has two samples."""
    best: tuple[float, int, int] | None = None
    n = len(h)
    finite = ~np.isnan(h)
    i = 0
    while i < n:
        if not finite[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and finite[j + 1]:
            j += 1
        # one unbroken run, i..j
        for a in range(i, j + 1):
            b_end = int(np.searchsorted(s, s[a] + path_m + 1e-9, side="right"))
            b_end = min(b_end, j + 1)
            if b_end <= a + 1:
                continue
            seg = h[a + 1 : b_end]
            k = int(np.argmin(seg))
            drop = float(h[a] - seg[k])
            if best is None or drop > best[0]:
                best = (drop, a, a + 1 + k)
        i = j + 1
    return best


def _profile(line: shapely.LineString, step_m: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points every `step_m` along a line in a metric CRS, with their distance along it."""
    length = float(line.length)
    s = np.arange(0.0, length + 1e-9, step_m)
    if s[-1] < length - 1e-6:
        s = np.append(s, length)
    pts = shapely.line_interpolate_point(line, s)
    return s, shapely.get_x(pts), shapely.get_y(pts)


def _drawn_way(part: shapely.LineString, line: Any) -> shapely.LineString:
    """A clipped piece of `line` in the line's own direction: clipping is not promised to keep
    it, and the fall is read downstream only."""
    a = float(shapely.line_locate_point(line, shapely.Point(part.coords[0])))
    b = float(shapely.line_locate_point(line, shapely.Point(part.coords[-1])))
    return part if a <= b else shapely.reverse(part)


def shown_fall(raw: float | None, min_head: float) -> str:
    """A fall as the notes print it, to 0.1 m, saying so when the rounding alone would make
    it reach the threshold (9.96 m prints 10.0 m and stays below 10 m)."""
    if raw is None:
        return "none"
    shown = round(raw, 1)
    if shown >= min_head > raw:
        return f"{shown:.1f} m (just under {min_head:g} m before rounding)"
    return f"{shown:.1f} m"


def dem_missing(dem: Artefact[RasterWindow] | None) -> str | None:
    """Why the DEM gives no elevation, or None when its window holds one. A fetch whose every
    tile read failed comes back as an all-NaN window, which is missing, never flat."""
    if dem is None:
        return "no DEM was read"
    if not dem.available:
        return f"the DEM is unavailable ({dem.note or dem.status.value})"
    z = np.asarray(dem.payload.data, dtype=float)
    held = np.isfinite(z)
    nodata = dem.payload.nodata
    if nodata is not None and not np.isnan(nodata):
        held &= z != nodata
    if not held.any():
        return "the DEM window holds no elevation (no GLO-30 tile was read over it)"
    return None


def read_hydro(
    water: FeatureSet | None,
    dem: Artefact[RasterWindow] | None,
    outline: shapely.Geometry,
    crs: str,
    p: dict[str, Param],
) -> tuple[HydroReading, list[str]]:
    """The hydro screening reading: the mapped streams within the radius of the outline (in
    the metric `crs`) and the largest fall along each, on the DEM."""
    warnings: list[str] = []
    radius_m = float(p["hydro_radius_km"].value) * 1000.0
    path_m = float(p["hydro_path_m"].value)
    step_m = float(p["hydro_sample_m"].value)
    k = max(1, round(float(p["hydro_median_m"].value) / step_m))
    k = k if k % 2 == 1 else k + 1
    min_head = float(p["hydro_min_head_m"].value)
    band = float(p["hydro_near_threshold_m"].value)
    outline_m = project(outline, WGS84, crs)
    disk = outline_m.buffer(radius_m)
    # an all-NaN window (every tile read failed) is as missing as no DEM at all
    no_dem = dem_missing(dem)
    win = dem.payload if dem is not None and no_dem is None else None
    # each stream in reach with its unrounded fall, None when it has none
    rows: list[tuple[Stream, float | None]] = []
    intermittent = polygons = 0
    n = len(water) if water is not None else 0
    cols = water.columns if water is not None else {}

    def col(name: str, i: int) -> Any:
        c = cols.get(name)
        return None if c is None else c[i]

    for i in range(n):
        assert water is not None
        g = water.geometry[i]
        if g is None:
            continue
        cls = str(col("class", i) or "")
        if g.geom_type in ("Polygon", "MultiPolygon"):
            if cls in STREAM_CLASSES or str(col("subtype", i) or "") == "river":
                polygons += int(project(g, WGS84, crs).intersects(disk))
            continue
        if cls not in STREAM_CLASSES:
            continue
        gm = project(g, WGS84, crs)
        if not gm.intersects(disk):
            continue
        if bool(col("is_intermittent", i) or False):
            intermittent += 1
            continue
        # the fall is read on the line's part within the radius only, so a long river's
        # fall is never taken far from the site
        inside = gm.intersection(disk)
        pieces = shapely.get_parts(inside)
        parts = [_drawn_way(q, gm) for q in pieces if q.geom_type == "LineString"]
        best: tuple[float, float, tuple[float, float, float], tuple[float, float, float]] | None
        best = None
        for part in parts:
            if part.geom_type != "LineString" or part.length <= 0:
                continue
            s, x, y = _profile(part, step_m)
            if win is None:
                continue
            lon, lat = project_xy(x, y, crs, win.crs) if win.crs != crs else (x, y)
            h = np.asarray(win.sample(np.asarray(lon), np.asarray(lat)), dtype=float)
            h = running_median(h, k)
            found = largest_fall(h, s, path_m)
            if found is None:
                continue
            drop, a, b = found
            if best is None or drop > best[0]:
                la, pa = project_xy(np.array([x[a], x[b]]), np.array([y[a], y[b]]), crs, WGS84)
                best = (
                    drop,
                    float(s[b] - s[a]),
                    (float(la[0]), float(pa[0]), float(h[a])),
                    (float(la[1]), float(pa[1]), float(h[b])),
                )
        name = col("name", i)
        # the threshold is tested on the unrounded fall; only the stored, shown one is rounded (9.96
        # m is below 10 m, never 10.0)
        raw = None if best is None else max(best[0], 0.0)
        fall = None if raw is None else round(raw, 1)
        stream = Stream(
            name=str(name) if name else None,
            stream_class=cls,
            distance_m=round(float(gm.distance(outline_m)), 1),
            length_m=round(float(inside.length), 1),
            fall_m=fall,
            over_m=None if best is None else round(best[1], 1),
            top=None
            if best is None
            else {
                "lon": round(best[2][0], 6),
                "lat": round(best[2][1], 6),
                "z_m": round(best[2][2], 1),
            },
            bottom=None
            if best is None
            else {
                "lon": round(best[3][0], 6),
                "lat": round(best[3][1], 6),
                "z_m": round(best[3][2], 1),
            },
            passes=bool(raw is not None and raw >= min_head),
            note="a mapped head on a surface model, never a surveyed one"
            if fall is not None
            else "no stretch of it has an elevation at both ends: no fall is read",
        )
        rows.append((stream, raw))
    falls = [raw for _, raw in rows if raw is not None]
    unread = len(rows) - len(falls)
    largest = max(falls, default=None)
    streams = sorted(
        (s for s, _ in rows),
        key=lambda r: (-(r.fall_m if r.fall_m is not None else -1.0), r.distance_m),
    )
    passing = [r for r in streams if r.passes]
    top = passing[0] if passing else None
    radius = f"{radius_m / 1000:g} km"
    # missing is not "no stream": a supported false needs the water lines, and, with a
    # stream in reach, a fall read on every one of them
    status: Outcome
    reason: str | None = None
    if water is None:
        status = NOT_EVALUATED
        reason = (
            "the Overture water lines were not read, so a stream in reach cannot be told from none"
        )
    elif not rows:
        status = NO_STREAM
    elif passing:
        status = FLAGGED
    elif no_dem is not None:
        status = NOT_EVALUATED
        reason = f"{no_dem}, so no fall is read on the {len(rows)} stream(s) in reach"
    elif unread:
        status = NOT_EVALUATED
        reason = (
            f"{unread} of the {len(rows)} stream(s) in reach have no elevation along them, "
            f"so a fall of {min_head:g} m cannot be ruled out"
        )
    else:
        status = BELOW
    if status == NOT_EVALUATED:
        warnings.append(f"the hydro reading is not evaluated: {reason}")
        flag = Value(status=Status.UNAVAILABLE, note=f"not evaluated: {reason}")
    else:
        if no_dem is not None:  # an empty search, which needs no elevation
            warnings.append(f"the hydro reading has no DEM elevation ({no_dem})")
        if top is not None and top.fall_m is not None:
            said = (
                f"{len(passing)} mapped stream(s) within {radius} fall at least {min_head:g} m "
                f"over {path_m:g} m, the largest {top.fall_m:g} m"
            )
        elif status == NO_STREAM:
            said = (
                f"no mapped river or stream line within {radius} of the outline that is not "
                "marked intermittent (the water lines were read)"
            )
        else:
            said = (
                f"the {len(rows)} mapped stream(s) within {radius} were read and none falls "
                f"{min_head:g} m over {path_m:g} m, the largest {shown_fall(largest, min_head)}"
            )
        flag = Value(
            value=status == FLAGGED,
            unit=None,
            tag=Tag.PROXY,
            note=f"{said}: a screening flag, with no flow",
        )
    near = largest is not None and abs(largest - min_head) <= band
    near_threshold = Value(
        value=near,
        unit=None,
        tag=Tag.DEFAULT,
        note=(
            "near the threshold, survey needed: the largest fall read, "
            f"{shown_fall(largest, min_head)}, is within {band:g} m of the {min_head:g} m "
            f"threshold. The {band:g} m band is a placeholder (D), a screening note, not a "
            "confidence interval: GLO-30's vertical error can exceed it"
        )
        if near
        else None,
    )
    reading = HydroReading(
        radius_km=radius_m / 1000.0,
        status=status,
        reason=reason,
        flag=flag,
        near_threshold=near_threshold,
        streams=streams[:LISTED],
        streams_read=len(streams),
        intermittent=intermittent,
        polygons=polygons,
        flow=Value.unavailable(
            "input required: a mapped stream carries no discharge; the reaches' flow comes "
            "with HydroRIVERS and RiverATLAS's minimum-month discharge, never "
            "the annual mean in its place"
        ),
        power=Value.unavailable("not evaluated: no flow, so no kW is estimated"),
        source=(
            "Overture Maps water lines (class river or stream, not marked intermittent) and "
            "Copernicus GLO-30"
        ),
        note=(
            f"each stream sampled every {step_m:g} m on GLO-30 with a {k * step_m:g} m running "
            f"median, its largest fall over at most {path_m:g} m in its drawn direction, one "
            "line at a time; a surface model reads the canopy, so the fall is a mapped head, "
            "not a surveyed one"
        ),
    )
    return reading, warnings
