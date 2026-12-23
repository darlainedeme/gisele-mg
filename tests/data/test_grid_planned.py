"""The planned grid: a dataset of its own, `grid-planned`, per country, in its own catalogue
namespace so no stored run's key moves when it is added.

Planned, under-construction and under-study lines (and an under-construction substation), each row
with its status, voltage, source and the source's own date. Built from raw copies in the private
bucket (`sources/...`), written as a GeoParquet extract and a PMTiles archive in the public bucket.
The arrival scenario, the grid comparison column, the risk row and the batch filter are not built
here.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq
import pytest
import shapely

from gisele.core.types import Status
from gisele.data import grid_planned as gp
from gisele.data import layout
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue
from gisele.data.storage import LocalStore

FIX = Path(__file__).parents[1] / "fixtures" / "grid_planned"


def _bytes(name: str) -> bytes:
    return (FIX / name).read_bytes()


def _wb(country: str, drop: tuple[str, ...] = ()) -> gp.Layer:
    """The Africa layer as configured, with the country swapped in."""
    base = gp.LAYERS["MOZ"][0][0]
    import dataclasses

    return dataclasses.replace(base, country_value=country, drop_sources=drop)


def _uga_layers() -> dict[str, gp.Layer]:
    """Uganda's own layers as configured, by the file each one reads."""
    return {Path(key).name: layer for layer, key in gp.LAYERS["UGA"][1:]}


@pytest.fixture
def stores(tmp_path: Path) -> tuple[LocalStore, LocalStore]:
    MEMO.clear()
    return LocalStore(tmp_path / "public"), LocalStore(tmp_path / "private")


def test_the_namespace_and_constants() -> None:
    assert gp.NAMESPACE == "catalogue-grid-planned-v1"
    assert gp.DATASETS == ("grid-planned", "grid-planned-tiles")
    assert gp.STATUSES == ("planned", "under_construction", "under_study")
    assert gp.MV_MAX_KV == 33.0  # today's connection point rule (MV up to 33 kV)
    assert gp.VERSION.startswith("v1-")
    assert gp.tile_name("moz", gp.VERSION) == f"grid-planned-MOZ-{gp.VERSION}"


def test_read_geojson_strips_the_world_banks_trailer() -> None:
    raw = _bytes("africa_planned.geojson")
    assert raw.rstrip().endswith(b"System.IO.MemoryStream")
    fc = gp.read_geojson(raw)
    assert fc["type"] == "FeatureCollection" and len(fc["features"]) == 6


@pytest.mark.parametrize(
    ("raw", "kv"),
    [("33 kV", 33.0), (220, 220.0), ("220/33 kV", 220.0), (0.0, None), (None, None), ("", None)],
)
def test_voltages_parse(raw: object, kv: float | None) -> None:
    assert gp.parse_kv(raw) == kv


def test_the_africa_layer_for_one_country() -> None:
    t = gp.build("MOZ", [(_wb("Mozambique"), _bytes("africa_planned.geojson"))])
    rows = t.to_pylist()
    # Mozambique's three lines; the decommissioned one and Uganda's are left out
    assert len(rows) == 3
    by_status = {(r["status"], r["voltage_class"]) for r in rows}
    assert by_status == {("planned", "HV"), ("under_construction", "MV"), ("planned", "unknown")}
    unknown = next(r for r in rows if r["voltage_class"] == "unknown")
    assert unknown["voltage_kv"] is None  # 0.0 in the source means no voltage
    for r in rows:
        assert r["feature"] == "line"
        assert r["source"] == "worldbank-africa-grid-20170906"
        assert r["source_date"] == "2017-09-06"
        assert r["licence"] == "CC-BY-4.0"
        assert r["id"].startswith("worldbank-africa-grid-20170906:")
        g = shapely.from_wkb(r["geometry"])
        assert g.is_valid and -180 <= g.bounds[0] <= 180
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)
    assert set(t.column_names) >= {
        "id",
        "geometry",
        "bbox",
        "feature",
        "status",
        "voltage_kv",
        "voltage_class",
        "name",
        "source",
        "source_date",
        "licence",
        "link",
        "year_start",
        "year_end",
    }


def test_the_same_inputs_build_the_same_table() -> None:
    inputs = [(_wb("Mozambique"), _bytes("africa_planned.geojson"))]
    assert gp.build("MOZ", inputs).equals(gp.build("MOZ", inputs))


def test_uganda_takes_its_own_layers_in_place_of_the_continental_rea_lines() -> None:
    """The continental file's Uganda REA lines (6,333 km planned, 304 km under construction)
    are an older cut of what Uganda's own 2016 layers carry (9,348 and 1,036 km, also REA),
    so for Uganda the country layers win: the Africa layer drops its REA rows."""
    uga = _uga_layers()
    inputs = [
        (_wb("Uganda", drop=("REA",)), _bytes("africa_planned.geojson")),
        (
            uga["distribution_lines_2016_proposed.geojson"],
            _bytes("uga_distribution_proposed.geojson"),
        ),
        (
            uga["distribution_lines_2016_under_construction.geojson"],
            _bytes("uga_distribution_under_construction.geojson"),
        ),
        (uga["transmission_lines_planned.geojson"], _bytes("uga_transmission_planned.geojson")),
        (
            uga["transmission_substations_under_construction.geojson"],
            _bytes("uga_transmission_substations_under_construction.geojson"),
        ),
    ]
    rows = gp.build("UGA", inputs).to_pylist()
    wb = [r for r in rows if r["source"] == "worldbank-africa-grid-20170906"]
    assert len(wb) == 1 and wb[0]["voltage_kv"] == 132.0  # the REA line is gone
    prop = [r for r in rows if r["name"] in ("Kyankwanzi extension", "Spur")]
    assert {(r["status"], r["voltage_kv"], r["voltage_class"]) for r in prop} == {
        ("planned", 33.0, "MV"),
        ("planned", 11.0, "MV"),
    }
    uc = next(r for r in rows if r["name"] == "Hoima feeder")
    assert uc["status"] == "under_construction"
    tx = next(r for r in rows if r["name"] == "Masaka-Mbarara")
    assert (tx["status"], tx["voltage_class"], tx["year_start"], tx["year_end"]) == (
        "planned",
        "HV",
        2019,
        2023,
    )
    ss = next(r for r in rows if r["feature"] == "substation")
    assert (ss["status"], ss["voltage_kv"], ss["name"]) == ("under_construction", 220.0, "Kabaale")
    assert all(r["source_date"] for r in rows) and all(r["link"] for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)


def test_the_layers_cover_the_five_countries_from_the_private_copies() -> None:
    assert set(gp.LAYERS) == {"MOZ", "UGA", "KEN", "RWA", "NGA"}
    names = {
        "MOZ": "Mozambique",
        "UGA": "Uganda",
        "KEN": "Kenya",
        "RWA": "Rwanda",
        "NGA": "Nigeria",
    }
    for iso3, layers in gp.LAYERS.items():
        africa, key = layers[0]
        assert africa.country_value == names[iso3]
        assert key == (
            "sources/grid-planned/worldbank-africa-grid-20170906/africagrid20170906planned.geojson"
        )
        assert africa.drop_sources == (("REA",) if iso3 == "UGA" else ())
        for layer, key in layers:
            assert key.startswith("sources/") and layer.licence and layer.link
    assert {Path(k).name for _, k in gp.LAYERS["UGA"][1:]} == {
        "distribution_lines_2016_proposed.geojson",
        "distribution_lines_2016_under_construction.geojson",
        "transmission_lines_planned.geojson",
        "transmission_substations_under_construction.geojson",
    }
    assert all(k.startswith("sources/UGA/energydata-grid-20oct/") for _, k in gp.LAYERS["UGA"][1:])


def _run_moz(public: LocalStore, private: LocalStore) -> list:
    key = "sources/test/africa_planned.geojson"
    private.put_bytes(key, _bytes("africa_planned.geojson"))
    return gp.run(public, private, "MOZ", layers=[(_wb("Mozambique"), key)], log=lambda *_: None)


def test_run_writes_the_extract_the_tiles_and_its_own_namespace(
    stores: tuple[LocalStore, LocalStore],
) -> None:
    public, private = stores
    shared_before = Catalogue.load(public).entries
    entries = _run_moz(public, private)
    assert {e.dataset_id for e in entries} == set(gp.DATASETS)
    # the extract and the archive in the public bucket
    key = layout.extract("MOZ", "grid-planned", gp.VERSION, "grid_planned.parquet")
    assert pq.read_table(public.root / key).num_rows == 3
    assert public.exists(layout.tile(gp.tile_name("MOZ", gp.VERSION)))
    # its own namespace, never the shared catalogue
    cat = gp.load_catalogue(public)
    e = cat.current("grid-planned", "MOZ")
    assert e is not None and e.version == gp.VERSION
    assert e.released == "2017-09-06"  # the newest source date among its layers
    srcs = e.extra["sources"]
    assert [s["source"] for s in srcs] == ["worldbank-africa-grid-20170906"]
    assert srcs[0]["source_date"] == "2017-09-06" and srcs[0]["features"] == 3
    t = cat.current("grid-planned-tiles", "MOZ")
    assert t is not None and t.extra["layer"] == "planned"
    assert Catalogue.load(public).entries == shared_before


def test_fetch_reads_it_back_and_says_when_a_country_has_none(
    stores: tuple[LocalStore, LocalStore],
) -> None:
    public, private = stores
    _run_moz(public, private)
    ctx = DataContext(public=public, catalogue=Catalogue())
    art = gp.fetch(ctx, "MOZ")
    assert art.available and len(art.payload) == 3
    assert art.sources == (f"grid-planned@{gp.VERSION}",)
    assert set(art.payload.columns) >= {"status", "voltage_class", "source", "source_date"}
    none = gp.fetch(ctx, "KEN")
    assert none.status == Status.UNAVAILABLE and len(none.payload) == 0
    assert none.note == "no grid-planned layer for KEN"
