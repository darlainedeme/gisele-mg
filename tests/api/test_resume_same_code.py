"""A production deploy marks the runs it interrupts failed, and the restarted call then set such
a run running again and computed it the same way.

Now the run worker fails a run whose row records another git sha or code version, with the
deploy's reason, and computes none of it; a run the deploy already failed stays failed; and a
run of the same code is computed as before."""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import runner as rn
from gisele.api.app import TEST_SKIPS, create_app
from gisele.api.runner import Orchestrator, fail_run, worker_job
from gisele.core.version import CODE_VERSION
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
OLD, NEW = "a" * 40, "b" * 40


@pytest.fixture(scope="module")
def hosted() -> tuple[TestClient, Any]:
    """The API as hosted: a run it starts is a call on the run worker, made by hand here."""
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="resume_code_"))
    client = TestClient(
        create_app(profile="test", ctx=synthetic.build(tmp / "data"), home=tmp / "home")
    )
    api = client.app.state.services()[0]  # type: ignore[attr-defined]
    api.launcher = lambda rid: f"fc-{rid}"
    return client, api


def _new_run(client: TestClient) -> str:
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    run_id: str = client.post("/api/runs", json={"site_id": site, "params": {}}).json()["run_id"]
    return run_id


def _worker(api: Any, launched: list[str]) -> Orchestrator:
    """A run worker's orchestrator, as `gisele.api.worker` builds it, that records the runs
    it would compute instead of computing them."""
    worker = Orchestrator(api.registry, api.runs, api.ctx, api.profile, TEST_SKIPS)
    # the run's state without its data, so nothing is fetched
    state = lambda run_id, *_: SimpleNamespace(run_id=run_id)  # noqa: E731
    worker._state = state  # type: ignore[method-assign,assignment]
    worker._launch = lambda state: launched.append(state.run_id)  # type: ignore[method-assign]
    worker.wait = lambda run_id, timeout=0.0: "running"  # type: ignore[method-assign,assignment]
    worker.wait_all = lambda deadline: None  # type: ignore[method-assign]
    return worker


def _job(api: Any, run_id: str) -> dict[str, Any]:
    jobs: list[dict[str, Any]] = api.registry.get_jobs(run_id)
    (job,) = [j for j in jobs if j["job_id"] == worker_job(run_id)]
    return job


@pytest.mark.parametrize(
    ("recorded", "version", "here", "other"),
    [
        (OLD, CODE_VERSION, OLD, False),
        (OLD, CODE_VERSION, NEW, True),
        # the same commit deployed with another code version (a preview's suffix)
        (OLD, CODE_VERSION + ".other", OLD, True),
        # a sha nobody knows reads as the same
        ("unknown", CODE_VERSION, NEW, False),
        (None, CODE_VERSION, NEW, False),
        (OLD, CODE_VERSION, "unknown", False),
        (OLD, None, OLD, False),
    ],
)
def test_another_code_is_another_sha_or_code_version(
    monkeypatch: pytest.MonkeyPatch, recorded: Any, version: Any, here: str, other: bool
) -> None:
    monkeypatch.setattr(rn, "git_sha", lambda: here)
    run = {"git_sha": recorded, "code_version": version}
    assert rn.started_by_other_code(run) is other


def test_a_run_another_code_started_is_failed_and_never_computed(
    hosted: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, api = hosted
    monkeypatch.setattr(rn, "git_sha", lambda: OLD)
    run_id = _new_run(client)
    assert api.registry.get_run(run_id)["git_sha"] == OLD
    assert _job(api, run_id)["status"] == "running"
    # the call the host restarted after the deploy runs the new code
    monkeypatch.setattr(rn, "git_sha", lambda: NEW)
    launched: list[str] = []
    assert _worker(api, launched).execute(run_id) == "failed"
    assert launched == []
    assert api.registry.get_run(run_id)["status"] == "failed"
    blocks = api.registry.get_blocks(run_id)
    assert blocks and all(b["status"] == "failed" for b in blocks)
    assert all(str(b["error"]).startswith(rn.REPLACED) for b in blocks)
    assert _job(api, run_id)["status"] == "done"


def test_a_run_the_deploy_failed_stays_failed(
    hosted: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, api = hosted
    monkeypatch.setattr(rn, "git_sha", lambda: OLD)
    run_id = _new_run(client)
    # the deploy's drain marks the runs of the code it replaced failed
    fail_run(api.registry, run_id, rn.REPLACED)
    written: list[tuple[str, str]] = []
    set_status = api.registry.set_run_status

    def recorded(rid: str, status: str) -> None:
        written.append((rid, status))
        set_status(rid, status)

    monkeypatch.setattr(api.registry, "set_run_status", recorded)
    monkeypatch.setattr(rn, "git_sha", lambda: NEW)
    launched: list[str] = []
    assert _worker(api, launched).execute(run_id) == "failed"
    assert launched == [] and written == []
    assert api.registry.get_run(run_id)["status"] == "failed"


def test_a_run_of_another_code_version_on_the_same_commit_is_failed(
    hosted: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, api = hosted
    monkeypatch.setattr(rn, "git_sha", lambda: OLD)
    run_id = _new_run(client)
    monkeypatch.setattr(rn, "CODE_VERSION", CODE_VERSION + ".redeployed")
    launched: list[str] = []
    assert _worker(api, launched).execute(run_id) == "failed"
    assert launched == []
    assert api.registry.get_run(run_id)["status"] == "failed"


def test_a_run_of_the_same_code_is_computed_as_before(
    hosted: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, api = hosted
    monkeypatch.setattr(rn, "git_sha", lambda: OLD)
    run_id = _new_run(client)
    launched: list[str] = []
    assert _worker(api, launched).execute(run_id) == "running"
    assert launched == [run_id]
    assert api.registry.get_run(run_id)["status"] == "running"
