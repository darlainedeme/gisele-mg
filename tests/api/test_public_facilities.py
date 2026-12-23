"""Stored map records, route customers and both financial lenses."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from gisele.api import assumptions, network_run, public_facilities, runner
from gisele.api.runner import BlockOutput, RunParams, _Raw
from gisele.core.block3 import facilities as fac
from tests.core.test_public_facilities import feature, inputs
from tests.fixtures.golden import block, client_on, figures, new_site, run


def test_unmatched_points_have_the_same_identity_in_demand_and_routing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buildings = inputs(["school"]).buildings
    monkeypatch.setattr(runner, "twin_table", lambda state: buildings)
    state = SimpleNamespace(
        params=RunParams(assumptions={fac.SWITCH: True}),
        results={
            "block2": BlockOutput(
                output=_Raw({}),
                layers={
                    "facilities": {"features": [feature("clinic", "clinic", 20)]},
                    "water_points": {"features": [feature("well", "well", 21)]},
                },
            )
        },
    )
    points = public_facilities.points(state)
    routed, _, missing = network_run.placed(state)
    assert {p.id for p in points} == {p[0] for p in routed}
    assert len(points) == 2 and not missing
    state.params = RunParams()
    assert public_facilities.points(state) == ()
    assert network_run.placed(state)[0] == []


def test_new_public_building_types_are_routed_only_with_switch_on() -> None:
    buildings = inputs(["school", "water", "library"]).buildings
    before = network_run.potential_customers(buildings)
    after = network_run.potential_customers(buildings, all_public=True)
    assert before[:3].tolist() == [True, False, False]
    assert after[:3].all()


@pytest.fixture(scope="module")
def comparison(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str, str]:
    root = tmp_path_factory.mktemp("public_facilities")
    client = client_on(root / "data", root / "home")
    site = new_site(client)
    baseline = run(client, site, {})
    return client, site, baseline


def test_default_output_is_identical_on_both_lenses(comparison) -> None:
    client, site, baseline = comparison
    off = run(client, site, {"assumptions": {fac.SWITCH: False}})
    orch = client.app.state.services()[0]
    assert orch.registry.get_run(off)["run_key"] == orch.registry.get_run(baseline)["run_key"]
    before = figures(client, baseline)
    assert figures(client, off) == before
    for name in ("block3", "block4", "affordability@planner", "affordability@investor"):
        assert block(client, baseline, name) == block(client, off, name)


@pytest.mark.parametrize("value", ["no", "maybe", "false", 0, 1, None, [], {}])
def test_switch_requires_a_boolean_including_wrapped_values(value) -> None:
    for raw in (value, {"value": value}):
        with pytest.raises(ValueError, match="must be a boolean"):
            RunParams(assumptions={fac.SWITCH: raw})


def test_default_switch_is_removed_and_wrapped_on_is_read_correctly() -> None:
    assert RunParams(assumptions={fac.SWITCH: {"value": False}}) == RunParams()
    assert public_facilities.enabled(
        SimpleNamespace(params=RunParams(assumptions={fac.SWITCH: {"value": True}}))
    )


@pytest.mark.parametrize("raw", ["no", "maybe", "1"])
def test_invalid_switch_is_rejected_by_run_and_both_csv_forms(comparison, raw: str) -> None:
    client, site, baseline = comparison
    response = client.post(
        "/api/runs", json={"site_id": site, "params": {"assumptions": {fac.SWITCH: raw}}}
    )
    assert response.status_code == 422
    result = assumptions.import_set(f"key,value\n{fac.SWITCH},{raw}\n")
    assert result["errors"] and fac.SWITCH not in result["assumptions"]
    response = client.post(
        f"/api/runs/{baseline}/assumptions",
        json={"text": f"id,current,default,tag\n{fac.SWITCH},{raw},false,user\n"},
    )
    assert response.status_code == 422


def test_normalisation_follows_the_registered_default(monkeypatch) -> None:
    from gisele.api import graph_inputs
    from gisele.core import graph
    from gisele.core.block3.model import PARAMS

    orch = object.__new__(runner.Orchestrator)
    orch.specs = {}
    monkeypatch.setattr(orch, "productive_v2_digest", lambda aoi: "synthetic-v2")
    monkeypatch.setattr(runner, "wind_option", lambda params: False)
    aoi = SimpleNamespace(hash="synthetic")
    before_key = orch.run_key(aoi, RunParams(), "catalogue")
    resolve = graph_inputs.RESOLVERS["edit.public_facilities"]
    assert resolve(SimpleNamespace(params=RunParams())) is False
    for node in graph.nodes():
        if node.id in ("block3", "block3_high", "block7_route"):
            assert "edit.public_facilities" in node.inputs
    monkeypatch.setitem(PARAMS, fac.KEY, PARAMS[fac.KEY].model_copy(update={"value": True}))
    assert RunParams(assumptions={fac.SWITCH: True}) == RunParams()
    assert orch.run_key(aoi, RunParams(), "catalogue") != before_key
    assert resolve(SimpleNamespace(params=RunParams())) is True
    assert public_facilities.enabled(SimpleNamespace(params=RunParams()))
    explicit_off = RunParams(assumptions={fac.SWITCH: False})
    assert not public_facilities.enabled(SimpleNamespace(params=explicit_off))


def test_block2_stored_vocabulary_enters_the_inventory(comparison) -> None:
    """Block 2's layers store a place's Overture `basic_category` and a water feature's
    infrastructure class as its category (twin.py)."""
    client, _, baseline = comparison
    stored: dict[str, str] = {}
    for name in ("facilities", "water_points"):
        response = client.get(f"/api/runs/{baseline}/layers/block2/{name}")
        assert response.status_code == 200
        for f in response.json()["features"]:
            stored[f["properties"]["id"]] = f["properties"]["category"]
    expected = {"p1": "market", "p2": None, "p3": "health", "i2": "water"}
    assert {k: fac.kind_of(stored[k]) for k in expected} == expected
    assert (stored["p3"], stored["i2"]) == ("health_post", "water_well")


def test_opt_in_flow_on_both_lenses(comparison) -> None:
    client, site, baseline = comparison
    before = figures(client, baseline)
    on = run(client, site, {"assumptions": {fac.SWITCH: True}})
    after = figures(client, on)
    old = block(client, baseline, "block3")["bundles"]["central"]
    output = block(client, on, "block3")
    new = output["bundles"]["central"]
    records = output["facility_loads"]
    assert all("facility_loads" not in bundle for bundle in output["bundles"].values())
    assert "facility_loads" not in old
    assert new["public_facilities"] > old["public_facilities"]
    assert {r["kind"] for r in records} >= {"school", "religious", "market"}
    response = client.get(f"/api/runs/{on}/layers/block3/facilities")
    assert response.status_code == 200
    assert len(response.json()["features"]) == len(records)
    public_ids = {r["building_id"] for r in records if r["building_id"]}
    assert not public_ids.intersection(
        r["building_id"] for r in block(client, on, "block4")["loads"]
    )
    for lens in ("planner", "investor"):
        assert after[f"{lens}.at_affordable"]["subsidy_pv_per_connection_usd"] is not None
        assert after[f"{lens}.at_affordable"] != before[f"{lens}.at_affordable"]
    # Captured with pytest -rP for the methods record. Synthetic figures only.
    print(
        "PUBLIC_FACILITIES_EVIDENCE="
        + json.dumps(
            {
                "before": before,
                "after": after,
                "public_kwh_day": [old["public_kwh_day"]["value"], new["public_kwh_day"]["value"]],
                "facilities": records,
            }
        )
    )
