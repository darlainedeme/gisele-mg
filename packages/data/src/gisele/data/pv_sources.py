"""The open data a PV plot search reads: the hosts, STAC queries, scene rules, Overpass
query and Meta canopy index. COG windows are read with the repository's reader
(`gisele.data.raster.read_window`) and kept in a store the caller supplies, keyed by tile or scene,
so a second read of the same window is a store read. Nothing here runs on a page read: only the PV
job calls it.

Hosts (all six answered on 19 Nov 2026): the Copernicus DEM and ESA WorldCover
buckets, Meta and WRI's canopy height (`dataforgood-fb-data`), Element 84's Earth Search
STAC and the Sentinel-2 COG bucket, and the Overpass API.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

UA = {"User-Agent": "GISEle-L-PV-siting/1.0"}


def http(url: str, data: bytes | None = None, timeout: float = 60) -> bytes:
    host = urllib.parse.urlparse(url).hostname
    if host not in HOSTS:
        raise ValueError(f"host not in the PV job's list: {host}")
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


STAC = "https://earth-search.aws.element84.com/v1/search"

OVERPASS = "https://overpass-api.de/api/interpreter"

META_PREFIX = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v1/alsgedi_global_v6_float"

HOSTS = {
    "copernicus-dem-30m.s3.amazonaws.com",
    "esa-worldcover.s3.eu-central-1.amazonaws.com",
    "overpass-api.de",
    "earth-search.aws.element84.com",
    "sentinel-cogs.s3.us-west-2.amazonaws.com",
    "dataforgood-fb-data.s3.amazonaws.com",
}

SEARCH_MARGIN_M = 600

DEM_MARGIN_M = 2000


def window_bytes(win: Any) -> bytes:
    import rasterio
    from affine import Affine
    from rasterio.io import MemoryFile

    data = win.data
    profile = {
        "driver": "GTiff",
        "width": data.shape[1],
        "height": data.shape[0],
        "count": 1,
        "dtype": str(data.dtype),
        "crs": win.crs,
        "transform": Affine(*win.transform),
        "nodata": win.nodata,
        "compress": "deflate",
    }
    with rasterio.Env(), MemoryFile() as mem:
        with mem.open(**profile) as dst:
            dst.write(data, 1)
        return bytes(mem.getbuffer())


def local_array(store: Any, key: str) -> Any:
    import numpy as np
    from rasterio.io import MemoryFile

    with MemoryFile(store.get_bytes(key)) as mem, mem.open() as src:
        return np.asarray(src.read(1))


class Clipper:
    """A native window per URL, skipped when the file exists."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.fetched = 0
        self.reused = 0

    def clip(self, key: str, url: str, bounds: tuple[float, float, float, float]) -> Any:
        from gisele.data.raster import read_window

        if self.store.exists(key):
            self.reused += 1
            return local_array(self.store, key)
        host = urllib.parse.urlparse(url).hostname
        if host not in HOSTS:
            raise ValueError(f"host not in the allowed list: {host}")
        win = read_window(url, bounds)
        self.store.put_bytes(key, window_bytes(win), "image/tiff")
        self.fetched += 1
        return win.data


def extents(outline: dict[str, Any], crs: str) -> dict[str, Any]:
    from pyproj import Transformer
    from shapely.geometry import box, shape
    from shapely.ops import transform

    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    site = transform(to_m, shape(outline))
    out: dict[str, Any] = {}
    for name, margin in (("acq", SEARCH_MARGIN_M), ("dem", DEM_MARGIN_M)):
        x0, y0, x1, y1 = site.buffer(margin).bounds
        ll = transform(to_ll, box(x0, y0, x1, y1).segmentize(50))
        out[name + "_bounds"] = tuple(float(v) for v in ll.bounds)
        out[name + "_metric"] = (x0, y0, x1, y1)
    out["search_area"] = site.buffer(500)
    out["to_ll"] = to_ll
    out["to_m"] = to_m
    return out


def dem_tiles(bounds: tuple[float, float, float, float]) -> list[str]:
    x0, y0, x1, y1 = bounds
    names = []
    for lat in range(math.floor(y0), math.floor(y1) + 1):
        for lon in range(math.floor(x0), math.floor(x1) + 1):
            ns = f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}"
            ew = f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}"
            names.append(f"Copernicus_DSM_COG_10_{ns}_00_{ew}_00_DEM")
    return names


def cover_tiles(bounds: tuple[float, float, float, float]) -> list[str]:
    x0, y0, x1, y1 = bounds
    names = []
    for lat in range(math.floor(y0 / 3) * 3, math.floor(y1 / 3) * 3 + 1, 3):
        for lon in range(math.floor(x0 / 3) * 3, math.floor(x1 / 3) * 3 + 1, 3):
            ns = f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}"
            ew = f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}"
            names.append(ns + ew)
    return names


def acq_dem(c: Clipper, ext: dict[str, Any], year: int) -> dict[str, Any]:
    files = []
    for name in dem_tiles(ext["dem_bounds"]):
        url = f"https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif"
        key = f"pv/dem/{name}.tif"
        c.clip(key, url, ext["dem_bounds"])
        files.append({"key": key, "url": url})
    return {"files": files, "bounds": ext["dem_bounds"]}


def acq_cover(c: Clipper, ext: dict[str, Any], year: int) -> dict[str, Any]:
    files = []
    for tile in cover_tiles(ext["acq_bounds"]):
        url = (
            "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
            f"ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
        )
        key = f"pv/worldcover/{tile}.tif"
        c.clip(key, url, ext["acq_bounds"])
        files.append({"key": key, "url": url})
    return {"files": files, "bounds": ext["acq_bounds"]}


def acq_canopy(c: Clipper, ext: dict[str, Any], year: int) -> dict[str, Any]:
    from shapely.geometry import box, shape

    t0 = time.perf_counter()
    index = json.loads(http(META_PREFIX + "/tiles.geojson", timeout=120))
    aoi = box(*ext["acq_bounds"])
    tiles = [f for f in index["features"] if shape(f["geometry"]).intersects(aoi)]
    index_s = round(time.perf_counter() - t0, 3)
    files = []
    for f in tiles:
        quadkey = f["properties"]["tile"]
        url = f"{META_PREFIX}/chm/{quadkey}.tif"
        key = f"pv/canopy/{quadkey}.tif"
        c.clip(key, url, ext["acq_bounds"])
        files.append({"key": key, "url": url, "quadkey": quadkey})
    return {
        "files": files,
        "index_features": len(index["features"]),
        "index_seconds": index_s,
        "bounds": ext["acq_bounds"],
    }


def _covers(item: dict[str, Any], ext: dict[str, Any]) -> bool:
    from shapely.geometry import box, shape

    return bool(shape(item["geometry"]).covers(box(*ext["acq_bounds"])))


def _calibration(item: dict[str, Any], band: str) -> dict[str, float]:
    meta = (item["assets"][band].get("raster:bands") or [{}])[0]
    applied = bool(item["properties"].get("earthsearch:boa_offset_applied"))
    return {
        "scale": float(meta.get("scale", 1)),
        "offset": 0.0 if applied else float(meta.get("offset", 0)),
    }


def acq_dry(c: Clipper, ext: dict[str, Any], year: int) -> dict[str, Any]:
    import numpy as np

    period = f"{year}-07-01T00:00:00Z/{year}-10-31T23:59:59Z"
    query = urllib.parse.urlencode(
        {
            "collections": "sentinel-2-l2a",
            "bbox": ",".join(map(str, ext["acq_bounds"])),
            "datetime": period,
            "limit": 100,
            "query": json.dumps({"eo:cloud_cover": {"lte": 10}}),
        }
    )
    catalogue = json.loads(http(STAC + "?" + query))
    scenes = sorted(
        catalogue["features"], key=lambda i: (i["properties"]["eo:cloud_cover"], i["id"])
    )
    entries, dates, rejected, examined = [], set(), [], 0
    for item in scenes:
        date = item["properties"]["datetime"][:10]
        if date in dates or not _covers(item, ext):
            continue
        examined += 1
        scl = c.clip(
            f"pv/dry/{item['id']}_scl.tif", item["assets"]["scl"]["href"], ext["acq_bounds"]
        )
        share = float(np.isin(scl, [4, 5, 7]).mean())
        if share < 0.95:
            rejected.append({"id": item["id"], "date": date, "clear_share": round(share, 4)})
            continue
        bands = {"scl": {"key": f"pv/dry/{item['id']}_scl.tif", "scale": 1.0, "offset": 0.0}}
        for name in ("red", "nir"):
            key = f"pv/dry/{item['id']}_{name}.tif"
            c.clip(key, item["assets"][name]["href"], ext["acq_bounds"])
            bands[name] = {"key": key, **_calibration(item, name)}
        entries.append(
            {
                "id": item["id"],
                "date": date,
                "cloud_cover_pct": item["properties"]["eo:cloud_cover"],
                "clear_share": round(share, 4),
                "processing_baseline": item["properties"].get("s2:processing_baseline"),
                "boa_offset_applied": item["properties"].get("earthsearch:boa_offset_applied"),
                "bands": bands,
            }
        )
        dates.add(date)
        if len(entries) == 6:
            break
    return {
        "period": period,
        "stac_features": len(catalogue["features"]),
        "examined": examined,
        "scenes": entries,
        "rejected": rejected,
        "selection": "up to six distinct dates, scene cloud <=10%, SCL 4/5/7 >=95%",
    }


def acq_wet(c: Clipper, ext: dict[str, Any], year: int) -> dict[str, Any]:
    import numpy as np

    period = f"{year}-01-01T00:00:00Z/{year}-03-31T23:59:59Z"
    url: str | None = (
        STAC
        + "?"
        + urllib.parse.urlencode(
            {
                "collections": "sentinel-2-l2a",
                "bbox": ",".join(map(str, ext["acq_bounds"])),
                "datetime": period,
                "limit": 100,
            }
        )
    )
    items: dict[str, Any] = {}
    pages = 0
    while url:
        page = json.loads(http(url))
        pages += 1
        if not page["features"]:
            break
        added = {f["id"]: f for f in page["features"] if f["id"] not in items}
        if not added:
            break
        items.update(added)
        url = next((x["href"] for x in page.get("links", []) if x.get("rel") == "next"), None)
    scenes = sorted(
        items.values(),
        key=lambda x: (
            x["properties"]["datetime"][:10],
            x["properties"]["eo:cloud_cover"],
            x["id"],
        ),
    )
    entries, dates, rejected, examined = [], set(), [], 0
    for item in scenes:
        date = item["properties"]["datetime"][:10]
        if date in dates or not _covers(item, ext):
            continue
        examined += 1
        scl = c.clip(
            f"pv/wet/{item['id']}_scl.tif", item["assets"]["scl"]["href"], ext["acq_bounds"]
        )
        share = float(np.isin(scl, [4, 5, 6, 7]).mean())
        if share < 0.2:
            rejected.append({"id": item["id"], "date": date, "clear_share": round(share, 4)})
            continue
        bands = {"scl": {"key": f"pv/wet/{item['id']}_scl.tif", "scale": 1.0, "offset": 0.0}}
        for name, asset in (("green", "green"), ("swir", "swir16")):
            key = f"pv/wet/{item['id']}_{asset}.tif"
            c.clip(key, item["assets"][asset]["href"], ext["acq_bounds"])
            bands[name] = {"key": key, **_calibration(item, asset)}
        entries.append(
            {
                "id": item["id"],
                "date": date,
                "cloud_cover_pct": item["properties"]["eo:cloud_cover"],
                "clear_share": round(share, 4),
                "processing_baseline": item["properties"].get("s2:processing_baseline"),
                "boa_offset_applied": item["properties"].get("earthsearch:boa_offset_applied"),
                "bands": bands,
            }
        )
        dates.add(date)
    months = sorted({int(d[5:7]) for d in dates})
    return {
        "period": period,
        "stac_pages": pages,
        "stac_features": len(items),
        "examined": examined,
        "scenes": entries,
        "rejected": rejected,
        "months_with_dates": months,
        "month_rule_met": months == [1, 2, 3],
        "selection": "every distinct full-window date with SCL 4/5/6/7 >=20%",
    }


def acq_osm(c: Clipper, ext: dict[str, Any], year: int) -> dict[str, Any]:
    key = "pv/osm/osm.json"
    west, south, east, north = ext["acq_bounds"]
    b = f"{south},{west},{north},{east}"
    q = (
        f'[out:json][timeout:40];(way["highway"]({b});way["waterway"]({b});'
        f'way["natural"="water"]({b});relation["natural"="water"]({b});'
        f'way["water"]({b});relation["water"]({b}););out geom;'
    )
    if c.store.exists(key):
        c.reused += 1
        obj = json.loads(c.store.get_bytes(key))
        return {"key": key, "elements": len(obj["elements"]), "reused": True, "query": q}
    attempts: list[dict[str, Any]] = []
    waited = 0.0
    body = b""
    for attempt in range(3):
        t = time.perf_counter()
        try:
            body = http(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(), timeout=90)
            attempts.append({"ok": True, "s": round(time.perf_counter() - t, 3)})
            break
        except urllib.error.HTTPError as e:
            attempts.append({"http": e.code, "s": round(time.perf_counter() - t, 3)})
            if e.code not in (429, 502, 503, 504) or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError) as e:
            attempts.append({"error": type(e).__name__, "s": round(time.perf_counter() - t, 3)})
            if attempt == 2:
                raise
        time.sleep(5)
        waited += 5
    obj = json.loads(body)
    if obj.get("remark"):
        raise RuntimeError("Overpass incomplete: " + str(obj["remark"]))
    c.store.put_bytes(key, body, "application/json")
    c.fetched += 1
    return {
        "key": key,
        "elements": len(obj["elements"]),
        "osm_base": (obj.get("osm3s") or {}).get("timestamp_osm_base"),
        "attempts": attempts,
        "retry_wait_s": waited,
        "query": q,
    }


SOURCES = (
    ("dem", acq_dem),
    ("worldcover", acq_cover),
    ("canopy", acq_canopy),
    ("sentinel_dry", acq_dry),
    ("sentinel_wet", acq_wet),
    ("osm", acq_osm),
)


LICENCES = {
    "dem": (
        "copernicus-dem-glo30",
        "Copernicus DEM GLO-30 licence",
        "Copernicus DEM GLO-30, DLR e.V. 2010-2014 and Airbus Defence and Space GmbH "
        "2014-2018, provided under COPERNICUS by the European Union and ESA",
    ),
    "worldcover": (
        "esa-worldcover",
        "CC BY 4.0",
        "ESA WorldCover project 2021, ESA WorldCover consortium",
    ),
    "canopy": (
        "meta-wri-canopy-height",
        "CC BY 4.0",
        "Meta and World Resources Institute, global 1 m canopy height map",
    ),
    "sentinel_dry": (
        "sentinel-2-l2a",
        "Copernicus Sentinel data terms",
        "Copernicus Sentinel data",
    ),
    "sentinel_wet": (
        "sentinel-2-l2a",
        "Copernicus Sentinel data terms",
        "Copernicus Sentinel data",
    ),
    "osm": ("openstreetmap", "ODbL 1.0", "OpenStreetMap contributors"),
}


def sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def assemble(
    store: Any,
    manifest: dict[str, Any],
    ext: dict[str, Any],
    crs: str,
    buildings: tuple[Any, ...],
    buildings_checksum: str,
    run_id: str,
    year: int,
    retrieved_at: str,
) -> tuple[Any, tuple[Any, ...], dict[str, Any]]:
    """Terrain and the request's Source records from the acquired files."""
    import numpy as np
    from affine import Affine
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject
    from shapely import make_valid
    from shapely.geometry import LineString, Polygon
    from shapely.ops import polygonize, transform, unary_union

    from gisele.core.pv_siting import Source, Terrain
    from gisele.core.types import RasterWindow
    from gisele.data.pv_siting import (
        RasterAsset,
        SentinelScene,
        dem_screens,
        load_rasters,
        seasonal_composite,
    )

    steps: dict[str, float] = {}
    t = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal t
        now = time.perf_counter()
        steps[name] = round(now - t, 3)
        t = now

    def src(name: str, version: str, keys: list[str], scenes: tuple[str, ...] = ()) -> Source:
        dataset, licence, attribution = LICENCES[name]
        lines = "\n".join(sorted(f"{k}:{sha(store.get_bytes(k))}" for k in keys))
        return Source(
            dataset=dataset,
            version=version,
            checksum=sha(lines.encode()),
            licence=licence,
            attribution=attribution,
            scenes=scenes,
            retrieved_at=retrieved_at,
        )

    def asset(name: str, version: str, key: str, scale: float = 1, offset: float = 0) -> Any:
        dataset, licence, attribution = LICENCES[name]
        return RasterAsset(
            key=key,
            source=Source(
                dataset=dataset,
                version=version,
                checksum=sha(store.get_bytes(key)),
                licence=licence,
                attribution=attribution,
                retrieved_at=retrieved_at,
            ),
            scale=scale,
            offset=offset,
        )

    def merged(name: str, version: str, keys: list[str]) -> Any:
        wins = [load_rasters(store, {name: asset(name, version, k)})[name] for k in keys]
        first = wins[0]
        if all(w.transform == first.transform and w.data.shape == first.data.shape for w in wins):
            data = first.data.copy()
            for w in wins[1:]:
                data = np.where(np.isnan(data), w.data, data)
            return RasterWindow(data, first.transform, first.crs, nodata=None)
        # Tiles of one product whose windows sit on slightly different grids: mosaic by
        # nearest neighbour onto the first tile's lattice over the union of the windows
        # (each pixel keeps a source value; no resolution is added)
        a, _, c, _, e, f = first.transform
        xs, ys = [], []
        for w in wins:
            wa, _, wc, _, we, wf = w.transform
            h, wd = w.data.shape
            xs += [wc, wc + wa * wd]
            ys += [wf, wf + we * h]
        col0 = math.floor((min(xs) - c) / a)
        col1 = math.ceil((max(xs) - c) / a)
        row0 = math.floor((max(ys) - f) / e)
        row1 = math.ceil((min(ys) - f) / e)
        dst_t = Affine(a, 0, c + col0 * a, 0, e, f + row0 * e)
        data = np.full((row1 - row0, col1 - col0), np.nan)
        for w in wins:
            part = np.full(data.shape, np.nan)
            reproject(
                w.data.astype(float),
                part,
                src_transform=Affine(*w.transform),
                src_crs=w.crs,
                src_nodata=np.nan,
                dst_transform=dst_t,
                dst_crs=first.crs,
                dst_nodata=np.nan,
                resampling=Resampling.nearest,
            )
            data = np.where(np.isnan(data), part, data)
        mosaics[name] = {
            "tiles": len(wins),
            "transforms": [list(w.transform) for w in wins],
            "shape": list(data.shape),
        }
        return RasterWindow(data, tuple(dst_t)[:6], first.crs, nodata=None)

    mosaics: dict[str, Any] = {}

    sources: list[Source] = []
    rasters: dict[str, Any] = {}

    # DEM: native geographic windows, bilinear onto a 30 m grid in the run's metric CRS
    dem_keys = [f["key"] for f in manifest["dem"]["files"]]
    dem_version = "GLO-30 COG (copernicus-dem-30m) " + ",".join(
        k.rsplit("/", 1)[-1][:-4] for k in dem_keys
    )
    x0, y0, x1, y1 = ext["dem_metric"]
    x0, y0 = math.floor(x0 / 30) * 30, math.floor(y0 / 30) * 30
    x1, y1 = math.ceil(x1 / 30) * 30, math.ceil(y1 / 30) * 30
    a30 = from_origin(x0, y1, 30, 30)
    dims30 = (round((y1 - y0) / 30), round((x1 - x0) / 30))
    dem = np.full(dims30, np.nan)
    for k in dem_keys:
        w = load_rasters(store, {"dem": asset("dem", dem_version, k)})["dem"]
        part = np.full(dims30, np.nan)
        reproject(
            w.data,
            part,
            src_transform=Affine(*w.transform),
            src_crs=w.crs,
            src_nodata=np.nan,
            dst_transform=a30,
            dst_crs=crs,
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
        dem = np.where(np.isnan(dem), part, dem)
    sources.append(src("dem", dem_version, dem_keys))
    lap("dem_load_reproject")
    rasters.update(dem_screens(RasterWindow(dem, tuple(a30)[:6], crs)))
    lap("dem_screens")

    cover_keys = [f["key"] for f in manifest["worldcover"]["files"]]
    rasters["cover"] = merged("worldcover", "v200 2021", cover_keys)
    sources.append(src("worldcover", "v200 2021", cover_keys))
    lap("worldcover")

    canopy_keys = [f["key"] for f in manifest["canopy"]["files"]]
    canopy_version = "forests/v1/alsgedi_global_v6_float " + ",".join(
        f["quadkey"] for f in manifest["canopy"]["files"]
    )
    rasters["canopy"] = merged("canopy", canopy_version, canopy_keys)
    sources.append(src("canopy", canopy_version, canopy_keys))
    lap("canopy")

    # Sentinel composites on a 10 m grid aligned to the Sentinel-2 10 m lattice
    ax0, ay0, ax1, ay1 = ext["acq_metric"]
    ax0, ay0 = math.floor(ax0 / 10) * 10, math.floor(ay0 / 10) * 10
    ax1, ay1 = math.ceil(ax1 / 10) * 10, math.ceil(ay1 / 10) * 10
    a10 = from_origin(ax0, ay1, 10, 10)
    reference = RasterWindow(
        np.zeros((round((ay1 - ay0) / 10), round((ax1 - ax0) / 10))), tuple(a10)[:6], crs
    )
    selected = {}
    for season, wet in (("sentinel_dry", False), ("sentinel_wet", True)):
        version = "earth-search v1 sentinel-2-l2a"
        scenes = []
        keys = []
        for e in manifest[season]["scenes"]:
            assets = {
                band: asset(season, version, b["key"], b["scale"], b["offset"])
                for band, b in e["bands"].items()
            }
            keys += [b["key"] for b in e["bands"].values()]
            scenes.append(
                SentinelScene(
                    identifier=e["id"],
                    date=e["date"],
                    bands=load_rasters(store, assets),
                    cloud_cover_pct=float(e["cloud_cover_pct"]),
                )
            )
        if not wet and not scenes:
            raise ValueError("no dry-season scene passed the selection")
        if scenes:
            arrays, ids = seasonal_composite(scenes, reference, wet=wet, year=year)
            rasters.update(arrays)
            selected[season] = list(ids)
            sources.append(src(season, version, keys, tuple(ids)))
        else:
            selected[season] = []
        lap(season)

    # OSM roads and water, clipped to the search area plus 50 m
    obj = json.loads(store.get_bytes(manifest["osm"]["key"]))
    roads_ll, water_ll = [], []
    for e in obj["elements"]:
        tags = e.get("tags", {})
        if e["type"] == "way":
            pts = [(p["lon"], p["lat"]) for p in e.get("geometry", [])]
            if len(pts) < 2:
                continue
            line = LineString(pts)
            if "highway" in tags:
                roads_ll.append(line)
            if tags.get("natural") == "water" or "water" in tags:
                if pts[0] == pts[-1] and len(pts) >= 4:
                    water_ll.append(make_valid(Polygon(pts)))
            elif "waterway" in tags:
                water_ll.append(line)
        elif e["type"] == "relation":
            edges = [
                LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                for m in e.get("members", [])
                if m.get("geometry") and m.get("role") != "inner" and len(m["geometry"]) >= 2
            ]
            if edges:
                water_ll.extend(list(polygonize(unary_union(edges))))
    clip = ext["search_area"].buffer(50)
    to_m, to_ll = ext["to_m"], ext["to_ll"]

    def clipped(geoms: list[Any], lines: bool) -> tuple[Any, ...]:
        out: list[Any] = []
        for g in geoms:
            part = transform(to_m, g).intersection(clip)
            if part.is_empty:
                continue
            if lines:
                parts = [p for p in getattr(part, "geoms", [part]) if p.geom_type == "LineString"]
                out.extend(transform(to_ll, p) for p in parts)
            else:
                out.append(transform(to_ll, part))
        return tuple(out)

    roads = clipped(roads_ll, True)
    water = clipped(water_ll, False)
    sources.append(
        Source(
            dataset="openstreetmap",
            version=str(manifest["osm"].get("osm_base")),
            checksum=sha(store.get_bytes(manifest["osm"]["key"])),
            licence=LICENCES["osm"][1],
            attribution=LICENCES["osm"][2],
            retrieved_at=retrieved_at,
        )
    )
    sources.append(
        Source(
            dataset="gisele-run-block2-footprints",
            version=run_id,
            checksum=buildings_checksum,
            licence="per the run's block 2 provenance",
            attribution="the run's own building footprints (geometry only)",
        )
    )
    lap("osm_and_buildings")
    terrain = Terrain(rasters=rasters, buildings=buildings, roads=roads, water=water)
    info = {
        "steps_s": steps,
        "seconds": round(sum(steps.values()), 3),
        "rasters": {
            k: {"shape": list(v.data.shape), "crs": v.crs, "res": abs(v.transform[0])}
            for k, v in sorted(rasters.items())
        },
        "composite_scenes": selected,
        "mosaics": mosaics,
        "roads": len(roads),
        "water": len(water),
        "buildings": len(buildings),
        "osm_ways_highway": len(roads_ll),
        "osm_water_features": len(water_ll),
    }
    return terrain, tuple(sources), info


def acquire(store: Any, ext: dict[str, Any], year: int) -> dict[str, Any]:
    """Every source into `store`; a failed source is recorded and the others carry on.
    Returns each source's record (files, scenes, counts, seconds) and its manifest."""
    sources: dict[str, Any] = {}
    manifest: dict[str, Any] = {}
    for name, fn in SOURCES:
        c = Clipper(store)
        t0 = time.perf_counter()
        try:
            info = fn(c, ext, year)
            rec: dict[str, Any] = {}
        except Exception as e:  # recorded; the caller decides
            info = {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=4)}
            rec = {"error": info["error"]}
        rec.update(
            seconds=round(time.perf_counter() - t0, 3),
            files_fetched=c.fetched,
            files_reused=c.reused,
        )
        sources[name] = rec
        manifest[name] = info
    return {"sources": sources, "manifest": manifest}
