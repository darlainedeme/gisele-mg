"""A done run's report is built once per deploy and kept: the kept
answer is the route's own, byte for byte with its headers; a new deploy, a rename, another
query, a run not done or a source checkout builds again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from gisele.api import report_cache as rc
from gisele.api.app import create_app
from gisele.data.storage import LocalStore

DONE, RUNNING = "r_20261119101209_00000001", "r_20261120000000_00000000"


def _app(store: LocalStore, built: list[str], names: list[str]) -> Starlette:
    def pdf(request: Request) -> Response:
        built.append(f"pdf {request.url.query}")
        body = (b"%PDF-1.7 " + request.url.query.encode()) * 400  # over GZip's 2 KB
        return Response(
            body,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="r.pdf"',
                "Cache-Control": "no-store",
            },
        )

    def html(request: Request) -> Response:
        built.append("html")
        return Response("<html>" + "é" * 3000 + "</html>", media_type="text/html")

    def model(request: Request) -> Response:
        built.append("model")
        if request.query_params.get("lens") == "nobody":
            return Response(b'{"detail":"no"}', status_code=404, media_type="application/json")
        return Response(b'{"sections":[]}', media_type="application/json")

    app = Starlette(
        routes=[
            Route("/api/runs/{run}/report.pdf", pdf),
            Route("/api/runs/{run}/report.html", html),
            Route("/api/runs/{run}/report", model),
        ]
    )
    app.add_middleware(
        rc.KeptReports, lookup=lambda r: (r == DONE, list(names)), store=lambda: store
    )
    app.add_middleware(GZipMiddleware, minimum_size=2048)
    return app


@pytest.fixture
def made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, list[str], list[str]]:
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    built: list[str] = []
    names = ["Riverbend", "Riverbend (North)", "preview"]
    return TestClient(_app(LocalStore(tmp_path), built, names)), built, names


def test_a_done_runs_report_is_built_once_and_given_back_the_same(made) -> None:  # type: ignore[no-untyped-def]
    client, built, _ = made
    url = f"/api/runs/{DONE}/report.pdf?lens=planner"
    first = client.get(url, headers={"Accept-Encoding": "identity"})
    again = client.get(url, headers={"Accept-Encoding": "identity"})
    zipped = client.get(url, headers={"Accept-Encoding": "gzip"})
    assert built == ["pdf lens=planner"]
    assert first.content == again.content == zipped.content
    for h in ("content-type", "content-disposition", "cache-control"):
        assert first.headers[h] == again.headers[h], h
    assert again.headers["content-length"] == str(len(first.content))
    assert zipped.headers["content-encoding"] == "gzip"
    html = client.get(f"/api/runs/{DONE}/report.html").text
    assert client.get(f"/api/runs/{DONE}/report.html").text == html and built.count("html") == 1


def test_another_query_is_another_report(made) -> None:  # type: ignore[no-untyped-def]
    client, built, _ = made
    client.get(f"/api/runs/{DONE}/report.pdf?lens=planner")
    client.get(f"/api/runs/{DONE}/report.pdf?lens=investor")
    client.get(f"/api/runs/{DONE}/report.pdf?view=&lens=planner")  # a new pair is new
    client.get(f"/api/runs/{DONE}/report.pdf?lens=investor")
    assert built == ["pdf lens=planner", "pdf lens=investor", "pdf view=&lens=planner"]


def test_a_rename_or_a_deploy_builds_again(made, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, built, names = made
    url = f"/api/runs/{DONE}/report"
    client.get(url)
    names[0] = "Riverbend village"
    client.get(url)
    client.get(url)
    monkeypatch.setenv("GISELE_GIT_SHA", "b" * 40)
    client.get(url)
    client.get(url)
    assert built == ["model", "model", "model"]


def test_a_running_run_an_error_and_a_checkout_always_build(made, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, built, _ = made
    for _ in range(2):
        client.get(f"/api/runs/{RUNNING}/report")
        assert client.get(f"/api/runs/{DONE}/report?lens=nobody").status_code == 404
    assert built == ["model"] * 4
    monkeypatch.delenv("GISELE_GIT_SHA")
    client.get(f"/api/runs/{DONE}/report")
    client.get(f"/api/runs/{DONE}/report")
    assert built == ["model"] * 6


def test_a_kept_object_that_does_not_read_is_built_again(made, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """A process that finds a kept object it cannot read builds again. (The process that
    built it holds its own copy in memory, under the same stamp, so a new process reads.)"""
    client, built, names = made
    url = f"/api/runs/{DONE}/report"
    client.get(url)
    (obj,) = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert obj.relative_to(tmp_path).parts[:2] == ("report-cache", DONE)
    obj.write_bytes(b"not a kept report")
    client.get(url)
    assert built == ["model"]  # held in this process's memory
    fresh = TestClient(_app(LocalStore(tmp_path), built, names))  # a new container
    fresh.get(url)
    assert built == ["model", "model"]


def test_a_build_with_a_hole_is_not_kept_and_the_marker_never_leaves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[int] = []

    def html(request: Request) -> Response:
        built.append(1)
        hole = len(built) == 1  # the first build loses a section, the second does not
        headers = {rc.PARTIAL_HEADER.decode(): "1"} if hole else {}
        return Response(f"<html>{len(built)}</html>", media_type="text/html", headers=headers)

    app = Starlette(routes=[Route("/api/runs/{run}/report.html", html)])
    store = LocalStore(tmp_path)
    app.add_middleware(rc.KeptReports, lookup=lambda r: (True, []), store=lambda: store)
    client = TestClient(app)
    url = f"/api/runs/{DONE}/report.html"
    monkeypatch.delenv("GISELE_GIT_SHA", raising=False)
    assert rc.PARTIAL_HEADER.decode() not in client.get(url).headers  # stripped in a checkout
    built.clear()
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    first = client.get(url)
    assert first.text == "<html>1</html>" and rc.PARTIAL_HEADER.decode() not in first.headers
    assert client.get(url).text == "<html>2</html>"  # built again, whole this time, kept
    assert client.get(url).text == "<html>2</html>" and len(built) == 2


def test_equivalent_report_queries_share_one_copy(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    built: list[str] = []

    def pdf(request: Request) -> Response:
        built.append(request.url.query)
        return Response(b"%PDF", media_type="application/pdf")

    app = Starlette(routes=[Route("/api/runs/{run}/report.pdf", pdf)])
    store = LocalStore(tmp_path)
    app.add_middleware(
        rc.KeptReports,
        lookup=lambda r: (True, []),
        store=lambda: store,
        normalize=rc.report_query,
    )
    client = TestClient(app)
    for q in (
        "view=range,regulator",
        "view=regulator,range&lens=planner",
        "view=range,regulator&t=9",
    ):
        client.get(f"/api/runs/{DONE}/report.pdf?{q}")
    client.get(f"/api/runs/{DONE}/report.pdf?view=range&lens=investor")
    assert len(built) == 2


def test_two_first_readers_build_once(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import anyio
    import httpx

    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    built: list[int] = []

    async def slow(request: Request) -> Response:
        built.append(1)
        await anyio.sleep(0.3)
        return Response(b"<html>once</html>", media_type="text/html")

    app = Starlette(routes=[Route("/api/runs/{run}/report.html", slow)])
    store = LocalStore(tmp_path)
    app.add_middleware(rc.KeptReports, lookup=lambda r: (True, []), store=lambda: store)

    async def both() -> list[bytes]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            got: list[bytes] = []

            async def one() -> None:
                got.append((await c.get(f"/api/runs/{DONE}/report.html")).content)

            async with anyio.create_task_group() as tg:
                tg.start_soon(one)
                tg.start_soon(one)
            return got

    assert anyio.run(both) == [b"<html>once</html>"] * 2 and built == [1]


def test_the_app_puts_both_inside_gzip() -> None:
    app = create_app(profile="test")
    order: list[object] = [m.cls for m in app.user_middleware]
    kept = [i for i, c in enumerate(order) if c is rc.KeptReports]
    assert len(kept) == 5 and order.index(GZipMiddleware) < min(kept)
    mids: list[Any] = list(app.user_middleware)
    patterns = {m.kwargs.get("pattern") for m in mids if m.cls is rc.KeptReports}
    assert {rc.ANSWERS, rc.RISKS, rc.BANKABILITY, rc.DEMAND_DAY} <= patterns


def test_the_pages_own_routes_are_kept_under_their_prefix(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The routes that compute when asked, kept the same way, apart from reports."""
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    built: list[str] = []

    def answer(request: Request) -> Response:
        built.append(request.url.path.rsplit("/", 1)[1])
        return Response(b'{"rows":[1,2,3]}', media_type="application/json")

    names = ("ranks", "model3d", "assumptions", "dre", "fieldplan", "report", "minigrids")
    app = Starlette(routes=[Route(f"/api/runs/{{run}}/{n}", answer) for n in names])
    store = LocalStore(tmp_path)
    app.add_middleware(
        rc.KeptReports,
        lookup=lambda r: (True, []),
        store=lambda: store,
        pattern=rc.ANSWERS,
        prefix=rc.ANSWERS_PREFIX,
    )
    client = TestClient(app)
    for _ in range(2):
        for n in names:
            assert client.get(f"/api/runs/{DONE}/{n}").content == b'{"rows":[1,2,3]}'
    # kept once: the five; built every time: a report (not this instance's) and minigrids
    assert sorted(built) == sorted([*names[:5], "report", "report", "minigrids", "minigrids"])
    kept = {p.relative_to(tmp_path).parts[:2] for p in tmp_path.rglob("*") if p.is_file()}
    assert kept == {("answer-cache", DONE)}


def test_a_hole_noted_anywhere_in_the_build_keeps_nothing(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A reader that swallows a failure notes it, and `KeptReports` watches every
    build, so the answer goes out unkept with no header of the route's own; a sync route,
    run in the thread pool, is watched the same way."""
    from fastapi import FastAPI

    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    built: list[int] = []
    app = FastAPI()

    @app.get("/api/runs/{run}/dre")
    def dre(run: str) -> dict[str, int]:
        built.append(1)
        if len(built) == 1:
            rc.note_hole("block2's buildings: StoreError")  # swallowed, as the readers do
        return {"build": len(built)}

    store = LocalStore(tmp_path)
    app.add_middleware(
        rc.KeptReports,
        lookup=lambda r: (True, []),
        store=lambda: store,
        pattern=rc.ANSWERS,
        prefix=rc.ANSWERS_PREFIX,
    )
    client = TestClient(app)
    url = f"/api/runs/{DONE}/dre"
    assert client.get(url).json() == {"build": 1}  # sent, not kept
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    assert client.get(url).json() == {"build": 2}  # whole, kept
    assert client.get(url).json() == {"build": 2} and len(built) == 2


def test_a_watch_inside_another_passes_its_holes_out() -> None:
    with rc.watching() as outer:
        with rc.watching() as inner:
            rc.note_hole("a layer")
        rc.note_hole("the history")
    assert inner == ["a layer"] and outer == ["a layer", "the history"]
    rc.note_hole("nobody watches")  # a no-op outside a build


def test_the_registers_query_and_its_what_ifs() -> None:
    """The register's key: the lens with its default and the closed rows as a set; a
    threshold edited in place is never kept."""
    plain = rc.risks_query("risks", b"")
    assert plain == rc.risks_query("risks", b"lens=planner&closed=")
    assert rc.risks_query("risks", b"closed=b,a,b") == rc.risks_query("risks", b"closed=a,b")
    assert rc.risks_query("risks", b"lens=investor") != plain
    assert rc.risks_query("risks", b"closed=a") != plain
    assert rc.risks_query("risks", b"t.flood_depth_m=0.5") is None
    assert rc.risks_query("risks", b"lens=planner&t.slope_deg=12&closed=a") is None


def test_a_query_never_kept_is_answered_as_always(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    built: list[str] = []
    asked: list[str] = []

    def register(request: Request) -> Response:
        built.append(request.url.query)
        return Response(b'{"rows":[]}', media_type="application/json")

    app = Starlette(routes=[Route("/api/runs/{run}/risks", register)])
    store = LocalStore(tmp_path)

    def lookup(r: str) -> tuple[bool, list[str]]:
        asked.append(r)
        return True, []

    app.add_middleware(
        rc.KeptReports,
        lookup=lookup,
        store=lambda: store,
        pattern=rc.RISKS,
        prefix=rc.ANSWERS_PREFIX,
        normalize=rc.risks_query,
    )
    client = TestClient(app)
    for _ in range(2):
        client.get(f"/api/runs/{DONE}/risks?t.flood_depth_m=0.5")
    assert built == ["t.flood_depth_m=0.5"] * 2 and asked == []  # not even looked up
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    for _ in range(2):
        client.get(f"/api/runs/{DONE}/risks?closed=b,a")
        client.get(f"/api/runs/{DONE}/risks?closed=a,b&lens=planner")
    assert built[2:] == ["closed=b,a"]


def test_the_download_is_read_as_the_route_reads_it() -> None:
    """`download` is read with the route's own parser (pydantic's bool), so `y` and `1` share
    the download's copy, `n` and none share the preview's, and a value the route refuses (422,
    never kept) is keyed as it came."""
    q = rc.report_query
    down, preview = q("report.html", b"download=1"), q("report.html", b"")
    assert down != preview
    for v in (b"y", b"t", b"YES", b"on", b"true"):
        assert q("report.html", b"download=" + v) == down, v
    for v in (b"n", b"0", b"off", b"False"):
        assert q("report.html", b"download=" + v) == preview, v
    assert q("report.html", b"download=1&download=0") == preview  # the last one, as FastAPI
    for bad in (b"download=", b"download=maybe", b"download=%201"):
        assert q("report.html", bad) == bad, bad


class _Counting(LocalStore):
    """A local store that counts its reads, to tell the bucket from the memory."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.reads = 0

    def get_bytes(self, key: str) -> bytes:
        self.reads += 1
        return super().get_bytes(key)


def _answers(store: LocalStore, names: list[str], built: list[int]) -> Starlette:
    def answer(request: Request) -> Response:
        built.append(1)
        return Response(b'{"rows":[1,2,3]}', media_type="application/json")

    app = Starlette(routes=[Route("/api/runs/{run}/ranks", answer)])
    app.add_middleware(
        rc.KeptReports,
        lookup=lambda r: (True, list(names)),
        store=lambda: store,
        pattern=rc.ANSWERS,
        prefix=rc.ANSWERS_PREFIX,
        memory_mb=1,
    )
    return app


def test_a_kept_answer_is_given_from_memory_after_its_first_read(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    store, built, names = _Counting(tmp_path), [], ["Riverbend"]
    one = TestClient(_answers(store, names, built))
    url = f"/api/runs/{DONE}/ranks"
    first = one.get(url).content
    reads_after_build = store.reads  # the miss before the build
    assert one.get(url).content == one.get(url).content == first
    assert store.reads == reads_after_build and built == [1]  # the build was held
    two = TestClient(_answers(store, names, built))  # a new container: an empty memory
    assert two.get(url).content == first and store.reads == reads_after_build + 1
    assert two.get(url).content == first and store.reads == reads_after_build + 1
    assert built == [1]


def test_a_new_stamp_misses_the_memory_and_replaces_its_copy(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A deploy or a rename misses the held copy as it misses the kept one, and the held
    copy is replaced, not added to."""
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    store, built, names = _Counting(tmp_path), [], ["Riverbend"]
    app = _answers(store, names, built)
    client = TestClient(app)
    url = f"/api/runs/{DONE}/ranks"
    client.get(url)
    names[0] = "Riverbend village"
    client.get(url)
    monkeypatch.setenv("GISELE_GIT_SHA", "b" * 40)
    client.get(url)
    client.get(url)
    assert built == [1, 1, 1]
    kept_mw = app.middleware_stack
    while not isinstance(kept_mw, rc.KeptReports):
        kept_mw = kept_mw.app  # type: ignore[attr-defined]
    assert len(kept_mw.memory._d) == 1


def test_a_build_with_a_hole_never_enters_the_memory(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    mw: list[rc.KeptReports] = []

    def holed(request: Request) -> Response:
        rc.note_hole("a layer: StoreError")
        return Response(b"{}", media_type="application/json")

    app = Starlette(routes=[Route("/api/runs/{run}/dre", holed)])
    app.add_middleware(
        rc.KeptReports,
        lookup=lambda r: (True, []),
        store=lambda: LocalStore(tmp_path),
        pattern=rc.ANSWERS,
        prefix=rc.ANSWERS_PREFIX,
    )
    client = TestClient(app)
    client.get(f"/api/runs/{DONE}/dre")
    m = app.middleware_stack
    while not isinstance(m, rc.KeptReports):
        m = m.app  # type: ignore[attr-defined]
    mw.append(m)
    assert mw[0].memory.size == 0 and not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_the_memory_is_bounded_and_drops_the_least_recently_used() -> None:
    mem = rc.Memory(1000)
    h = [(b"content-type", b"application/json")]  # 28 bytes each
    mem.put("a", b"s", h, b"x" * 200)
    mem.put("b", b"s", h, b"x" * 200)
    mem.put("c", b"s", h, b"x" * 200)
    assert mem.get("a", b"s") is not None  # a is now the most recently used
    mem.put("d", b"s", h, b"x" * 200)  # 4 x 228 = 912, still under 1000
    mem.put("e", b"s", h, b"x" * 200)  # over: b, the least recently used, goes
    assert mem.get("b", b"s") is None and mem.get("a", b"s") is not None
    assert mem.size <= 1000
    mem.put("big", b"s", h, b"x" * 300)  # over a quarter of the bound: not held
    assert mem.get("big", b"s") is None
    assert mem.get("a", b"t") is None  # another stamp of a held object misses


def test_bankability_is_kept_as_its_default_only() -> None:
    """The what-ifs are a reader's own terms: any of them set is never kept, and a parameter the
    route does not read is dropped, so every default ask shares one copy."""
    q = rc.bankability_query
    assert q("bankability", b"") == q("bankability", b"t=9") == b""
    for what_if in (
        b"dscr=1.5",
        b"tenor_years=12",
        b"rate_real=0.1",
        b"currency=local",
        b"gearing_cap=0.6",
        b"t=9&dscr=2",
        b"dscr=",  # blank: the route's 422, never the kept default
        b"currency=",
        b"tenor_years=",
    ):
        assert q("bankability", what_if) is None, what_if


def test_demand_day_is_kept_for_the_default_and_the_pages_bundle_only() -> None:
    """Demand's day: no query and one `bundle` the run can hold are kept, each its own copy; any
    other query is the route's own and never kept, so a kept copy never changes what a URL answers
    (an unknown bundle is the route's 422)."""
    q = rc.demand_day_query
    assert q("demand/day", b"") == b""
    for bundle in ("low", "central", "high"):
        assert q("demand/day", f"bundle={bundle}".encode()) == f"bundle={bundle}".encode()
    for other in (
        b"bundle=x",
        b"bundle=",
        b"bundle=central&bundle=high",
        b"bundle=central&t=1",
        b"t=1",
    ):
        assert q("demand/day", other) is None, other
    assert rc.DEMAND_DAY.match("/api/runs/r_1/demand/day")
    assert not rc.DEMAND_DAY.match("/api/runs/r_1/demand/years")
