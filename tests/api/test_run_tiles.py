"""The run's stored rasters drawn as map tiles once the raster store has
landed, a manifest in the page's shape (sub-pages, legend, source, url), the archives served
by range request, and the part in the background pass. Read from the synthetic data, Impact
Observatory from the raster store test's stub."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import context_pass as cp
from gisele.api import raster_store as rs
from gisele.api import run_tiles as rtl
from gisele.api import rwi_credit
from gisele.api.app import STORED_CACHE, create_app
from gisele.core.types import AOI
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore
from tests.api.test_raster_store import _aoi, _io
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LAYERS = {"population", "electrification", "solar", "land_use"}


def _which() -> list[rs.Layer]:
    return [layer for layer in rs.layers(io_reader=_io) if layer.id in LAYERS]


def _store_rasters(store: Any, ctx: Any, run_id: str, aoi: Any) -> dict[str, Any]:
    got = rs.build(store, run_id, ctx, aoi, 2023, which=_which())
    kept = {"version": rs.CODE_VERSION, "pass_version": cp.VERSION, "body": got}
    store.put_bytes(cp.part_path(run_id, rs.PART), json.dumps(kept).encode(), "application/json")
    return got


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory) -> Any:
    return synthetic.build(tmp_path_factory.mktemp("tiles_data"))


def test_every_stored_band_is_drawn_with_its_pages_legend_and_source(
    ctx: Any, tmp_path: Path
) -> None:
    store = LocalStore(tmp_path)
    rasters = _store_rasters(store, ctx, "r_t", _aoi())
    assert rtl.wait_for_rasters(store, "r_t") == rasters
    got = rtl.build(store, "r_t", rasters)
    assert got["missing"] == [] and got["version"] == rtl.VERSION
    by = {e["id"]: e for e in got["layers"]}
    # land use's two years, one band for each other layer
    assert {e["layer"] for e in got["layers"]} == LAYERS
    assert sum(e["layer"] == "land_use" for e in got["layers"]) == 2
    for name, e in by.items():
        assert e["url"] == f"/api/runs/r_t/tiles/{name}.pmtiles" and e["kind"] == "raster"
        assert store.size(rtl.archive_path("r_t", name)) == e["bytes"] > 0
        assert e["tiles"] > 0 and e["min_zoom"] <= e["max_zoom"]
        assert e["source"]["licence"] and e["source"]["dataset"]["id"]
        assert e["legend"]["type"] == ("classes" if e["layer"] == "land_use" else "ramp")
    solar = next(e for e in got["layers"] if e["layer"] == "solar")
    assert solar["theme"] == "resource" and {"page": "resource/sun", "on": True} in solar["pages"]
    assert got["bytes"] == sum(e["bytes"] for e in got["layers"])


def test_a_projected_epoch_says_so_in_its_title_and_legend(ctx: Any, tmp_path: Path) -> None:
    """GHSL's bands after 2020 are projections: the 2030 band is titled and legended "projected",
    the 1975 band is not."""
    store = LocalStore(tmp_path)
    rasters = _store_rasters(store, ctx, "r_p", _aoi())
    pop = next(e for e in rasters["layers"] if e["id"] == "population")
    one = pop["bands"][0]
    built = {
        **pop,
        "id": "built_up",
        "title": "Built-up surface by epoch (GHSL)",
        "bands": [{**one, "band": str(y), "label": str(y)} for y in (1975, 1990, 2020, 2030)],
    }
    got = rtl.build(store, "r_p", {"layers": [built]})
    by = {e["band"]: e for e in got["layers"]}
    assert set(by) == {"1975", "2030"}  # a series draws its first and last epoch
    assert by["2030"]["projected"] and "projected" in by["2030"]["title"]
    assert "projected" in by["2030"]["legend"]["note"]
    assert not by["1975"]["projected"] and "projected" not in by["1975"]["title"]
    assert "note" not in by["1975"]["legend"]
    assert (
        rtl.projected("built_up", "2020") is False
        and rtl.projected("night_lights", "2030") is False
    )


def test_the_part_waits_for_the_store_and_gives_up_when_it_fails(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    naps: list[float] = []
    assert rtl.wait_for_rasters(store, "r_none", wait_s=4.0, poll_s=2.0, sleep=naps.append) is None
    assert naps == [2.0, 2.0]
    record = {"parts": {rs.PART: {"status": "failed"}}}
    store.put_bytes(cp.status_path("r_failed"), json.dumps(record).encode(), "application/json")
    naps.clear()
    assert rtl.wait_for_rasters(store, "r_failed", sleep=naps.append) is None and naps == []
    with pytest.raises(LookupError):
        rtl.body(store, "r_failed")


def test_the_tiles_are_a_part_of_the_background_pass() -> None:
    assert "tiles" in cp.PARTS and cp.EXPECTED_S["tiles"] > 0 and rtl.PART == "tiles"


def test_the_routes_serve_the_manifest_and_the_archives(
    ctx: Any, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    MEMO.clear()
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("tiles_home"))
    )
    orch, data_ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    site = shapely.box(
        synthetic.LON0 - 0.01, synthetic.LAT0 - 0.01, synthetic.LON0 + 0.01, synthetic.LAT0 + 0.01
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(orch, run_id)
    # before the store: nothing to draw, and the page is told so, uncached and unkept
    early = client.get(f"/api/runs/{run_id}/map-layers")
    first = early.json()
    assert first["status"] == "unavailable" and first["layers"] == []
    assert "etag" not in early.headers and early.headers.get("cache-control") is None
    assert cp.read(orch.runs, run_id, rtl.PART) is None
    from gisele.api.runner import aoi_of

    _store_rasters(
        orch.runs,
        data_ctx,
        run_id,
        aoi_of(registry.get_site(str(registry.get_run(run_id)["site_id"]))),
    )
    drawn = client.get(f"/api/runs/{run_id}/map-layers")
    body = drawn.json()
    assert {e["layer"] for e in body["layers"]} == LAYERS
    # drawn once and kept as the pass keeps it (`cp.keep`), whoever drew it first
    kept = json.loads(orch.runs.get_bytes(cp.part_path(run_id, rtl.PART)))
    assert kept == {"version": rtl.CODE_VERSION, "pass_version": cp.VERSION, "body": body}
    assert drawn.headers["cache-control"] == STORED_CACHE and drawn.headers["etag"]
    # the next request reads the kept copy, draws nothing, and gives the same bytes
    archives = {
        k: orch.runs.get_bytes(rtl.archive_path(run_id, e["id"]))
        for k, e in enumerate(body["layers"])
    }

    def no_drawing(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the map layers were drawn again")

    monkeypatch.setattr(rtl, "body", no_drawing)
    monkeypatch.setattr(rtl, "build", no_drawing)
    again = client.get(f"/api/runs/{run_id}/map-layers")
    assert again.status_code == 200 and again.content == drawn.content
    assert again.headers["etag"] == drawn.headers["etag"]
    assert again.headers["cache-control"] == STORED_CACHE
    # a page that holds the answer asks with its ETag and gets 304, no body
    held = client.get(
        f"/api/runs/{run_id}/map-layers", headers={"If-None-Match": drawn.headers["etag"]}
    )
    assert held.status_code == 304 and held.content == b""
    stale = client.get(f"/api/runs/{run_id}/map-layers", headers={"If-None-Match": '"other"'})
    assert stale.status_code == 200 and stale.content == drawn.content
    # the archives were not written again
    assert all(
        orch.runs.get_bytes(rtl.archive_path(run_id, e["id"])) == archives[k]
        for k, e in enumerate(body["layers"])
    )
    url = body["layers"][0]["url"]
    whole = client.get(url)
    assert whole.status_code == 200 and whole.content[:7] == b"PMTiles"
    part = client.get(url, headers={"Range": "bytes=0-126"})
    assert part.status_code == 206 and len(part.content) == 127
    assert client.get(f"/api/runs/{run_id}/tiles/nope-x.pmtiles").status_code == 404
    assert client.get("/api/runs/r_nope/map-layers").status_code == 404
    # a manifest the pass stored before the feedstock cells gets them on
    # read, in the run's own reach, and what is stored is not written again
    stored = {"version": rtl.CODE_VERSION, "pass_version": cp.VERSION, "body": body}
    key = cp.part_path(run_id, rtl.PART)
    orch.runs.put_bytes(key, json.dumps(stored).encode(), "application/json")
    before = orch.runs.get_bytes(key)
    site_aoi = aoi_of(registry.get_site(str(registry.get_run(run_id)["site_id"])))
    centre = site_aoi.shape().centroid
    _feedstock_stub(monkeypatch, float(centre.x), float(centre.y))
    read = client.get(f"/api/runs/{run_id}/map-layers").json()
    feed = [e for e in read["layers"] if e["id"].startswith("feedstock-")]
    assert [e["layer"] for e in feed] == ["feedstock_cereals", "feedstock_cattle"]
    assert [e["id"] for e in feed] == ["feedstock-cereals", "feedstock-cattle"]
    assert feed[0]["disk"]["reach_km"] == 5.0  # the default biomass reach
    assert [e["id"] for e in read["layers"][: len(body["layers"])]] == [
        e["id"] for e in body["layers"]
    ]
    assert orch.runs.get_bytes(key) == before
    # the wealth layer, stored with the older words, is served in both views with the index's credit
    # as its source line (so the release view serves them too), the stored part unchanged
    older = {
        "id": "wealth-cells",
        "layer": "wealth",
        "source": {
            "dataset": {"id": "meta-rwi", "version": "v"},
            "attribution": "Relative Wealth Index, Meta and CIESIN (Chi et al. 2022)",
            "licence": "Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)",
        },
    }
    with_wealth = {**body, "layers": [*body["layers"], older]}
    stored = {"version": rtl.CODE_VERSION, "pass_version": cp.VERSION, "body": with_wealth}
    orch.runs.put_bytes(key, json.dumps(stored).encode(), "application/json")
    kept_bytes = orch.runs.get_bytes(key)
    for view in ("granular", "release"):
        monkeypatch.setenv("GISELE_VIEW", view)
        served = client.get(f"/api/runs/{run_id}/map-layers").json()
        (wealth,) = [e for e in served["layers"] if e["id"] == "wealth-cells"]
        assert wealth["source"]["attribution"] == rwi_credit.CREDIT, view
        assert wealth["source"]["licence"] == "", view
        assert wealth["source"]["dataset"] == {"id": "meta-rwi", "version": "v"}
    assert orch.runs.get_bytes(key) == kept_bytes


def test_the_nearest_town_is_the_nearest_atlas_settlement_of_its_size(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.core.geometry import WGS84, project

    # the synthetic Atlas's settlements are villages: every one counts as a town at 1 person
    monkeypatch.setattr(rtl, "TOWN_PEOPLE", 1)
    town = rtl.nearest_town(ctx, _aoi())
    assert town is not None and town["dre_id"] in {"kgbsufj9cb", "kgbsufjcv8"}
    assert town["people"] >= 1 and town["from"] == "edge"
    edge = project(_aoi().shape(), WGS84, _aoi().crs)
    if town["distance_km"] == 0:
        assert town["line"] is None  # a town inside the site has no line
    else:
        line = shapely.geometry.shape(town["line"])
        end = project(shapely.Point(line.coords[-1]), WGS84, _aoi().crs)
        assert town["distance_km"] == pytest.approx(shapely.distance(edge, end) / 1000, abs=0.01)
    # outside the site: the line from its edge to the nearest village counted as a town
    far = AOI(
        **{
            **_aoi().model_dump(),
            "geometry": shapely.geometry.mapping(
                shapely.box(
                    synthetic.LON0 + 0.2,
                    synthetic.LAT0 - 0.01,
                    synthetic.LON0 + 0.22,
                    synthetic.LAT0 + 0.01,
                )
            ),
        }
    )
    away = rtl.nearest_town(ctx, far)
    assert away is not None and away["distance_km"] > 15 and away["line"]["type"] == "LineString"
    monkeypatch.setattr(rtl, "TOWN_PEOPLE", 10**9)
    assert rtl.nearest_town(ctx, _aoi()) is None


def test_the_wealth_cells_around_the_site_are_a_vector_layer(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The index's 2.4 km cells over the store's box, each with its
    index, error and colour, a legend, and the licence's non-commercial terms; none outside
    the box, and no layer where the country has no index."""
    import numpy as np

    from gisele.core import wealth as cw
    from gisele.core.types import Artefact
    from gisele.data import wealth

    w, s, e, n = rs.box(_aoi())
    xs, ys = cw.tile_xy(np.array([w, e, e + 1.0]), np.array([n, s, s]))
    inside = [
        (x, y) for x in range(int(xs[0]), int(xs[1]) + 1) for y in range(int(ys[0]), int(ys[1]) + 1)
    ]
    cells = [*inside, (int(xs[2]), int(ys[2]))]  # the last lies a degree east, outside
    x = np.array([c[0] for c in cells])
    y = np.array([c[1] for c in cells])
    table = wealth.RwiTable(
        x=x, y=y, key=cw.tile_key(x, y), rwi=np.linspace(-1.0, 1.0, len(cells)),
        err=np.full(len(cells), 0.3), version="test",
    )  # fmt: skip
    monkeypatch.setattr(
        wealth, "read_rwi", lambda _ctx, _iso3: Artefact(payload=table, provenance=())
    )
    layer = rtl.wealth_cells(ctx, _aoi())
    assert layer is not None and layer["kind"] == "vector" and layer["cells"] == len(inside)
    assert {"page": "context/wealth", "on": True} in layer["pages"]
    # The words once: the licence is in them, so the key prints one line
    assert layer["source"]["attribution"] == rwi_credit.CREDIT
    assert layer["source"]["licence"] == ""
    f = layer["data"]["features"][0]
    assert set(f["properties"]) == {"rwi", "error", "colour"} and f["geometry"]["type"] == "Polygon"
    assert len(layer["legend"]["stops"]) == 5 and layer["legend"]["stops"][0]["value"] == -1.5
    monkeypatch.setattr(
        wealth, "read_rwi", lambda _ctx, _iso3: Artefact(payload=None, provenance=())
    )
    assert rtl.wealth_cells(ctx, _aoi()) is None


def _feedstock_stub(monkeypatch: pytest.MonkeyPatch, lon: float, lat: float) -> None:
    """MapSPAM and GLW4 cuts with a cell on the site, one a cell east, one 2 degrees away
    and, for MapSPAM, one with no value (as `test_biomass_reading_api`'s stub)."""
    import pyarrow as pa

    from gisele.api import productive_v2 as pv
    from gisele.core.block5 import biomass as bm
    from gisele.core.types import Mode
    from gisele.data.catalogue import CatalogueEntry

    cereal_cols = [c for cs in bm.CEREALS.values() for c in cs]
    near, far, gap = lon + bm.CELL_DEG, lon + 2.0, lon - bm.CELL_DEG
    spam: dict[str, list[float]] = {"lon": [lon, near, far, gap], "lat": [lat] * 4}
    for c in cereal_cols:
        spam[c] = {
            "maize_t": [10.0, 4.0, 999.0, -1.0],
            "rice_t": [5.0, 0.0, 0.0, float("nan")],
        }.get(c, [0.0, 0.0, 0.0, float("nan")])
    tables = {
        "mapspam-2020": pa.table(spam),
        "glw4": pa.table({"lon": [lon, far], "lat": [lat, lat], "cattle_heads": [40.0, 999.0]}),
    }
    entries = {
        d: CatalogueEntry(
            dataset_id=d,
            version=f"{d}-v",
            iso3="MOZ",
            released="2020",
            mode=Mode.MIRROR,
            uri=f"memory://{d}.parquet",
            format="parquet",
            licence=lic,
            attribution=f"{d} attribution",
            checksum="sha256:x",
        )
        for d, lic in (("mapspam-2020", "CC-BY-SA-4.0"), ("glw4", "CC0-1.0"))
    }
    monkeypatch.setattr(pv, "_extract_table", lambda ctx, d, iso3, fname=None: (tables.get(d), d))
    monkeypatch.setattr(pv, "_entry", lambda ctx, d, iso3: entries.get(d))


def test_the_feedstock_cells_are_the_cuts_the_biomass_reading_counts(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Site and resource, Biomass: MapSPAM's cereal tonnes (on) and GLW4's cattle
    (off), each cell over the store's box with its value, its columns, its share inside the
    reading's own disk and colour; the disk is the run's reach plus the outline's equivalent
    radius; the source is the cut's catalogue entry; no cut, no layer."""
    import math

    import numpy as np

    from gisele.core.block5 import biomass as bm
    from gisele.core.geometry import WGS84, project

    aoi = _aoi()
    c = aoi.shape().centroid
    _feedstock_stub(monkeypatch, float(c.x), float(c.y))
    got = {e["id"]: e for e in rtl.feedstock_cells(ctx, aoi, 5.0)}
    assert set(got) == {"feedstock-cereals", "feedstock-cattle"}
    cereals, cattle = got["feedstock-cereals"], got["feedstock-cattle"]
    assert cereals["pages"] == [{"page": "resource/biomass", "on": True}]
    assert cattle["pages"] == [{"page": "resource/biomass", "on": False}]
    assert cereals["kind"] == cattle["kind"] == "vector" and cereals["theme"] == "resource"
    # the site's cell and the next one east; not the one 2 degrees away, nor the one
    # holding no value
    assert cereals["cells"] == 2 and cattle["cells"] == 1
    first = cereals["data"]["features"][0]["properties"]
    assert (
        first["value"] == 15.0 and first["by"]["maize_t"] == 10.0 and first["by"]["rice_t"] == 5.0
    )
    area = float(project(aoi.shape(), WGS84, aoi.crs).area) / 1e6
    radius = 5.0 + math.sqrt(area / math.pi)
    assert cereals["disk"]["radius_km"] == pytest.approx(radius, abs=1e-3)
    assert cereals["disk"]["reach_km"] == 5.0
    at = (float(c.x), float(c.y))
    share = bm.circle_weight(*at, radius, np.array([at[0]]), np.array([at[1]]), bm.CELL_DEG)
    assert first["in_disk"] == round(float(share[0]), 2) and 0 < first["in_disk"] <= 1
    assert cereals["data"]["features"][1]["properties"]["in_disk"] < first["in_disk"]
    stops = cereals["legend"]["stops"]
    assert len(stops) == 5 and stops[0]["value"] == 0 and stops[-1]["value"] == 15.0
    assert (
        cereals["legend"]["unit"] == "tonnes of cereal a year, as reported"
        and cattle["legend"]["unit"] == "heads of cattle"
        and "placeholders" in cereals["legend"]["note"]
    )
    assert cereals["source"]["licence"] == "CC-BY-SA-4.0"
    assert cereals["source"]["dataset"] == {"id": "mapspam-2020", "version": "mapspam-2020-v"}
    # a wider reach draws a wider disk, so a run's own setting is the disk it counted
    wider = rtl.feedstock_cells(ctx, aoi, 12.0)[0]["disk"]["radius_km"]
    assert wider == pytest.approx(radius + 7.0, abs=1e-3)
    from gisele.api import productive_v2 as pv

    monkeypatch.setattr(pv, "_extract_table", lambda ctx, d, iso3, fname=None: (None, None))
    assert rtl.feedstock_cells(ctx, aoi, 5.0) == []


def test_a_manifest_drawn_before_the_feedstock_gets_it_once_and_never_redrawn(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    aoi = _aoi()
    c = aoi.shape().centroid
    _feedstock_stub(monkeypatch, float(c.x), float(c.y))
    old = {"version": rtl.VERSION, "layers": [{"id": "solar-pvout"}], "missing": [], "bytes": 9}
    got = rtl.with_feedstock(old, ctx, aoi, 5.0)
    assert [e["id"] for e in got["layers"]] == [
        "solar-pvout",
        "feedstock-cereals",
        "feedstock-cattle",
    ]
    assert got["bytes"] == 9 and old["layers"] == [{"id": "solar-pvout"}]  # the input is kept
    assert rtl.with_feedstock(got, ctx, aoi, 5.0) is got  # added once
    waiting = {"version": rtl.VERSION, "status": "unavailable", "layers": []}
    assert rtl.with_feedstock(waiting, ctx, aoi, 5.0) is waiting
    assert rtl.with_feedstock(old, ctx, None, 5.0) is old
    from gisele.api import productive_v2 as pv

    def broken(*_a: Any, **_k: Any) -> Any:
        raise OSError("the cut could not be read")

    monkeypatch.setattr(pv, "_extract_table", broken)
    named = rtl.with_feedstock(old, ctx, aoi, 5.0)
    assert named["layers"] == old["layers"]
    assert named["missing"] == [{"id": "feedstock", "why": "OSError: the cut could not be read"}]
