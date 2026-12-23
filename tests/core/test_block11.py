"""Block 11, the field verification plan: the tests the core can run alone.
Test 7, the return path's round trip through block 3, is in tests/api/test_fieldplan.py."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
from typing import Any

from gisele.api import fieldplan as fpl
from gisele.core.block11 import plan as fp
from gisele.core.block11 import returns as rt

TORNADO: list[dict[str, Any]] = [
    {
        "parameter": "capex",
        "range": "block 8's P10 to P90 (0.82 to 1.20)",
        "capital_gap_low_usd": 2400.0,
        "capital_gap_high_usd": 3500.0,
        "npv_low_usd": -250000.0,
        "npv_high_usd": -357000.0,
    },
    {
        "parameter": "connections",
        "range": "households -20% to +20%",
        "capital_gap_low_usd": 3580.0,
        "capital_gap_high_usd": 2470.0,
        "npv_low_usd": -304000.0,
        "npv_high_usd": -299000.0,
    },
    {
        "parameter": "tariff",
        "range": "offer -20% to +20%",
        "capital_gap_low_usd": 2900.0,
        "capital_gap_high_usd": 2900.0,
        "npv_low_usd": -304800.0,
        "npv_high_usd": -298400.0,
    },
    {
        "parameter": "wacc",
        "range": "-3 to +3 points",
        "capital_gap_low_usd": 2900.0,
        "capital_gap_high_usd": 2900.0,
        "npv_low_usd": -310000.0,
        "npv_high_usd": -290000.0,
    },
]

COSTS = [
    {"line": "pole_wood_9m", "group": "network", "item": "Wooden pole", "unit": "poles",
     "unit_cost": 150.0, "unit_cost_unit": "USD/each", "tag": "default", "amount_usd": 30000.0,
     "capex": True},
    {"line": "pv_module", "group": "generation_storage", "item": "PV modules", "unit": "kWp",
     "unit_cost": 0.25, "unit_cost_unit": "USD/Wp", "tag": "default", "amount_usd": 6000.0,
     "capex": True},
    {"line": "meter_1ph", "group": "connections", "item": "Meter", "unit": "meters",
     "unit_cost": 60.0, "unit_cost_unit": "USD/each", "tag": "measured", "amount_usd": 5000.0,
     "capex": True},
    {"line": "vat", "group": "taxes", "item": "VAT", "unit": "USD", "unit_cost": 0.16,
     "unit_cost_unit": "taxed share", "tag": "default", "amount_usd": 4000.0, "capex": True},
    {"line": "contingency", "group": "soft", "item": "Contingency", "unit": "USD",
     "unit_cost": 0.1, "unit_cost_unit": "% of capex", "tag": "default", "amount_usd": 4000.0,
     "capex": True},
]  # fmt: skip


def inputs(**kw: Any) -> fp.FieldPlanInputs:
    base: dict[str, Any] = {
        "site_id": "s_test",
        "households_by_section": {1: 64, 2: 12, 3: 200},
        "connections": 100.0,
        "tornado": TORNADO,
        "share_band": {"p10": 0.45, "p50": 0.5, "p90": 0.55},
        "businesses": [
            {"id": "b1", "type": "Mill", "type_id": "maize_mill", "lon": 34.0, "lat": -24.0},
            {"id": "b2", "type": "Shop", "type_id": "retail_shop", "lon": 34.001, "lat": -24.0},
        ],
        "candidates": [
            {"id": "c1", "type": "Ice maker"},
            {"id": "c2", "type": "Cold room"},
            {"id": "c3", "type": "Welding"},
        ],
        "plots": [{"lon": 34.002, "lat": -24.001}],
        "backbone": [
            [(34.0, -24.0), (34.001, -24.0), (34.001, -24.001)],
            [(34.001, -24.0), (34.002, -24.0)],
        ],
        "unreachable": [{"id": "u1", "lon": 34.01, "lat": -24.01}],
        "buildings": [
            {
                "id": f"h{i}",
                "class": "residential",
                "subtype": "house",
                "lon": 34.0 + i * 1e-4,
                "lat": -24.0,
            }
            for i in range(20)
        ],
        "cost_lines": COSTS,
        "network_capex_share": 0.5,
        "productive_kwh_share": 0.2,
    }
    base.update(kw)
    return fp.FieldPlanInputs(**base)


def test_sample_size_formula_and_floor() -> None:
    """64 households at plus or minus 10 points and 90% gives 34; the floor
    applies to a section of 12 (all 12, the section being smaller than the floor)."""
    n, _ = fp.sample_size(64)
    assert n == 34
    n12, rule = fp.sample_size(12)
    assert n12 == 12 and "floor of 15" in rule
    n20, rule20 = fp.sample_size(20)
    assert n20 == 16 and "finite-population" in rule20  # the formula, above the floor
    n16, rule16 = fp.sample_size(16)
    assert n16 == 15 and "formula gives 14" in rule16


def test_checklist_is_complete() -> None:
    """The public field-assessment checklist's elements are in the plan."""
    plan = fp.build_plan(inputs())
    text = " ".join(
        [it.title + " " + it.method for it in plan.items]
        + [d for day in plan.schedule for d in day.tasks]
        + [i.who for i in plan.informants]
        + [q.question for q in plan.decisions]
    ).lower()
    for element in (
        "section",  # survey sections
        "household questionnaire",  # the block questionnaire
        "letter",  # letters of interest (in the household form)
        "community meeting",
        "walk",
        "gps",
        "chief",
        "commission",
        "overhead or underground",
        "price",
    ):
        if element == "letter":
            rows = fpl.fm.household({}, [1])["survey"]
            assert any(r["name"] == "letter_of_interest" for r in rows)
            continue
        assert element in text, element
    assert plan.points and any(p.kind == "route" for p in plan.points)


def test_businesses_and_top_candidates_listed() -> None:
    """Every existing productive user and the top two candidates."""
    plan = fp.build_plan(inputs())
    ids = [b["id"] for b in plan.businesses]
    # b1 and b2 stand at homes in the test village: they give their cell, never their point or their
    # building
    assert ids == ["C0-0-business-1", "C1-0-business-2", "c1", "c2"]
    assert [b.get("cell") for b in plan.businesses[:2]] == ["C0-0", "C1-0"]
    assert not any("lon" in b or "lat" in b for b in plan.businesses[:2])


def test_default_cost_lines_once_each() -> None:
    """Every default line once,
    quotes already measured left out, taxes and shares of other lines left out."""
    plan = fp.build_plan(inputs(cost_lines=COSTS + COSTS[:1]))
    lines = [p.line_id for p in plan.prices]
    assert lines == ["pole_wood_9m", "pv_module"]
    assert plan.prices[0].share_of_capex == round(30000 / 79000, 4)  # the total counts both
    assert any("block 10" in n for n in plan.notes)


def test_prerequisites_first_whatever_the_tornado() -> None:
    """Land tenure and community acceptance first, even with a huge swing."""
    huge = [dict(r, capital_gap_high_usd=1e9) for r in TORNADO]
    for tornado in (TORNADO, huge, []):
        plan = fp.build_plan(inputs(tornado=tornado))
        assert [it.id for it in plan.items[:2]] == ["land_tenure", "community_acceptance"]
        assert all(it.prerequisite for it in plan.items[:3])


def test_ranking_is_by_the_swing_alone() -> None:
    plan = fp.build_plan(inputs())
    by = {it.id: it for it in plan.items}
    prices = by["prices"]
    assert prices.swing_usd == 1100.0 and prices.width == 0.38 and prices.score == 1100.0
    hh = by["household_survey"]
    assert hh.width == 0.2  # block 3's share band, P10 to P90 over P50, kept for information
    quantitative = [it for it in plan.items if not it.prerequisite and it.score is not None]
    assert all(it.score == it.swing_usd for it in quantitative)
    scored = [it.score for it in quantitative]
    assert scored == sorted(scored, reverse=True)
    assert [d["parameter"] for d in plan.desk_only] == ["wacc"]


def test_a_wider_range_label_no_longer_moves_the_order() -> None:
    """Doubling a row's range label (its width) with the same swing leaves its score and the
    order as they were: the width is information, not a second factor."""
    base = fp.build_plan(inputs())
    wide = [
        dict(r, range="-80% to +80%") if r.get("parameter") == base.items[-1].parameter else r
        for r in TORNADO
    ]
    plan = fp.build_plan(inputs(tornado=wide))
    assert [it.id for it in plan.items] == [it.id for it in base.items]
    assert [it.score for it in plan.items] == [it.score for it in base.items]


def test_dropping_never_removes_a_prerequisite() -> None:
    ids = [it.id for it in fp.build_plan(inputs()).items]
    plan = fp.build_plan(inputs(dropped=ids))
    for it in plan.items:
        assert it.dropped is (not it.prerequisite)
    day1 = plan.schedule[0].tasks
    assert any("chief" in t for t in day1)
    assert not any("Survey section" in t for d in plan.schedule for t in d.tasks)


def test_schedule_and_budget_follow_days_and_team() -> None:
    small = fp.build_plan(inputs(assumptions={"block11.days": 3, "block11.team": 2}))
    big = fp.build_plan(inputs(assumptions={"block11.days": 8, "block11.team": 6}))
    assert len(small.schedule) == 3 and len(big.schedule) == 8
    assert any("do not fit" in n for n in small.notes)
    assert not any("do not fit" in n for n in big.notes)
    assert big.budget.central_usd > small.budget.central_usd
    assert small.budget.low_usd < small.budget.central_usd < small.budget.high_usd
    capped = fp.build_plan(inputs(budget_cap_usd=100.0))
    assert capped.budget.within_cap is False
    walk_day = big.schedule[-1].tasks
    assert any(t.startswith("Walk") for t in walk_day)


def test_forms_validate_with_pyxform_in_both_languages() -> None:
    """The XLSForm half."""
    plan = fp.build_plan(inputs())
    offer = {"connection_fee_usd": 10.0, "effective_price_usd": 125.0, "tariff_usd_kwh": 0.1}
    for form in fpl.FORMS:
        for lang in ("en", "pt"):
            rows = fpl.form_rows(form, plan, offer, [("maize_mill", "Maize mill")], lang)
            assert rows["survey"][0]["name"] == "header"  # the tool-only-generates note
            assert any(r.get("name") == "consent" for r in rows["survey"])
            data = fpl.xlsx(rows)
            problems = fpl.check_xlsform(data)
            assert not [p for p in problems if p.startswith("error")], (form, lang, problems)


def test_household_form_carries_the_wtp_arms_and_the_gender_questions() -> None:
    rows = fpl.fm.household({"effective_price_usd": 120.0}, [1, 2])["survey"]
    names = [r["name"] for r in rows]
    for n in ("fee_arm", "arm_months", "hypothetical", "would_connect", "blocks_signed",
              "letter_of_interest", "head_sex", "decides", "pays"):  # fmt: skip
        assert n in names, n
    arm = next(r for r in rows if r["name"] == "fee_arm")
    assert "random()" in arm["calculation"]


def test_gpx_parses_and_geojson_matches() -> None:
    """The GPX half: well-formed GPX 1.1 with a waypoint per point."""
    plan = fp.build_plan(inputs())
    doc = ET.parse(io.StringIO(fp.gpx(plan.points, "t & t")))
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    wpts = doc.getroot().findall("g:wpt", ns)
    assert len(wpts) == len(plan.points) == len(fp.geojson(plan.points)["features"])
    assert all(w.find("g:name", ns) is not None for w in wpts)


def test_route_points_find_the_junction_and_the_corner() -> None:
    pts = fp.route_points(inputs().backbone)
    kinds = {(round(x, 3), round(y, 3)): k for x, y, k in pts}
    assert kinds[(34.001, -24.0)] == "junction"
    assert kinds[(34.0, -24.0)] == "line end"
    straight = fp.route_points([[(0.0, 0.0), (0.001, 0.0), (0.002, 0.00001)]])
    assert [k for *_, k in straight] == ["line end", "line end"]


def test_determinism() -> None:
    """The same inputs give the same plan, byte for byte."""
    a = fp.build_plan(inputs()).model_dump_json()
    b = fp.build_plan(inputs()).model_dump_json()
    assert a == b


def test_validator_reads_kobo_exports_and_reports_problems() -> None:
    text = (
        "start;id/cell_id;wtp/would_connect;household/household_size;wtp/fee_arm\n"
        "x;C0-0;yes;4;2\nx;C0-0;Não;3;0\nx;C1-0;maybe;0;9\n"
    )
    v = rt.validate("household_survey", text, {"cell_id": ["C0-0", "C1-0"]})
    assert not v.ok and v.rows == 3
    msgs = {(p.row, p.column) for p in v.problems}
    assert (3, "would_connect") in msgs and (3, "household_size") in msgs and (3, "fee_arm") in msgs
    good = rt.validate("household_survey", "cell_id,would_connect\nC0-0,yes\nC0-0,no\n")
    assert good.ok and good.summary == {"rows": 2, "would_connect": 1, "would_not": 1}
    # a cell's answers go to its homes in the order given, one home an answer
    assert rt.household_answers(good.records, {"C0-0": ["b1", "b2"]}) == (
        {"b1": True, "b2": False},
        0,
    )
    assert rt.household_answers(good.records, {"C0-0": ["b1"]}) == ({"b1": True}, 1)
    unknown = rt.validate(
        "household_survey", "cell_id,would_connect\nC9-9,yes\n", {"cell_id": ["C0-0"]}
    )
    assert not unknown.ok
    old = rt.validate("household_survey", "building_id,would_connect\nb1,yes\n")
    assert not old.ok and any(p.column == "cell_id" for p in old.problems)
    assert rt.household_answers(old.records) == ({"b1": True}, 0)
    assert rt.template("household_survey").startswith("cell_id,")
    assert "building_id" not in rt.template("household_survey")
    missing = rt.validate("business_survey", "name\nmill\n")
    assert any(p.column == "type_id" and p.row is None for p in missing.problems)
    prices = rt.validate(
        "price_quotes",
        "line_id,value,unit,currency,supplier\npv_module,,,,\nmeter_1ph,55,each,USD,x\n",
    )
    assert prices.ok and prices.rows == 1 and prices.summary["blank_lines"] == 1


def test_the_plot_pv_loops_shortfall_adds_a_row_to_find_the_land() -> None:
    """A plot short of the PV field, or no land found, is a prerequisite row; a run the loop did not
    continue, or a plot that holds the field, adds none."""
    base = {it.id for it in fp.build_plan(inputs()).items}
    assert "pv_land" not in base
    fits = fp.build_plan(inputs(plot_fit={"step": "fits", "need_m2": 1096.8}))
    assert {it.id for it in fits.items} == base
    short = fp.build_plan(
        inputs(plot_fit={"step": "largest", "need_m2": 1096.8, "plot_m2": 984.0, "short_m2": 112.8})
    )
    row = next(it for it in short.items if it.id == "pv_land")
    assert row.prerequisite and row.block == "block5"
    assert row.title == "Find the rest of the land for the PV field: 113 m2 beyond the 984 m2 plot"
    none = fp.build_plan(inputs(plot_fit={"step": "none", "need_m2": 1096.8}))
    row = next(it for it in none.items if it.id == "pv_land")
    assert row.title == "Find land for the PV field and power house, 1,097 m2"
