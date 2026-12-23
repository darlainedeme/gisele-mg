"""Land-cover change and the crops around a site, for the Context page's Land cover tab: read on
request from keyless public data and kept, never a step of the run, so every stored run gets it and
no number moves.

- Land use by year: Impact Observatory's 10 m classes, 2017 to 2024, as shares of the
  polygon and of a ring of `gisele.core.landchange.RING_M` around it.
- Land use since 2000: GLAD's 30 m classes in 2000, 2005, 2010, 2015 and 2020, the same
  shares, and where its 2020 disagrees with Impact Observatory's.
- Tree cover lost by year: Hansen's Global Forest Change, 2001 to 2023, in hectares of the
  tree cover of 2000, polygon and ring.
- Crops: MapSPAM 2020 production within 10 km of the polygon, the same table, catchment and
  cell weights productive use v2 reads (`gisele.api.productive_v2`), so the two can't
  disagree.

Kept under sha256 of the datasets, their versions, the AOI hash and the code version, in the private
bucket when hosted and under `~/.gisele` locally.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np

from gisele.core import landchange as lc
from gisele.core.geometry import WGS84, project
from gisele.core.types import AOI, Artefact, Mode
from gisele.data import landchange as dl
from gisele.data.adapters import DataContext, provenance
from gisele.data.cache import Cache, cache_key
from gisele.data.sources import SOURCES

# 2: the rings at 2, 5 and 10 km and what became what, first year to last (18 Nov 2026)
CODE_VERSION = "landchange-view/2"
CROP_RADIUS_KM = 10
MAPSPAM = "mapspam-2020"

IoReader = Callable[..., Any]
HansenReader = Callable[..., Any]
GladReader = Callable[..., Any]


def _ring_bounds(poly: Any, ring: Any) -> tuple[float, float, float, float]:
    b = ring.union(poly).bounds
    return (float(b[0]), float(b[1]), float(b[2]), float(b[3]))


def ring_name(inner_m: float, outer_m: float) -> str:
    """A ring's key in reader words: "0 to 2 km", "2 to 5 km"."""
    return f"{inner_m / 1000:g} to {outer_m / 1000:g} km"


def io_view(aoi: AOI, reader: IoReader | None = None) -> dict[str, Any]:
    """Impact Observatory's class shares by year over the polygon, its 2 km ring and the rings at 2,
    5 and 10 km (`lc.RINGS_M`), and what became what between the first year and the last, in
    hectares, for the Sankey (Context, Land cover)."""
    poly = aoi.shape()
    c = poly.centroid
    from gisele.core.geometry import utm_epsg

    epsg0 = utm_epsg(float(c.x), float(c.y))
    poly_m = project(poly, WGS84, f"EPSG:{epsg0}")
    bands = lc.rings_of(poly_m)
    # the 2 km ring is the first band (`lc.ring_of`, RING_M), as before
    names = ["ring", *(ring_name(i, o) for i, o, _ in bands[1:])]
    bands_w = [project(g, f"EPSG:{epsg0}", WGS84) for _, _, g in bands]
    outer_w = project(poly_m.buffer(bands[-1][1]), f"EPSG:{epsg0}", WGS84)
    tiles = dl.io_tiles(_ring_bounds(poly, outer_w))
    shapes: dict[str, list[Any]] = {}
    boxes: dict[str, tuple[float, float, float, float]] = {}
    for tile, epsg in tiles:
        pin = project(poly, WGS84, f"EPSG:{epsg}")
        rins = [project(g, WGS84, f"EPSG:{epsg}") for g in bands_w]
        shapes[tile] = [pin, *rins]
        b = project(outer_w, WGS84, f"EPSG:{epsg}").union(pin).bounds
        boxes[tile] = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
    skip = (dl.IO_NODATA, dl.IO_CLOUDS)
    wheres = ["polygon", *names]
    parts: dict[int, dict[str, dict[str, tuple[dict[int, float], int]]]] = {}
    # each tile's masks, computed once for its grid; its first and last year kept for the
    # transitions
    grids: dict[str, tuple[Any, list[np.ndarray]]] = {}
    ends: dict[str, dict[int, Any]] = {}
    for tile, year, win in (reader or dl.io_windows)(boxes, tiles):
        grid = (tuple(win.transform), tuple(win.data.shape))
        if tile not in grids or grids[tile][0] != grid:
            pin, *rins = shapes[tile]
            mi, _ = lc.masks(win, pin, rins[0])
            masks = [mi, *(lc.masks(win, pin, r)[1] for r in rins)]
            grids[tile] = (grid, masks)
        masks = grids[tile][1]
        for where, m in zip(wheres, masks, strict=True):
            shares = lc.class_shares(win.data, m, dl.IO_CLASSES, skip)
            n = lc.observed(win.data, m, skip)
            parts.setdefault(year, {}).setdefault(where, {})[tile] = (shares, n)
        ends.setdefault(tile, {})[year] = win
    years = sorted(parts)
    out: dict[str, Any] = {
        "years": years,
        "classes": [{"code": k, "name": v} for k, v in dl.IO_CLASSES.items()],
        "tiles": [t for t, _ in tiles],
    }
    for where in ("polygon", "ring"):
        out[where] = {
            str(y): {
                dl.IO_CLASSES[k]: v for k, v in lc.merge_shares(parts[y].get(where, {})).items()
            }
            for y in years
        }
    out["rings"] = {
        ring_name(i, o): {
            str(y): {
                dl.IO_CLASSES[k]: v for k, v in lc.merge_shares(parts[y].get(where, {})).items()
            }
            for y in years
        }
        for (i, o, _), where in zip(bands, names, strict=True)
    }
    out["transitions"] = _transitions(years, wheres, names, bands, ends, grids, skip)
    return out


def _transitions(
    years: list[int],
    wheres: list[str],
    names: list[str],
    bands: list[tuple[float, float, Any]],
    ends: dict[str, dict[int, Any]],
    grids: dict[str, tuple[Any, list[np.ndarray]]],
    skip: tuple[int, ...],
) -> dict[str, Any]:
    """What each pixel was in the first year and became in the last, in hectares, over the
    polygon and each ring: a list of {from, to, area_ha}, largest first, the pixels that
    stayed the same class included (the Sankey's straight bands)."""
    if len(years) < 2:
        return {"first_year": None, "last_year": None, "polygon": [], "rings": {}}
    first, last = years[0], years[-1]
    sums: dict[str, dict[tuple[str, str], float]] = {w: {} for w in wheres}
    for tile, by_year in ends.items():
        a, b = by_year.get(first), by_year.get(last)
        if a is None or b is None or a.data.shape != b.data.shape:
            continue
        ta = a.transform
        pixel_ha = abs(float(ta[0]) * float(ta[4])) / 1e4
        for where, m in zip(wheres, grids[tile][1], strict=True):
            got = lc.transitions(a.data, b.data, m, dl.IO_CLASSES, pixel_ha, skip)
            for k, v in got.items():
                sums[where][k] = sums[where].get(k, 0.0) + v

    def rows(d: dict[tuple[str, str], float]) -> list[dict[str, Any]]:
        out = [{"from": f, "to": t, "area_ha": round(v, 2)} for (f, t), v in d.items() if v > 0]
        return sorted(out, key=lambda r: (-r["area_ha"], r["from"], r["to"]))

    return {
        "first_year": first,
        "last_year": last,
        "polygon": rows(sums["polygon"]),
        "rings": {
            ring_name(i, o): rows(sums[where])
            for (i, o, _), where in zip(bands, names, strict=True)
        },
    }


def hansen_view(aoi: AOI, reader: HansenReader | None = None) -> dict[str, Any]:
    """Hansen's tree cover in 2000 and its loss by year, polygon and ring."""
    poly = aoi.shape()
    c = poly.centroid
    from gisele.core.geometry import utm_epsg

    epsg = utm_epsg(float(c.x), float(c.y))
    ring_w = project(lc.ring_of(project(poly, WGS84, f"EPSG:{epsg}")), f"EPSG:{epsg}", WGS84)
    tile, cover, loss = (reader or dl.hansen_windows)(_ring_bounds(poly, ring_w))
    mi, mr = lc.masks(loss, poly, ring_w)
    out: dict[str, Any] = {"tile": tile}
    for where, m in (("polygon", mi), ("ring", mr)):
        r = lc.loss_by_year(loss, cover, m, dl.HANSEN_FIRST, dl.HANSEN_LAST)
        r["loss_ha"] = {str(k): v for k, v in r["loss_ha"].items()}
        out[where] = r
    return out


def glad_view(aoi: AOI, reader: GladReader | None = None) -> dict[str, Any]:
    """GLAD's class shares in each of its years, polygon and ring."""
    poly = aoi.shape()
    c = poly.centroid
    from gisele.core.geometry import utm_epsg

    epsg = utm_epsg(float(c.x), float(c.y))
    ring_w = project(lc.ring_of(project(poly, WGS84, f"EPSG:{epsg}")), f"EPSG:{epsg}", WGS84)
    tile, wins = (reader or dl.glad_windows)(_ring_bounds(poly, ring_w))
    names = {k: v[0] for k, v in dl.GLAD_GROUPS.items()}
    out: dict[str, Any] = {"tile": tile, "years": [y for y, _ in wins]}
    for where in ("polygon", "ring"):
        out[where] = {}
    for year, win in wins:
        mi, mr = lc.masks(win, poly, ring_w)
        grouped = lc.regroup(win.data, dl.GLAD_GROUPS, dl.GLAD_NODATA)
        for where, m in (("polygon", mi), ("ring", mr)):
            shares = lc.class_shares(grouped, m, names, (dl.GLAD_NODATA,))
            out[where][str(year)] = {names[k]: v for k, v in shares.items()}
    return out


def crops_view(ctx: DataContext, aoi: AOI) -> dict[str, Any]:
    """MapSPAM 2020 production within `CROP_RADIUS_KM` of the polygon, crop by crop, with
    productive use v2's catchment (the polygon's equivalent radius plus the radius) and
    cell weights."""
    from gisele.api import productive_v2 as pv

    spam, src = pv._extract_table(ctx, MAPSPAM, aoi.iso3)
    if spam is None:
        return {"available": False, "note": "MapSPAM 2020 is not in the catalogue here"}
    poly = aoi.shape()
    c = poly.centroid
    lat0 = float(c.y)
    area_km2 = float(project(poly, WGS84, aoi.crs).area) / 1e6
    r_eq = math.sqrt(area_km2 / math.pi)
    lon_s = np.asarray(spam.column("lon").to_pylist())
    lat_s = np.asarray(spam.column("lat").to_pylist())
    w = pv._circle_weight(float(c.x), lat0, CROP_RADIUS_KM + r_eq, lon_s, lat_s, 1 / 12)
    rows = []
    by_cell: dict[str, np.ndarray] = {}
    for col in spam.column_names:
        if col.endswith("_t"):
            values = np.asarray(spam.column(col).to_pylist(), dtype=float)
            t = float((values * w).sum())
            if t > 0:
                rows.append({"crop": col[:-2].replace("_", " "), "t_yr": round(t, 1)})
                by_cell[col[:-2].replace("_", " ")] = values
    rows.sort(key=lambda r: (-r["t_yr"], r["crop"]))
    return {
        "available": True,
        "note": None,
        "radius_km": CROP_RADIUS_KM,
        "catchment_km": round(CROP_RADIUS_KM + r_eq, 2),
        "rows": rows,
        "total_t_yr": round(sum(r["t_yr"] for r in rows), 1),
        "layer": _crop_cells(lon_s, lat_s, w, by_cell),
        "tag": "proxy",
        "source": src,
        # the tonnage is MapSPAM's, shared alike: its licence and IFPRI's attribution go with it
        # wherever it shows
        "licence": SOURCES[MAPSPAM].licence,
        "attribution": SOURCES[MAPSPAM].attribution,
    }


CROP_CELL_DEG = 1 / 12
CROP_TOP = 3


def _crop_cells(
    lon: np.ndarray, lat: np.ndarray, weight: np.ndarray, by_crop: dict[str, np.ndarray]
) -> dict[str, Any]:
    """MapSPAM's cells that reach into the catchment, as a map layer (Context, Land cover: "crops
    within 10 km as a map layer"): each 5 arc-minute square with the whole cell's production, the
    share of it inside the catchment that the card's table counts, and its largest crops."""
    half = CROP_CELL_DEG / 2
    features = []
    for k in np.flatnonzero(weight > 0).tolist():
        tons = {crop: float(v[k]) for crop, v in by_crop.items() if float(v[k]) > 0}
        if not tons:
            continue
        top = sorted(tons.items(), key=lambda kv: (-kv[1], kv[0]))[:CROP_TOP]
        x, y = float(lon[k]), float(lat[k])
        ring = [
            [round(x - half, 6), round(y - half, 6)],
            [round(x + half, 6), round(y - half, 6)],
            [round(x + half, 6), round(y + half, 6)],
            [round(x - half, 6), round(y + half, 6)],
            [round(x - half, 6), round(y - half, 6)],
        ]
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {
                    "t_yr": round(sum(tons.values()), 1),
                    "share_in_catchment": round(float(weight[k]), 3),
                    "top_crops": [{"crop": c, "t_yr": round(t, 1)} for c, t in top],
                },
            }
        )
    return {"type": "FeatureCollection", "cell_deg": CROP_CELL_DEG, "features": features}


def _read(
    name: str, key: str, cache: Cache | None, compute: Callable[[], dict[str, Any]], pv: Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    hit = cache.get(key) if cache is not None else None
    if hit is not None:
        return dict(hit.payload), [p.model_dump(mode="json") for p in hit.provenance]
    try:
        body = {"available": True, "note": None, **compute()}
    except Exception as e:  # the bucket not answering: the tab says so and still loads
        return {"available": False, "note": f"{name} not reached ({type(e).__name__})"}, []
    if cache is not None:
        cache.put(key, Artefact(payload=body, provenance=(pv,)))
    return body, [pv.model_dump(mode="json")]


def _disagree(io: dict[str, Any], glad: dict[str, Any]) -> dict[str, Any] | None:
    """Where the two land maps differ over the polygon in the latest year both cover."""
    if not (io.get("available") and glad.get("available")):
        return None
    both = sorted(set(io["years"]) & set(glad["years"]))
    if not both:
        return None
    y = str(both[-1])
    return {
        "year": both[-1],
        "classes": lc.disagreements(io["polygon"].get(y, {}), glad["polygon"].get(y, {})),
        "threshold_pp": lc.PARAMS["disagree_pp"].value,
    }


def land_change_view(
    ctx: DataContext,
    aoi: AOI,
    cache: Cache | None,
    io_reader: IoReader | None = None,
    hansen_reader: HansenReader | None = None,
    glad_reader: GladReader | None = None,
) -> dict[str, Any]:
    """The Land cover tab's answer: land use by year from both maps, where they disagree,
    tree cover lost and the crops."""
    ring = f"ring={lc.RING_M}"
    rings = "rings=" + ",".join(f"{r:g}" for r in lc.RINGS_M)
    io_key = cache_key(
        dl.IO_ID, dl.IO_VERSION, aoi.hash, f"{dl.CODE_VERSION};{CODE_VERSION};{ring};{rings}"
    )
    io_pv = provenance(dl.IO_ID, dl.IO_VERSION, Mode.CLOUD, dl.IO_BASE)
    io, io_prov = _read(
        "Impact Observatory's land use", io_key, cache, lambda: io_view(aoi, io_reader), io_pv
    )
    canopy = lc.PARAMS["tree_canopy_pct"].value
    h_key = cache_key(
        dl.HANSEN_ID,
        dl.HANSEN_VERSION,
        aoi.hash,
        f"{dl.CODE_VERSION};{CODE_VERSION};{ring};canopy={canopy}",
    )
    h_pv = provenance(dl.HANSEN_ID, dl.HANSEN_VERSION, Mode.CLOUD, dl.HANSEN_BASE)
    hansen, h_prov = _read(
        "Hansen's forest change", h_key, cache, lambda: hansen_view(aoi, hansen_reader), h_pv
    )
    g_key = cache_key(
        dl.GLAD_ID, dl.GLAD_VERSION, aoi.hash, f"{dl.CODE_VERSION};{CODE_VERSION};{ring}"
    )
    g_pv = provenance(dl.GLAD_ID, dl.GLAD_VERSION, Mode.CLOUD, dl.HANSEN_BASE)
    glad, g_prov = _read(
        "GLAD's land cover", g_key, cache, lambda: glad_view(aoi, glad_reader), g_pv
    )
    try:
        crops = crops_view(ctx, aoi)
    except Exception as e:  # the catalogue or its table not answering
        crops = {"available": False, "note": f"MapSPAM 2020 not reached ({type(e).__name__})"}
    return {
        "land_use": {
            **io,
            "dataset": {"id": dl.IO_ID, "version": dl.IO_VERSION},
            "attribution": dl.IO_ATTRIBUTION,
            "tag": "proxy",
            "provenance": io_prov,
        },
        "land_use_since_2000": {
            **glad,
            "dataset": {"id": dl.GLAD_ID, "version": dl.GLAD_VERSION},
            "attribution": dl.GLAD_ATTRIBUTION,
            "tag": "proxy",
            "provenance": g_prov,
        },
        "maps_disagree": _disagree(io, glad),
        "tree_loss": {
            **hansen,
            "dataset": {"id": dl.HANSEN_ID, "version": dl.HANSEN_VERSION},
            "attribution": dl.HANSEN_ATTRIBUTION,
            "tag": "proxy",
            "provenance": h_prov,
        },
        "crops": crops,
        "ring_m": lc.RING_M,
        "rings_m": list(lc.RINGS_M),
        "rule": {
            k: {"value": v.value, "unit": v.unit, "basis": v.basis} for k, v in lc.PARAMS.items()
        },
    }
