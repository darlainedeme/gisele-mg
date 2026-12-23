"""The national map of the relative wealth index.

The ranks' national table (`gisele.data.ranks`, built once a country) holds every DRE Atlas
settlement of the country with its index, `mean_rwi`, keyed by the settlement's Atlas id, a
geohash. This module serves that table as a map: each settlement's point, decoded from its
geohash, with its index. A read only: no step,
stored output, layer or lock entry moves, and nothing is computed but the decoding.

It is served in both views: what the release view protects is household-level data, and a
settlement's wealth is not.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Sequence
from typing import Any

import numpy as np
import pyarrow as pa

from gisele.api import rwi_credit

RWI_CREDIT = rwi_credit.CREDIT
RWI_DATA_URL = rwi_credit.DATA_URL
CC_BY_NC_URL = rwi_credit.LICENCE_URL

# the answer's form; moved when what the route sends changes, so a browser's copy is let go
FORM = "rwi-map/1"
# a point to 0.01 degree (about 1 km): a national map at panel width draws about 0.02 degree a
# pixel, so nothing is lost, and the answer stays near 1 MB before compression
POINT_DIGITS = 2
INDEX_DIGITS = 2

_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"
_LUT = np.full(128, -1, dtype=np.int16)
for _i, _c in enumerate(_BASE32):
    _LUT[ord(_c)] = _i


def decode(hashes: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
    """Each geohash's cell centre as (lon, lat) arrays; NaN where a hash is empty or holds a
    character outside the geohash alphabet."""
    n = len(hashes)
    lon = np.full(n, np.nan)
    lat = np.full(n, np.nan)
    if n == 0:
        return lon, lat
    width = max(len(h) for h in hashes)
    if width == 0:
        return lon, lat
    chars = np.array([h.lower() for h in hashes], dtype=f"<U{width}").view(np.uint32)
    chars = chars.reshape(n, width)
    codes = np.where(chars < 128, _LUT[np.minimum(chars, 127)], -1)
    # a short hash's padding reads 0, which is not a geohash character: it ends that hash
    length = np.array([len(h) for h in hashes])
    inside = np.arange(width)[None, :] < length[:, None]
    good = (length > 0) & ~np.any(inside & (codes < 0), axis=1)
    lon_lo, lon_hi = np.full(n, -180.0), np.full(n, 180.0)
    lat_lo, lat_hi = np.full(n, -90.0), np.full(n, 90.0)
    even = True
    for j in range(width):
        c = codes[:, j]
        live = inside[:, j] & good
        for bit in (16, 8, 4, 2, 1):
            on = (c & bit) != 0
            if even:
                mid = (lon_lo + lon_hi) / 2
                lon_lo = np.where(live & on, mid, lon_lo)
                lon_hi = np.where(live & ~on, mid, lon_hi)
            else:
                mid = (lat_lo + lat_hi) / 2
                lat_lo = np.where(live & on, mid, lat_lo)
                lat_hi = np.where(live & ~on, mid, lat_hi)
            even = not even
    lon[good] = ((lon_lo + lon_hi) / 2)[good]
    lat[good] = ((lat_lo + lat_hi) / 2)[good]
    return lon, lat


def national(table: pa.Table, version: str, iso3: str) -> dict[str, Any]:
    """The country's settlements as points with their index, poorest first, so a map that
    draws them in order puts the few wealthiest on top."""
    hashes = [str(h) if h is not None else "" for h in table.column("geohash").to_pylist()]
    index = np.array(
        [np.nan if v is None else float(v) for v in table.column("mean_rwi").to_pylist()],
        dtype=float,
    )
    lon, lat = decode(hashes)
    keep = np.isfinite(index) & np.isfinite(lon) & np.isfinite(lat)
    order = np.flatnonzero(keep)[np.argsort(index[keep], kind="stable")]
    shown = np.round(index[order], INDEX_DIGITS)
    return {
        "status": "computed",
        "iso3": iso3,
        "reference_version": version,
        "count": int(order.size),
        "left_out": int(table.num_rows - order.size),
        "lon": np.round(lon[order], POINT_DIGITS).tolist(),
        "lat": np.round(lat[order], POINT_DIGITS).tolist(),
        "rwi": shown.tolist(),
        "range": ({"min": float(shown.min()), "max": float(shown.max())} if order.size else None),
        "source": source(version),
        "credit": RWI_CREDIT,
        "credit_links": {"data": RWI_DATA_URL, "licence": CC_BY_NC_URL},
        "form": FORM,
    }


def source(version: str) -> str:
    """The map's source line: the atlas by its release, as the ranks name it, and how a dot is
    placed."""
    release = next(
        (p.split("=", 1)[1] for p in version.split(";") if p.startswith("dre-atlas-settlements=")),
        None,
    )
    atlas = f"DRE Atlas settlements, {release}" if release else "DRE Atlas settlements"
    return f"{atlas}; each dot at its settlement's own point, to about 1 km"


def unavailable(iso3: str) -> dict[str, Any]:
    """No national table is built for the country: said, with nothing computed."""
    return {
        "status": "unavailable",
        "iso3": iso3,
        "note": f"no reference set is built for {iso3} yet",
        "credit": RWI_CREDIT,
        "credit_links": {"data": RWI_DATA_URL, "licence": CC_BY_NC_URL},
        "form": FORM,
    }


def etag(iso3: str, version: str) -> str:
    """The answer's validator, the same in every container: its country, the table's version
    and the answer's form. Weak, since compression changes the bytes but not the answer."""
    digest = hashlib.sha256(f"{iso3}\n{version}\n{FORM}".encode()).hexdigest()[:16]
    return f'W/"{iso3}-{digest}"'


_BODIES: dict[tuple[str, str], bytes] = {}
_LOCK = threading.Lock()


def body(table: pa.Table, version: str, iso3: str) -> bytes:
    """The answer's bytes, encoded once a process for each table version."""
    key = (iso3, version)
    with _LOCK:
        got = _BODIES.get(key)
    if got is not None:
        return got
    out = json.dumps(national(table, version, iso3), separators=(",", ":")).encode()
    with _LOCK:
        _BODIES[key] = out
    return out
