"""A DEM point reads its own pixel, whatever window it is read through (dem/3).

GLO-30's tiles are AREA_OR_POINT=Point: a pixel's centre sits on a whole arcsecond, so its edges sit
half an arcsecond off them. The adapter's grid had its edges on whole arcseconds and placed each
tile's window with round() of a half-integer, which Python rounds to the even neighbour: the window
landed half a pixel east or west, and north or south, by where it started, and a point read its own
pixel or a neighbour's. Read with 8 windows each, one real
point got its own pixel in 1 window of 8 and another in 4."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import Affine

from gisele.data import raster, resource

RES = 1 / 3600.0
N = 72  # pixels a side: a small piece of a tile is enough


def _point_tile(path: Path, lat: int, lon: int, offset: int = 0) -> str:
    """A piece of a GLO-30 tile for the degree whose north-west corner is (lat + 1, lon):
    pixel centres on whole arcseconds from lon east and lat + 1 south, so the grid's corner
    is half a pixel west and north of them, as GLO-30 reads. Each pixel holds its own
    number, offset + row * 1000 + column."""
    rows, cols = np.mgrid[0:N, 0:N]
    data = (offset + rows * 1000 + cols).astype(np.float32)
    t = Affine(RES, 0, lon - 0.5 * RES, 0, -RES, lat + 1 + 0.5 * RES)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=N,
        height=N,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=t,
        tiled=True,
        blockxsize=64,
        blockysize=64,
    ) as dst:
        dst.update_tags(AREA_OR_POINT="Point")
        dst.write(data, 1)
    return str(path)


def _area_tile(path: Path, lat: int, lon: int) -> str:
    """The same piece with its edges on whole arcseconds (Area), as the test fixtures'."""
    data = np.zeros((N, N), dtype=np.float32)
    raster.write_cog(str(path), data, (RES, 0, lon, 0, -RES, lat + 1), "EPSG:4326", None, 256)
    return str(path)


def _ctx(
    monkeypatch: pytest.MonkeyPatch, paths: dict[tuple[int, int], str], missing: Path
) -> SimpleNamespace:
    monkeypatch.setattr(
        resource.DemAdapter,
        "tile_url",
        staticmethod(lambda la, lo: paths.get((la, lo), str(missing))),
    )
    return SimpleNamespace(
        entry=lambda *a: None, public=None, ledger=SimpleNamespace(record_artefact=lambda a: None)
    )


def test_the_tile_reads_as_glo30_does(tmp_path: Path) -> None:
    path = _point_tile(tmp_path / "t.tif", -17, 35)
    with rasterio.open(path) as src:
        assert src.tags()["AREA_OR_POINT"] == "Point"
        # the corner half a pixel west and north of the first centre, as S17E035's
        assert src.transform.c == pytest.approx(35 - 0.5 * RES, abs=1e-12)
        assert src.transform.f == pytest.approx(-16 + 0.5 * RES, abs=1e-12)


def test_a_point_reads_its_own_pixel_through_every_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _ctx(monkeypatch, {(-17, 35): _point_tile(tmp_path / "t.tif", -17, 35)}, tmp_path / "x")
    rng = np.random.default_rng(5)
    # points anywhere inside pixels 20 to 50, up to 0.45 px off their centres
    row = rng.integers(20, 50, 40)
    col = rng.integers(20, 50, 40)
    dx, dy = rng.uniform(-0.45, 0.45, (2, 40))
    lon = 35 + (col + dx) * RES
    lat = -16 - (row + dy) * RES
    want = row * 1000 + col
    starts = 0
    # windows starting on a centre, on an edge and between, in both directions
    for sx in np.arange(0, 1, 0.125):
        for sy in np.arange(0, 1, 0.125):
            xmin, ymax = 35 + (10 + sx) * RES, -16 - (10 + sy) * RES
            bounds = (xmin, ymax - 50 * RES, xmin + 50 * RES, ymax)
            w = resource.DEM.fetch_bounds(ctx, bounds).payload
            got = w.sample(lon, lat)
            assert (got == want).all(), (sx, sy, got[got != want][:3])
            starts += 1
    assert starts == 64


def test_the_window_is_on_the_tile_grid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(monkeypatch, {(-17, 35): _point_tile(tmp_path / "t.tif", -17, 35)}, tmp_path / "x")
    w = resource.DEM.fetch_bounds(
        ctx, (35 + 10.3 * RES, -16 - 40.7 * RES, 35 + 30.6 * RES, -16 - 5.2 * RES)
    ).payload
    a, _, c, _, e, f = w.transform
    # the edges half an arcsecond off whole arcseconds, and every pixel's centre on one
    assert (c / RES) % 1 == pytest.approx(0.5, abs=1e-6)
    assert (-f / RES) % 1 == pytest.approx(0.5, abs=1e-6)
    z = np.asarray(w.data)
    assert np.isfinite(z).all()
    centres_x = (c + (np.arange(z.shape[1]) + 0.5) * a - 35) / RES
    centres_y = (-16 - (f + (np.arange(z.shape[0]) + 0.5) * e)) / RES
    np.testing.assert_allclose(centres_x, np.round(centres_x), atol=1e-6)
    np.testing.assert_allclose(centres_y, np.round(centres_y), atol=1e-6)
    # each pixel holds the tile's pixel at that centre
    want = np.round(centres_y)[:, None] * 1000 + np.round(centres_x)[None, :]
    assert (z == want).all()


def test_two_tiles_across_a_degree_land_on_one_grid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the tile for 16 to 15 S, its first row of centres on 15 S, and the one for 17 to 16 S,
    # its first row on 16 S: GLO-30 on AWS drops the shared south row, so they abut
    north = _point_tile(tmp_path / "n.tif", -16, 35, offset=100_000)
    south = _point_tile(tmp_path / "s.tif", -17, 35)
    # the north tile's piece holds its 72 southmost rows, the last centred one pixel
    # north of 16 S
    with rasterio.open(north, "r+") as dst:
        dst.transform = Affine(RES, 0, 35 - 0.5 * RES, 0, -RES, -16 + (N + 0.5) * RES)
    ctx = _ctx(monkeypatch, {(-16, 35): north, (-17, 35): south}, tmp_path / "x")
    bounds = (35 + 5.2 * RES, -16 - 20.4 * RES, 35 + 30.1 * RES, -16 + 20.7 * RES)
    w = resource.DEM.fetch_bounds(ctx, bounds).payload
    z = np.asarray(w.data)
    assert np.isfinite(z).all()
    # a point 0.3 px south of the north tile's last row of centres reads that row, and one
    # 0.3 px south of 16 S the south tile's first
    lon = np.array([35 + 12 * RES, 35 + 12 * RES])
    lat = np.array([-16 + 0.7 * RES, -16 - 0.3 * RES])
    assert w.sample(lon, lat).tolist() == [100_000 + (N - 1) * 1000 + 12, 12]


def test_tiles_on_two_grids_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    north = _area_tile(tmp_path / "n.tif", -16, 35)
    south = _point_tile(tmp_path / "s.tif", -17, 35)
    ctx = _ctx(monkeypatch, {(-16, 35): north, (-17, 35): south}, tmp_path / "x")
    with pytest.raises(ValueError, match="different pixel grids"):
        resource.DEM.fetch_bounds(ctx, (35.001, -16.005, 35.004, -15.995))


def test_a_grid_offset_is_read_as_a_whole_or_half_pixel() -> None:
    assert resource._pixel_offset(126_000.0) == 0.0
    assert resource._pixel_offset(126_000.5) == 0.5
    assert resource._pixel_offset(-57_599.5) == 0.5
    assert resource._pixel_offset(125_999.9999999) == 0.0
    with pytest.raises(ValueError, match="no arcsecond grid"):
        resource._pixel_offset(126_000.25)


def test_the_version_moves() -> None:
    assert resource.DEM.code_version == "dem/3"
