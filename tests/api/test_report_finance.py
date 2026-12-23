"""The report's finance section (`gisele.api.report_finance`): section 8 moved in whole, then
Bankability's A to H from the route's own default answer, so the report's figures are the page's."""

from __future__ import annotations

import re
from typing import Any

import pytest

from gisele.api import bankability as bank
from gisele.api import report as rp
from gisele.api import report_finance as rf
from gisele.api import report_v8
from gisele.core.block9.rate_scenarios import financial_basis
from tests.api.test_bankability import T, _inputs, _stored, reader
from tests.api.test_report import outputs, run_data


def stored_files(meet: bool = True) -> dict[tuple[str, str], bytes]:
    """Both lenses' affordability files as a run stores them, under their stored names, and
    where price and uptake meet the design there (the cost-covering column)."""
    inv = _stored(T, status="fixed_point" if meet else "never_meet")
    if meet:
        inv[bank.COST_COVERING_FILE] = financial_basis(_inputs(0.9))
    files = {("affordability@investor", n): b for n, b in inv.items()}
    files.update({("affordability@planner", n): b for n, b in _stored(T).items()})
    return files


def data_with(files: dict[tuple[str, str], bytes], lens: str = "investor") -> rp.RunData:
    d = run_data(outputs(), file=lambda step, name: files.get((step, name)))
    d.lens = lens
    return d


def route_answer(files: dict[tuple[str, str], bytes]) -> dict[str, Any]:
    """The route's answer on the same stored files: `reader` asks by step and lens, the
    stored names are the lens's branch."""
    by_lens: dict[tuple[str, str], dict[str, bytes]] = {}
    for (stored, name), raw in files.items():
        step, _, lens = stored.partition("@")
        by_lens.setdefault((step, lens), {})[name] = raw
    return bank.answer(reader(by_lens), None, {}, {})


def text(html: str) -> str:
    out = re.sub(r"<svg.*?</svg>", " ", html, flags=re.S)
    return rp.html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out)))


def test_the_section_reads_the_routes_default_answer_exactly() -> None:
    files = stored_files()
    d = data_with(files)
    ans = rf.answer_of(d)
    assert ans == route_answer(files)
    assert ans is not None and ans["status"] == "computed"
    assert ans["columns"]["cost_covering"]["status"] == "computed"
    # read once a build: the second call is the first's answer
    assert rf.answer_of(d) is ans


def test_section_8_is_moved_in_whole_and_bankability_follows() -> None:
    files = stored_files()
    before = rp.business(rp.Doc(), data_with(files))
    after = rf.finance(rp.Doc(), data_with(files))
    assert after.id == "business" and after.title == "8. Finance"
    # every part of section 8, in its order, then Bankability's, on v8's bankability page
    assert after.body[: len(before.body)] == before.body
    # then the other lens's cash flow and operating models (v8 sets both lenses in each
    # edition), then Bankability's, on v8's bankability page
    rest = after.body[len(before.body) :]
    k = next(i for i, p in enumerate(rest) if p.startswith("<h3>Bankability"))
    assert rest[0] == "<h4>The planner&#x27;s view (public lens)</h4>"
    assert rest[k - 1] == report_v8.mark("bankability")
    assert all("The planner&#x27;s view (public lens): " in p for p in rest[1 : k - 1])


def test_every_figure_is_the_answers() -> None:
    files = stored_files()
    d = data_with(files)
    page = text("".join(rf.finance(rp.Doc(), d).body))
    ans = route_answer(files)
    for key in ("affordable", "cost_covering"):
        col = ans["columns"][key]
        a, b, c = col["a_returns"], col["b_support"], col["c_operating"]
        dd, e, f = col["d_debt"], col["e_equity"], col["f_sources_uses"]
        for figure in (
            rf._usd(a["npv_wacc_usd"]),
            *(rf._usd(h["npv_usd"]) for h in a["npv_at_hurdles"]),
            rf._usd(b["at_wacc"]["grant_per_connection_usd"]),
            f"{c['recovery_year5']:,.2f}",
            rf._fmt(c["break_even_arpu_usd_month"], 2),
            rf._usd(dd["debt_usd"]),
            rf._usd(e["debt_usd"]),
            rf._usd(f["cash_gap"]["peak_funding_need_usd"]),
            rf._fmt(f["uses_total_usd"]),
            *(rf._fmt(g["npv_change_usd"]) for g in col["g_stresses"]),
        ):
            assert figure in page, (key, figure)
    check = ans["check"]
    assert f"is {rf._usd(check['rebuilt_grant_per_connection_usd'], 2)}" in page
    assert "they match" in page


def test_both_columns_are_shown_where_price_and_uptake_meet() -> None:
    page = text("".join(rf.bankability(rp.Doc(), data_with(stored_files()))))
    assert "At the affordable tariff, USD 0.210/kWh" in page
    assert "At the cost-covering tariff, USD 0.900/kWh" in page
    assert "G, at the cost-covering tariff" in page


def test_where_they_never_meet_the_page_says_why_in_the_routes_words() -> None:
    page = text("".join(rf.bankability(rp.Doc(), data_with(stored_files(meet=False)))))
    assert "The cost-covering tariff: Price and uptake never meet" in page
    assert "At the cost-covering tariff" not in page


def test_the_planners_edition_gives_the_planners_grant_beside() -> None:
    files = stored_files()
    ans = route_answer(files)
    planner = ans["headline"]["planner_grant_per_connection_usd"]
    page = text("".join(rf.bankability(rp.Doc(), data_with(files, lens="planner"))))
    assert "Read on the investor's lens" in page
    assert f"The planner's grant, the public-economics figure, is {rf._usd(planner)}" in page


def test_a_run_without_the_design_says_so_in_one_plain_sentence() -> None:
    body = rf.bankability(rp.Doc(), data_with({}))
    page = text("".join(body))
    # v8's bankability page's mark, the heading and the one sentence
    assert len(body) == 3 and body[0] == report_v8.mark("bankability")
    assert "This run stored no design at the affordable tariff" in page
    assert "not supplied" not in page.lower()


def test_the_report_builds_the_finance_section_in_section_8s_place() -> None:
    d = data_with(stored_files())
    model, parts = rp.build_parts(d)
    ids = [s["id"] for s in model["sections"]]
    # v8's order: the planner reads the finance page after Costs, the investor straight after the
    # decision
    if d.lens == "investor":
        assert ids.index("business") == ids.index("summary") + 1
    else:
        assert ids.index("business") == ids.index("costs") + 1
    title = next(s for s in model["sections"] if s["id"] == "business")["title"]
    assert title.endswith(". Who pays for continuing service?")
    page = "".join(parts)
    assert page.count("<h3>Bankability: the run as an investor and a lender read it</h3>") == 1


@pytest.mark.parametrize(
    ("irr", "words"),
    [
        (
            {"status": "unique", "real": 0.081, "nominal_usd": 0.106},
            "8.1% real, 10.6% nominal in USD",
        ),
        (
            {"status": "none", "label": "no IRR: no rate brings the value to zero"},
            "no IRR: no rate",
        ),
        (
            {
                "status": "not_unique",
                "label": "IRR not unique (3 sign changes)",
                "roots_real": [0.05, 0.2],
            },
            "IRR not unique (3 sign changes); rates found: 5.0% and 20.0% real",
        ),
    ],
)
def test_an_irr_reads_as_the_page_reads_it(irr: dict[str, Any], words: str) -> None:
    assert rf.irr_line(irr).startswith(words)


def test_a_benchmark_reads_as_the_page_reads_it() -> None:
    assert rf.benchmark_value({"value": 2.0, "unit": "ratio"}) == "2.00x"
    assert (
        rf.benchmark_value({"low": 0.15, "high": 0.25, "unit": "per year, nominal"})
        == "15.0% to 25.0%"
    )
    assert (
        rf.benchmark_value({"value": 400.0, "unit": "USD per connection"})
        == "400 USD per connection"
    )


# ---- the two plants (v8's T12 and C13)


def test_the_four_plants_keep_their_own_tariff_sizing_and_denominator() -> None:
    from tests.api.test_report_fixed_point import village

    outs = village()
    cols = rf.plant_columns(run_data(outs))
    # the private detailed plant has no stored sizes in this run, so it has no column
    assert [c["head"] for c in cols] == [
        "Quick plant, public (the grant's)",
        "Quick plant, private (the grant's)",
        "Detailed plant, public (Supply's)",
    ]
    q = outs["affordability@planner"]["at_affordable"]
    assert (cols[0]["tariff"], cols[0]["connections"]) == (
        q["tariff_usd_kwh"],
        q["connections_year5"],
    )
    assert cols[0]["pv"] == q["supply"]["pv_kwp"]
    fp = outs["affordability@planner"]["fixed_point"]
    assert (cols[2]["tariff"], cols[2]["at"]) == (fp["tariff_usd_kwh"], "the cost-covering tariff")
    assert cols[2]["pv"] == outs["block6@planner"]["sizes"]["pv_kwp"]["value"]
    assert cols[2]["sizing"].startswith("the preview's sizing")


def test_the_plants_table_and_chart_sit_before_bankability() -> None:
    from tests.api.test_report_fixed_point import village

    body = rf.finance(rp.Doc(), run_data(village())).body
    heads = [part for part in body if "<h3>" in part[:40]]
    assert len(heads) == 2
    assert heads[0].startswith(
        "<div data-part='plants'><h3>The two plants: the grant&#x27;s quick plant beside the "
        "detailed plant</h3>"
    )
    assert heads[1] == "<h3>Bankability: the run as an investor and a lender read it</h3>"
    page = text("".join(body))
    assert "Connections in year 5, the denominator" in page
    assert "The plants' sizes side by side" in page


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_each_edition_holds_the_block_exactly_once(lens: str) -> None:
    from tests.api.test_report_fixed_point import village

    d = run_data(village())
    d.lens = lens
    _, parts = rp.build_parts(d)
    page = "".join(parts)
    assert page.count(rf.PLANTS_MARK) == 1 and page.count("data-part=") == 1


def test_a_plant_sized_at_no_stored_point_has_no_column() -> None:
    # the report tests' run stores block 6's sizes but no loop point: no plant to set out
    assert rf.plant_columns(run_data(outputs())) == []
    assert rf.plants(rp.Doc(), run_data(outputs())) == []


def _plant(
    lens: str, kind: str, tariff: float, grant: float, engine: str = "mgpy"
) -> dict[str, Any]:
    head = "Quick plant" if kind == "quick" else "Detailed plant"
    return {"lens": lens, "head": f"{head}, x", "tariff": tariff, "grant": grant, "engine": engine}


def test_on_microgridspy_the_note_says_which_plant_the_grant_is_costed_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d = data_with({})
    d.lens = "investor"
    # MicroGridsPy at the cost-covering tariff: The sentence
    monkeypatch.setattr(
        rf,
        "plant_columns",
        lambda _d: [
            _plant("investor", "quick", 0.1255, 1174.15),
            _plant("investor", "detailed", 1.39394, 9.14),
        ],
    )
    assert rf.grant_plant_note(d).startswith(rf.QUICK_NOTE)
    # price and uptake never meet: MicroGridsPy's least-subsidy point is the affordable tariff,
    # so it was run there, and the note gives both grants
    monkeypatch.setattr(
        rf,
        "plant_columns",
        lambda _d: [
            _plant("investor", "quick", 0.1003, 1588.78),
            _plant("investor", "detailed", 0.1003, 1582.17),
        ],
    )
    note = rf.grant_plant_note(d)
    assert "has not yet been run" not in note
    assert "USD 1,588.78 a connection" in note and "USD 1,582.17 a connection on its plant" in note


def test_a_report_on_microgridspys_sizing_says_which_plant_and_never_not_computed() -> None:
    from tests.api.test_report_fixed_point import village

    data = run_data(village())
    data.engine = "mgpy"
    fig = rp.subsidy_figure(rp.Doc(), data)
    assert "Not computed" not in fig
    assert fig.startswith("<div class='plant-note'")
    assert "The grant is costed on the quick plant sized at the affordable tariff" in text(fig)


# ---- v8's charts (C18)


def test_c18_draws_receipts_against_the_running_costs_and_every_cost() -> None:
    files = stored_files()
    body = rf.bankability(rp.Doc(), data_with(files))
    page = text("".join(body))
    assert "C at the affordable tariff: what a connection pays a month" in page
    op = route_answer(files)["columns"]["affordable"]["c_operating"]
    fig = next(b for b in body if "C at the affordable tariff" in b)
    for key in (
        "arpu_levelised_usd_month",
        "running_only_arpu_usd_month",
        "break_even_arpu_usd_month",
    ):
        assert str(op[key]) in rp.html.unescape(fig), (
            key
        )  # the figure's numbers, as the CSV carries them


def test_c21_draws_each_stress_at_the_affordable_tariff_before_g() -> None:
    files = stored_files()
    body = rf.bankability(rp.Doc(), data_with(files))
    i = next(k for k, b in enumerate(body) if "G at the affordable tariff: each stress" in b)
    j = next(k for k, b in enumerate(body) if "G, at the affordable tariff: what breaks it" in b)
    assert i < j
    stresses = route_answer(files)["columns"]["affordable"]["g_stresses"]
    fig = rp.html.unescape(body[i])
    assert all(
        str(g["npv_change_usd"]) in fig for g in stresses if g.get("npv_change_usd") is not None
    )


# ----


def test_a_failure_in_a_to_h_keeps_section_8_and_leaves_a_hole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import report_cache as kept

    files = stored_files()
    alone = rp.Doc()
    before = rp.business(alone, data_with(files))
    rf.other_lens_cash(alone, data_with(files))

    def boom(doc: rp.Doc, _d: Any) -> list[str]:
        # a table drawn before the failure: its label must not be skipped in the page
        doc.table(["x"], [["1"]], "a table A to H drew before failing", "test (D)")
        raise AttributeError("a figure the answer does not hold")

    monkeypatch.setattr(rf, "bankability", boom)
    doc = rp.Doc()
    with kept.watching() as holes:
        after = rf.finance(doc, data_with(files))
    assert after.id == "business" and after.title == "8. Finance"
    assert after.body[: len(before.body)] == before.body
    assert rf.NOT_COMPUTED in text("".join(after.body))
    assert holes == ["bankability: AttributeError"]
    assert (doc.figs, doc.tabs, doc.sources) == (alone.figs, alone.tabs, alone.sources)


def test_a_caught_failure_says_so_plainly_and_leaves_a_hole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import report_cache as kept

    def refuse(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise ValueError("no such rate")

    monkeypatch.setattr(bank, "answer", refuse)
    with kept.watching() as holes:
        body = rf.bankability(rp.Doc(), data_with(stored_files()))
    assert text("".join(body)).strip().endswith(rf.NOT_COMPUTED)
    assert "Bankability page only" not in text("".join(body))
    assert holes == ["bankability: ValueError"]


def test_a_country_run_reads_the_routes_answer_with_its_rules() -> None:
    from gisele.data.adapters import COUNTRY_TABLE

    files = stored_files()
    d = data_with(files)
    d.site = {**d.site, "iso3": "MOZ"}
    by_lens: dict[tuple[str, str], dict[str, bytes]] = {}
    for (stored, name), raw in files.items():
        step, _, lens = stored.partition("@")
        by_lens.setdefault((step, lens), {})[name] = raw
    row, _ = COUNTRY_TABLE.row(None, "MOZ")
    ans = rf.answer_of(d)
    assert ans == bank.answer(reader(by_lens), "MOZ", row or {}, {})
    assert ans is not None and ans["country"]["rules"]
    page = text("".join(rf.bankability(rp.Doc(), d)))
    assert all(r["topic"] in page for r in ans["country"]["rules"])


def test_a_year_with_no_figure_keeps_its_place_in_c_by_year() -> None:
    _, (_, rows) = rf.years_chart(
        [
            (
                "recovery, x",
                [1, 2, 3],
                [1.0, rf._gap(None), 2.0],
                "#000",
                "-",
            )
        ]
    )
    assert rows == [["recovery, x", 1, 1.0], ["recovery, x", 2, None], ["recovery, x", 3, 2.0]]


def test_the_cost_covering_column_not_stored_reads_in_the_reports_words() -> None:
    meet = _stored(T, status="fixed_point")
    files = {("affordability@investor", n): b for n, b in meet.items()}
    page = text("".join(rf.bankability(rp.Doc(), data_with(files))))
    assert "a new run of the study stores it" in page
    assert "fill this column" not in page


def test_a_failure_in_the_plants_keeps_section_8_and_a_to_h(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import report_cache as kept

    def boom(_d: Any) -> list[dict[str, Any]]:
        raise IndexError("a plant the run does not hold")

    monkeypatch.setattr(rf, "plant_columns", boom)
    with kept.watching() as holes:
        body = rf.finance(rp.Doc(), data_with(stored_files())).body
    page = text("".join(body))
    assert rf.PLANTS_NOT_SET_OUT in page
    assert "Bankability: the run as an investor and a lender read it" in page
    assert holes == ["plants: IndexError"]


# ---- v8's other-lens copies (T03, T06, C08, C17, C20, T20, T30, T31)


def test_the_other_lens_is_the_same_run_read_on_that_lenss_engine() -> None:
    files = stored_files()
    d = data_with(files, lens="investor")
    o = rf.other_lens_data(d)
    assert o is not None and o.lens == "planner"
    # the same stored files, and a step the copy reads is named in the edition's Annex C
    (step, name), raw = next((k, v) for k, v in files.items() if k[0].endswith("@planner"))
    d.steps_read.discard(step)
    assert o.stored_file is not None and o.stored_file(step, name) == raw
    assert step in d.steps_read
    assert (o.run, o.site, o.engine) == (d.run, d.site, d.engine)
    # drawn once: the copy's own sections never draw the edition's lens back
    assert rf.other_lens_data(o) is None
    back = rf.other_lens_data(data_with(stored_files(), lens="planner"))
    assert back is not None and back.lens == "investor"


def test_a_copy_takes_this_documents_next_numbers_and_names_its_lens() -> None:
    doc = rp.Doc()
    doc.figure("<svg></svg>", "the edition's own chart.", "block 9 (D)")
    doc.table(["x"], [["1"]], "the edition's own table.", "block 9 (D)")

    def draw(scratch: rp.Doc, _o: Any) -> list[str]:
        return [
            rp.para("a paragraph the copy leaves out"),
            scratch.table(["y"], [["2"]], "Operating models compared.", "block 9 (D)"),
            scratch.figure("<svg></svg>", "Cash flow over the project life, real USD.", "b9 (D)"),
            scratch.figure("<svg></svg>", "a chart the copy leaves out.", "block 9 (D)"),
        ]

    body = rf._other_lens(
        doc,
        data_with(stored_files()),
        draw,
        ("Operating models compared.", "Cash flow over the project life"),
    )
    words = "The planner&#x27;s view (public lens)"
    assert body[0] == f"<h4>{words}</h4>" and len(body) == 3
    assert f"<b>Table 2.</b> {words}: Operating models compared." in body[1]
    assert f"<b>Figure 2.</b> {words}: Cash flow over the project life" in body[2]
    assert (doc.figs, doc.tabs) == (2, 2)
    assert doc.sources[2:] == [
        ("Table 2", "The planner's view (public lens): Operating models compared.", "block 9 (D)"),
        (
            "Figure 2",
            "The planner's view (public lens): Cash flow over the project life, real USD.",
            "b9 (D)",
        ),
    ]


def test_a_failure_in_the_other_lens_leaves_its_copies_out_and_a_hole() -> None:
    from gisele.api import report_cache as kept

    def boom(_scratch: rp.Doc, _o: Any) -> list[str]:
        raise KeyError("block9@planner")

    doc = rp.Doc()
    with kept.watching() as holes:
        assert rf._other_lens(doc, data_with(stored_files()), boom, ("x",)) == []
    assert holes == ["other lens's boom: KeyError"]
    assert (doc.figs, doc.tabs, doc.sources) == (0, 0, [])


def test_the_report_numbers_the_copies_in_its_own_sequence() -> None:
    _, parts = rp.build_parts(data_with(stored_files()))
    page = "".join(parts)
    for kind in ("Figure", "Table"):
        seen = [int(n) for n in re.findall(rf"<b>{kind} (\d+)\.</b>", page)]
        assert seen == list(range(1, len(seen) + 1)), kind
    assert "<b>Table" in page and "The planner&#x27;s view (public lens): " in page


def test_on_microgridspy_a_lens_without_its_recost_has_no_copy() -> None:
    from gisele.api import report_cache as kept
    from tests.api.test_report_engine import LEAK, run, without_plants

    # the planner's edition on MicroGridsPy; the investor's branch is the preview's alone
    d = run(investor=True)
    assert d.engine == "mgpy"
    assert rf.other_lens_data(d) is None
    # said in one line in the copy's place, under the lens heading, never silently
    line = (
        "The investor's view is not drawn here: that lens has no re-cost on this report's "
        "engine, and one report keeps to one engine."
    )
    assert rf.other_lens_left_out(d) == line
    assert rf.other_lens_costs(rp.Doc(), d) == [
        "<h4>The investor&#x27;s view (private lens)</h4>",
        rp.para(line),
    ]
    with kept.watching() as holes:
        page = "".join(rp.build_parts(d)[1])
    assert text(page).count(line) == 4  # the grid comparison, Costs, section 8, productive
    assert not [h for h in holes if "other lens" in h]  # not a hole: the report is kept
    assert not LEAK.search(without_plants(page))
    # on the preview the copy is the preview's too: one engine a report, whichever it is
    preview = run(recost=False)
    o = rf.other_lens_data(preview)
    assert preview.engine == "preview" and o is not None and o.engine == "preview"
    assert rf.other_lens_left_out(preview) is None


# ----


def _mgpy_riverbend() -> rp.RunData:
    from tests.api.test_report_fixed_point import village

    data = run_data(village())
    data.engine = "mgpy"
    return data


def test_a_failure_in_the_plant_note_keeps_the_summary_and_section_8(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import report_cache as kept

    def boom(_d: Any) -> list[dict[str, Any]]:
        raise IndexError("a plant the run does not hold")

    monkeypatch.setattr(rf, "plant_columns", boom)
    data = _mgpy_riverbend()
    with kept.watching() as holes:
        _, parts = rp.build_parts(data)
    assert "the grant's plant note: IndexError" in holes
    page = text("".join(parts))
    # both sections that hold the note keep their other parts, and say only why no curve
    assert page.count(rf.CURVE_REASON) == 2
    assert "Not computed in this run: this section" not in page
    assert "quick plant" not in rp.subsidy_figure(rp.Doc(), data)


def test_a_lens_with_no_quick_plant_claims_none_and_points_nowhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rf, "plant_columns", lambda _d: [])
    note = rf.grant_plant_note(_mgpy_riverbend())
    assert note == rf.CURVE_REASON
    assert "quick plant" not in note and "set out" not in note
    # a detailed plant alone: no quick plant claimed, the pointer kept since one is drawn
    monkeypatch.setattr(
        rf, "plant_columns", lambda _d: [_plant("planner", "detailed", 0.6552, 10.52)]
    )
    assert rf.grant_plant_note(_mgpy_riverbend()) == rf.CURVE_REASON + rf.PLANTS_POINTER


# ----


def test_the_productive_document_is_computed_once_and_c08_reads_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import productive_cases as pc

    calls: list[tuple[Any, ...]] = []
    shown = {
        "tariff_usd_kwh": 0.2,
        "business_cases": [
            {"name": "grain mill", "margin_usd": -5.0, "parts": {"kind": "venture"}},
        ],
    }

    def document(*args: Any) -> dict[str, Any]:
        calls.append(args)
        return shown

    monkeypatch.setattr(pc, "stored", lambda _raw: {"cases": []})
    monkeypatch.setattr(pc, "document", document)
    d = data_with(stored_files())
    assert rf.productive_document(d) is shown
    fig = rf.machine_margins(rp.Doc(), d)
    # the table's result, read again: one call a document, and the bar is the table's margin
    assert len(calls) == 1
    assert "grain mill" in fig[0] and "-5.0" in rp.html.unescape(fig[0])


# ----


@pytest.mark.parametrize("failing", ["other_lens_data", "other_lens_left_out"])
def test_a_failure_choosing_the_other_lens_costs_only_the_copies(
    monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    from gisele.api import report_cache as kept

    def boom(_d: Any) -> Any:
        raise ValueError("params not readable")

    files = stored_files()
    before = rp.business(rp.Doc(), data_with(files))
    if failing == "other_lens_left_out":
        # the left-out line is only asked for where no copy is drawn
        monkeypatch.setattr(rf, "other_lens_data", lambda _d: None)
    monkeypatch.setattr(rf, failing, boom)
    doc = rp.Doc()
    with kept.watching() as holes:
        assert rf.other_lens_costs(doc, data_with(files)) == []
        after = rf.finance(rp.Doc(), data_with(files))
    assert holes == ["other lens's costs: ValueError", "other lens's cash flow: ValueError"]
    assert (doc.figs, doc.tabs, doc.sources) == (0, 0, [])
    # section 8 keeps every part of its own, under its own id, and A to H follow
    assert after.id == "business" and after.body[: len(before.body)] == before.body
    assert any(p.startswith("<h3>Bankability") for p in after.body)
