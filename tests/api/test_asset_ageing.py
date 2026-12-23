"""Asset ageing through a run, on both supply engines: on by default, and off only where a run names
it off."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import canonical, graph
from tests.fixtures import synthetic
from tests.fixtures.golden import new_site, run
from tests.fixtures.sources import SOURCES_OFF

SKIP = (
    "affordability",
    "affordability_range",
    "block6_mgpy",
    "block9_rates",
    "row11_study",  # Waits for the affordability pass, skipped with it
    "block7_plots",
    "block10",
    "block11",
    "block12",
)
SETTINGS = {
    "block4.productive_seasonality": False,
    "mgpy.representative_days": 2,
    "mgpy.reduced_year_days": 4,
    "mgpy.step_duration_years": 10,
    "block9.draws": 4,
}


def snapshot(client: TestClient, engine: str, switch: bool | None = None) -> dict[str, Any]:
    # wind, biomass and hydro named off: with any of them on, a run on MicroGridsPy's
    # engine is sized by block 6's LP, so the "mgpy" case would test the LP
    params: dict[str, Any] = {
        "supply_engine": engine,
        # the preset list of productive users: the population plan off
        "assumptions": {**SETTINGS, **SOURCES_OFF, "block4.population_productive": False},
    }
    if switch is not None:
        params["assumptions"]["ws05.asset_ageing_enabled"] = switch
    site = new_site(client)
    rid = run(client, site, params)
    status = client.get(f"/api/runs/{rid}").json()
    assert status["run"]["status"] == "done", [
        (r["block"], r["error"]) for r in status["blocks"] if r.get("error")
    ]
    out = {}
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    for lens in graph.LENSES:
        for block in ("block6", "block7", "block8", "block9"):
            name = f"{block}@{lens}"
            stored = orch.read(rid, name, "output.json")
            out[name] = stored.decode()
            index = json.loads(orch.read(rid, name, "index.json"))
            for filename in index["files"]:
                if filename not in ("output.json", "timings.json"):
                    out[f"{name}/{filename}"] = base64.b64encode(
                        orch.read(rid, name, filename)
                    ).decode()
    return out


@pytest.fixture(scope="module")
def context(tmp_path_factory: pytest.TempPathFactory) -> Any:
    return synthetic.build(tmp_path_factory.mktemp("ageing-data"))


@pytest.mark.parametrize("engine", ["preview_only", "mgpy"])
def test_off_carries_no_ageing_ledger(engine: str, context: Any, tmp_path: Path) -> None:
    client = TestClient(create_app(profile="test", ctx=context, home=tmp_path, skip=SKIP))
    outputs = snapshot(client, engine, False)
    for lens in graph.LENSES:
        b6 = json.loads(outputs[f"block6@{lens}"])
        b8 = json.loads(outputs[f"block8@{lens}"])
        assert "asset_ageing" not in (b6["fuel"] or {})
        assert not any("soh" in r for r in b8["replacements"])


def test_switch_is_editable_and_rekeys_supply_and_downstream() -> None:
    from gisele.api.assumptions import param_tables

    default, used = param_tables({}, "private_local")["ws05"]
    assert default["asset_ageing_enabled"].value is True
    assert used == default
    for engine in ("preview", "mgpy"):
        steps = graph.reruns("ws05.asset_ageing_enabled", engine)
        assert {"block6_preview", "block6", "block7", "block8", "block9"} <= set(steps)
    assert canonical.canonical_json(used["asset_ageing_enabled"].as_value())


@pytest.mark.parametrize("engine", ["preview_only", "mgpy"])
def test_on_carries_year_20_and_soh_replacements_through_the_synthetic_run(
    engine: str, context: Any, tmp_path: Path
) -> None:
    from gisele.core.block6 import ageing

    client = TestClient(create_app(profile="test", ctx=context, home=tmp_path, skip=SKIP))
    outputs = snapshot(client, engine, True)
    for lens in graph.LENSES:
        b6 = json.loads(outputs[f"block6@{lens}"])
        b8 = json.loads(outputs[f"block8@{lens}"])
        assert b6["design_year"] == 20
        assert b6["parameters"][ageing.KEY]["value"] is True
        assert b8["parameters"][ageing.KEY]["value"] is True
        ledger = b6["fuel"]["asset_ageing"]
        assert len(ledger["annual"]) == 20
        for row in ledger["pv_cohorts"]:
            assert row["factor"] == pytest.approx(ageing.pv_factor(row["age"]), abs=1e-9)
        expected_years = [r["year"] for r in ledger["replacements"]]
        actual = [r for r in b8["replacements"] if r["component"] == "battery"]
        assert [r["year"] for r in actual] == expected_years
        for row in ledger["replacements"]:
            assert row["soh"] <= 0.80 + 1e-9
        for year in set(expected_years):
            assert (
                b8["streams"]["replacement"][year]
                >= sum(r["amount_usd"] for r in actual if r["year"] == year) - 0.01
            )
