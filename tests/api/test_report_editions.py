"""The report's structure on v8: each edition in v8's page order, the decision page first with both
decisions on their own bases, the choices that set this answer in the register's place, each with
its value and source status, and the parked items said once, plainly."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from gisele.api import report as rp
from gisele.api import report_annexes as ra
from gisele.api import report_v8 as v8
from tests.api import test_report as tr


def run(lens: str = "planner", **outs: Any) -> rp.RunData:
    o = tr.outputs()
    if lens == "investor":
        o = {k.replace("@planner", "@investor"): v for k, v in o.items()}
    o.update(outs)
    d = tr.run_data(o)
    d.lens = lens
    return d


def kits_off() -> dict[str, Any]:
    """Block 9's stored output for an invented village, the kit eligibility rule off."""
    path = Path(__file__).resolve().parents[1] / "fixtures" / "shs_eligibility_off.json"
    out: dict[str, Any] = json.loads(path.read_text())
    return out


def test_the_orders_are_written_from_the_table() -> None:
    assert len(v8.PLANNER) == len(v8.INVESTOR) == 74
    keys = [k for k, *_ in v8.PLANNER]
    assert keys[:3] == ["decision", "guide", "place"]
    inv = [k for k, *_ in v8.INVESTOR]
    # the investor reads the five finance pages straight after the decision and the guide
    assert inv[2:7] == ["finance", "bankability", "funding", "cash", "stress"]
    # both editions hold the same pages; the annexes follow the main pages in both
    assert sorted(keys) == sorted(inv)
    assert [a for *_, a in v8.PLANNER] == sorted([a for *_, a in v8.PLANNER])


def test_each_edition_reads_order_numbered_in_it() -> None:
    for lens in ("planner", "investor"):
        model, page = rp.build(run(lens))
        ids = [s["id"] for s in model["sections"]]
        want = [rp.page_id(k) for k, *_ in v8.order(lens)]
        assert ids == [k for k in want if k in ids]
        heads = [int(h) for h in re.findall(r"<h2>(\d+)\. ", page)]
        assert heads == list(range(1, len(heads) + 1))
        # figures and tables numbered in reading order
        for kind in ("Figure", "Table"):
            nums = [int(n) for n in re.findall(rf"<b>{kind} (\d+)\.</b>", page)]
            assert nums == list(range(1, len(nums) + 1)), (lens, kind)


def test_the_marks_cut_a_body_into_pages() -> None:
    body = ["<p>a</p>", v8.mark("b") + "<p>b</p>", "<p>b2</p>" + v8.mark("c")]
    assert v8.split(body, "a") == {"a": ["<p>a</p>"], "b": ["<p>b</p>", "<p>b2</p>"], "c": []}
    # a mark that names no page of v8 moves nothing, and drops nothing
    kept = v8.split(["<p>a</p>", v8.mark("nowhere") + "<p>x</p>"], "a", v8.KEYS)
    assert kept == {"a": ["<p>a</p>", "<p>x</p>"]}


def test_the_renumbering_changes_the_reports_own_labels_only() -> None:
    parts = [
        "<b>Table 7.</b> x, as AMDA 2024 p. 51, Table 7, and Figure 20 cite it",
        "<b>Figure 3.</b> y <b>Table 2.</b> z",
        "<table><tr><td class=''>Table 7</td><td>shows</td></tr>"
        "<tr><td class=''>Figure 3</td><td>Table 1.7 of a source</td></tr></table>",
    ]
    out = v8.renumber(parts)
    assert out[0] == "<b>Table 1.</b> x, as AMDA 2024 p. 51, Table 7, and Figure 20 cite it"
    assert out[1] == "<b>Figure 1.</b> y <b>Table 2.</b> z"
    assert "<td class=''>Table 1</td>" in out[2] and "<td class=''>Figure 1</td>" in out[2]
    assert "Table 1.7 of a source" in out[2]
    assert v8.numbering(parts) == {("Table", "7"): "1", ("Figure", "3"): "1", ("Table", "2"): "2"}


def test_every_other_byte_is_the_same_after_the_renumbering() -> None:
    for lens in ("planner", "investor"):
        d = run(lens)
        _, parts = rp.build_parts(d)
        # the parts as numbered again: the labels masked, the rest identical
        again = v8.renumber(parts)

        def masked(xs: list[str]) -> list[str]:
            return [v8.LABEL_CELL.sub("L", v8.CAPTION.sub("L", x)) for x in xs]

        assert masked(again) == masked(parts)


def test_every_parked_row_is_a_labelled_slot_on_its_page() -> None:
    _, page = rp.build(run())
    for key, (sid, title, _, need) in v8.PARKED.items():
        slot = page.split(f"data-slot='{sid}'")
        assert len(slot) == 2, sid  # once
        # on its own page, after any map the page draws
        assert f"data-slot='{sid}'" in pages_of(page)[key], (sid, key)
        assert title in slot[1][:400] and "It needs this:" in slot[1][: 400 + len(need)]
    slots = re.findall(r"<div class='missing reserved'[^>]*>(.*?)</div>", page)
    assert len(slots) == len(v8.PARKED) and not any("not supplied" in s.lower() for s in slots)
    # a slot a section already draws is drawn once
    assert page.count("data-slot='P02'") == 1


def test_titles_that_state_one_sites_finding_read_neutral() -> None:
    _, page = rp.build(run())
    assert "Sun: strong resource" not in page and "the season constrains" not in page


def test_parts_without_a_unique_id_are_refused() -> None:
    import pytest

    with pytest.raises(ValueError, match="unique id"):
        rp.merge_lenses(("planner", "investor"), ["<p id='x'>a</p>", "<p id='x'>b</p>"], [])


def needs(status: str) -> dict[str, Any]:
    return {"gap": {"at_affordable": {"status": status, "capital": {"gap_usd": 1000.0}}}}


def test_the_decision_states_finding_only_where_the_run_holds_it() -> None:
    d = run("planner", **{"block9@planner": needs("needs_operating_subsidy")})
    assert rp.decision_title(d) == "Affordable access needs capital and operating support."
    d = run("planner", **{"block9@planner": needs("viable")})
    assert rp.decision_title(d) == "Affordable access and the public support it takes."
    d = run("investor", **{"block9@investor": needs("needs_operating_subsidy")})
    assert rp.decision_title(d) == "A capital grant alone does not make this site investable."
    d = run("investor", **{"block9@investor": needs("viable")})
    assert rp.decision_title(d) == "What would make this site investable."


def test_the_decision_page_opens_on_both_decisions() -> None:
    aff = dict(tr.outputs()["affordability@planner"])
    aff["at_affordable"] = {
        "tariff_usd_kwh": 0.16,
        "grant_per_connection_usd": 905.0,
        "subsidy_pv_per_connection_usd": 997.0,
        "connections_year5": 311.0,
    }
    _, page = rp.build(run(**{"affordability@planner": aff}))
    first = page.split("<section id='summary' data-page='decision'")[1].split("</section>")[0]
    assert "<h2>1. " in first
    assert "The two decisions, on their own financial bases." in first
    # the grant and the shortfall are two rows, never one renamed
    assert "Grant per connection, present value" in first and "USD 905" in first
    assert "USD 997" in first and "a separate design basis" in first
    # a run that stores neither lens's point draws no table, never an empty one
    _, bare = rp.build(run())
    assert "The two decisions, on their own financial bases." not in bare


ASSUMED = [
    {
        "key": "finance.social_rate_real",
        "name": "Social discount rate",
        "value": 0.06,
        "tag": "default",
        "source_status": "not yet sourced",
    },
    {
        "key": "block9.affordability_rule",
        "name": "Affordability rule",
        "value": "consumption",
        "tag": "default",
        "source_status": "model choice",
    },
    {
        "key": "block4.population_productive",
        "name": "Productive users from population",
        "value": True,
        "tag": "default",
        "source_status": "not yet sourced",
    },
    {
        "key": "block3.everyone_connects_from_year",
        "name": "Serve everyone from year",
        "value": 0,
        "tag": "default",
        "source_status": "model choice",
    },
    {
        "key": "finance.debt_share",
        "name": "Debt share",
        "value": 0.6,
        "tag": "default",
        "source_status": "proxy",
    },
    {
        "key": "block9.dscr_covenant",
        "name": "Minimum debt cover",
        "value": 1.3,
        "tag": "default",
        "source_status": "not yet sourced",
    },
    {
        "key": "offer.connection_fee_usd",
        "name": "Connection fee",
        "value": 5,
        "tag": "user",
        "source_status": "model choice",
    },
    {
        "key": "block7.some_other",
        "name": "Not decisive",
        "value": 1,
        "tag": "default",
        "source_status": "model choice",
    },
]


def test_a_choice_is_listed_once_with_its_status_and_never_a_default_in_its_place() -> None:
    d = run()
    d.assumptions = [
        {"key": "finance.debt_share", "name": "Debt share", "value": 0.5, "tag": "user"},
        {
            "key": "block2.household_rule",
            "name": "Household rule",
            "value": "homesteads",
            "tag": "measured",
        },
        {
            "key": "finance.wacc_real",
            "name": "Real WACC",
            "value": None,
            "default": 0.08,
            "tag": "default",
            "source_status": "model choice",
        },
    ]
    out = ra.choices(rp.Doc(), d)
    # the debt share the user changed: once, among the user's
    assert out.count("Debt share") == 1
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", out)
    cells = [c for c in (re.findall(r"<td[^>]*>(.*?)</td>", r) for r in rows) if c]
    by = {c[1]: c for c in cells}
    assert by["Debt share"][0] == "set by you"
    # a row the audit does not rate reads its tag
    assert by["Household rule"][3] == "measured"
    # no value: no line, never the schema's default
    assert "Real WACC" not in out


def test_the_choices_list_each_line_with_its_value_and_status() -> None:
    d = run()
    d.assumptions = ASSUMED
    out = ra.choices(rp.Doc(), d)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", out)
    cells = [c for c in (re.findall(r"<td[^>]*>(.*?)</td>", r) for r in rows) if c]
    # what the user changed first, then the model's choices, the switches and the debt terms
    assert cells[0][0] == "set by you" and "Connection fee" in cells[0][1]
    assert "Not decisive" not in " ".join(c[1] for c in cells)
    groups = [c[0] for c in cells]
    assert groups.index("the model&#x27;s choices") < groups.index("the switches")
    assert groups.index("the switches") < groups.index("the investor&#x27;s debt terms")
    by = {c[1]: c for c in cells}
    assert by["Productive users from population"][2] == "on"
    assert by["Serve everyone from year"][2] == "off"
    assert by["Debt share"][3] == "proxy"
    assert by["Minimum debt cover"][2].startswith("1.3x, ")
    assert "methodology document" in out and "<a " not in out


def test_the_register_leaves_and_the_passport_opens_on_the_choices() -> None:
    _, page = rp.build(run())
    assert "Assumptions register" not in page
    passport = page.split("<h2>Annex 9 / Run passport and local choices</h2>")[1]
    assert passport.startswith("<h3>The choices that set this answer</h3>")


def test_the_parked_items_are_said_once_plainly() -> None:
    _, page = rp.build(run())
    limits = page.split("<section id='limits'")[1].split("</section>")[0]
    assert "What comes in a later version of the tool" in limits
    for item in ra.LATER:
        assert item in html.unescape(limits)
    # no "not supplied" in an annex
    assert "not supplied" not in page.split(" class='annex pb'>", 1)[1].lower()


def test_the_webs_contents_are_the_reports_own_pages() -> None:
    """The web's list is written from the server's (`report_pages_web.py`); every main page the
    report draws is in it, in the edition's order."""
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("rpw", root / "scripts" / "report_pages_web.py")
    assert spec and spec.loader
    rpw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rpw)
    assert rpw.OUT.read_text(encoding="utf-8") == rpw.text(), "run scripts/report_pages_web.py"
    web = rpw.pages()
    for lens in ("planner", "investor"):
        model, _ = rp.build(run(lens))
        drawn = [s["id"] for s in model["sections"]]
        listed = [i for i, _ in web[lens]]
        mains = {rp.page_id(k) for k, *_, annex in v8.order(lens) if not annex}
        drawn_mains = [i for i in drawn if i in mains]
        # the report's main pages are the list's, in its order, less those with nothing drawn
        assert drawn_mains == [i for i in listed if i in drawn_mains]
        # no annex A anywhere
        assert "annex_a" not in listed


def pages_of(page: str) -> dict[str, str]:
    """The built page's v8 pages, by v8 key, each with its content."""
    cut = re.split(r"(?=<section [^>]*data-page=')", page)
    out = {}
    for part in cut[1:]:
        m = re.match(r"<section [^>]*data-page='([^']+)'", part)
        assert m
        out[m[1]] = part
    return out


def test_each_sections_pieces_land_on_their_v8_pages() -> None:
    """Today's content, each piece on its v8 page: the population on people, the comparisons on
    place, the sizing's service figures on service, the two plants on plants, and each of
    the map slots on its own page, whatever section draws it."""
    from tests.api.test_report_finance import run_data as finance_run
    from tests.api.test_report_fixed_point import village

    for lens in ("planner", "investor"):
        on = pages_of(rp.build(run(lens))[1])
        assert "id='landcover'" in on["land"]
        assert "id='people'" in on["people"]
        assert "id='public-geography'" in on["facilities"]
        assert "Where this place sits" in on["place"]
        for key, slot in (
            ("wind", "wind-map"),
            ("water", "hydro-map"),
            ("biomass", "biomass-map"),
            ("powerhouse", "powerhouse-map"),
            ("access-annex", "regional-access"),
        ):
            assert f"id='{slot}'" in on[key], (lens, key)
        assert "Supply sizing, design year" in on["service"]
        # the two plants on their own page, never on Finance's first
        d = finance_run(village())
        d.lens = lens
        two = pages_of(rp.build(d)[1])
        assert "data-part='plants'" in two["plants"] and "data-part=" not in two["finance"]
        # nothing left on the page before it: the context's first page keeps its own map
        assert (
            "id='landcover'" not in on["place"] and "Population of the polygon" not in on["place"]
        )


def test_every_map_slot_has_its_v8_page() -> None:
    """Each of the map slots (`report_evidence_maps`) names a v8 page, so a section's maps, drawn
    after its body, never land on the page before them."""
    import inspect

    from gisele.api import report_evidence_maps as em

    src = inspect.getsource(em)
    keys = {k for rows in em.MISSING.values() for k, *_ in rows}
    keys |= {k for rows in em.V8_ROWS.values() for k, *_ in rows}
    keys |= set(re.findall(r'slot\(\s*"([a-z-]+)"', src))
    assert keys and keys <= set(rp.SLOT_PAGES), keys - set(rp.SLOT_PAGES)
    assert set(rp.SLOT_PAGES.values()) <= v8.KEYS


def test_every_id_on_the_page_is_its_own() -> None:
    """No two elements share an id in either edition, so the contents' links reach their
    page (the population map is `people`; v8's people page takes `population`)."""
    for lens in ("planner", "investor"):
        ids = re.findall(r" id='([^']+)'", rp.build(run(lens))[1])
        assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})
    assert rp.page_id("people") == "population"


def test_the_grid_sections_body_is_unmarked_and_its_options_on_alternatives() -> None:
    """The grid section's body carries no page mark; the
    options' costs start v8's alternatives page from the section's own record of where."""
    for lens in ("planner", "investor"):
        d = run(lens, **{f"block9@{lens}": kits_off()[lens]})
        assert not any("v8-page" in part for part in rp.grid_offgrid(rp.Doc(), d).body)
        on = pages_of(rp.build(d)[1])
        assert "Cost per connection of the grid and of the mini-grid" in on["alternatives"]
        assert "Cost per connection" not in on["grid-geography"]


def test_the_annexes_read_a_stored_value_record_as_its_value() -> None:
    """A run stores the solar yield as a value record (the pins do): Annex 4 reads its value,
    never fails on it (a failed annex says so, and the report is not kept)."""
    b5 = run().read("block5") or {}
    yield_ = {"value": 1517.37, "tag": "measured"}
    res = {**(b5.get("resource") or {}), "annual_kwh_per_kwp": yield_}
    html = ra.annex_13(rp.Doc(), run(block5={**b5, "resource": res}))
    assert "Solar yield, kWh a year per kWp</td><td class='n'>1,517" in html


def test_nothing_in_either_edition_or_the_download_reads_not_supplied() -> None:
    """The rule across the whole report: what a study does not store is a labelled slot or one plain
    sentence of why, never "not supplied". Both editions and the download on the test run, and both
    editions on the stored business output of a village with solar home kits compared."""
    pages = [rp.build(run(lens))[1] for lens in ("planner", "investor")]
    pages.append(rp.both_lenses(run("planner"), run("investor")))
    pages += [
        rp.build(run(lens, **{f"block9@{lens}": kits_off()[lens]}))[1]
        for lens in ("planner", "investor")
    ]
    assert len(pages) == 5
    for page in pages:
        assert "not supplied" not in html.unescape(page).lower()


def test_frontend_2s_v8_rows_land_on_their_pages_with_each_parked_slot_once(
    monkeypatch: Any,
) -> None:
    """The four functions on their v8 pages: T27 heads the demand annex, and its reserved rows are
    v8's parked slots, drawn once."""
    from gisele.api import report_appliances as ra
    from gisele.api import report_template as tpl

    # The own reserved line, in either of its forms (marked with its code, or plain)
    marked = "<div class='missing' data-slot='P02'><b>A P02</b> words</div>"
    for name, row, slot in (
        ("appliances", "ROW-C05", marked),
        ("facilities", "ROW-C06", None),
        ("demand_annex", "ROW-T27", tpl.placeholder(*ra.P09)),
        ("appliance_annex", "ROW-T28", None),
    ):
        out = [f"<p>{row}</p>"] + ([slot] if slot else [])
        monkeypatch.setattr(ra, name, lambda doc, d, out=out: list(out))
    page = rp.build(run())[1]
    on = pages_of(page)
    assert "ROW-C05" in on["appliances"] and "ROW-C06" in on["facilities"]
    assert "ROW-T28" in on["appliance-annex"]
    annex = on["demand-annex"]
    assert annex.index("ROW-T27") < annex.index("data-slot='P09'")
    head = annex.split("</h2>", 1)[1]
    assert head.startswith("<p>ROW-T27</p>")
    for sid in ("P02", "P09"):
        assert page.count(f"data-slot='{sid}'") == 1
    # the section's own copies of the two give way to v8's slots, all ten in one form
    assert "A P02" not in page and tpl.placeholder(*ra.P09) not in page
    assert "It needs this:" in on["appliances"] and "It needs this:" in annex


def test_risks_names_annex_7_where_the_screen_and_register_now_sit() -> None:
    """v8 puts the screen and the mitigation lines in Annex 7, the register on its own pages (T38 to
    T40); the risks page says where."""
    d = run()
    d.risks = {
        "rows": [
            {"id": "x", "item": "Flooding", "level": "high", "evidence": "", "field_check": ""}
        ],
        "screen": {"frameworks": {"ifc": {"framework": "IFC", "category": "B"}}},
        "block8_lines": [],
    }
    on = pages_of(rp.build(d)[1])
    assert (
        "The environmental and social screen and the mitigation lines are in Annex 7" in on["risks"]
    )
    assert "The environmental and social screen." in on["risk-annex"] and "IFC" in on["risk-annex"]
    assert "The risk register, by level." in on["risk-register-1"]
    assert "The environmental and social screen." not in on["risks"]


def test_two_drawings_of_one_chart_compare_equal_with_an_embedded_image() -> None:
    """matplotlib names an image embedded in an SVG anew each drawing: the noise filter drops it
    with the path and marker ids, so a kept page equals a fresh build and the download gives a chart
    alike on both lenses once."""
    a = '<image id="image3d468eb2eb"/><use xlink:href="#image3d468eb2eb"/><path id="m0a1b2c3d4e"/>'
    b = '<image id="image93878a6a47"/><use xlink:href="#image93878a6a47"/><path id="m9f8e7d6c5b"/>'
    assert a != b and rp.SVG_NOISE.sub("", a) == rp.SVG_NOISE.sub("", b)
    # a word that only looks like an id is left alone
    assert rp.SVG_NOISE.sub("", "<p>imagery</p>") == "<p>imagery</p>"
