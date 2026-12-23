"""The satellite basemap through the app: MapTiler's plain satellite tiles behind
/api/basemap/satellite, the key from the environment only and never in an answer, the key's
User-Agent on every upstream request, tiles cached server-side, and MapTiler's attribution in the
TileJSON the map reads."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from gisele.api import basemap
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic

KEY = "fake-tile-key-for-tests"  # never a real key
ATTR = '<a href="https://www.maptiler.com/copyright/">&copy; MapTiler</a>'


def _jpeg(width: int, height: int) -> bytes:
    """A minimal JPEG header with a start-of-frame marker (enough for its size)."""
    sof = (
        b"\xff\xc0\x00\x11\x08"
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    )
    return b"\xff\xd8" + b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof


class Upstream:
    """MapTiler as a mock transport, counting requests and recording their headers."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, content=b"nope")
        if request.url.path.endswith("tiles.json"):
            body = (
                '{"tilejson": "2.2.0", "minzoom": 0, "maxzoom": 20, "attribution": '
                f'"{ATTR.replace(chr(34), chr(92) + chr(34))}", "tiles": ['
                f'"https://api.maptiler.com/tiles/satellite-v2/{{z}}/{{x}}/{{y}}.jpg?key={KEY}"]}}'
            )
            return httpx.Response(
                200, content=body.encode(), headers={"content-type": "application/json"}
            )
        return httpx.Response(200, content=_jpeg(512, 512), headers={"content-type": "image/jpeg"})


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> Upstream:
    up = Upstream()
    client = httpx.Client(
        transport=httpx.MockTransport(up), headers={"User-Agent": basemap.USER_AGENT}
    )
    monkeypatch.setattr(basemap, "_client", client)
    monkeypatch.setattr(basemap, "_meta", {})
    return up


@pytest.fixture
def app_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("sat_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("sat_home"))
    return TestClient(app)


def test_without_a_key_the_toggle_says_so(
    app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(basemap.KEY_ENV, raising=False)
    cfg = app_client.get("/api/config").json()
    assert cfg["satellite"]["available"] is False
    assert "not configured" in cfg["satellite"]["reason"]
    assert app_client.get("/api/basemap/satellite/tile.json").status_code == 503
    assert app_client.get("/api/basemap/satellite/1/0/0.jpg").status_code == 503


def test_tiles_come_through_the_app_with_the_key_hidden(
    app_client: TestClient, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(basemap.KEY_ENV, KEY)
    cfg = app_client.get("/api/config").json()
    assert cfg["satellite"] == {
        "available": True,
        "reason": "MapTiler satellite, through this domain",
        "tilejson": "/api/basemap/satellite/tile.json",
    }
    tj = app_client.get(cfg["satellite"]["tilejson"])
    assert tj.status_code == 200 and KEY not in tj.text and "maptiler.com/tiles" not in tj.text
    doc = tj.json()
    assert doc["tiles"] == ["http://testserver/api/basemap/satellite/{z}/{x}/{y}.jpg"]
    assert doc["attribution"] == ATTR and doc["tileSize"] == 512
    tile = app_client.get("/api/basemap/satellite/12/2436/2340.jpg")
    assert tile.status_code == 200 and tile.headers["content-type"] == "image/jpeg"
    assert "max-age=86400" in tile.headers["cache-control"] and KEY.encode() not in tile.content
    # every upstream request: the key's User-Agent, the key as a query parameter, the
    # plain satellite tileset (not the hybrid map)
    assert upstream.requests
    for r in upstream.requests:
        assert r.headers["user-agent"] == "gisele-l-tileproxy"
        assert r.url.params["key"] == KEY
        assert r.url.path.startswith("/tiles/satellite-v2/")
    # cached server-side: memory, then the run store
    n = len(upstream.requests)
    assert app_client.get("/api/basemap/satellite/12/2436/2340.jpg").status_code == 200
    assert len(upstream.requests) == n
    assert app_client.get("/api/basemap/satellite/25/0/0.jpg").status_code == 404  # no such z


def test_an_upstream_failure_names_no_url_and_no_key(
    app_client: TestClient, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(basemap.KEY_ENV, KEY)
    upstream.status = 403
    r = app_client.get("/api/basemap/satellite/5/10/11.jpg")
    assert r.status_code == 502
    assert KEY not in r.text and "api.maptiler.com" not in r.text and "403" in r.text


def test_the_store_copy_serves_a_fresh_process(
    tmp_path: Any, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.data.storage import LocalStore

    monkeypatch.setenv(basemap.KEY_ENV, KEY)
    store = LocalStore(tmp_path)
    body, media = basemap.tile(3, 1, 2, None, store)
    assert media == "image/jpeg" and basemap.jpeg_size(body) == (512, 512)
    n = len(upstream.requests)
    again, _ = basemap.tile(3, 1, 2, None, store)  # no memory: the store's copy
    assert again == body and len(upstream.requests) == n


def test_a_failed_connection_reports_its_type_only(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    monkeypatch.setattr(basemap, "_client", httpx.Client(transport=httpx.MockTransport(refuse)))
    monkeypatch.setenv(basemap.KEY_ENV, KEY)
    with pytest.raises(basemap.Upstream) as err:
        basemap.tile(1, 0, 0, None, None)
    assert KEY not in str(err.value) and "ConnectError" in err.value.why
