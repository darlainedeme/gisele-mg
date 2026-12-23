"""Supply's selected figures change in place at their own address when the matching detailed
artifact is published; `blocks/block6` stays the stored step."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import supply_view
from gisele.api.app import create_app
from gisele.api.mgpy_run import VERDICT_FILES
from gisele.api.runner import Orchestrator
from gisele.data import layout

RUN = "r_sizing"
FULL = "block6@planner"
DETAIL = "block6_mgpy@planner"
DETAIL_FILE = VERDICT_FILES["block6"]


@pytest.fixture
def recorded(tmp_path: Path) -> tuple[TestClient, Orchestrator]:
    app = create_app(profile="test", home=tmp_path)
    orch, _, registry = app.state.services()
    registry.upsert_site("s_sizing", "sizing", "Synthetic", "draw", "MOZ", None, 0, 1, {}, {})
    return TestClient(app), orch


def _run(orch: Orchestrator, params: dict[str, Any], run_id: str = RUN) -> None:
    orch.registry.create_run(run_id, "s_sizing", run_id, "test", "v", "unknown", 0, params, "")


def _write(
    orch: Orchestrator,
    step: str,
    payload: dict[str, Any],
    file: str = "output.json",
    run_id: str = RUN,
) -> bytes:
    body = json.dumps(payload).encode()
    orch.runs.put_bytes(layout.run_file(run_id, step, file), body)
    return body


def _sized(kw: int) -> dict[str, Any]:
    return {"status": "computed", "sizes": {"pv_kwp": {"value": kw}}}


def _mg(status: str = "computed") -> dict[str, Any]:
    return {
        "status": "computed",
        "verdict": {"status": status, "files": list(VERDICT_FILES.values())},
    }


def _state(client: TestClient, lens: str = "planner") -> dict[str, Any]:
    return dict(client.get(f"/api/runs/{RUN}").json()["supply"][lens])


def _kw(response: Any) -> int:
    assert response.status_code == 200
    return int(response.json()["sizes"]["pv_kwp"]["value"])


SELECTED = f"/api/runs/{RUN}/supply/selected"
STEP = f"/api/runs/{RUN}/blocks/block6"


def _engine(response: Any) -> str:
    return str(response.json()["supply"]["engine"])


def test_same_route_replaces_the_preview_whole_and_only_for_the_ready_lens(
    recorded: tuple[TestClient, Orchestrator],
) -> None:
    client, orch = recorded
    reg = orch.registry
    _run(orch, {"supply_engine": "preview"})
    _run(orch, {"supply_engine": "preview"}, run_id="r_other")
    _write(orch, DETAIL, _mg(), run_id="r_other")
    _write(orch, DETAIL, _sized(99), DETAIL_FILE, run_id="r_other")
    reg.upsert_block("r_other", DETAIL, "done")

    quick = "block6_preview@planner"
    investor = "block6@investor"
    detail_investor = "block6_mgpy@investor"
    _write(orch, quick, _sized(10))
    reg.upsert_block(RUN, quick, "done")
    reg.upsert_block(RUN, FULL, "pending")
    reg.upsert_block(RUN, DETAIL, "waiting")
    # before block 6 is done the step has nothing to serve, as on main, and the selected
    # figures are the quick sizing's
    assert client.get(STEP).status_code == 404
    r = client.get(SELECTED)
    assert _kw(r) == 10 and _engine(r) == "preview"
    assert r.json()["supply"] == {
        "engine": "preview",
        "source": quick,
        "file": "output.json",
        "state": "pending",
        "tables": {"step": quick, "engine": "preview", "note": None},
    }
    assert _state(client) == {"source": quick, "engine": "preview", "state": "pending"}

    full = _write(orch, FULL, _sized(20))
    _write(orch, investor, _sized(40))
    reg.upsert_block(RUN, FULL, "done")
    reg.upsert_block(RUN, investor, "done")
    reg.upsert_block(RUN, DETAIL, "running")
    reg.upsert_block(RUN, detail_investor, "running")
    # The detailed outputs can exist while the worker is still writing the rest of the step.
    _write(orch, DETAIL, _mg())
    adapted = _write(orch, DETAIL, _sized(30), DETAIL_FILE)
    _write(
        orch, DETAIL, {"step_version": "mgpy/34", "output_format_version": "mgpy/34"}, "index.json"
    )
    assert _kw(client.get(SELECTED)) == 20
    assert _state(client) == {"source": FULL, "engine": "preview", "state": "running"}

    reg.upsert_block(RUN, DETAIL, "cached")
    before = reg.get_blocks(RUN)
    r = client.get(SELECTED)
    assert _kw(r) == 30 and r.content.endswith(adapted[1:])
    assert r.headers["cache-control"] == "private, no-store"
    assert r.json()["step_version"] == "mgpy/34" and r.json()["output_format_version"] is None
    # the detailed figures name their engine, and say the tables beside them are the preview's
    assert r.json()["supply"] == {
        "engine": "detailed",
        "source": DETAIL,
        "file": DETAIL_FILE,
        "state": "ready",
        "tables": {"step": FULL, "engine": "preview", "note": supply_view.TABLES_PREVIEW},
    }
    assert _state(client) == {"source": DETAIL, "engine": "detailed", "state": "ready"}
    r = client.get(SELECTED, params={"lens": "investor"})
    assert _kw(r) == 40 and _engine(r) == "preview"
    assert _state(client, "investor") == {
        "source": investor,
        "engine": "preview",
        "state": "running",
    }
    # the step's own address keeps one meaning: block 6's stored output, cached as before
    step = client.get(STEP)
    assert _kw(step) == 20 and "supply" not in step.json()
    assert step.headers["cache-control"] == "private, max-age=3600"
    assert _kw(client.get(STEP, params={"lens": "investor"})) == 40
    assert _kw(client.get(f"/api/runs/{RUN}/blocks/{FULL}")) == 20
    assert _kw(client.get(f"/api/runs/{RUN}/blocks/{DETAIL}/file/{DETAIL_FILE}")) == 30
    assert reg.get_blocks(RUN) == before
    assert orch.runs.get_bytes(layout.run_file(RUN, FULL, "output.json")) == full
    assert orch.runs.get_bytes(layout.run_file(RUN, DETAIL, DETAIL_FILE)) == adapted


@pytest.mark.parametrize(
    ("row", "output", "file", "state"),
    [
        ("failed", _mg(), True, "failed"),
        ("done", _mg("failed"), True, "failed"),
        ("done", _mg("diagnostic"), True, "unavailable"),
        ("done", _mg(), False, "unavailable"),
    ],
)
def test_failed_or_unavailable_detail_keeps_the_preview(
    recorded: tuple[TestClient, Orchestrator],
    row: str,
    output: dict[str, Any],
    file: bool,
    state: str,
) -> None:
    client, orch = recorded
    _run(orch, {"supply_engine": "preview"})
    _write(orch, FULL, _sized(20))
    _write(orch, DETAIL, output)
    if file:
        _write(orch, DETAIL, _sized(30), DETAIL_FILE)
    orch.registry.upsert_block(RUN, FULL, "done")
    orch.registry.upsert_block(RUN, DETAIL, row)
    r = client.get(SELECTED)
    assert _kw(r) == 20 and r.json()["supply"]["state"] == state
    assert r.json()["supply"]["tables"] == {"step": FULL, "engine": "preview", "note": None}
    assert _state(client) == {"source": FULL, "engine": "preview", "state": state}


@pytest.mark.parametrize("native", [True, False])
def test_a_run_configured_to_size_on_mgpy_reports_the_engine_it_used(
    recorded: tuple[TestClient, Orchestrator], native: bool
) -> None:
    client, orch = recorded
    _run(orch, {"supply_engine": "mgpy"})
    _write(orch, FULL, {**_sized(20), **({"engine": "MicroGridsPy 2.1"} if native else {})})
    orch.registry.upsert_block(RUN, FULL, "done")
    engine = "detailed" if native else "preview"
    r = client.get(SELECTED)
    assert _kw(r) == 20 and _engine(r) == engine
    # block 6 is the sizing itself here, so its tables are the same engine's
    assert r.json()["supply"]["tables"] == {"step": FULL, "engine": engine, "note": None}
    assert _state(client) == {
        "source": FULL,
        "engine": engine,
        "state": "ready" if native else "unavailable",
    }


def test_a_run_from_before_lens_branches_keeps_its_saved_result(
    recorded: tuple[TestClient, Orchestrator],
) -> None:
    client, orch = recorded
    _run(orch, {"lens": "public"})
    _write(orch, "block6", _sized(20))
    orch.registry.upsert_block(RUN, "block6", "done")
    assert _kw(client.get(STEP)) == 20
    r = client.get(SELECTED)
    assert _kw(r) == 20 and r.json()["supply"]["source"] == "block6"
    assert r.json()["supply"]["tables"]["step"] == "block6"
    status = client.get(f"/api/runs/{RUN}").json()
    assert status["lenses"] == ["planner"]
    assert status["supply"] == {
        "planner": {"source": "block6", "engine": "preview", "state": "unavailable"}
    }


def test_the_run_state_reads_both_lenses_detailed_files_side_by_side(
    recorded: tuple[TestClient, Orchestrator], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The run's answer is the first call of every study open: once MicroGridsPy is done,
    # each lens reads its step's output cold, so the two lenses read at the same time.
    from threading import Barrier

    client, orch = recorded
    _run(orch, {"supply_engine": "preview"})
    for lens in ("planner", "investor"):
        for step, payload in (
            (f"block6@{lens}", _sized(20)),
            (f"block6_mgpy@{lens}", _mg()),
        ):
            _write(orch, step, payload)
            orch.registry.upsert_block(RUN, step, "done")
        _write(orch, f"block6_mgpy@{lens}", _sized(30), DETAIL_FILE)
    both = Barrier(2)
    read = orch.read

    def side_by_side(run_id: str, *parts: str) -> bytes:
        if parts[0].startswith("block6_mgpy@") and parts[1:] == ("output.json",):
            both.wait(timeout=10)
        return read(run_id, *parts)

    monkeypatch.setattr(orch, "read", side_by_side)
    supply = client.get(f"/api/runs/{RUN}").json()["supply"]
    assert supply == {
        lens: {"source": f"block6_mgpy@{lens}", "engine": "detailed", "state": "ready"}
        for lens in ("planner", "investor")
    }


def test_the_selected_figures_answer_cleanly_when_there_is_nothing_to_select(
    recorded: tuple[TestClient, Orchestrator],
) -> None:
    # an unknown run, a run with no sizing yet, and a lens that does not exist: the right
    # status each, none kept by the browser, and nothing written
    client, orch = recorded
    missing = client.get("/api/runs/r_missing/supply/selected")
    assert missing.status_code == 404 and missing.headers["cache-control"] == "private, no-store"
    _run(orch, {"supply_engine": "preview"})
    orch.registry.upsert_block(RUN, "block6_preview@planner", "running")
    before = orch.registry.get_blocks(RUN)
    early = client.get(SELECTED)
    assert early.status_code == 404 and early.headers["cache-control"] == "private, no-store"
    assert client.get(SELECTED, params={"lens": "banker"}).status_code == 422
    assert orch.registry.get_blocks(RUN) == before
