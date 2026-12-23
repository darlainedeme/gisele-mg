"""The planned grid through the API on the synthetic site: the layer published in its own namespace,
the distances and the map layer assembled on request for a run, nothing of a stored run moving (a
new run reads the plan in block 1 since block1/17), and the national tiles listed for the map.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core.types import Status
from gisele.data import grid_planned as gp
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
FIX = Path(__file__).parents[1] / "fixtures" / "grid_planned"


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("planned_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("planned_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    orch, _ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    from gisele.api.runner import aoi_of

    aoi = aoi_of(registry.get_site(str(registry.get_run(run_id)["site_id"])))
    digest_before = orch.catalogue_digest(aoi)
    stored_before = orch.read(run_id, "block1", "output.json")
    # publish the planned layer for Mozambique into the site's own public store
    private = LocalStore(tmp_path_factory.mktemp("planned_private"))
    key = "sources/test/africa_planned.geojson"
    private.put_bytes(key, (FIX / "africa_planned.geojson").read_bytes())
    africa = dataclasses.replace(gp.LAYERS["MOZ"][0][0], country_value="Mozambique")
    gp.run(ctx.public, private, "MOZ", layers=[(africa, key)], log=lambda *_: None)
    return {
        "client": client,
        "run_id": run_id,
        "orch": orch,
        "aoi": aoi,
        "digest_before": digest_before,
        "stored_before": stored_before,
    }


def test_the_distances_for_a_run(env: dict[str, Any]) -> None:
    c = env["client"]
    r = c.get(f"/api/runs/{env['run_id']}/grid-planned")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True
    rows = {row["key"]: row for row in body["rows"]}
    hv = rows["grid.planned.hv.edge_km"]["value"]
    assert hv["status"] == Status.COMPUTED.value and hv["unit"] == "km" and hv["tag"] == "proxy"
    assert hv["value"] == pytest.approx(19.3, abs=0.4)
    assert hv["sources"] == [f"grid-planned@{gp.VERSION}"]
    assert "2017-09-06" in hv["note"]
    mv = rows["grid.under_construction.mv.edge_km"]["value"]
    assert mv["value"] == pytest.approx(7.7, abs=0.3)
    assert rows["grid.planned.mv.edge_km"]["value"]["status"] == Status.UNAVAILABLE.value
    assert body["sources"] == [
        {
            "source": "worldbank-africa-grid-20170906",
            "source_date": "2017-09-06",
            "licence": "CC-BY-4.0",
            "link": gp.LAYERS["MOZ"][0][0].link,
            "features": 3,
            "name": "World Bank Africa grid map",
            "year": 2017,
        }
    ]


def test_the_headline_planned_distance_and_its_line(env: dict[str, Any]) -> None:
    """The distance the page states, from the site's edge to the nearest planned
    or under-construction line of any voltage, and the line it reads, with its source in plain words
    and its year."""
    body = env["client"].get(f"/api/runs/{env['run_id']}/grid-planned").json()
    rows = {row["key"]: row["value"] for row in body["rows"]}
    nearest = body["nearest_planned"]
    assert body["distance_planned_km"] == nearest["km"]
    # the 33 kV line under construction (7.7 km) is nearer than the planned 400 kV (19.3 km)
    assert nearest["km"] == rows["grid.under_construction.mv.edge_km"]["value"]
    assert nearest["status"] == "under_construction" and nearest["voltage_class"] == "MV"
    assert nearest["source_name"] == "World Bank Africa grid map"
    assert nearest["year"] == 2017
    assert nearest["link"] == gp.LAYERS["MOZ"][0][0].link
    # the fixture holds no line under study
    assert body["distance_under_study_km"] is None and body["nearest_under_study"] is None


def test_the_map_layer_for_a_run(env: dict[str, Any]) -> None:
    body = env["client"].get(f"/api/runs/{env['run_id']}/grid-planned").json()
    fc = body["layer"]
    assert fc["type"] == "FeatureCollection"
    # the 400 kV and the 33 kV lines lie within 50 km; the line of unknown voltage, 51 km
    # west, does not
    assert sorted(f["properties"]["voltage_class"] for f in fc["features"]) == ["HV", "MV"]
    assert {f["properties"]["status"] for f in fc["features"]} == {"planned", "under_construction"}


def test_the_stored_run_keeps_its_bytes_and_a_new_run_reads_the_plan(env: dict[str, Any]) -> None:
    """Since block1/17 block 1 reads the plan, so publishing it keys the next run
    anew; the run stored before keeps its own bytes."""
    orch = env["orch"]
    assert orch.read(env["run_id"], "block1", "output.json") == env["stored_before"]
    assert orch.catalogue_digest(env["aoi"]) != env["digest_before"]


def test_a_new_run_holds_the_plans_rows_in_block_1(env: dict[str, Any]) -> None:
    """The run after the plan is published reads it in block 1, its distances in
    3.1 and the arrival evidence in 3.4, where the run before read three placeholders."""
    client, orch = env["client"], env["orch"]
    site = orch.registry.get_run(env["run_id"])["site_id"]
    r = client.post("/api/runs", json={"site_id": site, "params": {}})
    assert r.status_code == 200, r.text
    rid = r.json()["run_id"]
    wait_finished(orch, rid)
    import json

    rows = {i["key"]: i for i in json.loads(orch.read(rid, "block1", "output.json"))["indicators"]}
    assert "grid.planned.centroid_km" not in rows
    assert rows["grid.planned.hv.edge_km"]["value"]["status"] == "computed"
    assert rows["grid_arrival.transmission_rule"]["section"] == "3.4 Grid-arrival risk"
    before = json.loads(env["stored_before"])["indicators"]
    assert "grid.planned.centroid_km" in {i["key"] for i in before}


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/grid-planned").status_code == 404


def test_the_national_tiles_are_listed_and_served(env: dict[str, Any]) -> None:
    c = env["client"]
    tiles = c.get("/api/config").json()["tiles"]
    planned = [t for t in tiles if t["kind"] == "planned"]
    assert planned == [
        {
            "id": "grid-planned-MOZ",
            "title": "Planned grid, 2017",
            "years": [2017],
            "iso3": "MOZ",
            "url": f"/api/tiles/{gp.tile_name('MOZ', gp.VERSION)}.pmtiles",
            "layer": "planned",
            "kind": "planned",
            "attribution": planned[0]["attribution"],
        }
    ]
    assert planned[0]["attribution"] == "World Bank Group, 2017"
    r = c.get(planned[0]["url"], headers={"Range": "bytes=0-126"})
    assert r.status_code == 206 and len(r.content) == 127
