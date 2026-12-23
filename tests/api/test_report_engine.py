"""One engine per report: once MicroGridsPy's re-cost of the verdict's point is
in for the report's lens, every section reads it, and never a figure of the preview; without it
every section reads the preview and the page says so.

The run is the recorded example village's, with the preview poisoned as the app's own swap
test poisons it: every number replaced by a sentinel, every digit in its words too, the
loop's own facts (its outcome, the verdict's tariff and kind, the ceiling, the search's
range) kept. MicroGridsPy's step and its re-cost are real. A render on MicroGridsPy shows no
sentinel; a control render without the re-cost shows it, so the test would see a leak."""

from __future__ import annotations

import html
import io
import json
import re
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely

from gisele.api import engine as eng
from gisele.api import report as rp
from gisele.api.mgpy_run import VERDICT_ANNUAL, VERDICT_FILES
from tests.fixtures import example

SENTINEL = 13579000000
LEAK = re.compile(r"13,?579")
# the final year's flows, which a re-cost stored without them reads from MicroGridsPy's own step
FLOWS = ("pv_available", "pv_curtailed", "pv_used", "battery_discharge", "network_losses", "genset")

# the loop's own facts, which both sizings share (the app's swap test keeps the same)
LOOP_FACTS = [
    k.split(".")
    for k in [
        "site_id",
        "mode",
        "status",
        "reason",
        "message",
        "verdict",
        "statement",
        "rule",
        "notes",
        "ceiling_usd_kwh",
        "ceiling_basis",
        "parameters",
        "infeasible",
        "code_version",
        "verdict_supply.kind",
        "verdict_supply.tariff_usd_kwh",
        "verdict_supply.rule",
        "verdict_supply.on",
        "at_offer.tariff_usd_kwh",
        "fixed_point.tariff_usd_kwh",
        "least_gap.tariff_usd_kwh",
        "least_gap.searched_usd_kwh",
        "least_gap.interior",
        "least_gap.rule",
        "least_subsidy.tariff_usd_kwh",
        "least_subsidy.searched_usd_kwh",
        "least_subsidy.rule",
        "least_subsidy.bound_usd_kwh",
        "least_subsidy.bound_basis",
        "least_subsidy.unbounded.tariff_usd_kwh",
        "least_subsidy.unbounded.where",
        "least_subsidy.unbounded.end",
    ]
]


PLANTS = re.compile(r"<div data-part='plants'>.*?</div>", re.S)


def without_plants(page: str) -> str:
    blocks = PLANTS.findall(page)
    assert len(blocks) == 1 and page.count("data-part=") == 1
    assert "the preview&#x27;s quick sizing" in blocks[0]
    return PLANTS.sub("", page)


def fx(name: str) -> Any:
    """One output of the recorded example's planner steps, or the re-cost of its verdict's point."""
    mgpy = "blocks/block6_mgpy@planner"
    if name == "run_id":
        return example.RUN
    if name == "costed":
        costed = {
            f"block{n}": example.read(f"{mgpy}/file/verdict_block{n}.json") for n in (6, 8, 9)
        }
        energy = costed["block6"]["energy_kwh"]
        costed["block6"]["energy_kwh"] = {k: v for k, v in energy.items() if k not in FLOWS}
        return costed
    tables = {
        "annual": "blocks/block9@planner/table/annual",
        "costed_annual": f"{mgpy}/table/verdict_block9_annual",
    }
    if name in tables:
        return example.read(tables[name])["data"]
    out = example.read(
        {"status": f"/api/runs/{example.RUN}", "block3": "blocks/block3"}.get(
            name, f"blocks/{name}@planner"
        )
    )
    if name == "affordability":
        return as_least_gap(out)
    if name == "block6_mgpy":
        out["verdict"]["kind"] = "least_gap"
    return out


def as_least_gap(aff: dict[str, Any]) -> dict[str, Any]:
    """The run as one stored before the grant and the least-subsidy search holds it: the smallest
    gap per kWh in the search's place, no grant and no shortfall. A later run's figures at the
    affordable tariff are the quick sizing's on either engine, and the report says so beside them,
    so only the earlier form leaves none of them to look for."""
    later = ("grant_per_connection_usd", "subsidy_pv_per_connection_usd")
    least = aff.pop("least_subsidy")
    at = {k: v for k, v in least["at"].items() if k not in later}
    same = ("cost_reflective_loop_usd_kwh", "cost_reflective_usd_kwh", "gap_loop_usd_kwh")
    kept = {k: least[k] for k in (*same, "gap_usd_kwh", "searched_usd_kwh", "tariff_usd_kwh")}
    rule = "the smallest gap per kWh over the tariffs searched"
    aff["least_gap"] = {**kept, "at": at, "interior": True, "rule": rule, "scan": []}
    tariff = least["tariff_usd_kwh"]
    aff["statement"] = {
        "id": "least_gap",
        "passes": None,
        "tariff_usd_kwh": tariff,
        "where": "interior",
    }
    aff["verdict_supply"] = {**aff["verdict_supply"], "kind": "least_gap"}
    for point in (aff["at_affordable"], aff["at_offer"]):
        for key in later:
            point.pop(key)
    return aff


def poison(x: Any, keep: Any = None, path: tuple[str, ...] = ()) -> Any:
    kept = keep is not None and keep(path)
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, int | float):
        return x if kept else SENTINEL
    if isinstance(x, str):
        return x if kept else re.sub(r"\d+(\.\d+)?", str(SENTINEL), x)
    if isinstance(x, list):
        return [poison(v, keep, (*path, "[]")) for v in x]
    if isinstance(x, dict):
        return {k: poison(v, keep, (*path, k)) for k, v in x.items()}
    return x


def loop_fact(path: tuple[str, ...]) -> bool:
    return any(
        all(i < len(path) and path[i] == seg for i, seg in enumerate(ks)) for ks in LOOP_FACTS
    )


def parquet(cols: dict[str, list[Any]]) -> bytes:
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pydict(cols), buf)
    return buf.getvalue()


def as_least_subsidy(aff: dict[str, Any]) -> dict[str, Any]:
    """The same run read by the least-subsidy search, the twin of `asLeastSubsidy` in the
    app's swap test: its least gap as the smallest subsidy, with a curve and a second line
    (the whole range's smallest), every figure of them the preview's."""
    lg = aff["least_gap"]
    t = float(lg["tariff_usd_kwh"])

    def row(x: float, s: float) -> dict[str, Any]:
        return {
            "tariff_usd_kwh": x,
            "subsidy_pv_per_connection_usd": s,
            "connection_share_p50": 0.5,
        }

    rest = {k: v for k, v in aff.items() if k != "least_gap"}
    return {
        **rest,
        "verdict_supply": {**aff["verdict_supply"], "kind": "least_subsidy"},
        "least_subsidy": {
            "tariff_usd_kwh": t,
            "subsidy_pv_per_connection_usd": 1500,
            "cost_reflective_usd_kwh": lg["cost_reflective_usd_kwh"],
            "connection_share_p50": 0.5,
            "searched_usd_kwh": [0.01, 1.5],
            "bound_usd_kwh": 0.5,
            "rule": "the subsidy per connection",
            "at": {**lg["at"], "connections_year5": 150},
            "curve": [row(0.01, 1900), row(t, 1480), row(0.2, 1560), row(1.5, 2400)],
            "unbounded": {
                "tariff_usd_kwh": 1.2,
                "where": "interior",
                "end": None,
                "subsidy_pv_per_connection_usd": 1400,
                "at": {"connections_year5": 120},
            },
        },
    }


def run(
    recost: bool = True,
    investor: bool = False,
    least_subsidy: bool = False,
    final_year: dict[str, Any] | None = None,
) -> rp.RunData:
    """The swap fixture's run under the planner lens: the preview poisoned, MicroGridsPy's
    step real, its re-cost in or not; `investor` adds a poisoned investor branch with no
    re-cost of its own; `least_subsidy` reads it as the least-subsidy search; `final_year`
    is MicroGridsPy's step's final year, which the fixture's step leaves out."""
    costed = fx("costed")
    mg = fx("block6_mgpy")
    if final_year is not None:
        mg = {**mg, "final_year": final_year}
    aff = as_least_subsidy(fx("affordability")) if least_subsidy else fx("affordability")
    if least_subsidy:
        mg = {**mg, "verdict": {**mg["verdict"], "kind": "least_subsidy"}}
    if not recost:
        mg = {**mg, "verdict": {**mg["verdict"], "status": "failed", "files": []}}
    outs: dict[str, Any] = {
        "block3": fx("block3"),
        "block6@planner": poison(fx("block6")),
        "block6_preview@planner": poison(fx("block6_preview")),
        "block8@planner": poison(fx("block8")),
        "block9@planner": poison(fx("block9")),
        "affordability@planner": poison(aff, loop_fact),
        "block6_mgpy@planner": mg,
    }
    if investor:
        outs.update(
            {
                "block6@investor": poison(fx("block6")),
                "block8@investor": poison(fx("block8")),
                "block9@investor": poison(fx("block9")),
                "affordability@investor": poison(fx("affordability"), loop_fact),
            }
        )
    files = {
        ("block9@planner", "annual.parquet"): parquet(poison(fx("annual"))),
        ("block6_mgpy@planner", VERDICT_ANNUAL): parquet(fx("costed_annual")),
        **{
            ("block6_mgpy@planner", f): json.dumps(costed[step]).encode()
            for step, f in VERDICT_FILES.items()
        },
    }
    params = fx("status")["run"].get("params") or {}
    site = shapely.box(33.0, -13.0, 33.02, -12.98)
    return rp.RunData(
        run={"run_id": fx("run_id"), "site_id": "s_x", "params": params},
        site={"geom": shapely.geometry.mapping(site), "site_card": {"name": "Swapville"}},
        read=outs.get,
        file=lambda step, name: files.get((step, name)),
        layer=lambda step, name: None,
        lens="planner",
        generated="now",
    )


def test_on_microgridspy_no_figure_of_the_preview_appears() -> None:
    d = run()
    assert d.engine == "mgpy"
    model, page = rp.build(d)
    page = without_plants(page)
    leak = LEAK.search(page)
    assert leak is None, page[leak.start() - 200 : leak.start() + 200]
    # the figures are MicroGridsPy's: its capital cost and its PV size are on the page
    costed = fx("costed")
    capex = costed["block8"]["headlines"]["capex_total"]["value"]
    assert model["headline"]["capex"] == capex
    assert model["headline"]["pv_kwp"] == costed["block6"]["sizes"]["pv_kwp"]["value"]
    assert rp.usd(capex) in page
    # and the page says which sizing every figure is from, on the cover and every printed page
    assert "MicroGridsPy&#x27;s sizing of the verdict&#x27;s point, in every section" in page
    assert "data-sizing='MicroGridsPy sizing'" in page
    assert "block 6, the preview LP" not in page


def test_the_search_across_tariffs_and_the_second_line_stay_out_on_microgridspy() -> None:
    """The curve and the second line's figures are the preview's search: a report on
    MicroGridsPy draws neither, and says why; the loop's own facts stay."""
    d = run(least_subsidy=True)
    _, page = rp.build(d)
    # the screen's tariff slider steps through the preview's search and says so; the printed page,
    # which every figure of the report is read from, has none
    assert not LEAK.search(rp.TAG_ATTR.sub("", without_plants(page)))
    slider = re.findall(r" data-curve='([^']*)'", page)
    assert slider and all(
        rp.report_template.reader_words(rp.CURVE_NOTE_MGPY) in html.unescape(s) for s in slider
    )
    h = rp.headline(d)
    assert h["kind"] == "least_subsidy"
    assert h["tariff"] == float(fx("affordability")["least_gap"]["tariff_usd_kwh"])
    assert h["second_subsidy"] is None and h["curve"] == []
    # the printed page says which plant the grant is costed on, in place of the curve; the slider's
    # note above keeps the reason
    assert "The grant is costed on the quick plant sized at the affordable tariff" in page
    _, control = rp.build(run(recost=False, least_subsidy=True))
    assert LEAK.search(control)


def test_without_the_recost_every_section_reads_the_preview_and_says_so() -> None:
    d = run(recost=False)
    assert d.engine == "preview"
    _, page = rp.build(d)
    # the control: the poisoned preview shows, so the test above would see a leak
    assert LEAK.search(page)
    assert "preview: the Supply step&#x27;s LP, in every section" in page
    assert "data-sizing='preview sizing'" in page


def test_a_lens_without_its_recost_is_left_out_never_read_from_the_preview() -> None:
    d = run(investor=True)
    assert d.engine == "mgpy"
    _, page = rp.build(d)
    assert not LEAK.search(without_plants(page))
    side_by_side = page.split("Planner and investor side by side")[-1][:2000]
    assert "investor (private lens)" not in side_by_side


def test_the_register_and_the_field_plan_read_the_same_engine() -> None:
    """The readers the risk register and the field plan read through on the server."""
    d = run()
    outs = {"block8@planner": poison(fx("block8")), "block6_mgpy@planner": fx("block6_mgpy")}
    b8 = json.dumps(fx("costed")["block8"]).encode()
    files = {("block6_mgpy@planner", VERDICT_FILES["block8"]): b8}
    read, _ = eng.reader(outs.get, lambda s, n: files.get((s, n)), "mgpy", {})
    assert read("block8@planner") == fx("costed")["block8"]
    assert read("affordability_range@planner") is None
    # the investor lens has no re-cost here: not computed, never the preview
    assert read("block8@investor") is None
    assert d.read("block8@planner") == fx("costed")["block8"]
    # on the preview the stored outputs come back as they are
    read_p, _ = eng.reader(outs.get, lambda s, n: None, "preview", {})
    assert read_p("block8@planner") == outs["block8@planner"]


def test_a_run_whose_loop_ran_on_microgridspy_reads_as_stored() -> None:
    outs = {"block8@planner": {"x": 1}}
    assert eng.engine_of(outs.get, "planner", {"supply_engine": "mgpy"}) == "mgpy"
    read, _ = eng.reader(outs.get, lambda s, n: None, "mgpy", {"supply_engine": "mgpy"})
    assert read("block8@planner") == {"x": 1}


def test_the_swap_keeps_the_loops_facts_and_drops_the_previews_search() -> None:
    aff, mg = fx("affordability"), fx("block6_mgpy")
    out = eng.swap_affordability(aff, mg)
    assert out["passes"] == [] and out["at_affordable"] is None and out["bracket"] is None
    assert out["pass_count"] == len(aff.get("passes") or [])
    assert out["verdict"] == aff["verdict"] and out["ceiling_usd_kwh"] == aff["ceiling_usd_kwh"]
    assert out["engine"] == "MicroGridsPy"
    kind = mg["verdict"]["kind"]
    point = out.get(kind) or {}
    at = point.get("at") if kind in ("least_gap", "least_subsidy") else point
    assert at == mg["verdict"]["mgpy"]


# MicroGridsPy's final year, as its step stores it (the swap fixture's step leaves it out)
FINAL_YEAR = {
    "pv_kwh": 52000.0,
    "curtailed_kwh": 14000.0,
    "battery_discharge_kwh": 22000.0,
    "genset_kwh": 0.0,
    "demand_kwh": 38774.0,
    "unserved_kwh": 0.0,
}


def test_a_stored_recost_reads_its_flows_from_microgridspys_final_year(
    monkeypatch: Any,
) -> None:
    """A re-cost stored before block 6's output carried the final year's flows drew its energy
    balance as the unserved energy alone. Read now, it carries them from the same final year in
    MicroGridsPy's own step, the network's losses its own, and each bar keeps its colour when
    another part is zero and drops out."""
    stored = fx("costed")["block6"]["energy_kwh"]
    assert "pv_used" not in stored
    d = run(final_year=FINAL_YEAR)
    e = (d.br("block6") or {})["energy_kwh"]
    assert e["pv_available"]["value"] == 52000.0 and e["pv_curtailed"]["value"] == 14000.0
    assert e["pv_used"]["value"] == 38000.0 and e["battery_discharge"]["value"] == 22000.0
    loss = fx("costed")["block6"]["network_losses"]["annual_kwh"]["value"]
    assert e["network_losses"]["value"] == pytest.approx(loss)
    # what was stored stays as it was
    assert all(e[k] == v for k, v in stored.items())

    drawn: list[tuple[list[str], list[str]]] = []
    hbars = rp.figs.hbars

    def spy(items: Any, xlabel: str, colors: Any = None, *a: Any, **kw: Any) -> str:
        if xlabel == "kWh a year":
            drawn.append(([i[0] for i in items], list(colors or [])))
        return hbars(items, xlabel, colors, *a, **kw)

    monkeypatch.setattr(rp.figs, "hbars", spy)
    _, page = rp.build(run(final_year=FINAL_YEAR))
    assert "Annual energy balance of the supply." in page
    # no generator: five bars, each in its own colour
    assert drawn == [
        (
            ["PV used", "battery discharge", "PV spilled", "network losses", "unserved"],
            [
                rp.figs.C_ORANGE,
                rp.figs.C_DARK,
                rp.figs.C_GREY,
                rp.figs.C_LIGHT,
                rp.figs.C_GREEN,
            ],
        )
    ]


def test_a_loop_run_on_microgridspy_reads_its_flows_from_the_result_beside_block_6() -> None:
    """A run whose loop ran on MicroGridsPy stores block 6 as MicroGridsPy's output, its
    result in a file beside it rather than in a step of its own."""
    from gisele.api.mgpy_run import RESULT_FILE

    b6 = {"energy_kwh": {"unserved": {"value": 5.0}}, "network_losses": {}}
    outs = {"block6@planner": b6, "block8@planner": {"x": 1}}
    files = {("block6@planner", RESULT_FILE): json.dumps({"final_year": FINAL_YEAR}).encode()}
    read, _ = eng.reader(
        outs.get, lambda s, n: files.get((s, n)), "mgpy", {"supply_engine": "mgpy"}
    )
    e = (read("block6@planner") or {})["energy_kwh"]
    assert e["pv_used"]["value"] == 38000.0 and e["unserved"]["value"] == 5.0
    assert e["network_losses"]["value"] == 0.0
    assert read("block8@planner") == {"x": 1}


def test_a_recost_that_carries_its_flows_reads_as_stored() -> None:
    b6 = {"energy_kwh": {"pv_used": {"value": 1.0}}, "network_losses": {}}
    assert eng.with_flows(b6, {"final_year": FINAL_YEAR}) is b6
    plain = {"energy_kwh": {"load": {"value": 1.0}}}
    # no final year in MicroGridsPy's step: nothing to read them from
    assert eng.with_flows(plain, {}) is plain
