"""Read-only preview jobs for old runs, so first open answers promptly (the population plan).

New population runs serve their stored preview. Older runs need the legacy preview
computation; the page polls while it runs, so its cold data reads stay outside the
browser's request deadline.

A job is keyed in the run's store, not in the process: its state and then its answer are one small
record, `runs/<run_id>/productive_preview/<key>.json`, beside the run's steps and never inside one,
so no step's stored output is written. A poll that reaches another container reads that record and
answers "computing", or the stored answer, without starting the job again. The thread pool below
only runs the jobs this process started. Two first asks that reach two containers at the same moment
can both start it, as the store has no compare-and-set; both write the same answer. A record left
"computing" for longer than `STALE_S` (its container went) is taken as lost and started again. A
failed job is reported once, then started again on the next ask; a failure is never served as an
answer.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from fastapi import HTTPException

from gisele.data import layout
from gisele.data.storage import NotFound, ObjectStore, StoreError

log = logging.getLogger(__name__)

# 1: a job's state and answer kept in the run's store
VERSION = 1
FOLDER = "productive_preview"
# a job left "computing" this long is taken as lost (its container went) and started again;
# a cold preview takes well under it
STALE_S = 180.0
# the jobs one process runs or queues at once; beyond it an ask is told to come back
LIMIT = 32
FAILED = "The productive-use preview could not be computed."

_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="productive-preview")
_RUNNING: dict[str, Future[None]] = {}
_LOCK = Lock()


def path(run_id: str, key: str) -> str:
    return layout.run_file(run_id, FOLDER, f"{key}.json")


def _now() -> datetime:
    return datetime.now(UTC)


def _get(store: ObjectStore, at: str) -> dict[str, Any] | None:
    try:
        body = json.loads(store.get_bytes(at))
    except (NotFound, StoreError, ValueError):
        return None
    if not isinstance(body, dict) or body.get("version") != VERSION:
        return None
    return body


def _put(store: ObjectStore, at: str, record: dict[str, Any]) -> None:
    body = {"version": VERSION, **record}
    store.put_bytes(at, json.dumps(body, separators=(",", ":")).encode(), "application/json")


def _stale(record: dict[str, Any]) -> bool:
    try:
        since = datetime.fromisoformat(str(record.get("started_at")))
    except ValueError:
        return True
    return (_now() - since).total_seconds() > STALE_S


def _run(store: ObjectStore, at: str, compute: Callable[[], dict[str, Any]]) -> None:
    try:
        _put(store, at, {"status": "done", "body": compute()})
    except HTTPException as e:
        # a 409 (blocks 2 and 4 not stored yet) stays a 409 for the poll that reads it
        _put(store, at, {"status": "failed", "code": e.status_code, "detail": e.detail})
    except Exception:
        log.exception("productive preview failed: %s", at)
        _put(store, at, {"status": "failed", "code": 500, "detail": FAILED})
    finally:
        with _LOCK:
            _RUNNING.pop(at, None)


def answer(
    store: ObjectStore, run_id: str, key: str, compute: Callable[[], dict[str, Any]]
) -> dict[str, Any]:
    """The stored answer, or {"status": "computing"} while the job runs, wherever it runs."""
    at = path(run_id, key)
    record = _get(store, at)
    status = record.get("status") if record else None
    if record is not None and status == "done":
        body: dict[str, Any] = record["body"]
        return body
    if record is not None and status == "failed":
        # reported once; the next ask starts the job again
        _put(store, at, {"status": "reported"})
        raise HTTPException(int(record.get("code") or 500), record.get("detail") or FAILED)
    if record is not None and status == "computing" and not _stale(record):
        return {"status": "computing", "retry_after_s": 1}
    with _LOCK:
        if at in _RUNNING:
            return {"status": "computing", "retry_after_s": 1}
        if len(_RUNNING) >= LIMIT:
            return {"status": "computing", "retry_after_s": 2}
        _put(store, at, {"status": "computing", "started_at": _now().isoformat()})
        _RUNNING[at] = _POOL.submit(_run, store, at, compute)
    return {"status": "computing", "retry_after_s": 1}


def running(run_id: str, key: str) -> Future[None] | None:
    """The job this process runs for the key, if any (the tests wait on it)."""
    with _LOCK:
        return _RUNNING.get(path(run_id, key))
