"""Existing and planned mini-grids: one dataset, `minigrids`, one file a country, any number of
sources in it, every point with its own source, date and tag. Its own catalogue namespace, so no
stored run's key moves. Kenya's off-grid service-area files first (CC0, NRECA planning work
2017-18): existing (KPLC's list), under development and proposed KOSAP mini-grids. The new-site file
(its daily energy disagrees with its peak in all 152 rows) and the SHS markets are not read. The
served rule and the batch filter are not built.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import shapely

from gisele.core.types import Status
from gisele.data import layout
from gisele.data import minigrids as dm
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue
from gisele.data.storage import LocalStore

FIX = Path(__file__).parents[1] / "fixtures" / "minigrids"
KEN_FILES = {
    "existing_minigrids.json": "ken_existing_minigrids.json",
    "minigrid_under_development.json": "ken_minigrid_under_development.json",
    "proposed_kosap_minigrid.json": "ken_proposed_kosap_minigrid.json",
}
MOZ_TEST = dm.Layer(
    source="test-moz-minigrids",
    source_date="2026-10-20",
    licence="CC0-1.0",
    link="https://example.org/test-minigrids",
    tag="measured",
    status_field="status",
    status_map={"existing": "existing", "planned": "planned"},
    name_field="name",
    operator_field="operator",
    capacity_field="capacity_kw",
    connections_field="connections",
    year_field="year",
)


def _ken_inputs() -> list[tuple[dm.Layer, bytes]]:
    return [
        (layer, (FIX / KEN_FILES[Path(key).name]).read_bytes()) for layer, key in dm.LAYERS["KEN"]
    ]


@pytest.fixture
def stores(tmp_path: Path) -> tuple[LocalStore, LocalStore]:
    MEMO.clear()
    return LocalStore(tmp_path / "public"), LocalStore(tmp_path / "private")


def test_the_namespace_and_constants() -> None:
    assert dm.NAMESPACE == "catalogue-minigrids-v1"
    assert dm.DATASETS == ("minigrids",)
    assert dm.STATUSES == ("existing", "under_development", "planned", "potential")
    assert dm.MERGE_M == 500.0
    assert dm.VERSION.startswith("v1-")


def test_points_read_from_kenyas_utm_geojson_and_its_esri_json() -> None:
    existing, udev, _kosap = dm.LAYERS["KEN"]
    pts = dm.read_points((FIX / "ken_existing_minigrids.json").read_bytes(), existing[0])
    (g, props), _ = pts
    assert (g.x, g.y) == pytest.approx((34.10, 4.25), abs=1e-5)  # from EPSG:32737
    assert props["Name"] == "Lokituang"
    esri = dm.read_points((FIX / "ken_minigrid_under_development.json").read_bytes(), udev[0])
    assert len(esri) == 1
    g, props = esri[0]
    assert (g.x, g.y) == pytest.approx((36.0573, 3.0019), abs=1e-5)
    assert props["Remarks"] == "Under Development"


def test_kenya_builds_with_statuses_tags_and_the_merge() -> None:
    rows = dm.build("KEN", _ken_inputs()).to_pylist()
    by = {r["name"]: r for r in rows}
    assert set(by) == {"Lokituang", "Kakuma", "Chepropoi", "Kerio"}
    # KOSAP's "Existing" Lokituang lies 300 m from KPLC's: one row, both sources
    lok = by["Lokituang"]
    assert lok["status"] == "existing" and lok["tag"] == "measured"
    assert lok["source"] == "kplc-existing-minigrids-2017; nreca-kosap-proposed-minigrids-2017"
    assert lok["potential_customers"] == 437  # the first source's, KPLC's
    assert by["Kakuma"]["status"] == "existing"
    assert by["Chepropoi"]["status"] == "planned" and by["Chepropoi"]["tag"] == "proxy"
    # the under-development file's Status says "Potential"; its Remarks carry the status
    assert by["Kerio"]["status"] == "under_development"
    for r in rows:
        assert r["capacity_kw"] is None and r["connections"] is None and r["year"] is None
        assert r["service_area"] is None
        assert r["source_date"] == "2017" and r["licence"] == "CC0-1.0" and r["link"]
        assert shapely.from_wkb(r["geometry"]).geom_type == "Point"
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)


def test_a_polygon_is_a_service_area_with_its_point() -> None:
    rows = dm.build(
        "MOZ", [(MOZ_TEST, (FIX / "moz_test_minigrids.geojson").read_bytes())]
    ).to_pylist()
    by = {r["name"]: r for r in rows}
    chic = by["Chicumbane"]
    area = shapely.from_wkb(chic["service_area"])
    point = shapely.from_wkb(chic["geometry"])
    assert area.geom_type == "Polygon" and area.contains(point)
    vila = by["Vila Nova"]
    assert (vila["operator"], vila["capacity_kw"], vila["connections"], vila["year"]) == (
        "FUNAE",
        30.0,
        210,
        2019,
    )
    assert by["Mavume"]["status"] == "planned" and by["Mavume"]["operator"] is None


def test_the_same_inputs_build_the_same_table() -> None:
    assert dm.build("KEN", _ken_inputs()).equals(dm.build("KEN", _ken_inputs()))


def test_the_layers_read_kenyas_three_files_and_nothing_else() -> None:
    assert set(dm.LAYERS) == {"KEN"}
    keys = [k for _, k in dm.LAYERS["KEN"]]
    assert [Path(k).name for k in keys] == list(KEN_FILES)
    assert all(k.startswith("sources/KEN/energydata-grid-20oct/minigrids/") for k in keys)
    tags = [layer.tag for layer, _ in dm.LAYERS["KEN"]]
    assert tags == ["measured", "proxy", "proxy"]
    for layer, _ in dm.LAYERS["KEN"]:
        assert layer.licence == "CC0-1.0" and layer.source_date == "2017"
        assert "kenya-overview-of-off-grid-electricity-service-areas" in layer.link


def _run_moz(public: LocalStore, private: LocalStore) -> list:
    key = "sources/test/moz_test_minigrids.geojson"
    private.put_bytes(key, (FIX / "moz_test_minigrids.geojson").read_bytes())
    return dm.run(public, private, "MOZ", layers=[(MOZ_TEST, key)], log=lambda *_: None)


def test_run_writes_the_extract_and_its_own_namespace(
    stores: tuple[LocalStore, LocalStore],
) -> None:
    public, private = stores
    shared_before = Catalogue.load(public).entries
    entries = _run_moz(public, private)
    assert [e.dataset_id for e in entries] == ["minigrids"]
    key = layout.extract("MOZ", "minigrids", dm.VERSION, "minigrids.parquet")
    assert pq.read_table(public.root / key).num_rows == 3
    e = dm.load_catalogue(public).current("minigrids", "MOZ")
    assert e is not None and e.version == dm.VERSION and e.released == "2026-10-20"
    assert e.extra["sources"] == [
        {
            "source": "test-moz-minigrids",
            "source_date": "2026-10-20",
            "licence": "CC0-1.0",
            "link": "https://example.org/test-minigrids",
            "tag": "measured",
            "features": 3,
        }
    ]
    assert Catalogue.load(public).entries == shared_before


def test_fetch_reads_it_back_and_a_country_without_a_list_says_so(
    stores: tuple[LocalStore, LocalStore],
) -> None:
    public, private = stores
    _run_moz(public, private)
    ctx = DataContext(public=public, catalogue=Catalogue())
    art = dm.fetch(ctx, "MOZ")
    assert art.available and len(art.payload) == 3
    assert art.sources == (f"minigrids@{dm.VERSION}",)
    none = dm.fetch(ctx, "UGA")
    assert none.status == Status.UNAVAILABLE and len(none.payload) == 0
    assert none.note == "no mini-grid list for UGA"


def test_a_layer_can_be_swapped_without_code() -> None:
    """Any country's file plugs in by a column map: the same reader, another Layer."""
    other = dataclasses.replace(MOZ_TEST, source="another-list", tag="proxy")
    rows = dm.build("MOZ", [(other, (FIX / "moz_test_minigrids.geojson").read_bytes())]).to_pylist()
    assert {r["source"] for r in rows} == {"another-list"} and {r["tag"] for r in rows} == {"proxy"}
