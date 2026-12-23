"""A first run's call killed while its second run is in flight.

Newgate's and Eastfield's second runs were computed in their first run's call and died with its
container. One restarted call came before its first run had finished, and started a
second second run beside the first one.

A run worker's second run is now a call of its own (`Orchestrator._call`), with its job and
heartbeat. The first call's death leaves it computing, and the restarted call neither starts
another nor touches it. A second run that a dead call left unfinished (the way before, or a
launch that never came) is resumed by the restarted call, under its own id, so the first run
still points to it (`Orchestrator.resume_next`).

The second run here is the plot-PV loop's pass, forced by a check that never fits; the kill is
`test_preempted_run`'s: the call's thread ends with an exception while the interpreter shuts
down under the steps it launched."""

from __future__ import annotations

import concurrent.futures.thread as cft
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import TEST_SKIPS, create_app
from gisele.api.runner import Orchestrator, worker_job
from gisele.core.block5 import fit
from gisele.data import layout
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.release_defaults import BEFORE_RELEASE
from tests.fixtures.runs import WAIT_S

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


class Preempted(BaseException): ...


def _never_fits(*args: Any, **kwargs: Any) -> fit.FitCheck:
    got = _real_check(*args, **kwargs)
    assert got.kwp is not None, "block 6 sized no PV: no field to fit"
    return got.model_copy(update={"fits": False, "need_m2": (got.need_m2 or 0.0) + 1e6})


_real_check = fit.check


@pytest.fixture(scope="module")
def world() -> Any:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="second_run_"))
    ctx = synthetic.build(tmp / "data")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(fit, "check", _never_fits)
        client = TestClient(create_app(profile="test", ctx=ctx, home=tmp / "hosted"))
        api = client.app.state.services()[0]  # type: ignore[attr-defined]
        api.launcher = lambda rid: f"fc-{rid}"  # the run worker's calls, made by hand below
        yield api, client


def _worker(api: Any, calls: list[str] | None) -> Orchestrator:
    """A run worker's orchestrator in a container of its own. With `calls`, a run it starts
    is a call of its own, recorded there and made by hand; without, it computes in this
    call, the way before."""
    w = Orchestrator(api.registry, api.runs, api.ctx, api.profile, TEST_SKIPS)
    if calls is not None:
        w.launcher = lambda rid: calls.append(rid) or f"fc-{rid}"
    return w


def _new_run(client: TestClient, seed: int, assumptions: dict[str, Any] | None = None) -> str:
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    params: dict[str, Any] = {"seed": seed}
    if assumptions:
        params["assumptions"] = assumptions
    got = client.post("/api/runs", json={"site_id": site, "params": params}).json()
    run_id: str = got["run_id"]
    return run_id


def _kill(first: Orchestrator, run_id: str, when: Any, hook: str) -> None:
    """The first call, preempted once `when()` holds: its thread ends with an exception and
    its interpreter shuts down while the steps it launched go on."""

    def preempted(*args: Any, **kwargs: Any) -> None:
        deadline = time.time() + WAIT_S
        while time.time() < deadline:
            if when():
                cft._shutdown = True  # type: ignore[attr-defined]
                raise Preempted("Container terminated due to preemption")
            time.sleep(0.01)
        raise AssertionError("the moment to kill the call never came")

    setattr(first, hook, preempted)
    try:
        with pytest.raises(Preempted):
            first.execute(run_id)
        deadline = time.time() + WAIT_S
        while first.live and time.time() < deadline:
            time.sleep(0.05)
        assert not first.live, "the killed call's runs never settled"
    finally:
        cft._shutdown = False  # type: ignore[attr-defined]


def _blocks(api: Any, run_id: str) -> dict[str, str]:
    return {b["block"]: b["status"] for b in api.registry.get_blocks(run_id)}


@contextmanager
def _alive(api: Any, run_id: str) -> Iterator[None]:
    """A run's own call alive elsewhere: its job touched, as the run worker's heartbeat does
    every 30 s. Untouched, the job reads as a dead call once `HEARTBEAT_ALIVE_S` has passed."""
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(1.0):
            api.registry.touch_job(worker_job(run_id))

    heart = threading.Thread(target=beat, daemon=True)
    heart.start()
    try:
        yield
    finally:
        stop.set()
        heart.join()


def test_a_second_run_with_its_own_call_outlives_the_first_call(world: Any) -> None:
    api, client = world
    run_id = _new_run(client, seed=11)
    calls: list[str] = []
    # killed as soon as its second run has been launched, its own steps still running
    _kill(_worker(api, calls), run_id, lambda: bool(calls), "wait")
    (cont,) = calls
    assert api.registry.get_run(run_id)["moved_to"] == cont
    job = [j for j in api.registry.get_jobs(cont) if j["block"] == "run"]
    assert job and job[0]["status"] == "running"  # a call of its own, with its job
    # the host restarts the first call: it finishes the first run, from the cache where the
    # killed call got to, and starts no other second run beside the one in flight, whose
    # own call is alive meanwhile
    with _alive(api, cont):
        assert _worker(api, calls).execute(run_id) == "done"
    assert calls == [cont]
    assert api.registry.get_run(run_id)["moved_to"] == cont
    # the second run's own call computes it to the end
    assert _worker(api, calls).execute(cont) == "done"
    assert set(_blocks(api, cont).values()) <= {"done", "cached"}
    assert api.runs.exists(layout.run_file(cont, "manifest.json"))


def test_a_second_run_left_in_a_dead_call_is_resumed_by_the_restarted_one(world: Any) -> None:
    api, client = world
    run_id = _new_run(client, seed=12)
    first = _worker(api, None)  # the way before: the second run computes in this call

    def second_in_flight() -> bool:
        nxt = (api.registry.get_run(run_id) or {}).get("moved_to")
        return bool(nxt) and "running" in _blocks(api, str(nxt)).values()

    # the first run done, the call is killed while its second run computes in it
    _kill(first, run_id, second_in_flight, "wait_all")
    assert api.registry.get_run(run_id)["status"] == "done"
    cont = str(api.registry.get_run(run_id)["moved_to"])
    left = api.registry.get_run(cont)
    assert left["status"] == "running" and not api.registry.get_jobs(cont)
    assert not api.runs.exists(layout.run_file(cont, "manifest.json"))
    # the host restarts the first call: the first run is done, and its second run, which only
    # that call computed, is resumed under its own id, every step it finished from the cache
    assert _worker(api, None).execute(run_id) == "done"
    assert api.registry.get_run(run_id)["moved_to"] == cont
    assert api.registry.get_run(cont)["status"] == "done"
    blocks = _blocks(api, cont)
    assert set(blocks.values()) <= {"done", "cached"}, blocks
    assert "cached" in blocks.values()
    assert api.runs.exists(layout.run_file(cont, "manifest.json"))


def test_a_restarted_call_leaves_a_second_run_alive_on_its_own_call(world: Any) -> None:
    """The resume reads a second run with its own call as computed elsewhere while its job is
    touched, and as dead once its worker has stopped touching it."""
    api, client = world
    run_id = _new_run(client, seed=13, assumptions=BEFORE_RELEASE)
    calls: list[str] = []
    w = _worker(api, calls)
    assert w.execute(run_id) == "done"
    (cont,) = calls
    assert w.resume_next(run_id) is None  # its call was just made: alive
    old = "2026-10-30T00:00:00+00:00"
    api.registry.db.execute("UPDATE jobs SET updated_at = %s WHERE run_id = %s", (old, cont))
    api.registry.set_run_status(cont, "running")
    assert w.resume_next(run_id) == cont  # no touch for hours: its call is made again
    assert calls == [cont, cont]
