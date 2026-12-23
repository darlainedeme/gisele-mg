"""Off is the default's bytes; finance changes eligible run loads only."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import graph
from gisele.core.block4.appliance_finance import SOURCE, SWITCH
from gisele.data.adapters import MEMO
from tests.fixtures import output_forms, synthetic
from tests.fixtures.golden import block, client_on, new_site, run

FIXED = {"mode": "fixed_offer", "supply_engine": "preview_only"}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return client_on(
        tmp_path_factory.mktemp("finance_data"), tmp_path_factory.mktemp("finance_home")
    )


@pytest.fixture(scope="module")
def site(client: TestClient) -> str:
    return new_site(client)


@pytest.fixture(scope="module")
def load_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    # Uplift tests need demand and its actual stored 8760. The separate off test
    # runs every downstream step, including both lenses of block 9.
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("finance_load_data"))
    return TestClient(
        create_app(
            profile="test",
            ctx=ctx,
            home=tmp_path_factory.mktemp("finance_load_home"),
            skip=tuple(
                n.id for n in graph.nodes() if n.id not in {"block1", "block2", "block3", "block4"}
            ),
        )
    )


@pytest.fixture(scope="module")
def load_site(load_client: TestClient) -> str:
    return new_site(load_client)


def read(client: TestClient, rid: str, step: str, name: str = "output.json") -> bytes:
    return bytes(client.app.state.services()[0].read(rid, step, name))


@pytest.mark.parametrize("bundle", ["low", "central", "high"])
def test_off_is_a_run_without_the_switch(client: TestClient, site: str, bundle: str) -> None:
    params = {**FIXED, "bundles": [bundle]}
    absent = run(client, site, params)
    off = run(client, site, {**params, "assumptions": {SWITCH: "off"}})
    for path in output_forms.SAME_WHEN_OFF:
        step, name = path.split("/")
        assert read(client, off, step, name) == read(client, absent, step, name), path
    assert SWITCH not in block(client, off, "block4")["parameters"]
    rows = client.get(f"/api/runs/{off}/assumptions").json()["rows"]
    row = next(r for r in rows if r["key"] == SWITCH)
    assert row["value"] == row["default"] == "off" and row["page"] == "productive"
    assert [c["value"] for c in row["choices"]] == ["off", "paygo", "mfi", "operator-owned"]


def profile(client: TestClient, rid: str) -> Any:
    return pq.read_table(io.BytesIO(read(client, rid, "block4", "load_8760.parquet")))


@pytest.mark.parametrize(("bundle", "uplift"), [("low", 0.15), ("central", 0.35), ("high", 0.65)])
def test_finance_only_eligible_users_with_decay(
    load_client: TestClient, load_site: str, bundle: str, uplift: float
) -> None:
    client, site = load_client, load_site
    # The mill maps through V0_TO_V2 to hammer_mill (PAYGo; MFI); the cold room
    # maps to cold_room (MFI; operator-owned), so it stays unchanged on PAYGo.
    params = {
        **FIXED,
        "bundles": [bundle],
        "pins": [
            {"kind": "milling", "kwh_day": 12, "source": "synthetic field visit"},
            {"kind": "cold_storage", "kwh_day": 24, "source": "synthetic field visit"},
        ],
        # calibrated on the preset list: the population plan off
        "assumptions": {
            "block4.household_entrepreneurs": True,
            "block4.population_productive": False,
        },
    }
    off_id = run(client, site, params)
    on_id = run(client, site, {**params, "assumptions": {**params["assumptions"], SWITCH: "paygo"}})
    off, on = block(client, off_id, "block4"), block(client, on_id, "block4")
    from gisele.api.productive_v2 import tables
    from gisele.core.block4.v2.engine import V0_TO_V2

    cat = tables(client.app.state.services()[0].ctx)[0]
    # A v2 candidate's load is its case's year spread over 365 days (a hammer mill works 300), while
    # its listed day stays its working day; a found or pinned load's year is still its day times 365
    cases = {
        c["activity_id"]: c
        for c in json.loads(read(client, off_id, "block4", "business_cases.json"))["cases"]
    }
    financed_kwh_year = 0.0
    count = 0
    for before, after in zip(off["loads"], on["loads"], strict=True):
        act = (
            before["type_id"]
            if before["status"] == "candidate_v2"
            else V0_TO_V2.get(before["type_id"])
        )
        eligible = act is not None and "paygo" in {
            v.strip().lower() for v in cat.text(act, "payment_models").split(";")
        }
        if eligible:
            assert after["daily_kwh_year1"] == pytest.approx(
                before["daily_kwh_year1"] * (1 + uplift)
            )
            share = 1.0
            if before["status"] == "candidate_v2":
                case = cases[act]
                share = min(case["kwh_year"] / (case["daily_kwh"] * 365), 1.0)
            financed_kwh_year += before["daily_kwh_year1"] * 365 * share
            count += 1
        else:
            assert after == before
    assert count > 0
    for y, decay in [(1, 1.0), (2, 0.5), (5, 0.25)]:
        delta = on["by_year"][y - 1]["kwh"]["p50"] - off["by_year"][y - 1]["kwh"]["p50"]
        assert delta == pytest.approx(financed_kwh_year * uplift * decay, abs=0.01)
    assert [r["new_entrepreneurs"] for r in on["by_year"]] == [
        r["new_entrepreneurs"] for r in off["by_year"]
    ]
    assert on["users_by_type"] == off["users_by_type"]
    p = on["parameters"]
    assert p[SWITCH]["value"] == "paygo"
    assert p["appliance_finance_model"]["value"] == "paygo"
    assert p["appliance_finance_users"]["value"] == count
    assert p["appliance_finance_uplift"]["value"] == uplift
    assert p["appliance_finance_uplift"]["tag"] == "default"
    assert p["appliance_finance_uplift"]["sources"] == [SOURCE]
    assert p["appliance_finance_decay"]["value"] == "{'1': 1.0, '2': 0.5, '3+': 0.25}"
    before, after = profile(client, off_id), profile(client, on_id)
    assert before["residential_public_kw"].equals(after["residential_public_kw"])
    years = after["year"].to_numpy()
    for y in (1, 2, 5):
        actual = float(after["productive_kw"].to_numpy()[years == y].sum())
        assert actual == pytest.approx(on["by_year"][y - 1]["kwh"]["p50"], rel=1e-6)
    assert read(client, on_id, "block3") == read(client, off_id, "block3")


@pytest.mark.parametrize("model", ["paygo", "mfi", "operator-owned"])
@pytest.mark.parametrize("wrapped", [False, True])
def test_both_financing_switches_are_refused(
    client: TestClient, site: str, model: str, wrapped: bool
) -> None:
    response = client.post(
        "/api/runs",
        json={
            "site_id": site,
            "params": {
                "appliance_financing": True,
                "assumptions": {SWITCH: {"value": model} if wrapped else model},
            },
        },
    )
    assert response.status_code == 422, response.text
    assert "appliance_financing" in response.text and SWITCH in response.text


def test_invalid_model_is_refused_and_legacy_alone_is_allowed(
    client: TestClient, site: str
) -> None:
    from gisele.api.runner import RunParams

    assert RunParams(appliance_financing=True).appliance_financing is True
    assert (
        RunParams(appliance_financing=True, assumptions={SWITCH: "off"}).appliance_financing is True
    )
    response = client.post(
        "/api/runs", json={"site_id": site, "params": {"assumptions": {SWITCH: "cash"}}}
    )
    assert response.status_code == 422 and SWITCH in response.text
