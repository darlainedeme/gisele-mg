"""MicroGridsPy as a step of the run, on the synthetic site: once per lens, after the affordability
loop, on the load the loop's verdict serves, in a worker process beside the API's threads; its
output, files and settings through the API."""

from __future__ import annotations

import csv
import io

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import graph
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished
from tests.fixtures.sources import SOURCES_OFF

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
# a reduced year of eight days keeps each lens's solve to seconds
SMALL = {
    # calibrated on the preset list: the population plan off
    "block4.population_productive": False,
    "mgpy.representative_days": 4,
    "mgpy.reduced_year_days": 8,
    "mgpy.step_duration_years": 10,
}


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("mgpy_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("mgpy_home"), skip=())
    client = TestClient(app)
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    params = {"assumptions": SMALL}
    rr = client.post("/api/runs", json={"site_id": r.json()["site"]["site_id"], "params": params})
    run_id = rr.json()["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return client, run_id


def test_micro_gridspy_sizes_each_lens_after_the_loop(run: tuple[TestClient, str]) -> None:
    client, run_id = run
    status = client.get(f"/api/runs/{run_id}").json()
    assert status["run"]["status"] == "done", status
    rows = {b["block"]: b for b in status["blocks"]}
    for lens in graph.LENSES:
        step = rows[f"block6_mgpy@{lens}"]
        assert step["status"] == "done", step
        # after the verdict it sizes at
        assert step["started_at"] >= rows[f"affordability@{lens}"]["finished_at"]
        out = client.get(f"/api/runs/{run_id}/blocks/block6_mgpy?lens={lens}").json()
        aff = client.get(f"/api/runs/{run_id}/blocks/affordability?lens={lens}").json()
        assert out["status"] == "computed", out.get("message")
        assert out["engine"].startswith("MicroGridsPy 2.1")
        # at the tariff the loop's verdict reports, beside the preview's sizing there
        assert out["tariff"]["kind"] == aff["verdict_supply"]["kind"]
        assert out["tariff"]["tariff_usd_kwh"] == aff["verdict_supply"]["tariff_usd_kwh"]
        preview = aff["verdict_supply"]["preview"]
        agree = {r["quantity"]: r for r in out["agreement"]["rows"]}
        assert agree["PV, kWp"]["preview"] == pytest.approx(preview["pv_kwp"], abs=1e-3)
        assert out["discount_rate"]["note"].startswith(f"{lens} lens")
        assert [r["step"] for r in out["sizes_by_step"]] == [1, 2]
        assert len(out["yearly"]) == 20 and len(out["typical_days"]) == 288
        assert out["solve"]["solver"].startswith("HiGHS")
        # the verdict's point costed again on its sizing, beside the preview's (the
        # preview-first design): the banner's figures, the outcome on both
        v = out["verdict"]
        assert v["status"] == "computed", v.get("message")
        assert v["kind"] == aff["verdict_supply"]["kind"]
        compared = {r["key"]: r for r in v["rows"]}
        assert {"npc_usd", "lifetime_cost_usd", "gap_per_connection_usd"} <= set(compared)
        pv = compared["pv_kwp"]
        assert pv["mgpy"] == pytest.approx(out["sizes"]["pv_kwp"]["value"], abs=0.01)
        npc = compared["npc_usd"]
        assert npc["preview"] is not None and npc["mgpy"] is not None
        assert {v["outcome"]["preview"], v["outcome"]["mgpy"]} <= {"meets", "does not meet"}
        moved = any(r["over_banner_share"] for r in v["rows"])
        assert v["banner"] == (moved or v["outcome"]["flips"])
        # a re-run is offered when the outcome turns, unless the run holds hydro, wind or biomass,
        # which the detailed sizing can't size; then the step says why
        if v["outcome"]["flips"] and v["rerun"] is None:
            assert v.get("rerun_note")
        else:
            assert (v["rerun"] is not None) == v["outcome"]["flips"]
        # its sizing checked against block 6's power floor at the same point, not sized on it: the
        # preview's floor each year, each step's firm power against the largest floor of its years
        floors = preview["power_floor_by_year"]
        assert floors and set(floors) == {str(y) for y in range(1, 21)}
        pf = out["power_floor"]
        # imposed by default (power_floor_enforced): the solve carries the floor on
        # every run, and the check reads the plant it sized
        assert pf["imposed"] is True and pf["switch"] is True
        assert pf["status"] == ("pass" if all(r["meets"] for r in pf["steps"]) else "fail")
        for row in pf["steps"]:
            years = range(row["from_year"], row["to_year"] + 1)
            assert row["floor_kw"] == round(max(floors[str(y)] for y in years), 3)
            short = max(row["floor_kw"] - row["firm_kw"], 0.0)
            assert row["shortfall_kw"] == pytest.approx(short, abs=2e-3)
        index = client.get(f"/api/runs/{run_id}/blocks/block6_mgpy/index?lens={lens}").json()
        assert {"dispatch_by_year.parquet", "dispatch_final_year.parquet", "timings.json"} <= set(
            index["files"]
        )
    # the loop wrote the load the supply serves at its verdict, which MicroGridsPy read
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    data = orch.read(run_id, "affordability@planner", "supply_load.parquet")
    table = pq.read_table(pa.BufferReader(data))
    assert table.num_rows == 20 * 8760
    assert {"year", "hour", "meters_kw", "losses_kw"} <= set(table.column_names)


def test_the_verdict_export_uses_micro_gridspys_numbers_once_done(
    run: tuple[TestClient, str],
) -> None:
    """The report's verdict and the CSV export (the preview-first design)."""
    client, run_id = run
    view = client.get(f"/api/runs/{run_id}/verdict").json()
    assert set(view["lenses"]) == set(graph.LENSES)
    for lens in graph.LENSES:
        lv = view["lenses"][lens]
        assert lv["engine"] == "MicroGridsPy" and lv["note"] == "MicroGridsPy", lv["sizing"]
        mg = client.get(f"/api/runs/{run_id}/blocks/block6_mgpy?lens={lens}").json()
        want = {r["key"]: r["mgpy"] for r in mg["verdict"]["rows"]}
        assert {f["key"]: f["value"] for f in lv["figures"]} == want
        assert lv["banner"] == mg["verdict"]["banner"]
    r = client.get(f"/api/runs/{run_id}/verdict.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert {x["sizing"] for x in rows} == {"MicroGridsPy"}
    assert {x["lens"] for x in rows} == set(graph.LENSES)


def test_the_pages_get_one_sizing_and_the_words_carry_no_copied_figure(
    run: tuple[TestClient, str],
) -> None:
    """One sizing per page: MicroGridsPy's step writes blocks 6, 8 and 9 at the verdict's point on
    its sizing, which the pages render once it is done; the loop's stored words carry no cost
    figure, and its sentence is composed from the point on the sizing shown, the same fields the
    tiles read."""
    from gisele.api.affordability import statement_text, with_range

    client, run_id = run
    for lens in graph.LENSES:
        mg = client.get(f"/api/runs/{run_id}/blocks/block6_mgpy?lens={lens}").json()
        v = mg["verdict"]
        base = f"/api/runs/{run_id}/blocks/block6_mgpy/file"
        b6 = client.get(f"{base}/verdict_block6.json?lens={lens}").json()
        b8 = client.get(f"{base}/verdict_block8.json?lens={lens}").json()
        b9 = client.get(f"{base}/verdict_block9.json?lens={lens}").json()
        # block 6's shape with MicroGridsPy's sizes, charts and NPC by line
        assert b6["engine"].startswith("MicroGridsPy 2.1")
        assert b6["sizes"]["pv_kwp"]["value"] == pytest.approx(mg["sizes"]["pv_kwp"]["value"])
        assert len(b6["monthly_mix_kwh"]["load"]) == 12 and len(b6["first_week"]["load"]) == 168
        assert "sensitivities" not in b6
        # its NPC by line under the preview's names, costed as block 6 costs the preview's
        pb6 = client.get(f"/api/runs/{run_id}/blocks/block6?lens={lens}").json()
        assert set(b6["npc"]) == set(pb6["npc"])
        # Supply's selected figures are this file once it is ready, at their own address,
        # named detailed; block 6's address keeps the preview's
        selected = client.get(f"/api/runs/{run_id}/supply/selected?lens={lens}").json()
        assert selected["supply"]["engine"] == "detailed"
        assert selected["supply"]["source"] == f"block6_mgpy@{lens}"
        assert {k: x for k, x in selected.items() if k in b6} == b6
        assert not str(pb6.get("engine") or "").startswith("MicroGridsPy")
        assert b6["npc"]["total"]["value"] == pytest.approx(mg["costed"]["npc_usd"], abs=0.01)
        assert b6["sizes"]["battery_inverter_kw"]["value"] == pytest.approx(
            mg["costed"]["battery_inverter"]["kw"], abs=1e-4
        )
        # blocks 8 and 9 in full, the point's figures the comparison reports
        assert b8["headlines"]["capex_total"]["value"] == pytest.approx(
            v["mgpy"]["costs"]["capex_usd"]
        )
        assert b9["tariffs"]["cost_reflective"]["tariff_usd_kwh"] == pytest.approx(
            v["mgpy"]["cost_reflective_usd_kwh"], abs=1e-4
        )
        assert b9.get("subsidies") and b9.get("operating_models")
        table = client.get(
            f"/api/runs/{run_id}/blocks/block6_mgpy@{lens}/table/verdict_block9_annual"
        ).json()
        assert table["rows"] > 0
        # the loop's words: no cost figure of any point or pass copied in
        aff = client.get(f"/api/runs/{run_id}/blocks/affordability?lens={lens}").json()
        least = aff.get("least_subsidy") or {}
        points = [aff["at_offer"], aff.get("fixed_point"), least.get("at")]
        figures = {
            f"{x:.3f}"
            for p in [*points, *aff["passes"], *(least.get("scan") or [])]
            for k in ("cost_reflective_usd_kwh", "gap_usd_kwh", "subsidy_pv_per_connection_usd")
            if isinstance(x := (p or {}).get(k), float) and abs(x) > 1e-3
        }
        words = " ".join([aff.get("verdict") or "", aff.get("message") or "", *aff["notes"]])
        assert figures and not [f for f in figures if f in words], words
        # the sentence, composed from the verdict's point on MicroGridsPy's sizing
        view = client.get(f"/api/runs/{run_id}/verdict").json()["lenses"][lens]
        # with the second line merged in from its own step: its tariff and place, none of the
        # preview's figures
        rg = client.get(f"/api/runs/{run_id}/blocks/affordability_range?lens={lens}")
        merged = with_range(aff, rg.json() if rg.status_code == 200 else None)
        assert view["outcome"]["text"] == statement_text(merged.get("statement"), v["mgpy"])
    assert client.get(f"/api/runs/{run_id}/blocks/block6_mgpy/file/../x.json").status_code == 404


def test_its_settings_are_in_the_drawer_and_re_run_it_alone(run: tuple[TestClient, str]) -> None:
    client, run_id = run
    rows = {r["key"]: r for r in client.get(f"/api/runs/{run_id}/assumptions").json()["rows"]}
    milp = rows["mgpy.milp"]
    assert milp["page"] == "supply" and milp["feeds"] == ["block6_mgpy"]
    assert milp["recomputes"] == ["block6_mgpy"]
    assert (
        rows["mgpy.representative_days"]["value"] == 4
        and rows["mgpy.representative_days"]["edited"]
    )


def test_a_failed_solve_is_shown_and_tried_again(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A solve that fails (its safety limit, a lost container) is the run's output, with
    its message on the page, and never answers a later run from the cache."""
    from gisele.api import mgpy_run

    client, run_id = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site_id = client.get(f"/api/runs/{run_id}").json()["run"]["site_id"]
    params = {"assumptions": {**SMALL, "mgpy.safety_limit_s": 600.0}}

    def broken(how: dict[str, object]) -> object:
        def run(pl: dict[str, object]) -> dict[str, object]:
            raise TimeoutError("the solve ran out of time")

        return run

    monkeypatch.setattr(mgpy_run, "solver", broken)
    first = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, first)
    rows = {b["block"]: b for b in client.get(f"/api/runs/{first}").json()["blocks"]}
    assert rows["block6_mgpy@planner"]["status"] == "done"
    out = client.get(f"/api/runs/{first}/blocks/block6_mgpy").json()
    assert out["status"] == "failed" and "ran out of time" in out["message"]
    # the preview's values stay, tagged preview, with the reason (the preview-first design)
    lv = client.get(f"/api/runs/{first}/verdict").json()["lenses"]["planner"]
    assert lv["engine"] == "preview" and lv["sizing"]["status"] == "failed"
    assert lv["note"].startswith("preview sizing, MicroGridsPy failed: ")
    assert "ran out of time" in lv["note"]
    assert lv["figures"] and {f["engine"] for f in lv["figures"]} == {"preview"}
    # everything before it answered from the cache: only MicroGridsPy's key moved
    assert rows["affordability@planner"]["status"] == "cached"
    monkeypatch.undo()
    again = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, again)
    rows = {b["block"]: b for b in client.get(f"/api/runs/{again}").json()["blocks"]}
    assert rows["block6_mgpy@planner"]["status"] == "done"
    out = client.get(f"/api/runs/{again}/blocks/block6_mgpy").json()
    assert out["status"] == "computed", out.get("message")


def test_a_failed_pass_is_shown_and_tried_again(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass that fails leaves the first comparison standing for its run, and the step's output is
    never stored: the next run with the same key tries the pass again, as it tries a failed first
    solve."""
    from gisele.api import mgpy_run

    client, run_id = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site_id = client.get(f"/api/runs/{run_id}").json()["run"]["site_id"]
    params = {"assumptions": {**SMALL, "mgpy.safety_limit_s": 601.0}}

    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError("the pass's container was lost")

    monkeypatch.setattr(mgpy_run, "pass_needed", lambda first: True)
    monkeypatch.setattr(mgpy_run, "mgpy_pass", broken)
    first = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, first)
    rows = {b["block"]: b for b in client.get(f"/api/runs/{first}").json()["blocks"]}
    assert rows["block6_mgpy@planner"]["status"] == "done"
    out = client.get(f"/api/runs/{first}/blocks/block6_mgpy").json()
    assert out["status"] == "computed", out.get("message")
    done = out["verdict"]["outcome"]["pass"]
    assert done["status"] == "failed" and "container was lost" in done["message"]
    # the failed pass's output was never stored, so the next run with the same key runs the step
    # again; here the pass is not needed, so it does not run (so its answer is fixed for this check)
    monkeypatch.undo()
    monkeypatch.setattr(mgpy_run, "pass_needed", lambda first: False)
    again = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, again)
    rows = {b["block"]: b for b in client.get(f"/api/runs/{again}").json()["blocks"]}
    assert rows["block6_mgpy@planner"]["status"] == "done"
    assert rows["affordability@planner"]["status"] == "cached"
    out = client.get(f"/api/runs/{again}/blocks/block6_mgpy").json()
    assert out["status"] == "computed", out.get("message")
    assert "pass" not in (out["verdict"].get("outcome") or {})


def test_a_batch_run_re_runs_its_loop_on_micro_gridspy_when_the_outcome_turns(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Batch keeps the preview's loop and waits for MicroGridsPy's re-cost. When the re-cost turns
    the outcome, the orchestrator re-runs that site's loop on MicroGridsPy by itself, logged with
    both outcomes; the re-run sizes everything on MicroGridsPy and never re-runs again. The turn is
    forced here; fixed-offer mode keeps the test to the runs' own solves."""
    from gisele.api import mgpy_run

    client, run_id = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site_id = client.get(f"/api/runs/{run_id}").json()["run"]["site_id"]
    real = mgpy_run.recost

    def turned(*args: object, **kwargs: object) -> tuple[dict[str, object], dict[str, bytes]]:
        out, files = real(*args, **kwargs)  # type: ignore[arg-type]
        out["outcome"] = {**out["outcome"], "mgpy": "meets", "flips": True}
        out["rerun"] = {"supply_engine": "mgpy"}
        return out, files

    monkeypatch.setattr(mgpy_run, "recost", turned)
    params = {
        "assumptions": {**SMALL, **SOURCES_OFF, "catalogue.mode": "current_v5_0147"},
        "batch": True,
        "mode": "fixed_offer",
    }
    first = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, first)
    head = client.get(f"/api/runs/{first}").json()
    rows = {b["block"]: b for b in head["blocks"]}
    # the batch run sized on the preview and waited for MicroGridsPy on both lenses
    b6 = client.get(f"/api/runs/{first}/blocks/block6").json()
    assert not b6.get("engine") and rows["block6_mgpy@investor"]["status"] == "done"
    again = head["run"]["moved_to"]
    assert again, "the turned outcome did not re-run the loop on MicroGridsPy"
    manifest = client.get(f"/api/runs/{first}/manifest").json()
    log = manifest["loop_rerun_on_mgpy"]
    assert log["event"] == "loop re-run on MicroGridsPy" and log["run_id"] == again
    for lens in graph.LENSES:
        o = log["outcomes"][lens]
        assert o["flips"] and o["mgpy"] == "meets" and o["preview"] in ("meets", "does not meet")
    wait_finished(orch, again)
    status = client.get(f"/api/runs/{again}").json()
    assert status["run"]["params"]["supply_engine"] == "mgpy"
    assert status["run"]["params"]["loop_rerun"]["from_run_id"] == first
    assert not status["run"].get("moved_to"), "the re-run on MicroGridsPy re-ran again"
    for lens in graph.LENSES:
        b6 = client.get(f"/api/runs/{again}/blocks/block6?lens={lens}").json()
        assert b6["status"] == "computed" and b6["engine"].startswith("MicroGridsPy 2.1")
        # sized on MicroGridsPy itself: the selected figures are block 6's, named detailed
        selected = client.get(f"/api/runs/{again}/supply/selected?lens={lens}").json()
        assert selected["supply"]["engine"] == "detailed" and selected["sizes"] == b6["sizes"]
        b9 = client.get(f"/api/runs/{again}/blocks/block9?lens={lens}").json()
        assert b9["status"] == "computed", b9.get("message")
        mg = client.get(f"/api/runs/{again}/blocks/block6_mgpy?lens={lens}").json()
        assert mg["status"] == "computed" and mg["verdict"]["status"] == "engine"
        # no second solve: the verdict's supply is the run's own
        assert mg["sizes"]["pv_kwp"]["value"] == pytest.approx(
            b6["sizes"]["pv_kwp"]["value"], abs=1e-3
        )
        lv = client.get(f"/api/runs/{again}/verdict").json()["lenses"][lens]
        assert lv["engine"] == "MicroGridsPy" and lv["note"] == "MicroGridsPy"
        assert {f["engine"] for f in lv["figures"]} == {"MicroGridsPy"}
    view = client.get(f"/api/runs/{first}/verdict").json()
    assert view["continued_in"] == again
    # on MicroGridsPy its settings re-run the sizing, not MicroGridsPy's step alone
    drawer = {r["key"]: r for r in client.get(f"/api/runs/{again}/assumptions").json()["rows"]}
    assert "block6" in drawer["mgpy.milp"]["feeds"]
    assert "block9" in drawer["mgpy.milp"]["recomputes"]


def test_a_batch_run_starts_no_re_run_the_verdict_withholds(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api import mgpy_run

    client, run_id = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site_id = client.get(f"/api/runs/{run_id}").json()["run"]["site_id"]
    real = mgpy_run.recost

    def withheld(*args: object, **kwargs: object) -> tuple[dict[str, object], dict[str, bytes]]:
        out, files = real(*args, **kwargs)  # type: ignore[arg-type]
        out["outcome"] = {**out["outcome"], "mgpy": "meets", "flips": True}
        out["rerun"] = None
        out["rerun_note"] = mgpy_run.SOURCES_NO_RERUN
        return out, files

    monkeypatch.setattr(mgpy_run, "recost", withheld)
    # one MicroGridsPy setting apart from the turned test's run, so its re-cost is not read
    # back from the step cache that run filled
    params = {
        "assumptions": {
            **SMALL,
            **SOURCES_OFF,
            "mgpy.reduced_year_days": 6,
            "catalogue.mode": "current_v5_0147",
        },
        "batch": True,
        "mode": "fixed_offer",
    }
    first = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, first)
    head = client.get(f"/api/runs/{first}").json()
    assert not head["run"].get("moved_to"), "a withheld re-run was started"
    # the manifest always carries the key; it stays empty when nothing re-ran
    assert client.get(f"/api/runs/{first}/manifest").json().get("loop_rerun_on_mgpy") is None


def test_the_verdict_offers_a_re_run_only_with_no_source_in_the_run() -> None:
    """The offer itself: none unless the outcome turns; with a held hydro scheme the hydro
    reason; with wind or biomass the plain sentence the page shows; otherwise the engine."""
    from types import SimpleNamespace

    from gisele.api.mgpy_run import HYDRO_NO_RERUN, SOURCES_NO_RERUN, rerun_offer

    held_sources = {"mgpy.sources": "held"}
    bare = SimpleNamespace(hydro=None, wind=None, biomass=None, assumptions=held_sources)
    assert rerun_offer(bare, False) == {"rerun": None}
    assert rerun_offer(bare, True) == {"rerun": {"supply_engine": "mgpy"}}
    for k in ("wind", "biomass"):
        held = SimpleNamespace(**{**vars(bare), k: object()})
        assert rerun_offer(held, True) == {"rerun": None, "rerun_note": SOURCES_NO_RERUN}
    hydro = SimpleNamespace(**{**vars(bare), "hydro": object(), "wind": object()})
    assert rerun_offer(hydro, True) == {"rerun": None, "rerun_note": HYDRO_NO_RERUN}
    assert "block" not in SOURCES_NO_RERUN and "MicroGridsPy" not in SOURCES_NO_RERUN


def test_the_hydro_reason_names_its_condition_a_scheme_the_run_holds() -> None:
    """The offer is withheld when the run holds a hydro scheme (`inp.hydro`), not when the hydro
    reading is on: the reading is on in every run by default, and a run with no scheme is
    offered the re-run. The reason says so, in the page's plain words."""
    from types import SimpleNamespace

    from gisele.api.mgpy_run import HYDRO_NO_RERUN, READINGS_OFF, rerun_offer

    bare = SimpleNamespace(hydro=None, wind=None, biomass=None)
    offer = {"supply_engine": "mgpy", "assumptions": dict(READINGS_OFF)}
    assert rerun_offer(bare, True) == {"rerun": offer}
    assert "holds a hydro scheme" in HYDRO_NO_RERUN
    assert "reading" not in HYDRO_NO_RERUN
    assert "block" not in HYDRO_NO_RERUN and "LP" not in HYDRO_NO_RERUN


def test_on_the_prices_the_app_ships_a_batch_run_re_runs_its_loop_on_micro_gridspy(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """At these prices block 7 weighs the other plots and recommends none (on the planner lens no
    plot costs less; on the investor's, plot 3 saves 0.4%, short of the 2% a move needs), so no move
    comes first, and the turned outcome re-runs the loop on MicroGridsPy straight away, once."""
    from gisele.api import mgpy_run

    client, run_id = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site_id = client.get(f"/api/runs/{run_id}").json()["run"]["site_id"]
    real = mgpy_run.recost

    def turned(*args: object, **kwargs: object) -> tuple[dict[str, object], dict[str, bytes]]:
        out, files = real(*args, **kwargs)  # type: ignore[arg-type]
        out["outcome"] = {**out["outcome"], "mgpy": "meets", "flips": True}
        out["rerun"] = {"supply_engine": "mgpy"}
        return out, files

    monkeypatch.setattr(mgpy_run, "recost", turned)
    # the sources named off, as in the test above
    params = {"assumptions": {**SMALL, **SOURCES_OFF}, "batch": True, "mode": "fixed_offer"}
    first = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    wait_finished(orch, first)
    for lens in graph.LENSES:
        plots = client.get(f"/api/runs/{first}/blocks/block7_plots?lens={lens}").json()
        assert plots["status"] == "considered" and plots["recommended_plot"] is None, lens
    again = client.get(f"/api/runs/{first}").json()["run"]["moved_to"]
    assert again, "the turned outcome did not re-run the loop on MicroGridsPy"
    log = client.get(f"/api/runs/{first}/manifest").json()["loop_rerun_on_mgpy"]
    assert log["event"] == "loop re-run on MicroGridsPy" and log["run_id"] == again
    for lens in graph.LENSES:
        o = log["outcomes"][lens]
        assert o["flips"] and o["mgpy"] == "meets" and o["preview"] in ("meets", "does not meet")
    wait_finished(orch, again)
    status = client.get(f"/api/runs/{again}").json()
    p = status["run"]["params"]
    assert p["supply_engine"] == "mgpy" and p["loop_rerun"]["from_run_id"] == first
    assert not p.get("power_house_move")
    assert not status["run"].get("moved_to"), "the re-run on MicroGridsPy re-ran again"
    for lens in graph.LENSES:
        b6 = client.get(f"/api/runs/{again}/blocks/block6?lens={lens}").json()
        assert b6["status"] == "computed" and b6["engine"].startswith("MicroGridsPy 2.1")
        b9 = client.get(f"/api/runs/{again}/blocks/block9?lens={lens}").json()
        assert b9["status"] == "computed", b9.get("message")
        lv = client.get(f"/api/runs/{again}/verdict").json()["lenses"][lens]
        assert lv["engine"] == "MicroGridsPy"
        assert {f["engine"] for f in lv["figures"]} == {"MicroGridsPy"}
    assert client.get(f"/api/runs/{first}/verdict").json()["continued_in"] == again
