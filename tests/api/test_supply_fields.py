"""The Supply view projects stored inputs and timings without changing the run."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import step_versions as sv
from gisele.api.app import create_app
from gisele.api.mgpy_run import VERDICT_FILES
from gisele.api.registry import Registry
from gisele.api.runner import Orchestrator
from gisele.data import layout, scope

RUN = "r_supply"
PLANNER = "block6_mgpy@planner"
INVESTOR = "block6_mgpy@investor"
HOURS = 168


@pytest.fixture
def saved(tmp_path: Path) -> tuple[TestClient, Orchestrator, Registry]:
    app = create_app(profile="test", home=tmp_path)
    orch, _, registry = app.state.services()
    _site(registry, "s_current", 1.0)
    _run(registry, RUN, "s_current", params={"bundles": ["low"]})
    return TestClient(app), orch, registry


def _site(registry: Registry, site: str, area: float) -> None:
    registry.upsert_site(site, site, "Synthetic", "draw", "MOZ", None, 0, area, {}, {})


def _run(
    registry: Registry,
    run: str,
    site: str,
    params: dict[str, Any] | None = None,
    profile: str = "test",
) -> None:
    registry.create_run(run, site, run, profile, "v", "unknown", 0, params or {}, "")


def test_expected_ms_uses_completed_comparable_runs_only(
    saved: tuple[TestClient, Orchestrator, Registry], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, registry = saved
    _site(registry, "s_near", 1.5)
    _site(registry, "s_large", 4.0)
    for name, site, status, ms, params, profile in (
        ("one", "s_current", "done", 60_000, {}, "test"),
        ("two", "s_near", "done", 120_000, {}, "test"),
        ("cache", "s_current", "cached", 1, {}, "test"),
        ("failed", "s_current", "failed", 2, {}, "test"),
        ("large", "s_large", "done", 3, {}, "test"),
        ("off", "s_current", "done", 4, {"supply_engine": "preview_only"}, "test"),
        ("profile", "s_current", "done", 5, {}, "local"),
    ):
        _run(registry, name, site, params, profile)
        registry.set_run_status(name, "done")
        registry.upsert_block(name, PLANNER, status, duration_ms=ms)
    with monkeypatch.context() as isolated:
        isolated.setenv(scope.APP_ENV, "preview")
        _site(registry, "s_preview", 1.0)
        _run(registry, "foreign", "s_preview")
        registry.set_run_status("foreign", "done")
        registry.upsert_block("foreign", PLANNER, "done", duration_ms=6)
    registry.upsert_block(RUN, PLANNER, "running")
    registry.upsert_block(RUN, INVESTOR, "pending")
    before = registry.get_blocks(RUN)

    def status() -> dict[str, Any]:
        return {row["block"]: row for row in client.get(f"/api/runs/{RUN}").json()["blocks"]}

    rows = status()
    assert rows[PLANNER]["expected_ms"] == 90_000
    assert "expected_ms" not in rows[INVESTOR]
    assert registry.get_blocks(RUN) == before
    registry.upsert_block(RUN, INVESTOR, "running")
    assert status()[INVESTOR]["expected_ms"] is None
    registry.upsert_block(RUN, PLANNER, "done", duration_ms=80_000)
    assert "expected_ms" not in status()[PLANNER]


def _put(orch: Orchestrator, step: str, file: str, data: bytes | dict[str, Any]) -> bytes:
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    orch.runs.put_bytes(layout.run_file(RUN, step, file), body)
    return body


def _parquet(columns: dict[str, Any]) -> bytes:
    out = io.BytesIO()
    pq.write_table(pa.table(columns), out)
    return out.getvalue()


def _week_inputs(orch: Orchestrator, *, cooking: bool = True) -> dict[str, Any]:
    # Vary both the hours and years, and include a different demand bundle.
    hh = [1.0 + hour / 1024 for hour in range(HOURS)]
    days = {"year": [1] * HOURS + [4] * HOURS, "hour": list(range(HOURS)) * 2}
    profile = {key: vals * 2 for key, vals in days.items()}
    rp = [h + (2.0 if cooking else 1.0) for h in hh]
    cols = {
        **profile,
        "bundle": ["low"] * (2 * HOURS) + ["central"] * (2 * HOURS),
        "p50_kw": [10.0] * HOURS + rp + [100.0] * (2 * HOURS),
        "p50_residential_kw": [9.0] * HOURS + hh + [99.0] * (2 * HOURS),
        **({"p50_cooking_kw": [1.0] * (4 * HOURS)} if cooking else {}),
    }
    _put(orch, "block3", "profile_8760.parquet", _parquet(cols))
    _put(
        orch,
        "block4",
        "load_8760.parquet",
        _parquet(
            {
                **days,
                "residential_public_kw": [10.0] * HOURS + rp,
                "productive_kw": [4.0] * (2 * HOURS),
            }
        ),
    )
    _put(
        orch,
        "block7_connect@planner",
        "output.json",
        {
            "status": "computed",
            "kept_share": {"residential_public_load": 0.5, "productive_load": 0.25},
        },
    )
    return {
        "status": "computed",
        "design_year": 4,
        "parameters": {"safety_margin": {"value": 0.1}},
        "first_week": {
            "load": [round((x * 0.5 + 1.0) * 1.1 + 0.1234, 3) for x in rp],
            "network_losses": [0.123] * HOURS,
        },
    }


@pytest.mark.parametrize("cooking", [True, False])
def test_supply_week_uses_actual_classes_and_keeps_every_stored_byte(
    saved: tuple[TestClient, Orchestrator, Registry], cooking: bool
) -> None:
    client, orch, registry = saved
    output = _week_inputs(orch, cooking=cooking)
    step = "block6@planner"
    original = _put(orch, step, "output.json", output)
    registry.upsert_block(RUN, step, "done")
    r = client.get(f"/api/runs/{RUN}/supply/selected", params={"lens": "planner"})
    assert r.status_code == 200
    assert r.content.endswith(original[1:])
    assert orch.runs.get_bytes(layout.run_file(RUN, step, "output.json")) == original
    for address in ("block6", step):
        assert client.get(f"/api/runs/{RUN}/blocks/{address}").content == sv.inject(
            original, sv.served(None)
        )
    result = r.json()
    classes = result["first_week_by_class"]
    assert set(classes) == {"households", "public", "productive", "cooking", "losses"}
    assert all(len(series) == HOURS and min(series) >= 0 for series in classes.values())
    assert classes["households"][-1] > classes["households"][0]
    assert classes["public"][0] == pytest.approx(0.55, abs=0.001)
    assert classes["productive"][0] == pytest.approx(1.1, abs=0.001)
    assert classes["cooking"][0] == pytest.approx(0.55 if cooking else 0.0, abs=0.001)
    if not cooking:
        assert not any(classes["cooking"])
    assert classes["losses"] == output["first_week"]["network_losses"]
    sums = [round(sum(hour), 3) for hour in zip(*classes.values(), strict=True)]
    assert sums == output["first_week"]["load"]


@pytest.mark.parametrize("on", ["run", "pass"])
def test_detailed_week_requires_the_same_tariff_basis(
    saved: tuple[TestClient, Orchestrator, Registry], on: str
) -> None:
    client, orch, registry = saved
    detailed = {**_week_inputs(orch), "design_year": 1}
    _put(
        orch,
        PLANNER,
        "output.json",
        {
            "status": "computed",
            "verdict": {"status": "computed", "on": on, "files": list(VERDICT_FILES.values())},
        },
    )
    original = _put(orch, PLANNER, "verdict_block6.json", detailed)
    registry.upsert_block(RUN, PLANNER, "done")
    assert (
        client.get(f"/api/runs/{RUN}/blocks/{PLANNER}/file/verdict_block6.json").content == original
    )
    r = client.get(f"/api/runs/{RUN}/supply/selected")
    assert r.status_code == 200
    assert r.content.endswith(original[1:])
    classes = r.json()["first_week_by_class"]
    if on == "run":
        assert classes["productive"][0] == pytest.approx(1.1, abs=0.001)
    else:
        assert classes is None


def test_old_run_without_the_hourly_inputs_still_serves_its_week(
    saved: tuple[TestClient, Orchestrator, Registry],
) -> None:
    client, orch, registry = saved
    week = {"load": [1.0] * HOURS}
    _put(orch, "block6", "output.json", {"design_year": 1, "first_week": week})
    registry.upsert_block(RUN, "block6", "done")
    r = client.get(f"/api/runs/{RUN}/supply/selected").json()
    assert r["first_week"] == week and r["first_week_by_class"] is None


def test_expected_ms_is_read_once_per_running_step(
    saved: tuple[TestClient, Orchestrator, Registry], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The page polls every two seconds while the detailed sizing runs for minutes: the
    # estimate is queried once per step, and holds while other runs finish meanwhile.
    from gisele.api.db import DatabaseError

    client, _, registry = saved
    _run(registry, "one", "s_current")
    registry.set_run_status("one", "done")
    registry.upsert_block("one", PLANNER, "done", duration_ms=60_000)
    registry.upsert_block(RUN, PLANNER, "running")
    asked: list[str] = []
    similar = registry.similar_sizing_times
    down = [True]

    def counted(run_id: str, block: str) -> list[int]:
        asked.append(block)
        if down[0]:
            raise DatabaseError("the registry is away")
        return similar(run_id, block)

    monkeypatch.setattr(registry, "similar_sizing_times", counted)

    def expected() -> Any:
        rows = {r["block"]: r for r in client.get(f"/api/runs/{RUN}").json()["blocks"]}
        return rows[PLANNER]["expected_ms"]

    # a failed read is not kept: the next poll asks again
    assert expected() is None
    down[0] = False
    assert expected() == 60_000
    _run(registry, "two", "s_current")
    registry.set_run_status("two", "done")
    registry.upsert_block("two", PLANNER, "done", duration_ms=120_000)
    assert expected() == 60_000 and expected() == 60_000
    assert asked == [PLANNER, PLANNER]
