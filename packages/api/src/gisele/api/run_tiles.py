"""A run's map layers as tiles: every band the raster store holds for the run (`raster_store`, its
part `rasters`) drawn once into a PMTiles archive in the run's folder, with the elevation model's
hillshade, and a manifest the pages read to switch on their own layers.

A part of the background pass (`context_pass`, part `tiles`): it waits for the raster store's
manifest, so it never reads a band twice and never runs on the run's path. Nothing here
changes a value: a tile is a drawing of a source's own band, and its legend says what each
colour means.

- archives: `runs/<run_id>/context/tiles/<layer>-<band>.pmtiles`
- served by range request at `/api/runs/<run_id>/tiles/<layer>-<band>.pmtiles`
- manifest (the part's body): `{version, layers: [{id, title, theme, pages, kind, url,
  min_zoom, max_zoom, bounds_wgs84, legend, source, band, tiles, bytes}], missing, bytes}`
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from gisele.api import context_pass as cp
from gisele.api import raster_store as rs
from gisele.api import rwi_credit
from gisele.core.block5 import biomass as bm
from gisele.core.types import AOI
from gisele.data import raster_tiles as rt
from gisele.data.adapters import DataContext
from gisele.data.storage import ObjectStore

VERSION = 1
CODE_VERSION = f"run-tiles/{VERSION};{rt.CODE_VERSION}"
PART = "tiles"
# how long the part waits for the raster store before it gives up (`raster_store`'s measure)
WAIT_S = 600.0
POLL_S = 2.0
NAME = re.compile(r"[a-z0-9_]+-[A-Za-z0-9_.-]+")

# each layer's theme and the sub-pages that switch it on, with whether it is on there by default
PAGES: dict[str, tuple[str, dict[str, bool]]] = {
    "hillshade": ("terrain", {"context/terrain": True, "resource/sun": False}),
    "elevation": ("terrain", {"context/terrain": True}),
    "land_cover": ("land", {"context/land-cover": True}),
    "land_use": ("land", {"context/land-cover": False}),
    "population": ("people", {"context/people": True}),
    "population_ghsl": ("people", {"context/people": False}),
    "built_up": ("people", {"context/growth": False}),
    "night_lights": ("light", {"context/night-lights": True}),
    "electrification": ("light", {"context/served-today": False, "context/night-lights": False}),
    "solar": ("resource", {"resource/sun": True}),
    "wind": ("resource", {"resource/wind": True}),
}


# a series' last observed epoch: GHSL R2023A's 2025 and 2030 are projections, so a band past it is
# titled and legended as projected
LAST_OBSERVED: dict[str, int] = {"built_up": 2020}
PROJECTED_NOTE = "projected, not observed: GHSL models its epochs after 2020"


def projected(layer: str, label: str) -> bool:
    """Whether a band of `layer` labelled `label` (its year) is past the last observed epoch."""
    last = LAST_OBSERVED.get(layer)
    try:
        return last is not None and int(str(label)[:4]) > last
    except ValueError:
        return False


def archive_path(run_id: str, name: str) -> str:
    return f"runs/{run_id}/context/tiles/{name}.pmtiles"


def url(run_id: str, name: str) -> str:
    return f"/api/runs/{run_id}/tiles/{name}.pmtiles"


def bands_drawn(entry: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The bands a layer is drawn for: a series by year (built-up, night lights) its first
    and last, every other layer each band it holds (land use's two years, one elsewhere)."""
    bands = list(entry.get("bands") or [])
    if entry.get("id") in ("built_up", "night_lights") and len(bands) > 2:
        return [bands[0], bands[-1]]
    return bands


def wait_for_rasters(
    store: ObjectStore,
    run_id: str,
    wait_s: float = WAIT_S,
    poll_s: float = POLL_S,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any] | None:
    """The raster store's manifest once the pass has stored it; None if it fails or does
    not land within `wait_s`."""
    waited = 0.0
    while True:
        got = rs.manifest(store, run_id)
        if got is not None:
            return got
        record = cp.status(store, run_id) or {}
        info = (record.get("parts") or {}).get(rs.PART) or {}
        if info.get("status") == "failed" or waited >= wait_s:
            return None
        sleep(poll_s)
        waited += poll_s


def build(store: ObjectStore, run_id: str, rasters: Mapping[str, Any]) -> dict[str, Any]:
    """Draw every band the raster store holds, store each archive in the run's folder, and
    return the manifest. A band that cannot be drawn is named in `missing`; the rest go on."""
    out: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    for entry in rasters.get("layers") or []:
        for band in bands_drawn(entry):
            try:
                b = rt.read_band(
                    store.get_bytes(str(band["file"])),
                    str(entry["id"]),
                    str(band["band"]),
                    str(entry["kind"]),
                    entry.get("classes"),
                    entry.get("unit"),
                )
                drawn = [b, rt.hillshade(b)] if entry["id"] == "elevation" else [b]
                for d in drawn:
                    data, info = rt.build(d, attribution=str(entry.get("attribution") or ""))
                    name = f"{d.layer}-{d.band}"
                    store.put_bytes(archive_path(run_id, name), data, "application/vnd.pmtiles")
                    theme, pages = PAGES.get(d.layer, ("other", {}))
                    title = (
                        "Hillshade (from the elevation model)"
                        if d.layer == "hillshade"
                        else str(entry["title"])
                    )
                    label = str(band.get("label") or d.band)
                    future = projected(d.layer, label)
                    if future:
                        title = f"{title}, {label} (projected)"
                        info = {**info, "legend": {**info["legend"], "note": PROJECTED_NOTE}}
                    out.append(
                        {
                            "id": name,
                            "layer": d.layer,
                            "band": label,
                            "projected": future,
                            "title": title,
                            "theme": theme,
                            "pages": [{"page": p, "on": on} for p, on in pages.items()],
                            "kind": "raster",
                            "url": url(run_id, name),
                            "source": {
                                "dataset": entry.get("dataset"),
                                "attribution": entry.get("attribution"),
                                "licence": entry.get("licence"),
                            },
                            **info,
                        }
                    )
            except Exception as exc:  # named, and the other bands go on
                missing.append(
                    {
                        "id": f"{entry.get('id')}-{band.get('band')}",
                        "why": f"{type(exc).__name__}: {exc}"[:300],
                    }
                )
    return {
        "version": VERSION,
        "layers": out,
        "missing": [*missing, *(rasters.get("missing") or [])],
        "bytes": sum(int(e.get("bytes") or 0) for e in out),
    }


# a town is a DRE Atlas settlement of this many people or more: the smallest town size the
# travel-time features name (`site_context.access_towns`, 10,000), a placeholder (D)
TOWN_PEOPLE = 10_000


def nearest_town(ctx: DataContext, aoi: AOI) -> dict[str, Any] | None:
    """The nearest DRE Atlas settlement of `TOWN_PEOPLE` or more to the site's edge,
    drawn as a line with its figure: its name, people, the
    straight distance in km and the line from the edge to its point; None where the country's
    Atlas holds no such settlement."""
    import numpy as np
    import shapely

    from gisele.core.geometry import WGS84, project
    from gisele.data import adapters
    from gisele.data.overture import COUNTRY_BOUNDS

    iso3 = str(aoi.iso3 or "")
    bounds = COUNTRY_BOUNDS.get(iso3)
    if bounds is None:
        return None
    whole = AOI(
        geometry=shapely.geometry.mapping(shapely.box(*bounds)),
        buffer_m=0.0,
        crs="EPSG:4326",
        iso3=iso3,
        hash="towns",
    )
    fs = adapters.DRE_SETTLEMENTS.fetch(ctx, whole).payload
    if not len(fs) or "population" not in fs.columns:
        return None
    people = np.array([np.nan if v is None else float(v) for v in fs.column("population")])
    big = np.flatnonzero(people >= TOWN_PEOPLE)
    if not len(big):
        return None
    # a settlement's point: the release's own, else its outline's centroid (as `/dre` reads it)
    if "lon" in fs.columns and "lat" in fs.columns:
        lon = np.asarray(fs.column("lon"), dtype=float)[big]
        lat = np.asarray(fs.column("lat"), dtype=float)[big]
        where = shapely.points(lon, lat)
    else:
        where = shapely.centroid(np.asarray(fs.geometry, dtype=object)[big])
    pts = project(where, WGS84, aoi.crs)
    edge = project(aoi.shape(), WGS84, aoi.crs)
    d = shapely.distance(edge, pts)
    k = int(np.argmin(d))
    # a town inside the site is at 0 km and has no line; else the line runs from the nearest
    # point of the site's boundary
    line = (
        None
        if float(d[k]) == 0.0
        else shapely.geometry.mapping(
            project(shapely.shortest_line(edge.boundary, pts[k]), aoi.crs, WGS84)
        )
    )
    i = int(big[k])
    return {
        "name": str(fs.column("village_name")[i]),
        "dre_id": str(fs.column("geohash")[i]),
        "people": int(people[i]),
        "distance_km": round(float(d[k]) / 1000.0, 2),
        "from": "edge",
        "rule": f"the nearest DRE Atlas settlement of {TOWN_PEOPLE:,} people or more",
        "line": line,
        "source": "DRE Atlas settlements",
    }


# the wealth index's colours, from poorer to wealthier (RdYlGn), over its usual -1.5 to 1.5
RWI_RAMP = "RdYlGn"
RWI_SPAN = (-1.5, 1.5)


def wealth_source() -> dict[str, str]:
    """The wealth layer's attribution: the index's credit, which already holds its licence, so the
    licence is served empty and the map key, which joins the two, prints the credit once."""
    return {"attribution": rwi_credit.CREDIT, "licence": ""}


def wealth_cells(ctx: DataContext, aoi: AOI) -> dict[str, Any] | None:
    """The relative wealth index's 2.4 km cells over the raster store's box (the site padded
    by 10 km), as a vector layer for Context's Wealth: each cell's
    outline, index and error, with a legend; None where the country has no index."""
    import matplotlib
    import numpy as np

    from gisele.core import wealth as cw
    from gisele.data import wealth

    table = wealth.read_rwi(ctx, str(aoi.iso3 or "")).payload
    if table is None:
        return None
    w, s, e, n = rs.box(aoi)
    x0, y1 = cw.tile_xy(np.array([w]), np.array([s]))
    x1, y0 = cw.tile_xy(np.array([e]), np.array([n]))
    pick = np.flatnonzero(
        (table.x >= int(x0[0]))
        & (table.x <= int(x1[0]))
        & (table.y >= int(y0[0]))
        & (table.y <= int(y1[0]))
    )
    cmap = matplotlib.colormaps[RWI_RAMP]
    lo, hi = RWI_SPAN

    def colour(v: float) -> str:
        t = min(max((v - lo) / (hi - lo), 0.0), 1.0)
        return rt._hex(cmap(t))

    features = []
    for i in pick:
        bw, bs, be, bn = cw.tile_bounds(int(table.x[i]), int(table.y[i]))
        value = float(table.rwi[i])
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[bw, bs], [be, bs], [be, bn], [bw, bn], [bw, bs]]],
                },
                "properties": {
                    "rwi": round(value, 3),
                    "error": round(float(table.err[i]), 3),
                    "colour": colour(value),
                },
            }
        )
    return {
        "id": "wealth-cells",
        "layer": "wealth",
        "band": "rwi",
        "title": "Relative wealth index, 2.4 km cells",
        "theme": "people",
        "pages": [{"page": "context/wealth", "on": True}],
        "kind": "vector",
        "data": {"type": "FeatureCollection", "features": features},
        "legend": {
            "type": "ramp",
            "unit": None,
            "span": "the index's usual range, -1.5 (poorer) to 1.5 (wealthier)",
            "stops": [
                {
                    "value": round(lo + (hi - lo) * k / (rt.STOPS - 1), 2),
                    "colour": colour(lo + (hi - lo) * k / (rt.STOPS - 1)),
                }
                for k in range(rt.STOPS)
            ],
        },
        "source": {"dataset": {"id": "meta-rwi", "version": table.version}, **wealth_source()},
        "cells": len(features),
    }


@dataclass(frozen=True)
class Feedstock:
    """One national cut block 5's biomass reading counts, as a layer of its cells."""

    id: str
    dataset: str
    title: str
    unit: str
    columns: tuple[str, ...]  # summed into the cell's value; each kept in its properties
    ramp: str
    on: bool  # on by default on the page


# Site and resource, Biomass: the two cuts block 5's biomass reading counts
FEEDSTOCK_VERSION = 1
FEEDSTOCK_PAGE = "resource/biomass"
FEEDSTOCKS: tuple[Feedstock, ...] = (
    Feedstock(
        "feedstock-cereals",
        "mapspam-2020",
        "Cereal production (MapSPAM 2020), 5 arc-minute cells",
        # The words: as reported, so no one reads them as fuel
        "tonnes of cereal a year, as reported",
        tuple(c for cs in bm.CEREALS.values() for c in cs),
        "YlGn",
        True,
    ),
    Feedstock(
        "feedstock-cattle",
        "glw4",
        "Cattle in 2015 (GLW4), 5 arc-minute cells",
        "heads of cattle",
        ("cattle_heads",),
        "Oranges",
        False,
    ),
)
FEEDSTOCK_NOTE = (
    "the source's own values, before the reading's residue ratios, recoverable share and "
    "conversion, which are placeholders (D) shown with the page's figures"
)
DISK_POINTS = 64


def disk(aoi: AOI, reach_km: float) -> dict[str, Any]:
    """The disk block 5's biomass reading counts its cells in: `reach_km` (the run's
    `biomass_radius_km`) plus the outline's equivalent radius, around the outline's centre
    (`gisele.core.block5.siting`), with its outline as a polygon of `DISK_POINTS` points."""
    import math

    from gisele.core.geometry import WGS84, project

    outline = aoi.shape()
    middle = outline.centroid
    clon, clat = float(middle.x), float(middle.y)
    area_km2 = float(project(outline, WGS84, aoi.crs).area) / 1e6
    radius = float(reach_km) + math.sqrt(max(area_km2, 0.0) / math.pi)
    # the reading's own km per degree (`gisele.core.block5.biomass.circle_weight`)
    kx, ky = 111.32 * math.cos(math.radians(clat)), 110.57
    ring = [
        [
            round(clon + radius * math.cos(2 * math.pi * k / DISK_POINTS) / kx, 6),
            round(clat + radius * math.sin(2 * math.pi * k / DISK_POINTS) / ky, 6),
        ]
        for k in range(DISK_POINTS)
    ]
    return {
        "centre": [round(clon, 6), round(clat, 6)],
        "radius_km": round(radius, 3),
        "reach_km": float(reach_km),
        "geometry": {"type": "Polygon", "coordinates": [[*ring, ring[0]]]},
        "rule": "the run's biomass reach plus the outline's equivalent radius, around its centre",
    }


def feedstock_cells(ctx: DataContext, aoi: AOI, reach_km: float) -> list[dict[str, Any]]:
    """The cells of each feedstock cut over the raster store's box, widened to the reading's
    disk where it reaches further, as vector layers for Site and resource, Biomass: each
    cell's square, its value (the columns summed) with each column, its share inside the
    disk (the reading's own 5 x 5 sampler) and colour, with the disk, a legend from 0 to the
    greatest cell shown and the cut's catalogue source. A country without a cut has no layer."""
    import matplotlib
    import numpy as np

    from gisele.api import productive_v2 as pv

    d = disk(aoi, reach_km)
    clon, clat = d["centre"]
    ring = np.asarray(d["geometry"]["coordinates"][0], dtype=float)
    w, s, e, n = rs.box(aoi)
    w, s = min(w, float(ring[:, 0].min())), min(s, float(ring[:, 1].min()))
    e, n = max(e, float(ring[:, 0].max())), max(n, float(ring[:, 1].max()))
    half = bm.CELL_DEG / 2
    out: list[dict[str, Any]] = []
    for f in FEEDSTOCKS:
        table, _src = pv._extract_table(ctx, f.dataset, aoi.iso3)
        entry = pv._entry(ctx, f.dataset, aoi.iso3) if table is not None else None
        if table is None or entry is None:
            continue
        lon = np.asarray(table.column("lon").to_pylist(), dtype=float)
        lat = np.asarray(table.column("lat").to_pylist(), dtype=float)
        cols = {c: np.asarray(table.column(c).to_pylist(), dtype=float) for c in f.columns}
        # a cell whose square meets the box; a missing or negative value is no value, as
        # the reading leaves it out
        pick = np.flatnonzero(
            (lon + half >= w) & (lon - half <= e) & (lat + half >= s) & (lat - half <= n)
        )
        clean = {c: np.where(np.isfinite(v) & (v >= 0), v, np.nan) for c, v in cols.items()}
        value = np.nansum(np.vstack([clean[c] for c in f.columns]), axis=0)
        held = np.asarray(np.vstack([np.isfinite(clean[c]) for c in f.columns]).any(axis=0))
        pick = pick[held[pick]]
        share = bm.circle_weight(clon, clat, d["radius_km"], lon[pick], lat[pick], bm.CELL_DEG)
        top = float(value[pick].max()) if len(pick) else 0.0
        cmap = matplotlib.colormaps[f.ramp]

        def colour(v: float, top: float = top, cmap: Any = cmap) -> str:
            return str(rt._hex(cmap(min(max(v / top, 0.0), 1.0) if top > 0 else 0.0)))

        features = []
        for i, k in enumerate(pick):
            x, y, v = float(lon[k]), float(lat[k]), float(value[k])
            props: dict[str, Any] = {
                "value": round(v, 2),
                "in_disk": round(float(share[i]), 2),
                "colour": colour(v),
            }
            if len(f.columns) > 1:
                props["by"] = {
                    c: round(float(clean[c][k]), 2) for c in f.columns if np.isfinite(clean[c][k])
                }
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [x - half, y - half],
                                [x + half, y - half],
                                [x + half, y + half],
                                [x - half, y + half],
                                [x - half, y - half],
                            ]
                        ],
                    },
                    "properties": props,
                }
            )
        out.append(
            {
                "id": f.id,
                # a key of its own, so the Results map titles each layer once, without a band
                "layer": f.id.replace("-", "_"),
                "band": f.dataset,
                "title": f.title,
                "theme": "resource",
                "pages": [{"page": FEEDSTOCK_PAGE, "on": f.on}],
                "kind": "vector",
                "version": FEEDSTOCK_VERSION,
                "data": {"type": "FeatureCollection", "features": features},
                "disk": d,
                "legend": {
                    "type": "ramp",
                    "unit": f.unit,
                    "span": "0 to the greatest cell shown",
                    "note": FEEDSTOCK_NOTE,
                    "stops": [
                        {
                            "value": round(top * k / (rt.STOPS - 1), 2),
                            "colour": colour(top * k / (rt.STOPS - 1)),
                        }
                        for k in range(rt.STOPS)
                    ],
                },
                "source": {
                    "dataset": {"id": entry.dataset_id, "version": entry.version},
                    "attribution": entry.attribution,
                    "licence": entry.licence,
                },
                "cells": len(features),
            }
        )
    return out


def with_feedstock(
    manifest: dict[str, Any], ctx: DataContext | None, aoi: AOI | None, reach_km: float
) -> dict[str, Any]:
    """The manifest with the feedstock layers, added where it has none: the pass stores them
    with a new run's tiles, and the route adds them to a manifest drawn before them, from the
    memoised national cuts, so no archive is drawn again. A manifest with a status (not
    stored yet) is left as it is; a cut that cannot be read is named in `missing`."""
    if ctx is None or aoi is None or manifest.get("status") is not None:
        return manifest
    layers = list(manifest.get("layers") or [])
    if any(str(e.get("id", "")).startswith("feedstock-") for e in layers):
        return manifest
    missing = list(manifest.get("missing") or [])
    try:
        layers.extend(feedstock_cells(ctx, aoi, reach_km))
    except Exception as exc:  # the tiles stand without them
        missing.append({"id": "feedstock", "why": f"{type(exc).__name__}: {exc}"[:300]})
    return {**manifest, "layers": layers, "missing": missing}


def body(
    store: ObjectStore,
    run_id: str,
    ctx: DataContext | None = None,
    aoi: AOI | None = None,
    reach_km: float | None = None,
) -> dict[str, Any]:
    """The pass's part: wait for the raster store, then draw it, with the nearest town, the
    wealth index's cells and, with the run's biomass reach, the feedstock cells."""
    rasters = wait_for_rasters(store, run_id)
    if rasters is None:
        raise LookupError("the raster store did not land, so there is nothing to draw")
    out = build(store, run_id, rasters)
    if ctx is not None and aoi is not None:
        try:
            out["nearest_town"] = nearest_town(ctx, aoi)
        except Exception as exc:  # the tiles stand without it
            out["missing"].append({"id": "nearest_town", "why": f"{type(exc).__name__}: {exc}"})
        try:
            cells = wealth_cells(ctx, aoi)
            if cells is not None:
                out["layers"].append(cells)
        except Exception as exc:  # the tiles stand without it
            out["missing"].append({"id": "wealth-cells", "why": f"{type(exc).__name__}: {exc}"})
        if reach_km is not None:
            out = with_feedstock(out, ctx, aoi, reach_km)
    return out


def manifest(store: ObjectStore, run_id: str) -> dict[str, Any] | None:
    """The run's tile manifest as the pass stored it, or None where it has not (yet)."""
    out = cp.read(store, run_id, PART, CODE_VERSION)
    return None if out is None else credited(out)


def credited(manifest: dict[str, Any]) -> dict[str, Any]:
    """A tile manifest whose wealth layer names its source in the index's credit, whatever words it
    was stored with. A copy: a manifest held in memory is not changed."""
    layers = manifest.get("layers")
    if not isinstance(layers, list) or not any(
        isinstance(x, dict) and x.get("id") == "wealth-cells" for x in layers
    ):
        return manifest
    return {
        **manifest,
        "layers": [
            {**x, "source": {**(x.get("source") or {}), **wealth_source()}}
            if isinstance(x, dict) and x.get("id") == "wealth-cells"
            else x
            for x in layers
        ],
    }
