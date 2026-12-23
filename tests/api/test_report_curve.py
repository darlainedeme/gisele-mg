"""The tariff slider under the affordability curve: the figure carries the points the loop's search
stored, each as the report words it with its tag, and the screen steps through them with nothing
drawn between; print and the zip's copy never see them. On MicroGridsPy's re-cost, which sizes the
verdict's point alone, the slider reads the preview's search and says so."""

from __future__ import annotations

import html
import json
import re
from typing import Any

import pytest

from gisele.api import report as rp
from gisele.api import report_interactive as ri
from tests.api import test_report as tr
from tests.fixtures.pdf import needs_pdf

CURVE = re.compile(r" data-curve='([^']*)'")


def curves(page: str) -> list[dict[str, Any]]:
    return [json.loads(html.unescape(m)) for m in CURVE.findall(page)]


def stored(outs: dict[str, Any]) -> list[dict[str, Any]]:
    pts = outs["affordability@planner"]["least_subsidy"]["curve"]
    return sorted(pts, key=lambda c: c["tariff_usd_kwh"])


def test_the_curve_rides_on_its_figure_as_stored() -> None:
    outs = tr.outputs()
    outs["affordability@planner"]["least_subsidy"]["curve"][2]["connections_year5"] = 287.0
    _, page = rp.build(tr.run_data(outs))
    got = curves(page)
    # the figure is in the summary and again in the business model, each with its slider
    assert len(got) == 2 and got[0] == got[1]
    spec = got[0]
    want = stored(outs)
    assert [p["tariff"] for p in spec["points"]] == [rp.tariff3(c["tariff_usd_kwh"]) for c in want]
    # the grant per connection, the headline, and the tariff shortfall beside it
    assert [p["grant"] for p in spec["points"]] == [
        rp.usd(c["grant_per_connection_usd"]) for c in want
    ]
    assert [p["shortfall"] for p in spec["points"]] == [
        rp.usd(c["subsidy_pv_per_connection_usd"]) for c in want
    ]
    assert [p["share"] for p in spec["points"]] == [
        rp.pct(c["connection_share_p50"], 1) for c in want
    ]
    assert [p["connections"] for p in spec["points"]] == [
        "287" if c.get("connections_year5") else "not stored" for c in want
    ]
    # it starts at the report's point, the affordable tariff, and marks what lies above it
    assert spec["points"][spec["start"]]["tariff"] == "1.900 USD/kWh"
    assert spec["bound"] == "1.900 USD/kWh"
    assert [p["above"] for p in spec["points"]] == [False, False, False, False, True]
    assert spec["tags"] == {
        "tariff": "D",
        "grant": "D",
        "shortfall": "D",
        "share": "P",
        "connections": "P",
    }
    assert spec["lens"] == "planner (public lens)" and "note" not in spec


@needs_pdf
def test_print_and_the_zip_drop_the_curve(monkeypatch: pytest.MonkeyPatch) -> None:
    import weasyprint

    _, page = rp.build(tr.run_data(tr.outputs()))
    assert " data-curve='" in page
    got: list[str] = []

    class Printer:
        def __init__(self, string: str) -> None:
            got.append(string)

        def write_pdf(self) -> bytes:
            return b"%PDF"

    monkeypatch.setattr(weasyprint, "HTML", Printer)
    rp.render_pdf(page)
    assert "data-curve" not in got[0]
    # the printed page is the page it was before the slider: only the attribute is new
    assert rp.TAG_ATTR.sub("", page.replace(rp.report_template.SCRIPT, "")) == got[0]
    zipped = rp.MAP_ATTR.sub("", page)
    assert "data-curve" not in zipped and zipped.count("<figure") == page.count("<figure")


def test_mgpy_recost_reads_the_previews_curve_and_says_so() -> None:
    outs = tr.outputs()
    d = tr.run_data(outs, engine="mgpy")
    # MicroGridsPy's re-cost sizes the verdict's point alone: the report draws no curve
    assert rp.headline(d)["curve"] == []
    _, page = rp.build(tr.run_data(outs, engine="mgpy"))
    got = curves(page)
    assert got and all(
        s["note"] == rp.report_template.reader_words(rp.CURVE_NOTE_MGPY) for s in got
    )
    assert [p["tariff"] for p in got[0]["points"]] == [
        rp.tariff3(c["tariff_usd_kwh"]) for c in stored(outs)
    ]
    # the curve rides on the printed note in place of "Not computed". This run stores no quick
    # plant, so the note claims none and says only why there is no curve
    assert re.search(
        r"<div class='plant-note' data-curve='[^']*'><p>MicroGridsPy sizes the verdict&#x27;s "
        r"point alone",
        page,
    )
    assert "quick plant" not in page
    assert "data-curve" not in rp.TAG_ATTR.sub("", page)


def test_no_stored_curve_no_slider() -> None:
    outs = tr.outputs()
    outs["affordability@planner"]["least_subsidy"]["curve"] = []
    _, page = rp.build(tr.run_data(outs))
    assert " data-curve='" not in page
    assert rp.curve_spec(tr.run_data(outs)) is None


def test_the_slider_fetches_nothing_and_hides_in_print() -> None:
    assert "irepCurve" in ri.SCRIPT
    assert not re.search(r"https?:|//cdn|@import|url\(|fetch\(|XMLHttpRequest", ri.SCRIPT)
    assert re.search(r"@media print \{ \.irep-curve \{ display: none !important; \} \}", ri.STYLE)
