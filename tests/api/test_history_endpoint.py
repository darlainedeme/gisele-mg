"""GET /api/runs/{id}/history on the synthetic site: it waits for block 2's buildings, answers with
every section, says which mirrors are missing, and comes from the site store the second time."""

from __future__ import annotations

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("history_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("history_home"))
    return TestClient(app)


def test_history_of_a_run(client: TestClient) -> None:
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    first = client.get(f"/api/runs/{run_id}/history")
    assert first.status_code == 200, first.text
    h = first.json()
    assert h["from_site_store"] is False
    for key in ("night_lights", "buildings_lit", "growth", "population", "migration"):
        assert key in h
    # the synthetic catalogue has none of the series mirrors: each is named, none fails
    assert "li" in h["unavailable"]
    assert "wp" in h["unavailable"]
    # HREA 2020 is pinned in the fixture: the buildings are sampled for that year only
    assert [r["year"] for r in h["buildings_lit"]["series"]] == [2020]
    assert h["buildings_lit"]["buildings"] > 0
    assert h["migration"]["value"] == 0.0
    assert h["migration"]["tag"] == "default"
    again = client.get(f"/api/runs/{run_id}/history").json()
    assert again["from_site_store"] is True
    assert again["key"] == h["key"]


def test_history_of_an_unknown_run(client: TestClient) -> None:
    assert client.get("/api/runs/r_nope/history").status_code == 404
