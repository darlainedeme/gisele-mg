"""The shutdown is simulated as that container lived it. The call's own thread ends with an
exception while the run's steps go on in the pool's threads, and the thread pools then refuse
new work, the interpreter's own "cannot schedule new futures after interpreter shutdown"."""

from __future__ import annotations

import concurrent.futures.thread as cft
import datetime as dt
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import TEST_SKIPS, create_app
from gisele.api.runner import CutOff, Orchestrator
from gisele.data import layout
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import WAIT_S

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
# the call is cut off once the loop's first step starts on a lens: blocks 1 to 5 are in
# by then, the loop's passes and the steps after them are not
CUT_AT = ("block6@planner", "block6@investor")
SHUTDOWN = "cannot schedule new futures after interpreter shutdown"


class Preempted(BaseException): ...


def _worker(api: Any) -> Orchestrator:
    """A run worker's orchestrator in a container of its own, on the API's registry,
    bucket and data, as `gisele.api.worker` builds it."""
    return Orchestrator(api.registry, api.runs, api.ctx, api.profile, TEST_SKIPS)


def _blocks(api: Any, run_id: str) -> dict[str, dict[str, Any]]:
    return {b["block"]: b for b in api.registry.get_blocks(run_id)}


def _new_run(client: TestClient) -> str:
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    run_id: str = client.post("/api/runs", json={"site_id": site, "params": {}}).json()["run_id"]
    return run_id


def _cut_off(api: Any, run_id: str) -> tuple[Orchestrator, Any]:
    """The first call, preempted once the loop has started: its thread ends with an
    exception, then its interpreter shuts down while the steps it launched go on."""
    first = _worker(api)
    first.HEARTBEAT_S = 0.2
    kept: dict[str, Any] = {}
    launch = first._launch

    def launched(state: Any) -> None:
        kept["state"] = state
        launch(state)

    def preempted(rid: str, timeout: float = 0.0) -> None:
        deadline = time.time() + WAIT_S
        while time.time() < deadline:
            rows = _blocks(api, rid)
            if any(rows.get(b, {}).get("status") == "running" for b in CUT_AT):
                cft._shutdown = True  # type: ignore[attr-defined]
                raise Preempted("Container terminated due to preemption")
            time.sleep(0.01)
        raise AssertionError(f"{rid} never reached {CUT_AT}")

    first._launch = launched  # type: ignore[method-assign]
    first.wait = preempted  # type: ignore[method-assign]
    try:
        with pytest.raises(Preempted):
            first.execute(run_id)
        # the steps it launched go on in its threads until each has landed or stopped
        deadline = time.time() + WAIT_S
        while run_id in first.live and time.time() < deadline:
            time.sleep(0.05)
        assert run_id not in first.live, "the cut-off run never settled"
    finally:
        cft._shutdown = False  # type: ignore[attr-defined]
    return first, kept["state"]


@pytest.fixture(scope="module")
def runs() -> dict[str, Any]:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="preempted_"))
    ctx = synthetic.build(tmp / "data")
    out: dict[str, Any] = {}
    # the same run computed in one call, never cut off, in an app of its own
    ref = TestClient(create_app(profile="test", ctx=ctx, home=tmp / "ref"))
    ref_api = ref.app.state.services()[0]  # type: ignore[attr-defined]
    ref_run = _new_run(ref)
    ref_api.wait(ref_run, timeout=WAIT_S)
    out["ref"] = (ref_api, ref_run)

    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp / "hosted"))
    api = client.app.state.services()[0]  # type: ignore[attr-defined]
    api.launcher = lambda rid: f"fc-{rid}"  # the run worker's call, made by hand below
    run_id = _new_run(client)
    out["api"], out["run_id"] = api, run_id

    _, state = _cut_off(api, run_id)
    out["cut"] = {
        "run": api.registry.get_run(run_id),
        "blocks": _blocks(api, run_id),
        "job": api.registry.get_jobs(run_id)[0],
        "state": state,
        "manifest": api.runs.exists(layout.run_file(run_id, "manifest.json")),
    }

    # two minutes without a touch: the page's poll fails the run before the host restarts
    # the call
    old = (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=3)).isoformat()
    api.registry.db.execute("UPDATE jobs SET updated_at = %s WHERE run_id = %s", (old, run_id))
    out["polled"] = client.get(f"/api/runs/{run_id}").json()

    # the host restarts the call with the same input, in a new container
    again = _worker(api)
    seen: dict[str, Any] = {}
    launch = again._launch

    def launched(state: Any) -> None:
        seen["status"] = api.registry.get_run(run_id)["status"]
        launch(state)

    again._launch = launched  # type: ignore[method-assign]
    out["restarted"] = {
        "returned": again.execute(run_id),
        "at_launch": seen.get("status"),
        "blocks": _blocks(api, run_id),
        "job": api.registry.get_jobs(run_id)[0],
    }
    return out


def test_a_cut_off_call_leaves_its_run_unfinished(runs: dict[str, Any]) -> None:
    cut = runs["cut"]
    statuses = {name: b["status"] for name, b in cut["blocks"].items()}
    # the cut-off stopped steps that had started, and the steps after them never ran
    assert {"done"} <= set(statuses.values())
    assert set(statuses.values()) & {"pending", "waiting", "running"}, statuses
    # nothing it stopped is recorded as failed, nor the run, and no manifest is written
    assert "failed" not in statuses.values(), statuses
    assert cut["run"]["status"] == "running"
    assert not cut["manifest"]
    # its last word left the job running, so the run stays alive for two minutes more
    assert cut["job"]["status"] == "running"
    errors = []
    for fut in cut["state"].futures.values():
        exc = fut.exception(timeout=0) if fut.done() else None
        while exc is not None:
            errors.append(exc)
            exc = exc.__cause__
    assert any(SHUTDOWN in str(e) for e in errors), errors
    assert any(isinstance(e, CutOff) for e in errors), errors


def test_the_restarted_call_finishes_it_byte_for_byte(runs: dict[str, Any]) -> None:
    api, run_id = runs["api"], runs["run_id"]
    # the page's poll had failed it meanwhile; the restarted call made it running again
    assert runs["polled"]["run"]["status"] == "failed"
    restarted = runs["restarted"]
    assert restarted["at_launch"] == "running"
    assert restarted["returned"] == "done"
    assert api.registry.get_run(run_id)["status"] == "done"
    blocks = restarted["blocks"]
    assert {b["status"] for b in blocks.values()} <= {"done", "cached"}, blocks
    # the steps the first call finished come from the cache
    finished = {n for n, b in runs["cut"]["blocks"].items() if b["status"] == "done"}
    assert finished and any(blocks[n]["status"] == "cached" for n in finished)
    assert api.runs.exists(layout.run_file(run_id, "manifest.json"))
    assert restarted["job"]["status"] == "done"
    # every step's output is the one a call never cut off computes
    ref_api, ref_run = runs["ref"]
    ref = {b["block"]: b["output_sha256"] for b in ref_api.registry.get_blocks(ref_run)}
    got = {name: b["output_sha256"] for name, b in blocks.items()}
    assert sorted(got) == sorted(ref)
    assert [n for n in got if got[n] != ref[n]] == []


def test_a_run_finished_before_its_call_was_cut_off_is_not_computed_again(
    runs: dict[str, Any],
) -> None:
    """The call cut off after the run's last word: the restarted call answers the run's
    status and computes nothing."""
    api, run_id = runs["api"], runs["run_id"]
    late = _worker(api)

    def launched(state: Any) -> None:
        raise AssertionError("a finished run was computed again")

    late._launch = launched  # type: ignore[method-assign]
    assert late.execute(run_id) == "done"
    assert api.registry.get_jobs(run_id)[0]["status"] == "done"


def test_a_shutting_down_interpreter_cuts_off_every_run() -> None:
    orch = Orchestrator.__new__(Orchestrator)
    orch.cut_off = {"r_cut"}
    assert orch.is_cut_off("r_cut") and not orch.is_cut_off("r_other")
    try:
        cft._shutdown = True  # type: ignore[attr-defined]
        assert orch.is_cut_off("r_other")
    finally:
        cft._shutdown = False  # type: ignore[attr-defined]
    assert not orch.is_cut_off("r_other")
