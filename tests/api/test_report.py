"""Block 12, the report (Report v2): the sections come in order with the executive
summary first, numbers are read from the run's outputs, the body carries no sources or
tags (the annexes do), a block without data says so in a box, and HTML and PDF render
the same page."""

from __future__ import annotations

import math
import re
from copy import deepcopy
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient
from matplotlib.colors import to_hex
from matplotlib.figure import Figure

from gisele.api import report as rp
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.pdf import needs_pdf
from tests.fixtures.runs import wait_finished

# the planner's edition in its order, the pages the test run draws: a section's first page keeps
# its own id; a page with nothing drawn yet is left out; the people page is `population`
ORDER = [
    "summary",
    "context",
    "grid",
    "community",
    "land",
    "population",
    "demand",
    "appliances",
    "facilities",
    "productive",
    "business-cases",
    "supply",
    "wind",
    "water",
    "biomass",
    "powerhouse",
    "service",
    "network",
    "costs",
    "business",
    "bankability",
    "risks",
    "fieldplan",
    "demand-annex",
    "appliance-annex",
    "supply-annex",
    "access-annex",
    "network-annex",
    "network-options",
    "risk-annex",
    "portfolio-annex",
    "annex_c",
    "annex_b",
    "step-versions",
    "limits",
]
ANNEXES = " class='annex pb'>"

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


def outputs() -> dict[str, dict[str, Any]]:
    return {
        "block2": {"summary": {"households": {"value": 211, "tag": "proxy"}}},
        "block8@planner": {
            "headlines": {
                "capex_total": {"value": 290303.4, "tag": "default"},
                "cost_per_connection": {"value": 2286.2},
            },
            "capex_lines": [
                {"group": "generation_storage", "amount_usd": {"value": 1000.0}},
                {"group": "network", "amount_usd": {"value": 2000.0}},
            ],
        },
        "block6@planner": {
            "status": "computed",
            "sizes": {"pv_kwp": {"value": 25.1}},
            "npc": {"total": {"value": 46946.0}},
        },
        "block9@planner": {
            "operating_models": [
                {
                    "model": "private_local",
                    "status": "needs_operating_subsidy",
                    "capital_gap_per_connection_usd": 10.0,
                }
            ]
        },
        "affordability@planner": {
            "least_subsidy": {
                "tariff_usd_kwh": 1.9,
                # the grant per connection, the tariff shortfall beside it
                "grant_per_connection_usd": 905.0,
                "subsidy_pv_per_connection_usd": 997.0,
                "connection_share_p50": 0.41,
                "bound_usd_kwh": 1.9,
                "cost_reflective_usd_kwh": 3.75,
                "at": {"connections_year5": 311.0},
                "unbounded": {
                    "tariff_usd_kwh": 2.3,
                    "grant_per_connection_usd": 890.0,
                    "subsidy_pv_per_connection_usd": 983.0,
                    "at": {"connections_year5": 271.0},
                },
                "curve": [
                    {
                        "tariff_usd_kwh": t,
                        "grant_per_connection_usd": 1400 - 200 * t,
                        "subsidy_pv_per_connection_usd": 1500 - 200 * t,
                        "connection_share_p50": 0.5 - 0.05 * t,
                    }
                    for t in (0.5, 1.0, 1.5, 1.9, 2.3)
                ],
            }
        },
    }


def run_data(outs: dict[str, dict[str, Any]], **kw: Any) -> rp.RunData:
    run = {
        "run_id": "r_x",
        "site_id": "s_x",
        "params": {"seed": 7},
        "code_version": "c",
        "git_sha": "abc1234",
    }
    site = {
        "geom": shapely.geometry.mapping(SITE),
        "site_card": {"name": "Testville", "area_km2": 4.9},
    }
    return rp.RunData(
        run=run,
        site=site,
        read=outs.get,
        file=kw.pop("file", lambda step, name: None),
        layer=kw.pop("layer", lambda step, name: None),
        lens="planner",
        generated="now",
        assumptions=[
            {
                "page_title": "Costs",
                "name": "pv_usd_per_kwp",
                "value": 900,
                "unit": "USD/kWp",
                "tag": "default",
                "source": "default",
                "note": "a placeholder",
            }
        ],
        **kw,
    )


def body_of(page: str) -> str:
    return page.split(ANNEXES)[0]


def test_sections_in_order_and_numbers_come_from_the_outputs() -> None:
    model, page = rp.build(run_data(outputs()))
    assert [s["id"] for s in model["sections"]] == ORDER
    assert re.findall(r"<h2>(\d+)\.", page) == [str(i) for i in range(1, 24)]
    h = model["headline"]
    # the headline figure is the grant per connection, the tariff shortfall beside it
    assert h["tariff"] == 1.9 and h["subsidy"] == 905.0 and h["connections"] == 311.0
    assert h["grant"] == 905.0 and h["shortfall"] == 997.0 and h["before_grant"] is False
    assert h["second_subsidy"] == 890.0 and h["second_shortfall"] == 983.0
    # rounded for reading
    assert "USD 290,303" in page and "USD 2,286" in page and "3.75 USD/kWh" in page
    # npc keeps its number under the label that says what it covers
    assert "USD 46,946" in page
    assert "Net present cost of the generation system" in page
    assert "Net present cost of the supply" not in page
    assert model["meta"]["figures"] >= 2 and model["meta"]["tables"] >= 3


def test_the_body_carries_no_sources_or_tags_and_the_annexes_do() -> None:
    _, page = rp.build(run_data(outputs()))
    body = body_of(page)
    assert "Source:" not in body
    assert "<th>tag</th>" not in body
    assert "class='tag'" not in body
    # the info buttons hold the provenance on screen, and print hides them
    assert "button class='info'" in body
    assert "@media print { button.info { display: none; } }" in page
    annex = page.split(ANNEXES, 1)[1]
    # the register leaves the report: the run passport keeps the choices that set the answer, with
    # the line naming the methodology document
    assert "Assumptions register" not in page
    assert "The choices that set this answer" in annex
    assert "methodology document" in annex
    assert "What each figure and table in the body is drawn from." in annex
    assert "Figure 1" in annex
    # the front matter points readers there
    assert "Annex 9" in page.split("<h2>1. ")[0]


def test_no_raw_codes_and_missing_blocks_say_so() -> None:
    _, page = rp.build(run_data(outputs()))
    text = re.sub(r"<[^>]+>", " ", body_of(page))
    for code in (
        "private_local",
        "needs_operating_subsidy",
        "generation_storage",
        "cost_reflective",
    ):
        assert code not in text, code
    assert "private, local operator" in text and "needs an operating subsidy" in text
    # blocks with no data: a box, never an empty table
    assert "Not computed in this run: the digital twin" in text
    assert "Not computed in this run: the distribution network" in text
    assert "Not computed in this run: the field plan" in text
    assert "<tbody></tbody>" not in page


@pytest.fixture
def cost_figures(monkeypatch: pytest.MonkeyPatch) -> list[Figure]:
    figures: list[Figure] = []
    render = rp.figs.svg

    def capture(fig: Figure) -> str:
        figures.append(fig)
        return render(fig)

    monkeypatch.setattr(rp.figs, "svg", capture)
    return figures


@pytest.mark.parametrize("cost", [0.73, 0.0])
def test_plausibility_labels_and_costs(cost_figures: list[Figure], cost: float) -> None:
    outs = outputs()
    outs["block8@planner"]["headlines"]["levelised_cost_of_service"] = {"value": cost}
    before = deepcopy(outs)
    doc = rp.Doc()
    section = rp.costs(doc, run_data(outs))
    ax = cost_figures[-1].axes[0]
    labels = [tick.get_text() for tick in ax.get_yticklabels()]
    assert labels == [
        "this site",
        "ESMAP best-in-class, 2018",
        "ESMAP best-in-class, 2021",
        "ESMAP best-in-class, 2025",
    ]
    assert [bar.get_width() for bar in ax.patches] == [cost, 0.55, 0.38, 0.30]
    assert [to_hex(bar.get_facecolor()) for bar in ax.patches] == [
        rp.figs.C_DARK,
        *[rp.figs.C_GREY] * 3,
    ]
    assert all(label in section.body[-1] for label in labels)
    assert "not computed" not in section.body[-1]
    assert "p. xxvi (PDF p. 28)" in doc.sources[-1][2]
    assert outs == before


@pytest.mark.parametrize("explicit_null", [False, True])
def test_plausibility_omits_missing_cost(cost_figures: list[Figure], explicit_null: bool) -> None:
    outs = outputs()
    if explicit_null:
        outs["block8@planner"]["headlines"]["levelised_cost_of_service"] = {"value": None}
    before = deepcopy(outs)
    section = rp.costs(rp.Doc(), run_data(outs))
    ax = cost_figures[-1].axes[0]
    assert [tick.get_text() for tick in ax.get_yticklabels()] == [
        "ESMAP best-in-class, 2018",
        "ESMAP best-in-class, 2021",
        "ESMAP best-in-class, 2025",
    ]
    assert [bar.get_width() for bar in ax.patches] == [0.55, 0.38, 0.30]
    assert all(to_hex(bar.get_facecolor()) == rp.figs.C_GREY for bar in ax.patches)
    assert "This site: not computed." in section.body[-1]
    assert outs == before


@needs_pdf
def test_pdf_renders() -> None:
    _, page = rp.build(run_data(outputs()))
    pdf = rp.render_pdf(page)
    assert pdf[:4] == b"%PDF"
    assert len(pdf) > 5000


def test_an_empty_run_still_writes_a_report() -> None:
    model, page = rp.build(run_data({}))
    ids = [s["id"] for s in model["sections"]]
    # every page it draws is in v8's planner order, the decision first
    want = [rp.page_id(k) for k, *_ in rp.report_v8.order("planner")]
    assert ids[0] == "summary" and ids == [k for k in want if k in ids]
    assert "Not computed in this run" in page


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("report_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("report_home"))
    return TestClient(app)


@needs_pdf
def test_report_endpoints_on_a_run(client: TestClient) -> None:
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    model = client.get(f"/api/runs/{run_id}/report").json()
    # a full run draws the test run's pages and more, each in v8's order
    from gisele.api import report_v8

    ids = [s["id"] for s in model["sections"]]
    v8_order = [rp.page_id(k) for k, *_ in report_v8.order("planner")]
    assert ids == [i for i in v8_order if i in ids]
    assert set(ORDER) <= set(ids)
    page = client.get(f"/api/runs/{run_id}/report.html?download=true")
    assert page.status_code == 200
    assert "attachment" in page.headers["content-disposition"]
    # the report opens on v8's decision page, its title the run's own
    assert any(f"1. {t}" in page.text for t in rp.DECISION_TITLE["planner"])
    # the download holds both lenses; the preview is the page the PDF prints: same figures and
    # tables
    assert "<body data-lenses='planner investor' " in page.text
    preview = client.get(f"/api/runs/{run_id}/report.html").text
    assert preview.count("<figure") == model["meta"]["figures"]
    pdf = client.get(f"/api/runs/{run_id}/report.pdf?lens=investor")
    assert pdf.status_code == 200
    assert pdf.content[:4] == b"%PDF"
    assert client.get("/api/runs/r_nope/report").status_code == 404


# ------------------------------------------------------------------ the homesteads


def homestead_buildings() -> list[dict[str, Any]]:
    """The web test's buildings (homesteads.test.tsx): h1 of three with its meter on b1 (a
    home with a business), h2 of two (b4), h3 of one with two households (b6), h4 dropped
    by the census calibration, a shop with block 4's loads, a lone outbuilding, a school
    (i1) and its store, a filling station (i2) that is no customer, h5 a served
    homestead, and a house the household rule gives no household."""

    def b(i: int, **p: Any) -> dict[str, Any]:
        x = LON0 + i * 2e-4
        return {
            "id": f"b{i}",
            "class": "residential",
            "subtype": "house",
            "households": 0,
            "served": False,
            "homestead": "",
            "meter": False,
            "institution": "",
            "institution_role": "",
            "geom": shapely.box(x, LAT0, x + 1e-4, LAT0 + 1e-4),
            **p,
        }

    return [
        b(1, homestead="h1", meter=True, households=1),
        b(2, homestead="h1"),
        b(3, homestead="h1", **{"class": "ancillary", "subtype": "outbuilding"}),
        b(4, homestead="h2", meter=True, households=1),
        b(5, homestead="h2"),
        b(6, homestead="h3", meter=True, households=2),
        b(7, homestead="h4"),
        b(8, homestead="h4"),
        b(9, **{"class": "commercial", "subtype": "shop"}),
        b(10, **{"class": "ancillary", "subtype": "tiny"}),
        b(
            11,
            institution="i1",
            institution_role="member",
            **{"class": "ancillary", "subtype": "institution"},
        ),
        b(12, homestead="h5", meter=True, served=True, households=1),
        b(
            13,
            institution="i1",
            institution_role="seed",
            **{"class": "public", "subtype": "school"},
        ),
        b(
            14,
            institution="i2",
            institution_role="seed",
            **{"class": "commercial", "subtype": "shop"},
        ),
        b(15),
    ]


def homestead_outputs() -> dict[str, dict[str, Any]]:
    """Block 3's central bundle (b1, b4 and b6's households, the school) and block 4's
    loads (two on the shop, one on h1's home), as in the web test."""

    def row(i: str, p: float, households: int = 1, cls: str = "residential") -> dict[str, Any]:
        return {
            "id": i,
            "customer_class": cls,
            "households": households,
            "connection_probability": p,
        }

    return {
        **outputs(),
        "block3": {
            "offer": {"tariff_usd_per_kwh": {"value": 0.1039}},
            "bundles": {
                "central": {
                    "buildings": [
                        row("b1", 0.8),
                        row("b4", 0.3),
                        row("b6", 0.6, 2),
                        row("b13", 1.0, 0, "public/school"),
                    ]
                }
            },
        },
        "block4": {
            "loads": [
                {"building_id": "b9"},
                {"building_id": "b9"},
                {"building_id": "b1"},
                {"building_id": None},
            ]
        },
    }


def test_the_maps_name_each_building_as_the_app_does() -> None:
    """The report's two maps use the Demand and Network maps' classification, building for building
    on the web test's buildings."""
    from gisele.api import report_figs as figs

    blds = homestead_buildings()
    outs = homestead_outputs()
    meter_of = rp.meters_of(blds)
    assert meter_of == {"h1": "b1", "h2": "b4", "h3": "b6", "h5": "b12"}
    cust = rp.customers_of(outs["block3"], outs["block4"])
    kinds = {str(b["id"]): rp.kind_of(b, meter_of, cust) for b in blds}
    assert kinds == {
        "b1": figs.HOUSEHOLD,  # a home with a business stays a household
        "b2": figs.MEMBER,
        "b3": figs.MEMBER,
        "b4": figs.HOUSEHOLD,
        "b5": figs.MEMBER,
        "b6": figs.HOUSEHOLD,
        "b7": figs.DROPPED,
        "b8": figs.DROPPED,
        "b9": figs.PRODUCTIVE,
        "b10": figs.NOT_HOME,
        "b11": figs.INSTITUTION_PART,
        "b12": figs.SERVED,
        "b13": figs.INSTITUTION,
        "b14": figs.NOT_HOME,  # a filling station's seed that is no customer
        "b15": figs.NO_HOUSEHOLD,
    }
    # b1, the shop and the school have a drop, b4's household doesn't take up, b6 is
    # over the cap
    reach = {
        str(b["id"]): rp.reach_kind(b, meter_of, {"b1", "b9", "b13"}, {"b6"}, set(cust.households))
        for b in blds
    }
    assert reach["b1"] == reach["b9"] == reach["b13"] == figs.CONNECTED
    assert reach["b2"] == reach["b3"] == figs.MEMBER_CONNECTED
    assert reach["b4"] == reach["b5"] == figs.NOT_TAKING_UP
    assert reach["b6"] == figs.BEYOND
    assert all(reach[i] is None for i in ("b7", "b10", "b11", "b12", "b14", "b15"))


def test_the_report_and_the_app_use_the_same_words_and_colours() -> None:
    """Each entry's words and colour are the app's (homesteads.tsx, legends.tsx), and no colour
    means two things across the report's two maps."""
    from pathlib import Path

    from gisele.api import report_figs as figs

    pages = Path(__file__).resolve().parents[2] / "packages/web/src/pages"
    web = (pages / "homesteads.tsx").read_text()
    oi = {
        name: tuple(int(v) for v in rgb.split(","))
        for name, rgb in re.findall(
            r"^\s*(\w+): \[(\d+, \d+, \d+)\] as RGB,", (pages / "legends.tsx").read_text(), re.M
        )
    }

    def colour(v: str) -> str:
        rgb = oi[v[3:]] if v.startswith("OI.") else tuple(int(x) for x in v.strip("[]").split(","))
        return "#{:02x}{:02x}{:02x}".format(*rgb[:3])

    app = {
        label: (colour(fill), colour(line) if line else colour(fill))
        for label, fill, line in re.findall(
            r'label:\s*"([^"]+)",\s*fill:\s*(\[[\d, ]+\]|OI\.\w+)(?:,\s*line:\s*(\[[\d, ]+\]))?',
            web,
        )
    }
    styles = {**figs.CUSTOMER_STYLE, **figs.OTHER_STYLE, **figs.REACH_STYLE}
    for label, (face, edge) in styles.items():
        assert app[label] == (face, edge), label
    assert figs.HOUSEHOLD in app
    assert figs.ramp(0) == colour("OI.sand") and figs.ramp(1) == colour("OI.blue")
    # the app's ramp(0.5) and ramp(0.8), rgb(103,145,158) and rgb(41,126,170), the first
    # rounding a half up as Math.round does
    assert figs.ramp(0.5) == "#67919e" and figs.ramp(0.8) == "#297eaa"
    faces = [face for face, _ in styles.values()]
    assert len(set(faces)) == len(faces)
    ramp = {figs.ramp(i / 100) for i in range(101)}
    lines = {figs.INK, figs.DROP_LINE}
    assert not (set(faces) & ramp) and not (set(faces) & lines) and not (ramp & lines)
    # the LV lines in the app's first feeder colour, 20 or more in CIEDE2000 from every other colour
    # of either map: fills, edges, the households' ramp, the lines, the roads, the water and the
    # paper
    feeders = re.findall(r"\[(\d+), (\d+), (\d+)\], //", (pages / "networkColours.ts").read_text())
    first = "#{:02x}{:02x}{:02x}".format(*map(int, feeders[0]))
    assert first == figs.LV_LINE
    edges = {edge for _, edge in styles.values()}
    for other in {*faces, *edges, *ramp, *lines, figs.ROAD, figs.WATER, "#fbfaf7"}:
        assert _delta_e2000(figs.LV_LINE, other) >= 20, other
    # a connected customer's kind in the app's words
    words = {k: (one, more) for k, one, more in re.findall(r'(\w+): \["([^"]+)", "([^"]+)"\]', web)}
    assert words == rp.CUSTOMER_WORDS


def _delta_e2000(a: str, b: str) -> float:
    """CIEDE2000 colour difference of two hex colours."""

    def lab(h: str) -> tuple[float, float, float]:
        rgb = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, bl = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb)
        xyz = (
            (0.4124 * r + 0.3576 * g + 0.1805 * bl) / 0.95047,
            0.2126 * r + 0.7152 * g + 0.0722 * bl,
            (0.0193 * r + 0.1192 * g + 0.9505 * bl) / 1.08883,
        )
        fx, fy, fz = (t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116 for t in xyz)
        return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)

    (l1, a1, b1), (l2, a2, b2) = lab(a), lab(b)
    cb = (math.hypot(a1, b1) + math.hypot(a2, b2)) / 2
    g = 0.5 * (1 - math.sqrt(cb**7 / (cb**7 + 25**7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p, h2p = (math.degrees(math.atan2(y, x)) % 360 for y, x in ((b1, a1p), (b2, a2p)))
    dh = 0.0 if c1p * c2p == 0 else (h2p - h1p + 180) % 360 - 180
    dhp = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh / 2))
    lbp, cbp = (l1 + l2) / 2, (c1p + c2p) / 2
    if c1p * c2p == 0:
        hbp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbp = (h1p + h2p) / 2
    else:
        hbp = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    t = (
        1
        - 0.17 * math.cos(math.radians(hbp - 30))
        + 0.24 * math.cos(math.radians(2 * hbp))
        + 0.32 * math.cos(math.radians(3 * hbp + 6))
        - 0.20 * math.cos(math.radians(4 * hbp - 63))
    )
    rc = 2 * math.sqrt(cbp**7 / (cbp**7 + 25**7))
    sl = 1 + 0.015 * (lbp - 50) ** 2 / math.sqrt(20 + (lbp - 50) ** 2)
    sc, sh = 1 + 0.045 * cbp, 1 + 0.015 * cbp * t
    rt = -math.sin(math.radians(60 * math.exp(-(((hbp - 275) / 25) ** 2)))) * rc
    dl, dc, dhh = (l2 - l1) / sl, (c2p - c1p) / sc, dhp / sh
    return math.sqrt(dl**2 + dc**2 + dhh**2 + rt * dc * dhh)


def test_the_colour_difference_is_ciede2000() -> None:
    """The check's colour difference against the web test's values for the same pairs."""
    assert _delta_e2000("#2a2420", "#0050a8") == pytest.approx(31.5878, abs=1e-3)
    assert _delta_e2000("#4018f8", "#0080c8") == pytest.approx(29.4057, abs=1e-3)


def test_the_buildings_map_counts_each_building_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.api import report_figs as figs

    blds = homestead_buildings()
    seen: dict[str, Any] = {}
    real = figs.buildings_map

    def spy(d: dict[str, Any]) -> str:
        seen.update(d)
        return real(d)

    monkeypatch.setattr(figs, "buildings_map", spy)
    section = rp.community(rp.Doc(), run_data(homestead_outputs(), cache={"buildings": blds}))
    groups = {k: len(v) for k, v in seen["groups"].items() if v}
    assert groups == {
        figs.INSTITUTION: 1,
        figs.PRODUCTIVE: 1,
        figs.MEMBER: 3,
        figs.NOT_HOME: 2,
        figs.DROPPED: 2,
        figs.INSTITUTION_PART: 1,
        figs.SERVED: 1,
        figs.NO_HOUSEHOLD: 1,
    }
    assert [p for _, p in seen["households"]] == [0.8, 0.3, 0.6]
    assert len(seen["households"]) + sum(groups.values()) == len(blds)
    notes = seen["notes"]
    assert notes[figs.HOUSEHOLD] == "3 buildings, 4 households"
    assert notes[figs.NOT_HOME] == "1 ancillary, 1 commercial"
    assert notes[figs.INSTITUTION] == notes[figs.PRODUCTIVE] == "1"
    assert section.lead == (
        "The twin holds 15 buildings and 211 households. 3 of the buildings hold a household "
        "customer, 1 is an institution and 1 is a productive user that holds no household. "
        "The other 10 are no customer of their own."
    )


def test_the_network_map_counts_each_building_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.api import report_figs as figs

    blds = homestead_buildings()

    def point(i: int) -> dict[str, Any]:
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [LON0, LAT0]},
            "properties": {"id": f"b{i}"},
        }

    layers = {
        ("block7@planner", "drops"): [point(1), point(9), point(13)],
        ("block7@planner", "not_connected"): [point(6)],
        ("block7@planner", "backbone"): [
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[LON0, LAT0], [LON0 + 1e-3, LAT0]],
                },
                "properties": {"conductor": "ABC 4x16", "feeder": 0},
            }
        ],
    }
    outs = {
        **homestead_outputs(),
        "block7@planner": {"status": "computed", "lengths": {"cable_total_m": {"value": 111.0}}},
    }
    seen: dict[str, Any] = {}
    real = figs.network_map

    def spy(d: dict[str, Any]) -> str:
        seen.update(d)
        return real(d)

    d = run_data(
        outs,
        layer=lambda step, name: (
            {"type": "FeatureCollection", "features": layers[(step, name)]}
            if (step, name) in layers
            else None
        ),
        cache={"buildings": blds},
    )
    monkeypatch.setattr(figs, "network_map", spy)
    section = rp.network(rp.Doc(), d)
    assert section.body, "the map drew"
    assert seen["counts"] == {
        figs.CONNECTED: 3,
        figs.MEMBER_CONNECTED: 2,
        figs.NOT_TAKING_UP: 2,  # b4 and b5, drawn with its household
        figs.BEYOND: 1,
        figs.DROPPED: 2,
        figs.NOT_HOME: 2,
        figs.INSTITUTION_PART: 1,
        figs.SERVED: 1,
        figs.NO_HOUSEHOLD: 1,
    }
    assert sum(seen["counts"].values()) == len(blds)
    assert {k: len(v) for k, v in seen["buildings"].items()} == seen["counts"]
    notes = seen["notes"]
    # the connected customers by what they are, and the households in each entry: connected, not
    # taking up and beyond add up to the buildings map's 4 households
    assert notes[figs.CONNECTED] == "3 buildings: 1 household, 1 school, 1 shop"
    assert notes[figs.NOT_TAKING_UP] == "2 buildings, 1 household"
    assert notes[figs.BEYOND] == "1 building, 2 households"
    assert notes[figs.NOT_HOME] == "1 ancillary, 1 commercial"
    # the legend names no tariff, the caption does
    assert figs.NOT_TAKING_UP == (
        "a household not connecting, its homestead's other buildings with it"
    )
    assert "labels" not in seen


def test_counts_show_whole_rounded_half_up_as_the_app_does() -> None:
    """Connections are whole numbers wherever they show. Block 3's P50 over an even number of draws
    can end in .5; the report rounds it half up, as the app's fmtCount does, not half to even."""
    from gisele.api.report import count

    assert [count(x) for x in (184.5, 1451.5, 17.5, 167.5, 628.0, 2368.5)] == [
        "185",
        "1,452",
        "18",
        "168",
        "628",
        "2,369",
    ]
    assert count(None) == "n/a"


def _resource_file(step: str, name: str) -> bytes | None:
    import io

    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    if (step, name) != ("block5", "resource_8760.parquet"):
        return None
    sink = io.BytesIO()
    pq.write_table(pa.table({"typical": pa.array(np.full(8760, 0.2, dtype=np.float32))}), sink)
    return sink.getvalue()


def test_the_supply_names_the_solar_year_and_its_tag() -> None:
    """The report says which solar year the run sized on, PVGIS's (M) or NASA POWER's by the Study
    options switch (P); the body names it, the tag rides with the figure's source in Annex B, as
    every other figure's does."""
    sun = {
        "pvgis": {
            "source": "pvgis",
            "label": "PVGIS 5.3, PVGIS-SARAH3",
            "version": "5.3-PVGIS-SARAH3",
            "dataset": "PVGIS-SARAH3",
            "tag": "measured",
        },
        "nasa-power": {
            "source": "nasa-power",
            "label": "NASA POWER, hourly 2023",
            "version": "hourly-2023",
            "dataset": "NASA POWER hourly-2023",
            "tag": "proxy",
        },
    }
    for source, letter in (("pvgis", "M"), ("nasa-power", "P")):
        outs = {**outputs(), "block5": {"resource": {"solar_source": sun[source]}}}
        _, page = rp.build(run_data(outs, file=_resource_file))
        body = body_of(page)
        label = sun[source]["label"]
        said = re.search(rf"<p>The supply is sized on {re.escape(label)}[^<]*</p>", body)
        assert said and f"({letter})" not in said.group(0)
        assert f"{label} ({letter})" in page.split(ANNEXES, 1)[1]
        assert f"title='{label} ({letter})'" in body  # the figure's info button
        if source == "nasa-power":
            assert "PVGIS gave no year for this point" in body


@pytest.mark.parametrize(
    ("osm", "predicted"), [(132.6, 7.1), (132.6, None), (None, 7.1), (None, None)]
)
def test_grid_distances_keep_their_layers_and_missing_state(
    osm: float | None,
    predicted: float | None,
) -> None:
    import copy

    outs = outputs()
    outs["block1"] = {
        "indicators": [
            {"key": f"{key}.{basis}_km", "value": {"value": km, "status": "computed"}}
            for key, km in (("grid.mapped", osm), ("grid.mv_model", predicted))
            for basis in ("centroid", "edge")
        ]
    }
    distances = [
        {"key": key, "km": km} for key, km in (("current", osm), ("gridfinder", predicted))
    ]
    chart = {
        "distance_km": [0, 150],
        "grid_per_connection_usd": [0, 1500],
        "markers": distances,
        "minigrid_per_connection_usd": 200,
    }
    outs["block9@planner"]["grid_comparison"] = {"chart": chart, "distances": distances}
    before = copy.deepcopy(outs)
    d = run_data(
        outs,
        risks={
            "rows": [
                {
                    "id": "grid_arrival",
                    "item": "Grid arrival",
                    "level": "low",
                    "evidence": "Stored risk assessment",
                    "field_check": "Ask the utility",
                }
            ]
        },
    )
    context = rp.context(rp.Doc(), d)
    grid = rp.grid_offgrid(rp.Doc(), d)
    for text in (context.lead, grid.body[0]):
        assert "OpenStreetMap connection point (MV line or substation)" in text
        assert "Predicted MV line (gridfinder, estimate)" in text
        assert text.count("not assessed") == sum(km is None for km in (osm, predicted))
        for km in (osm, predicted):
            if km is not None:
                assert f"{km:.1f} km" in text
        assert "0.0 km" not in text
    # Chart annotations also retain both source labels. Rendering never mutates stored outputs.
    figure = "".join(grid.body)
    for key, km in (("OpenStreetMap", osm), ("Predicted MV line", predicted)):
        if km is not None:
            assert key in figure
    risk_body = "".join(rp.risks(rp.Doc(), d).body)
    assert "OpenStreetMap connection point" in risk_body
    assert "Predicted MV line (gridfinder, estimate)" in risk_body
    assert risk_body.count("not assessed") == sum(km is None for km in (osm, predicted))
    assert outs == before


@pytest.mark.parametrize("status", ["unavailable", "not_yet_computed"])
def test_grid_evidence_does_not_render_stale_noncomputed_values(status: str) -> None:
    outs = {
        "block1": {
            "indicators": [
                {"key": "grid.mapped.edge_km", "value": {"value": 133, "status": status}},
            ]
        }
    }
    text = rp.grid_evidence(run_data(outs))
    assert text.count("not assessed") == 2
    assert "133" not in text


def test_grid_evidence_gives_the_one_grid_distance_from_the_outlines_edge() -> None:
    """A1: the report gives the run's one grid distance, from the outline's nearest edge, the figure
    the grid comparison prices, not the centre's (133.2 km)."""
    outs = {
        "block1": {
            "indicators": [
                {
                    "key": "grid.mapped.centroid_km",
                    "value": {"value": 133.244, "status": "computed"},
                },
                {"key": "grid.mapped.edge_km", "value": {"value": 132.617, "status": "computed"}},
            ]
        }
    }
    text = rp.grid_evidence(run_data(outs))
    assert "132.6" in text and "133.2" not in text
    assert "edge" in text
