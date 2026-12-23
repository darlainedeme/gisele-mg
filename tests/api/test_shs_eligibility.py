"""The batch and report retain legacy bytes and disclose missing kits."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api import portfolio as pf
from gisele.api import report as rp
from gisele.core.block9.model import run_business
from tests.api.test_batch import OUTPUTS, SITE, _view
from tests.api.test_report import outputs, run_data
from tests.core.test_block9 import _inputs
from tests.core.test_shs_eligibility import BASELINE, RELEASE_OFF, facts
from tests.fixtures.golden import LENSES, block, client_on, figures, new_site, run


def batch(results: dict[str, Any]) -> dict[str, Any]:
    outs = deepcopy(OUTPUTS)
    for lens, result in results.items():
        outs[f"block9@{lens}"] = result
    return pf.row(
        SITE, {"status": "done", "run_id": "r_1", "runs": ["r_1"]}, _view(250.0), outs.get, None
    )


def report(result: dict[str, Any], lens: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(
        rp.figs, "grid_vs_offgrid", lambda chart: "<svg>fixed chart for byte comparison</svg>"
    )
    outs = outputs()
    outs[f"block9@{lens}"] = result
    data = run_data(outs)
    data.lens = lens
    doc = rp.Doc()
    section = rp.grid_offgrid(doc, data)
    return {"body": section.body, "sources": [list(s) for s in doc.sources]}


def test_off_batch_row_is_the_stored_one() -> None:
    """With the rule off, the batch row's home-system columns are the ones stored for the
    invented village."""
    baseline = json.loads(BASELINE.read_text())
    results = {
        lens: run_business(_inputs(500.0, lens=lens, assumptions=RELEASE_OFF)).model_dump(
            mode="json"
        )
        for lens in LENSES
    }
    row = batch(results)
    assert {k: row[k] for k in baseline["batch_row"]} == baseline["batch_row"]


@pytest.mark.parametrize("establish", [False, True])
def test_on_batch_and_report_use_only_established_costs(
    establish: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = {}
    for lens in LENSES:
        inp = _inputs(
            500.0,
            lens=lens,
            assumptions={"block9.shs_eligibility": True},
            service_levels=((50, 6), (100, 15.2)),
            shs_product_facts={"shs_kit_200": facts()} if establish else {},
        )
        results[lens] = run_business(inp).model_dump(mode="json")
    row = batch(results)
    for lens in LENSES:
        option = results[lens]["grid_comparison"]["options"]["shs"]
        assert row[f"shs_eligibility@{lens}"] == ("established" if establish else "not established")
        assert row[f"shs_per_household_usd@{lens}"] == option["per_household_usd"]
        html = "".join(report(results[lens], lens, monkeypatch)["body"])
        assert "not established" in html  # the other levels and kits still lack evidence
        assert "kit is a proxy" not in html
        if establish:
            cost = option["per_household_usd"]
            assert cost is not None
            assert row[f"shs_below_minigrid@{lens}"] == (
                cost < row[f"minigrid_per_connection_usd@{lens}"]
            )
            assert rp.usd(cost) in html
        else:
            assert row[f"shs_below_minigrid@{lens}"] is None
            assert "no kit established" in html


@pytest.fixture(scope="module")
def synthetic_runs(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, dict[str, str]]:
    client = client_on(tmp_path_factory.mktemp("shs_data"), tmp_path_factory.mktemp("shs_home"))
    site = new_site(client)
    return client, {
        "off": run(client, site, {}),
        "on": run(client, site, {"assumptions": {"block9.shs_eligibility": True}}),
    }


def test_actual_catalogue_and_run_wiring(synthetic_runs: tuple[TestClient, dict[str, str]]) -> None:
    client, ids = synthetic_runs
    assert figures(client, ids["off"]) == figures(client, ids["on"])
    for lens in LENSES:
        before = block(client, ids["off"], f"block9@{lens}")
        after = block(client, ids["on"], f"block9@{lens}")
        assert before["grid_comparison"]["options"]["shs"]["per_household_usd"] is not None
        assert after["grid_comparison"]["options"]["shs"]["per_household_usd"] is None
        assert after["parameters"]["shs_eligibility"]["value"] is True
        assert all(
            c["status"] == "not established"
            for r in after["grid_comparison"]["shs_eligibility"]
            for c in r["kits"]
        )
