"""The yield record step. Off is the default's bytes: the step writes `{"status": "off"}`, reads
nothing, and no other step reads it."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api.runner import BlockOutput, RunParams, _Raw
from gisele.api.yield_record import row11_yield
from gisele.core import canonical, graph
from tests.fixtures import golden

KEYS = (
    "row11.yield_record",
    "row11.combined_satellite_share",
    "row11.combined_model_share",
    "row11.combined_loss_share",
    "row11.combined_correlation",
    "row11.horizon_years",
    "row11.interannual_lag1_correlation",
)


def test_off_reads_nothing_and_only_the_record_is_rekeyed() -> None:
    state = SimpleNamespace(params=RunParams(), results={})
    assert row11_yield(state).output.model_dump() == {"status": "off"}
    for key in KEYS:
        assert graph.readers(key) == ["row11_yield"]
        assert graph.reruns(key) == ["row11_yield"]
    # a leaf: no step waits for it, on either graph
    for feedback in (False, True):
        assert not [n.id for n in graph.nodes(feedback) if "row11_yield" in n.after + n.soft]


def test_on_reads_block5_stored_resource() -> None:
    resource = {
        "source": "pvgis",
        "database": "PVGIS-SARAH3",
        "tag": "measured",
        "annual_kwh_per_kwp": {"value": 125.0},
        "annual_kwh_per_kwp_by_year": {
            "2005": 120.0,
            "2006": 100.0,
            "2007": 140.0,
            "2008": 110.0,
            "2009": 130.0,
        },
    }
    state = SimpleNamespace(
        params=RunParams(assumptions={"row11.yield_record": True}),
        results={"block5": BlockOutput(output=_Raw({"resource": resource}))},
    )
    out = row11_yield(state).output.model_dump()
    assert out["status"] == "computed"
    assert out["weather_only"]["empirical"]["P90"]["value"]["value"] == pytest.approx(104.0)


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    root: Path = tmp_path_factory.mktemp("row11")
    client = golden.client_on(root / "data", root / "home")
    return client, golden.new_site(client)


def _block(client: TestClient, rid: str, name: str) -> Any:
    import json

    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    return json.loads(orch.read(rid, name, "output.json"))


def test_on_the_synthetic_site_off_and_on(site: tuple[TestClient, str]) -> None:
    client, sid = site
    base = {"bundles": ["central"], "draws": 16, "mode": "fixed_offer"}
    base["supply_engine"] = "preview_only"
    off = golden.run(client, sid, base)
    assert _block(client, off, "row11_yield") == {"status": "off"}
    on = golden.run(client, sid, {**base, "assumptions": {"row11.yield_record": True}})
    rec = _block(client, on, "row11_yield")
    assert rec["status"] == "computed"
    assert rec["manifest"]["n_years"] == 19 and rec["manifest"]["period"] == [2005, 2023]
    emp = rec["weather_only"]["empirical"]
    assert emp["P99"]["short_record"] is True and emp["P90"]["short_record"] is False
    assert rec["combined"]["status"] == "computed"
    # block 5's own P values and every other step's bytes are the same with the switch on
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    names = {b["block"] for b in orch.registry.get_blocks(off)} - {"row11_yield"}
    for name in sorted(names):
        assert orch.read(off, name, "output.json") == orch.read(on, name, "output.json"), name
    # the record's empirical P values agree with block 5's, both type 7
    b5 = _block(client, on, "block5")["resource"]["yield_range"]["empirical"]
    for lab in ("P50", "P90", "P95", "P99"):
        assert emp[lab]["value"]["value"] == b5[lab]["value"]
    assert canonical.canonical_json(rec)  # canonical form holds
