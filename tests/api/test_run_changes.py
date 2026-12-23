"""One submitted set of study input changes starts one run."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.runner import Orchestrator, RunParams
from tests.fixtures import golden

BASE = "r_base"
PATH = f"/api/runs/{BASE}/changes"
OFFER = {"tariff_usd_per_kwh": 0.25, "connection_fee_usd": 0.0}


@pytest.fixture
def saved(tmp_path: Path) -> tuple[TestClient, Orchestrator, list[str]]:
    client = golden.client_on(tmp_path / "data", tmp_path / "home")
    site = golden.new_site(client)
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    # A run saved before both lens branches, taking one study input and a pin from it.
    params = {"lens": "public", "draws": 16, "pinned": {"b1": True}, "fresh": True}
    registry.create_run(BASE, site, "key", "test", "v", "unknown", 0, params, "")
    registry.set_run_status(BASE, "done")
    launches: list[str] = []

    def launch(run_id: str) -> str:
        launches.append(run_id)
        return "test-worker"

    orch.launcher = launch
    return client, orch, launches


def test_report_then_start_all_changes_on_the_same_site(
    saved: tuple[TestClient, Orchestrator, list[str]],
) -> None:
    client, orch, launches = saved
    before = orch.registry.get_run(BASE)
    params = {
        "offer": OFFER,
        "assumptions": {"block8.opex_split": "local_staff", "block6.serve_safety_margin": True},
        "bundles": ["low"],
    }
    keys = [*sorted(params["assumptions"]), "run.bundles", "run.offer"]
    r = client.post(PATH, json={"params": params})
    assert r.status_code == 200 and r.json() == {"changed_keys": keys}
    assert launches == [] and orch.registry.list_runs()[0]["run_id"] == BASE

    r = client.post(PATH, json={"params": params, "start": True})
    started = r.json()
    assert r.status_code == 200 and started["changed_keys"] == keys
    assert launches == [started["run_id"]] and started["cached"] is False
    assert orch.registry.get_run(BASE) == before
    row = orch.registry.get_run(started["run_id"])
    assert before is not None and row is not None and row["site_id"] == before["site_id"]
    got = RunParams.model_validate(row["params"])
    assert got.bundles == ("low",) and got.assumptions == params["assumptions"]
    assert got.offer is not None and got.offer.tariff_usd_per_kwh == OFFER["tariff_usd_per_kwh"]
    assert got.draws == 16 and got.pinned == {"b1": True} and got.fresh is False

    # Submitting from the new run after the form matches it starts nothing.
    path = f"/api/runs/{started['run_id']}/changes"
    unchanged = client.post(path, json={"params": params, "start": True}).json()
    assert unchanged == {"changed_keys": [], "run_id": started["run_id"], "cached": True}
    # An explicit empty map reverts its edits, without affecting other inputs.
    cleared = client.post(path, json={"params": {"assumptions": {}}}).json()
    assert cleared["changed_keys"] == sorted(params["assumptions"])
    assert len(launches) == 1


def test_empty_reverted_and_invalid_changes_never_dispatch(
    saved: tuple[TestClient, Orchestrator, list[str]],
) -> None:
    client, _, launches = saved
    for params in ({}, {"pinned": {"b1": True}, "draws": 16, "lens": "investor"}):
        response = client.post(PATH, json={"params": params, "start": True})
        assert response.status_code == 200
        assert response.json() == {"changed_keys": [], "run_id": BASE, "cached": True}
    assert client.post(PATH, json={"params": {"supply_engine": "other"}}).status_code == 422
    assert client.post(PATH, json={"params": {"unknown_input": True}}).status_code == 422
    assert client.post("/api/runs/r_missing/changes", json={"start": True}).status_code == 404
    assert launches == []


def test_simultaneous_submissions_claim_one_worker(
    saved: tuple[TestClient, Orchestrator, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, orch, launches = saved
    create_run = orch.registry.create_run
    before_insert = Barrier(2)

    def claim(*args: Any, **kwargs: Any) -> bool:
        before_insert.wait(timeout=10)
        return create_run(*args, **kwargs)

    monkeypatch.setattr(orch.registry, "create_run", claim)

    def submit() -> dict[str, Any]:
        response = TestClient(client.app).post(
            PATH, json={"params": {"offer": OFFER}, "start": True}
        )
        assert response.status_code == 200
        return dict(response.json())

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(submit)
        second = pool.submit(submit)
        a, b = first.result(), second.result()
    assert a["run_id"] == b["run_id"]
    assert sorted([a["cached"], b["cached"]]) == [False, True]
    assert launches == [a["run_id"]]


def test_a_failed_start_can_be_tried_again(
    saved: tuple[TestClient, Orchestrator, list[str]],
) -> None:
    client, orch, launches = saved
    launch = orch.launcher

    def fail(_: str) -> str:
        raise RuntimeError("test worker unavailable")

    orch.launcher = fail
    draft = {"params": {"offer": OFFER}, "start": True}
    first = client.post(PATH, json=draft).json()
    assert (orch.registry.get_run(first["run_id"]) or {})["status"] == "failed"
    orch.launcher = launch
    retry = client.post(PATH, json=draft).json()
    assert retry["run_id"] != first["run_id"] and retry["cached"] is False
    assert launches == [retry["run_id"]]


def test_map_inputs_come_from_the_authors_saved_edits(
    saved: tuple[TestClient, Orchestrator, list[str]],
) -> None:
    client, orch, _ = saved
    site = (orch.registry.get_run(BASE) or {})["site_id"]
    x, y = golden.LON0, golden.LAT0
    geometry = shapely.geometry.mapping(shapely.box(x, y, x + 0.0001, y + 0.0001))
    posted = client.post(
        f"/api/sites/{site}/features",
        json={"who": "builder", "kind": "building_added", "geometry": geometry},
    )
    assert posted.status_code == 200
    injected = {"params": {"features": "ignored"}}
    assert client.post(PATH, json=injected).json()["changed_keys"] == []
    assert client.post(PATH, json={**injected, "who": "another"}).json()["changed_keys"] == []
    assert client.post(PATH, json={**injected, "who": "builder"}).json()["changed_keys"] == [
        "run.features"
    ]
    result = client.post(PATH, json={**injected, "who": "builder", "start": True}).json()
    row = orch.registry.get_run(result["run_id"]) or {}
    assert [f["id"] for f in row["params"]["features"]] == [posted.json()["feature"]["id"]]
    assert (
        client.post(f"/api/runs/{result['run_id']}/changes", json={}).json()["changed_keys"] == []
    )


def test_a_claim_that_never_resolves_stops_and_frees_its_place(
    saved: tuple[TestClient, Orchestrator, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # An insert that keeps conflicting on a row this app cannot read (another app's) would
    # loop for ever: the claim gives up after a few looks, starts nothing and holds no place
    # in the day's cap.
    from gisele.api import runner

    client, orch, launches = saved
    tries: list[str] = []

    def conflicts(run_id: str, *args: Any, **kwargs: Any) -> bool:
        tries.append(run_id)
        return False

    monkeypatch.setattr(orch.registry, "create_run", conflicts)
    anyone = TestClient(client.app, raise_server_exceptions=False)
    r = anyone.post(PATH, json={"params": {"offer": OFFER}, "start": True})
    assert r.status_code == 500
    assert len(tries) == runner.CHANGE_CLAIMS and len(set(tries)) == 1
    assert launches == []


@pytest.mark.parametrize("ending", ["failed", "mgpy_failed", "done"])
def test_a_failed_changes_run_is_never_handed_back(
    saved: tuple[TestClient, Orchestrator, list[str]],
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
) -> None:
    """The draft starts a new run, as `POST /api/runs` tries again; a
    run done without a failure is still the answer, for nothing."""
    client, orch, launches = saved
    reg = orch.registry
    anyone = TestClient(client.app)
    draft = {"params": {"offer": OFFER}, "start": True}
    first = anyone.post(PATH, json=draft).json()
    rid = first["run_id"]
    assert first["cached"] is False
    if ending == "failed":
        reg.set_run_status(rid, "failed")
    else:
        # MicroGridsPy's step finished; a failed solve keeps its output out of the block
        # cache, a good one puts it in
        reg.upsert_block(rid, "block6_mgpy@planner", "done", cache_key="k_solve")
        if ending == "done":
            reg.cache_put("k_solve", "block6_mgpy@planner", "uri", "sha")
        reg.set_run_status(rid, "done")
    again = anyone.post(PATH, json=draft)
    assert again.status_code == 200
    if ending == "done":
        assert again.json() == {**first, "cached": True}
        assert launches == [rid]
        return
    retry = again.json()
    assert retry["run_id"] != rid and retry["cached"] is False
    assert launches == [rid, retry["run_id"]]
    # the new run, in flight, is the answer to the same draft from then on, for nothing
    assert anyone.post(PATH, json=draft).json() == {**retry, "cached": True}
    assert launches == [rid, retry["run_id"]]
