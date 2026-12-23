"""A pointer file names the current build, so a run reads one object. Comparative context only: no
step reads any of it.
"""

from __future__ import annotations

import hashlib
import io
import json
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core import dre as cd
from gisele.core import ranks as cr
from gisele.core.types import AOI
from gisele.data import adapters, boundaries, layout
from gisele.data.adapters import MEMO, DataContext
from gisele.data.compare import REFERENCE_ID as COMPARE_ID
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.storage import NotFound, ObjectStore, StoreError

REFERENCE_ID = "ranks-reference"
ID_COLUMNS = ("geohash", "village_name", "admin_cgaz_1", "admin_cgaz_2")
ATLAS_COLUMNS = tuple(i.column for i in cr.INDICATORS if i.column != "lit_share")
# a site holds a settlement when at least half of the settlement's outline lies inside it
HOLDS_SHARE = 0.5
# The condition 2: the wealth index keeps its licence's terms
RWI_TERMS = "relative wealth index by Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)"


def _prefix(iso3: str) -> str:
    return f"{layout.CACHE}/reference/{REFERENCE_ID}/{iso3.upper()}"


def pointer_key(iso3: str) -> str:
    return f"{_prefix(iso3)}/current.json"


def table_key(iso3: str, version: str) -> str:
    digest = hashlib.sha256(version.encode()).hexdigest()[:16]
    return f"{_prefix(iso3)}/{digest}.parquet"


def _aoi(poly: BaseGeometry, iso3: str) -> AOI:
    return AOI(
        geometry=shapely.geometry.mapping(poly),
        buffer_m=0.0,
        crs="EPSG:4326",
        iso3=iso3,
        hash="ranks",
    )


def _floats(col: Any) -> np.ndarray:
    return np.array([np.nan if v is None else float(v) for v in col], dtype=np.float64)


def lit_shares(private: ObjectStore, iso3: str) -> tuple[dict[str, float], str]:
    """Each settlement's lit share from the stored table, by geohash, and the file it
    came from ("none" where the table is not built for the country)."""
    prefix = f"{layout.CACHE}/reference/{COMPARE_ID}/{iso3.upper()}/"
    keys = sorted(k for k in private.list(prefix) if k.endswith(".parquet"))
    if not keys:
        return {}, "none"
    # one build per layer version; the latest name wins where an older build remains
    key = keys[-1]
    t = pq.read_table(io.BytesIO(private.get_bytes(key)), columns=["geohash", "lit_share"])
    shares = {
        str(g): float(v)
        for g, v in zip(
            t.column("geohash").to_pylist(), t.column("lit_share").to_pylist(), strict=True
        )
        if v is not None
    }
    return shares, key.rsplit("/", 1)[-1]


def build(ctx: DataContext, private: ObjectStore, iso3: str) -> tuple[pa.Table, str]:
    """The country's reference table and its version: the Atlas release's settlements with the
    ranked figures, sorted by geohash."""
    iso3 = iso3.upper()
    entry = ctx.entry("dre-atlas-settlements", iso3)
    bounds = COUNTRY_BOUNDS.get(iso3)
    if entry is None or bounds is None:
        raise RuntimeError(f"no DRE Atlas extract for {iso3}")
    fs = adapters.DRE_SETTLEMENTS.fetch(ctx, _aoi(shapely.box(*bounds), iso3)).payload
    shares, compare_file = lit_shares(private, iso3)
    cols: dict[str, Any] = {
        k: pa.array([None if v is None else str(v) for v in fs.column(k)], pa.string())
        for k in ID_COLUMNS
    }
    for k in ATLAS_COLUMNS:
        v = _floats(fs.column(k)) if k in fs.columns else np.full(len(fs), np.nan)
        # a release's no-data fill is no value, never a figure to rank (Rwanda's PV yield)
        if k in cd.NODATA:
            v[v == cd.NODATA[k]] = np.nan
        cols[k] = pa.array(v, pa.float64())
    ids = [str(g) for g in fs.column("geohash")]
    cols["lit_share"] = pa.array([shares.get(g, np.nan) for g in ids], pa.float64())
    # admin 3 from geoBoundaries' polygons where they are mirrored: each settlement placed by
    # its point, so the site, placed as its settlement, falls in the same unit (like for like)
    adm = boundaries.load(ctx.public, iso3)
    adm_version = "none"
    if adm is not None:
        btable, bentry = adm
        lon, lat = _points(fs)
        hits = boundaries.locate(btable, lon, lat, "admin3")
        cols["admin3_id"] = pa.array([h["id"] if h else None for h in hits], pa.string())
        cols["admin3"] = pa.array([h["name"] if h else None for h in hits], pa.string())
        adm_version = bentry.version
    table = pa.table(cols)
    table = table.take(pc.sort_indices(table, sort_keys=[("geohash", "ascending")]))
    fills = ",".join(f"{k}:{v:g}" for k, v in sorted(cd.NODATA.items()))
    version = (
        f"{cr.CODE_VERSION};dre-atlas-settlements={entry.version};fills={fills}"
        f";lit={compare_file};admin={adm_version}"
    )
    return table, version


def _points(fs: Any) -> tuple[np.ndarray, np.ndarray]:
    """A settlement's point: the release's own, else its outline's centroid (as `/dre`)."""
    if "lon" in fs.columns and "lat" in fs.columns:
        return _floats(fs.column("lon")), _floats(fs.column("lat"))
    c = shapely.centroid(np.asarray(fs.geometry, dtype=object))
    return np.asarray(shapely.get_x(c), dtype=float), np.asarray(shapely.get_y(c), dtype=float)


def write(private: ObjectStore, iso3: str, table: pa.Table, version: str) -> str:
    """Store the table and point the country's current build at it."""
    key = table_key(iso3, version)
    sink = io.BytesIO()
    meta = {b"gisele:version": version.encode(), b"gisele:code": cr.CODE_VERSION.encode()}
    pq.write_table(table.replace_schema_metadata(meta), sink, compression="zstd")
    private.put_bytes(key, sink.getvalue(), "application/vnd.apache.parquet")
    pointer = {"key": key, "version": version, "rows": table.num_rows}
    private.put_bytes(pointer_key(iso3), json.dumps(pointer).encode(), "application/json")
    with MEMO._lock:
        MEMO._data.pop(("ranks-reference", private.uri(""), iso3.upper()), None)
    return key


def load(private: ObjectStore, iso3: str) -> tuple[pa.Table, str] | None:
    """The country's current reference table and its version, read once a process; None
    where none is built, or where the store did not answer (`reference` tells the two apart)."""
    return reference(private, iso3)[0]


def reference(private: ObjectStore, iso3: str) -> tuple[tuple[pa.Table, str] | None, bool]:
    """The country's reference table and its version, or None where none is built, and whether the
    store failed to answer. "None built" is a settled answer that a kept report may hold; a failed
    read is not, so only it keeps the report from being kept."""

    def read() -> tuple[pa.Table, str] | None:
        try:
            pointer = json.loads(private.get_bytes(pointer_key(iso3)))
            data = private.get_bytes(str(pointer["key"]))
        except (NotFound, ValueError, KeyError):
            return None
        return pq.read_table(io.BytesIO(data)), str(pointer["version"])

    # a store that fails is not "none built": nothing is kept for the process, so the next read
    # tries again
    try:
        got: tuple[pa.Table, str] | None = MEMO.get(
            ("ranks-reference", private.uri(""), iso3.upper()), read
        )
    except StoreError:
        return None, True
    return got, False


def holdings(ctx: DataContext, iso3: str, poly: BaseGeometry) -> list[dict[str, Any]]:
    """Every Atlas settlement the site holds (at least half of its outline inside), with its
    share inside and its population, most populous first, ties to the larger share."""
    fs = adapters.DRE_SETTLEMENTS.fetch(ctx, _aoi(poly, iso3)).payload
    out: list[dict[str, Any]] = []
    for i, g in enumerate(fs.geometry):
        if g is None or g.is_empty or not g.intersects(poly):
            continue
        area = float(g.area)
        share = float(shapely.intersection(g, poly).area) / area if area > 0 else 0.0
        if share < HOLDS_SHARE:
            continue
        pop = fs.column("population")[i] if "population" in fs.columns else None
        out.append({"i": i, "share": share, "people": float(pop or 0.0), "fs": fs})
    out.sort(key=lambda h: (-h["people"], -h["share"], str(h["fs"].column("geohash")[h["i"]])))
    return out


def held_settlement(
    ctx: DataContext, iso3: str, poly: BaseGeometry, dre_id: str | None = None
) -> dict[str, Any] | None:
    """The Atlas settlement a site is placed as: the one it was made from (an Atlas entry), else the
    most populous of those it holds, at least half of each outline inside it. It always says how
    many the site holds (`holds`), so the page can say "your area holds N Atlas settlements; the
    ranks describe the largest". None where the site holds no settlement and was not made from
    one."""
    held = holdings(ctx, iso3, poly)
    pick: tuple[Any, int, float] | None = None
    if dre_id is not None:
        whole = adapters.DRE_SETTLEMENTS.fetch(ctx, _aoi(poly, iso3)).payload
        for i, g in enumerate(whole.geometry):
            if g is not None and not g.is_empty and str(whole.column("geohash")[i]) == dre_id:
                pick = (whole, i, 1.0)
                break
    elif held:
        pick = (held[0]["fs"], held[0]["i"], held[0]["share"])
    if pick is None:
        return None
    fs, i, share = pick

    def name(col: str) -> str | None:
        v = fs.column(col)[i] if col in fs.columns else None
        return None if v is None or str(v) in ("", "None", "nan") else str(v)

    return {
        "dre_id": str(fs.column("geohash")[i]),
        "name": name("village_name"),
        "admin1": name("admin_cgaz_1"),
        "admin2": name("admin_cgaz_2"),
        "inside_share": round(share, 4),
        "holds": len(held),
        "rule": "the Atlas entry the site was made from"
        if dre_id is not None
        else "the most populous Atlas settlement at least half inside the site",
    }


def site_ranks(
    table: pa.Table, version: str, held: dict[str, Any], release: str | None
) -> dict[str, Any]:
    """The site's placings, read from its settlement's own row of the reference table, so
    site and set share one source and one release (like for like)."""
    ids = np.asarray(table.column("geohash").to_pylist(), dtype=object)
    hit = np.flatnonzero(ids == held["dre_id"])
    columns = {c: _floats(table.column(c).to_pylist()) for c in (*ATLAS_COLUMNS, "lit_share")}
    site: dict[str, float | None] = {}
    if len(hit):
        for c, v in columns.items():
            x = float(v[int(hit[0])])
            site[c] = x if np.isfinite(x) else None
    admin3 = table.column("admin3_id").to_pylist() if "admin3_id" in table.column_names else None
    unit3 = None
    if admin3 is not None and len(hit):
        row = int(hit[0])
        unit3 = (admin3[row], table.column("admin3").to_pylist()[row])
        held["admin3_id"], held["admin3"] = unit3
    placed = cr.placings(
        site,
        columns,
        table.column("admin_cgaz_1").to_pylist(),
        table.column("admin_cgaz_2").to_pylist(),
        held.get("admin1"),
        held.get("admin2"),
        "DRE Atlas settlements",
        admin3,
        unit3,
    )
    atlas = f"DRE Atlas settlements, {release}" if release else "DRE Atlas settlements"
    name = held.get("name") or held["dre_id"]
    for key, ind in placed.items():
        ind["source"] = (
            "HREA over each settlement's outline"
            if key == "lit_share"
            else f"{atlas}; {RWI_TERMS}"
            if key == "rwi"
            else atlas
        )
        # The condition 1: the figure ranked is the Atlas's for the settlement, which the page shows
        # beside the tool's own, saying which is which
        ind["figure_of"] = (
            f"{name} as the night-light reading measures it"
            if key == "lit_share"
            else f"{name} as the DRE Atlas counts it"
        )
    return {"reference_version": version, "indicators": placed}
