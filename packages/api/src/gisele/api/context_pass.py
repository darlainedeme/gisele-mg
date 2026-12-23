"""The background pass: the Context page's land cover, Seen and said, and
history (growth and night lights) computed when the run starts, so no page computes them on open.

Until now each was read on request, the first time a page asked, and kept in its own cache
(`landchange`, `seen`, `history`); the first reader waited for it. The pass starts with the
run, on a thread of its own, so the run itself is never slower for it. Each part is stored with
the run, under `runs/<run_id>/context/<part>.json`, as the route would serve it; the pass's own
record, `context/pass.json`, says which parts are done and how long each took.

A route reads the stored part first. While the pass is still working on it, a page that asks
with `?async=1` is answered `{"status": "computing", "eta_s": ...}` (HTTP 202) and asks again;
a page that does not (the web app as it stands) is answered once the pass has stored the part,
or after `WAIT_S` with the part computed on the ask. A run the pass
has not seen (one stored before it, a moved power house's continuation) gets the pass started
on the first ask; a part the pass could not compute is computed on the ask, as before. A pass
left queued or running for longer than `STALE_S` is taken as lost and started again.

Nothing here moves a number: each part is the same view, with the same caches underneath.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from gisele.data import layout
from gisele.data.storage import NotFound, ObjectStore, StoreError

# 1: land cover, Seen and said and history at run time (18 Nov 2026); each part stored with the
# version of the code that made it, read only by that code
VERSION = 1
FOLDER = "context"
STATUS = "pass.json"
PARTS = ("land_change", "seen", "history", "rasters", "tiles")
# the seconds each part is expected to take before its first timing, for the page's wait:
# the pass's own timings replace them once a part has run
EXPECTED_S: dict[str, float] = {
    "land_change": 60.0,
    "seen": 20.0,
    "history": 90.0,
    # the raster store (`raster_store`), for the map tiles
    "rasters": 60.0,
    "tiles": 60.0,
}
# how long the history waits for block 2's buildings, which it reads
WAIT_FOR_BUILDINGS_S = 1800.0
POLL_S = 5.0
# a pass queued or running this long is taken as lost (its container went) and started again
STALE_S = 2400.0
# how long a route asked without `?async=1` waits for the pass to store a part before it
# computes the part itself, under the web app's own wait for each route (`api.ts`: 30 s for
# the history, 60 s for the others)
WAIT_S: dict[str, float] = {"land_change": 40.0, "seen": 40.0, "history": 20.0, "rasters": 20.0}

Compute = Callable[[], dict[str, Any]]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _seconds_since(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return (datetime.now(UTC) - then).total_seconds()


def part_path(run_id: str, part: str) -> str:
    return layout.run_file(run_id, FOLDER, f"{part}.json")


def status_path(run_id: str) -> str:
    return layout.run_file(run_id, FOLDER, STATUS)


def _get_json(store: ObjectStore, path: str) -> dict[str, Any] | None:
    try:
        body = json.loads(store.get_bytes(path))
    except (NotFound, StoreError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def read(
    store: ObjectStore, run_id: str, part: str, version: str | None = None
) -> dict[str, Any] | None:
    """The part as the pass stored it, or None where it has not. Each part is stored with the
    version of the code that made it (`landchange-view/N`, `seen/N`, the history's), and is read
    only by that code: with `version`, a part stored under another one is None, so a deploy that
    moves a part's code computes it again."""
    got = _get_json(store, part_path(run_id, part))
    if got is None or not isinstance(got.get("body"), dict):
        return None
    if version is not None and got.get("version") != version:
        return None
    body: dict[str, Any] = got["body"]
    return body


def keep(store: ObjectStore, run_id: str, part: str, version: str, body: Any) -> None:
    """Store a part as the pass stores it: the code's version, the pass's and the body, as
    compact JSON. The pass and a route that computes a part the pass never stored (a run
    older than the part) both write through here, so the stored bytes are the same."""
    kept = {"version": version, "pass_version": VERSION, "body": body}
    data = json.dumps(kept, ensure_ascii=False, separators=(",", ":")).encode()
    store.put_bytes(part_path(run_id, part), data, "application/json")


def status(store: ObjectStore, run_id: str) -> dict[str, Any] | None:
    """The pass's record for the run, or None where no pass was started."""
    return _get_json(store, status_path(run_id))


def _put_status(store: ObjectStore, run_id: str, record: dict[str, Any]) -> None:
    body = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    store.put_bytes(status_path(run_id), body, "application/json")


def queued(store: ObjectStore, run_id: str, where: str) -> dict[str, Any]:
    """Mark the pass as started before it is spawned, so the pages say "computing" at once."""
    record = {
        "version": VERSION,
        "status": "queued",
        "where": where,
        "queued_at": now_iso(),
        "parts": {p: {"status": "pending"} for p in PARTS},
    }
    _put_status(store, run_id, record)
    return record


def abandoned(store: ObjectStore, run_id: str, why: str) -> None:
    """A pass that could not be started: recorded as done with every part failed, so the
    routes compute on the ask, as before the pass, and no page waits for it."""
    record = status(store, run_id) or {}
    record.update(
        version=VERSION,
        status="done",
        finished_at=now_iso(),
        error=why[:500],
        failed=list(PARTS),
        parts={p: {"status": "failed", "error": "the pass was not started"} for p in PARTS},
    )
    _put_status(store, run_id, record)


def lost(record: Mapping[str, Any]) -> bool:
    """Whether a pass that never finished has been away too long to wait for."""
    if record.get("status") == "done":
        return False
    since = _seconds_since(record.get("started_at") or record.get("queued_at"))
    return since is None or since > STALE_S


def working_on(record: Mapping[str, Any] | None, part: str) -> bool:
    """Whether the pass is still to give this part: queued, or running and not lost."""
    if record is None or lost(record):
        return False
    state = ((record.get("parts") or {}).get(part) or {}).get("status")
    return state in ("pending", "running", "waiting")


def computing(record: Mapping[str, Any], part: str) -> dict[str, Any]:
    """What a route answers while the pass works on a part: how long it should still take,
    from the part's start (or the pass's, for a part not started), never under 5 s."""
    info = (record.get("parts") or {}).get(part) or {}
    expected = float(EXPECTED_S.get(part, 60.0))
    if info.get("status") == "waiting":
        # the history waits for block 2's buildings: its own time once they land
        eta = expected
    else:
        since = _seconds_since(info.get("started_at") or record.get("queued_at"))
        eta = expected - (since or 0.0)
    return {
        "status": "computing",
        "part": part,
        "eta_s": round(max(5.0, eta)),
        "pass_version": VERSION,
    }


def wait_for(
    store: ObjectStore,
    run_id: str,
    part: str,
    *,
    version: str | None = None,
    wait_s: float | None = None,
    poll_s: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any] | None:
    """The part once the pass stores it, or None when it has not within the part's wait or
    the pass has given up on it."""
    limit = WAIT_S.get(part, 20.0) if wait_s is None else wait_s
    waited = 0.0
    while waited < limit:
        got = read(store, run_id, part, version)
        if got is not None:
            return got
        if not working_on(status(store, run_id), part):
            return read(store, run_id, part, version)
        sleep(poll_s)
        waited += poll_s
    return read(store, run_id, part, version)


def run(
    store: ObjectStore,
    run_id: str,
    compute: Mapping[str, Compute],
    buildings_landed: Callable[[], bool],
    *,
    versions: Mapping[str, str] | None = None,
    wait_s: float = WAIT_FOR_BUILDINGS_S,
    poll_s: float = POLL_S,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """The pass: every part of `compute` at once, the history once block 2's buildings have
    landed, each stored with the run as soon as it is done. A part that fails is recorded
    with its error and left to the route; the pass never fails the run."""
    record: dict[str, Any] = status(store, run_id) or {}
    record.update(
        version=VERSION,
        status="running",
        started_at=now_iso(),
        parts={p: {"status": "pending"} for p in compute},
    )
    record.setdefault("queued_at", record["started_at"])
    _put_status(store, run_id, record)
    t0 = time.perf_counter()
    lock = threading.Lock()

    def mark(part: str, **info: Any) -> None:
        with lock:
            record["parts"][part] = {**record["parts"][part], **info}
            with contextlib.suppress(Exception):  # a record, never a reason to stop
                _put_status(store, run_id, record)

    def one(part: str) -> None:
        if part == "history":
            mark(part, status="waiting")
            waited = 0.0
            while not buildings_landed():
                if waited >= wait_s:
                    mark(part, status="failed", error="block 2's buildings did not land")
                    return
                sleep(poll_s)
                waited += poll_s
        started = time.perf_counter()
        mark(part, status="running", started_at=now_iso())
        try:
            body = compute[part]()
        except Exception as exc:  # recorded; the route computes it on the ask, as before
            mark(
                part,
                status="failed",
                seconds=round(time.perf_counter() - started, 3),
                error=f"{type(exc).__name__}: {exc}"[:500],
            )
            return
        version = (versions or {}).get(part, "")
        keep(store, run_id, part, version, body)
        mark(
            part,
            status="done",
            seconds=round(time.perf_counter() - started, 3),
            version=version,
        )

    with ThreadPoolExecutor(max_workers=len(compute) or 1) as pool:
        for fut in [pool.submit(one, p) for p in compute]:
            fut.result()
    record.update(
        status="done",
        failed=sorted(p for p, info in record["parts"].items() if info.get("status") != "done"),
        finished_at=now_iso(),
        seconds=round(time.perf_counter() - t0, 3),
    )
    _put_status(store, run_id, record)
    return record
