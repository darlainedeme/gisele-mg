from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.storage import NotFound


def test_layer_index_lists_saved_vectors_by_lens_and_release_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    monkeypatch.setattr(registry, "get_run", lambda _: {"params": {}})
    indexes = {
        "block2": {"layers": ["roads", "buildings"], "step_version": "block2/test"},
        "block7": {"layers": ["legacy"]},
        "block7@planner": {"layers": ["backbone", "drops"]},
        "block7@investor": {"layers": ["power_house"]},
    }
    blocks = [{"block": name, "status": "done"} for name in indexes] + [
        {"block": "block4", "status": "cached"},
        {"block": "block7_chosen@planner", "status": "running"},
    ]
    monkeypatch.setattr(registry, "get_blocks", lambda _: blocks)

    def read(run_id: str, *path: str) -> bytes:
        assert run_id == "run-test" and path[1:] == ("index.json",)
        if path[0] == "block4":
            raise NotFound("missing index")
        return json.dumps(indexes[path[0]]).encode()

    monkeypatch.setattr(orch, "read", read)
    monkeypatch.setenv("GISELE_VIEW", "granular")
    url = "/api/runs/run-test/layers"
    planner = client.get(url).json()
    assert planner["unread_indexes"] == ["block4"]
    assert {r["id"] for r in planner["layers"]} == {
        "block2/roads",
        "block2/buildings",
        "block7@planner/backbone",
        "block7@planner/drops",
    }
    assert planner["layers"][0]["source"]["step_version"] == "block2/test"
    assert planner["layers"][0]["unit"] == "WGS84 degrees"
    monkeypatch.setenv("GISELE_VIEW", "release")
    investor = client.get(url, params={"lens": "investor"}).json()
    assert {r["id"] for r in investor["layers"]} == {"block2/roads", "block7@investor/power_house"}
