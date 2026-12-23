"""Re-laid-out extracts hold the same features."""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely

from gisele.core.types import FeatureSet
from gisele.data import geoparquet
from gisele.data.mirror import relayout


def _lake(n: int) -> shapely.Polygon:
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = 0.25 + 0.02 * np.sin(17 * a)
    return shapely.Polygon(np.column_stack([34.5 + r * np.cos(a), -24.0 + r * np.sin(a)]))


def test_big_polygons_are_cut_and_their_union_kept() -> None:
    lake = _lake(6_000)
    pond = shapely.box(34.0, -24.0, 34.01, -23.99)
    fs = FeatureSet(
        geometry=np.array([lake, pond], dtype=object),
        columns={"id": np.array(["w1", "w2"], dtype=object), "class": np.array(["lake", "pond"])},
    )
    cut = relayout.subdivide(fs)
    assert (cut.column("id") == "w2").sum() == 1
    pieces = cut.geometry[cut.column("id") == "w1"]
    assert len(pieces) > 4
    assert shapely.union_all(pieces).symmetric_difference(lake).area < 1e-9
    assert set(cut.column("part")[cut.column("id") == "w1"]) == set(range(len(pieces)))
    assert shapely.get_num_coordinates(pieces).max() < 6_000


def test_row_groups_by_bytes() -> None:
    starts = relayout.group_bounds_by_bytes(np.array([100, 100, 300, 50, 50, 400]), target=300)
    assert starts == [0, 2, 3, 5]
    fs = FeatureSet(
        geometry=np.array([_lake(4_000), *[shapely.Point(34 + i * 1e-3, -24) for i in range(99)]]),
        columns={"id": np.array([f"x{i}" for i in range(100)], dtype=object)},
    )
    body = relayout.write_grouped(geoparquet.to_arrow(fs), target_bytes=16 * 1024)
    md = pq.ParquetFile(pa.BufferReader(body)).metadata
    assert md.num_row_groups >= 2
    back = geoparquet.from_arrow(pq.read_table(pa.BufferReader(body)))
    assert sorted(back.column("id")) == sorted(fs.column("id"))


def test_partition_relayout_keeps_rows(tmp_path: pytest.TempPathFactory) -> None:
    n = 3_500
    rng = np.random.default_rng(3)
    fs = FeatureSet(
        geometry=np.array(
            [
                shapely.Point(x, y)
                for x, y in zip(rng.uniform(34, 35, n), rng.uniform(-25, -24, n), strict=True)
            ],
            dtype=object,
        ),
        columns={"id": np.array([f"b{i:05d}" for i in range(n)], dtype=object)},
    )
    data = geoparquet.to_bytes(geoparquet.to_arrow(fs), row_group_size=5_000)
    body = relayout.relayout_partition(data, "v3-test")
    pf = pq.ParquetFile(pa.BufferReader(body))
    assert pf.metadata.num_row_groups == 4
    assert pf.schema_arrow.metadata[b"gisele:precompute_version"] == b"v3-test"
    back = pf.read()
    assert sorted(back.column("id").to_pylist()) == sorted(fs.column("id").tolist())
