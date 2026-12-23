"""in the exports: the batch row's wind and biomass kW at the verdict's point, where its PV comes
from; the CSV and the zip's workbook print the same columns and say which sources are
provisional; the compare view and the report list the sources the capex prices, and a
run without them compares and reports as before."""

from __future__ import annotations

import html
import io

from openpyxl import load_workbook

from gisele.api import portfolio as pf
from gisele.api import portfolio_zip as pz
from gisele.api import report as rp
from gisele.api.compare import compare
from gisele.core.block6.hydro_supply import PROVISIONAL

B6_WIND = {"wind": {"default": {"kw": 12.5}, "optimistic": {"status": "none"}}}
B6_BIO = {
    "biomass": {
        "gensets": [
            {"pool": "residues", "status": "computed", "kw": 30.0, "budget_kwh": 100.0},
            {"pool": "dung", "status": "computed", "kw": 0.0, "budget_kwh": 10.0},
        ]
    }
}


def test_the_rows_kw_are_the_verdicts_point_where_its_pv_is() -> None:
    """The offer's block 6 sized 12.5 kW of wind and a 30 kW gasifier; the verdict's pass
    sized 7.5 kW and 20 kW. The row reads the verdict's, beside the verdict's PV."""
    preview = {"pv_kwp": 40.0, "wind_kw": 7.5, "gasifier_kw": 20.0, "biogas_kw": 0.0}
    assert pf.wind_columns(B6_WIND, preview)["wind_kw"] == 7.5
    assert pf.wind_columns(B6_WIND)["wind_kw"] == 12.5  # no verdict: the record's, as before
    cols = pf.biomass_columns(B6_BIO, preview)
    assert cols["gasifier_kw"] == 20.0 and cols["biogas_kw"] == 0.0
    assert pf.biomass_columns(B6_BIO)["gasifier_kw"] == 30.0


def test_the_csv_and_the_workbook_print_the_same_columns_and_say_provisional() -> None:
    th = {"label": "x", "basis": "y"}
    rows = [{"site_id": "a", "wind_kw@planner": 7.5, "gasifier_kw@planner": 20.0}]
    csv = pf.to_csv(rows, th)
    assert (
        "# provisional: the wind and biomass sizes are screening results until each source "
        "passes its validation\n"
    ) in csv
    # the biomass kW and its energy come from two points, and the header says which
    assert f"# {pf.BIOMASS_POINTS}\n" in csv
    wind_only = pf.to_csv([{"site_id": "a", "wind_kw@planner": 7.5}], th)
    assert "# provisional: the wind sizes are" in wind_only
    assert pf.BIOMASS_POINTS not in wind_only and "hydro" not in csv + wind_only
    header = next(line for line in csv.splitlines() if not line.startswith("#"))
    assert header.split(",") == pf.table_columns(rows)
    plain = pf.to_csv([{"site_id": "a"}], th)
    assert "provisional" not in plain and pf.provisional_sources([{"site_id": "a"}]) == []
    book = load_workbook(io.BytesIO(pz.workbook(rows, th, "planner", [("Batch", "b")])))
    assert [c.value for c in book["All columns"][1]] == pf.table_columns(rows)
    ranking = [c.value for c in book["Ranking"][1]]
    assert "Wind, kW (provisional)" in ranking and "Gasifier genset, kW (provisional)" in ranking
    assert "Biogas genset, kW (provisional)" not in ranking
    about = {r[0].value: r[1].value for r in book["About"].iter_rows()}
    assert about["Provisional"] == pf.provisional_line(["wind", "biomass"])
    assert about["Biomass columns"] == pf.BIOMASS_POINTS
    bare = load_workbook(io.BytesIO(pz.workbook([{"site_id": "a"}], th, "planner", [])))
    assert not {"Provisional", "Biomass columns"} & {r[0].value for r in bare["About"].iter_rows()}
    assert not any("provisional" in str(c.value) for c in bare["Ranking"][1])


def _sizes(**kw: float) -> dict:  # type: ignore[type-arg]
    return {"sizes": {k: {"value": v} for k, v in kw.items()}}


def test_the_compare_view_lists_the_sources_only_where_a_run_has_them() -> None:
    a = {"run_id": "a", "site_id": "s"}
    b = {"run_id": "b", "site_id": "s"}
    outs = {
        ("a", "block6@planner"): _sizes(pv_kwp=40.0, wind_kw=10.0),
        ("b", "block6@planner"): _sizes(pv_kwp=42.0),
    }
    c = compare(a, b, lambda r, st: outs.get((r, st)), lambda r: [])
    labels = {(r["label"], r["lens"]): r for r in c["rows"]}
    wind = labels[("Wind (provisional)", "planner")]
    assert (wind["a"], wind["b"]) == (10.0, None)
    assert ("Gasifier genset (provisional)", "planner") not in labels
    assert ("Wind (provisional)", "investor") not in labels
    none = compare(
        a, b, lambda r, st: {"block6@planner": _sizes(pv_kwp=40.0)}.get(st), lambda r: []
    )
    assert not any("provisional" in r["label"] for r in none["rows"])


def test_the_report_lists_the_sources_the_capex_prices() -> None:
    assert [k for k, _ in rp.OTHER_SOURCES] == ["wind_kw", "gasifier_kw", "biogas_kw", "hydro_kw"]
    assert all(label.endswith("(provisional)") for _, label in rp.OTHER_SOURCES)


def _report(**sizes: float) -> str:
    b6 = {
        "status": "computed",
        "design_year": 2030,
        **_sizes(**sizes),
        "npc": {"total": {"value": 1e5}},
    }
    outs = {"block6": b6, "block5": {}}
    d = rp.RunData(
        run={"run_id": "r", "site_id": "s", "params": {}},
        site={"geom": None, "site_card": {"name": "X"}},
        read=outs.get,
        file=lambda step, name: None,
        layer=lambda step, name: None,
        lens="planner",
        generated="now",
    )
    return "".join(rp.supply(rp.Doc(), d).body)


def test_a_source_at_0_kw_reports_none_built_and_the_npc_names_what_it_prices() -> None:
    page = _report(pv_kwp=40.0, genset_kw=10.0, wind_kw=0.0, hydro_kw=12.0)
    assert "<td class=''>Wind (provisional)</td><td class='n'>none built</td>" in page
    assert "<td class=''>Hydro (provisional)</td><td class='n'>12 kW</td>" in page
    assert "Gasifier genset (provisional)" not in page
    assert html.escape(PROVISIONAL) in page
    assert (
        "Net present cost of the generation system (PV, battery, generator, wind, hydro, fuel "
        "and O&amp;M; network and connections excluded)"
    ) in page
    # a run with none of them keeps the label and adds no line
    plain = _report(pv_kwp=40.0, genset_kw=10.0)
    assert "(PV, battery, generator, fuel and O&amp;M; network" in plain
    assert "provisional" not in plain and "overstated" not in plain


def test_the_compare_views_hydro_row_says_its_cost_is_likely_overstated() -> None:
    a = {"run_id": "a", "site_id": "s"}
    b = {"run_id": "b", "site_id": "s"}
    outs = {
        ("a", "block6@planner"): _sizes(pv_kwp=40.0, hydro_kw=12.0),
        ("b", "block6@planner"): _sizes(pv_kwp=42.0, wind_kw=5.0),
    }
    rows = compare(a, b, lambda r, st: outs.get((r, st)), lambda r: [])["rows"]
    notes = {r["label"]: r.get("note") for r in rows if r["lens"] == "planner"}
    assert notes["Hydro (provisional)"] == PROVISIONAL
    assert notes["Wind (provisional)"] is None


def test_a_hydro_row_at_0_kw_prints_no_cost_and_no_overstated_line() -> None:
    """The line stands only where a hydro cost is printed."""
    page = _report(pv_kwp=40.0, genset_kw=10.0, hydro_kw=0.0)
    assert "<td class=''>Hydro (provisional)</td><td class='n'>none built</td>" in page
    assert "overstated" not in page
    a = {"run_id": "a", "site_id": "s"}
    b = {"run_id": "b", "site_id": "s"}
    outs = {
        ("a", "block6@planner"): _sizes(pv_kwp=40.0, hydro_kw=0.0),
        ("b", "block6@planner"): _sizes(pv_kwp=42.0, hydro_kw=0.0),
    }
    rows = compare(a, b, lambda r, st: outs.get((r, st)), lambda r: [])["rows"]
    notes = {r["label"]: r.get("note") for r in rows if r["lens"] == "planner"}
    assert notes["Hydro (provisional)"] is None
    # one run with hydro built keeps the line on the row
    outs[("b", "block6@planner")] = _sizes(pv_kwp=42.0, hydro_kw=12.0)
    rows = compare(a, b, lambda r, st: outs.get((r, st)), lambda r: [])["rows"]
    notes = {r["label"]: r.get("note") for r in rows if r["lens"] == "planner"}
    assert notes["Hydro (provisional)"] == PROVISIONAL


def test_the_export_notes_read_in_plain_words() -> None:
    """The CSV's header comment and the zip's About sheet describe the provisional columns in a
    reader's words: no column key and no "verdict". The columns themselves keep their keys."""
    import re

    snake = re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")
    for line in (pf.BIOMASS_POINTS, pf.provisional_line(["wind", "biomass"])):
        assert not snake.search(line), line
        assert "verdict" not in line.lower(), line
    assert "gasifier and biogas gensets' kW" in pf.BIOMASS_POINTS
