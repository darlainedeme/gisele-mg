"""Open Buildings' first year a building is seen, on two local tiles standing in for Google's: one
year per tile, the index in the history namespace."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import rasterio
from affine import Affine
from pyproj import Transformer

from gisele.data import history as dh
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.storage import LocalStore

EPSG = 32736
X0, Y1 = 600_000.0, 7_310_000.0
RES = 4.0
N = 50


def _tile(path: Path, presence: np.ndarray) -> None:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=N,
        height=N,
        count=3,
        dtype="float32",
        crs=f"EPSG:{EPSG}",
        transform=Affine(RES, 0, X0, 0, -RES, Y1),
        nodata=-99.0,
    ) as dst:
        dst.write(np.zeros((N, N), "float32"), 1)
        dst.write(np.zeros((N, N), "float32"), 2)
        dst.write(presence.astype("float32"), 3)


def test_first_seen_year_per_building(tmp_path: Path) -> None:
    MEMO.clear()
    early = np.zeros((N, N))
    early[10, 10] = 0.9  # building A seen from 2016
    late = early.copy()
    late[30, 30] = 0.8  # building B only from 2017
    late[40, 5] = 0.3  # building C never over the threshold
    _tile(tmp_path / "t2016.tif", early)
    _tile(tmp_path / "t2017.tif", late)
    to_ll = Transformer.from_crs(EPSG, 4326, always_xy=True)
    lon0, lat0 = to_ll.transform(X0, Y1 - N * RES)
    lon1, lat1 = to_ll.transform(X0 + N * RES, Y1)
    rows = {
        "year": [2016, 2017],
        "epsg": [EPSG, EPSG],
        "url": [str(tmp_path / "t2016.tif"), str(tmp_path / "t2017.tif")],
        "x0": [X0, X0],
        "y0": [Y1 - N * RES] * 2,
        "x1": [X0 + N * RES] * 2,
        "y1": [Y1, Y1],
        "lon0": [lon0] * 2,
        "lat0": [lat0] * 2,
        "lon1": [lon1] * 2,
        "lat1": [lat1] * 2,
    }
    store = LocalStore(root=tmp_path / "bucket")
    key = "extracts/MOZ/ob-temporal/v1/tiles.parquet"
    (tmp_path / "bucket" / key).parent.mkdir(parents=True)
    pq.write_table(pa.table(rows), tmp_path / "bucket" / key)
    entry = CatalogueEntry(
        dataset_id="ob-temporal",
        version="v1",
        iso3="MOZ",
        mode="mirror",
        uri=store.uri(key),
        format="parquet",
        licence="CC-BY-4.0",
        attribution="test",
    )
    ctx = DataContext(public=store, catalogue=Catalogue([entry]))

    def centre(r: int, c: int) -> tuple[float, float]:
        return to_ll.transform(X0 + (c + 0.5) * RES, Y1 - (r + 0.5) * RES)

    pts = [centre(10, 10), centre(30, 30), centre(40, 5)]
    lon = np.array([p[0] for p in pts])
    lat = np.array([p[1] for p in pts])
    out = dh.ob_first_seen(ctx, lon, lat, "MOZ", ThreadPoolExecutor(2), 0.5)
    assert out.note is None
    assert out.payload["years"] == [2016, 2017]
    assert out.payload["first_seen"] == [2016, 2017, None]
