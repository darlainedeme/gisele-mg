from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.storage import NotFound


def test_what_moves_it_compares_only_saved_capital_gap_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(create_app(profile="test", home=tmp_path))
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    monkeypatch.setattr(registry, "get_run", lambda _: {"params": {}})
    tornado = [
        {
            "parameter": "tariff",
            "capital_gap_low_usd": None,
            "capital_gap_high_usd": 50,
            "npv_high_usd": 10_000,
        },
        {"parameter": "connections", "capital_gap_low_usd": 10, "capital_gap_high_usd": 5},
        {"parameter": "CAPEX", "capital_gap_low_usd": 0, "capital_gap_high_usd": 20},
    ]
    artifact = json.dumps({"tornado": tornado}).encode()

    def read(run_id: str, *path: str) -> bytes:
        assert run_id == "run-test"
        if path == ("block9@investor", "output.json"):
            return artifact
        raise NotFound("missing artifact")

    monkeypatch.setattr(orch, "read", read)
    url = "/api/runs/run-test/business/capital-gap-swings"
    body = client.get(url, params={"lens": "investor"}).json()
    assert body["largest"]["parameter"] == "CAPEX" and body["largest"]["swing"] == 20
    assert body["rows"][0]["swing"] is None and body["rows"][1]["swing"] == 5
    assert body["unit"] == "USD/connection" and "year five" in body["basis"]
    # the same denominator as the verdict's grant per connection: no irrigation points
    assert "irrigation points left out" in body["basis"]
    assert "Demand.counted()" in body["denominator_source"]
    assert client.get(url).json()["status"] == "unavailable"
    assert artifact == json.dumps({"tornado": tornado}).encode()
