"""Mini-grids near a site through the API on the synthetic site: the list published in its own
namespace, the distance, count and sentence assembled on request, the risk row in the register, the
sentence after the verdict and in the report's summary, and nothing of the run's own moving.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data import minigrids as dm
from gisele.data.adapters import MEMO
from gisele.data.storage import LocalStore
from tests.data.test_minigrids import MOZ_TEST
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
FIX = Path(__file__).parents[1] / "fixtures" / "minigrids"
NO_LIST = (
    "Mini-grid overlap not assessed: no verified inventory and service-area coverage for this "
    "country and date. Nearby projects may exist."
)
# The follow-up: the nearest listed system's distance as context, with source and date, whatever the
# screening distance
SENTENCE = (
    "The nearest listed mini-grid, Vila Nova, existing (test-moz-minigrids, 2026-10-20), is "
    "3.6 km from this site, a distance given as context only: ask locally whether any "
    "mini-grid serves or plans to serve these households."
)


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("mg_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("mg_home"))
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
    before = {
        "digest": orch.catalogue_digest(aoi),
        "block1": orch.read(run_id, "block1", "output.json"),
        "verdict": client.get(f"/api/runs/{run_id}/verdict").json(),
        "risks": client.get(f"/api/runs/{run_id}/risks").json(),
    }
    private = LocalStore(tmp_path_factory.mktemp("mg_private"))
    key = "sources/test/moz_test_minigrids.geojson"
    private.put_bytes(key, (FIX / "moz_test_minigrids.geojson").read_bytes())
    dm.run(ctx.public, private, "MOZ", layers=[(MOZ_TEST, key)], log=lambda *_: None)
    return {"client": client, "run_id": run_id, "orch": orch, "aoi": aoi, "before": before}


def test_before_a_list_exists_nothing_is_said(env: dict[str, Any]) -> None:
    b = env["before"]
    assert b["verdict"]["minigrid_sentence"] is None
    row = {r["id"]: r for r in b["risks"]["rows"]}["existing_minigrid"]
    # No list reads the fixed sentence, the distance unknown
    assert row["level"] == "not_assessed" and row["evidence"] == NO_LIST
    assert row["measure"]["minigrid_km"] is None


def test_the_mini_grids_near_a_run(env: dict[str, Any]) -> None:
    c = env["client"]
    r = c.get(f"/api/runs/{env['run_id']}/minigrids")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True and body["near_km"] == 10.0
    assert body["count_within"] == 1 and body["overlap"] is False
    e = body["nearest_existing"]
    assert e["name"] == "Vila Nova" and e["operator"] == "FUNAE" and e["tag"] == "measured"
    assert e["edge_km"] == pytest.approx(3.56, abs=0.15)
    assert body["nearest_planned"]["name"] == "Mavume"
    assert body["sentence"] == SENTENCE
    # Vila Nova and Mavume within 50 km; Chicumbane's service area lies 51 km east
    assert sorted(f["properties"]["name"] for f in body["layer"]["features"]) == [
        "Mavume",
        "Vila Nova",
    ]
    assert body["sources"][0]["source"] == "test-moz-minigrids"
    keys = {row["key"] for row in body["rows"]}
    assert "grid.minigrid.existing.edge_km" in keys and "grid.minigrid.count_within" in keys


def test_the_distance_edits_in_place(env: dict[str, Any]) -> None:
    c = env["client"]
    body = c.get(f"/api/runs/{env['run_id']}/minigrids?t.minigrid_near_km=2").json()
    assert body["near_km"] == 2.0 and body["count_within"] == 0
    assert body["sentence"] == SENTENCE  # no distance gates the sentence
    assert c.get(f"/api/runs/{env['run_id']}/minigrids?t.minigrid_near_km=abc").status_code == 400


def test_the_risk_row_the_verdict_and_the_report(env: dict[str, Any]) -> None:
    c, run_id = env["client"], env["run_id"]
    reg = c.get(f"/api/runs/{run_id}/risks").json()
    row = {r["id"]: r for r in reg["rows"]}["existing_minigrid"]
    # Vila Nova 3.6 km off and Chicumbane's service area 51 km east: no overlap, which is not
    # clearance, and the distance is context only
    assert row["level"] == "not_assessed"
    assert row["evidence"].startswith("No match in the available dated list; coverage incomplete")
    assert "Vila Nova" in row["evidence"] and "context only" in row["evidence"]
    assert row["measure"]["minigrid_km"] == pytest.approx(3.56, abs=0.15)
    assert row["sources"] == [f"minigrids@{dm.VERSION}"]
    v = c.get(f"/api/runs/{run_id}/verdict").json()
    assert v["minigrid_sentence"] == SENTENCE
    assert v["lenses"] == env["before"]["verdict"]["lenses"]  # the verdict's figures stay
    page = c.get(f"/api/runs/{run_id}/report.html")
    assert page.status_code == 200 and SENTENCE in page.text


def test_nothing_of_the_run_moves(env: dict[str, Any]) -> None:
    orch = env["orch"]
    assert orch.catalogue_digest(env["aoi"]) == env["before"]["digest"]
    assert orch.read(env["run_id"], "block1", "output.json") == env["before"]["block1"]


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/minigrids").status_code == 404


def test_a_list_that_cannot_be_read_drops_the_sentence_not_the_verdict(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, run_id = env["client"], env["run_id"]

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("bucket read failed")

    monkeypatch.setattr(dm, "fetch", broken)
    r = c.get(f"/api/runs/{run_id}/verdict")
    assert r.status_code == 200
    assert r.json()["minigrid_sentence"] is None
    assert r.json()["lenses"] == env["before"]["verdict"]["lenses"]
    # The risk row says the list could not be read, never green. A threshold of its own keeps this
    # request off the registers the tests above kept
    url = f"/api/runs/{run_id}/risks?t.minigrid_near_km=9"
    reg = c.get(url)
    assert reg.status_code == 200
    row = {r["id"]: r for r in reg.json()["rows"]}["existing_minigrid"]
    assert row["level"] == "not_assessed"
    assert row["evidence"].startswith(
        "Assessment unavailable because the source could not be retrieved"
    )
    # and that register is not kept: once the list reads again, the same request reads it
    monkeypatch.undo()
    row = {r["id"]: r for r in c.get(url).json()["rows"]}["existing_minigrid"]
    assert row["evidence"].startswith("No match in the available dated list")
