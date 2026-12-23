"""Admin boundaries for the ranks: geoBoundaries' gbOpen release, admin 1 to 3 per country,
mirrored to the public bucket in its own catalogue namespace, outside every run's catalogue digest
(as the dated grid plans are, `grid_planned`), so publishing a boundary moves no run's key.

Why geoBoundaries: openly licensed (gbOpen is CC BY 4.0 for most countries, each boundary's licence
recorded as its metadata states it) and redistributable in a public tool, where GADM's terms are
not. The DRE Atlas's own admin names come from geoBoundaries' composite (CGAZ), so a site placed by
these polygons and a settlement placed by the Atlas's names speak of the same units at admin 1 and
2.

The source, as geoBoundaries publishes it:

- the API, `https://www.geoboundaries.org/api/current/gbOpen/{ISO3}/{ADM1|ADM2|ADM3}/`, one
  JSON object a boundary: `boundaryID`, `boundaryName`, `boundaryISO`, `boundaryType`,
  `boundaryLicense`, `licenseSource`, `boundarySource`, `buildDate`, `sourceDataUpdateDate`,
  `admUnitCount`, `gjDownloadURL`, ...; a level the release lacks answers 404;
- `gjDownloadURL`, `https://github.com/wmgeolab/geoBoundaries/raw/<commit>/releaseData/gbOpen/
  {ISO3}/{ADM}/geoBoundaries-{ISO3}-{ADM}.geojson`, a FeatureCollection whose features carry
  `shapeName`, `shapeISO`, `shapeID`, `shapeGroup` and `shapeType`, and no parent's id.

A unit's parents are found here: the admin 1 and admin 2 polygons that hold its
representative point. The mirror's version is the release commit the download links name.

The fetching is injected (`GetJson`, `GetBytes`), so tests run on fixtures and the first real fetch
is `scripts/boundaries_mirror.py` once the hosts are allowed.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.types import Mode
from gisele.data import geoparquet, layout
from gisele.data.adapters import MEMO
from gisele.data.catalogue import Catalogue, CatalogueEntry, now_iso
from gisele.data.storage import NotFound, ObjectStore, StoreError

NAMESPACE = "catalogue-boundaries-v1"
DATASET = "geoboundaries-adm"
API = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{adm}/"
HOMEPAGE = "https://www.geoboundaries.org"
LEVELS = ("ADM1", "ADM2", "ADM3")
LEVEL_KEY = {"ADM1": "admin1", "ADM2": "admin2", "ADM3": "admin3"}
ATTRIBUTION = (
    "geoBoundaries (William & Mary geoLab), Runfola et al. 2020, PLoS ONE 15(4): e0231866; "
    "each boundary's own source as its metadata names it"
)
COMMIT = re.compile(r"/raw/([0-9a-f]{7,40})/")

GetJson = Callable[[str], Any]
GetBytes = Callable[[str], bytes]


class Missing(LookupError):
    """A level the release does not have for the country (the API's 404)."""


def meta_url(iso3: str, adm: str) -> str:
    return API.format(iso3=iso3.upper(), adm=adm)


RAW = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/raw/([^/]+)/(.+)$")


def lfs_url(url: str) -> str:
    """The release file's address on GitHub's LFS host, `media.githubusercontent.com`: the API's
    links (`github.com/<owner>/<repo>/raw/<commit>/<path>`) redirect there, since the GeoJSONs are
    stored with Git LFS. Any other address is returned as it is."""
    m = RAW.match(url or "")
    if m is None:
        return url
    owner, repo, commit, path = m.groups()
    return f"https://media.githubusercontent.com/media/{owner}/{repo}/{commit}/{path}"


def commit_of(url: str) -> str | None:
    m = COMMIT.search(url or "")
    return m.group(1) if m else None


def _meta(raw: Any) -> dict[str, Any]:
    """The API answers one object, or a list of one for some clients."""
    if isinstance(raw, list):
        raw = raw[0] if raw else {}
    if not isinstance(raw, dict) or not raw.get("gjDownloadURL"):
        raise Missing("no boundary in the answer")
    return raw


def _features(geojson: bytes) -> tuple[np.ndarray, list[dict[str, Any]]]:
    fc = json.loads(geojson)
    geoms, props = [], []
    for f in fc.get("features") or []:
        if f.get("geometry") is None:
            continue
        g = shapely.make_valid(shapely.geometry.shape(f["geometry"]))
        if g.is_empty:
            continue
        geoms.append(g)
        props.append(f.get("properties") or {})
    return np.array(geoms, dtype=object), props


def _holder(points: np.ndarray, polys: np.ndarray) -> np.ndarray:
    """For each point, the index of the polygon that holds it, else the nearest's (a point
    on a coastline's sliver); -1 with no polygon."""
    out = np.full(len(points), -1, dtype=np.int64)
    if not len(polys) or not len(points):
        return out
    tree = shapely.STRtree(polys)
    pi, gi = tree.query(points, predicate="within")
    out[pi[::-1]] = gi[::-1]  # the first holder wins where two overlap
    lost = np.flatnonzero(out < 0)
    if len(lost):
        _li, near = tree.query_nearest(points[lost], all_matches=False)
        out[lost] = near
    return out


def build(
    iso3: str, levels: Mapping[str, tuple[Mapping[str, Any], bytes]]
) -> tuple[pa.Table, list[dict[str, Any]]]:
    """One table of every unit at every level held, with its parents' ids and names, and
    the per-level record of what was read (id, licence, source, dates, commit, url)."""
    rows: dict[str, list[Any]] = {
        k: []
        for k in (
            "level",
            "id",
            "name",
            "iso",
            "admin1_id",
            "admin1",
            "admin2_id",
            "admin2",
            "geometry",
        )
    }
    record: list[dict[str, Any]] = []
    parents: dict[str, tuple[np.ndarray, list[dict[str, Any]]]] = {}
    for adm in LEVELS:
        if adm not in levels:
            continue
        meta, data = levels[adm]
        geoms, props = _features(data)
        parents[adm] = (geoms, props)
        record.append(
            {
                "level": LEVEL_KEY[adm],
                "boundary_id": meta.get("boundaryID"),
                "units": len(geoms),
                "licence": meta.get("boundaryLicense"),
                "licence_source": meta.get("licenseSource"),
                "source": meta.get("boundarySource"),
                "source_updated": meta.get("sourceDataUpdateDate"),
                "built": meta.get("buildDate"),
                "commit": commit_of(str(meta.get("gjDownloadURL") or "")),
                "url": meta.get("gjDownloadURL"),
                "fetched_from": meta.get("fetchedFrom"),
            }
        )
        reps = shapely.point_on_surface(geoms) if len(geoms) else np.array([], dtype=object)
        up: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for parent in ("ADM1", "ADM2"):
            if parent in parents and LEVELS.index(parent) < LEVELS.index(adm):
                pg, pp = parents[parent]
                idx = _holder(reps, pg)
                ids = np.array(
                    [pp[i].get("shapeID") if i >= 0 else None for i in idx], dtype=object
                )
                names = np.array(
                    [pp[i].get("shapeName") if i >= 0 else None for i in idx], dtype=object
                )
                up[parent] = (ids, names)
        for i, (g, p) in enumerate(zip(geoms, props, strict=True)):
            rows["level"].append(LEVEL_KEY[adm])
            rows["id"].append(str(p.get("shapeID") or f"{iso3}-{adm}-{i}"))
            rows["name"].append(p.get("shapeName"))
            rows["iso"].append(p.get("shapeISO"))
            for parent, key in (("ADM1", "admin1"), ("ADM2", "admin2")):
                if adm == parent:
                    rows[f"{key}_id"].append(rows["id"][-1])
                    rows[key].append(p.get("shapeName"))
                elif parent in up:
                    rows[f"{key}_id"].append(up[parent][0][i])
                    rows[key].append(up[parent][1][i])
                else:
                    rows[f"{key}_id"].append(None)
                    rows[key].append(None)
            rows["geometry"].append(shapely.to_wkb(g))
    table = pa.table(
        {
            **{
                k: pa.array([None if v is None else str(v) for v in rows[k]], pa.string())
                for k in rows
                if k != "geometry"
            },
            "geometry": pa.array(rows["geometry"], pa.binary()),
        }
    )
    geoms = shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))
    return table.append_column("bbox", geoparquet.bbox_array(geoms)), record


def fetch_levels(
    iso3: str, get_json: GetJson, get_bytes: GetBytes
) -> tuple[dict[str, tuple[dict[str, Any], bytes]], list[dict[str, str]]]:
    """Each level's metadata and GeoJSON from the release; a level it lacks is named."""
    got: dict[str, tuple[dict[str, Any], bytes]] = {}
    missing: list[dict[str, str]] = []
    for adm in LEVELS:
        try:
            meta = _meta(get_json(meta_url(iso3, adm)))
        except Missing as exc:
            missing.append({"level": LEVEL_KEY[adm], "why": str(exc)})
            continue
        url = lfs_url(str(meta["gjDownloadURL"]))
        got[adm] = ({**meta, "fetchedFrom": url}, get_bytes(url))
    return got, missing


def version_of(record: Sequence[Mapping[str, Any]]) -> str:
    """The mirror's version: the release commit its levels came from."""
    commits = sorted({str(r["commit"]) for r in record if r.get("commit")})
    return "gbopen-" + ("+".join(c[:7] for c in commits) if commits else "unknown")


def load_catalogue(store: ObjectStore | None) -> Catalogue:
    if store is None:
        return Catalogue()
    try:
        data = store.get_bytes(f"{NAMESPACE}/index.parquet")
    except (NotFound, StoreError):
        return Catalogue()
    entries = []
    for row in pq.read_table(pa.BufferReader(data)).to_pylist():
        row["bbox"] = tuple(row["bbox"]) if row.get("bbox") else None
        row["extra"] = json.loads(row.pop("extra_json", None) or "{}")
        entries.append(CatalogueEntry(**{k: v for k, v in row.items() if v is not None}))
    return Catalogue(entries)


def publish(store: ObjectStore, entry: CatalogueEntry) -> None:
    """Write only the boundaries namespace's index and entry."""
    cat = load_catalogue(store)
    cat.add(entry)
    key = f"{NAMESPACE}/{entry.dataset_id}/{entry.version}-{entry.iso3}.json"
    store.put_bytes(
        key, json.dumps(entry.stac(), indent=2, sort_keys=True).encode(), "application/json"
    )
    sink = pa.BufferOutputStream()
    pq.write_table(cat.index_table(), sink, compression="zstd")
    store.put_bytes(
        f"{NAMESPACE}/index.parquet", sink.getvalue().to_pybytes(), "application/octet-stream"
    )
    with MEMO._lock:
        for k in [k for k in MEMO._data if k and k[0] in ("boundaries-catalogue", "boundaries")]:
            MEMO._data.pop(k, None)


def run(public: ObjectStore, iso3: str, get_json: GetJson, get_bytes: GetBytes) -> CatalogueEntry:
    """Mirror a country's admin 1 to 3: fetch, join the parents, write the GeoParquet to
    the public bucket and publish it in the boundaries namespace."""
    import hashlib

    iso3 = iso3.upper()
    levels, missing = fetch_levels(iso3, get_json, get_bytes)
    if not levels:
        raise Missing(f"geoBoundaries' gbOpen has no level for {iso3}")
    table, record = build(iso3, levels)
    version = version_of(record)
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    data = sink.getvalue()
    key = layout.extract(iso3, DATASET, version, "admin.parquet")
    public.put_bytes(key, data, "application/vnd.apache.parquet")
    geoms = shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))
    w, s, e, n = (float(v) for v in shapely.total_bounds(geoms))
    licences = sorted({str(r.get("licence")) for r in record if r.get("licence")})
    entry = CatalogueEntry(
        dataset_id=DATASET,
        version=version,
        iso3=iso3,
        released=max((str(r.get("built") or "") for r in record), default=None) or None,
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=public.uri(key),
        format="geoparquet",
        crs="EPSG:4326",
        bbox=(w, s, e, n),
        licence="; ".join(licences) or "see each level",
        attribution=ATTRIBUTION,
        checksum=f"sha256:{hashlib.sha256(data).hexdigest()}",
        size_bytes=len(data),
        extra={"levels": record, "missing": missing, "homepage": HOMEPAGE},
    )
    publish(public, entry)
    return entry


def load(store: ObjectStore | None, iso3: str) -> tuple[pa.Table, CatalogueEntry] | None:
    """A country's mirrored boundaries and their entry, read once a process; None where
    none is mirrored."""
    if store is None:
        return None
    cat: Catalogue = MEMO.get(
        ("boundaries-catalogue", store.uri("")), lambda: load_catalogue(store)
    )
    entry = cat.current(DATASET, iso3.upper())
    if entry is None:
        return None
    from gisele.data.adapters import _key_of

    table: pa.Table = MEMO.get(
        ("boundaries", store.uri(""), iso3.upper(), entry.version),
        lambda: geoparquet.read_all(store, _key_of(store, entry.uri)),
    )
    return table, entry


def locate(
    table: pa.Table, lon: np.ndarray, lat: np.ndarray, level: str
) -> list[dict[str, Any] | None]:
    """For each point, the unit of `level` ("admin1" to "admin3") that holds it, with its
    id, name and parents; None where no unit of that level holds it."""
    pick = np.flatnonzero(np.asarray(table.column("level").to_pylist(), dtype=object) == level)
    if not len(pick):
        return [None] * len(lon)
    sub = table.take(pa.array(pick))
    polys = shapely.from_wkb(sub.column("geometry").to_numpy(zero_copy_only=False))
    pts = np.asarray(
        [shapely.Point(float(x), float(y)) for x, y in zip(lon, lat, strict=True)], dtype=object
    )
    tree = shapely.STRtree(polys)
    pi, gi = tree.query(pts, predicate="within")
    holder = np.full(len(pts), -1, dtype=np.int64)
    holder[pi[::-1]] = gi[::-1]
    cols = {
        k: sub.column(k).to_pylist()
        for k in ("id", "name", "admin1_id", "admin1", "admin2_id", "admin2")
    }
    return [None if h < 0 else {k: v[h] for k, v in cols.items()} for h in holder]
