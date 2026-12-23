"""A sweep's runs: `POST /api/runs` takes the batch a run belongs to, as `POST /api/sites` does for
a batch site. The run starts in batch mode on 50 draws, stays off the run list and is deleted with
its batch; the batch is not a parameter, so the same inputs under another batch reuse the run."""

from __future__ import annotations

from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
# no buildings here, so each run is quick (as tests/api/test_batch.py does)
EMPTY = shapely.box(LON0 + 0.2, LAT0 + 0.2, LON0 + 0.21, LAT0 + 0.21)
EDIT = {"block9.affordability_share": 0.06}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("sweep_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("sweep_home"))
    return TestClient(app)


def _api(client: TestClient) -> Any:
    return client.app.state.services()[0]  # type: ignore[attr-defined]


def _site(client: TestClient) -> str:
    r = client.post(
        "/api/sites",
        json={
            "geometry": shapely.geometry.mapping(EMPTY),
            "auto_run": False,
            "batch_id": "b_base_000001",
        },
    )
    assert r.status_code == 200, r.text
    return str(r.json()["site"]["site_id"])


def _run(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    r = client.post("/api/runs", json=body)
    assert r.status_code == 200, r.text
    got: dict[str, Any] = r.json()
    wait_finished(_api(client), got["run_id"])
    run: dict[str, Any] = client.get(f"/api/runs/{got['run_id']}").json()["run"]
    return {**got, "run": run}


def test_a_sweep_run_carries_its_batch_in_batch_mode_off_the_run_list(
    client: TestClient,
) -> None:
    site = _site(client)
    bad = client.post("/api/runs", json={"site_id": site, "batch_id": "not a batch id"})
    assert bad.status_code == 422
    body = {"site_id": site, "params": {"assumptions": EDIT}, "batch_id": "b_sweep_000001"}
    got = _run(client, body)
    run = got["run"]
    assert run["batch_id"] == "b_sweep_000001"
    assert run["params"]["batch"] is True and run["params"]["draws"] == 50
    assert run["params"]["supply_engine"] == "preview_only"
    assert run["params"]["assumptions"] == EDIT
    listed = {x["run_id"] for x in client.get("/api/runs").json()["runs"]}
    assert got["run_id"] not in listed
    batches = {b["batch_id"] for b in client.get("/api/batches").json()["batches"]}
    assert "b_sweep_000001" in batches

    # the batch is not in the key: the same inputs under another batch reuse the run
    again = client.post("/api/runs", json={**body, "batch_id": "b_sweep_000002"}).json()
    assert again == {"run_id": got["run_id"], "cached": True}

    # a shortlisted point adds MicroGridsPy after the verdict, as a batch site does
    mg = _run(
        client,
        {**body, "params": {"assumptions": {"block9.affordability_share": 0.07}}, "mgpy": True},
    )
    assert mg["run"]["params"]["supply_engine"] == "preview"


def test_a_run_without_a_batch_is_as_before(client: TestClient) -> None:
    site = _site(client)
    got = _run(
        client, {"site_id": site, "params": {"assumptions": {"block9.affordability_share": 0.04}}}
    )
    run = got["run"]
    assert run.get("batch_id") is None
    assert run["params"]["batch"] is False and run["params"]["draws"] == 200
    assert run["params"]["supply_engine"] == "preview"
    assert got["run_id"] in {x["run_id"] for x in client.get("/api/runs").json()["runs"]}
