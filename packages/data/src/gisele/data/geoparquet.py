"""GeoParquet: write Hilbert-sorted files with bbox columns, read by bounding box.

Files follow GeoParquet 1.1: WKB geometry, a `bbox` struct column declared as the
covering, `geo` metadata. Rows are sorted along a Hilbert curve so neighbours
share row groups, and a village-sized query touches one or two row groups,
selected from the row-group statistics of the bbox columns.

Reads go through any `ObjectStore` (S3, local, public HTTPS). Object stores
answer each request in tens of milliseconds whatever its size (about 85 ms
from the nearest region), so reads are built to make few requests: the
footer comes with the object size in one suffix request and is cached, and the
row groups a query needs are fetched in parallel, in a single round.
"""

from __future__ import annotations

import bisect
import io
import json
import threading
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely

from gisele.core.types import FeatureSet
from gisele.data.storage import NotFound, ObjectStore

BBOX_FIELDS = ("xmin", "ymin", "xmax", "ymax")
BBOX_TYPE = pa.struct([(f, pa.float64()) for f in BBOX_FIELDS])


# --------------------------------------------------------------------------- Hilbert


def hilbert_index(
    x: np.ndarray, y: np.ndarray, bounds: tuple[float, float, float, float], order: int = 16
) -> np.ndarray:
    """Position along a Hilbert curve of 2**order cells per side over `bounds`."""
    n = 1 << order
    xmin, ymin, xmax, ymax = bounds
    sx = (n - 1) / max(xmax - xmin, 1e-12)
    sy = (n - 1) / max(ymax - ymin, 1e-12)
    xi = np.clip(((np.asarray(x) - xmin) * sx).astype(np.int64), 0, n - 1)
    yi = np.clip(((np.asarray(y) - ymin) * sy).astype(np.int64), 0, n - 1)
    d = np.zeros(len(xi), dtype=np.int64)
    s = n >> 1
    while s > 0:
        rx = (xi & s) > 0
        ry = (yi & s) > 0
        d += s * s * ((3 * rx.astype(np.int64)) ^ ry.astype(np.int64))
        # rotate the quadrant
        flip = (~ry) & rx
        xi = np.where(flip, n - 1 - xi, xi)
        yi = np.where(flip, n - 1 - yi, yi)
        swap = ~ry
        xi, yi = np.where(swap, yi, xi), np.where(swap, xi, yi)
        s >>= 1
    return d


# --------------------------------------------------------------------------- tables


def bbox_array(geoms: np.ndarray) -> pa.StructArray:
    b = shapely.bounds(geoms)
    if len(b) == 0:
        b = np.empty((0, 4))
    return pa.StructArray.from_arrays(
        [pa.array(b[:, i], type=pa.float64()) for i in range(4)], fields=list(BBOX_TYPE)
    )


def to_arrow(fs: FeatureSet) -> pa.Table:
    """A FeatureSet as an Arrow table with WKB geometry and a bbox struct."""
    cols: dict[str, Any] = {}
    for name, values in fs.columns.items():
        cols[name] = _to_arrow_array(values)
    cols["geometry"] = pa.array(shapely.to_wkb(fs.geometry, output_dimension=2), type=pa.binary())
    cols["bbox"] = bbox_array(fs.geometry)
    return pa.table(cols)


def _to_arrow_array(values: np.ndarray) -> pa.Array:
    if values.dtype == object:
        return pa.array(values.tolist(), from_pandas=True)
    return pa.array(values)


def from_arrow(table: pa.Table, geometry: str = "geometry") -> FeatureSet:
    geoms = shapely.from_wkb(table.column(geometry).to_numpy(zero_copy_only=False))
    columns = {}
    for name in table.column_names:
        if name in (geometry, "bbox"):
            continue
        col = table.column(name)
        if (
            pa.types.is_struct(col.type)
            or pa.types.is_list(col.type)
            or pa.types.is_map(col.type)
            or (pa.types.is_integer(col.type) and col.null_count)
        ):
            columns[name] = np.array(col.to_pylist(), dtype=object)
        else:
            columns[name] = col.to_numpy(zero_copy_only=False)
    return FeatureSet(geometry=np.asarray(geoms, dtype=object), columns=columns)


def geo_metadata(table: pa.Table, geometry: str = "geometry") -> dict[str, Any]:
    geoms = shapely.from_wkb(table.column(geometry).to_numpy(zero_copy_only=False))
    types = sorted({shapely.get_type_id(g) for g in geoms}) if len(geoms) else []
    names = {0: "Point", 1: "LineString", 3: "Polygon", 4: "MultiPoint", 5: "MultiLineString"}
    names |= {6: "MultiPolygon", 7: "GeometryCollection"}
    bounds = list(shapely.total_bounds(geoms)) if len(geoms) else []
    return {
        "version": "1.1.0",
        "primary_column": geometry,
        "columns": {
            geometry: {
                "encoding": "WKB",
                "geometry_types": [names[t] for t in types if t in names],
                "bbox": [float(v) for v in bounds],
                "covering": {"bbox": {f: ["bbox", f] for f in BBOX_FIELDS}},
            }
        },
    }


_LARGE = {pa.binary(): pa.large_binary(), pa.string(): pa.large_string()}


def take(table: pa.Table, indices: Any) -> pa.Table:
    """`table.take(indices)`, also for a table with a binary or string column of more than 2 GiB,
    whose chunks Arrow's take joins into one array that 32-bit offsets can't address (Uganda's
    building footprints)."""
    try:
        return table.take(indices)
    except pa.ArrowInvalid as exc:
        if "offset overflow" not in str(exc):
            raise
    return take_wide(table, indices)


def take_wide(table: pa.Table, indices: Any, budget: int = 2**30) -> pa.Table:
    """The take with the binary and string columns as their large types, a slice of
    `indices` at a time, each slice's rows (about `budget` bytes) cast back: the same
    schema, rows and order as `table.take`. A slice is taken, not cut from one big take,
    since a cut keeps the whole buffer and is refused as too large to cast back."""
    wide = pa.schema(
        [f.with_type(_LARGE.get(f.type, f.type)) for f in table.schema],
        metadata=table.schema.metadata,
    )
    joined = table.cast(wide).combine_chunks()
    indices = pa.array(indices)
    rows = max(1, int(table.num_rows * budget / max(1, table.nbytes)))
    parts = [
        joined.take(indices[i : i + rows]).cast(table.schema) for i in range(0, len(indices), rows)
    ]
    return pa.concat_tables(parts) if parts else table.slice(0, 0)


def sort_hilbert(
    table: pa.Table, extent: tuple[float, float, float, float] | None = None
) -> pa.Table:
    if table.num_rows == 0:
        return table
    bbox = table.column("bbox")
    xmin = pc.struct_field(bbox, "xmin").to_numpy()
    xmax = pc.struct_field(bbox, "xmax").to_numpy()
    ymin = pc.struct_field(bbox, "ymin").to_numpy()
    ymax = pc.struct_field(bbox, "ymax").to_numpy()
    cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
    ext = extent or (float(cx.min()), float(cy.min()), float(cx.max()), float(cy.max()))
    order = np.argsort(hilbert_index(cx, cy, ext), kind="stable")
    return take(table, pa.array(order))


def write(
    table: pa.Table,
    path: str | Path | io.BytesIO,
    row_group_size: int = 20_000,
    hilbert: bool = True,
    extent: tuple[float, float, float, float] | None = None,
    metadata: dict[str, str] | None = None,
) -> None:
    """Write a GeoParquet file (zstd, statistics on, `geo` metadata)."""
    if hilbert:
        table = sort_hilbert(table, extent)
    meta = dict(table.schema.metadata or {})
    meta[b"geo"] = json.dumps(geo_metadata(table)).encode()
    for k, v in (metadata or {}).items():
        meta[k.encode()] = v.encode()
    table = table.replace_schema_metadata(meta)
    pq.write_table(
        table,
        path if isinstance(path, io.BytesIO) else str(path),
        row_group_size=row_group_size,
        compression="zstd",
        compression_level=6,
        write_statistics=True,
        use_dictionary=True,
    )


def to_bytes(table: pa.Table, **kwargs: Any) -> bytes:
    sink = io.BytesIO()
    write(table, sink, **kwargs)
    return sink.getvalue()


# --------------------------------------------------------------------------- reading


class StoreFile(io.RawIOBase):
    """A read-only, seekable file over an ObjectStore key, by range requests."""

    def __init__(self, store: ObjectStore, key: str, size: int | None = None) -> None:
        self.store = store
        self.key = key
        self._size = size if size is not None else store.size(key)
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self._pos = offset
        elif whence == io.SEEK_CUR:
            self._pos += offset
        else:
            self._pos = self._size + offset
        return self._pos

    def read(self, size: int | None = -1) -> bytes:
        if size is None or size < 0:
            size = self._size - self._pos
        size = max(0, min(size, self._size - self._pos))
        if size == 0:
            return b""
        data = self.store.get_range(self.key, self._pos, size)
        self._pos += len(data)
        return data

    def readinto(self, b: Any) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)

    @property
    def size(self) -> int:
        return self._size


class _FooterCache:
    def __init__(self, capacity: int = 4096) -> None:
        self._data: OrderedDict[tuple[str, str], tuple[pq.FileMetaData, int]] = OrderedDict()
        self._lock = threading.Lock()
        self.capacity = capacity

    def get(self, key: tuple[str, str]) -> tuple[pq.FileMetaData, int] | None:
        with self._lock:
            hit = self._data.get(key)
            if hit is not None:
                self._data.move_to_end(key)
            return hit

    def put(self, key: tuple[str, str], value: tuple[pq.FileMetaData, int]) -> None:
        with self._lock:
            self._data[key] = value
            while len(self._data) > self.capacity:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


FOOTERS = _FooterCache()
TAIL_BYTES = 256 * 1024  # one request holds the footer of every file we write
MAX_GAP = 256 * 1024  # row groups closer than this are fetched as one range
PART_BYTES = 4 * 2**20  # ranges above this are split, to fetch in parallel
_FETCH = ThreadPoolExecutor(max_workers=32, thread_name_prefix="gp-fetch")


def shutdown_pool() -> None:
    """Stop the fetch workers when the process is going away (a hosted container being
    replaced), so idle threads do not hold its exit."""
    _FETCH.shutdown(wait=False, cancel_futures=True)


def footer(store: ObjectStore, key: str) -> tuple[pq.FileMetaData, int]:
    """The file's metadata and size, from the cache or one suffix request.

    Objects are immutable once written (a new version gets a new key), so a
    cached footer stays valid for the life of the process.
    """
    ck = (store.uri(""), key)
    hit = FOOTERS.get(ck)
    if hit is not None:
        return hit
    tail, size = store.get_tail(key, TAIL_BYTES)
    if len(tail) < 12 or tail[-4:] != b"PAR1":
        raise ValueError(f"{key} is not a Parquet file")
    flen = int.from_bytes(tail[-8:-4], "little")
    if flen + 8 > len(tail):
        tail = store.get_range(key, size - flen - 8, flen + 8)
    md = pq.read_metadata(pa.BufferReader(b"PAR1" + tail[-(flen + 8) :]))
    FOOTERS.put(ck, (md, size))
    return md, size


def group_ranges(md: pq.FileMetaData, groups: Sequence[int]) -> list[tuple[int, int]]:
    """Byte ranges (start, end) covering the row groups, merged and split for fetching."""
    spans = []
    for i in groups:
        rg = md.row_group(i)
        start, end = None, 0
        for j in range(rg.num_columns):
            c = rg.column(j)
            first = c.data_page_offset
            if c.has_dictionary_page and c.dictionary_page_offset:
                first = min(first, c.dictionary_page_offset)
            start = first if start is None else min(start, first)
            end = max(end, first + c.total_compressed_size)
        if start is not None:
            spans.append((start, end))
    spans.sort()
    merged: list[list[int]] = []
    for a, b in spans:
        if merged and a - merged[-1][1] <= MAX_GAP:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out: list[tuple[int, int]] = []
    for a, b in merged:
        n = max(1, -(-(b - a) // PART_BYTES))
        step = -(-(b - a) // n)
        out.extend((x, min(b, x + step)) for x in range(a, b, step))
    return out


class SparseFile(io.RawIOBase):
    """A file of which only some byte ranges are held in memory; reads outside
    them fall back to a range request (counted, and never expected)."""

    def __init__(
        self, store: ObjectStore, key: str, size: int, parts: list[tuple[int, bytes]]
    ) -> None:
        self.store, self.key, self._size = store, key, size
        self._starts = [a for a, _ in parts]
        self._parts = parts
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self._pos = offset
        elif whence == io.SEEK_CUR:
            self._pos += offset
        else:
            self._pos = self._size + offset
        return self._pos

    def read(self, size: int | None = -1) -> bytes:
        if size is None or size < 0:
            size = self._size - self._pos
        size = max(0, min(size, self._size - self._pos))
        if size == 0:
            return b""
        out = bytearray()
        pos, want = self._pos, size
        while want > 0:
            k = bisect.bisect_right(self._starts, pos) - 1
            if k >= 0:
                a, data = self._parts[k]
                if a <= pos < a + len(data):
                    chunk = data[pos - a : pos - a + want]
                    out += chunk
                    pos += len(chunk)
                    want -= len(chunk)
                    continue
            nxt = self._starts[k + 1] if k + 1 < len(self._starts) else self._size
            n = min(want, max(1, nxt - pos))
            out += self.store.get_range(self.key, pos, n)
            pos += n
            want -= n
        self._pos = pos
        return bytes(out)

    def readinto(self, b: Any) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


def fetch_ranges(
    store: ObjectStore, key: str, ranges: list[tuple[int, int]]
) -> list[tuple[int, bytes]]:
    """The byte ranges of one object, fetched in parallel."""
    if len(ranges) == 1:
        a, b = ranges[0]
        return [(a, store.get_range(key, a, b - a))]
    datas = list(_FETCH.map(lambda r: store.get_range(key, r[0], r[1] - r[0]), ranges))
    return [(a, d) for (a, _), d in zip(ranges, datas, strict=True)]


def open_parquet(store: ObjectStore, key: str) -> pq.ParquetFile:
    """ParquetFile over a store key (reads by range request; the footer is cached)."""
    md, size = footer(store, key)
    handle = io.BufferedReader(StoreFile(store, key, size), buffer_size=64 * 1024)
    return pq.ParquetFile(handle, metadata=md, pre_buffer=True)


def row_group_bounds(md: pq.FileMetaData) -> np.ndarray:
    """(n_row_groups, 4) array of each row group's bbox from its statistics."""
    idx = {}
    for i in range(md.num_columns):
        path = md.schema.column(i).path
        if path.startswith("bbox."):
            idx[path.split(".", 1)[1]] = i
    out = np.tile([-np.inf, -np.inf, np.inf, np.inf], (md.num_row_groups, 1)).astype(float)
    if len(idx) < 4:
        return out
    for g in range(md.num_row_groups):
        rg = md.row_group(g)
        stats = {k: rg.column(i).statistics for k, i in idx.items()}
        if all(s is not None and s.has_min_max for s in stats.values()):
            out[g] = [stats["xmin"].min, stats["ymin"].min, stats["xmax"].max, stats["ymax"].max]
    return out


def select_row_groups(md: pq.FileMetaData, bounds: tuple[float, float, float, float]) -> list[int]:
    rb = row_group_bounds(md)
    xmin, ymin, xmax, ymax = bounds
    hit = (rb[:, 0] <= xmax) & (rb[:, 2] >= xmin) & (rb[:, 1] <= ymax) & (rb[:, 3] >= ymin)
    return [int(i) for i in np.flatnonzero(hit)]


def filter_bbox(table: pa.Table, bounds: tuple[float, float, float, float]) -> pa.Table:
    if table.num_rows == 0:
        return table
    bbox = table.column("bbox")
    xmin, ymin, xmax, ymax = bounds
    get = pc.struct_field
    mask = (
        (get(bbox, "xmin").to_numpy() <= xmax)
        & (get(bbox, "xmax").to_numpy() >= xmin)
        & (get(bbox, "ymin").to_numpy() <= ymax)
        & (get(bbox, "ymax").to_numpy() >= ymin)
    )
    return table.filter(pa.array(mask))


def read_bbox(
    store: ObjectStore,
    key: str,
    bounds: tuple[float, float, float, float],
    columns: Sequence[str] | None = None,
) -> pa.Table:
    """Rows whose bbox overlaps `bounds`, reading only the row groups that can hold them.

    One round of parallel range requests for the row groups (the footer is
    cached, or comes in one request), then the rows are filtered by bbox.
    """
    md, size = footer(store, key)
    groups = select_row_groups(md, bounds)
    cols = None
    if columns is not None:
        cols = list(dict.fromkeys([*columns, "bbox"]))
    if not groups:
        schema = md.schema.to_arrow_schema()
        names = cols or schema.names
        return pa.table({n: pa.array([], type=schema.field(n).type) for n in names})
    parts = fetch_ranges(store, key, group_ranges(md, groups))
    pf = pq.ParquetFile(SparseFile(store, key, size, parts), metadata=md)
    table = pf.read_row_groups(groups, columns=cols)
    return filter_bbox(table, bounds)


def read_bbox_or_empty(
    store: ObjectStore,
    key: str,
    bounds: tuple[float, float, float, float],
    columns: Sequence[str] | None = None,
) -> pa.Table | None:
    """`read_bbox`, or None when the object does not exist."""
    try:
        return read_bbox(store, key, bounds, columns)
    except NotFound:
        return None


def read_all(store: ObjectStore, key: str, columns: Iterable[str] | None = None) -> pa.Table:
    """A whole (small) file in one request, e.g. one precompute partition."""
    data = store.get_bytes(key)
    return pq.read_table(pa.BufferReader(data), columns=list(columns) if columns else None)
