"""A first PDF prints its report's kept preview when that preview was built with exactly the
arguments the PDF would use, and assembles the report as before otherwise: the golden run,
kept as a hosted deploy keeps it."""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Any

import pytest

from gisele.api import release
from gisele.api import report as rp
from gisele.api import report_cache as kept
from gisele.api.report_interactive import interactive, printed
from tests.fixtures.golden import client_on, new_site
from tests.fixtures.golden import run as _run
from tests.fixtures.pdf import needs_pdf


@needs_pdf
def test_a_pdf_prints_the_kept_preview_only_when_it_is_exactly_this_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_GIT_SHA", "a" * 40)
    client = client_on(tmp_path / "data", tmp_path / "home")
    run_id = _run(client, new_site(client), {})

    pages: list[str] = []
    build = rp.build

    def counted(d: Any) -> tuple[dict[str, Any], str]:
        out = build(d)
        pages.append(out[1])
        return out

    monkeypatch.setattr(rp, "build", counted)

    # the preview, assembled once and kept
    html = client.get(f"/api/runs/{run_id}/report.html?lens=planner")
    assert html.status_code == 200 and len(pages) == 1
    assembled = pages[0]
    assert printed(html.text) == assembled and interactive(assembled) == html.text

    # its PDF prints that page: no second assembly
    pdf = client.get(f"/api/runs/{run_id}/report.pdf?lens=planner")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and len(pages) == 1

    # another lens: no kept preview of it, so it assembles
    assert client.get(f"/api/runs/{run_id}/report.pdf?lens=investor").status_code == 200
    assert len(pages) == 2

    # other view rows: another report, so it assembles
    assert client.get(f"/api/runs/{run_id}/report.pdf?lens=planner&view=range").status_code == 200
    assert len(pages) == 3

    # another deploy: the preview was kept under the old commit, so it assembles
    monkeypatch.setenv("GISELE_GIT_SHA", "b" * 40)
    assert client.get(f"/api/runs/{run_id}/report.pdf?lens=planner").status_code == 200
    assert len(pages) == 4

    # the release view on: the PDF is a copy to hand out, never the preview's page
    monkeypatch.setenv("GISELE_GIT_SHA", "c" * 40)
    assert client.get(f"/api/runs/{run_id}/report.html?lens=planner").status_code == 200
    n = len(pages)
    monkeypatch.setattr(release, "protected", lambda: True)
    assert client.get(f"/api/runs/{run_id}/report.pdf?lens=planner").status_code == 200
    assert len(pages) == n + 1
    monkeypatch.setattr(release, "protected", lambda: False)

    # a kept preview whose body is not exactly the preview laid over a page is never printed
    monkeypatch.setenv("GISELE_GIT_SHA", "d" * 40)
    assert client.get(f"/api/runs/{run_id}/report.html?lens=planner").status_code == 200
    store = client.app.state.services()[0].runs  # type: ignore[attr-defined]
    query = kept.report_query("report.html", b"lens=planner")
    k = kept.key(run_id, "report.html", query)
    raw = store.get_bytes(k)
    want = gzip.decompress(raw).partition(b"\n")[0]  # the stamp it was kept under
    assert b"d" * 40 in want
    headers, body = kept.unpack(raw, want)  # type: ignore[misc]
    store.put_bytes(k, kept.pack(want, headers, body.replace(b"</body>", b"<p>x</p></body>", 1)))
    n = len(pages)
    assert client.get(f"/api/runs/{run_id}/report.pdf?lens=planner").status_code == 200
    assert len(pages) == n + 1
