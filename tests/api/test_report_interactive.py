"""The report's HTML for the screen: the printed page with a script and a screen stylesheet laid
over it. The PDF prints from the page itself, so it is unchanged; the HTML view and download carry
the overlay. The overlay calls nothing and loads nothing, so the file opens from an email
attachment."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import report as rp
from gisele.api import report_interactive as ri
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.pdf import needs_pdf
from tests.fixtures.runs import wait_finished

# a printed page in the report's own markup: two sections, the key-figure box with its
# tags, and Annex A in two groups with every tag
PAGE = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>t</title></head>"
    "<body data-run='r_x'>"
    "<section id='summary' class='section pb'><h2>1. Executive summary</h2>"
    "<table class='keybox'>"
    "<tr data-tag='P'><th>Connections (year 5)</th><td class='n'>694</td></tr>"
    "<tr data-tag='D'><th>PV array</th><td class='n'>129 kWp</td></tr>"
    "</table></section>"
    "<section id='community' class='section pb'><h2>3. Community and demand</h2>"
    "<p>Body text.</p>"
    "<figure class='fig' data-csv='month,kWh\nJan,1200\nFeb,1150.5\n'><svg></svg>"
    "<figcaption><b>Figure 2.</b> Energy served by month.</figcaption></figure>"
    "<figure class='fig'><svg></svg><figcaption><b>Figure 3.</b> A map.</figcaption></figure>"
    "</section>"
    "<section class='annex landscape'><h2>Annex A. Assumptions register</h2>"
    "<table class='annex tiny'><caption><b>Table 1.</b> Assumptions: Costs.</caption>"
    "<thead><tr><th>assumption</th><th>value</th><th>tag</th><th>source or basis</th></tr></thead>"
    "<tbody>"
    "<tr><td>PV price</td><td>900 USD/kWp</td><td>D</td><td>a placeholder</td></tr>"
    "<tr><td>Diesel price</td><td>1.82 USD/l</td><td>P</td><td>country table</td></tr>"
    "</tbody></table>"
    "<table class='annex tiny'><caption><b>Table 2.</b> Assumptions: Community.</caption>"
    "<thead><tr><th>assumption</th><th>value</th><th>tag</th><th>source or basis</th></tr></thead>"
    "<tbody>"
    "<tr><td>Buildings</td><td>1,928</td><td>M</td><td>Overture</td></tr>"
    "<tr><td>Household size</td><td>4.4</td><td>R</td><td>census 2017</td></tr>"
    "<tr><td>Tariff offer</td><td>0.1039 USD/kWh</td><td>U</td><td>the user</td></tr>"
    "</tbody></table></section>"
    "<section class='annex'><h2>Annex B. Sources and dataset versions</h2><p>Sources.</p>"
    "</section>"
    "</body></html>"
)


def test_the_overlay_is_laid_over_the_page_once_and_leaves_its_markup() -> None:
    out = ri.interactive(PAGE)
    assert out.count(ri.MARK) == 1 and ri.interactive(out) == out
    # the page's own markup is all still there, in order: only the style and the script
    # are added
    stripped = re.sub(r"<style media='screen,print'>.*?</style>", "", out, flags=re.S)
    stripped = stripped.replace(f"{ri.MARK}<script>{ri.SCRIPT}</script>", "")
    assert stripped == PAGE
    assert out.index("<style") < out.index("</head>") < out.index(ri.MARK) < out.index("</body>")


def test_the_overlay_loads_nothing() -> None:
    for text in (ri.STYLE, ri.SCRIPT):
        assert not re.search(r"https?:|//cdn|@import|url\(|fetch\(|XMLHttpRequest", text)
    assert "<figure" not in ri.SCRIPT and "</script" not in ri.SCRIPT


def test_the_key_figure_box_carries_each_rows_tag() -> None:
    from tests.api.test_report import outputs, run_data

    _, page = rp.build(run_data(outputs()))
    box = re.search(r"<table class='keybox'>(.*?)</table>", page, flags=re.S)
    assert box is not None
    tags = re.findall(r"<tr data-tag='(\w)'>", box.group(1))
    assert tags and set(tags) <= {"P", "D"} and len(tags) == box.group(1).count("<tr")
    # a body table keeps its rows' tags when given them (Demand at a glance is one)
    t = rp.Doc().table(["quantity", "value"], [("a", 1), ("b", 2)], "c.", "s", tags=["M", "D"])
    assert re.findall(r"<tr data-tag='(\w)'>", t) == ["M", "D"]
    assert "data-tag" not in rp.Doc().table(["quantity", "value"], [("a", 1)], "c.", "s")


@pytest.mark.parametrize(
    ("source", "tag"),
    [
        ("block 9 (D)", "D"),
        ("block 10's screen (D: trigger rules)", "D"),
        ("block 11 (D: thresholds; the swing from block 9's tornado)", "D"),
        ("block 4 (P: found; D: type loads)", None),
        ("block 3, stored household record (D); aggregate cells only", "D"),
        ("affordability loop (D); lines ESMAP, GOGLA and Dalberg 2026 (R)", None),
        ("product service tests", None),
        ("blocks 2 and 3", None),
    ],
)
def test_a_tables_source_gives_its_rows_one_tag_only_when_it_names_one(
    source: str, tag: str | None
) -> None:
    assert rp.source_tag(source) == tag
    t = rp.Doc().table(["quantity", "value"], [("a", 1), ("b", 2)], "c.", source)
    assert re.findall(r"<tr data-tag='(\w)'>", t) == ([tag, tag] if tag else [])


def test_every_body_table_carries_each_rows_tag() -> None:
    """The desk-based switch marks every number in the body, not only the key figures and Demand at
    a glance. The annex keeps its tag as a column."""
    from tests.api.test_report import outputs, run_data

    _, page = rp.build(run_data(outputs()))
    tables = re.findall(r"<table class='([^']*)'>(.*?)</table>", page, flags=re.S)
    # the cover's run details (meta) hold no values; the annex keeps its tags as a column
    body = [(cls, t) for cls, t in tables if not cls.startswith(("annex", "meta"))]
    assert len(body) >= 5
    for cls, t in body:
        if cls == "scenario-table":
            # Each scenario keeps its native evidence; one row can contain mixed tags.
            cells = re.findall(r"<td([^>]*)>(.*?)</td>", t, flags=re.S)
            assert cells
            for attrs, text in cells:
                assert (
                    "Not supplied" in text
                    or "tag not supplied" in text
                    or re.search(r"data-tag='[MPDUR]'", attrs)
                )
            continue
        rows = re.findall(r"<tr( data-tag='[MPDUR]')?>", t.split("<tbody>", 1)[-1])
        caption = re.search(r"<caption>(.*?)</caption>", t, flags=re.S)
        assert rows and all(rows), (cls, caption.group(1)[:80] if caption else t[:80])


def test_every_body_table_in_the_code_is_given_its_rows_tags() -> None:
    """The same for the tables a given run may not draw: every body table either passes
    its rows' tags or names one tag in its source."""
    import ast

    tree = ast.parse(Path(rp.__file__).read_text())
    missing = []
    for n in ast.walk(tree):
        if not (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "table"
            and getattr(n.func.value, "id", "") == "doc"
        ):
            continue
        kws = {k.arg: k.value for k in n.keywords}
        cls = kws.get("cls")
        if "tags" in kws or (isinstance(cls, ast.Constant) and str(cls.value).startswith("annex")):
            continue
        src = n.args[3] if len(n.args) > 3 else kws.get("source")
        if isinstance(src, ast.Constant):
            text = str(src.value)
        elif isinstance(src, ast.JoinedStr):
            text = "".join(str(v.value) for v in src.values if isinstance(v, ast.Constant))
        else:
            text = ""
        if not rp.source_tag(text):
            missing.append((n.lineno, text[:60]))
    assert not missing, missing


@needs_pdf
def test_print_gets_the_page_without_its_rows_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tags are for the screen's switch: the PDF prints the page as it did before them."""
    import weasyprint

    got: list[str] = []

    class Printer:
        def __init__(self, string: str) -> None:
            got.append(string)

        def write_pdf(self) -> bytes:
            return b"%PDF"

    monkeypatch.setattr(weasyprint, "HTML", Printer)
    assert rp.render_pdf(PAGE) == b"%PDF"
    assert got == [
        re.sub(
            r" data-csv='[^']*'", "", PAGE.replace(" data-tag='P'", "").replace(" data-tag='D'", "")
        )
    ]
    assert "data-tag" not in got[0] and "data-csv" not in got[0]


def test_each_chart_carries_the_numbers_it_draws() -> None:
    """Item g: `figs.plot` gives a chart and its table from the same arguments, and the
    figure carries the table as CSV; a map carries none."""
    import csv
    import html
    import io

    from gisele.api import report_figs as figs

    months = [100.0 + i for i in range(12)]
    body, table = figs.plot(figs.monthly_bars, months, "kWh")
    assert body.startswith("<svg") and table is not None
    assert table[0] == ["month", "kWh"] and table[1][0] == ["Jan", 100.0]
    doc = rp.Doc()
    fig = doc.figure((body, table), "Energy by month.", "block 4")
    m = re.search(r"data-csv='([^']*)'", fig)
    assert m is not None
    rows = list(csv.reader(io.StringIO(html.unescape(m.group(1)))))
    assert rows[0] == ["month", "kWh"] and rows[1] == ["Jan", "100"] and len(rows) == 13
    assert "data-csv" not in rp.Doc().figure("<svg></svg>", "A map.", "Overture")
    assert (
        rp.to_csv((["a", "b"], [[-0.0, float("nan")], [3, 1 / 3]])) == "a,b\n0,\n3,0.3333333333\n"
    )
    # every chart the report draws has its table
    assert set(figs.TABLES) == {
        figs.subsidy_curve,
        figs.year_series,
        figs.stacked_day,
        figs.monthly_bars,
        figs.dispatch_day,
        figs.hbars,
        figs.stacked_bar,
        figs.cashflow,
        figs.grid_vs_offgrid,
    }
    years = [2026, 2027]
    _, cf = figs.plot(figs.cashflow, years, {"revenue": [5.0, 6.0]}, [5.0, 11.0])
    assert cf == (
        ["project year", "revenue, USD real", "cumulative project, USD real"],
        [[2026, 5.0, 5.0], [2027, 6.0, 11.0]],
    )
    day = {
        k: [float(h) for h in range(24)]
        for k in ("load", "pv_used", "battery_net", "genset", "soc")
    }
    _, dd = figs.plot(figs.dispatch_day, day)
    assert dd is not None and len(dd[1]) == 24 and dd[0][0] == "hour"


def test_the_test_report_carries_csv_on_its_charts_only() -> None:
    from tests.api.test_report import outputs, run_data

    _, page = rp.build(run_data(outputs()))
    figures = re.findall(
        r"<figure class='[^']*'( data-csv)?.*?<figcaption><b>Figure \d+\.</b> ([^<]*)", page, re.S
    )
    maps = ("The study polygon, its buildings", "The polygon in its district")
    assert len(figures) == 6
    for csv_attr, caption in figures:
        assert bool(csv_attr) != caption.startswith(maps), caption


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("irep_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("irep_home"))
    return TestClient(app)


@needs_pdf
def test_the_html_carries_the_overlay_and_the_pdf_prints_the_page(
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
    model = client.get(f"/api/runs/{run_id}/report").json()
    for url in (f"/api/runs/{run_id}/report.html", f"/api/runs/{run_id}/report.html?download=true"):
        page = client.get(url).text
        assert page.count(ri.MARK) == 1
        # the download holds both lenses, a figure the lenses draw alike once
        n, want = page.count("<figure"), model["meta"]["figures"]
        assert n == want if "download" not in url else n >= want
    printed: list[str] = []
    real = rp.render_pdf

    def spy(page: str) -> Any:
        printed.append(page)
        return real(page)

    monkeypatch.setattr(rp, "render_pdf", spy)
    pdf = client.get(f"/api/runs/{run_id}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert printed and ri.MARK not in printed[0] and "<nav" not in printed[0]
    assert "data-tag" in printed[0]  # stripped inside render_pdf, as the test above shows
