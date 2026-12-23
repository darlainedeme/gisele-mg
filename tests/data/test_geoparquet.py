from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import shapely

from gisele.core.types import FeatureSet
from gisele.data import geoparquet
from gisele.data.storage import LocalStore


def _grid_points(n: int = 60) -> FeatureSet:
    xs, ys = np.meshgrid(np.linspace(30, 31, n), np.linspace(-20, -19, n))
    geoms = shapely.points(xs.ravel(), ys.ravel())
    ids = np.array([f"p{i:05d}" for i in range(len(geoms))], dtype=object)
    return FeatureSet(geometry=geoms, columns={"id": ids, "v": np.arange(len(geoms), dtype=float)})


def test_hilbert_is_a_permutation_and_local() -> None:
    xs, ys = np.meshgrid(np.arange(16), np.arange(16))
    d = geoparquet.hilbert_index(xs.ravel(), ys.ravel(), (0, 0, 15, 15), order=4)
    assert sorted(d.tolist()) == list(range(256))
    order = np.argsort(d)
    steps = np.abs(np.diff(xs.ravel()[order])) + np.abs(np.diff(ys.ravel()[order]))
    assert steps.max() == 1  # consecutive curve cells are neighbours


def test_roundtrip_and_bbox_read_prunes_row_groups(tmp_path: Path) -> None:
    fs = _grid_points()
    path = tmp_path / "pts.parquet"
    geoparquet.write(geoparquet.to_arrow(fs), path, row_group_size=200)
    md = pq.ParquetFile(path).metadata
    assert md.num_row_groups == 18
    assert b"geo" in md.metadata
    store = LocalStore(tmp_path)
    bounds = (30.2, -19.8, 30.3, -19.7)
    groups = geoparquet.select_row_groups(md, bounds)
    assert 0 < len(groups) < 6
    table = geoparquet.read_bbox(store, "pts.parquet", bounds)
    back = geoparquet.from_arrow(table)
    x, y = shapely.get_x(back.geometry), shapely.get_y(back.geometry)
    assert np.all((x >= 30.2) & (x <= 30.3) & (y >= -19.8) & (y <= -19.7))
    want = shapely.get_x(fs.geometry)
    wy = shapely.get_y(fs.geometry)
    expected = int(np.sum((want >= 30.2) & (want <= 30.3) & (wy >= -19.8) & (wy <= -19.7)))
    assert len(back) == expected


def test_read_bbox_outside_returns_empty(tmp_path: Path) -> None:
    geoparquet.write(geoparquet.to_arrow(_grid_points(10)), tmp_path / "p.parquet")
    table = geoparquet.read_bbox(LocalStore(tmp_path), "p.parquet", (0, 0, 1, 1))
    assert table.num_rows == 0


def test_footer_is_cached(tmp_path: Path) -> None:
    geoparquet.write(geoparquet.to_arrow(_grid_points(10)), tmp_path / "p.parquet")
    store = LocalStore(tmp_path)
    geoparquet.open_parquet(store, "p.parquet")
    md, size = geoparquet.FOOTERS.get((store.uri(""), "p.parquet")) or (None, 0)
    assert md is not None
    assert size == store.size("p.parquet")


class _CountingStore(LocalStore):
    """A local store that counts range requests, like an object store would bill them."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.calls: list[tuple[str, int]] = []

    def get_range(self, key: str, start: int, length: int) -> bytes:
        self.calls.append(("range", length))
        return super().get_range(key, start, length)

    def get_tail(self, key: str, length: int) -> tuple[bytes, int]:
        self.calls.append(("tail", length))
        return super().get_tail(key, length)

    def size(self, key: str) -> int:
        self.calls.append(("head", 0))
        return super().size(key)


def test_bbox_read_makes_one_round_of_requests(tmp_path: Path) -> None:
    """Footer in one suffix request, no size request, the row groups in one round,
    then nothing more once the footer is cached."""
    fs = _grid_points(200)
    geoparquet.write(geoparquet.to_arrow(fs), tmp_path / "many.parquet", row_group_size=500)
    geoparquet.FOOTERS.clear()
    store = _CountingStore(tmp_path)
    bounds = (30.2, -19.8, 30.3, -19.7)
    first = geoparquet.read_bbox(store, "many.parquet", bounds)
    kinds = [k for k, _ in store.calls]
    assert kinds.count("tail") == 1
    assert "head" not in kinds
    md, _ = geoparquet.footer(store, "many.parquet")
    groups = geoparquet.select_row_groups(md, bounds)
    assert kinds.count("range") == len(geoparquet.group_ranges(md, groups))
    store.calls.clear()
    again = geoparquet.read_bbox(store, "many.parquet", bounds)
    assert [k for k, _ in store.calls].count("tail") == 0
    assert again.equals(first)
    whole = geoparquet.read_all(store, "many.parquet")
    assert first.num_rows == geoparquet.filter_bbox(whole, bounds).num_rows


def test_group_ranges_merge_and_split() -> None:
    import io

    import pyarrow as pa
    import pyarrow.parquet as pq

    t = pa.table({"a": list(range(200_000)), "b": [f"x{i}" for i in range(200_000)]})
    buf = io.BytesIO()
    pq.write_table(t, buf, row_group_size=10_000)
    md = pq.read_metadata(pa.BufferReader(buf.getvalue()))
    ranges = geoparquet.group_ranges(md, list(range(md.num_row_groups)))
    # adjacent groups merge into one span (split only above PART_BYTES)
    assert all(b - a <= geoparquet.PART_BYTES for a, b in ranges)
    assert all(ranges[i][1] <= ranges[i + 1][0] for i in range(len(ranges) - 1))
    one = geoparquet.group_ranges(md, [3])
    assert len(one) == 1


def test_the_wide_take_gives_what_take_gives_in_batches() -> None:
    """Uganda's building footprints passed the 2 GiB a binary array can address, and the Hilbert
    sort's take failed. The wide take returns the same schema, rows and order, here in small batches
    so the cast back runs on several."""
    import pyarrow as pa

    table = geoparquet.to_arrow(_grid_points(20))
    table = table.append_column("name", pa.array([f"n{i}" for i in range(table.num_rows)]))
    table = table.replace_schema_metadata({b"k": b"v"})
    order = pa.array(np.random.default_rng(5).permutation(table.num_rows))
    wide = geoparquet.take_wide(table, order, budget=2_000)
    assert wide.schema.equals(table.schema, check_metadata=True)
    assert wide.column("geometry").num_chunks > 1
    assert wide.equals(table.take(order))
    assert geoparquet.take(table, order).equals(table.take(order))
    # and the file written from it is the file written from the plain take, byte for byte
    assert geoparquet.to_bytes(wide, hilbert=False) == geoparquet.to_bytes(
        table.take(order), hilbert=False
    )
