"""Block 10 on the API side: the layers measured for a run, and the register.

Like the report and the field plan, the register is assembled on request from the run's
stored outputs and the data layer, never a step of the run: it depends on thresholds the
user edits in place, and it costs a second or two (the flood and cyclone mirrors are read
once per process). `gisele.core.block10` turns the measures into levels; this module only
measures.
"""

from __future__ import annotations

import calendar
import csv
import io
import itertools
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core import minigrids as cm
from gisele.core.block10 import register as rg
from gisele.core.types import AOI, Artefact, FeatureSet, Status
from gisele.data import adapters
from gisele.data import minigrids as dm
from gisele.data import risks as dr
from gisele.data.adapters import DataContext

log = logging.getLogger(__name__)

Reader = Callable[[str], dict[str, Any] | None]
Layer = Callable[[str, str], dict[str, Any] | None]

WORSHIP = (
    "church", "mosque", "temple", "religious", "worship", "cathedral", "chapel",
    "shrine", "cemetery", "graveyard", "monument", "memorial", "historic", "heritage",
    "landmark", "museum", "ruins", "archaeolog",
)  # fmt: skip


def _num(o: Any, *path: str) -> float | None:
    cur = o
    for k in path:
        if not isinstance(cur, Mapping):
            return None
        cur = cur.get(k)
    if isinstance(cur, Mapping):
        cur = cur.get("value")
    return float(cur) if isinstance(cur, int | float) and not isinstance(cur, bool) else None


def _aoi(geom: BaseGeometry, iso3: str) -> AOI:
    return AOI(
        geometry=shapely.geometry.mapping(geom), buffer_m=0, crs="EPSG:4326", iso3=iso3, hash="b10"
    )


def _k(lat: float) -> tuple[float, float]:
    return 111_320.0 * math.cos(math.radians(lat)), 110_574.0


def metric(geom: BaseGeometry, lat: float) -> BaseGeometry:
    kx, ky = _k(lat)
    return shapely.affinity.scale(geom, xfact=kx, yfact=ky, origin=(0, 0))


def _lines(layer: Mapping[str, Any] | None) -> list[Any]:
    out: list[Any] = []
    for f in (layer or {}).get("features") or []:
        g = f.get("geometry") or {}
        if g.get("type") in ("LineString", "MultiLineString"):
            geom = shapely.geometry.shape(g)
            parts: Any = geom
            out += list(parts.geoms) if geom.geom_type == "MultiLineString" else [geom]
    return out


def densify(
    lines: Sequence[shapely.LineString], lat: float, step_m: float = 10.0
) -> tuple[np.ndarray, np.ndarray, float]:
    """Points every `step_m` along the lines, and the total length in metres."""
    kx, ky = _k(lat)
    xs, ys, total = [], [], 0.0
    for ln in lines:
        c = np.asarray(ln.coords)
        for (x0, y0), (x1, y1) in itertools.pairwise(c):
            seg = math.hypot((x1 - x0) * kx, (y1 - y0) * ky)
            if seg <= 0:
                continue
            total += seg
            n = max(int(seg // step_m), 1)
            t = (np.arange(n) + 0.5) / n
            xs.append(x0 + t * (x1 - x0))
            ys.append(y0 + t * (y1 - y0))
    if not xs:
        return np.empty(0), np.empty(0), 0.0
    return np.concatenate(xs), np.concatenate(ys), total


def sample(
    data: np.ndarray, tr: Sequence[float], xs: np.ndarray, ys: np.ndarray, pad: int = 0
) -> np.ndarray:
    """Values at points (the max over a (2 pad + 1) square around each cell)."""
    a, _, c, _, e, f = tr[:6]
    cols = np.floor((xs - c) / a).astype(int)
    rows = np.floor((ys - f) / e).astype(int)
    h, w = data.shape
    out = np.zeros(len(xs), dtype=float)
    for dr_ in range(-pad, pad + 1):
        for dc in range(-pad, pad + 1):
            r = np.clip(rows + dr_, 0, h - 1)
            cc = np.clip(cols + dc, 0, w - 1)
            out = np.maximum(out, data[r, cc].astype(float))
    return out


def any_class(
    data: np.ndarray,
    tr: Sequence[float],
    xs: np.ndarray,
    ys: np.ndarray,
    classes: Sequence[int],
    pad: int = 1,
) -> np.ndarray:
    a, _, c, _, e, f = tr[:6]
    cols = np.floor((xs - c) / a).astype(int)
    rows = np.floor((ys - f) / e).astype(int)
    h, w = data.shape
    hit = np.zeros(len(xs), dtype=bool)
    for dr_ in range(-pad, pad + 1):
        for dc in range(-pad, pad + 1):
            r = np.clip(rows + dr_, 0, h - 1)
            cc = np.clip(cols + dc, 0, w - 1)
            hit |= np.isin(data[r, cc], classes)
    return hit


def country_row(iso3: str) -> dict[str, str]:
    from importlib.resources import files

    text = files("gisele.data").joinpath("tables/risk_country_v0.csv").read_text()
    for r in csv.DictReader(io.StringIO(text)):
        if r["iso3"] == iso3:
            return dict(r)
    return {}


def window_start(latest: date, months: int) -> date:
    """The day `months` whole months before `latest`, keeping its day of the month (the month's last
    day where the month is shorter): the conflict window's first day."""
    total = latest.year * 12 + (latest.month - 1) - int(months)
    year, month = divmod(total, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(latest.day, last))


# UCDP's location precision (where_prec) in bands: 1 the exact place, 2 within 25 km of a known
# point, 3 only the district (second-order division), 4 only the province (first- order), 5 to 7
# coarser (a part of the country, the country, at sea); 0 where not recorded
PRECISION_BANDS = {1: "point", 2: "point", 3: "district", 4: "province"}


def precision_band(where_prec: int) -> str:
    if int(where_prec) <= 0:
        return "unrecorded"
    return PRECISION_BANDS.get(int(where_prec), "coarser")


def conflict_counts(q: Mapping[str, Any], months: int) -> dict[str, Any]:
    """UCDP events in the window of `months` whole months ending at the release's latest event
    (`window_start`, both days in): by radius (10, 25 and 50 km), by radius and location precision
    band, and the deaths within 50 km."""
    latest = date.fromisoformat(str(q["latest"])[:10])
    start = window_start(latest, months)
    dates = np.array([str(x)[:10] for x in q["date"]], dtype=object)
    inwin = (dates >= start.isoformat()) & (dates <= latest.isoformat())
    km = np.asarray(q["km"], dtype=float)
    prec = np.asarray(q.get("where_prec", np.zeros(len(km), dtype=int)), dtype=int)
    bands = np.array([precision_band(x) for x in prec], dtype=object)
    events: dict[int, int] = {}
    by_precision: dict[int, dict[str, int]] = {}
    for r in (10, 25, 50):
        hit = (km <= r) & inwin
        events[r] = int(hit.sum())
        by_precision[r] = {b: int((hit & (bands == b)).sum()) for b in sorted(set(bands[hit]))}
    return {
        "events": events,
        "by_precision": by_precision,
        "deaths": int(np.asarray(q["deaths"])[inwin & (km <= 50)].sum()),
        "window": (start.isoformat(), latest.isoformat()),
    }


def track_kind(track: Any) -> str | None:
    """IBTrACS's TRACK_TYPE as the cyclone count reads it: "main", "provisional" (v04r01 writes
    US-PROVISIONAL, older files PROVISIONAL) or None for a spur (spur-other, spur-split,
    spur-merge), which is not counted."""
    t = str(track or "").strip().lower()
    if "spur" in t:
        return None
    if t == "main":
        return "main"
    return "provisional" if "provisional" in t else None


def cyclone_counts(
    q: Mapping[str, Any], since: float, hurricane_kt: float, storm_kt: float
) -> dict[str, Any]:
    """Storms since `since` within the radius, each at its peak wind there on the 10-minute basis
    (`gisele.data.risks.ten_minute_wind`): at hurricane force, at tropical-storm force, the
    strongest, their names; the USA agencies' 1-minute peak beside it and the storms with no
    10-minute wind, which are not counted."""
    best: dict[str, tuple[float, str, int]] = {}
    best_1min: dict[str, float] = {}
    included: set[str] = set()
    provisional: set[str] = set()
    tracks = q.get("track_type", ["main"] * len(q["sid"]))
    wind_1min = q.get("wind_1min_kt")
    if wind_1min is None:
        wind_1min = np.full(len(q["sid"]), np.nan)
    for sid, season, name, wind, w1, track in zip(
        q["sid"], q["season"], q["name"], q["wind_kt"], wind_1min, tracks, strict=True
    ):
        kind = track_kind(track)
        if season < since or kind is None:
            continue
        included.add(str(sid))
        if kind == "provisional":
            provisional.add(str(sid))
        if np.isfinite(w1) and (str(sid) not in best_1min or w1 > best_1min[str(sid)]):
            best_1min[str(sid)] = float(w1)
        if q.get("basis") != dr.BASIS_10MIN or not np.isfinite(wind):
            continue
        if str(sid) not in best or wind > best[str(sid)][0]:
            best[str(sid)] = (float(wind), str(name), int(season))
    storms_h = storms_t = 0
    names: list[str] = []
    for w, name, season in best.values():
        if w >= hurricane_kt:
            storms_h += 1
            names.append(f"{name.title()} {season}")
        elif w >= storm_kt:
            storms_t += 1
    names.sort(key=lambda s: s[-4:], reverse=True)
    return {
        "hurricane": storms_h,
        "tropical": storms_t,
        "max_kt": max((w for w, _, _ in best.values()), default=None),
        "names": names,
        "basis": str(q.get("basis") or dr.BASIS_MIXED),
        "max_1min_kt": max(best_1min.values(), default=None),
        "only_1min": sum(1 for sid, w in best_1min.items() if sid not in best and w >= storm_kt),
        "incomplete": len(included - best.keys()),
        "provisional": len(provisional),
    }


def minigrid_fields(ctx: DataContext, iso3: str, aoi: AOI, near_km: float) -> dict[str, Any]:
    """The register's mini-grid inputs, assembled on request. The row is the overlap review and the
    distance context only, so the system it names is the one whose service area overlaps the site,
    else the one whose mapped point lies inside it, else the nearest listed; a list that exists and
    cannot be read says so on the row rather than reading as no list."""
    try:
        mini = dm.fetch(ctx, iso3)
        failed = None
    except Exception as err:  # the row reports it, and the register still answers
        log.warning("mini-grid list for %s could not be read: %s", iso3, err)
        mini = Artefact(
            payload=FeatureSet.empty(),
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"the {iso3} list could not be read",
        )
        failed = mini.note
    nearby = cm.near(aoi, mini, near_km)
    candidates = [n for n in (nearby.nearest_existing, nearby.nearest_planned) if n is not None]
    closest = min(candidates, key=lambda n: (n.edge_km, n.id)) if candidates else None
    if nearby._inside is not None:
        closest = nearby._inside
    if nearby.overlap and nearby._overlapping is not None:
        closest = nearby._overlapping
    coverage = (
        "failed"
        if failed
        else ("areas" if nearby._has_areas else "points")
        if mini.available
        else None
    )
    return {
        "minigrid_km": closest.edge_km if closest else None,
        "minigrid_name": closest.name if closest else None,
        "minigrid_operator": closest.operator if closest else None,
        "minigrid_status": closest.status if closest else None,
        "minigrid_overlap": nearby.overlap,
        "minigrid_inside": nearby._inside is not None,
        "minigrid_coverage": coverage,
        "minigrid_sources": mini.sources,
        "minigrid_source_note": f"{closest.source}, {closest.source_date}" if closest else None,
        "minigrid_note": failed or nearby.note or "no existing or planned mini-grid in the list",
    }


# GDAL's words for a file the server does not have
NO_SUCH_FILE = "HTTP response code: 404"


def worldcover_gaps(
    ctx: DataContext, bounds: tuple[float, float, float, float], iso3: str, art: Artefact[Any]
) -> tuple[list[str], list[str]]:
    """The WorldCover tiles over `bounds` that `art` holds no pixels of, as (unread, sea).

    The adapter skips a tile it cannot read, whatever the reason ("ocean tiles do not exist"). ESA
    publishes no tile where there is no land and its bucket answers 404 for one, so a tile ESA
    answers 404 for is open sea. Any other failure, or a failure on a tile the country's mirror
    lists (the mirror holds only tiles ESA publishes), leaves the tile unread."""
    from gisele.data import raster
    from gisele.data.sources import WORLDCOVER_URL

    wc = adapters.WORLDCOVER
    xmin, ymin, xmax, ymax = bounds
    tiles = sorted({wc.tile_name(lon, lat) for lon in (xmin, xmax) for lat in (ymin, ymax)})
    read = {u for p in art.provenance for u in (p.uri or "").split(";") if u}
    unread: list[str] = []
    sea: list[str] = []
    for tile, url in wc._urls(ctx, tiles, iso3).items():
        if url in read:
            continue
        if url != WORLDCOVER_URL.format(tile=tile):
            unread.append(tile)
            continue
        try:
            with raster.open_raster(url):
                pass
        except Exception as e:
            (sea if NO_SUCH_FILE in str(e) else unread).append(tile)
        else:
            unread.append(tile)  # the tile is there: the window could not be read
    return unread, sea


def editions(ctx: DataContext, iso3: str) -> list[list[Any]]:
    """The editions the register reads for a country, for its cache key: each
    hazard mirror's version and checksum, and WorldCover's mirror, or None where there is
    none, so a mirror published or replaced builds the register again."""
    cat = dr.risks_catalogue(ctx.public)
    out: list[list[Any]] = []
    for dataset in dr.DATASETS:
        e = cat.current(dataset, iso3)
        out.append([dataset, e.version, e.checksum] if e else [dataset, None])
    wid = adapters.WORLDCOVER.id
    w = ctx.entry(wid, iso3)
    out.append([wid, w.version, w.checksum] if w else [wid, None])
    return out


def measure(
    ctx: DataContext,
    aoi: AOI,
    read: Reader,
    layer: Layer,
    lens: str,
    assumptions: Mapping[str, Any] | None = None,
    closed: Sequence[str] = (),
) -> tuple[rg.RiskInputs, dict[str, Any]]:
    """The register's inputs for a run, and the map layers it draws."""
    iso3 = str(aoi.iso3 or "")
    site = aoi.shape()
    lat0 = float(site.centroid.y)
    lon0 = float(site.centroid.x)

    def br(step: str) -> dict[str, Any] | None:
        return read(f"{step}@{lens}") or read(step)

    b1 = read("block1") or {}
    b5 = read("block5") or {}
    b6 = br("block6") or {}
    b8 = br("block8") or {}
    b9 = br("block9") or {}
    chosen = b5.get("chosen") or {}
    plot = (
        shapely.Point(float(chosen["lon"]), float(chosen["lat"]))
        if chosen.get("lon") is not None
        else site.centroid
    )
    net = _lines(layer(f"block7@{lens}", "backbone") or layer("block7", "backbone"))
    # block 2 always stores its roads layer, empty where none is mapped: None is a layer that
    # could not be read
    roads_layer = layer("block2", "roads")
    roads = _lines(roads_layer)
    nx, ny, net_m = densify(net, lat0)
    rx, ry, _ = densify(roads, lat0)
    layers: dict[str, Any] = {}

    # WorldCover along the network, at the plot, and wetland cells near the plot
    pad_deg = 0.02
    xmin, ymin, xmax, ymax = site.bounds
    bounds = (min(xmin, plot.x) - pad_deg, min(ymin, plot.y) - pad_deg,
              max(xmax, plot.x) + pad_deg, max(ymax, plot.y) + pad_deg)  # fmt: skip
    wc = adapters.WORLDCOVER.fetch_bounds(ctx, bounds, iso3)
    wcs = [f"{p.dataset_id}@{p.version}" for p in wc.provenance]
    wc_unread, wc_sea = worldcover_gaps(ctx, bounds, iso3, wc)
    tree_m = wet_m = 0.0
    plot_class = None
    near_wet = None
    tree_segments: list[list[float]] = []
    if wc.payload is not None and wc.provenance:
        data, tr = wc.payload.data, wc.payload.transform
        if len(nx):
            step = net_m / len(nx)
            tree = any_class(data, tr, nx, ny, (10,), pad=1)
            wet = any_class(data, tr, nx, ny, (90, 95), pad=0)
            tree_m, wet_m = float(tree.sum() * step), float(wet.sum() * step)
            tree_segments = [[float(x), float(y)] for x, y in zip(nx[tree], ny[tree], strict=True)]
        plot_class = int(sample(data, tr, np.array([plot.x]), np.array([plot.y]))[0])
        wr, wcol = np.nonzero(np.isin(data, (90, 95)))
        if len(wr):
            a, _, c, _, e, f = tr[:6]
            kx, ky = _k(lat0)
            dx = (c + (wcol + 0.5) * a - plot.x) * kx
            dy = (f + (wr + 0.5) * e - plot.y) * ky
            near_wet = float(np.sqrt(dx * dx + dy * dy).min())
    layers["tree_points"] = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": p}, "properties": {}}
            for p in tree_segments[:: max(len(tree_segments) // 2000, 1)]
        ],
    }

    # the JRC 100-year flood
    fl = dr.flood_window(ctx, iso3, bounds)
    flood_ok = fl.payload is not None
    plot_depth = net_share = road_share = None
    flood_cells: list[dict[str, Any]] = []
    if fl.payload is not None:
        d, tr = fl.payload["depth_m"], fl.payload["transform"]
        plot_depth = float(sample(d, tr, np.array([plot.x]), np.array([plot.y]))[0])
        net_share = float((sample(d, tr, nx, ny) > 0).mean()) if len(nx) else 0.0
        road_share = float((sample(d, tr, rx, ry) > 0).mean()) if len(rx) else None
        a, _, c, _, e, f = tr[:6]
        for r, col in zip(*np.nonzero(d > 0), strict=True):
            x0, y0 = c + col * a, f + r * e
            flood_cells.append(
                {
                    "type": "Feature",
                    "geometry": shapely.geometry.mapping(shapely.box(x0, y0 + e, x0 + a, y0)),
                    "properties": {"depth_m": round(float(d[r, col]), 2)},
                }
            )
    layers["flood"] = {"type": "FeatureCollection", "features": flood_cells[:5000]}

    # IBTrACS within the radius
    p = rg.PARAMS
    edits = dict(assumptions or {})

    def pv(name: str) -> float:
        raw: Any = edits.get(f"block10.{name}", p[name].value)
        if isinstance(raw, Mapping):
            raw = raw.get("value")
        return float(raw)

    minigrid = minigrid_fields(ctx, iso3, aoi, pv("minigrid_near_km"))

    cy = dr.cyclone_points(ctx, iso3, lon0, lat0, pv("cyclone_radius_km"))
    storms = (
        cyclone_counts(
            cy.payload, pv("cyclone_since"), pv("cyclone_hurricane_kt"), pv("cyclone_storm_kt")
        )
        if cy.payload is not None
        else {}
    )

    # UCDP within 50 km over the window ending at the release's latest event
    co = dr.conflict_events(ctx, iso3, lon0, lat0, 50.0)
    conflict = (
        conflict_counts(co.payload, int(pv("conflict_window_months")))
        if co.payload is not None
        else {}
    )

    # protected areas and heritage from Overture (OSM)
    pad5 = 5.0 / 111.0
    lu = adapters.LAND_USE.fetch(
        ctx, _aoi(shapely.box(xmin - pad5, ymin - pad5, xmax + pad5, ymax + pad5), iso3)
    )
    site_m = metric(site, lat0)
    plot_m = metric(plot, lat0)
    net_geom = shapely.MultiLineString(net) if net else None
    net_mm = metric(net_geom, lat0) if net_geom is not None else None
    protected = []
    protected_feats = []
    fs = lu.payload
    if fs is not None and len(fs):
        sub = fs.column("subtype") if "subtype" in fs.columns else np.array([], dtype=object)
        cls = fs.column("class") if "class" in fs.columns else np.array([], dtype=object)
        nm = fs.column("name") if "name" in fs.columns else np.array([None] * len(fs), dtype=object)
        for i, g in enumerate(fs.geometry):
            if g is None:
                continue
            if sub[i] == "protected":
                gm = metric(g, lat0)
                protected.append(
                    {
                        "name": nm[i],
                        "distance_km": round(float(gm.distance(site_m)) / 1000.0, 3),
                        "plot_inside": bool(gm.contains(plot_m)),
                        "network_inside": bool(net_mm is not None and gm.intersects(net_mm)),
                        "class": cls[i],
                    }
                )
                protected_feats.append(
                    {
                        "type": "Feature",
                        "geometry": shapely.geometry.mapping(g),
                        "properties": {"name": nm[i], "class": cls[i]},
                    }
                )
    layers["protected"] = {"type": "FeatureCollection", "features": protected_feats}
    heritage = []
    heritage_feats = []
    near = pv("heritage_near_m")
    hpad = (near + 100.0) / 111_000.0
    hb = shapely.box(
        min(xmin, plot.x) - hpad,
        min(ymin, plot.y) - hpad,
        max(xmax, plot.x) + hpad,
        max(ymax, plot.y) + hpad,
    )
    places = adapters.PLACES.fetch(ctx, _aoi(hb, iso3)).payload
    targets = [plot_m] + ([net_mm] if net_mm is not None else [])

    def dist_m(g: BaseGeometry) -> float:
        gm = metric(g, lat0)
        return float(min(gm.distance(t) for t in targets))

    if places is not None and len(places):
        cats = (
            places.column("category")
            if "category" in places.columns
            else np.array([""] * len(places))
        )
        names_p = (
            places.column("name") if "name" in places.columns else np.array([None] * len(places))
        )
        for i, g in enumerate(places.geometry):
            cat = str(cats[i] or "").lower()
            if g is None or not any(w in cat for w in WORSHIP):
                continue
            heritage.append({"name": names_p[i], "kind": cat, "distance_m": round(dist_m(g), 1)})
            heritage_feats.append(
                {
                    "type": "Feature",
                    "geometry": shapely.geometry.mapping(g),
                    "properties": {"name": names_p[i], "kind": cat},
                }
            )
    if fs is not None and len(fs):
        cls = fs.column("class") if "class" in fs.columns else np.array([], dtype=object)
        for i, g in enumerate(fs.geometry):
            if g is None or str(cls[i]) not in ("cemetery", "religious", "grave_yard"):
                continue
            if not g.intersects(hb):
                continue
            heritage.append({"name": None, "kind": str(cls[i]), "distance_m": round(dist_m(g), 1)})
    layers["heritage"] = {"type": "FeatureCollection", "features": heritage_feats}

    # grid, operating model, payment, cap, fuel, currency
    ind = {
        r.get("key"): r.get("value") for r in (b1.get("indicators") or []) if isinstance(r, Mapping)
    }
    # the run's one grid distance, from the outline's nearest edge
    grid_km = _num(ind.get("grid.mapped.edge_km"))
    grid_val = ind.get("grid.mapped.edge_km")
    grid_sources = (
        [str(x) for x in grid_val.get("sources") or []] if isinstance(grid_val, Mapping) else []
    )
    models = b9.get("operating_models") or []
    lead = models[0] if models else {}
    capex = b8.get("capex_lines") or []
    total = sum(float(_num(ln, "amount_usd") or 0) for ln in capex)
    imported = sum(
        float(_num(ln, "amount_usd") or 0) for ln in capex if ln.get("bought") == "imported"
    )
    pole_mount = sum(
        float(_num(ln, "amount_usd") or 0)
        for ln in capex
        if ln.get("line") in ("pole_wood_9m", "pole_hardware", "pv_mounting", "stay")
    )
    reg = country_row(iso3)

    def src(art: Any) -> list[str]:
        return [f"{q.dataset_id}@{q.version}" for q in art.provenance]

    inp = rg.RiskInputs(
        site_id=str(aoi.hash),
        country=iso3,
        protected=protected,
        protected_sources=src(lu),
        plot_class=plot_class,
        network_m=net_m,
        network_tree_m=tree_m,
        network_wetland_m=wet_m,
        wetland_near_m=near_wet,
        worldcover_sources=wcs,
        worldcover_unread=wc_unread,
        worldcover_sea=wc_sea,
        flood_available=flood_ok,
        plot_flood_m=plot_depth,
        network_flood_share=net_share,
        road_flood_share=road_share,
        roads_read=roads_layer is not None,
        flood_sources=src(fl),
        cyclone_available=cy.payload is not None,
        storms_hurricane=int(storms.get("hurricane", 0)),
        storms_tropical=int(storms.get("tropical", 0)),
        cyclone_max_kt=storms.get("max_kt"),
        cyclone_names=storms.get("names", []),
        cyclone_basis=storms.get("basis"),
        cyclone_max_1min_kt=storms.get("max_1min_kt"),
        cyclone_only_1min=int(storms.get("only_1min", 0)),
        cyclone_incomplete=int(storms.get("incomplete", 0)),
        cyclone_provisional=int(storms.get("provisional", 0)),
        cyclone_sources=src(cy),
        conflict_available=co.payload is not None,
        events=conflict.get("events", {}),
        events_by_precision=conflict.get("by_precision", {}),
        deaths_50km=int(conflict.get("deaths", 0)),
        conflict_window=conflict.get("window"),
        conflict_sources=src(co),
        security_class=reg.get("security_class"),
        plot_slope_pct=_num(chosen, "components", "slope_pct"),
        plot_road_m=_num(chosen, "access_road_m"),
        plot_access_note=chosen.get("access_note"),
        plot_landcover=chosen.get("landcover"),
        heritage=heritage,
        heritage_sources=src(lu),
        **minigrid,
        grid_km=grid_km,
        grid_sources=grid_sources,
        operating_model=str(lead.get("model") or "") or None,
        payment_rate=_num(lead, "payment_rate"),
        cap_breach=bool((b9.get("cap") or {}).get("breach")) if b9 else None,
        diesel_share=_num(b6, "shares", "diesel"),
        imported_share=imported / total if total > 0 else None,
        regulation=reg.get("minigrid_regulation"),
        regulation_source=reg.get("regulation_source"),
        eia={
            "framework": reg.get("eia_framework"),
            "categories": reg.get("eia_categories"),
            "source": reg.get("eia_source"),
        },
        pole_mount_usd=pole_mount,
        assumptions=assumptions,
        closed=tuple(closed),
    )
    return inp, layers


def register(
    ctx: DataContext,
    aoi: AOI,
    read: Reader,
    layer: Layer,
    lens: str,
    assumptions: Mapping[str, Any] | None = None,
    closed: Sequence[str] = (),
) -> dict[str, Any]:
    inp, layers = measure(ctx, aoi, read, layer, lens, assumptions, closed)
    reg = rg.build_register(inp)
    body = reg.model_dump(mode="json")
    body["layers"] = layers
    # the sources that failed while the register was built: a register that names one is
    # not kept, so the next request reads them again
    body["sources_unread"] = [f"WorldCover tile {t}" for t in inp.worldcover_unread] + (
        ["the hazard catalogue's index"]
        if isinstance(dr.risks_catalogue(ctx.public), dr.UnreadCatalogue)
        else []
    )
    return body
