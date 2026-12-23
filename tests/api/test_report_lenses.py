"""Both lenses in one HTML file: the download carries the planner's and the investor's report, each
part the two draw alike once and each part they draw differently for both, marked with its lens; the
screen shows one lens at a time. The preview on the Report tab and the PDF stay one lens."""

from __future__ import annotations

import re
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import report as rp
from gisele.api import report_interactive as ri
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.api import test_report as tr
from tests.fixtures import synthetic
from tests.fixtures.pdf import needs_pdf
from tests.fixtures.runs import wait_finished


def lens_run(lens: str) -> rp.RunData:
    """The test report's outputs for a lens: the planner's as they are, the investor's with
    its own costs, so some sections differ and others don't."""
    outs = tr.outputs()
    if lens == "investor":
        outs = {k.replace("@planner", "@investor"): v for k, v in outs.items()}
        outs["block8@investor"]["headlines"]["capex_total"]["value"] = 312000.0
    d = tr.run_data(outs)
    d.lens = lens
    return d


ORDER_ATTR = re.compile(r" data-order-(?:planner|investor)='\d+'")


def test_the_parts_alike_are_given_once_and_the_rest_for_each_lens() -> None:
    """Paired by section id, since each edition reads its own order: a part alike on both once, a
    part that differs in a block for each lens, a part one edition alone has in its block, and every
    part with its place in both editions."""
    planner, investor = lens_run("planner"), lens_run("investor")
    _, a = rp.build_parts(planner)
    _, b = rp.build_parts(investor)
    page = rp.both_lenses(planner, investor)
    assert "<body data-lenses='planner investor' " in page
    # two drawings of a chart differ only by the time and the ids matplotlib writes
    a = [rp.SVG_NOISE.sub("", rp.report_template.reader_document(x)) for x in a]
    b = [rp.SVG_NOISE.sub("", rp.report_template.reader_document(x)) for x in b]
    page = ORDER_ATTR.sub("", rp.SVG_NOISE.sub("", page))
    by_b = {rp.part_id(x): x for x in b}
    pairs = [(pa, by_b.get(rp.part_id(pa))) for pa in a]
    alike = sum(pa == pb for pa, pb in pairs)
    differ = sum(pb is not None and pa != pb for pa, pb in pairs)
    own_a = sum(pb is None for _, pb in pairs)
    own_b = sum(rp.part_id(x) not in {rp.part_id(y) for y in a} for x in b)
    assert alike and differ  # the cover names its lens; an annex reads the same on both
    # v8's two editions hold the same pages, in their own orders
    assert own_a == 0 and own_b == 0
    assert page.count("<div class='irep-lens' data-lens='planner'>") == differ + own_a
    assert page.count("<div class='irep-lens' data-lens='investor'>") == differ + own_b
    # each section once on each lens, and no id twice on the page
    ids = re.findall(r" id='([^']+)'", page)
    assert len(ids) == len(set(ids))
    for pa, pb in pairs:
        if pa == pb:
            assert page.count(pa) == 1
        else:
            assert f"<div class='irep-lens' data-lens='planner'>{pa}</div>" in page
            sid = re.search(r"<section id='([\w-]+)'", pb or "")
            if sid:
                assert f"<section id='{sid[1]}-investor'" in page


def test_each_part_carries_its_place_in_both_editions() -> None:
    """The planner's page is in the planner's order, and every part names its place in the
    investor's too, which the screen reads when the reader switches."""
    planner, investor = lens_run("planner"), lens_run("investor")
    _, a = rp.build_parts(planner)
    _, b = rp.build_parts(investor)
    merged = rp.merge_lenses(("planner", "investor"), a, b)
    ids_b = [rp.part_id(x) for x in b]
    for part in merged:
        sid = (
            rp.part_id(part.split("data-lens=", 1)[-1])
            if part.startswith("<div")
            else rp.part_id(part)
        )
        sid = re.sub(r"-investor$", "", sid)
        m = re.search(r"data-order-planner='(\d+)' data-order-investor='(\d+)'", part)
        assert m, part[:120]
        if sid in ids_b:
            assert int(m[2]) == ids_b.index(sid)
    # the investor reads the finance section before costs, the planner after
    order_b = {rp.part_id(x): i for i, x in enumerate(b)}
    order_a = {rp.part_id(x): i for i, x in enumerate(a)}
    assert order_b["business"] < order_b["costs"] and order_a["costs"] < order_a["business"]
    # v8: the investor reads the finance pages straight after the decision
    assert order_b["business"] == order_b["summary"] + 1
    # the screen puts the parts in the lens's order on a switch
    from gisele.api import report_interactive as ri

    assert "data-order-" in ri.SCRIPT and "insertBefore(p, end)" in ri.SCRIPT


def test_the_first_lens_reads_its_own_page_unchanged() -> None:
    """Take the investor's blocks out, unwrap the planner's and drop the places: the
    planner's own page."""
    planner, investor = lens_run("planner"), lens_run("investor")
    _, a = rp.build_parts(planner)
    _, b = rp.build_parts(investor)
    merged = rp.merge_lenses(("planner", "investor"), a, b)
    kept = []
    for part in merged:
        part = ORDER_ATTR.sub("", part)
        # a part's lens blocks sit in one element that carries its place
        if part.startswith("<div class='irep-part'>") and part.endswith("</div>"):
            part = part[len("<div class='irep-part'>") : -len("</div>")]
        if part.startswith("<div class='irep-lens' data-lens='investor'>"):
            continue
        m = re.fullmatch(
            r"<div class='irep-lens' data-lens='planner'>(.*?)</div>"
            r"(?:<div class='irep-lens' data-lens='investor'>.*</div>)?",
            part,
            flags=re.S,
        )
        kept.append(m[1] if m else part)
    assert rp.SVG_NOISE.sub("", rp.page_of(planner, kept)) == rp.SVG_NOISE.sub(
        "", rp.build(planner)[1]
    )


def test_one_lens_alike_on_both_gives_no_lens_block() -> None:
    assert rp.merge_lenses(("planner", "investor"), ["<p id='a'>a</p>"], ["<p id='a'>a</p>"]) == [
        "<p data-order-planner='0' data-order-investor='0' id='a'>a</p>"
    ]


def _forget(client: TestClient) -> None:
    """Empty every kept instance's memory, as a new container starts with none."""
    from gisele.api import report_cache as rc

    app = client.app.middleware_stack  # type: ignore[attr-defined]
    while app is not None:
        if isinstance(app, rc.KeptReports):
            app.memory.clear()
        app = getattr(app, "app", None)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("lens_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("lens_home"))
    return TestClient(app)


@needs_pdf
def test_the_download_carries_both_lenses_and_the_preview_and_pdf_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    url = f"/api/runs/{run_id}/report.html"
    download = client.get(url, params={"download": "true", "lens": "investor"}).text
    assert "<body data-lenses='investor planner' " in download
    assert "<div class='irep-lens' data-lens='planner'>" in download
    assert download.count(ri.MARK) == 1
    preview = client.get(url, params={"lens": "investor"}).text
    assert "<body data-lenses" not in preview and "<div class='irep-lens'" not in preview
    printed: list[str] = []
    real = rp.render_pdf

    def spy(page: str) -> Any:
        printed.append(page)
        return real(page)

    monkeypatch.setattr(rp, "render_pdf", spy)
    assert client.get(f"/api/runs/{run_id}/report.pdf").status_code == 200
    assert printed and "data-lenses" not in printed[0]


@needs_pdf
def test_a_done_runs_reports_are_kept_and_given_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end: with a deploy's commit set, a done run's PDF is
    printed once and the kept copy given back byte for byte; a kept preview is the page a
    fresh build gives, but for the minute it was generated and matplotlib's own ids."""
    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    monkeypatch.setenv("GISELE_GIT_SHA", "c" * 40)
    printed: list[str] = []
    real = rp.render_pdf

    def spy(page: str) -> Any:
        printed.append(page)
        return real(page)

    monkeypatch.setattr(rp, "render_pdf", spy)
    pdf = f"/api/runs/{run_id}/report.pdf"
    first, again = client.get(pdf), client.get(pdf)
    assert first.status_code == again.status_code == 200 and len(printed) == 1
    assert first.content == again.content
    assert again.headers["content-disposition"] == first.headers["content-disposition"]
    # outputs written again under the same run: one step's stored hash changes, and the next ask
    # prints the PDF again
    registry = client.app.state.services()[2]  # type: ignore[attr-defined]
    registry.db.execute(
        "UPDATE block_runs SET output_sha256 = %s WHERE run_id = %s AND block = %s",
        ("0" * 64, run_id, "block1"),
    )
    assert client.get(pdf).status_code == 200 and len(printed) == 2
    assert client.get(pdf).status_code == 200 and len(printed) == 2
    url = f"/api/runs/{run_id}/report.html"
    kept = client.get(url, params={"lens": "planner"}).text
    assert client.get(url, params={"lens": "planner"}).text == kept
    assert re.search(
        rf"Built on \d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}} UTC from run {run_id}", kept
    )
    monkeypatch.delenv("GISELE_GIT_SHA")
    fresh = client.get(url, params={"lens": "planner"}).text
    minute = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC")
    hatch = re.compile(r"\bh[0-9a-f]{10}\b")  # matplotlib's hatch ids differ build to build

    def same(page: str) -> str:
        return hatch.sub("h", rp.SVG_NOISE.sub("", minute.sub("", page)))

    assert same(kept) == same(fresh)


@needs_pdf
def test_a_report_built_while_a_read_failed_is_not_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.data.storage import StoreError

    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    run_id = r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    monkeypatch.setenv("GISELE_GIT_SHA", "e" * 40)
    printed: list[str] = []
    real_pdf = rp.render_pdf
    monkeypatch.setattr(rp, "render_pdf", lambda page: printed.append(page) or real_pdf(page))
    failed: list[str] = []
    real_read = orch.read

    def flaky(rid: str, step: str, *parts: str) -> bytes:
        if not failed and step == "block2" and parts == ("output.json",):
            failed.append(step)
            raise StoreError("a read that timed out once")
        return bytes(real_read(rid, step, *parts))

    monkeypatch.setattr(orch, "read", flaky)
    pdf = f"/api/runs/{run_id}/report.pdf?lens=investor"
    first = client.get(pdf)
    assert first.status_code == 200 and failed == ["block2"] and len(printed) == 1
    assert "x-report-partial" not in first.headers
    assert client.get(pdf).status_code == 200 and len(printed) == 2
    assert client.get(pdf).status_code == 200 and len(printed) == 2


def test_a_done_runs_own_answers_are_read_from_the_kept_copy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end: with a deploy's commit set, a done run's
    assumptions are kept on the first ask and read from the kept copy after: a copy planted
    under the same stamp is what comes back."""
    import gzip

    from gisele.api import report_cache as rc

    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    monkeypatch.setenv("GISELE_GIT_SHA", "d" * 40)
    url = f"/api/runs/{run_id}/assumptions"
    first = client.get(url, params={"lens": "planner"})
    assert (
        first.status_code == 200
        and client.get(url, params={"lens": "planner"}).content == first.content
    )
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    k = rc.key(run_id, "assumptions", b"lens=planner", rc.ANSWERS_PREFIX)
    raw = store.get_bytes(k)
    st = gzip.decompress(raw).split(b"\n", 1)[0]
    unpacked = rc.unpack(raw, st)
    assert unpacked is not None and unpacked[1] == first.content
    store.put_bytes(k, rc.pack(st, [(b"content-type", b"application/json")], b'{"planted":1}'))
    _forget(client)  # as a new container: the bucket's copy, not this process's
    assert client.get(url, params={"lens": "planner"}).content == b'{"planted":1}'


def test_a_done_runs_answer_built_while_a_read_failed_is_not_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end: the kept answers follow the reports' rule. One store read fails
    while the assumptions are first built, so that answer goes out unkept and the next one
    is kept. A rank answer that finds no country table (none is built for the synthetic
    country) is never kept, so a table built after the run is read."""
    import gzip
    import json

    from gisele.api import report_cache as rc
    from gisele.data.storage import NotFound, StoreError

    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    run_id = r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    monkeypatch.setenv("GISELE_GIT_SHA", "f" * 40)

    def kept_now(name: str, query: bytes) -> bool:
        """A copy kept under this deploy's commit (the module's tests share the run)."""
        try:
            raw = orch.runs.get_bytes(rc.key(run_id, name, query, rc.ANSWERS_PREFIX))
        except NotFound:
            return False
        return bool(json.loads(gzip.decompress(raw).split(b"\n", 1)[0])["sha"] == "f" * 40)

    failed: list[str] = []
    real_read = orch.read

    def flaky(rid: str, step: str, *parts: str) -> bytes:
        if not failed and step == "block2" and parts == ("output.json",):
            failed.append(step)
            raise StoreError("a read that timed out once")
        return bytes(real_read(rid, step, *parts))

    monkeypatch.setattr(orch, "read", flaky)
    url = f"/api/runs/{run_id}/assumptions"
    first = client.get(url, params={"lens": "planner"})
    assert first.status_code == 200 and failed == ["block2"]
    assert not kept_now("assumptions", b"lens=planner")
    second = client.get(url, params={"lens": "planner"})
    assert second.status_code == 200 and kept_now("assumptions", b"lens=planner")
    ranks = client.get(f"/api/runs/{run_id}/ranks")
    assert ranks.status_code == 200 and ranks.json()["status"] == "unavailable"
    client.get(f"/api/runs/{run_id}/ranks")
    assert not kept_now("ranks", b"")


def test_a_field_plan_waiting_for_the_pv_layout_is_not_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gzip
    import json

    from gisele.api import pv_siting
    from gisele.api import report_cache as rc
    from gisele.data.storage import NotFound

    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    run_id = r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    monkeypatch.setenv("GISELE_GIT_SHA", "8" * 40)
    q = {"days": "5", "team": "4", "lens": "planner"}
    k = rc.key(run_id, "fieldplan", b"days=5&lens=planner&team=4", rc.ANSWERS_PREFIX)

    def kept_now() -> bool:
        try:
            raw = orch.runs.get_bytes(k)
        except NotFound:
            return False
        return bool(json.loads(gzip.decompress(raw).split(b"\n", 1)[0])["sha"] == "8" * 40)

    real = pv_siting.page
    monkeypatch.setattr(pv_siting, "page", lambda store, rid, a: {"status": "running"})
    assert client.get(f"/api/runs/{run_id}/fieldplan", params=q).status_code == 200
    assert not kept_now()
    monkeypatch.setattr(pv_siting, "page", real)
    assert client.get(f"/api/runs/{run_id}/fieldplan", params=q).status_code == 200
    assert kept_now()


def test_a_done_runs_register_is_kept_with_the_editions_it_reads(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The risk register, kept like the pages' own answers: a copy planted under the same
    stamp is what comes back; a hazard edition replaced builds it again; a threshold edited
    in place is answered as always and never kept."""
    import gzip

    from gisele.api import report_cache as rc
    from gisele.api import risks as rk

    lon, lat = synthetic.LON0, synthetic.LAT0
    site = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(site)}
    )
    run_id = r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    monkeypatch.setenv("GISELE_GIT_SHA", "9" * 40)
    url = f"/api/runs/{run_id}/risks"
    first = client.get(url, params={"lens": "planner", "closed": "b,a"})
    assert first.status_code == 200 and first.json()["rows"]
    k = rc.key(run_id, "risks", rc.risks_query("risks", b"closed=a,b") or b"", rc.ANSWERS_PREFIX)
    raw = orch.runs.get_bytes(k)
    st = gzip.decompress(raw).split(b"\n", 1)[0]
    assert (unpacked := rc.unpack(raw, st)) is not None and unpacked[1] == first.content
    orch.runs.put_bytes(k, rc.pack(st, [(b"content-type", b"application/json")], b'{"p":1}'))
    _forget(client)  # as a new container: the bucket's copy, not this process's
    assert client.get(url, params={"closed": "a,b"}).content == b'{"p":1}'
    real = rk.editions
    monkeypatch.setattr(rk, "editions", lambda ctx, iso3: [*real(ctx, iso3), ["new", "1"]])
    again = client.get(url, params={"closed": "a,b"})
    assert again.content == first.content  # built again from the run, and kept
    assert rc.unpack(orch.runs.get_bytes(k), st) is None
    edited = f"{url}?t.tree_share_medium=0.99"
    keys_before = set(orch.runs.list(f"{rc.ANSWERS_PREFIX}/{run_id}/"))
    assert client.get(edited).status_code == 200
    assert set(orch.runs.list(f"{rc.ANSWERS_PREFIX}/{run_id}/")) == keys_before
