"""B14: the root URL and every page's path answer 200 with the web app,
so a deploy that ships without it, or a page link, never lands on a 404. The smoke test
checks the same on the hosted app after every deploy."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gisele.api import app as appmod

PAGES = (
    "home",
    "site",
    "context",
    "community",
    "demand",
    "productive",
    "resource",
    "supply",
    "network",
    "costs",
    "business",
)
INDEX = (
    '<!doctype html><html><body><div id="root"></div>'
    '<script src="/assets/app.js"></script></body></html>'
)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(INDEX)
    (static / "assets" / "app.js").write_text("console.log('app')")
    monkeypatch.setattr(appmod, "STATIC", static)
    return TestClient(appmod.create_app(profile="test"))


def test_the_root_and_pages_0_to_10_answer_with_the_app(client: TestClient) -> None:
    for path in ["/", *(f"/{p}" for p in PAGES), "/demand/r_20260926020708_00000002"]:
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert '<div id="root">' in resp.text, path
        assert resp.headers["cache-control"] == "no-cache", path


def test_assets_are_files_and_the_api_is_not_the_app(client: TestClient) -> None:
    assert client.get("/assets/app.js").text == "console.log('app')"
    resp = client.get("/api/no-such-endpoint")
    assert resp.status_code == 404 and resp.json() == {"detail": "Not Found"}
    # a path that climbs out of the static folder is the app, never a file outside it
    resp = client.get("/..%2F..%2Fetc%2Fpasswd")
    assert resp.status_code == 200 and '<div id="root">' in resp.text
