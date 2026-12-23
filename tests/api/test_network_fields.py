from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gisele.api import network_fields
from gisele.api.app import create_app
from gisele.core.block7.graph import route_to_bytes
from gisele.core.block7.network import designs_to_bytes, search_designs
from gisele.data.storage import NotFound
from tests.fixtures import network as vf


def test_motor_checks_use_ids_and_keep_missing_reasons_unavailable() -> None:
    motors = [
        {"id": "load1", "status": "not on the design"},
        {"id": "load2", "status": "not on the design"},
        {"id": "load3", "status": "fails"},
    ]
    network = {
        "electrical": {"motor_starting": {"rows": motors}},
        "unreachable": [{"building_id": "b1", "reason": "separated by water"}],
    }
    loads = {"loads": [{"id": "load1", "building_id": "b1", "lon": 4.0, "lat": 3.0}]}
    rows = network_fields.motors(network, loads, "block4", False)["rows"]
    assert rows[0]["connection_id"] == "b1" and rows[0]["location"] == [4.0, 3.0]
    assert rows[0]["exclusion_reason"] == "separated by water"
    assert rows[1]["exclusion_reason"] is None and rows[1]["location"] is None
    assert rows[2]["status"] == "fails" and rows[2]["exclusion_reason"] is None
    protected = network_fields.motors(network, loads, "block4", True)["rows"][0]
    assert all(
        protected[key] is None for key in ("motor_id", "building_id", "connection_id", "location")
    )


def test_route_endpoint_reads_the_selected_lens_and_saved_design(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route = vf.village_route()
    customers = vf.village_customers(route, 0.8)
    search = search_designs(
        vf.village_inputs(route, customers, {"block7.k_min": 3, "block7.k_max": 4})
    )
    block = "block7_search@investor"
    files = {
        (block, "candidates.json"): json.dumps(search.table).encode(),
        (block, "designs.pkl"): designs_to_bytes(search.pairs, search.mv_designs),
        ("block7_route", "route.npz"): route_to_bytes(route),
        ("block7_route", "output.json"): b'{"crs":"EPSG:3857"}',
    }
    before = dict(files)
    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, _ = client.app.state.services()  # type: ignore[attr-defined]

    def read(run_id: str, *path: str) -> bytes:
        assert run_id == "run-test"
        if path not in files:
            raise NotFound("missing artifact")
        return files[path]

    monkeypatch.setattr(orch, "read", read)
    url = "/api/runs/run-test/network/alternatives"
    options = client.get(url, params={"lens": "investor"}).json()["options"]
    option = next(row for row in options if row.get("passes_p50"))
    response = client.get(url, params={"lens": "investor", "option": option["id"]})
    assert response.status_code == 200
    selected = response.json()
    assert selected["selected"] == option
    features = selected["geometry"]["features"]
    assert features and all(f["properties"]["option_id"] == option["id"] for f in features)
    assert client.get(url, params={"lens": "planner"}).status_code == 404
    assert files == before


def test_motors_endpoint_reads_the_lens_and_the_income_pass_and_withholds_in_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`/network/motors` through the real route. It reads the lens's block 7 and the
    productive loads of the pass the run used (block 4, or the income pass's), writes nothing, 404s
    an unknown run, and in the release view withholds every id and location."""
    network = {
        "electrical": {
            "motor_starting": {"status": "checked", "rows": [{"id": "m1", "status": "ok"}]}
        },
    }
    loads = {"loads": [{"id": "m1", "building_id": "b9", "lon": 35.1, "lat": -15.2}]}
    files = {
        ("block7@investor", "output.json"): json.dumps(network).encode(),
        ("block4_income", "output.json"): json.dumps(loads).encode(),
    }
    before = dict(files)
    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    from gisele.core.block3.income import KEY

    runs = {"run-test": {"params": {"assumptions": {KEY: True}}}}  # the income pass is on

    def read(run_id: str, *path: str) -> bytes:
        if path not in files:
            raise NotFound("missing artifact")
        return files[path]

    monkeypatch.setattr(orch, "read", read)
    monkeypatch.setattr(registry, "get_run", lambda run_id: runs.get(run_id))
    url = "/api/runs/run-test/network/motors"
    got = client.get(url, params={"lens": "investor"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["lens"] == "investor" and body["status"] == "checked"
    row = body["rows"][0]
    assert row["building_id"] == "b9" and row["location"] == [35.1, -15.2]
    assert body["fields"]["building_id"]["source"] == "block4_income.loads.building_id"
    assert client.get("/api/runs/r_nowhere/network/motors").status_code == 404
    monkeypatch.setenv("GISELE_VIEW", "release")
    withheld = client.get(url, params={"lens": "investor"}).json()
    assert withheld["individual_locations"] == "withheld"
    assert all(withheld["rows"][0][k] is None for k in ("motor_id", "building_id", "location"))
    assert files == before
