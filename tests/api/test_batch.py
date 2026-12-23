"""Block 13's batches on the API side: batch runs do not clutter the tool (off Home and the run
list, one delete removes them), the portfolio table's rows, and a site clears only against a
threshold."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import portfolio as pf
from gisele.api import rwi_credit
from gisele.api.app import create_app
from gisele.api.registry import Registry
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SQUARE = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}


def _site(reg: Registry, site_id: str, batch_id: str | None) -> None:
    reg.upsert_site(
        site_id, f"h_{site_id}", site_id, "draw", "MOZ", None, 0.0, 1.0, SQUARE, {}, batch_id
    )


def _run(reg: Registry, run_id: str, site_id: str, batch_id: str | None) -> None:
    reg.create_run(run_id, site_id, f"k_{run_id}", "test", "c", "g", 1, {}, "f", batch_id=batch_id)
    reg.upsert_block(run_id, "block1", "done")


def _header(text: str) -> str:
    """The CSV's column line, after its comment lines."""
    return rwi_credit.without_comments(text).splitlines()[0]


def test_a_batch_stays_off_home_and_the_run_list_and_one_call_deletes_it(tmp_path: Path) -> None:
    reg = Registry.local(tmp_path / "r.db")
    _site(reg, "s_mine", None)
    _run(reg, "r_mine", "s_mine", None)
    for k in (1, 2):
        _site(reg, f"s_b1_{k}", "b_one_111111")
        _run(reg, f"r_b1_{k}", f"s_b1_{k}", "b_one_111111")
    _site(reg, "s_b2", "b_two_222222")
    _run(reg, "r_b2", "s_b2", "b_two_222222")
    # a run outside the batches on a batch's site keeps that site when the batch goes
    _run(reg, "r_rerun", "s_b2", None)

    assert [s["site_id"] for s in reg.list_studies()] == ["s_mine"]
    assert {r["run_id"] for r in reg.list_runs()} == {"r_mine", "r_rerun"}
    batches = {b["batch_id"]: b for b in reg.list_batches()}
    assert batches["b_one_111111"]["runs"] == 2 and batches["b_two_222222"]["runs"] == 1
    assert [r["run_id"] for r in reg.batch_runs("b_one_111111")] == ["r_b1_1", "r_b1_2"]
    assert reg.get_run("r_b1_1")["batch_id"] == "b_one_111111"

    out = reg.delete_batch("b_one_111111")
    assert sorted(out["runs"]) == ["r_b1_1", "r_b1_2"] and out["sites"] == 2
    assert reg.get_run("r_b1_1") is None and reg.get_blocks("r_b1_1") == []
    assert reg.get_site("s_b1_1") is None

    out = reg.delete_batch(None)  # every batch
    assert out["runs"] == ["r_b2"] and out["sites"] == 0 and out["sites_kept"] == 1
    assert reg.list_batches() == []
    assert reg.get_run("r_mine") is not None and reg.get_run("r_rerun") is not None


def test_a_batch_carries_its_sites_country(tmp_path: Path) -> None:
    """A batch's country shows in the list, read from its sites; a batch whose sites disagree has
    none."""
    reg = Registry.local(tmp_path / "r.db")
    for k, iso3 in ((1, "UGA"), (2, "UGA")):
        reg.upsert_site(
            f"s_u{k}", f"h_u{k}", f"u{k}", "draw", iso3, None, 0.0, 1.0, SQUARE, {}, "b_x_uga"
        )
        _run(reg, f"r_u{k}", f"s_u{k}", "b_x_uga")
    _site(reg, "s_m1", "b_x_mix")
    _run(reg, "r_m1", "s_m1", "b_x_mix")
    reg.upsert_site("s_m2", "h_m2", "m2", "draw", "KEN", None, 0.0, 1.0, SQUARE, {}, "b_x_mix")
    _run(reg, "r_m2", "s_m2", "b_x_mix")
    batches = {b["batch_id"]: b for b in reg.list_batches()}
    assert batches["b_x_uga"]["iso3"] == "UGA" and batches["b_x_uga"]["runs"] == 2
    assert batches["b_x_mix"]["iso3"] is None
    assert set(batches["b_x_uga"]) == {
        "batch_id",
        "runs",
        "done",
        "failed",
        "created_at",
        "updated_at",
        "iso3",
    }


def _view(gap: float, status: str = "never_meet") -> dict[str, Any]:
    figs = [
        {"key": "gap_per_connection_usd", "value": gap},
        {"key": "subsidy_pv_per_connection_usd", "value": gap * 1.1},
        {"key": "capex_usd", "value": 100000.0},
        {"key": "cost_per_connection_usd", "value": 2000.0},
        {"key": "lcoe_usd_kwh", "value": 0.3},
    ]
    lens = {
        "engine": "MicroGridsPy",
        "outcome": {"status": status, "kind": "least_subsidy", "tariff_usd_kwh": 0.21},
        "figures": figs,
    }
    return {"lenses": {"planner": lens, "investor": lens}}


OUTPUTS = {
    "block2": {"summary": {"buildings": {"value": 400}, "households": {"value": 120}}},
    "block3": {
        "bundles": {
            "central": {
                "connected_households": {"value": 60},
                "connection_share": {"value": 0.5},
            }
        }
    },
    "block9@planner": {
        "portfolio_row": {
            "winner": "minigrid",
            "grid_per_connection_usd": 4000,
            "minigrid_per_connection_usd": 2000,
            "shs_per_household_usd": 490,
        }
    },
    # each lens's point at the affordable tariff: the planner's loop also met at a high tariff,
    # where the verdict's subsidy is near nothing
    "affordability@planner": {
        "status": "fixed_point",
        "at_affordable": {
            "tariff_usd_kwh": 0.16,
            "subsidy_pv_per_connection_usd": 420.0,
            "connections_year5": 60,
            "costs": {"cost_per_connection_usd": 1800.0},
            "gap": {"capital": {"per_connection_usd": 1500.0}},
        },
        "fixed_point": {"tariff_usd_kwh": 1.045},
    },
    "affordability@investor": {
        "status": "never_meet",
        "at_affordable": {"tariff_usd_kwh": 0.16, "subsidy_pv_per_connection_usd": 700.0},
        "fixed_point": None,
    },
}

SITE = {"n": 3, "dre_id": "kgbstdefm6", "name": "Hilltop", "province": "Nampula", "buildings": 137}


def test_a_row_never_clears_a_mozambique_site_without_a_threshold() -> None:
    th = pf.threshold_default("MOZ")
    assert th["value"] is None and th["label"] == "no threshold on record"
    assert "not on record" in th["basis"] or "no per-connection rate" in th["basis"]
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"], "wall_s": 300.0}
    r = pf.row(SITE, log, _view(250.0), OUTPUTS.get, th["value"])
    for lens in pf.LENSES:
        assert r[f"clears@{lens}"] == "no threshold on record"
        # the verdict's own figures stay in the row (and the CSV)
        assert r[f"gap_per_connection_usd@{lens}"] == 250.0
        assert r[f"subsidy_pv_per_connection_usd@{lens}"] == pytest.approx(275.0)
    assert r["households"] == 120 and r["connected_p50"] == 60
    assert r["winner@planner"] == "minigrid" and r["grid_per_connection_usd@planner"] == 4000
    # with a threshold the user enters, it clears or not, on the affordable basis
    assert pf.row(SITE, log, _view(250.0), OUTPUTS.get, 500.0)["clears@planner"] is True
    assert pf.row(SITE, log, _view(250.0), OUTPUTS.get, 300.0)["clears@planner"] is False


def test_every_site_is_read_at_its_affordable_tariff() -> None:
    assert pf.COMPARED == "grant_at_affordable_usd" and pf.SHORTFALL == "subsidy_at_affordable_usd"
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"]}
    r = pf.row(SITE, log, _view(2.0, "fixed_point"), OUTPUTS.get, None)
    assert r["subsidy_pv_per_connection_usd@planner"] == pytest.approx(2.2)  # the verdict's
    assert r["subsidy_at_affordable_usd@planner"] == 420.0
    assert r["grant_at_affordable_usd@planner"] is None and r["before_grant@planner"] is True
    assert pf.row_figure(r, "planner") == 420.0
    assert r["affordable_tariff_usd_kwh@planner"] == 0.16
    assert r["fixed_point_tariff_usd_kwh@planner"] == 1.045
    assert r["fixed_point_tariff_usd_kwh@investor"] is None
    assert r["connections_at_affordable@planner"] == 60
    assert r["capital_gap_at_affordable_usd@planner"] == 1500.0
    assert r["cost_per_connection_at_affordable_usd@planner"] == 1800.0
    assert r["vs_references@planner"] == "USD 350 to 600"  # 420, not the verdict's 2.2
    assert r["vs_references@investor"] == "above USD 600"
    # a flag, never the winner: kits at USD 490 a household under USD 2,000 a connection
    assert r["shs_below_minigrid@planner"] is True and r["winner@planner"] == "minigrid"
    assert r["minigrid_per_connection_usd@planner"] == 2000
    assert r["shs_below_minigrid@investor"] is None  # no comparison stored
    assert pf.at_affordable(None)["subsidy_at_affordable_usd"] is None


def test_each_lens_carries_the_affordable_basis_as_a_word() -> None:
    """None where the step has none."""
    assert pf.AFFORDABLE_COLUMNS[-1] == "affordable_basis"
    assert "affordable_basis@planner" in pf.columns() and pf.VERSION == 7
    outs = json.loads(json.dumps(OUTPUTS))
    outs["affordability@planner"]["at_affordable"]["basis"] = "take_up"
    outs["affordability@investor"] = {
        "at_affordable": {"tariff_usd_kwh": 0.2, "basis": "consumption"}
    }
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"]}
    r = pf.row(SITE, log, _view(250.0), outs.get, None)
    assert r["affordable_basis@planner"] == "take_up"
    assert r["affordable_basis@investor"] == "consumption"
    assert r["subsidy_at_affordable_usd@planner"] == 420.0  # the figure stays as stored
    # a step without the key, an empty or a non-word basis, and no step at all read None
    assert pf.row(SITE, log, _view(250.0), OUTPUTS.get, None)["affordable_basis@planner"] is None
    for basis in ("", 1.0, None, ["take_up"]):
        assert pf.at_affordable({"at_affordable": {"basis": basis}})["affordable_basis"] is None
    assert pf.at_affordable(None)["affordable_basis"] is None
    # the CSV writes the word as it is, never as a number
    text = pf.to_csv([r], pf.threshold_default("MOZ"))
    rows = list(csv.DictReader(io.StringIO(rwi_credit.without_comments(text))))
    assert rows[0]["affordable_basis@planner"] == "take_up"
    assert rows[0]["affordable_basis@investor"] == "consumption"
    assert rows[0]["fixed_point_tariff_usd_kwh@planner"] == "1.045"


def test_a_failed_site_keeps_its_reason_and_no_figures() -> None:
    log = {"status": "failed", "failed_at": "block2", "reason": "no buildings in the polygon"}
    r = pf.row({"n": 20, "deliberate_failure": True}, log, None, OUTPUTS.get, None)
    assert r["status"] == "failed" and r["failed_at"] == "block2"
    assert r["deliberate_failure"] is True
    assert r["clears@planner"] is None and r["gap_per_connection_usd@planner"] is None
    assert r["households"] is None


def test_the_csv_says_there_is_no_threshold_and_names_the_references() -> None:
    th = pf.threshold_default("MOZ")
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1", "r_2"]}
    text = pf.to_csv([pf.row(SITE, log, _view(700.0), OUTPUTS.get, None)], th)
    lines = text.splitlines()
    assert lines[0].startswith("# clearing threshold: no threshold on record")
    assert lines[1].startswith("# reference (R): USD 350 per connection")
    assert lines[2].startswith("# reference (R): USD 600 per connection")
    # the wealth index's credit for the sites that read it
    assert lines[3] == f"# {rwi_credit.WHERE}"
    header = lines[4].split(",")
    assert header[:3] == ["n", "dre_id", "name"] and "clears@investor" in header
    assert "r_1;r_2" in lines[5] and "above USD 600" in lines[5]  # the investor's 700
    assert "subsidy_at_affordable_usd@planner" in header and "shs_below_minigrid@planner" in header


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("batch_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("batch_home"))
    return TestClient(app)


def test_a_batch_site_runs_in_batch_mode_off_home_and_shows_in_its_table(
    client: TestClient,
) -> None:
    # no buildings here: the run is quick, and the batch logs it as its failure
    empty = shapely.box(LON0 + 0.2, LAT0 + 0.2, LON0 + 0.21, LAT0 + 0.21)
    bad = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(empty), "batch_id": "not a batch id"},
    )
    assert bad.status_code == 422
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(empty), "batch_id": "b_test_000001"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    run_id = body["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    run = client.get(f"/api/runs/{run_id}").json()["run"]
    assert run["params"]["batch"] is True and run["params"]["draws"] == 50
    assert run["batch_id"] == "b_test_000001"

    studies = client.get("/api/studies").json()["studies"]
    assert body["site"]["site_id"] not in {s["site_id"] for s in studies}
    assert run_id not in {x["run_id"] for x in client.get("/api/runs").json()["runs"]}
    assert [b["batch_id"] for b in client.get("/api/batches").json()["batches"]] == [
        "b_test_000001"
    ]

    t = client.get("/api/batches/b_test_000001").json()
    assert t["threshold"]["label"] == "no threshold on record"
    assert [x["value"] for x in t["references"]] == [350.0, 600.0]
    assert all(x["tag"] == "reference" for x in t["references"])
    [row] = t["rows"]
    assert row["run_id"] == run_id and row["buildings"] == 0
    # the run's commit and the versions of the steps the row read
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    assert row["code_sha"] == orch.registry.get_run(run_id)["git_sha"]
    # the batch site has no buildings and no homestead table: block 2 counts it by the rule before
    # homesteads, which prints its own versions; block 1 prints 24 on 20's people rows, since the
    # site is in Mozambique and gains the country table's snapshot rows, under the key 25 (the
    # protected-area screen's words, which this site's screen does not reach), and block 3 keeps
    # printing 42, the format with its optional parts off
    assert row["step_versions"].startswith(
        "block1/31 (format block1/24); block2/22; block3/74 (format block3/42); "
    )
    assert "affordability/23" in row["step_versions"]
    assert t["version"] == pf.VERSION == 7 and "step_versions" in t["columns"]
    assert (row["status"], row["failed_at"], row["reason"]) == (
        "failed",
        "block2",
        "no buildings in the polygon",
    )
    csv_text = client.get(
        "/api/batches/b_test_000001/portfolio.csv", params={"threshold": 400}
    ).text
    assert csv_text.startswith("# clearing threshold: USD 400 per connection (user)")
    assert client.get("/api/batches/b_nowhere_000").status_code == 404
    assert client.get("/api/batches/..%2Fruns").status_code == 404
    json.dumps(t)  # the table is plain JSON


def test_step_times_give_each_steps_median_and_maximum_and_the_slowest_site() -> None:
    sites = [
        {
            "n": 1,
            "name": "a",
            "buildings": 120,
            "run_s": 200.0,
            "blocks": [
                {"block": "block7@planner", "duration_ms": 30000},
                {"block": "block6_mgpy@planner", "duration_ms": 90000},
            ],
        },
        {
            "n": 2,
            "name": "b",
            "buildings": 1900,
            "run_s": 900.0,
            "blocks": [
                {"block": "block7@planner", "duration_ms": 400000},
                {"block": "block6_mgpy@planner", "duration_ms": 120000},
                # the run it continued in ran the step again: both count
                {"block": "block6_mgpy@planner", "duration_ms": 60000},
            ],
        },
        {
            "n": 3,
            "name": "c",
            "buildings": 400,
            "run_s": 300.0,
            "blocks": [
                {"block": "block7@planner", "duration_ms": 50000},
                {"block": "block2", "duration_ms": None},
            ],
        },
    ]
    out = pf.step_times(sites)
    by = {r["step"]: r for r in out["steps"]}
    assert by["block7@planner"] == {
        "step": "block7@planner",
        "sites": 3,
        "median_s": 50.0,
        "max_s": 400.0,
        "max_site": 2,
    }
    assert by["block6_mgpy@planner"]["max_s"] == 180.0 and by["block6_mgpy@planner"]["sites"] == 2
    assert "block2" not in by  # no time recorded
    assert out["steps"][0]["step"] == "block7@planner"  # slowest first
    assert out["slowest"]["n"] == 2 and out["slowest"]["buildings"] == 1900


def test_the_grid_arrival_rules_reach_the_table_only_with_their_switch_on() -> None:
    """P5: block 9's price_arrival_rules switch puts each rule's value against no compensation in
    its portfolio row; the batch table carries them as columns, in the rules' order, and only when
    some site has them, so an off batch's CSV is the default's."""
    from gisele.core.block9.model import ARRIVAL_RULES

    th = pf.threshold_default("MOZ")
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"]}
    off = pf.row(SITE, log, _view(700.0), OUTPUTS.get, None)
    assert not any(k.startswith("arrival_") for k in off)
    values = {"none": 0.0, "book_value": 40490.9, "nigeria": 61276.08, "npv_difference": 0.0}
    on_outputs = {
        **OUTPUTS,
        "block9@planner": {
            "portfolio_row": {**OUTPUTS["block9@planner"]["portfolio_row"], "arrival_rules": values}
        },
    }
    on = pf.row(SITE, log, _view(700.0), on_outputs.get, None)
    assert on["arrival_book_value_value_usd@planner"] == 40490.9
    assert on["arrival_nigeria_value_usd@planner"] == 61276.08
    assert "arrival_book_value_value_usd@investor" not in on  # no rules stored there
    header = _header(pf.to_csv([off], th))
    assert "arrival_" not in header
    cols = [c for c in _header(pf.to_csv([off, on], th)).split(",") if "arrival_" in c]
    assert cols == [f"arrival_{r}_value_usd@planner" for r in ARRIVAL_RULES]


def test_the_row_carries_the_grid_plans_beside_block_1() -> None:
    # P5's grid question: the Atlas's own distance to planned lines and the nearest line of the
    # tool's dated plans, both site columns, neither a lens's figure
    assert {"atlas_planned_km", "planned_grid_km", "planned_grid_line"} <= set(pf.SITE_COLUMNS)
    outs = {
        **OUTPUTS,
        "block1": {"indicators": [{"key": "dre.planned_lines_km", "value": {"value": 12.5}}]},
    }
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"]}
    line = "under construction, 33 kV, worldbank-africa-grid-20170906, 2017-09-06"
    r = pf.row(SITE, log, _view(250.0), outs.get, None, (7.751, line))
    assert (r["atlas_planned_km"], r["planned_grid_km"], r["planned_grid_line"]) == (
        12.5,
        7.751,
        line,
    )
    # no outline to measure from, or a run without block 1: the columns stay empty
    bare = pf.row(SITE, log, _view(250.0), OUTPUTS.get, None)
    assert bare["planned_grid_km"] is None and bare["atlas_planned_km"] is None
    # the other columns keep their values
    assert bare["gap_per_connection_usd@planner"] == r["gap_per_connection_usd@planner"] == 250.0
