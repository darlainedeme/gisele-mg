"""The run worker (nothing a run computes blocks the page): on the hosted profile the API
creates a run's rows and a worker computes the whole run while the API only reads."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import TEST_SKIPS, create_app
from gisele.api.runner import Orchestrator, worker_job
from gisele.core.version import CODE_VERSION, git_sha
from gisele.data import layout
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import WAIT_S

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
PARAMS: dict[str, Any] = {}


def poll(registry: Any, run_id: str, timeout: float = WAIT_S) -> dict[str, Any]:
    """The run's row once it has finished, as a page polls it."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = registry.get_run(run_id) or {}
        if run.get("status") in ("done", "failed"):
            return dict(run)
        time.sleep(0.5)
    raise AssertionError(f"{run_id} had not finished after {timeout:.0f} s")


class Worker:
    def __init__(self, api: Orchestrator) -> None:
        # the same steps as the API's (the hosted profile skips none, the test profile
        # MicroGridsPy's)
        self.orch = Orchestrator(api.registry, api.runs, api.ctx, api.profile, TEST_SKIPS)
        self.orch.HEARTBEAT_S = 0.2
        self.launched: list[str] = []
        self.touched: list[str] = []
        self.calls: dict[str, threading.Thread] = {}
        touch = api.registry.touch_job

        def counted(job_id: str, status: str = "running") -> None:
            self.touched.append(job_id)
            touch(job_id, status)

        api.registry.touch_job = counted  # type: ignore[method-assign]

    def __call__(self, run_id: str) -> str:
        self.launched.append(run_id)
        call = threading.Thread(target=self.orch.execute, args=(run_id,), daemon=True)
        self.calls[run_id] = call
        call.start()
        return f"fc-{run_id}"


@pytest.fixture(scope="module")
def runs() -> dict[str, Any]:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="run_worker_"))
    ctx = synthetic.build(tmp / "data")
    out: dict[str, Any] = {}
    for how in ("worker", "here"):
        client = TestClient(create_app(profile="test", ctx=ctx, home=tmp / how))
        api = client.app.state.services()[0]  # type: ignore[attr-defined]
        if how == "worker":
            out["stand_in"] = api.launcher = Worker(api)
        site = client.post(
            "/api/sites",
            json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
        ).json()["site"]["site_id"]
        run_id = client.post("/api/runs", json={"site_id": site, "params": PARAMS}).json()["run_id"]
        out[how] = (client, api, run_id, site)
    for how in ("worker", "here"):
        client, api, run_id, _ = out[how]
        if how == "here":
            api.wait(run_id, timeout=WAIT_S)
        assert poll(api.registry, run_id)["status"] == "done"
    return out


def test_the_worker_computes_the_run_and_the_api_only_reads(runs: dict[str, Any]) -> None:
    client, api, run_id, _ = runs["worker"]
    worker = runs["stand_in"]
    assert worker.launched == [run_id]
    # the API's process never held the run: no live state, no futures
    assert run_id not in api.live
    status = client.get(f"/api/runs/{run_id}").json()
    assert status["run"]["status"] == "done"
    assert {b["status"] for b in status["blocks"]} <= {"done", "cached"}
    # the pages read the worker's outputs from the run's folder
    for block in ("block1", "block3", "affordability"):
        got = client.get(f"/api/runs/{run_id}/blocks/{block}")
        assert got.status_code == 200, (block, got.text)
    assert api.runs.get_bytes(layout.run_file(run_id, "manifest.json"))
    # its job touched while it computed, so any API container knows it is alive, and
    # closed when it finished: the run's row reads done a moment before the worker's
    # call returns, so the job is read once the call has
    assert worker_job(run_id) in worker.touched
    call = worker.calls[run_id]
    call.join(timeout=WAIT_S)
    assert not call.is_alive()
    [job] = api.registry.get_jobs(run_id)
    assert job["backend_ref"] == f"fc-{run_id}" and job["status"] == "done"


def test_a_touch_in_flight_never_reopens_the_finished_job(runs: dict[str, Any]) -> None:
    """The heartbeat can be writing "running" when the run finishes: its write lands before the
    worker's last word, never after it."""
    _, api, _, site = runs["worker"]
    run_id = "r_last_word"
    # started by this code: the worker computes no run another code started
    api.registry.create_run(
        run_id, site, "k-last", "test", CODE_VERSION, git_sha(), 1, {}, "mem://last"
    )
    api.registry.put_job(worker_job(run_id), run_id, "run", "worker", "fc-y", "running")
    orch = Orchestrator(api.registry, api.runs, api.ctx, api.profile, TEST_SKIPS)
    orch.HEARTBEAT_S = 0.01
    in_flight = threading.Event()
    touch = api.registry.touch_job

    def slow(job_id: str, status: str = "running") -> None:
        if threading.current_thread().name == f"heartbeat-{run_id}":
            in_flight.set()
            time.sleep(0.3)  # a heartbeat's write still on its way
        touch(job_id, status)

    def finished(rid: str, timeout: float = 0.0) -> None:
        # the run finishes while a heartbeat is in flight
        assert in_flight.wait(5.0)
        api.registry.set_run_status(rid, "done")

    orch._state = lambda *a: None  # type: ignore[assignment, method-assign, return-value]
    orch._launch = lambda state: None  # type: ignore[method-assign]
    orch.wait = finished  # type: ignore[method-assign]
    api.registry.touch_job = slow  # type: ignore[method-assign]
    try:
        assert orch.execute(run_id) == "done"
    finally:
        api.registry.touch_job = touch  # type: ignore[method-assign]
    # every write of the call has landed once no heartbeat of it is left
    for t in threading.enumerate():
        if t.name == f"heartbeat-{run_id}":
            t.join(timeout=5.0)
    [job] = api.registry.get_jobs(run_id)
    assert job["status"] == "done"


def test_the_worker_returns_only_when_a_continuation_that_outlasts_its_original_is_done(
    runs: dict[str, Any],
) -> None:
    """A run continued in the worker's own process (a moved power house, a loop re-run on
    MicroGridsPy) can outlast the run that started it."""
    _, api, _, site = runs["worker"]
    first, cont = "r_cont_first", "r_cont_second"
    for rid in (first, cont):
        api.registry.create_run(
            rid, site, f"k-{rid}", "test", CODE_VERSION, git_sha(), 1, {}, "mem://c"
        )
    api.registry.put_job(worker_job(first), first, "run", "worker", "fc-c", "running")
    orch = Orchestrator(api.registry, api.runs, api.ctx, api.profile, TEST_SKIPS)
    done_at: dict[str, float] = {}

    def compute(rid: str, seconds: float) -> None:
        time.sleep(seconds)
        api.registry.set_run_status(rid, "done")
        done_at[rid] = time.monotonic()
        orch.live.pop(rid, None)

    def launch(state: Any) -> None:
        # the first run starts its continuation in this process, as `_batch_move` does,
        # and finishes well before it
        for rid, seconds in ((first, 0.1), (cont, 1.0)):
            orch.live[rid] = type(
                "S", (), {"futures": {"all": orch.pool.submit(compute, rid, seconds)}}
            )()

    orch._state = lambda *a: None  # type: ignore[assignment, method-assign, return-value]
    orch._launch = launch  # type: ignore[method-assign]
    assert orch.execute(first) == "done"
    returned = time.monotonic()
    assert cont in done_at and done_at[cont] <= returned
    assert done_at[first] < done_at[cont]
    assert api.registry.get_run(cont)["status"] == "done"


def test_the_worker_computes_what_the_api_would(runs: dict[str, Any]) -> None:
    """The same site and parameters computed on the worker and in the API's own process
    give every step's output byte for byte."""
    _, api_w, run_w, _ = runs["worker"]
    _, api_h, run_h, _ = runs["here"]
    rows_w = {b["block"]: b["output_sha256"] for b in api_w.registry.get_blocks(run_w)}
    rows_h = {b["block"]: b["output_sha256"] for b in api_h.registry.get_blocks(run_h)}
    assert sorted(rows_w) == sorted(rows_h)
    differ = [k for k in rows_w if rows_w[k] != rows_h[k]]
    assert not differ, differ
    assert len(rows_w) >= 20


def test_a_worker_that_cannot_start_fails_the_run_with_the_reason(
    runs: dict[str, Any],
) -> None:
    client, api, _, site = runs["worker"]

    def gone(run_id: str) -> None:
        raise ConnectionError("the run worker could not be reached")

    kept = api.launcher
    api.launcher = gone
    try:
        params = {
            "offer": {"tariff_usd_per_kwh": 0.31, "tag": "measured", "connection_fee_usd": 0.0}
        }
        run_id = client.post("/api/runs", json={"site_id": site, "params": params}).json()["run_id"]
    finally:
        api.launcher = kept
    status = client.get(f"/api/runs/{run_id}").json()
    assert status["run"]["status"] == "failed"
    errors = {b["error"] for b in status["blocks"]}
    assert all("could not be reached" in (e or "") for e in errors), errors
    [job] = api.registry.get_jobs(run_id)
    assert job["status"] == "failed" and "could not be reached" in job["error"]


def test_a_run_whose_worker_stopped_is_failed_not_polled_for_ever(
    runs: dict[str, Any],
) -> None:
    """The worker's touches stop (its container was lost): two minutes on, any API
    container fails the run with the reason; while it touches, the run is alive."""
    import datetime as dt

    client, api, _, site = runs["worker"]
    api.registry.create_run(
        "r_lost", site, "k-lost", "test", "0", "an-older-sha", 1, {}, "mem://lost"
    )
    api.registry.upsert_block("r_lost", "block1", "running", started_at="2026-01-01T00:00:00")
    api.registry.put_job(worker_job("r_lost"), "r_lost", "run", "worker", "fc-x", "running")
    run = api.registry.get_run("r_lost")
    assert api.orphan_reason(run, api.registry.get_blocks("r_lost")) is None
    old = (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=3)).isoformat()
    api.registry.db.execute("UPDATE jobs SET updated_at = %s WHERE run_id = %s", (old, "r_lost"))
    status = client.get("/api/runs/r_lost").json()
    assert status["run"]["status"] == "failed"
    assert all("its worker stopped" in (b["error"] or "") for b in status["blocks"])


def test_a_finished_run_read_as_running_is_never_failed(runs: dict[str, Any]) -> None:
    """Without the manifest, or with a block unfinished, it is failed as a dead run is."""
    client, api, _, site = runs["worker"]

    def run_like(run_id: str, blocks: dict[str, str], manifest: bool) -> None:
        api.registry.create_run(
            run_id, site, f"k-{run_id}", "test", "0", "an-older-sha", 1, {}, f"mem://{run_id}"
        )
        for block, status in blocks.items():
            api.registry.upsert_block(run_id, block, status)
        # the worker's last word was written: its job reads done, the run still running
        api.registry.put_job(worker_job(run_id), run_id, "run", "worker", "fc-x", "done")
        if manifest:
            api.runs.put_bytes(layout.run_file(run_id, "manifest.json"), b"{}", "application/json")

    run_like("r_elwak", {"block1": "done", "block2": "cached"}, manifest=True)
    run = api.registry.get_run("r_elwak")
    assert api.orphan_reason(run, api.registry.get_blocks("r_elwak")) is None
    status = client.get("/api/runs/r_elwak").json()
    assert status["run"]["status"] == "done"
    assert {b["status"] for b in status["blocks"]} == {"done", "cached"}
    assert not any(b.get("error") for b in status["blocks"])

    # a block that failed: the run finished failed, as _finish wrote it, with no new error
    run_like("r_elwak_failed", {"block1": "done", "block2": "failed"}, manifest=True)
    assert client.get("/api/runs/r_elwak_failed").json()["run"]["status"] == "failed"

    # no manifest: a dead run, failed with the reason, as before
    run_like("r_no_manifest", {"block1": "done"}, manifest=False)
    status = client.get("/api/runs/r_no_manifest").json()
    assert status["run"]["status"] == "failed"

    # a manifest but a block left running (a second call that died): failed as before
    run_like("r_half", {"block1": "done", "block2": "running"}, manifest=True)
    status = client.get("/api/runs/r_half").json()
    assert status["run"]["status"] == "failed"
    assert any("without finishing it" in (b["error"] or "") for b in status["blocks"])


def test_a_batch_site_posted_again_starts_its_failed_continuation_again(
    runs: dict[str, Any],
) -> None:
    """A batch site posted again finds its first run done by the key, and the run that continued it
    failed when its worker stopped: the continuation starts again with its own parameters, and the
    first run points to it (Ashford and Oakfield, whose retry read the same failure again)."""
    from gisele.api.runner import RunParams, aoi_of
    from gisele.core.block0.site import SiteCard

    _, api, _, site = runs["worker"]
    first, dead = "r_again_first", "r_again_dead"
    params = RunParams(batch=True, seed=11)
    moved = RunParams(batch=True, seed=11, plot_rank=2)
    for rid, p in ((first, params), (dead, moved)):
        api.registry.create_run(
            rid, site, f"k-{rid}", "test", "0", "a-sha", 11, p.model_dump(mode="json"), "mem://a"
        )
    api.registry.set_run_status(first, "done")
    api.registry.set_run_status(dead, "failed")
    api.registry.set_moved_to(first, dead)
    row = api.registry.get_site(site)
    launched: list[RunParams] = []

    def launch(run_id: str) -> str:
        raw = api.registry.get_run(run_id)["params"]
        launched.append(RunParams(**(json.loads(raw) if isinstance(raw, str) else raw)))
        return f"fc-{run_id}"

    kept = api.launcher
    api.launcher = launch
    api.run_key = lambda aoi, p, cat: "k-r_again_first" if p.plot_rank is None else "k-new"
    try:
        got = api.start_run(site, aoi_of(row), SiteCard(**row["site_card"]), params, None)
        # an interactive run is reused as it is: its page offers the move
        api.start_run(site, aoi_of(row), SiteCard(**row["site_card"]), RunParams(seed=11), None)
    finally:
        api.launcher = kept
        del api.run_key
    assert got == (first, True)
    [again] = launched
    assert again.plot_rank == 2 and again.batch
    new = api.registry.get_run(first)["moved_to"]
    assert new not in (dead, None)
    assert api.registry.get_run(new)["status"] in ("pending", "running")
