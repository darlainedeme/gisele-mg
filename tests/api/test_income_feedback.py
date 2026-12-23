"""Tests of income feedback."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import households as hr
from gisele.api import income_feedback as wiring
from gisele.api import runner
from gisele.core import graph
from gisele.core.block3 import income
from gisele.data.storage import NotFound, StoreError
from tests.fixtures import golden


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    root = tmp_path_factory.mktemp("income")
    client = golden.client_on(root / "data", root / "home")
    return client, golden.new_site(client)


@pytest.mark.parametrize("bundle", ["low", "central", "high"])
def test_off_is_a_run_without_the_switch(site: tuple[TestClient, str], bundle: str) -> None:
    client, sid = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    params = {
        "bundles": [bundle],
        "draws": 16,
        "mode": "fixed_offer",
        "supply_engine": "preview_only",
    }
    rid = golden.run(client, sid, params)
    named = golden.run(client, sid, {**params, "assumptions": {income.KEY: False}})
    run = orch.registry.get_run(rid)
    assert orch.registry.get_run(named)["run_key"] == run["run_key"]
    names = {b["block"] for b in orch.registry.get_blocks(rid)}
    assert not names & {"block3_income", "block4_income"}
    off = runner.RunParams(**run["params"])
    explicit = runner.RunParams(**{**run["params"], "assumptions": {income.KEY: False}})
    assert off.model_dump() == explicit.model_dump()


@pytest.mark.parametrize(
    ("bundle", "horizon"), [("low", "run"), ("central", "run"), ("central", "high")]
)
def test_on_runs_exactly_two_passes_and_downstream_reads_second(
    site: tuple[TestClient, str],
    bundle: str,
    horizon: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, sid = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    counts = {"block3": 0, "block4": 0}
    original3, original4 = runner._block3, runner._block4

    def demand(*args: Any, **kwargs: Any) -> Any:
        counts["block3"] += 1
        return original3(*args, **kwargs)

    def productive(*args: Any, **kwargs: Any) -> Any:
        counts["block4"] += 1
        return original4(*args, **kwargs)

    # Registered runners retain their callable, so patch those as well as the income call.
    monkeypatch.setattr(runner, "_block3", demand)
    monkeypatch.setattr(runner, "_block4", productive)
    monkeypatch.setattr(orch.specs["block3"], "run", demand)
    monkeypatch.setattr(orch.specs["block4"], "run", productive)
    rid = golden.run(
        client,
        sid,
        {
            "bundles": [bundle],
            "draws": 17,
            "pins": [
                {
                    "kind": "milling",
                    "source": "synthetic ownership fixture",
                    "building_id": "b0071",
                    "lon": 34.7184684,
                    "lat": -23.0711367,
                }
            ],
            "assumptions": {
                income.KEY: True,
                **({"block7.horizon_bundle": "high"} if horizon == "high" else {}),
            },
            "mode": "fixed_offer",
            "supply_engine": "preview_only",
        },
    )
    assert counts == {"block3": 2, "block4": 2}
    first = json.loads(orch.read(rid, "block3", "output.json"))
    second = json.loads(orch.read(rid, "block3_income", "output.json"))
    assert first["bundles"][bundle]["by_year"][0] == second["bundles"][bundle]["by_year"][0]
    feedback = second.pop("income_feedback")
    assert all(r["take_up_delta"] == 0 for r in feedback["by_year"] if r["year"] == 1)
    # On low, no cash is added and every demand number and profile is exactly baseline.
    if bundle == "low":
        assert feedback["residual_share"] == 0
        assert all(r["take_up_delta"] == 0 for r in feedback["by_year"])
        assert feedback["one_pass_unsettled"] is False
        second["parameters"] = {
            k: v
            for k, v in second["parameters"].items()
            if not k.startswith("income_feedback_") and k != "productive_income_feedback"
        }
        assert first == second
        for name in ("profile_8760.parquet", "draws.parquet"):
            assert orch.read(rid, "block3", name) == orch.read(rid, "block3_income", name)
    else:
        budgets = json.loads(orch.read(rid, "block3_income", "income_budgets.json"))
        cases = json.loads(orch.read(rid, "block4", "business_cases.json"))["cases"]
        margin = next(c["margin_usd"] for c in cases if c["activity_id"] == "hammer_mill")
        expected = {"central": {"b0071": 0.10 * margin / 12}}
        if horizon == "high":
            # the high horizon's copy is the high bundle at its own share, 0.20
            expected["high"] = {"b0071": 0.20 * margin / 12}
            assert budgets["high"]["b0071"] == 2 * budgets["central"]["b0071"]
            high = json.loads(orch.read(rid, "block3_high", "output.json"))
            assert high["bundles"]["high"] == second["bundles"]["high"]
        assert budgets == expected
        assert margin > 0
        p = second["parameters"]["income_feedback_share"]
        assert p["value"] == 0.10 and p["tag"] == "default"
    # Block 4 consumes the lagged second residential profile, byte-exact at float32.
    t3 = pq.read_table(io.BytesIO(orch.read(rid, "block3_income", "profile_8760.parquet")))
    t3 = t3.filter(pc.equal(t3["bundle"], bundle))
    t4 = pq.read_table(io.BytesIO(orch.read(rid, "block4_income", "load_8760.parquet")))
    assert t3["p50_kw"].equals(t4["residential_public_kw"])
    import pyarrow.csv as pacsv

    expected_csv = t3.filter(pc.equal(t3["year"], 2))
    csv_response = client.get(f"/api/runs/{rid}/profile.csv", params={"bundle": bundle, "year": 2})
    assert csv_response.status_code == 200
    exported = pacsv.read_csv(io.BytesIO(csv_response.content)).cast(expected_csv.schema)
    assert exported.equals(expected_csv)
    # Every declared downstream demand edge points to pass two.
    for spec in orch.specs_for(runner.RunParams(assumptions={income.KEY: True})).values():
        if spec.name not in ("block3", "block3_high", "block4", "block3_income", "block4_income"):
            assert not {"block3", "block4"} & set(spec.depends_on)
    # Documents use pass two without recomputing any block.
    from gisele.api.engine import reader

    def read(name: str) -> dict[str, Any]:
        return json.loads(orch.read(rid, name, "output.json"))

    shown, file = reader(
        read,
        lambda step, name: orch.read(rid, step, name),
        "preview",
        {"assumptions": {income.KEY: True}},
    )
    assert shown("block3")["income_feedback"] == feedback
    assert file("block4", "load_8760.parquet") == orch.read(
        rid, "block4_income", "load_8760.parquet"
    )
    # The household record stays block 3's first pass: the income pass keeps none, as the
    # affordability loop's passes keep none, and the answer says which pass.
    with pytest.raises((NotFound, StoreError)):
        orch.read(rid, "block3_income", hr.FILE)
    assert orch.read(rid, "block3", hr.FILE)
    page = client.get(f"/api/runs/{rid}/households", params={"bundle": bundle}).json()
    assert page["status"] == "stored"
    assert page["basis"] == f"{hr.BASIS} {hr.FIRST_PASS}"


def test_each_bundle_takes_its_own_share(site: tuple[TestClient, str]) -> None:
    client, sid = site
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    rid = golden.run(
        client,
        sid,
        {
            "bundles": ["low", "central", "high"],
            "draws": 17,
            "pins": [
                {
                    "kind": "milling",
                    "source": "synthetic ownership fixture",
                    "building_id": "b0071",
                    "lon": 34.7184684,
                    "lat": -23.0711367,
                }
            ],
            "assumptions": {income.KEY: True},
            "mode": "fixed_offer",
            "supply_engine": "preview_only",
        },
    )
    budgets = json.loads(orch.read(rid, "block3_income", "income_budgets.json"))
    cases = json.loads(orch.read(rid, "block4", "business_cases.json"))["cases"]
    margin = next(c["margin_usd"] for c in cases if c["activity_id"] == "hammer_mill")
    assert margin > 0
    assert budgets == {
        "low": {},
        "central": {"b0071": 0.10 * margin / 12},
        "high": {"b0071": 0.20 * margin / 12},
    }
    assert budgets["high"]["b0071"] == 2 * budgets["central"]["b0071"]
    first = json.loads(orch.read(rid, "block3", "output.json"))
    second = json.loads(orch.read(rid, "block3_income", "output.json"))
    assert first["bundles"]["low"] == second["bundles"]["low"]
    rows = second["income_feedback"]["by_year"]
    assert all(r["connections_delta"] == 0 for r in rows if r["bundle"] == "low")
    # the run's own bundle, central, is the share the parameters carry, with each named
    p = second["parameters"]["income_feedback_share"]
    assert p["value"] == 0.10 and p["tag"] == "default"
    assert "low 0" in p["note"] and "central 0.1" in p["note"] and "high 0.2" in p["note"]


def _one_case(
    monkeypatch: pytest.MonkeyPatch,
    connections: float,
    assumptions: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[Any]]:
    """Block 3's income pass on one owned venture whose second pass connects `connections`
    from year 2 where the first connected 100: the pass's output and what it handed block 3."""
    from types import SimpleNamespace

    from gisele.api import network_run
    from tests.core.test_block3 import _village

    first = {
        "parameters": {},
        "bundles": {
            "central": {
                "by_year": [
                    {"year": year, "connected": {"p50": 100}, "connection_share": {"p50": 0.5}}
                    for year in (1, 2, 3, 4, 5)
                ]
            }
        },
    }
    second = json.loads(json.dumps(first))
    for r in second["bundles"]["central"]["by_year"][1:]:
        r["connected"]["p50"] = connections
        r["connection_share"]["p50"] = connections / 200
    cases = {
        "cases": [{"activity_id": "venture", "margin_usd": 120000, "parts": {"kind": "venture"}}]
    }
    b4 = {"loads": [{"type_id": "venture", "building_id": "b0003", "status": "existing"}]}
    state = SimpleNamespace(
        params=runner.RunParams(assumptions={income.KEY: True, **(assumptions or {})}),
        results={
            "block3": runner.BlockOutput(output=runner._Raw(first)),
            "block4": runner.BlockOutput(
                output=runner._Raw(b4), files={"business_cases.json": json.dumps(cases).encode()}
            ),
        },
    )
    calls = []

    def demand(state: Any, *, income_monthly: dict[str, dict[str, float]]) -> Any:
        calls.append(income_monthly)
        return runner.BlockOutput(output=runner._Raw(second))

    monkeypatch.setattr(runner, "_block3", demand)
    monkeypatch.setattr(runner, "twin_table", lambda state: _village(12))
    monkeypatch.setattr(network_run, "design_year_load", lambda state: (5, None))
    out = wiring.block3_income(state)
    return json.loads(out.output.model_dump_json()), calls


@pytest.mark.parametrize(
    ("connections", "flag", "shown"),
    [(101, False, "1.0%"), (101.2, True, "1.2%"), (102, True, "2.0%")],
)
def test_large_margin_sets_flag_and_report_sentence(
    connections: float,
    flag: bool,
    shown: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An artificial positive margin causes >1% take-up, with no fixed-point pass. The
    report gives the residual to one decimal, so 1.2% beside the flag never reads as 1%."""
    from gisele.api import report as rp
    from tests.api.test_report import homestead_buildings, homestead_outputs, run_data

    result, calls = _one_case(monkeypatch, connections)
    assert calls == [{"central": {"b0003": 1000.0}}]
    assert result["income_feedback"]["residual_share"] == (connections - 100) / 100
    assert result["income_feedback"]["one_pass_unsettled"] is flag
    outputs = homestead_outputs()
    outputs["block3"]["income_feedback"] = result["income_feedback"]
    body = "".join(
        rp.community(rp.Doc(), run_data(outputs, cache={"buildings": homestead_buildings()})).body
    )
    assert ("one pass does not settle it" in body) is flag
    assert "connections pass 1" in body and "take-up pass 2" in body
    assert f"Design year 5: residual {shown}." in body
    # the table's residual column too, one decimal on every year
    assert f">{shown}<" in body and ">0.0%<" in body


@pytest.mark.parametrize(
    ("raw", "year"),
    [
        (None, 5),
        ("auto", 5),
        ({"value": "auto"}, 5),
        (3, 3),
        (3.0, 3),
        ("3", 3),
        ({"value": 4}, 4),
        (30, 5),  # a year the run does not model: the year of largest demand, as block 6
    ],
)
def test_design_year_is_auto_or_a_whole_modelled_year(
    raw: Any, year: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert wiring.design_year_of(raw, {1, 2, 3, 4, 5}, 5) == year
    extra = {} if raw is None else {wiring.DESIGN_YEAR: raw}
    result, _ = _one_case(monkeypatch, 102, extra)
    assert result["income_feedback"]["design_year"] == year


@pytest.mark.parametrize("raw", [3.5, "3.5", "five", True, [3], float("nan"), 10**400])
def test_a_design_year_that_is_not_a_whole_year_is_refused_by_name(
    raw: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    message = "block6.design_year must be 'auto' or a whole project year"
    with pytest.raises(ValueError, match=message):
        wiring.design_year_of(raw, {1, 2, 3, 4, 5}, 5)
    with pytest.raises(ValueError, match=message):
        _one_case(monkeypatch, 102, {wiring.DESIGN_YEAR: raw})


def _pass_state(feedback: bool, budgets: bytes | None) -> Any:
    b3, b4 = runner.BlockOutput(output=runner._Raw({})), runner.BlockOutput(output=runner._Raw({}))
    results = {"block3": b3, "block4": b4, "block6": runner.BlockOutput(output=runner._Raw({}))}
    if budgets is not None:
        results["block3_income"] = runner.BlockOutput(
            output=runner._Raw({}), files={wiring.BUDGETS_FILE: budgets}
        )
    return runner.RunState(
        "r",
        None,
        None,
        runner.RunParams(assumptions={income.KEY: feedback}),
        None,
        "",
        income_feedback=feedback,
        results=results,
    )


def _passes(
    monkeypatch: pytest.MonkeyPatch, state: Any, tariffs: tuple[float, ...]
) -> list[tuple[float, Any]]:
    """Run the loop's pass at each tariff with blocks 3 and 4 recorded, not computed: what
    block 3 was asked for (the tariff and the budgets) and what block 4 read."""
    from types import SimpleNamespace

    import numpy as np

    from gisele.api import affordability
    from gisele.core.block3.model import Offer
    from gisele.core.block9 import model as business

    asked: list[tuple[float, Any]] = []

    def block3(ps: Any, curves: bool = True, income_monthly: Any = None, **kw: Any) -> Any:
        assert curves is False
        tariff = ps.params.offer.tariff_usd_per_kwh
        asked.append((tariff, income_monthly))
        return runner.BlockOutput(output=runner._Raw({"tariff": tariff}))

    def block4(ps: Any) -> Any:
        # block 4 reads the block 3 this pass computed, at this pass's tariff
        read = ps.results["block3"].output.model_dump()["tariff"]
        assert read == ps.params.offer.tariff_usd_per_kwh
        return ps.results["block4"]

    def no_income(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("no pass of the affordability loop computes income again")

    monkeypatch.setattr(runner, "_block3", block3)
    monkeypatch.setattr(runner, "_block4", block4)
    monkeypatch.setattr(income, "additions", no_income)
    monkeypatch.setattr(
        runner, "default_offer", lambda state: (Offer(tariff_usd_per_kwh=0.1), True)
    )
    b = runner.BlockOutput(output=runner._Raw({}))
    monkeypatch.setattr(runner, "_block8", lambda state: b)
    monkeypatch.setattr(runner, "size_supply", lambda *args, **kwargs: b)
    monkeypatch.setattr(runner, "block9_inputs", lambda *args, **kwargs: None)
    monkeypatch.setattr(business, "run_business", lambda inp: runner._Raw({}))
    design = SimpleNamespace(pruned=lambda state: (b, np.array([])))
    for tariff in tariffs:
        affordability.run_pass(state, design, tariff)
    return asked


def test_the_loop_reruns_demand_at_each_tariff_with_the_budgets_held_fixed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reading 2: one income calculation, its budgets held fixed, and the affordability loop's
    take-up still follows the tariff. Each pass reruns block 3 at its tariff with the stored
    budgets, then block 4 on it; no pass computes income again."""
    budgets = {"central": {"b1": 4.25, "b2": 1.5}, "high": {"b1": 8.5}}
    raw = json.dumps(budgets, sort_keys=True).encode()
    asked = _passes(monkeypatch, _pass_state(True, raw), (0.1, 0.5, 1.0))
    assert [t for t, _ in asked] == [0.1, 0.5, 1.0]
    assert all(b == budgets for _, b in asked)


def test_with_the_switch_off_the_loop_is_the_one_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _passes(monkeypatch, _pass_state(False, None), (0.1, 0.5))
    assert asked == [(0.1, None), (0.5, None)]


def test_a_run_without_the_stored_budgets_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.api.affordability import PassFailed

    with pytest.raises(PassFailed) as err:
        _passes(monkeypatch, _pass_state(True, None), (0.1,))
    assert wiring.BUDGETS_FILE in str(err.value.__cause__)


def test_version_lock_reads_the_income_budget_helpers() -> None:
    """A productive pass's version must not hide the income helper module's code."""
    from tests.test_code_versions import _script

    lock = _script().build()
    assert "gisele.core.block3.income" in lock["steps"]["block3_income"]["reads"]


def test_only_an_on_runs_loop_is_keyed_on_the_fixed_budgets() -> None:
    on = {n.id: n for n in graph.nodes(True)}
    off = {n.id: n for n in graph.nodes()}
    for step in ("affordability", "affordability_range"):
        assert income.LOOP_VERSION in on[step].uses
        assert income.LOOP_VERSION not in off[step].uses


def test_income_graph_is_acyclic_and_reuses_the_high_horizon() -> None:
    before: set[str] = set()
    for node in graph.nodes(True):
        assert {*node.after, *node.soft} <= before
        before.add(node.id)
    assert before == {n.id for n in graph.nodes()} | {"block3_income", "block4_income"}
    by = {n.id: n for n in graph.nodes(True)}
    assert by["block3_high"].after == ("block3_income",)
    assert "edit.horizon_bundle" in by["block3"].inputs
    assert income.CODE_VERSION in by["block3"].uses


def test_runtime_specs_keep_the_conditional_graph_inputs() -> None:
    orch = runner.Orchestrator.__new__(runner.Orchestrator)
    orch.specs = {s.name: s for s in runner.default_specs()}
    on = runner.RunParams(assumptions={income.KEY: True, "block7.horizon_bundle": "high"})
    specs = orch.specs_for(on)
    for node in graph.nodes(True):
        assert specs[node.id].inputs == node.inputs
        assert specs[node.id].uses == node.uses
        assert specs[node.id].depends_on == node.after
