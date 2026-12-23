"""The raster store (for the tiles): each raster the run reads, clipped over the polygon
padded by 10 km, stored band by band as GeoTIFFs with a manifest, a layer that cannot be read named
as missing. Read here from the synthetic data, Impact Observatory from a stub (no network in CI)."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.api import raster_store as rs
from gisele.core.types import AOI, RasterWindow
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0


def _aoi() -> AOI:
    poly = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
    return AOI(
        geometry=shapely.geometry.mapping(poly),
        buffer_m=0,
        crs="EPSG:32736",
        iso3="MOZ",
        hash="raster-store-test",
    )


def _io(tile: str, year: int, bounds: tuple[float, float, float, float], epsg: int) -> RasterWindow:
    """Impact Observatory's 10 m classes over the box: rangeland, crops in the west half
    from 2018."""
    x0, y0, x1, y1 = bounds
    w, h = int(np.ceil((x1 - x0) / 10)), int(np.ceil((y1 - y0) / 10))
    data = np.full((h, w), 11, dtype=np.uint8)
    if year > 2017:
        data[:, : w // 2] = 5
    return RasterWindow(data, (10.0, 0.0, x0, 0.0, -10.0, y1), f"EPSG:{epsg}", 0.0)


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> Any:
    return synthetic.build(tmp_path_factory.mktemp("rs_data"))


def _which(names: set[str]) -> list[rs.Layer]:
    return [layer for layer in rs.layers(io_reader=_io) if layer.id in names]


def test_the_box_is_the_polygon_padded_by_10_km() -> None:
    w, s, _e, n = rs.box(_aoi())
    assert (LAT0 - 0.01 - s) * rs.M_PER_DEG_LAT == pytest.approx(10_000, rel=1e-6)
    assert (n - LAT0 - 0.01) * rs.M_PER_DEG_LAT == pytest.approx(10_000, rel=1e-6)
    dx_m = (LON0 - 0.01 - w) * rs.M_PER_DEG_LON * np.cos(np.radians(LAT0))
    assert dx_m == pytest.approx(10_000, rel=1e-3)


def test_each_layer_is_stored_band_by_band_with_its_manifest(ctx: Any, tmp_path: Path) -> None:
    import rasterio

    store = LocalStore(tmp_path)
    which = _which({"population", "electrification", "solar", "land_use"})
    got = rs.build(store, "r_rs", ctx, _aoi(), 2023, which=which)
    assert got["version"] == rs.VERSION and got["pad_m"] == 10_000.0
    by = {entry["id"]: entry for entry in got["layers"]}
    assert set(by) == {"population", "electrification", "solar", "land_use"}, got["missing"]
    assert got["missing"] == []
    # the manifest's order is the store's
    assert [e["id"] for e in got["layers"]] == [layer.id for layer in which]
    for entry in got["layers"]:
        assert entry["dataset"]["id"] and entry["dataset"]["version"]
        assert entry["licence"] and entry["attribution"]
        w, s, e, n = entry["bounds_wgs84"]
        assert w < LON0 - 0.01 and e > LON0 + 0.01 and s < LAT0 - 0.01 and n > LAT0 + 0.01
        for band in entry["bands"]:
            data = rs.read(store, "r_rs", entry["id"], band["band"])
            assert len(data) == band["bytes"]
            assert hashlib.sha256(data).hexdigest() == band["sha256"]
            assert band["file"] == rs.file_path("r_rs", entry["id"], band["label"])
            with rasterio.MemoryFile(io.BytesIO(data)) as mem, mem.open() as src:
                assert src.crs.to_string() == entry["crs"]
                assert src.dtypes[0] == entry["dtype"]
                assert src.res[0] == pytest.approx(entry["resolution"][0])
    assert got["bytes"] == sum(b["bytes"] for e in got["layers"] for b in e["bands"])
    # Impact Observatory: its first and last year, its classes, in its UTM grid
    lu = by["land_use"]
    assert [b["label"] for b in lu["bands"]] == ["2017", "2024"]
    assert lu["kind"] == "classes" and lu["classes"]["5"] == "crops"
    assert lu["crs"].startswith("EPSG:327")
    # the solar atlas's layers, one band each
    assert by["solar"]["bands"] and all(b["band"] for b in by["solar"]["bands"])
    # the pass stores the manifest as `context/rasters.json`, which `manifest` reads, with
    # the store's code version, and only that
    assert rs.manifest(store, "r_rs") is None
    import json

    from gisele.api import context_pass as cp

    kept = {"version": rs.CODE_VERSION, "body": got}
    store.put_bytes(cp.part_path("r_rs", rs.PART), json.dumps(kept).encode())
    assert rs.manifest(store, "r_rs") == got
    old = {"version": "raster-store/0", "body": got}
    store.put_bytes(cp.part_path("r_rs", rs.PART), json.dumps(old).encode())
    assert rs.manifest(store, "r_rs") is None


def test_a_layer_that_cannot_be_read_is_named_and_the_rest_are_stored(
    ctx: Any, tmp_path: Path
) -> None:
    store = LocalStore(tmp_path)

    def boom(*args: Any) -> RasterWindow:
        raise ConnectionError("tile not answering")

    which = [
        *_which({"population"}),
        rs.Layer("land_use", "Land use", "classes", None, rs._land_use(boom)),
        *_which({"wind"}),  # no Global Wind Atlas mirror in the synthetic data
    ]
    got = rs.build(store, "r_rs2", ctx, _aoi(), None, which=which)
    assert [e["id"] for e in got["layers"]] == ["population"]
    missing = {m["id"]: m["why"] for m in got["missing"]}
    assert set(missing) == {"land_use", "wind"}
    assert "tile not answering" in missing["land_use"]
    assert "global-wind-atlas" in missing["wind"]


def test_the_store_is_a_part_of_the_background_pass() -> None:
    from gisele.api import context_pass as cp

    assert "rasters" in cp.PARTS and cp.EXPECTED_S["rasters"] > 0
    assert rs.PART == "rasters"
    # the store's layers, in the contract's order
    assert [layer.id for layer in rs.layers()] == [
        "elevation",
        "land_cover",
        "land_use",
        "population",
        "population_ghsl",
        "built_up",
        "night_lights",
        "electrification",
        "solar",
        "wind",
    ]
