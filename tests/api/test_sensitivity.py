"""The user-chosen sensitivity step. Off is the default's bytes; on, a finance-only rescore of each
lens's stored affordable-tariff design."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api.runner import BlockOutput, RunParams, _Raw
from gisele.api.sensitivity import row11_study
from gisele.core import graph
from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import sensitivity as sa
from gisele.core.block9.rate_scenarios import BASIS_FILE, read_basis
from tests.fixtures import golden

DUMP = os.environ.get("GISELE_ROW11_DUMP")  # a folder to write the outputs to, for the record


def test_off_reads_nothing_and_only_the_study_is_rekeyed() -> None:
    state = SimpleNamespace(params=RunParams(), results={})
    assert row11_study(state).output.model_dump() == {"status": "off"}
    for key in sa.KEYS:
        assert graph.readers(key) == ["row11_study"], key
        assert graph.reruns(key) == ["row11_study"], key
    for feedback in (False, True):
        assert not [n.id for n in graph.nodes(feedback) if "row11_study" in n.after + n.soft]


def test_without_a_stored_design_the_study_is_unavailable() -> None:
    state = SimpleNamespace(
        params=RunParams(assumptions={"row11.sensitivity": True}),
        results={"affordability": BlockOutput(output=_Raw({}), files={})},
    )
    out = row11_study(state).output.model_dump()
    assert out["status"] == "unavailable" and out["design_mode"] == sa.DESIGN_MODE


def test_the_morris_screen_runs_alone() -> None:
    from gisele.core.block9.model import BusinessInputs
    from gisele.core.block9.rate_scenarios import financial_basis
    from tests.core.test_block9 import TARIFF, _costs, _demand

    data = financial_basis(
        BusinessInputs(
            site_id="fixed-design",
            demand=_demand(),
            costs=_costs(),
            offer_tariff_usd_kwh=TARIFF.household,
        )
    )
    state = SimpleNamespace(
        params=RunParams(
            assumptions={
                "row11.morris": True,
                "row11.factors": ["capex", "opex"],
                "row11.morris_trajectories": 3,
                "row11.morris_resamples": 0,
            }
        ),
        results={"affordability": BlockOutput(output=_Raw({}), files={BASIS_FILE: data})},
    )
    out = row11_study(state).output.model_dump()
    assert out["status"] == "computed"
    assert out["one_at_a_time"] == {"status": "off"}
    assert out["morris"]["status"] == "computed"
    assert out["morris"]["counts"]["points_attempted"] == 3 * 3


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    root: Path = tmp_path_factory.mktemp("row11s")
    client = golden.client_on(root / "data", root / "home")
    return client, golden.new_site(client)


def _read(client: TestClient, rid: str, name: str, file: str = "output.json") -> Any:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    raw = orch.read(rid, name, file)
    return json.loads(raw) if file == "output.json" else raw


def test_on_the_synthetic_site(site: tuple[TestClient, str]) -> None:
    client, sid = site
    # the default mode: the loop stores each lens's affordable-tariff design (fixed-offer
    # mode runs no loop, so the study there is unavailable)
    base: dict[str, Any] = {"bundles": ["central"], "draws": 16}
    base["supply_engine"] = "preview_only"
    off = golden.run(client, sid, base)
    for lens in graph.LENSES:
        assert _read(client, off, f"row11_study@{lens}") == {"status": "off"}
    edits = {
        "row11.sensitivity": True,
        "row11.factors": ["capex", "opex", "wacc", "payment_rate"],
        "row11.scenarios": [{"name": "dear money", "set": {"wacc": 0.03, "capex": 1.1}}],
        # The Morris screen on the same factors, small for the test
        "row11.morris": True,
        "row11.morris_trajectories": 6,
        "row11.morris_resamples": 50,
    }
    on = golden.run(client, sid, {**base, "assumptions": edits})
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    names = {b["block"] for b in orch.registry.get_blocks(off)}
    for name in sorted(names - {"row11_study@planner", "row11_study@investor"}):
        assert orch.read(off, name, "output.json") == orch.read(on, name, "output.json"), name
    for lens in graph.LENSES:
        got = _read(client, on, f"row11_study@{lens}")
        assert got["status"] == "computed", got
        assert "never a redesign" in got["label"]
        # the baseline is the stored design's own subsidy per connection
        tariff, demand, case = read_basis(_read(client, on, f"affordability@{lens}", BASIS_FILE))
        solved = cf.solve_tariff(tariff, demand, case)
        sub = cf.subsidy(tariff, demand, case, solved["tariff_usd_kwh"])
        assert got["baseline"]["value"] == pytest.approx(sub["pv_per_connection_usd"])
        c = got["counts"]
        assert c["attempted"] == 1 + 2 * 4 + 1
        assert c["attempted"] == c["valid"] + c["failed"] + c["rejected"]
        assert {r["id"] for r in got["factors"]} == {"capex", "opex", "wacc", "payment_rate"}
        m = got["morris"]
        assert m["status"] == "computed" and m["counts"]["points_attempted"] == 6 * 5
        mc = m["counts"]
        assert mc["effects_attempted"] == mc["effects_valid"] + mc["effects_invalid"]
        if DUMP:
            Path(DUMP, f"row11_study_{lens}.json").write_text(json.dumps(got, indent=1))
