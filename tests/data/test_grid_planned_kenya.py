"""Kenya's planned grid from its own file geodatabase.

`scripts/kenya_grid_expansion.py` reads the geodatabase's line layer into GeoJSON (WGS84, kV) beside
the raw copy; here, a two-line file in that shape stands in for it. Kenya's layer reads it as
candidates of a least-cost plan, "under study", MV at 33 and 11 kV; the World Bank's continental
layer (no Kenya planned lines) stays first; Kenya publishes under its own version, v2, so v1's
content never changes, and v2 becomes the current entry."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gisele.data import grid_planned as gp
from gisele.data import layout
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue
from gisele.data.storage import LocalStore


def _lines() -> bytes:
    """Two projects as the script writes them: a 33 kV and an 11 kV line, WGS84."""

    def f(name: str, kv: float, coords: list[list[float]]) -> dict[str, object]:
        return {
            "type": "Feature",
            "properties": {
                "project_na": name,
                "gis_projec": 1,
                "county": "West Pokot",
                "substation": "ELDORET 132/33KV",
                "feeder": "MOI BARRACKS KITALE 33KV",
                "line_type": "Primary Distribution",
                "voltage_kv": kv,
            },
            "geometry": {"type": "MultiLineString", "coordinates": [coords]},
        }

    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "features": [
            f("ELD-MOI-NRUORO", 33.0, [[35.0, 1.0], [35.01, 1.01]]),
            f("KIT-ENDEBESS", 11.0, [[34.9, 1.05], [34.91, 1.06]]),
        ],
    }
    return json.dumps(fc).encode()


@pytest.fixture
def stores(tmp_path: Path) -> tuple[LocalStore, LocalStore]:
    MEMO.clear()
    return LocalStore(tmp_path / "public"), LocalStore(tmp_path / "private")


def test_kenya_reads_its_own_layer_after_the_world_banks() -> None:
    layers = gp.LAYERS["KEN"]
    assert layers[0][0].source == "worldbank-africa-grid-20170906"
    layer, key = layers[-1]
    assert layer is gp.KENYA_GRID_EXPANSION[0]
    assert key.startswith("sources/KEN/energydata-grid-20oct/grid/")
    assert key.endswith(".lines.geojson")
    assert layer.status == "under_study" and layer.licence == "CC0-1.0"


def test_the_lines_are_under_study_and_mv() -> None:
    t = gp.build("KEN", [(gp.KENYA_GRID_EXPANSION[0], _lines())])
    assert t.num_rows == 2
    assert set(t.column("status").to_pylist()) == {"under_study"}
    assert sorted(t.column("voltage_kv").to_pylist()) == [11.0, 33.0]
    assert set(t.column("voltage_class").to_pylist()) == {"MV"}
    assert set(t.column("source").to_pylist()) == {"ken-grid-expansion-nreca-2018"}
    assert set(t.column("name").to_pylist()) == {"ELD-MOI-NRUORO", "KIT-ENDEBESS"}


def test_kenya_has_its_own_version_and_the_others_keep_v1() -> None:
    assert gp.version_for("KEN") == "v2-2026-10-31" == gp.version_for("ken")
    for iso3 in ("MOZ", "UGA", "RWA", "NGA"):
        assert gp.version_for(iso3) == gp.VERSION


def test_kenyas_run_publishes_v2_and_it_is_current(stores: tuple[LocalStore, LocalStore]) -> None:
    public, private = stores
    key = "sources/test/ken_lines.geojson"
    private.put_bytes(key, _lines())
    entries = gp.run(
        public, private, "KEN", layers=[(gp.KENYA_GRID_EXPANSION[0], key)], log=lambda *_: None
    )
    assert {e.version for e in entries} == {"v2-2026-10-31"}
    assert public.exists(
        layout.extract("KEN", "grid-planned", "v2-2026-10-31", "grid_planned.parquet")
    )
    assert public.exists(layout.tile(gp.tile_name("KEN", "v2-2026-10-31")))
    cur = gp.load_catalogue(public).current("grid-planned", "KEN")
    assert cur is not None and cur.version == "v2-2026-10-31" and cur.released == "2020-08-10"
    art = gp.fetch(DataContext(public=public, catalogue=Catalogue()), "KEN")
    assert art.available and len(art.payload) == 2
    assert art.sources == ("grid-planned@v2-2026-10-31",)


def test_the_map_credits_the_sources_that_gave_the_lines(
    stores: tuple[LocalStore, LocalStore],
) -> None:
    public, private = stores
    key = "sources/test/ken_lines.geojson"
    private.put_bytes(key, _lines())
    world_bank = gp.LAYERS["KEN"][0][0]
    empty = json.dumps({"type": "FeatureCollection", "features": []}).encode()
    private.put_bytes("sources/test/wb_empty.geojson", empty)
    entries = gp.run(
        public,
        private,
        "KEN",
        layers=[(world_bank, "sources/test/wb_empty.geojson"), (gp.KENYA_GRID_EXPANSION[0], key)],
        log=lambda *_: None,
    )
    data = next(e for e in entries if e.dataset_id == "grid-planned")
    # the registry's line names the World Bank and GIZ for every country
    assert "World Bank" in data.attribution
    # the World Bank's layer gave Kenya no line, so the map credits NRECA's plan alone
    assert gp.attribution_of(data) == "NRECA for Kenya's KOSAP and KNES 2018 (CC0)"
    bare = data.model_copy(update={"extra": {}})
    assert gp.attribution_of(bare) == data.attribution


def test_the_layer_names_its_plans_year(stores: tuple[LocalStore, LocalStore]) -> None:
    """The map's credit and title carry the year of each source that gave a line;
    Kenya's lines came from NRECA's plan, released in 2020."""
    from gisele.api import planned_words as pw

    public, private = stores
    key = "sources/test/ken_lines_year.geojson"
    private.put_bytes(key, _lines())
    empty = json.dumps({"type": "FeatureCollection", "features": []}).encode()
    private.put_bytes("sources/test/wb_empty_year.geojson", empty)
    entries = gp.run(
        public,
        private,
        "KEN",
        layers=[
            (gp.LAYERS["KEN"][0][0], "sources/test/wb_empty_year.geojson"),
            (gp.KENYA_GRID_EXPANSION[0], key),
        ],
        log=lambda *_: None,
    )
    data = next(e for e in entries if e.dataset_id == "grid-planned")
    assert pw.credit_of(data) == "NRECA for Kenya's KOSAP and KNES 2018 (CC0), 2020"
    assert pw.years_of(data) == [2020]
    assert pw.title_of(data) == "Planned grid, 2020"
    assert pw.title_of(None) == "Planned grid"
    named = pw.described(data.extra["sources"])
    assert [(s["name"], s["year"], s["features"]) for s in named] == [
        ("World Bank Africa grid map", 2017, 0),
        ("Kenya grid expansion plan (NRECA)", 2020, 2),
    ]
