"""The background pass: land cover, Seen and said and history computed when the run starts and
stored with it, the routes serving the stored part, saying "computing" while the pass works, and
computing on the ask where there is no pass, as before it."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import context_pass as cp
from gisele.api import history as hist
from gisele.api import landchange as lcv
from gisele.api import raster_store, run_tiles
from gisele.api import seen as seen_mod
from gisele.core import history as core_history
from gisele.core.version import CODE_VERSION
from gisele.data import layout
from gisele.data.storage import LocalStore
from tests.fixtures.golden import client_on, new_site

PARTS = {"land_change": "land-change", "seen": "seen", "history": "history"}
# each counted fake's call: the part, the calling thread and when (`app_run`)
CALLERS: list[tuple[str, str, float]] = []


def versions() -> dict[str, str]:
    """The version of the code that makes each part today, as the app reads it."""
    return {
        "land_change": lcv.CODE_VERSION,
        "seen": seen_mod.CODE_VERSION,
        "history": f"{core_history.CODE_VERSION};{CODE_VERSION}",
        "rasters": raster_store.CODE_VERSION,
        # the map tiles, drawn from the rasters (`run_tiles`)
        "tiles": run_tiles.CODE_VERSION,
    }


def _keep(
    store: Any, rid: str, part: str, body: dict[str, Any], version: str | None = None
) -> None:
    """A part as the pass stores it: with the version of the code that made it."""
    kept = {"version": versions()[part] if version is None else version, "body": body}
    store.put_bytes(cp.part_path(rid, part), json.dumps(kept).encode())


# ------------------------------------------------------------------ the pass alone


def test_the_pass_stores_every_part_and_says_how_long_each_took(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    landed = iter([False, False, True])
    slept: list[float] = []
    record = cp.run(
        store,
        "r_1",
        {
            "land_change": lambda: {"years": [2017, 2024]},
            "seen": lambda: {"photos": []},
            "history": lambda: {"growth": [1, 2]},
        },
        lambda: next(landed),
        poll_s=1.0,
        sleep=slept.append,
    )
    assert record["status"] == "done" and record["failed"] == []
    assert record["version"] == cp.VERSION
    for part in ("land_change", "seen", "history"):
        assert record["parts"][part]["status"] == "done"
        assert record["parts"][part]["seconds"] >= 0
    # the history waited twice for block 2's buildings
    assert slept == [1.0, 1.0]
    assert cp.read(store, "r_1", "land_change") == {"years": [2017, 2024]}
    assert cp.read(store, "r_1", "history") == {"growth": [1, 2]}
    # each part is read only by the code that made it
    assert cp.read(store, "r_1", "land_change", "") == {"years": [2017, 2024]}
    assert cp.read(store, "r_1", "land_change", "landchange-view/9") is None
    assert cp.status(store, "r_1") == record
    assert not cp.working_on(record, "seen") and not cp.lost(record)


def test_the_pass_and_a_route_keep_a_part_in_the_same_bytes(tmp_path: Path) -> None:
    """A part the route computes for a run the pass never stored it for is kept through `cp.keep`,
    as the pass keeps it: the same bytes."""
    body = {"layers": [{"id": "solar-pvout", "title": "Solar résource"}], "bytes": 9}
    by_pass, by_route = LocalStore(tmp_path / "pass"), LocalStore(tmp_path / "route")
    cp.run(by_pass, "r_1", {"tiles": lambda: body}, lambda: True, versions={"tiles": "t/1"})
    cp.keep(by_route, "r_1", "tiles", "t/1", body)
    key = cp.part_path("r_1", "tiles")
    assert by_route.get_bytes(key) == by_pass.get_bytes(key)
    assert cp.read(by_route, "r_1", "tiles", "t/1") == body


def test_a_part_that_fails_is_recorded_and_left_to_the_route(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)

    def boom() -> dict[str, Any]:
        raise RuntimeError("the land cover tiles did not answer")

    record = cp.run(
        store,
        "r_2",
        {"land_change": boom, "seen": lambda: {"ok": 1}},
        lambda: True,
    )
    assert record["status"] == "done" and record["failed"] == ["land_change"]
    info = record["parts"]["land_change"]
    assert info["status"] == "failed" and "did not answer" in info["error"]
    assert cp.read(store, "r_2", "land_change") is None
    assert cp.read(store, "r_2", "seen") == {"ok": 1}
    assert not cp.working_on(record, "land_change")


def test_the_history_stops_waiting_for_buildings_that_never_land(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    record = cp.run(
        store,
        "r_3",
        {"history": lambda: pytest.fail("computed without its buildings")},
        lambda: False,
        wait_s=3.0,
        poll_s=1.0,
        sleep=lambda s: None,
    )
    assert record["parts"]["history"]["status"] == "failed"
    assert "did not land" in record["parts"]["history"]["error"]


def test_the_wait_the_page_is_told(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    record = cp.queued(store, "r_4", "thread")
    assert record["status"] == "queued" and cp.working_on(record, "seen")
    got = cp.computing(record, "land_change")
    assert got["status"] == "computing" and got["part"] == "land_change"
    assert 5 <= got["eta_s"] <= cp.EXPECTED_S["land_change"]
    # never under 5 s, however long the part has run
    late = {
        **record,
        "parts": {"seen": {"status": "running", "started_at": "2026-01-01T00:00:00+00:00"}},
    }
    assert cp.computing(late, "seen")["eta_s"] == 5
    # the history waiting for its buildings: its whole expected time
    waiting = {**record, "parts": {"history": {"status": "waiting"}}}
    assert cp.computing(waiting, "history")["eta_s"] == round(cp.EXPECTED_S["history"])


def test_a_pass_away_too_long_is_taken_as_lost() -> None:
    old = {"status": "running", "started_at": "2026-01-01T00:00:00+00:00", "parts": {}}
    assert cp.lost(old) and not cp.working_on(old, "seen")
    assert not cp.lost({"status": "done", "started_at": "2026-01-01T00:00:00+00:00"})
    assert cp.lost({"status": "queued"})  # no time at all


# ------------------------------------------------------------------ the routes


@pytest.fixture
def app_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, str, dict[str, int]]:
    """A stored run on the test app, with the three views replaced by counting fakes (the
    real ones read public services this test does not reach)."""
    calls = {"land_change": 0, "seen": 0, "history": 0, "rasters": 0}
    CALLERS.clear()

    def counted(part: str) -> None:
        # which thread computed the part, for a failure's message
        calls[part] += 1
        CALLERS.append((part, threading.current_thread().name, round(time.time(), 3)))

    def fake_land(*args: Any, **kwargs: Any) -> dict[str, Any]:
        counted("land_change")
        return {"view": "land_change"}

    def fake_seen(*args: Any, **kwargs: Any) -> dict[str, Any]:
        counted("seen")
        return {"view": "seen"}

    def fake_history(*args: Any, **kwargs: Any) -> tuple[dict[str, Any], bool]:
        counted("history")
        return {"view": "history"}, False

    def fake_rasters(*args: Any, **kwargs: Any) -> dict[str, Any]:
        counted("rasters")
        return {"view": "rasters", "layers": []}

    monkeypatch.setattr(lcv, "land_change_view", fake_land)
    monkeypatch.setattr(seen_mod, "view", fake_seen)
    monkeypatch.setattr(hist, "site_history", fake_history)
    monkeypatch.setattr(raster_store, "build", fake_rasters)
    client = client_on(tmp_path / "data", tmp_path / "home")
    site = new_site(client)
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    rid = "r_context_pass"
    registry.create_run(
        rid, site, "context", "test", "test", "test", 7, {}, orch.runs.uri(layout.run_folder(rid))
    )
    twin = json.dumps({"summary": {"persons": {"value": 120}}}).encode()
    orch.runs.put_bytes(layout.run_file(rid, "block2", "output.json"), twin)
    return client, rid, calls


def test_without_a_pass_each_route_computes_on_the_ask_as_before(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GISELE_CONTEXT_PASS", raising=False)
    client, rid, calls = app_run
    for part, route in PARTS.items():
        r = client.get(f"/api/runs/{rid}/{route}")
        assert r.status_code == 200, (part, r.text)
        assert r.json()["view"] == part
        assert calls[part] == 1
    # the test profile starts no pass
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    assert cp.status(store, rid) is None


def test_async_context_reads_never_start_or_recompute_a_missing_pass(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_CONTEXT_PASS", "1")
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    for route in ("history", "land-change", "seen", "site-context"):
        response = client.get(f"/api/runs/{rid}/{route}?async=1")
        assert response.status_code == 200 and response.json()["status"] == "unavailable"
        assert response.headers["Cache-Control"] == "no-store"
    assert cp.status(store, rid) is None and not any(calls.values())


def test_a_call_from_the_apps_own_code_computes_as_the_synchronous_route_does(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """That call must compute as the synchronous route does, never answer `unavailable`: a report
    built on that answer lost its history panel and was kept for the deploy."""
    monkeypatch.delenv("GISELE_CONTEXT_PASS", raising=False)
    client, rid, calls = app_run
    routes = {getattr(r, "path", ""): r for r in client.app.routes}
    for part, route in PARTS.items():
        got = routes[f"/api/runs/{{run_id}}/{route}"].endpoint(rid)  # type: ignore[attr-defined]
        body = json.loads(bytes(got.body)) if hasattr(got, "body") else got
        assert body.get("view") == part, (part, body)
        assert calls[part] == 1


def test_async_seen_exposes_held_photo_links_and_leaves_the_saved_json_unchanged(
    app_run: tuple[TestClient, str, dict[str, int]],
) -> None:
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    body = {
        "photos": {
            "items": [
                {
                    "link": "https://example.test/photo",
                    "thumb": "https://example.test/thumb",
                    "licence": "CC BY",
                }
            ]
        }
    }
    path = cp.part_path(rid, "seen")
    original = json.dumps({"version": seen_mod.CODE_VERSION, "body": body}).encode()
    store.put_bytes(path, original)
    shown = client.get(f"/api/runs/{rid}/seen?async=1").json()["photos"]
    assert shown["source"] == "Wikimedia Commons"
    photo = shown["items"][0]
    assert photo["page_url"] == photo["link"] and photo["thumbnail_url"] == photo["thumb"]
    assert photo["licence"] == "CC BY" and store.get_bytes(path) == original
    assert calls["seen"] == 0


def test_a_stored_part_is_served_as_the_pass_stored_it(
    app_run: tuple[TestClient, str, dict[str, int]],
) -> None:
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    for part in cp.PARTS:
        _keep(store, rid, part, {"view": part, "from_pass": True})
    for part, route in PARTS.items():
        r = client.get(f"/api/runs/{rid}/{route}")
        assert r.status_code == 200 and r.json() == {"view": part, "from_pass": True}
    assert calls == {"land_change": 0, "seen": 0, "history": 0, "rasters": 0}


def test_while_the_pass_works_the_route_says_computing_and_is_never_cached(
    app_run: tuple[TestClient, str, dict[str, int]],
) -> None:
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    cp.queued(store, rid, "thread")
    for part, route in PARTS.items():
        r = client.get(f"/api/runs/{rid}/{route}", params={"async": 1})
        assert r.status_code == 202, (part, r.text)
        assert r.headers["cache-control"] == "no-store"
        body = r.json()
        assert body["status"] == "computing" and body["part"] == part and body["eta_s"] >= 5
    assert calls == {"land_change": 0, "seen": 0, "history": 0, "rasters": 0}


def test_a_page_that_does_not_ask_async_is_answered_once_the_pass_stores_the_part(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The web app as it stands reads any answer as the part: it is never told "computing",
    it waits for the pass, and past the part's wait the part is computed on the ask."""
    import threading

    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    cp.queued(store, rid, "thread")

    def later() -> None:
        time.sleep(0.5)
        _keep(store, rid, "seen", {"view": "seen", "late": 1})

    threading.Thread(target=later).start()
    r = client.get(f"/api/runs/{rid}/seen")
    assert r.status_code == 200 and r.json() == {"view": "seen", "late": 1}
    assert calls["seen"] == 0
    # past the wait, computed here
    monkeypatch.setitem(cp.WAIT_S, "land_change", 0.2)
    r = client.get(f"/api/runs/{rid}/land-change")
    assert r.status_code == 200 and r.json() == {"view": "land_change"}
    assert calls["land_change"] == 1


def test_a_part_stored_by_older_code_is_not_served(
    app_run: tuple[TestClient, str, dict[str, int]],
) -> None:
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    record = cp.queued(store, rid, "thread")
    record.update(status="done", parts={p: {"status": "done"} for p in cp.PARTS})
    cp._put_status(store, rid, record)
    _keep(store, rid, "land_change", {"view": "old land cover"}, version="landchange-view/0")
    store.put_bytes(cp.part_path(rid, "seen"), json.dumps({"view": "no version"}).encode())
    r = client.get(f"/api/runs/{rid}/land-change")
    assert r.status_code == 200 and r.json() == {"view": "land_change"}
    assert calls["land_change"] == 1
    r = client.get(f"/api/runs/{rid}/seen")
    assert r.status_code == 200 and r.json() == {"view": "seen"} and calls["seen"] == 1


def test_a_part_the_pass_could_not_compute_is_computed_on_the_ask(
    app_run: tuple[TestClient, str, dict[str, int]],
) -> None:
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    cp.abandoned(store, rid, "RuntimeError: no container")
    r = client.get(f"/api/runs/{rid}/seen")
    assert r.status_code == 200 and r.json() == {"view": "seen"} and calls["seen"] == 1


def test_a_run_the_pass_has_not_seen_gets_it_on_the_first_ask(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_CONTEXT_PASS", "1")
    client, rid, calls = app_run
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    first = client.get(f"/api/runs/{rid}/land-change")
    assert first.status_code in (200, 202)
    deadline = time.time() + 30
    while (cp.status(store, rid) or {}).get("status") != "done" and time.time() < deadline:
        time.sleep(0.05)
    record = cp.status(store, rid)
    assert record is not None and record["status"] == "done" and record["failed"] == []
    assert record["where"] == "thread"
    # each part computed once, by the pass, and served from the run's folder after; a failure says
    # who computed what and what the pass recorded (an intermittent second land change on two full
    # sets, never reproduced alone)
    seen = f"first answer {first.status_code}, callers {CALLERS}, pass {record}"
    assert calls == {"land_change": 1, "seen": 1, "history": 1, "rasters": 1}, seen
    for part, route in PARTS.items():
        r = client.get(f"/api/runs/{rid}/{route}")
        assert r.status_code == 200 and r.json()["view"] == part
    assert calls == {"land_change": 1, "seen": 1, "history": 1, "rasters": 1}, (
        f"callers {CALLERS}, pass {cp.status(store, rid)}"
    )


def test_a_pass_that_cannot_start_leaves_the_route_to_compute(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_CONTEXT_PASS", "1")
    client, rid, calls = app_run

    class NoThread:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("can't start new thread")

    import gisele.api.app as app_mod

    monkeypatch.setattr(app_mod.threading, "Thread", NoThread)
    r = client.get(f"/api/runs/{rid}/seen")
    assert r.status_code == 200 and r.json() == {"view": "seen"} and calls["seen"] == 1
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    record = cp.status(store, rid)
    assert record is not None and record["failed"] == list(cp.PARTS)
    assert "can't start new thread" in record["error"]


def test_a_batch_run_gets_no_pass(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_CONTEXT_PASS", "1")
    client, _, calls = app_run
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    site = new_site(client)
    rid = "r_context_batch"
    registry.create_run(
        rid,
        site,
        "context-batch",
        "test",
        "test",
        "test",
        7,
        {"batch": True},
        orch.runs.uri(layout.run_folder(rid)),
    )
    r = client.get(f"/api/runs/{rid}/seen")
    assert r.status_code == 200 and calls["seen"] == 1
    assert cp.status(orch.runs, rid) is None


def test_a_new_run_starts_its_pass(
    app_run: tuple[TestClient, str, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/runs starts the pass beside a new run, never a batch's or a cached one."""
    monkeypatch.setenv("GISELE_CONTEXT_PASS", "1")
    client, _, _ = app_run
    orch, _, _ = client.app.state.services()  # type: ignore[attr-defined]
    started: list[str] = []
    monkeypatch.setattr(orch, "start_run", lambda *a, **k: ("r_new_one", False))
    import gisele.api.app as app_mod

    class Recorded:
        def __init__(self, target: Any, args: tuple[Any, ...], daemon: bool) -> None:
            started.append(str(args[0]))

        def start(self) -> None:
            return None

    monkeypatch.setattr(app_mod.threading, "Thread", Recorded)
    site = new_site(client)
    r = client.post("/api/runs", json={"site_id": site, "params": {}})
    assert r.status_code == 200 and r.json() == {"run_id": "r_new_one", "cached": False}
    assert started == ["r_new_one"]
    assert (cp.status(orch.runs, "r_new_one") or {}).get("status") == "queued"
    # a finished run given back from its key starts none
    monkeypatch.setattr(orch, "start_run", lambda *a, **k: ("r_done_one", True))
    client.post("/api/runs", json={"site_id": site, "params": {}})
    assert started == ["r_new_one"]
