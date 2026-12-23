"""The verdict as the report and the CSV export read it: the preview's figures until MicroGridsPy is
done, tagged preview, with "preview sizing, MicroGridsPy pending" on every row; MicroGridsPy's once
done; the preview kept on a failure with its reason; a run saved before the design unchanged; a
batch run on MicroGridsPy alone."""

from __future__ import annotations

import csv
import io
from typing import Any

from gisele.api import verdict as vd
from gisele.api.mgpy_run import compare, covered

NEW = {"supply_engine": "preview", "mode": "cost_reflective"}
POINT = {
    "tariff_usd_kwh": 0.5,
    "cost_reflective_usd_kwh": 0.62,
    "lifetime_cost_usd": 150000.0,
    "supply": {"pv_kwp": 40.0, "battery_kwh": 120.0, "genset_kw": 10.0, "npc_usd": 140000.0},
    "costs": {"capex_usd": 90000.0, "cost_per_connection_usd": 900.0},
    "gap": {"capital": {"per_connection_usd": 400.0}},
}
AFF = {
    "status": "never_meet",
    "reason": "above_ceiling",
    "verdict": "Price and uptake never meet.",
    "at_offer": POINT,
    "least_gap": None,
    "verdict_supply": {"kind": "offer", "tariff_usd_kwh": 0.5, "rule": "the offer", "on": "run"},
}


def _mg(**over: Any) -> dict[str, Any]:
    mg = {
        **POINT,
        "supply": {**POINT["supply"], "pv_kwp": 44.0, "npc_usd": 150000.0},  # type: ignore[dict-item]
    }
    rows = compare(POINT, mg)
    verdict = {
        "status": "computed",
        "rows": rows,
        "banner": any(r["over_banner_share"] for r in rows),
        "banner_share": 0.03,
        "statement": "MicroGridsPy's sizing moves net present cost of the supply.",
        "outcome": {"preview": "does not meet", "mgpy": "does not meet", "flips": False},
        "rerun": None,
    }
    return {"status": "computed", "verdict": verdict, **over}


def _row(status: str, **extra: Any) -> dict[str, Any]:
    return {"block": "block6_mgpy@planner", "status": status, **extra}


def test_before_micro_gridspy_the_figures_are_the_previews_and_say_pending() -> None:
    for status in ("pending", "running"):
        v = vd.lens_view(NEW, AFF, _row(status), None)
        assert v["note"] == vd.PENDING == "preview sizing, MicroGridsPy pending"
        assert v["engine"] == "preview" and not v["banner"]
        figs = {f["key"]: f for f in v["figures"]}
        assert figs["npc_usd"]["value"] == 140000.0 and figs["npc_usd"]["engine"] == "preview"
        assert figs["pv_kwp"]["value"] == 40.0 and figs["pv_kwp"]["mgpy"] is None
        assert v["outcome"]["status"] == "never_meet" and v["outcome"]["kind"] == "offer"
    assert vd.lens_view(NEW, AFF, _row("pending"), None)["sizing"]["status"] == "waiting"


def test_once_done_its_numbers_replace_the_previews_with_both_kept() -> None:
    v = vd.lens_view(NEW, AFF, _row("done", duration_ms=150000), _mg())
    assert v["engine"] == "MicroGridsPy" and v["note"] == "MicroGridsPy"
    assert v["sizing"]["status"] == "done" and v["sizing"]["duration_ms"] == 150000
    figs = {f["key"]: f for f in v["figures"]}
    npc = figs["npc_usd"]
    assert npc["value"] == 150000.0 and npc["preview"] == 140000.0 and npc["mgpy"] == 150000.0
    assert npc["engine"] == "MicroGridsPy" and npc["change"] == round(10000 / 140000, 5)
    # NPC moved by 7%, beyond the banner's 3%: the banner shows
    assert npc["over_banner_share"] and v["banner"]
    # PV is shown but never raises the banner by itself
    assert figs["pv_kwp"]["change"] == 0.1 and not figs["pv_kwp"]["over_banner_share"]


def test_a_failure_keeps_the_preview_with_its_reason() -> None:
    row = _row("done")
    failed = {"status": "failed", "message": "MicroGridsPy could not solve: TimeoutError"}
    v = vd.lens_view(NEW, AFF, row, failed)
    assert v["sizing"]["status"] == "failed" and v["engine"] == "preview"
    assert v["note"].startswith("preview sizing, MicroGridsPy failed: MicroGridsPy could not")
    assert {f["engine"] for f in v["figures"]} == {"preview"}
    step_failed = vd.lens_view(NEW, AFF, _row("failed", error="lost the container"), None)
    assert step_failed["note"] == "preview sizing, MicroGridsPy failed: lost the container"
    costing = _mg()
    costing["verdict"] = {"status": "failed", "message": "the verdict's point could not be costed"}
    assert vd.lens_view(NEW, AFF, row, costing)["sizing"]["status"] == "failed"


def test_a_run_saved_before_the_design_reads_unchanged() -> None:
    old = {"mode": "cost_reflective", "lens": "public"}
    v = vd.lens_view(old, AFF, None, None)
    assert v["sizing"]["status"] == "absent" and v["engine"] == "preview"
    assert v["note"] == vd.OLD
    assert {f["key"]: f["value"] for f in v["figures"]}["npc_usd"] == 140000.0


def test_a_batch_run_shows_the_preview_until_micro_gridspy_is_done() -> None:
    """Batch keeps the preview's loop and waits for MicroGridsPy's re-cost: its verdict reads as a
    single site's."""
    batch = {**NEW, "batch": True}
    assert vd.lens_view(batch, AFF, _row("running"), None)["note"] == vd.PENDING
    assert vd.lens_view(batch, AFF, _row("done"), _mg())["engine"] == "MicroGridsPy"


def test_the_loop_re_run_on_micro_gridspy_is_micro_gridspy_alone() -> None:
    params = {**NEW, "supply_engine": "mgpy"}
    v = vd.lens_view(params, AFF, _row("done"), {"status": "computed"})
    assert v["engine"] == "MicroGridsPy" and v["note"] == "MicroGridsPy"
    figs = {f["key"]: f for f in v["figures"]}
    assert figs["npc_usd"]["mgpy"] == 140000.0 and figs["npc_usd"]["preview"] is None


def test_the_csv_names_its_sizing_on_every_row() -> None:
    run = {"run_id": "r1", "params": NEW}
    blocks = [
        {"block": "affordability@planner", "status": "done"},
        {"block": "affordability@investor", "status": "done"},
        {"block": "block6_mgpy@planner", "status": "running"},
        {"block": "block6_mgpy@investor", "status": "done"},
    ]
    outputs = {"affordability@planner": AFF, "affordability@investor": AFF}
    outputs["block6_mgpy@investor"] = _mg()
    view = vd.view(run, blocks, outputs.get, ["planner", "investor"], True)
    rows = list(csv.DictReader(io.StringIO(vd.to_csv(view))))
    assert list(rows[0]) == vd.HEADER
    # the run's commit and its steps' versions close every row
    assert vd.HEADER == [
        "lens",
        "key",
        "quantity",
        "value",
        "unit",
        "engine",
        "preview",
        "micro_grids_py",
        "change",
        "sizing",
        "code_sha",
        "step_versions",
    ]
    assert {(r["code_sha"], r["step_versions"]) for r in rows} == {("", "")}  # neither given
    planner = [r for r in rows if r["lens"] == "planner"]
    investor = [r for r in rows if r["lens"] == "investor"]
    assert {r["sizing"] for r in planner} == {"preview sizing, MicroGridsPy pending"}
    assert {r["sizing"] for r in investor} == {"MicroGridsPy"}
    npc = {r["lens"]: r for r in rows if r["key"] == "npc_usd"}
    assert npc["planner"]["value"] == "140000" and npc["planner"]["engine"] == "preview"
    assert npc["investor"]["value"] == "150000" and npc["investor"]["engine"] == "MicroGridsPy"
    assert planner[0]["key"] == "outcome" and planner[0]["value"] == "never_meet"


def test_the_outcome_rule() -> None:
    # the loop's fixed point meets; never meeting meets only where every tariff covers cost
    assert covered("fixed_point", None, 0.9, 0.5, 0.01)
    assert covered("never_meet", "below_floor", 0.1, 0.2, 0.01)
    assert not covered("never_meet", "above_ceiling", 0.4, 0.5, 0.01)
    # on MicroGridsPy's side, whether its system's need is covered at the tariff
    assert covered(None, None, 0.505, 0.5, 0.01) and not covered(None, None, 0.52, 0.5, 0.01)


FLOOR_FAIL = {
    "status": "fail",
    "imposed": False,
    "switch": True,
    "shortfall_kw": 14.14,
    "worst_step": 4,
    "steps": [
        {
            "step": 3,
            "from_year": 11,
            "to_year": 15,
            "floor_kw": 178.776,
            "floor_year": 15,
            "firm_kw": 184.334,
            "shortfall_kw": 0.0,
            "meets": True,
        },
        {
            "step": 4,
            "from_year": 16,
            "to_year": 20,
            "floor_kw": 198.474,
            "floor_year": 20,
            "firm_kw": 184.334,
            "shortfall_kw": 14.14,
            "meets": False,
        },
    ],
}


def test_a_failed_power_check_is_said_in_the_verdict_and_its_csv() -> None:
    v = vd.lens_view(NEW, AFF, _row("done"), _mg(power_floor=FLOOR_FAIL))
    [c] = v["checks"]
    assert c["status"] == "fail" and c["shortfall_kw"] == 14.14 and c["steps"] == [4]
    assert c["text"] == (
        "Power check failed: MicroGridsPy's plant falls 14.1 kW short of the power floor in "
        "years 16 to 20. Its battery inverter and generators carry 184.3 kW against a floor of "
        "198.5 kW, the largest night-time load of year 20. The quick sizing holds this floor; "
        "MicroGridsPy's sizing is only checked against it, so in those years this plant may "
        "not carry its night-time peak."
    )
    rows = list(csv.DictReader(io.StringIO(vd.to_csv({"lenses": {"planner": v}}))))
    by = {r["key"]: r for r in rows}
    assert by["power_check"]["value"] == c["text"]
    assert (
        by["power_check_shortfall_kw"]["value"] == "14.14"
        and by["power_check_shortfall_kw"]["unit"] == "kW"
    )


def test_a_passed_or_unchecked_power_check() -> None:
    ok = {
        **FLOOR_FAIL,
        "status": "pass",
        "shortfall_kw": 0.0,
        "worst_step": None,
        "steps": [{**s, "meets": True, "shortfall_kw": 0.0} for s in FLOOR_FAIL["steps"]],
    }  # type: ignore[attr-defined]
    [c] = vd.lens_view(NEW, AFF, _row("done"), _mg(power_floor=ok))["checks"]
    assert c["status"] == "pass" and c["text"].startswith("Power check passed: ")
    assert "up to 198.5 kW" in c["text"]
    assert vd.lens_view(NEW, AFF, _row("done"), _mg())["checks"] == []
    assert (
        vd.lens_view(NEW, AFF, _row("done"), _mg(power_floor={"status": "not checked"}))["checks"]
        == []
    )
    # before MicroGridsPy is the verdict's, its check is not the verdict's either
    assert vd.lens_view(NEW, AFF, _row("running"), None)["checks"] == []
    rows = list(
        csv.DictReader(
            io.StringIO(
                vd.to_csv({"lenses": {"planner": vd.lens_view(NEW, AFF, _row("done"), _mg())}})
            )
        )
    )
    assert not [r for r in rows if r["key"].startswith("power_check")]
