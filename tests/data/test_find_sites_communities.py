"""Find sites' communities (`gisele.data.find_sites_communities`): the anchor-based radius merge
with no chaining, the aggregation, and the community tables stored beside the settlement table
without moving it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest
import shapely

from gisele.core import screen as cs
from gisele.data import find_sites as fs
from gisele.data import find_sites_communities as fc
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore

LON0, LAT0 = 35.0, -15.0
M_PER_DEG_LON = 111_320 * np.cos(np.radians(LAT0))


def _box_m(x0: float, x1: float) -> shapely.Polygon:
    return shapely.box(x0, 0.0, x1, 100.0)


def test_no_chaining_a_member_never_brings_in_its_own_neighbours() -> None:
    # A (300 buildings), B 300 m from A's edge, C 300 m from B's edge but 700 m from A's
    geoms = np.array(
        [_box_m(0, 100), _box_m(400, 500), _box_m(800, 900), _box_m(5000, 5100)], dtype=object
    )
    buildings = np.array([300.0, 50.0, 40.0, 10.0])
    ids = ["a", "b", "c", "d"]
    assert fc.merge(geoms, buildings, ids, 500).tolist() == [0, 0, 1, 2]
    # at 1,000 m, C is within reach of the anchor's edge itself
    assert fc.merge(geoms, buildings, ids, 1000).tolist() == [0, 0, 0, 1]
    # the largest anchors first, whatever the rows' order
    assert fc.merge(geoms[::-1], buildings[::-1], ids[::-1], 500).tolist() == [2, 1, 0, 0]


def test_a_tie_goes_to_the_smaller_id_and_a_missing_outline_stands_alone() -> None:
    geoms = np.array([_box_m(0, 100), _box_m(400, 500), None], dtype=object)
    labels = fc.merge(geoms, np.array([100.0, 100.0, 500.0]), ["z", "y", "x"], 500)
    # x (no outline) anchors first and takes no one; then y, the smaller id, anchors z
    assert labels.tolist() == [1, 1, 0]


def _cols() -> tuple[dict[str, Any], np.ndarray]:
    """Three outlines near (35, -15): Alpha and Beta 200 m apart, Gamma 3 km away."""
    w = 0.002  # degrees, about 215 m across
    gap = 200 / M_PER_DEG_LON
    xs = [LON0, LON0 + w + gap, LON0 + 0.03]
    geoms = np.array([shapely.box(x, LAT0, x + w, LAT0 + w) for x in xs], dtype=object)
    cols: dict[str, Any] = {
        "geohash": np.array(["kv2", "kv1", "kv3"], dtype=object),
        "village_name": np.array(["Alpha", "Beta", "Gamma"], dtype=object),
        "admin_cgaz_1": np.array(["Niassa", "Niassa", "Niassa"], dtype=object),
        "admin_cgaz_2": np.array(["Lago", "Sanga", "Lago"], dtype=object),
        "lon": np.array([x + w / 2 for x in xs]),
        "lat": np.full(3, LAT0 + w / 2),
        "num_buildings": np.array([300.0, 100.0, 50.0]),
        "population": np.array([1500.0, 500.0, 250.0]),
        "area_km2": np.array([0.046, 0.046, 0.046]),
        "mv_km": np.array([7.0, 6.2, 12.0]),
        "mv_source": np.array(["osm", "gridfinder", "osm"], dtype=object),
        "radiance": np.array([0.0, 1.5, 0.0]),
        "health_n": np.array([1.0, 2.0, 0.0]),
        "tt_town_h": np.array([np.inf, 1.2, 2.0]),
        "rwi": np.array([-0.4, np.nan, 0.1]),
        "served_share": np.array([0.0, 0.5, 0.0]),
    }
    return cols, geoms


def test_the_aggregation_follows_the_script() -> None:
    cols, geoms = _cols()
    tr = fc.projection(cols["lon"], cols["lat"])
    gm = fc.to_metres(geoms, tr)
    labels = fc.merge(gm, cols["num_buildings"], cols["geohash"], 500)
    assert labels.tolist() == [0, 0, 1]
    t = fc.aggregate(cols, labels, gm, tr)
    rows = {r["geohash"]: r for r in t.to_pylist()}
    assert list(rows) == ["kv2", "kv3"]  # sorted by the anchor's id
    a = rows["kv2"]
    # the anchor's name and provinces; the members, anchor first
    assert a["village_name"] == "Alpha" and a["admin_cgaz_2"] == "Lago"
    assert a["members"] == 2 and a["member_ids"] == "kv2;kv1"
    assert a["member_names"] == "Alpha|Beta"
    # sums, the nearest distance with its member's source, the most, weighted shares
    assert a["num_buildings"] == 400 and a["population"] == 2000
    assert a["area_km2"] == pytest.approx(0.092)
    assert a["mv_km"] == 6.2 and a["mv_source"] == "gridfinder"
    assert a["radiance"] == 1.5 and a["health_n"] == 2
    assert a["tt_town_h"] == 1.2  # a member with no route does not hide one with a route
    assert a["rwi"] == pytest.approx(-0.4)  # Beta has no index: Alpha's alone
    assert a["served_share"] == pytest.approx(0.5 * 100 / 400)
    # density over the hull, which spans both outlines and the gap between them
    assert a["hull_km2"] > a["area_km2"]
    assert a["density"] == pytest.approx(400 / a["hull_km2"], rel=1e-3)
    # the point is the hull's centre, between the two outlines
    assert cols["lon"][0] < a["lon"] < cols["lon"][1]
    # a single outline is its own community, as it was
    g = rows["kv3"]
    assert g["members"] == 1 and g["member_ids"] == "kv3" and g["mv_source"] == "osm"
    assert g["num_buildings"] == 50 and g["density"] == pytest.approx(50 / g["hull_km2"], rel=1e-3)


def test_the_screens_read_a_community_table_as_they_read_the_settlement_table() -> None:
    from tests.data.test_find_sites import layers

    settled = fs.as_columns(fs.assemble(layers(), log=lambda _m: None))
    lon, lat = settled["lon"], settled["lat"]
    tr = fc.projection(lon, lat)
    gm = fc.to_metres(np.asarray(shapely.buffer(shapely.points(lon, lat), 0.001), dtype=object), tr)
    labels = fc.merge(gm, settled["num_buildings"], settled["geohash"], 500)
    t = fc.aggregate(settled, labels, gm, tr)
    assert set(cs.columns_needed()) <= set(t.column_names)
    loaded = fs.from_table(t)
    r = cs.screen(loaded.columns, np.ones(t.num_rows, dtype=bool), cs.defaults())
    assert r.region_n == t.num_rows


def test_units_and_distances() -> None:
    assert fc.UNITS == ("communities-500m", "communities-1000m", "outlines")
    assert fc.DEFAULT_UNIT == "communities-500m"
    assert fc.distance_of("communities-1000m") == 1000 and fc.distance_of("outlines") is None
    assert (
        fc.table_unit("outlines") is None
        and fc.table_unit("communities-500m") == "communities-500m"
    )


def test_the_build_writes_beside_the_settlement_table_and_never_moves_it(
    tmp_path_factory: pytest.TempPathFactory, tmp_path: Path
) -> None:
    from tests.fixtures import synthetic

    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("communities_data"), official=True)
    atlas = ctx.entry("dre-atlas-settlements", "MOZ")
    assert atlas is not None
    from gisele.data import geoparquet
    from gisele.data.adapters import _key_of

    assert ctx.public is not None
    st = geoparquet.read_all(ctx.public, _key_of(ctx.public, atlas.uri))
    shapes = shapely.from_wkb(st.column("geometry").to_numpy(zero_copy_only=False))
    c = shapely.centroid(shapes)
    n = st.num_rows
    # a settlement table on the atlas's own ids (its other figures are not this test's)
    table = pa.table(
        {
            "geohash": pa.array([str(g) for g in st.column("geohash").to_pylist()]),
            "village_name": pa.array([f"S{i}" for i in range(n)]),
            "admin_cgaz_1": pa.array(["Niassa"] * n),
            "admin_cgaz_2": pa.array(["Lago"] * n),
            "lon": pa.array(shapely.get_x(c)),
            "lat": pa.array(shapely.get_y(c)),
            "num_buildings": pa.array(np.arange(n, 0, -1, dtype=float) * 10),
            "mv_km": pa.array(np.linspace(1, 20, n)),
            "mv_source": pa.array(["osm"] * n),
        }
    )
    private = LocalStore(tmp_path)
    key = fs.write(
        private, "MOZ", table, "find-sites/1;test", [{"dataset": "dre-atlas-settlements"}]
    )
    built = dict(fc.build(ctx, private, "MOZ", log=lambda _m: None))
    assert list(built) == ["communities-500m", "communities-1000m"]
    for unit, loaded in built.items():
        t = loaded.table
        ids = [i for m in t.column("member_ids").to_pylist() for i in m.split(";")]
        # every settlement in exactly one community
        assert sorted(ids) == sorted(table.column("geohash").to_pylist())
        assert sum(t.column("members").to_pylist()) == n
        assert loaded.version.startswith("find-sites/1;test;find-sites-communities/1;merge_m=")
        assert loaded.sources[-1]["dataset"] == "find-sites-communities"
        fs.write(private, "MOZ", loaded.table, loaded.version, loaded.sources, unit=unit)
    # the larger distance never makes more communities
    assert built["communities-1000m"].table.num_rows <= built["communities-500m"].table.num_rows
    # stored in their own folders: the settlement table, its pointer and its country list stay
    MEMO.clear()
    settlement = fs.load(private, "MOZ")
    assert settlement is not None and settlement.table.num_rows == n
    assert fs.pointer_key("MOZ") == f"{fs._prefix('MOZ')}/current.json"
    assert fs.table_key("MOZ", "find-sites/1;test") == key
    assert fs.built_countries(private) == ["MOZ"]
    got = fs.load(private, "MOZ", "communities-500m")
    assert got is not None and got.table.num_rows == built["communities-500m"].table.num_rows
    assert fs.load(private, "MOZ", "communities-2000m") is None


def test_a_name_holding_the_separator_keeps_the_names_beside_their_ids() -> None:
    cols, geoms = _cols()
    cols["village_name"] = np.array(["Alpha | North", "Beta", "Gamma"], dtype=object)
    tr = fc.projection(cols["lon"], cols["lat"])
    gm = fc.to_metres(geoms, tr)
    t = fc.aggregate(cols, fc.merge(gm, cols["num_buildings"], cols["geohash"], 500), gm, tr)
    a = next(r for r in t.to_pylist() if r["geohash"] == "kv2")
    assert a["member_names"].split("|") == ["Alpha / North", "Beta"]
    assert len(a["member_names"].split("|")) == len(a["member_ids"].split(";"))
