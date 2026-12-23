"""Served today read per lit area through the API on the synthetic
site: the areas cover every lit building once, their evidence adds up to block 1's
`served.buildings`, no building id leaves, and an unknown run is 404."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.parquet as pq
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
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("served_areas_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("served_areas_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    return {"client": client, "orch": orch, "run_id": run_id}


def test_the_areas_cover_every_lit_building_and_add_up(env: dict[str, Any]) -> None:
    c, orch, rid = env["client"], env["orch"], env["run_id"]
    body = c.get(f"/api/runs/{rid}/served-areas").json()
    assert body["status"] == "computed"
    t = pq.read_table(io.BytesIO(orch.read(rid, "block2", "buildings.parquet")))
    lit = t.column("lit").to_pylist()
    tiers = t.column("served_by").to_pylist()
    s = body["summary"]
    # the synthetic HREA is high near the first cluster, so some buildings are lit
    assert s["lit_buildings"] == sum(lit) > 0
    assert s["with_evidence"] == sum(1 for x, y in zip(lit, tiers, strict=True) if x and y)
    assert s["areas"] == len(body["areas"]["features"])
    assert sum(s["readings"].values()) == s["areas"]
    b1 = json.loads(orch.read(rid, "block1", "output.json"))
    served = next(i for i in b1["indicators"] if i["key"] == "served.buildings")["value"]
    if served["status"] == "computed":
        assert s["with_evidence"] == served["value"]
    # the gap is stated, and no building id leaves the server
    assert body["parameters"]["lit_area_gap_m"]["value"] == 100.0
    ids = set(t.column("id").to_pylist())
    text = json.dumps(body)
    assert not any(str(i) in text for i in ids if len(str(i)) > 6)


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/served-areas").status_code == 404
