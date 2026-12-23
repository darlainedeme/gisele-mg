"""Block 10 through the API on the synthetic site, which has no hazard mirrors: the register
assembles, the rows with no mirror say "not assessed", a threshold edits in place, the field plan
carries the checks, and the report fills section 10."""

from __future__ import annotations

from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import risks as ar
from gisele.api.app import create_app
from gisele.core.types import Artefact
from gisele.data import risks as dr
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("risk_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("risk_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return {"client": client, "run_id": run_id}


def test_register_screen_and_thresholds(env: dict[str, Any]) -> None:
    c, run_id = env["client"], env["run_id"]
    r = c.get(f"/api/runs/{run_id}/risks")
    assert r.status_code == 200, r.text
    reg = r.json()
    by = {row["id"]: row for row in reg["rows"]}
    assert by["flood"]["level"] == "not_assessed"
    assert by["cyclone"]["level"] == "not_assessed"
    assert by["drought"]["level"] == "not_assessed" and by["seismic"]["level"] == "not_assessed"
    assert by["land_tenure"]["level"] == "field"
    assert by["security"]["level"] == "not_assessed"
    assert by["security"]["value_tag"] is None
    assert not any(ln["line"] == "guard" for ln in reg["block8_lines"])
    assert set(reg["screen"]["frameworks"]) == {"ifc", "wb", "afdb", "national"}
    for f in reg["screen"]["frameworks"].values():
        assert f["category"] != f["top_category"]
    assert set(reg["layers"]) == {"flood", "protected", "heritage", "tree_points"}
    edited = c.get(f"/api/runs/{run_id}/risks?t.tree_share_medium=0.99").json()
    assert edited["parameters"]["tree_share_medium"]["value"] == 0.99
    assert c.get(f"/api/runs/{run_id}/risks?t.tree_share_medium=abc").status_code == 400
    closed = c.get(f"/api/runs/{run_id}/risks?closed=theft").json()
    assert {row["id"]: row for row in closed["rows"]}["theft"]["send_to_field"] is False


def test_field_plan_and_report_read_the_register(env: dict[str, Any]) -> None:
    c, run_id = env["client"], env["run_id"]
    plan = c.get(f"/api/runs/{run_id}/fieldplan").json()
    ids = [it["id"] for it in plan["items"]]
    assert "risk:theft" in ids and "risk:land_tenure" not in ids
    assert "risk:theft" not in [
        it["id"] for it in c.get(f"/api/runs/{run_id}/fieldplan?closed=theft").json()["items"]
    ]
    page = c.get(f"/api/runs/{run_id}/report.html").text

    def on(page_id: str) -> str:
        # one v8 page, to the next page's start (a map slot inside it is no page)
        return page.split(f"<section id='{page_id}'")[1].split("<section id='")[0]

    # v8 puts the screen and the mitigation lines in Annex 7, the register on its own pages (T38 to
    # T40), and Risks says where
    risks = on("risks")
    assert "Not computed in this run" not in risks
    assert "The environmental and social screen and the mitigation lines are in Annex 7" in risks
    annex = on("risk-annex")
    assert "The environmental and social screen." in annex and "IFC" in annex
    assert "The risk register, by level." in on("risk-register-1")


def test_risk_data_changes_leave_study_outputs_exactly_unchanged(
    env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, run_id = env["client"], env["run_id"]
    blocks = ["block3", "block4", "block5"] + [
        f"{b}@{lens}" for b in ("block6", "block8", "block9") for lens in ("planner", "investor")
    ]

    def outputs() -> dict[str, bytes]:
        result = {}
        for block in blocks:
            r = c.get(f"/api/runs/{run_id}/blocks/{block}")
            assert r.status_code == 200, r.text
            result[block] = r.content
        return result

    before = outputs()
    monkeypatch.setattr(
        ar.dr,
        "conflict_events",
        lambda *a: Artefact(
            payload={
                "date": ["2024-08-10", "2024-08-11", "2026-08-11"],
                "latest": "2026-08-11",
                "km": [5.0, 25.0, 50.0],
                "where_prec": [1, 4, 3],
                "deaths": [100, 2, 3],
            },
            provenance=(),
        ),
    )
    monkeypatch.setattr(
        ar.dr,
        "cyclone_points",
        lambda *a: Artefact(
            payload={
                "sid": ["gombe", "spur", "unknown"],
                "season": [2022] * 3,
                "name": ["GOMBE", "SPUR", "UNKNOWN"],
                "wind_kt": [50.0, 90.0, float("nan")],
                "wind_1min_kt": [70.0, 100.0, 80.0],
                "track_type": ["main", "spur", "PROVISIONAL"],
                "basis": dr.BASIS_10MIN,
            },
            provenance=(),
        ),
    )
    # A default-valued edit gives this changed data a fresh register cache key.
    r = c.get(f"/api/runs/{run_id}/risks?t.conflict_window_months=24")
    assert r.status_code == 200, r.text
    by = {row["id"]: row for row in r.json()["rows"]}
    security = by["security"]["measure"]
    assert security["events_25"] == 1 and security["events_50"] == 2
    assert security["deaths_50"] == 5 and security["precision_25"] == {"province": 1}
    cyclone = by["cyclone"]["measure"]
    assert cyclone["hurricane"] == 0 and cyclone["tropical"] == 1
    assert cyclone["incomplete"] == cyclone["provisional"] == 1
    assert outputs() == before
