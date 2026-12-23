"""Worker processes for the heavy local steps (block 7's search, MicroGridsPy's solve).

A worker never outlives the process that started it. A worker blocks on its queue for
good once its parent is gone, since it holds the queue's write end too, so a server
that was killed, or that hung on its way out, used to leave its workers behind with a
few hundred MB each. Each worker now watches its parent and ends when the parent does,
and closing a pool ends its workers rather than asking them to go.
"""

from __future__ import annotations

import contextlib
import multiprocessing as mp
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from typing import Any


def _exit_with_parent(parent: int) -> None:
    """In each worker, once: end the worker when its parent is no longer there."""

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(2.0)
        os._exit(0)

    threading.Thread(target=watch, name="exit-with-parent", daemon=True).start()


def spawn_pool(workers: int) -> ProcessPoolExecutor:
    """A pool of `workers` spawned processes that end with this one."""
    return ProcessPoolExecutor(
        max_workers=workers,
        mp_context=mp.get_context("spawn"),
        initializer=_exit_with_parent,
        initargs=(os.getpid(),),
    )


def _below_and_exit_with_parent(parent: int, nice: int) -> None:
    """In each worker, once: run `nice` steps below the parent's priority, so the parent's
    own threads win the cores when both want them, and end with the parent."""
    # Windows has no os.nice: there the workers run at the parent's priority
    if hasattr(os, "nice"):
        with contextlib.suppress(OSError):
            os.nice(nice)
    _exit_with_parent(parent)


def spawn_pool_below(workers: int, nice: int) -> ProcessPoolExecutor:
    """A pool like `spawn_pool`'s whose workers run `nice` steps below this process: they use every
    core this process leaves idle, and yield the rest."""
    return ProcessPoolExecutor(
        max_workers=workers,
        mp_context=mp.get_context("spawn"),
        initializer=_below_and_exit_with_parent,
        initargs=(os.getpid(), nice),
    )


def _below_exit_and_init(
    parent: int, nice: int, init: Callable[..., None], args: tuple[Any, ...]
) -> None:
    """In each worker, once: as `spawn_pool_below`'s workers, then the pool's own set-up."""
    _below_and_exit_with_parent(parent, nice)
    init(*args)


def spawn_pool_below_with(
    workers: int, nice: int, initializer: Callable[..., None], initargs: tuple[Any, ...]
) -> ProcessPoolExecutor:
    """A pool like `spawn_pool_below`'s whose workers each run `initializer(*initargs)` once,
    so read-only inputs shared by every task reach each worker once, not once a task."""
    return ProcessPoolExecutor(
        max_workers=workers,
        mp_context=mp.get_context("spawn"),
        initializer=_below_exit_and_init,
        initargs=(os.getpid(), nice, initializer, initargs),
    )


def close_pool(pool: ProcessPoolExecutor) -> None:
    """Stop a pool and end its workers, idle or not."""
    procs = list((getattr(pool, "_processes", None) or {}).values())
    pool.shutdown(wait=False, cancel_futures=True)
    for proc in procs:
        if proc.is_alive():
            proc.terminate()
