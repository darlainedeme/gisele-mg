"""The satellite basemap through this domain.

MapTiler's plain satellite imagery, the satellite-v2 raster tiles (no labels, not
the Satellite Hybrid map), served by the first-party route /api/basemap/satellite,
so the key never reaches the browser and a corporate network only sees this domain.

- The key comes from the environment only (SATELLITE_TILES_KEY). It is never logged, returned or
written: upstream
  failures are reported by status or exception type, never with the request URL,
  and the httpx request log (which prints URLs) is kept below INFO.
- Every MapTiler request carries the User-Agent the key is restricted to.
- Tiles are kept in memory and in the run store, one copy per tile per calendar
  month, so a tile costs one request a month at most against the plan's limit; the
  browser may keep a tile for a day.
- The TileJSON this route returns is built from a whitelist of MapTiler's fields,
  with the tile URLs pointing here and MapTiler's own attribution.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
from typing import Any

import httpx

KEY_ENV = "SATELLITE_TILES_KEY"
USER_AGENT = "gisele-l-tileproxy"
TILESET = "satellite-v2"
UPSTREAM = f"https://api.maptiler.com/tiles/{TILESET}"
ROUTE = "/api/basemap/satellite"
MAX_ZOOM = 20
ATTRIBUTION = (
    '<a href="https://www.maptiler.com/copyright/" target="_blank">&copy; MapTiler</a> '
    '<a href="https://www.openstreetmap.org/copyright" target="_blank">'
    "&copy; OpenStreetMap contributors</a>"
)

# httpx logs every request's full URL at INFO, which would include the key
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


class NotConfigured(Exception):
    """No key in this server's environment."""


class Upstream(Exception):
    """MapTiler did not give a tile; `why` never holds the request URL."""

    def __init__(self, status: int | None, why: str) -> None:
        super().__init__(why)
        self.status = status
        self.why = why


def configured() -> bool:
    return bool(os.environ.get(KEY_ENV))


_client: httpx.Client | None = None
_lock = threading.Lock()


def _http() -> httpx.Client:
    global _client
    with _lock:
        if _client is None:
            _client = httpx.Client(
                timeout=15.0, headers={"User-Agent": USER_AGENT}, follow_redirects=False
            )
        return _client


def _fetch(path: str) -> tuple[int, bytes, str]:
    """One MapTiler request, the key as its query parameter; errors carry no URL."""
    key = os.environ.get(KEY_ENV)
    if not key:
        raise NotConfigured
    try:
        resp = _http().get(
            f"{UPSTREAM}/{path}", params={"key": key}, headers={"User-Agent": USER_AGENT}
        )
        status, body = resp.status_code, resp.content
        media = resp.headers.get("content-type", "application/octet-stream").split(";")[0]
    except Exception as exc:  # the exception's text may hold the URL: its type only
        raise Upstream(None, f"no answer ({type(exc).__name__})") from None
    return status, body, media


def valid(z: int, x: int, y: int) -> bool:
    return 0 <= z <= MAX_ZOOM and 0 <= x < 2**z and 0 <= y < 2**z


def _store_key(z: int, x: int, y: int) -> str:
    month = time.strftime("%Y%m", time.gmtime())
    return f"cache/basemap/{TILESET}/{month}/{z}/{x}/{y}.jpg"


def tile(z: int, x: int, y: int, memory: Any, store: Any) -> tuple[bytes, str]:
    """A tile from memory, else the run store (this month's copy), else MapTiler."""
    key = f"{z}/{x}/{y}"
    hit = memory.get(key) if memory is not None else None
    if hit is not None:
        return hit  # type: ignore[no-any-return]
    skey = _store_key(z, x, y)
    if store is not None:
        try:
            hit = (store.get_bytes(skey), "image/jpeg")
        except Exception:
            hit = None
        if hit is not None:
            if memory is not None:
                memory.put(key, hit)
            return hit
    status, body, media = _fetch(f"{z}/{x}/{y}.jpg")
    if status in (204, 404):
        raise Upstream(404, "no tile there")
    if status != 200:
        raise Upstream(status, f"answered {status}")
    if not media.startswith("image/"):
        raise Upstream(502, f"answered {media}, not an image")
    hit = (body, media)
    if memory is not None:
        memory.put(key, hit)
    if store is not None:
        with contextlib.suppress(Exception):  # the cache is an economy, never a failure
            store.put_bytes(skey, body, media)
    return hit


def jpeg_size(body: bytes) -> tuple[int, int] | None:
    """(width, height) from a JPEG's start-of-frame marker."""
    i = 2
    while i + 9 < len(body):
        if body[i] != 0xFF:
            return None
        marker = body[i + 1]
        length = int.from_bytes(body[i + 2 : i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3):
            h = int.from_bytes(body[i + 5 : i + 7], "big")
            w = int.from_bytes(body[i + 7 : i + 9], "big")
            return w, h
        i += 2 + length
    return None


_meta: dict[str, Any] = {}


def tilejson(base: str, memory: Any, store: Any) -> dict[str, Any]:
    """This route's TileJSON: MapTiler's zooms, bounds and attribution (a whitelist,
    so nothing of the key can come through), the tile size read from a tile, and
    tiles served here."""
    if not _meta:
        meta: dict[str, Any] = {}
        try:
            status, body, _ = _fetch("tiles.json")
            if status == 200:
                meta = json.loads(body)
        except (Upstream, ValueError):
            meta = {}
        key = os.environ.get(KEY_ENV) or ""
        attribution = meta.get("attribution")
        if not isinstance(attribution, str) or not attribution or (key and key in attribution):
            attribution = ATTRIBUTION
        size = None
        try:
            size = jpeg_size(tile(0, 0, 0, memory, store)[0])
        except Upstream:
            size = None
        out = {
            "minzoom": int(meta.get("minzoom", 0)),
            "maxzoom": min(int(meta.get("maxzoom", MAX_ZOOM)), MAX_ZOOM),
            "bounds": [float(v) for v in meta.get("bounds", [-180, -85.0511, 180, 85.0511])][:4],
            "attribution": attribution,
            "tileSize": int(size[0]) if size else 512,
        }
        if meta:  # keep only what came from MapTiler; retry the defaults later
            _meta.update(out)
        else:
            return _document(base, out)
    return _document(base, _meta)


def _document(base: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "tilejson": "2.2.0",
        "name": "Satellite (MapTiler)",
        "scheme": "xyz",
        "format": "jpg",
        "tiles": [f"{base}{ROUTE}/{{z}}/{{x}}/{{y}}.jpg"],
        **meta,
    }
