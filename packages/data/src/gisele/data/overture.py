"""Overture Maps: normalised themes, live reads from S3, per-country extracts.

One normaliser per theme turns Overture's nested schema into flat columns. The
country extract builder and the live reader both call it, so a polygon read
from the Mozambique extract and the same polygon read live from Overture's S3
give identical tables (the property the precompute-versus-live test relies on).

Extracts: per country and theme, one GeoParquet file, Hilbert-sorted with bbox columns, pinned to
the release. Buildings are kept when their centroid lies inside the country's land polygon. Every
other theme keeps features intersecting that polygon buffered by `BORDER_PAD_DEG`, so distances near
the border (roads within the 5 km cap, lines, protected areas) match what a live read around a
border site would see.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.fs as pafs
import pyarrow.parquet as pq
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.data import geoparquet
from gisele.data.sources import OVERTURE_RELEASE, OVERTURE_S3

BORDER_PAD_DEG = 0.05  # about 5.5 km, at least the road-distance cap of the precompute

# Country bounding boxes, padded, for the countries the tool covers. Used to
# narrow the scan before the exact polygon from the divisions theme applies.
COUNTRY_BOUNDS: dict[str, tuple[float, float, float, float]] = {
    "MOZ": (30.0, -27.1, 41.2, -10.2),
    "UGA": (29.4, -1.7, 35.2, 4.4),
    "KEN": (33.8, -4.9, 42.1, 5.2),
    "RWA": (28.7, -2.95, 31.0, -0.9),
    "NGA": (2.5, 4.1, 14.8, 14.0),
}
ISO3_TO_ISO2 = {"MOZ": "MZ", "UGA": "UG", "KEN": "KE", "RWA": "RW", "NGA": "NG", "MWI": "MW"}
ISO2_TO_ISO3 = {v: k for k, v in ISO3_TO_ISO2.items()}


# --------------------------------------------------------------------------- helpers


def _first_of(list_arr: pa.ChunkedArray | pa.Array, field: str | None) -> pa.Array:
    """Value of `field` in the first element of each list (null for empty lists)."""
    arr = list_arr.combine_chunks() if isinstance(list_arr, pa.ChunkedArray) else list_arr
    n = len(arr)
    sliced = pc.list_slice(arr, 0, 1)
    flat = pc.list_flatten(sliced)
    parents = pc.list_parent_indices(sliced).to_numpy()
    values = pc.struct_field(flat, field) if field else flat
    idx = np.full(n, -1, dtype=np.int64)
    idx[parents] = np.arange(len(parents))
    return pc.take(values, pa.array(idx, mask=idx < 0))


def _struct(arr: pa.ChunkedArray, field: str) -> pa.Array:
    return pc.struct_field(arr.combine_chunks(), field)


def _map_get(arr: pa.ChunkedArray, key: str) -> pa.Array:
    return pc.map_lookup(arr.combine_chunks(), pa.scalar(key), "first")


def _bbox_from_overture(bbox: pa.ChunkedArray) -> pa.StructArray:
    b = bbox.combine_chunks()
    return pa.StructArray.from_arrays(
        [pc.struct_field(b, f).cast(pa.float64()) for f in geoparquet.BBOX_FIELDS],
        fields=list(geoparquet.BBOX_TYPE),
    )


def _base(t: pa.Table) -> dict[str, Any]:
    return {
        "id": t.column("id"),
        "geometry": t.column("geometry"),
        "bbox": _bbox_from_overture(t.column("bbox")),
    }


# --------------------------------------------------------------------------- normalisers


def norm_buildings(t: pa.Table) -> pa.Table:
    cols = _base(t)
    cols["subtype"] = t.column("subtype")
    cols["class"] = t.column("class")
    cols["name"] = _struct(t.column("names"), "primary")
    cols["height"] = t.column("height").cast(pa.float64())
    cols["num_floors"] = t.column("num_floors").cast(pa.float64())
    cols["roof_material"] = t.column("roof_material")
    cols["is_underground"] = t.column("is_underground")
    cols["source"] = _first_of(t.column("sources"), "dataset")
    cols["source_confidence"] = _first_of(t.column("sources"), "confidence").cast(pa.float64())
    return pa.table(cols)


def norm_segments(t: pa.Table) -> pa.Table:
    cols = _base(t)
    cols["subtype"] = t.column("subtype")
    cols["class"] = t.column("class")
    cols["subclass"] = t.column("subclass")
    cols["name"] = _struct(t.column("names"), "primary")
    cols["surface"] = _first_of(t.column("road_surface"), "value")
    return pa.table(cols)


def norm_places(t: pa.Table) -> pa.Table:
    cols = _base(t)
    cols["name"] = _struct(t.column("names"), "primary")
    cols["basic_category"] = t.column("basic_category")
    cols["category"] = _struct(t.column("taxonomy"), "primary")
    cols["confidence"] = t.column("confidence").cast(pa.float64())
    cols["operating_status"] = t.column("operating_status")
    cols["source"] = _first_of(t.column("sources"), "dataset")
    return pa.table(cols)


def norm_infrastructure(t: pa.Table) -> pa.Table:
    cols = _base(t)
    cols["subtype"] = t.column("subtype")
    cols["class"] = t.column("class")
    cols["name"] = _struct(t.column("names"), "primary")
    tags = t.column("source_tags")
    for key in ("power", "voltage", "operator", "line", "location", "cables", "frequency"):
        cols[f"tag_{key}"] = _map_get(tags, key)
    return pa.table(cols)


def norm_land_use(t: pa.Table) -> pa.Table:
    cols = _base(t)
    cols["subtype"] = t.column("subtype")
    cols["class"] = t.column("class")
    cols["name"] = _struct(t.column("names"), "primary")
    tags = t.column("source_tags")
    for key in ("boundary", "protect_class", "leisure", "designation", "protection_title"):
        cols[f"tag_{key}"] = _map_get(tags, key)
    return pa.table(cols)


def norm_water(t: pa.Table) -> pa.Table:
    cols = _base(t)
    cols["subtype"] = t.column("subtype")
    cols["class"] = t.column("class")
    cols["name"] = _struct(t.column("names"), "primary")
    cols["is_intermittent"] = t.column("is_intermittent")
    cols["is_salt"] = t.column("is_salt")
    return pa.table(cols)


def norm_division_areas(t: pa.Table) -> pa.Table:
    cols = _base(t)
    for name in (
        "subtype",
        "class",
        "country",
        "region",
        "division_id",
        "is_land",
        "is_territorial",
    ):
        cols[name] = t.column(name)
    cols["admin_level"] = t.column("admin_level").cast(pa.float64())
    cols["name"] = _struct(t.column("names"), "primary")
    return pa.table(cols)


@dataclass(frozen=True)
class Theme:
    name: str
    dataset_id: str
    path: str
    columns: tuple[str, ...]
    normalise: Callable[[pa.Table], pa.Table]
    keep_by_centroid: bool = False
    row_group_size: int = 20_000


THEMES: dict[str, Theme] = {
    t.name: t
    for t in (
        Theme(
            "buildings",
            "overture-buildings",
            "theme=buildings/type=building",
            (
                "id",
                "geometry",
                "bbox",
                "subtype",
                "class",
                "names",
                "height",
                "num_floors",
                "roof_material",
                "is_underground",
                "sources",
            ),
            norm_buildings,
            keep_by_centroid=True,
        ),
        Theme(
            "segments",
            "overture-segments",
            "theme=transportation/type=segment",
            ("id", "geometry", "bbox", "subtype", "class", "subclass", "names", "road_surface"),
            norm_segments,
        ),
        Theme(
            "places",
            "overture-places",
            "theme=places/type=place",
            (
                "id",
                "geometry",
                "bbox",
                "names",
                "basic_category",
                "taxonomy",
                "confidence",
                "operating_status",
                "sources",
            ),
            norm_places,
        ),
        Theme(
            "infrastructure",
            "overture-infrastructure",
            "theme=base/type=infrastructure",
            ("id", "geometry", "bbox", "subtype", "class", "names", "source_tags"),
            norm_infrastructure,
        ),
        Theme(
            "land_use",
            "overture-land-use",
            "theme=base/type=land_use",
            ("id", "geometry", "bbox", "subtype", "class", "names", "source_tags"),
            norm_land_use,
        ),
        Theme(
            "water",
            "overture-water",
            "theme=base/type=water",
            ("id", "geometry", "bbox", "subtype", "class", "names", "is_intermittent", "is_salt"),
            norm_water,
        ),
        Theme(
            "division_areas",
            "overture-division-areas",
            "theme=divisions/type=division_area",
            (
                "id",
                "geometry",
                "bbox",
                "subtype",
                "class",
                "country",
                "region",
                "division_id",
                "is_land",
                "is_territorial",
                "admin_level",
                "names",
            ),
            norm_division_areas,
            row_group_size=2_000,
        ),
    )
}


# --------------------------------------------------------------------------- S3 access


def s3() -> pafs.S3FileSystem:
    """Anonymous access to Overture's bucket, through the HTTPS proxy if one is set."""
    kwargs: dict[str, Any] = {
        "anonymous": True,
        "region": "us-west-2",
        "connect_timeout": 20,
        "request_timeout": 300,
    }
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        from urllib.parse import urlparse

        u = urlparse(proxy)
        kwargs["proxy_options"] = {"scheme": u.scheme or "http", "host": u.hostname, "port": u.port}
    return pafs.S3FileSystem(**kwargs)


_FS: pafs.S3FileSystem | None = None
_FS_LOCK = threading.Lock()


def _fs() -> pafs.S3FileSystem:
    global _FS
    with _FS_LOCK:
        if _FS is None:
            _FS = s3()
        return _FS


def theme_files(theme: Theme, release: str = OVERTURE_RELEASE) -> list[str]:
    infos = _fs().get_file_info(pafs.FileSelector(f"{OVERTURE_S3}/{release}/{theme.path}/"))
    return sorted(i.path for i in infos if i.path.endswith(".parquet"))


def _rowgroup_bounds_overture(md: pq.FileMetaData) -> np.ndarray:
    return geoparquet.row_group_bounds(md)


class RowGroupIndex:
    """Row-group bounding boxes of every file of a theme, built once, cached on disk.

    It lets a live read open only the files and row groups that can hold the
    polygon, instead of every footer of the release (512 for buildings).
    """

    def __init__(self, release: str = OVERTURE_RELEASE, cache_dir: Path | None = None) -> None:
        self.release = release
        self.cache_dir = (
            cache_dir or Path(os.environ.get("GISELE_HOME", "~/.gisele")).expanduser() / "overture"
        )
        self._mem: dict[str, list[tuple[str, int, tuple[float, float, float, float]]]] = {}
        self._lock = threading.Lock()

    def _path(self, theme: Theme) -> Path:
        return self.cache_dir / self.release / f"{theme.name}.rowgroups.json"

    def get(self, theme: Theme) -> list[tuple[str, int, tuple[float, float, float, float]]]:
        with self._lock:
            if theme.name in self._mem:
                return self._mem[theme.name]
            path = self._path(theme)
            if path.exists():
                loaded = [
                    (str(f), int(g), (float(b[0]), float(b[1]), float(b[2]), float(b[3])))
                    for f, g, b in json.loads(path.read_text())
                ]
                self._mem[theme.name] = loaded
                return loaded
        rows = self._build(theme)
        with self._lock:
            self._mem[theme.name] = rows
            path = self._path(theme)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rows))
        return rows

    def _build(self, theme: Theme) -> list[tuple[str, int, tuple[float, float, float, float]]]:
        files = theme_files(theme, self.release)

        def scan(path: str) -> list[tuple[str, int, tuple[float, float, float, float]]]:
            with _fs().open_input_file(path) as fh:
                md = pq.ParquetFile(fh).metadata
            rb = _rowgroup_bounds_overture(md)
            return [(path, g, tuple(float(v) for v in rb[g])) for g in range(md.num_row_groups)]  # type: ignore[misc]

        with ThreadPoolExecutor(16) as ex:
            parts = list(ex.map(scan, files))
        return [r for p in parts for r in p]

    def select(
        self, theme: Theme, bounds: tuple[float, float, float, float]
    ) -> dict[str, list[int]]:
        xmin, ymin, xmax, ymax = bounds
        out: dict[str, list[int]] = {}
        for f, g, (bx0, by0, bx1, by1) in self.get(theme):
            if bx0 <= xmax and bx1 >= xmin and by0 <= ymax and by1 >= ymin:
                out.setdefault(f, []).append(g)
        return out


INDEX = RowGroupIndex()


def read_live(
    theme_name: str,
    bounds: tuple[float, float, float, float],
    release: str = OVERTURE_RELEASE,
    workers: int = 8,
) -> pa.Table:
    """A theme's features whose bbox overlaps `bounds`, read from Overture's S3."""
    theme = THEMES[theme_name]
    index = INDEX if release == OVERTURE_RELEASE else RowGroupIndex(release)
    groups = index.select(theme, bounds)

    def read(item: tuple[str, list[int]]) -> pa.Table:
        path, rgs = item
        with _fs().open_input_file(path) as fh:
            table = pq.ParquetFile(fh, pre_buffer=True).read_row_groups(
                rgs, columns=list(theme.columns)
            )
        return geoparquet.filter_bbox(theme.normalise(table), bounds)

    with ThreadPoolExecutor(max(1, min(workers, len(groups)))) as ex:
        tables = list(ex.map(read, sorted(groups.items())))
    if not tables:
        return empty_table(theme_name)
    return _sorted_by_id(pa.concat_tables(tables, promote_options="default"))


def _sorted_by_id(table: pa.Table) -> pa.Table:
    """Deterministic row order, whatever order files and row groups came in."""
    if table.num_rows == 0:
        return table
    return table.take(pc.sort_indices(table, sort_keys=[("id", "ascending")]))


def empty_table(theme_name: str) -> pa.Table:
    theme = THEMES[theme_name]
    fake = _empty_raw(theme)
    return theme.normalise(fake)


def _empty_raw(theme: Theme) -> pa.Table:
    """An empty table with Overture's raw schema for the theme's columns."""
    path = theme_files(theme)[0]
    with _fs().open_input_file(path) as fh:
        schema = pq.ParquetFile(fh).schema_arrow
    return schema.empty_table().select(list(theme.columns))


# --------------------------------------------------------------------------- extracts


def country_polygon(iso3: str, release: str = OVERTURE_RELEASE) -> tuple[BaseGeometry, pa.Table]:
    """The country's land polygon and all its division areas, from the divisions theme."""
    iso2 = ISO3_TO_ISO2[iso3]
    bounds = COUNTRY_BOUNDS[iso3]
    areas = read_live("division_areas", bounds, release)
    mask = pc.equal(areas.column("country"), iso2)
    areas = areas.filter(mask)
    country = areas.filter(
        pc.and_(
            pc.equal(areas.column("subtype"), "country"), pc.equal(areas.column("class"), "land")
        )
    )
    if country.num_rows == 0:
        raise RuntimeError(f"no land polygon for {iso3} in Overture {release}")
    geoms = shapely.from_wkb(country.column("geometry").to_numpy(zero_copy_only=False))
    return shapely.union_all(geoms), areas


@dataclass
class ExtractStats:
    theme: str
    row_groups: int
    rows_read: int
    rows_kept: int
    seconds: float
    bytes_written: int = 0


def build_theme_extract(
    theme_name: str,
    iso3: str,
    polygon: BaseGeometry,
    out_path: Path,
    release: str = OVERTURE_RELEASE,
    workers: int = 16,
    bounds: tuple[float, float, float, float] | None = None,
    log: Callable[[str], None] = print,
) -> ExtractStats:
    """Read the release around a country, clip to it, Hilbert-sort, write GeoParquet."""
    theme = THEMES[theme_name]
    started = time.perf_counter()
    box = bounds or COUNTRY_BOUNDS[iso3]
    groups = (
        INDEX.select(theme, box)
        if release == OVERTURE_RELEASE
        else RowGroupIndex(release).select(theme, box)
    )
    tasks = [(f, g) for f, gs in sorted(groups.items()) for g in gs]
    clip = polygon if theme.keep_by_centroid else polygon.buffer(BORDER_PAD_DEG, quad_segs=4)
    if bounds is not None:
        clip = shapely.intersection(clip, shapely.box(*bounds))
    # GEOS prepared geometries are not thread-safe: each worker prepares its own copy
    clip_wkb = shapely.to_wkb(clip)
    local = threading.local()

    def thread_clip() -> BaseGeometry:
        g = getattr(local, "clip", None)
        if g is None:
            g = shapely.from_wkb(clip_wkb)
            shapely.prepare(g)
            local.clip = g
        return g

    counts = {"read": 0}
    lock = threading.Lock()

    def work(task: tuple[str, int]) -> pa.Table:
        path, rg = task
        with _fs().open_input_file(path) as fh:
            raw = pq.ParquetFile(fh, pre_buffer=True).read_row_group(
                rg, columns=list(theme.columns)
            )
        t = geoparquet.filter_bbox(theme.normalise(raw), box)
        with lock:
            counts["read"] += raw.num_rows
        if t.num_rows == 0:
            return t
        geoms = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
        mine = thread_clip()
        if theme.keep_by_centroid:
            c = shapely.centroid(geoms)
            keep = shapely.contains_xy(mine, shapely.get_x(c), shapely.get_y(c))
        else:
            keep = shapely.intersects(mine, geoms)
        return t.filter(pa.array(keep))

    kept: list[pa.Table] = []
    done = 0
    with ThreadPoolExecutor(workers) as ex:
        for t in ex.map(work, tasks):
            done += 1
            if t.num_rows:
                kept.append(t)
            if done % 100 == 0:
                log(f"  {theme_name}: {done}/{len(tasks)} row groups")
    table = pa.concat_tables(kept) if kept else empty_table(theme_name)
    # drop duplicates that can appear when a feature spans two files
    if table.num_rows:
        ids = table.column("id").to_numpy(zero_copy_only=False)
        _, first = np.unique(ids, return_index=True)
        if len(first) != table.num_rows:
            table = geoparquet.take(table, pa.array(np.sort(first)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    geoparquet.write(
        table,
        out_path,
        row_group_size=theme.row_group_size,
        extent=COUNTRY_BOUNDS[iso3],
        metadata={
            "gisele:overture_release": release,
            "gisele:iso3": iso3,
            "gisele:theme": theme_name,
        },
    )
    return ExtractStats(
        theme=theme_name,
        row_groups=len(tasks),
        rows_read=counts["read"],
        rows_kept=table.num_rows,
        seconds=round(time.perf_counter() - started, 1),
        bytes_written=out_path.stat().st_size,
    )


def extract_filename(theme_name: str) -> str:
    return f"{theme_name}.parquet"


def extract_theme_names() -> Sequence[str]:
    return tuple(THEMES)
