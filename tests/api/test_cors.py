"""Cross-origin calls from the separately hosted web app: the
browser's preflight for every method a route answers is allowed for a listed origin, so a site edit
can be changed (PATCH) and removed (DELETE) from the browser, and refused for any other origin."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import CORS_METHODS, create_app

ORIGIN = "https://app.example.org"
EDIT = "/api/sites/s_x/features/f_x"


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    mp = pytest.MonkeyPatch()
    mp.setenv("GISELE_CORS_ORIGINS", ORIGIN)
    try:
        return TestClient(create_app(profile="test", home=tmp_path_factory.mktemp("cors")))
    finally:
        mp.undo()


def test_every_method_a_route_answers_is_allowed(client: TestClient) -> None:
    used = {m for r in client.app.routes for m in getattr(r, "methods", set())}  # type: ignore[attr-defined]
    assert used - {"HEAD", "OPTIONS"} <= set(CORS_METHODS)


@pytest.mark.parametrize("method", ["PATCH", "DELETE", "POST", "GET"])
def test_the_preflight_allows_the_edits_methods(client: TestClient, method: str) -> None:
    r = client.options(
        EDIT,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert r.status_code == 200, r.text
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert method in r.headers["access-control-allow-methods"]


def test_another_origin_is_refused(client: TestClient) -> None:
    r = client.options(
        EDIT,
        headers={"Origin": "https://elsewhere.example", "Access-Control-Request-Method": "PATCH"},
    )
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers
