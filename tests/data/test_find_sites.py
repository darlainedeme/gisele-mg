"""Find sites' country table (`gisele.data.find_sites`): the measurements on synthetic shapes,
the assembled table, its round trip through a store, and the screens read on it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

import numpy as np
import pyarrow as pa
import pytest
import shapely

from gisele.core import screen as cs
from gisele.core.types import RasterWindow
from gisele.data import find_sites as fs
from gisele.data.storage import LocalStore

# three settlements near (35.0, -15.0): 0.01 degree is about 1.07 km east, 1.11 km north
LON0, LAT0 = 35.0, -15.0


def square(cx: float, cy: float, half: float = 0.002) -> shapely.Polygon:
    return shapely.box(cx - half, cy - half, cx + half, cy + half)


def layers() -> fs.Layers:
    pts = [(LON0, LAT0), (LON0 + 0.1, LAT0), (LON0 + 0.2, LAT0 + 0.05)]
    outlines = np.array([square(x, y) for x, y in pts], dtype=object)
    atlas = {
        "geohash": np.array(["kv3", "kv1", "kv2"], dtype=object),
        "village_name": np.array(["Alpha", "Beta", None], dtype=object),
        "admin_cgaz_1": np.array(["Niassa"] * 3, dtype=object),
        "admin_cgaz_2": np.array(["Lago", "Lago", "Sanga"], dtype=object),
        "lon": np.array([p[0] for p in pts]),
        "lat": np.array([p[1] for p in pts]),
        "population": np.array([900.0, 1500.0, 300.0]),
        "num_buildings": np.array([150.0, 400.0, 40.0]),
        "mean_rwi": np.array([-0.4, 0.2, None], dtype=object),
        "has_nightlight": np.array([False, True, False], dtype=object),
        "distance_to_existing_transmission_lines": np.array([60.0, 8.0, 70.0]),
        "distance_to_planned_transmission_lines": np.array([120.0, 90.0, 150.0]),
        "dist_nearest_hub_km": np.array([30.0, 5.0, 40.0]),
    }
    # an OSM MV line running north-south 0.27 km east of Beta's point, 54 m off its outline;
    # gridfinder's 3 km west of Alpha
    osm_mv = np.array(
        [shapely.LineString([(LON0 + 0.1025, LAT0 - 0.1), (LON0 + 0.1025, LAT0 + 0.1)])],
        dtype=object,
    )
    gridfinder = np.array(
        [shapely.LineString([(LON0 - 0.028, LAT0 - 0.1), (LON0 - 0.028, LAT0 + 0.1)])], dtype=object
    )
    substations = np.array([shapely.Point(LON0 + 0.1, LAT0 + 0.1)], dtype=object)
    # a protected area covering the east half of the third settlement
    protected = np.array(
        [shapely.box(LON0 + 0.2, LAT0 + 0.04, LON0 + 0.3, LAT0 + 0.06)], dtype=object
    )
    # radiance: 5 over Beta's pixel, 0 elsewhere (0.01 degree pixels)
    rad = np.zeros((40, 40))
    tr = (0.01, 0.0, LON0 - 0.055, 0.0, -0.01, LAT0 + 0.205)
    win = RasterWindow(rad, tr, "EPSG:4326", None)
    r, c = win.pixel_of(np.array([LON0 + 0.1]), np.array([LAT0]))
    rad[r[0], c[0]] = 5.0
    flood = np.zeros((40, 40))
    r, c = win.pixel_of(np.array([LON0]), np.array([LAT0]))
    flood[r[0], c[0]] = 1.2

    def buildings() -> Iterable[Mapping[str, np.ndarray]]:
        # Alpha: 4 unlit; Beta: 3 lit 75 m from the OSM line, 1 lit 430 m off, 1 unlit
        yield {
            "lon": np.array([LON0] * 4 + [LON0 + 0.1018] * 3 + [LON0 + 0.0985, LON0 + 0.099]),
            "lat": np.array([LAT0] * 4 + [LAT0, LAT0 + 0.001, LAT0 - 0.001, LAT0, LAT0 + 0.001]),
            "hrea_lightscore": np.array([0.1] * 4 + [0.9] * 3 + [0.8, 0.2]),
        }

    return fs.Layers(
        iso3="MOZ",
        atlas=atlas,
        outlines=outlines,
        osm_mv=osm_mv,
        gridfinder=gridfinder,
        substations=substations,
        protected=protected,
        radiance=win,
        radiance_year=2025,
        flood=RasterWindow(flood, tr, "EPSG:4326", None),
        cropland=lambda x, y: np.where(np.asarray(x) < LON0 + 0.05, 1.0, 0.0),
        perennial=np.array(
            [shapely.LineString([(LON0 - 0.01, LAT0 - 0.1), (LON0 - 0.01, LAT0 + 0.1)])],
            dtype=object,
        ),
        cells={
            "lon": np.array([LON0, LON0 + 0.2]),
            "lat": np.array([LAT0, LAT0]),
            "tt_10k_h": np.array([1.5, 3.0]),
            "tt_50k_h": np.array([2.0, 4.0]),
            "mass_ghijklm_25km": np.array([10.0, 1.0]),
        },
        health=(np.array([LON0 + 0.01]), np.array([LAT0])),
        schools=(np.array([LON0 + 0.01, LON0 + 0.02]), np.array([LAT0, LAT0])),
        buildings=buildings,
        versions={"dre-atlas-settlements": "2025-06-10"},
        sources=[{"dataset": "dre-atlas-settlements", "version": "2025-06-10"}],
    )


def test_nearer_keeps_the_winner_and_its_name() -> None:
    km, src = fs.nearer(
        (np.array([3.0, np.nan, 9.0]), "osm"), (np.array([5.0, 2.0, np.nan]), "gridfinder")
    )
    assert km.tolist() == [3.0, 2.0, 9.0]
    assert src.tolist() == ["osm", "gridfinder", "osm"]


def test_grid_points_fall_inside_and_tiny_outlines_still_get_one() -> None:
    big = square(0, 0, 0.01)
    tiny = shapely.Polygon([(1, 1), (1.00001, 1), (1, 1.00001)])
    owner, x, y = fs.grid_points(np.array([big, tiny], dtype=object))
    assert set(owner.tolist()) == {0, 1}
    assert shapely.contains_xy(big, x[owner == 0], y[owner == 0]).all()
    assert (owner == 0).sum() == fs.GRID_N**2


def test_reduce_max_and_share() -> None:
    owner = np.array([0, 0, 1, 1, 1])
    v = np.array([1.0, 3.0, 0.0, 1.0, np.nan])
    assert fs.reduce(owner, v, 3, "max")[:2].tolist() == [3.0, 1.0]
    assert np.isnan(fs.reduce(owner, v, 3, "max")[2])
    assert fs.reduce(owner, v, 3, "mean")[1] == 0.5


def test_disk_points_stay_within_the_radius() -> None:
    owner, x, y = fs.disk_points(np.array([LON0]), np.array([LAT0]), 2.0)
    d = fs.nearest_km(x, y, [shapely.Point(LON0, LAT0)])
    assert d.max() <= 2.05
    assert len(owner) > 100


def test_within_counts_and_nearest() -> None:
    n, km = fs.within(
        np.array([LON0]),
        np.array([LAT0]),
        np.array([LON0 + 0.01, LON0 + 0.2]),
        np.array([LAT0] * 2),
        5,
    )
    assert n.tolist() == [1.0]
    assert km[0] == pytest.approx(1.07, abs=0.02)


def test_area_share() -> None:
    out = fs.area_share(
        np.array([square(0, 0), square(2, 2)], dtype=object), [shapely.box(0, -1, 1, 1)]
    )
    assert out[0] == pytest.approx(0.5)
    assert out[1] == 0.0


def test_assembled_table() -> None:
    t = fs.assemble(layers(), log=lambda _m: None)
    cols = fs.as_columns(t)
    # sorted by geohash: kv1 (Beta), kv2, kv3 (Alpha)
    assert cols["geohash"].tolist() == ["kv1", "kv2", "kv3"]
    beta, third, alpha = 0, 1, 2
    # MV: Beta's OSM line 0.27 km east; Alpha's nearest is gridfinder's, 3 km west
    assert cols["mv_source"][beta] == "osm"
    assert cols["mv_km"][beta] == pytest.approx(0.27, abs=0.02)
    assert cols["mv_source"][alpha] == "gridfinder"
    assert cols["mv_km"][alpha] == pytest.approx(3.0, abs=0.1)
    # HV: no OSM HV line, so the Atlas's distance, named
    assert cols["hv_source"][alpha] == "dre-atlas" and cols["hv_km"][alpha] == 60.0
    # light: Beta's pixel is bright; the others are dark in 2025
    assert cols["radiance"][beta] == 5.0 and cols["radiance"][alpha] == 0.0
    assert cols["radiance_year"][alpha] == 2025
    # the served rule: Beta has 5 buildings with a value, 4 lit, 3 of them within 100 m
    assert cols["lit_share"][beta] == pytest.approx(0.8)
    assert cols["served_share"][beta] == pytest.approx(0.6)
    assert cols["lit_share"][alpha] == 0.0 and cols["served_share"][alpha] == 0.0
    assert np.isnan(cols["lit_share"][third])
    # half of the third settlement lies in the protected area; Alpha sits in the flood
    assert cols["protected_share"][third] == pytest.approx(0.5, abs=0.01)
    assert cols["flood_share"][alpha] == 1.0 and cols["flood_share"][beta] == 0.0
    # cropland west of 35.05, with a river 1 km west of Alpha
    assert cols["perennial_km"][alpha] == pytest.approx(1.07, abs=0.05)
    assert cols["cropland_near_water"][alpha] > 0.5
    assert cols["cropland_near_water"][beta] == 0.0
    # services within 5 km of Alpha; the nearest cell's travel times
    assert cols["health_n"][alpha] == 1 and cols["school_n"][alpha] == 2
    assert cols["tt_town_h"][alpha] == 1.5 and cols["tt_50k_h"][third] == 4.0
    # density over the outline's own area (a 0.004 degree square, about 0.19 km2)
    assert cols["density"][beta] == pytest.approx(400 / cols["area_km2"][beta], rel=1e-3)
    # wealth stays a column, as the Atlas gives it
    assert cols["rwi"][alpha] == -0.4 and np.isnan(cols["rwi"][third])


def test_round_trip_and_the_screens_read_it(tmp_path: object) -> None:
    store = LocalStore(tmp_path)  # type: ignore[arg-type]
    lay = layers()
    t = fs.assemble(lay, log=lambda _m: None)
    key = fs.write(store, "MOZ", t, fs.version_of(lay), lay.sources)
    got = fs.load(store, "MOZ")
    assert got is not None
    assert got.version.startswith(cs.CODE_VERSION)
    assert got.sources[0]["dataset"] == "dre-atlas-settlements"
    assert key.endswith(".parquet") and got.table.num_rows == 3
    cols = got.columns
    region = np.ones(3, dtype=bool)
    r = cs.screen(cols, region, cs.settings_from({"screens": {"buildings": {"value": 100}}}))
    # at the defaults none passes: Beta is lit and near a line, the third settlement is
    # small and half protected, and Alpha is 3 km from gridfinder's line and in the flood
    assert [cols["geohash"][i] for i in r.order] == []
    # with the MV distance at 2 km and the flood screen off, Alpha passes
    s = cs.settings_from({"screens": {"mv": {"value": 2.0}, "flood": {"on": False}}})
    r = cs.screen(cols, region, s)
    assert [cols["geohash"][i] for i in r.order] == ["kv3"]
    row = {k: v[r.order[0]] for k, v in cols.items()}
    lines = cs.reasons(row, s)
    assert any("gridfinder, predicted" in line for line in lines)


def test_coverage_counts_values() -> None:
    t = pa.table({"a": [1.0, None, float("nan")], "b": ["x", None, "y"]})
    assert fs.coverage(t) == {"rows": 3, "a": 1, "b": 2}


def test_smoke_rows_take_one_province_in_geohash_order() -> None:
    admin1 = np.array(["Niassa", "Tete", "Niassa", "Niassa", None], dtype=object)
    geohash = np.array(["kv9", "kv1", "kv2", "kv5", "kv0"], dtype=object)
    assert fs.smoke_rows(admin1, geohash, 2).tolist() == [2, 3]


def test_partitions_for_keeps_the_neighbours() -> None:
    import h3

    got = fs.partitions_for(np.array([LON0]), np.array([LAT0]), 5)
    home = h3.latlng_to_cell(LAT0, LON0, 5)
    assert home in got and len(got) == 7


def test_built_countries_reads_the_pointers(tmp_path: object) -> None:
    store = LocalStore(tmp_path)  # type: ignore[arg-type]
    assert fs.built_countries(store) == []
    lay = layers()
    fs.write(store, "MOZ", fs.assemble(lay, log=lambda _m: None), fs.version_of(lay), [])
    assert fs.built_countries(store) == ["MOZ"]


def test_the_build_reads_the_mirrors(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real readers, not hand-made layers: the build on the synthetic mirrors gives one
    row per Atlas settlement, every column the screens read, and the sources it used."""
    import re
    import sys

    from gisele.data import raster
    from gisele.data.adapters import MEMO
    from tests.fixtures import synthetic

    if sys.platform == "win32":
        # a local store's file URL gives GDAL "/C:/..." on Windows; CI runs Linux
        real = raster.gdal_path

        def windows_path(url: str) -> tuple[object, object, dict[str, str]]:
            path, session, extra = real(url)
            p = str(path)
            return (p[1:] if re.match(r"^/[A-Za-z]:/", p) else p), session, extra

        monkeypatch.setattr(raster, "gdal_path", windows_path)
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("find_build"), official=True)
    logs: list[str] = []
    loaded = fs.build(ctx, "MOZ", threads=2, log=logs.append)
    t = loaded.table
    atlas = ctx.entry("dre-atlas-settlements", "MOZ")
    assert atlas is not None
    assert t.num_rows > 0
    assert set(cs.columns_needed()) <= set(t.column_names)
    assert loaded.version.startswith(f"{cs.CODE_VERSION};")
    used = {s["dataset"] for s in loaded.sources}
    assert {"dre-atlas-settlements", "grid-lines", "overture-land-use", "overture-segments"} <= used
    assert {"misau-health-facilities", "ingd-schools", "esa-worldcover"} <= used
    # each point list says how many rows it left out (none in the fixture's)
    left = {s["dataset"]: s.get("rows_left_out") for s in loaded.sources}
    assert left["misau-health-facilities"] == 0 and left["ingd-schools"] == 0
    cols = fs.as_columns(t)
    assert set(cols["mv_source"]) <= {"osm", "gridfinder", None}
    assert np.isfinite(cols["mv_km"]).any()
    assert np.isfinite(cols["road_km"]).any() and np.isfinite(cols["health_km"]).all()
    # the screens and the ranking run on it
    r = cs.screen(cols, np.ones(t.num_rows, dtype=bool), cs.defaults())
    assert r.region_n == t.num_rows


def test_points_off_the_earth_are_left_out_not_fatal() -> None:
    big = np.finfo(np.float64).max
    plon = np.array([LON0 + 0.01, np.nan, big, LON0 + 0.02, 200.0])
    plat = np.array([LAT0, LAT0, LAT0, LAT0, LAT0])
    x, _y, dropped = fs.finite_points(plon, plat)
    assert dropped == 3 and len(x) == 2
    n, near = fs.within(np.array([LON0, np.nan]), np.array([LAT0, LAT0]), plon, plat, 5)
    assert n[0] == 2.0 and near[0] == pytest.approx(1.07, abs=0.02)
    assert np.isnan(n[1]) and np.isnan(near[1])
    # every point off the earth: no tree, no error
    n, near = fs.within(np.array([LON0]), np.array([LAT0]), np.array([np.nan]), np.array([0.0]), 5)
    assert n.tolist() == [0.0] and np.isnan(near[0])


def test_nearest_cell_skips_cells_and_settlements_off_the_earth() -> None:
    clon = np.array([np.inf, LON0, LON0 + 0.2])
    clat = np.array([LAT0, LAT0, LAT0])
    i = fs.nearest_cell(np.array([LON0 + 0.19, LON0, np.nan]), np.array([LAT0] * 3), clon, clat)
    assert i.tolist() == [2, 1, -1]


def test_a_left_out_count_reaches_the_sources() -> None:
    from gisele.data import sources as src

    rows = fs._sources(
        {"misau-health-facilities": "2019-03-21"}, src, {"misau-health-facilities": 4}
    )
    assert rows[0]["rows_left_out"] == 4
    assert "rows_left_out" not in fs._sources({"grid-lines": "v1"}, src, {})[0]
