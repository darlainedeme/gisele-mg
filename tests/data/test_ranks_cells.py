"""The cell figures (section 5, second part): populated cells only, each placed in its
geoBoundaries units by its centre, densities per km2 of each cell's own area, and the site
placed among its units' cells on figures measured the same way."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import h3
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely

from gisele.core.types import Mode
from gisele.data import boundaries as gb
from gisele.data import history as dh
from gisele.data import layout, raster
from gisele.data import ranks_cells as rc
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.precompute import PRECOMPUTE_VERSION
from gisele.data.storage import LocalStore
from tests.data.test_boundaries import _fc, _meta


def _cell(lon: float, lat: float) -> str:
    return str(h3.latlng_to_cell(lat, lon, 8))


@pytest.fixture
def ctx(tmp_path: Path) -> DataContext:
    MEMO.clear()
    store = LocalStore(tmp_path)
    # one province, one district, two posts split at lon 2 (the boundaries test's shapes)
    files = {
        "ADM1": _fc([("P1", "Gaza", shapely.box(0, 0, 4, 2))]),
        "ADM2": _fc([("D1", "Chibuto", shapely.box(0, 0, 4, 2))]),
        "ADM3": _fc(
            [
                ("S-W", "Post West", shapely.box(0, 0, 2, 2)),
                ("S-E", "Post East", shapely.box(2, 0, 4, 2)),
            ]
        ),
    }
    gb.run(
        store,
        "MOZ",
        lambda url: _meta(url.rstrip("/").rsplit("/", 1)[-1]),
        lambda url: files[url.rsplit("-", 1)[-1].removesuffix(".geojson")],
    )
    # four cells: three populated (two in the west, one in the east), one empty
    pts = [(0.5, 1.0, 100.0, 10), (1.5, 1.0, 20.0, 0), (3.0, 1.0, 50.0, 5), (3.5, 1.5, 0.0, 0)]
    table = pa.table(
        {
            "cell_id": [_cell(x, y) for x, y, _p, _b in pts],
            "lon": [x for x, _y, _p, _b in pts],
            "lat": [y for _x, y, _p, _b in pts],
            "population": [p for _x, _y, p, _b in pts],
            "n_buildings": [b for _x, _y, _p, b in pts],
            "hrea_mean": [0.8, None, 0.1, None],
            "n_buildings_hrea": [10, 0, 5, 0],
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink)
    store.put_bytes(layout.precompute("MOZ", PRECOMPUTE_VERSION, "cells", "p0"), sink.getvalue())
    return DataContext(public=store, catalogue=Catalogue())


GHSL_CELL = 0.005  # coarser than the release's 3 arcsec, to keep the test small
BEFORE_M2, ADDED_M2 = 1000.0, 2000.0


def _entry(dataset: str, version: str, uri: str, **extra: Any) -> CatalogueEntry:
    return CatalogueEntry(
        dataset_id=dataset,
        version=version,
        iso3="MOZ",
        mode=Mode.MIRROR,
        uri=uri,
        format="cog",
        crs="EPSG:4326",
        licence="CC BY 4.0",
        attribution="test",
        extra=extra,
    )


def _with_rasters(ctx: DataContext, root: Path) -> DataContext:
    """The fixture's country with a wind mirror (4 m/s plus the longitude, 250 m pixels) and
    a GHSL series whose 2010 to 2020 growth is ADDED_M2 per pixel west of lon 2, none east."""
    import rasterio
    from affine import Affine

    store = ctx.public
    assert isinstance(store, LocalStore)
    cell = 0.0025
    cols = np.arange(int(4 / cell))
    wind = np.tile(4.0 + (cols + 0.5) * cell, (int(2 / cell), 1)).astype(np.float32)
    key = layout.extract("MOZ", "global-wind-atlas", "country_tifs_v4", "MOZ_wind-speed_50m.tif")
    (root / key).parent.mkdir(parents=True, exist_ok=True)
    raster.write_cog(str(root / key), wind, (cell, 0.0, 0.0, 0.0, -cell, 2.0), "EPSG:4326", None)
    Catalogue(
        [_entry("global-wind-atlas", "country_tifs_v4", store.uri(key), height_m=50)]
    ).publish(store)
    w, h = int(4 / GHSL_CELL), int(2 / GHSL_CELL)
    west = (np.arange(w) + 0.5) * GHSL_CELL < 2.0
    bands = {
        "1975": np.zeros((h, w), np.float32),
        "2010": np.full((h, w), BEFORE_M2, np.float32),
        "2020": np.full((h, w), BEFORE_M2, np.float32) + np.where(west, ADDED_M2, 0.0)[None, :],
    }
    path = root / "ghsl.tif"
    profile = {
        "driver": "GTiff",
        "height": h,
        "width": w,
        "count": len(bands),
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": Affine(GHSL_CELL, 0.0, 0.0, 0.0, -GHSL_CELL, 2.0),
    }
    with rasterio.open(path, "w", **profile) as dst:
        for i, (label, arr) in enumerate(bands.items(), start=1):
            dst.write(arr.astype(np.float32), i)
            dst.set_band_description(i, label)
    # Black Marble: 2025's radiance is ten times the pixel's latitude, nodata (nan) east of
    # lon 2.9; 2024 is zero, so reading the wrong year shows
    cell_bm = 0.01
    w, h = int(4 / cell_bm), int(2 / cell_bm)
    lat_mid = 2.0 - (np.arange(h) + 0.5) * cell_bm
    y2025 = np.tile((10.0 * lat_mid)[:, None], (1, w)).astype(np.float32)
    y2025[:, (np.arange(w) + 0.5) * cell_bm > 2.9] = np.nan
    lights = root / "black-marble.tif"
    with rasterio.open(
        lights,
        "w",
        driver="GTiff",
        height=h,
        width=w,
        count=2,
        dtype="float32",
        crs="EPSG:4326",
        nodata=float("nan"),
        transform=Affine(cell_bm, 0.0, 0.0, 0.0, -cell_bm, 2.0),
    ) as dst:
        dst.write(np.zeros((h, w), np.float32), 1)
        dst.set_band_description(1, "2024")
        dst.write(y2025, 2)
        dst.set_band_description(2, "2025")
    dh.publish(
        store,
        [
            _entry("ghsl-built-s", "R2023A", str(path)),
            _entry("ntl-black-marble", "VNP46A4-C2", str(lights)),
        ],
    )
    MEMO.clear()
    return DataContext(public=store, catalogue=Catalogue.load(store))


def cr_version() -> str:
    from gisele.core import ranks as cr

    return cr.CODE_VERSION


def _pixel_m2(lat: float) -> float:
    return (GHSL_CELL * rc.M_PER_DEG * np.cos(np.radians(lat))) * (GHSL_CELL * 110_574.0)


def test_populated_cells_with_their_units_and_densities(ctx: DataContext) -> None:
    table, version = rc.build(ctx, "MOZ", threads=2)
    assert table.num_rows == 3  # the empty cell is left out
    assert version.startswith("ranks-cells/2;precompute=") and ";admin=gbopen-" in version
    assert ";wind=none;ghsl=none;" in version
    rows = {r["cell_id"]: r for r in table.to_pylist()}
    west = rows[_cell(0.5, 1.0)]
    assert (west["admin3_id"], west["admin3"], west["admin2"], west["admin1"]) == (
        "S-W",
        "Post West",
        "Chibuto",
        "Gaza",
    )
    area = h3.cell_area(_cell(0.5, 1.0), "km^2")
    assert west["population_density"] == pytest.approx(100.0 / area)
    assert west["building_density"] == pytest.approx(10.0 / area)
    assert rows[_cell(3.0, 1.0)]["admin3"] == "Post East"
    assert west["hrea_mean"] == 0.8 and np.isnan(rows[_cell(1.5, 1.0)]["hrea_mean"])
    # no wind or GHSL mirror here: the columns are there, empty
    assert np.isnan(west["wind_50m"]) and np.isnan(west["growth_2010_2020"])
    assert np.isnan(west["radiance"]) and version.endswith(f";lights=none;{cr_version()}")


def test_wind_and_growth_per_cell(ctx: DataContext, tmp_path: Path) -> None:
    full = _with_rasters(ctx, tmp_path)
    table, version = rc.build(full, "MOZ", threads=2)
    assert ";wind=country_tifs_v4;ghsl=R2023A;lights=VNP46A4-C2:2025;" in version
    # each source read is kept with its licence in the table's metadata
    kept = {d["dataset"]: d for d in rc.sources_in(table)}
    assert {"global-wind-atlas", "ghsl-built-s", "ntl-black-marble"} <= set(kept)
    assert kept["global-wind-atlas"]["licence"] == "CC BY 4.0"
    assert all(d["licence"] and d["version"] for d in kept.values())
    assert any(d["dataset"].startswith("geoboundaries") for d in kept.values())
    # HREA is read from its host, not catalogued: its licence comes from the sources table
    assert kept["hrea-lightscore"]["licence"] == "CC-BY-4.0"
    assert kept["hrea-lightscore"]["version"] == "v1.1-2020"
    rows = {r["cell_id"]: r for r in table.to_pylist()}
    west, east = rows[_cell(0.5, 1.0)], rows[_cell(3.0, 1.0)]
    # the wind at each cell's centre pixel: 4 m/s plus its longitude, to the pixel
    assert west["wind_50m"] == pytest.approx(4.5, abs=0.0025)
    assert east["wind_50m"] == pytest.approx(7.0, abs=0.0025)
    # growth reads the 2010 and 2020 bands by name (1975 is first in the file), over the
    # cell's square: ADDED_M2 on every west pixel, nothing east
    assert west["growth_2010_2020"] == pytest.approx(ADDED_M2 / _pixel_m2(1.0) * 100, rel=0.02)
    assert east["growth_2010_2020"] == pytest.approx(0.0, abs=1e-9)
    # radiance: 2025's band (not 2024's zeros) at the centre pixel, nan on nodata
    assert west["radiance"] == pytest.approx(10.0 * 0.995, abs=1e-4)
    assert np.isnan(east["radiance"])


def test_a_series_without_both_epochs_gives_no_growth(tmp_path: Path) -> None:
    import rasterio
    from affine import Affine

    path = tmp_path / "short.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=4,
        width=4,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=Affine(0.01, 0, 0, 0, -0.01, 0.04),
    ) as dst:
        dst.write(np.zeros((4, 4), np.float32), 1)
        dst.set_band_description(1, "2010")
    assert rc.read_bands(str(path), (0, 0, 0.04, 0.04), ("2010", "2020")) is None
    got = rc.read_bands(str(path), (0, 0, 0.04, 0.04), ("2010",))
    assert got is not None and len(got[0]) == 1


def test_block_mean_ignores_nodata_and_edges() -> None:
    data = np.array([[1.0, 2.0, 3.0], [4.0, -1.0, 6.0], [7.0, 8.0, 9.0]])
    t = (1.0, 0.0, 0.0, 0.0, -1.0, 3.0)
    # a side just under 3 pixels: a half side of 1 pixel, the 3 x 3 square, nodata left out
    side = 2.9 * rc.M_PER_DEG / 1000
    got = rc.block_mean(data, t, -1.0, np.array([1.5, 0.5]), np.array([1.5, 2.5]), side)
    assert got[0] == pytest.approx(np.mean([1, 2, 3, 4, 6, 7, 8, 9]))
    assert got[1] == pytest.approx(np.mean([1, 2, 4]))  # the corner keeps what is inside


def test_the_site_placed_among_its_posts_cells(
    ctx: DataContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    table, version = rc.build(ctx, "MOZ", threads=2)
    # the site's own cells as the precompute gives them, here one west cell's figures
    figures: dict[str, Any] = {
        "cells": 1,
        "population_density": 60.0,
        "building_density": 5.0,
        "hrea_mean": 0.5,
    }
    monkeypatch.setattr(rc, "site_figures", lambda _ctx, _iso3, _poly: figures)
    out = rc.site_ranks(ctx, table, version, shapely.box(0.4, 0.9, 0.6, 1.1), "MOZ")
    assert out["status"] == "computed" and out["cells"] == 1
    assert out["units"] == {"admin1": "Gaza", "admin2": "Chibuto", "admin3": "Post West"}
    pop = out["indicators"]["population_density"]
    post = pop["levels"][0]
    assert post["level"] == "admin3" and post["name"] == "Post West" and post["n"] == 2
    # below 20 cells, a rank: 60 per km2 sits between the west's two cells
    assert post["shows"] == "rank"
    others = np.array([100.0, 20.0]) / h3.cell_area(_cell(0.5, 1.0), "km^2")
    assert post["rank"] == 1 + int((others > 60.0).sum())
    assert pop["figure_of"] == "the site's own 1 populated cells"
    assert [lv["level"] for lv in pop["levels"]] == ["admin3", "admin2", "admin1", "country"]
    # light at night: of the west's two cells only one holds a value (0.8), so a rank of 2
    light = out["indicators"]["light_at_night"]["levels"][0]
    assert (light["n"], light["rank"]) == (1, 2)
    # wind and growth are left out where the country has neither mirror
    assert set(out["indicators"]) == {"population_density", "building_density", "light_at_night"}
    assert out["indicators"]["population_density"]["source"].startswith("WorldPop")


def test_the_site_placed_on_wind_and_growth(
    ctx: DataContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    full = _with_rasters(ctx, tmp_path)
    table, version = rc.build(full, "MOZ", threads=2)
    # the precompute's own cells give the site's figures (its reader stubbed with the
    # fixture's cells): one west cell inside
    key = layout.precompute("MOZ", PRECOMPUTE_VERSION, "cells", "p0")
    cells = pq.read_table(io.BytesIO(full.public.get_bytes(key)))  # type: ignore[union-attr]
    monkeypatch.setattr(rc, "read_precomputed", lambda _c, _i, _p: (None, cells))
    figures = rc.site_figures(full, "MOZ", shapely.box(0.4, 0.9, 0.6, 1.1))
    assert figures is not None and figures["cells"] == 1
    assert figures["wind_50m"] == pytest.approx(4.5, abs=0.0025)
    out = rc.site_ranks(full, table, version, shapely.box(0.4, 0.9, 0.6, 1.1), "MOZ")
    wind = out["indicators"]["wind"]
    assert wind["source"].startswith("Global Wind Atlas") and wind["unit"] == "m/s"
    post = wind["levels"][0]
    # the west's other cell (lon 1.5) is windier, so the site is second of two
    assert (post["level"], post["n"], post["rank"]) == ("admin3", 2, 2)
    grew = out["indicators"]["growth"]["levels"][-1]
    assert grew["level"] == "country" and grew["n"] == 3
    # radiance is placed among the cells that hold a value: the west's two, not the east's
    bright = out["indicators"]["radiance"]
    assert bright["unit"] == "nW/cm2/sr" and bright["source"].startswith("NASA Black Marble")
    assert bright["levels"][-1]["n"] == 2


def test_a_cell_tables_round_trip(ctx: DataContext, tmp_path: Path) -> None:
    table, version = rc.build(ctx, "MOZ", threads=2)
    private = LocalStore(tmp_path / "private")
    rc.write(private, "MOZ", table, version)
    got = rc.load(private, "MOZ")
    assert got is not None and got[1] == version and got[0].num_rows == 3
    # the licences travel with the stored table and its pointer
    assert rc.sources_in(got[0]) == rc.sources_in(table) != []
    pointer = json.loads(private.get_bytes(f"{rc._prefix('MOZ')}/current.json"))
    assert pointer["sources"] == rc.sources_in(table)
    assert rc.load(private, "KEN") is None
