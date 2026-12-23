from __future__ import annotations

from pathlib import Path

import numpy as np

from gisele.data import raster


def _cog(tmp_path: Path) -> str:
    data = np.arange(100 * 100, dtype=np.float32).reshape(100, 100)
    path = tmp_path / "r.tif"
    # 0.01 degree pixels, top-left at (30, -20)
    raster.write_cog(str(path), data, (0.01, 0, 30.0, 0, -0.01, -20.0), "EPSG:4326", -1.0, 32)
    return str(path)


def test_read_window_snaps_to_pixels(tmp_path: Path) -> None:
    url = _cog(tmp_path)
    win = raster.read_window(url, (30.105, -20.205, 30.195, -20.105))
    assert win.data.shape == (11, 10)
    a, _, c, _, e, f = win.transform
    assert (a, e) == (0.01, -0.01)
    assert np.isclose(c, 30.10) and np.isclose(f, -20.10)


def test_sample_points_and_outside(tmp_path: Path) -> None:
    win = raster.read_window(_cog(tmp_path), (30.0, -21.0, 31.0, -20.0))
    vals = win.sample(np.array([30.005, 35.0]), np.array([-20.005, -20.5]))
    assert vals[0] == 0.0
    assert np.isnan(vals[1])


def test_boundless_window_fills_nodata(tmp_path: Path) -> None:
    win = raster.read_window(_cog(tmp_path), (29.95, -20.05, 30.05, -19.95))
    assert np.any(win.data == -1.0)
