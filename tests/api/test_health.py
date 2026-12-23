from __future__ import annotations

from fastapi.testclient import TestClient

from gisele.api.app import create_app


def test_health() -> None:
    client = TestClient(create_app(profile="test"))
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["profile"] == "test"
    assert body["code_version"]
