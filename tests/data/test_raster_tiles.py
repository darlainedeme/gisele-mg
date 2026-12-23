"""The renderer: a stored band drawn into Web Mercator tiles in a PMTiles
archive, coloured by a ramp or its classes, transparent where it holds no value, to the
band's own resolution, with a legend that says what each colour means; and the hillshade."""

from __future__ import annotations

import io

import numpy as np
import pytest

from gisele.data import raster_tiles as rt

LON0, LAT0 = 38.7, -13.6
RES = 0.0003  # about 32 m


def _band(data: np.ndarray, kind: str = "continuous", layer: str = "elevation", **kw) -> rt.Band:  # type: ignore[no-untyped-def]
    transform = (RES, 0.0, LON0, 0.0, -RES, LAT0)
    return rt.Band(
        layer,
        "b",
        kind,
        data,
        transform,
        "EPSG:4326",
        kw.get("nodata"),
        kw.get("classes"),
        kw.get("unit"),
    )


def _tiles(archive: bytes) -> dict[tuple[int, int, int], bytes]:
    from pmtiles.reader import MemorySource, all_tiles

    return dict(all_tiles(MemorySource(archive)))


def test_a_ramp_band_to_its_own_resolution_with_its_legend() -> None:
    dem = np.add.outer(np.arange(100.0), np.arange(100.0)) + 300.0
    data, info = rt.build(_band(dem, unit="m"))
    tiles = _tiles(data)
    assert info["tiles"] == len(tiles) > 0 and info["bytes"] == len(data)
    # 32 m pixels: the deepest zoom drawn is 13, the first whose pixel is no wider
    assert info["max_zoom"] == rt.max_zoom_for(_band(dem)) == 13
    assert {z for z, _x, _y in tiles} == set(range(info["min_zoom"], 14))
    leg = info["legend"]
    assert leg["type"] == "ramp" and leg["unit"] == "m" and len(leg["stops"]) == rt.STOPS
    values = [s["value"] for s in leg["stops"]]
    assert values == sorted(values) and values[0] >= 300.0 and values[-1] <= 498.0
    lo, hi = np.percentile(dem, rt.CLIP)
    assert values[0] == pytest.approx(lo, abs=1e-3) and values[-1] == pytest.approx(hi, abs=1e-3)
    w, s, e, n = info["bounds_wgs84"]
    assert w == pytest.approx(LON0) and n == pytest.approx(LAT0) and e > w and s < n


def test_no_value_is_transparent_and_an_empty_band_gives_no_tile() -> None:
    from PIL import Image

    dem = np.full((50, 50), 400.0, dtype=np.float32)
    dem[:, :25] = -9999.0
    data, _info = rt.build(_band(dem, nodata=-9999.0), min_zoom=13, max_zoom=13)
    alphas = [
        np.asarray(Image.open(io.BytesIO(t)).convert("RGBA"))[..., 3] for t in _tiles(data).values()
    ]
    assert any((a == 0).any() for a in alphas) and any((a > 0).any() for a in alphas)
    assert (
        rt.zoom_tiles(
            _band(np.full((10, 10), -9999.0), nodata=-9999.0),
            12,
            rt._merc_bounds((LON0, LAT0 - 0.003, LON0 + 0.003, LAT0)),
        )
        == []
    )


def test_classes_keep_their_colours_and_the_legend_lists_those_present() -> None:
    cover = np.full((60, 60), 10, dtype=np.uint8)
    cover[:, 30:] = 40
    names = {"10": "Tree cover", "40": "Cropland", "80": "Water"}
    band = _band(cover, kind="classes", layer="land_cover", classes=names, nodata=0.0)
    data, info = rt.build(band, min_zoom=13, max_zoom=13)
    leg = info["legend"]
    assert leg == {
        "type": "classes",
        "classes": [
            {"value": 10, "label": "Tree cover", "colour": "#006400"},
            {"value": 40, "label": "Cropland", "colour": "#f096ff"},
        ],
    }
    from pmtiles.reader import MemorySource, Reader
    from pmtiles.tile import TileType

    assert Reader(MemorySource(data)).header()["tile_type"] == TileType.PNG
    rgba = rt.colourise(band, np.array([[10, 40]]), np.array([[True, True]]))
    assert rgba[0, 0, :3].tolist() == [0, 100, 0] and rgba[0, 1, :3].tolist() == [240, 150, 255]


def test_the_hillshade_lights_north_west_slopes() -> None:
    flat = rt.hillshade(_band(np.full((20, 20), 100.0)))
    centre = int(flat.data[10, 10])
    # a flat ground under a sun 45 degrees high reads cos(45 degrees) of full light
    assert centre == pytest.approx(255 * np.cos(np.radians(45)), abs=2)
    rising_east = np.tile(np.arange(20.0) * 10, (20, 1))  # facing west, toward the sun's side
    falling_east = rising_east[:, ::-1]
    lit = rt.hillshade(_band(rising_east)).data[10, 10]
    dark = rt.hillshade(_band(falling_east)).data[10, 10]
    assert lit > centre > dark
    assert flat.layer == "hillshade" and flat.kind == "continuous"
