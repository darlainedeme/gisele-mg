"""The local worker pools (block 7's search, MicroGridsPy's solve) never outlive the
process that started them, however it ends."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest

CHILD = """
import os, sys, time
from gisele.api.pools import spawn_pool

if __name__ == "__main__":
    pool = spawn_pool(1)
    print(pool.submit(os.getpid).result(), flush=True)
    time.sleep(120)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie that nobody reaps is gone for our purpose; a process reaped between the two
    # probes is gone too, and /proc answers its read with ESRCH (ProcessLookupError)
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL and /proc are Unix's")
def test_a_worker_ends_when_its_parent_is_killed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    script = tmp_path / "child.py"
    script.write_text(CHILD)
    child = subprocess.Popen(
        [sys.executable, str(script)], stdout=subprocess.PIPE, text=True, cwd=tmp_path
    )
    try:
        assert child.stdout is not None
        worker = int(child.stdout.readline())
        assert _alive(worker)
        # no exit handler runs on SIGKILL: the worker must notice by itself
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=10)
        deadline = time.monotonic() + 10
        while _alive(worker) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not _alive(worker)
    finally:
        if child.poll() is None:
            child.kill()


@pytest.mark.skipif(not hasattr(os, "nice"), reason="no process priority by os.nice (Windows)")
def test_a_pool_below_runs_its_workers_below_this_process_and_ends_with_it() -> None:
    """MicroGridsPy's solves yield the cores to the run's own steps."""
    from gisele.api import mgpy_run
    from gisele.api.pools import close_pool, spawn_pool_below

    pool = spawn_pool_below(1, mgpy_run.MGPY_NICE)
    try:
        here = os.nice(0)
        assert pool.submit(os.nice, 0).result() == min(here + mgpy_run.MGPY_NICE, 19)
        worker = pool.submit(os.getpid).result()
    finally:
        close_pool(pool)
    deadline = time.monotonic() + 10
    while _alive(worker) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(worker)


def test_closing_a_pool_ends_its_workers() -> None:
    from gisele.api.pools import close_pool, spawn_pool

    pool = spawn_pool(1)
    worker = pool.submit(os.getpid).result()
    close_pool(pool)
    deadline = time.monotonic() + 10
    while _alive(worker) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(worker)
