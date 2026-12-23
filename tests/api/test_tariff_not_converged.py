"""A tariff solve that runs out of passes keeps its last tariff and the run carries on, with the
flag beside the number: no run or batch site may fail because of the label."""

from __future__ import annotations

import functools
import json
import pathlib
import re
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import report as rp
from gisele.core.block9 import cashflow as cf
from tests.fixtures.golden import LENSES, block, client_on, new_site, run

FIXTURE = pathlib.Path(__file__).parents[1] / "fixtures" / "affordability_loop.json"
ROW = "Cost-reflective tariff"


def key_row(page: str) -> str:
    """The key box's cost-reflective value, without its tags: the row's first cell, since the second
    names its sizing."""
    row = page.split(f"<th>{ROW}</th>")[1].split("</tr>")[0]
    return re.sub(r"<[^>]+>", "", row.split("</td>")[0])


@pytest.fixture(scope="module")
def forced(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "solve_tariff", functools.partial(cf.solve_tariff, bisection_iterations=3))
        c = client_on(tmp_path_factory.mktemp("nc_data"), tmp_path_factory.mktemp("nc_home"))
        rid = run(c, new_site(c), {})
    return c, rid


def test_the_run_finishes_with_every_block_done(forced: tuple[TestClient, str]) -> None:
    c, rid = forced
    st = c.get(f"/api/runs/{rid}").json()
    assert st["run"]["status"] == "done", st["run"]
    assert [b["block"] for b in st["blocks"] if b.get("status") == "failed"] == []


@pytest.mark.parametrize("lens", LENSES)
def test_block9_keeps_the_last_tariff_flagged(forced: tuple[TestClient, str], lens: str) -> None:
    c, rid = forced
    cr = block(c, rid, f"block9@{lens}")["tariffs"]["cost_reflective"]
    assert cr["converged"] is False and cr["status"] == "not_converged"
    assert isinstance(cr["tariff_usd_kwh"], float) and cr["tariff_usd_kwh"] > 0
    assert "the tariff is the solve's last candidate" in cr["message"]


@pytest.mark.parametrize("lens", LENSES)
def test_the_loop_reaches_a_verdict_on_the_flagged_tariff(
    forced: tuple[TestClient, str], lens: str
) -> None:
    c, rid = forced
    aff = block(c, rid, f"affordability@{lens}")
    assert aff["status"] in ("fixed_point", "never_meet")
    assert aff.get("reason") != "no_tariff"
    point = aff["fixed_point"] if aff["status"] == "fixed_point" else aff["least_subsidy"]
    assert isinstance(point["cost_reflective_usd_kwh"], float)
    assert point["cost_reflective_converged"] is False


@pytest.mark.parametrize("lens", LENSES)
def test_the_report_shows_the_flag_beside_the_tariff(
    forced: tuple[TestClient, str], lens: str
) -> None:
    c, rid = forced
    r = c.get(f"/api/runs/{rid}/report.html", params={"lens": lens})
    assert r.status_code == 200, r.text[:300]
    row = key_row(r.text)
    assert re.fullmatch(r"[\d.,]+ USD/kWh \(not converged, residual [\d.e+-]+ USD/kWh\)", row), row


def run_data(outs: dict[str, Any]) -> rp.RunData:
    return rp.RunData(
        run={"run_id": "r_20260101000000_0000e8a0", "params": {}, "git_sha": "0000000"},
        site={
            "geom": shapely.geometry.mapping(shapely.box(34.0, -19.5, 34.02, -19.48)),
            "site_card": {"name": "Riverbend"},
        },
        read=outs.get,
        file=lambda step, name: None,
        layer=lambda step, name: None,
        lens="planner",
        generated="now",
    )


def test_a_converged_or_older_run_reads_as_before() -> None:
    outs: dict[str, Any] = json.loads(FIXTURE.read_text())["outputs"]
    _, page = rp.build(run_data(outs))
    assert key_row(page) == "0.60 USD/kWh"
    aff = json.loads(json.dumps(outs["affordability@planner"]))
    aff["fixed_point"].update(
        cost_reflective_converged=False, cost_reflective_residual_usd_kwh=None
    )
    outs["affordability@planner"] = aff
    _, page = rp.build(run_data(outs))
    assert key_row(page) == "0.60 USD/kWh (not converged, residual unknown)"
