"""Cold preview jobs answer pending promptly, keep their state in the run's store, so a poll
that reaches another container never starts them again, and retry failures."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from fastapi import HTTPException

from gisele.api import productive_preview_jobs as jobs
from gisele.data.storage import LocalStore

RUN = "r_preview_jobs"


def wait(key: str) -> None:
    job = jobs.running(RUN, key)
    if job is not None:
        job.result(timeout=5)


def forbidden() -> dict:
    pytest.fail("a job whose state is in the store must not start again")


def test_cold_first_open_polls_one_job_without_blocking(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    started, release = Event(), Event()
    calls = []

    def compute() -> dict:
        calls.append(1)
        started.set()
        assert release.wait(5)
        return {"existing": [], "candidates": []}

    try:
        assert jobs.answer(store, RUN, "cold", compute)["status"] == "computing"
        assert started.wait(2)
        assert jobs.answer(store, RUN, "cold", compute)["status"] == "computing"
        assert calls == [1]
    finally:
        release.set()
    wait("cold")
    assert jobs.answer(store, RUN, "cold", compute) == {"existing": [], "candidates": []}
    assert calls == [1]
    # the answer sits beside the run's steps, never inside one
    assert store.exists(f"runs/{RUN}/productive_preview/cold.json")


def test_a_poll_on_another_container_reads_the_stored_state(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    started, release = Event(), Event()

    def compute() -> dict:
        started.set()
        assert release.wait(5)
        return {"existing": [{"id": "a"}]}

    try:
        jobs.answer(store, RUN, "shared", compute)
        assert started.wait(2)
        # another container shares the store, not this process's pool: it answers from the
        # stored state, and never starts the job itself
        running = dict(jobs._RUNNING)
        jobs._RUNNING.clear()
        try:
            assert jobs.answer(store, RUN, "shared", forbidden)["status"] == "computing"
        finally:
            jobs._RUNNING.update(running)
    finally:
        release.set()
    wait("shared")
    jobs._RUNNING.clear()
    assert jobs.answer(store, RUN, "shared", forbidden) == {"existing": [{"id": "a"}]}


def test_a_lost_job_is_started_again(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    lost = (datetime.now(UTC) - timedelta(seconds=jobs.STALE_S + 1)).isoformat()
    jobs._put(store, jobs.path(RUN, "lost"), {"status": "computing", "started_at": lost})
    assert jobs.answer(store, RUN, "lost", lambda: {"existing": []})["status"] == "computing"
    wait("lost")
    assert jobs.answer(store, RUN, "lost", forbidden) == {"existing": []}


def test_failed_preview_is_reported_once_then_retried(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)

    def fail() -> dict:
        raise ValueError("synthetic preview failure")

    jobs.answer(store, RUN, "failed", fail)
    wait("failed")
    with pytest.raises(HTTPException) as raised:
        jobs.answer(store, RUN, "failed", fail)
    assert raised.value.status_code == 500 and raised.value.detail == jobs.FAILED
    # the failure is never served again: the next ask starts the job
    assert jobs.answer(store, RUN, "failed", lambda: {"existing": []})["status"] == "computing"
    wait("failed")
    assert jobs.answer(store, RUN, "failed", fail) == {"existing": []}


def test_a_pending_run_stays_a_409(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)

    def pending() -> dict:
        raise HTTPException(409, "waiting for blocks 2 and 4")

    jobs.answer(store, RUN, "pending", pending)
    wait("pending")
    with pytest.raises(HTTPException) as raised:
        jobs.answer(store, RUN, "pending", pending)
    assert raised.value.status_code == 409
