"""A DEM window across a whole degree keeps both tiles' heights (dem/2).

GLO-30's 1-degree tiles declare no nodata, so a boundless read filled the part of the window outside
a tile with 0, and that 0 was written over the tile read before it."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from gisele.data import raster, resource

RES = 1 / 3600.0


def _tile(path: Path, lat_top: float, lon_left: float, rows: int, cols: int, z: float) -> str:
    """A small piece of a GLO-30 tile at 1 arc-second, with no nodata, as GLO-30's are."""
    data = np.full((rows, cols), z, dtype=np.float32)
    raster.write_cog(str(path), data, (RES, 0, lon_left, 0, -RES, lat_top), "EPSG:4326", None, 256)
    return str(path)


@pytest.fixture
def two_tiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    # S23E034 holds -23.0 to -22.99, S24E034 holds -23.01 to -23.0; 36 rows each
    north = _tile(tmp_path / "S23E034.tif", -22.99, 34.0, 36, 36, 200.0)
    south = _tile(tmp_path / "S24E034.tif", -23.0, 34.0, 36, 36, 100.0)
    paths = {(-23, 34): north, (-24, 34): south}
    monkeypatch.setattr(
        resource.DemAdapter,
        "tile_url",
        staticmethod(lambda la, lo: paths.get((la, lo), str(tmp_path / "missing.tif"))),
    )
    ctx = SimpleNamespace(
        entry=lambda *a: None,
        public=None,
        ledger=SimpleNamespace(record_artefact=lambda a: None),
    )
    return SimpleNamespace(ctx=ctx, north=north)


def test_a_window_across_a_whole_degree_keeps_both_tiles(two_tiles: SimpleNamespace) -> None:
    bounds = (34.002, -23.005, 34.008, -22.995)
    w = resource.DEM.fetch_bounds(two_tiles.ctx, bounds).payload
    z = np.asarray(w.data)
    assert np.isfinite(z).all()
    assert not (z == 0).any()
    # each row's latitude: the rows north of 23 S read the north tile, the rest the south
    _, _, _, _, e, f = w.transform
    lat = f + (np.arange(z.shape[0]) + 0.5) * e
    assert (z[lat > -23.0] == 200.0).all()
    assert (z[lat < -23.0] == 100.0).all()


def test_the_version_moves() -> None:
    assert resource.DEM.code_version == "dem/3"


def test_read_window_fills_outside_with_the_value_asked_only_without_nodata(
    two_tiles: SimpleNamespace,
) -> None:
    bounds = (34.002, -23.005, 34.008, -22.995)
    default = raster.read_window(two_tiles.north, bounds).data
    filled = raster.read_window(two_tiles.north, bounds, fill=np.nan).data
    inside = np.isfinite(filled)
    # the default is kept for every other caller: 0 outside a raster without nodata
    assert (default[~inside] == 0).all() and (~inside).any()
    assert (default[inside] == filled[inside]).all()
