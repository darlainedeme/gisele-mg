"""A finished run's reads carry an ETag, a 304 and the cache lifetime, with
the route's body untouched; everything else passes through."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from gisele.api import http_cache as hc
from gisele.api.app import create_app

DONE, RUNNING = "r_20261119101209_00000001", "r_20261120000000_00000000"
BIG = {"rows": [{"i": i, "label": f"row {i}"} for i in range(400)]}  # over GZip's 2 KB


def _app(asked: list[str]) -> Starlette:
    def block(request: Request) -> Response:
        return Response(
            json.dumps(BIG).encode(),
            media_type="application/json",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    def small(request: Request) -> Response:
        return JSONResponse({"ok": True})

    def own_tag(request: Request) -> Response:
        return Response(b"{}", media_type="application/json", headers={"ETag": '"mine"'})

    def no_store(request: Request) -> Response:
        return Response(b"{}", media_type="application/json", headers={"Cache-Control": "no-store"})

    def computing(request: Request) -> Response:
        return JSONResponse({"status": "computing"}, status_code=202)

    def chunks(request: Request) -> Response:
        async def gen() -> AsyncIterator[bytes]:
            for i in range(3):
                yield f"part {i};".encode()

        return StreamingResponse(gen(), media_type="text/plain")

    routes = [
        Route("/api/runs/{run}/blocks/{block}", block),
        Route("/api/runs/{run}/layers/{block}/{name}", chunks),
        Route("/api/runs/{run}", small),
        Route("/api/runs/{run}/risks", small),
        Route("/api/runs/{run}/fieldplan/uploads", small),
        Route("/api/runs/{run}/map-layers", own_tag),
        Route("/api/runs/{run}/history", no_store),
        Route("/api/runs/{run}/land-change", computing),
    ]
    app = Starlette(routes=routes)

    def is_done(run_id: str) -> bool:
        asked.append(run_id)
        return run_id == DONE

    app.add_middleware(hc.FinishedRunCache, is_done=is_done)
    app.add_middleware(GZipMiddleware, minimum_size=2048)
    return app


def test_a_done_runs_output_gets_a_tag_a_lifetime_and_the_same_bytes() -> None:
    asked: list[str] = []
    client = TestClient(_app(asked))
    plain = client.get(f"/api/runs/{DONE}/blocks/block1", headers={"Accept-Encoding": "identity"})
    zipped = client.get(f"/api/runs/{DONE}/blocks/block1", headers={"Accept-Encoding": "gzip"})
    assert plain.status_code == zipped.status_code == 200
    assert plain.content == json.dumps(BIG).encode()  # the route's bytes, untouched
    assert zipped.headers["content-encoding"] == "gzip"
    assert zipped.content == plain.content  # httpx decodes: the same answer either way
    assert plain.headers["etag"] == zipped.headers["etag"] == hc.etag_of(plain.content).decode()
    assert plain.headers["etag"].startswith('W/"')
    assert "accept-encoding" in zipped.headers["vary"].lower()
    assert plain.headers["cache-control"] == hc.FINISHED_RUN_CACHE
    # the registry is asked once per run and process: a done run stays done
    assert asked == [DONE]


def test_the_tag_sent_back_gets_304_and_no_body() -> None:
    client = TestClient(_app([]))
    url = f"/api/runs/{DONE}/blocks/block1"
    tag = client.get(url).headers["etag"]
    again = client.get(url, headers={"If-None-Match": tag, "Accept-Encoding": "gzip"})
    assert again.status_code == 304 and again.content == b""
    assert again.headers["etag"] == tag and again.headers["cache-control"] == hc.FINISHED_RUN_CACHE
    assert "content-length" not in again.headers or again.headers["content-length"] == "0"
    # a strong form of the same tag, a list and * match; another tag does not
    bare = tag.removeprefix("W/")
    assert client.get(url, headers={"If-None-Match": bare}).status_code == 304
    assert client.get(url, headers={"If-None-Match": f'"x", {tag}'}).status_code == 304
    assert client.get(url, headers={"If-None-Match": "*"}).status_code == 304
    other = client.get(url, headers={"If-None-Match": '"x"'})
    assert other.status_code == 200 and other.content == json.dumps(BIG).encode()


def test_a_run_still_computing_keeps_its_headers() -> None:
    client = TestClient(_app([]))
    r = client.get(f"/api/runs/{RUNNING}/blocks/block1")
    assert r.status_code == 200 and "etag" not in r.headers
    assert r.headers["cache-control"] == "private, max-age=3600"


def test_a_streamed_answer_is_hashed_whole() -> None:
    client = TestClient(_app([]))
    r = client.get(f"/api/runs/{DONE}/layers/block2/buildings")
    assert r.content == b"part 0;part 1;part 2;"
    assert r.headers["etag"] == hc.etag_of(r.content).decode()


def test_answers_that_can_change_or_say_otherwise_pass_through() -> None:
    client = TestClient(_app([]))
    for path in ("", "/risks", "/fieldplan/uploads"):  # renamed, closed, uploaded after the run
        r = client.get(f"/api/runs/{DONE}{path}")
        assert r.status_code == 200 and "etag" not in r.headers, path
    own = client.get(f"/api/runs/{DONE}/map-layers")
    assert own.headers["etag"] == '"mine"' and "cache-control" not in own.headers
    kept = client.get(f"/api/runs/{DONE}/history")
    assert kept.headers["cache-control"] == "no-store" and "etag" not in kept.headers
    busy = client.get(f"/api/runs/{DONE}/land-change")
    assert busy.status_code == 202 and "etag" not in busy.headers
    post = client.post(f"/api/runs/{DONE}/blocks/block1")
    assert post.status_code == 405 and "etag" not in post.headers


def test_which_paths_are_validated() -> None:
    yes = [
        "blocks/block6@planner",
        "blocks/block6@planner/index",
        "blocks/b/file/verdict_block9.json",
        "blocks/block9@investor/table/annual",
        "layers/block2/buildings",
        "download/block3",
        "assumptions",
        "history",
        "model3d",
        "model3d/terrain.png",
        "ranks",
        "fieldplan",
        "site-context",
        "served-areas",
        "dre",
        "minigrids",
        "grid-planned",
        "land-change",
        "seen",
        "bankability",  # Read only, its what-ifs are their own URLs
    ]
    no = [
        "",
        "risks",
        "report",
        "report.html",
        "report.pdf",
        "fieldplan/uploads",
        "fieldplan/compare",
        "map-layers",
        "tiles/x.pmtiles",
        "ledger",
        "sensitivities/hh_size",  # reads other runs, so it changes while this run stays done
    ]
    for p in yes:
        assert hc.cacheable_run(f"/api/runs/{DONE}/{p}") == DONE, p
    for p in no:
        assert hc.cacheable_run(f"/api/runs/{DONE}/{p}".rstrip("/")) is None, p
    assert hc.cacheable_run("/api/sites/s_1/features") is None


def test_hashed_build_files_are_immutable() -> None:
    assert hc.asset_headers("assets/index-CHqJQ7OL.js") == {"Cache-Control": hc.IMMUTABLE_ASSET}
    assert hc.asset_headers("index.html") == {} and hc.asset_headers("favicon.ico") == {}


def test_the_app_puts_it_inside_gzip() -> None:
    """Starlette builds the last added middleware outermost: GZip must wrap this one, so the
    tag is the uncompressed bytes' and the same for every encoding."""
    app = create_app(profile="test")
    order: list[object] = [m.cls for m in app.user_middleware]
    assert order.index(GZipMiddleware) < order.index(hc.FinishedRunCache)


def test_a_revisit_after_a_deploy_gets_the_changed_answer() -> None:
    """The tag is the hash of the bytes the code renders, so new code's different bytes have a
    different tag: the browser's old tag no longer matches and the new answer comes back in full.
    The lifetime keeps the browser's copy fresh for 300 s at most, so it asks within 5 minutes."""
    rendered = {"body": b'{"layers":["elevation"]}'}

    def layer(request: Request) -> Response:
        return Response(rendered["body"], media_type="application/json")

    app = Starlette(routes=[Route("/api/runs/{run}/layers/{block}/{name}", layer)])
    app.add_middleware(hc.FinishedRunCache, is_done=lambda r: True)
    client = TestClient(app)
    url = f"/api/runs/{DONE}/layers/block1/grid"
    before = client.get(url)
    assert before.headers["cache-control"].startswith("private, max-age=300,")
    old = before.headers["etag"]
    assert client.get(url, headers={"If-None-Match": old}).status_code == 304
    rendered["body"] = b'{"layers":["elevation","feedstock"]}'  # the deploy adds a layer
    after = client.get(url, headers={"If-None-Match": old})
    assert after.status_code == 200 and after.content == rendered["body"]
    assert after.headers["etag"] != old


def test_an_answer_over_the_cap_passes_through_whole(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(hc, "MAX_BODY", 1000)
    client = TestClient(_app([]))
    r = client.get(f"/api/runs/{DONE}/blocks/block1", headers={"Accept-Encoding": "identity"})
    assert r.status_code == 200 and r.content == json.dumps(BIG).encode()
    assert "etag" not in r.headers and r.headers["cache-control"] == "private, max-age=3600"


def test_a_304_carries_vary() -> None:
    client = TestClient(_app([]))
    url = f"/api/runs/{DONE}/blocks/block1"
    tag = client.get(url, headers={"Accept-Encoding": "gzip"}).headers["etag"]
    again = client.get(url, headers={"If-None-Match": tag, "Accept-Encoding": "gzip"})
    assert again.status_code == 304 and again.headers["vary"] == "Accept-Encoding"


def test_a_computing_run_is_asked_about_once_per_interval(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    asked: list[str] = []
    client = TestClient(_app(asked))
    for _ in range(3):
        r = client.get(f"/api/runs/{RUNNING}/blocks/block1")
        assert r.status_code == 200 and "etag" not in r.headers
    assert asked == [RUNNING]
    monkeypatch.setattr(hc, "NOT_DONE_S", 0.0)
    client.get(f"/api/runs/{RUNNING}/blocks/block2")  # the remembered no is still fresh
    monkeypatch.setattr(time, "monotonic", lambda: 1e12)
    client.get(f"/api/runs/{RUNNING}/blocks/block2")
    assert asked == [RUNNING, RUNNING]
