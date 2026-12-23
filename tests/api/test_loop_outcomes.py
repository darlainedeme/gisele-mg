"""The affordability loop's three outcomes, on the synthetic site: a run never throws to the
business-model page."""

from __future__ import annotations

import dataclasses

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import graph
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
OUTCOMES = ("fixed_point", "never_meet", "infeasible")


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("loop_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("loop_home"))
    return TestClient(app)


def _site(client: TestClient) -> str:
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["site"]["site_id"])


def _run(
    client: TestClient, site_id: str, params: dict, lens: str = "planner"
) -> tuple[str, dict[str, dict]]:
    """A run's steps as one lens sees them, by their plain names."""
    r = client.post("/api/runs", json={"site_id": site_id, "params": params})
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    status = client.get(f"/api/runs/{run_id}").json()
    out: dict[str, dict] = {}
    for b in status["blocks"]:
        step, on = graph.split_branch(b["block"])
        if on is None or on == lens:
            out[step] = b
    return run_id, out


@pytest.mark.parametrize("bundle", ["high", "low"])
def test_a_run_of_one_non_central_bundle_reaches_a_verdict(client: TestClient, bundle: str) -> None:
    site = _site(client)
    run_id, blocks = _run(client, site, {"bundles": [bundle]})
    assert blocks["block9"]["status"] == "done", blocks["block9"]
    aff = client.get(f"/api/runs/{run_id}/blocks/affordability").json()
    assert aff["status"] in ("fixed_point", "never_meet"), aff["status"]
    # block 9 reads the run's own bundle: its households are that bundle's
    b3 = client.get(f"/api/runs/{run_id}/blocks/block3").json()
    assert set(b3["bundles"]) == {bundle}
    # and so does block 4: its levers are the bundle's, not central's
    b4 = client.get(f"/api/runs/{run_id}/blocks/block4").json()
    assert b4["scenario"] == bundle
    assert f"{bundle}.lever2_share" in b4["parameters"]
    assert not any(k.endswith("lever1_growth") for k in b4["parameters"])
    assert not any(k.startswith("central.") for k in b4["parameters"])


def test_block9_failing_makes_the_loop_infeasible_not_a_failure(client: TestClient) -> None:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    spec = orch.specs["block9"]

    def broken(state: object) -> object:
        raise TypeError("int() argument must be a string, a bytes-like object or a real number")

    orch.specs["block9"] = dataclasses.replace(spec, run=broken, code_version="block9/broken")
    try:
        site = _site(client)
        run_id, blocks = _run(client, site, {})
    finally:
        orch.specs["block9"] = spec
    status = client.get(f"/api/runs/{run_id}").json()
    rows = {b["block"]: b for b in status["blocks"]}
    for lens in graph.LENSES:  # on both lenses
        assert rows[f"block9@{lens}"]["status"] == "failed"
        # the loop still ends, in its third outcome, naming the step and the reason
        assert rows[f"affordability@{lens}"]["status"] == "done", rows[f"affordability@{lens}"]
        aff = client.get(f"/api/runs/{run_id}/blocks/affordability?lens={lens}").json()
        assert aff["status"] == "infeasible" and aff["status"] in OUTCOMES
        assert aff["infeasible"]["step"] == "block9"
        assert aff["infeasible"]["title"] == "Business model"
        assert "int() argument" in aff["infeasible"]["reason"]
        assert aff["message"].startswith("infeasible: business model (block9) could not compute")
    assert blocks["block9"]["status"] == "failed"


def test_no_feasible_network_reads_the_label_not_a_figure(client: TestClient) -> None:
    """Block 7 found no design: the loop computes no grant, shortfall or tariff, which would leave
    the network out as if it were free, and reads the label with block 7's reason. Printed 25 there,
    on both lenses, and the second line says why it has none."""
    from gisele.api import affordability as aff_mod

    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    spec = orch.specs["block7"]
    why = "no feeder count passes the checks; nor does an MV backbone"

    def no_design(state: object) -> object:
        out = spec.run(state)
        out.output = out.output.model_copy(update={"status": "infeasible", "message": why})
        return out

    orch.specs["block7"] = dataclasses.replace(spec, run=no_design, code_version="block7/none")
    try:
        site = _site(client)
        run_id, _ = _run(client, site, {})
    finally:
        orch.specs["block7"] = spec
    for lens in graph.LENSES:
        aff = client.get(f"/api/runs/{run_id}/blocks/affordability?lens={lens}").json()
        assert aff["status"] == "infeasible" and aff["status"] in OUTCOMES
        assert aff["infeasible"]["step"] == "block7"
        assert aff["infeasible"]["label"] == aff_mod.NO_NETWORK
        assert aff["infeasible"]["reason"] == why
        assert aff["message"] == f"not computed: no feasible network for this outline: {why}"
        assert aff["code_version"] == "affordability/25"
        # no figure that leaves the network out: no point at the affordable tariff or the offer
        assert not aff.get("at_affordable") and not aff.get("at_offer")
        rng = client.get(f"/api/runs/{run_id}/blocks/affordability_range?lens={lens}").json()
        assert rng["status"] == "none"
        assert (
            rng["message"] == "no second line: not computed: no feasible network for this outline"
        )
        assert rng["code_version"] == "affordability/25"
    # the report reads the label wherever it would show a grant, tariff, shortfall or the
    # mini-grid's cost, priced without a network
    page = client.get(f"/api/runs/{run_id}/report.html", params={"lens": "planner"}).text
    label = f"Not computed: no feasible network for this outline: {why}."
    assert page.count(label) >= 3  # both lenses' cover cards and the summary's note
    assert "The investor&#x27;s debt and equity: not computed: no feasible" in page
    assert "The grid comparison: not computed: no feasible network" in page
    for priced_without_a_network in (
        "Regulated tariff line",
        "At it the capital gap",
        "Operating models compared",
        "for the mini-grid",
        "does not breach the regulated cap",
        "Not computed in this run: the affordability search",
    ):
        assert priced_without_a_network not in page, priced_without_a_network


def test_a_pass_that_fails_names_its_step(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step that raises inside one of the loop's passes ends the loop as infeasible
    there, with the step and the tariff, instead of failing the loop."""
    from gisele.api import runner

    def broken(state: object) -> object:
        raise ValueError("no costs at this tariff")

    # the run's own block 8 is bound when the app starts; the passes look it up anew
    monkeypatch.setattr(runner, "_block8", broken)
    site = _site(client)
    run_id, blocks = _run(client, site, {"offer": {"tariff_usd_per_kwh": 0.16}})
    assert blocks["block8"]["status"] in ("done", "cached")
    assert blocks["affordability"]["status"] == "done"
    aff = client.get(f"/api/runs/{run_id}/blocks/affordability").json()
    assert aff["status"] == "infeasible", aff["status"]
    assert aff["infeasible"]["step"] == "block8"
    assert aff["infeasible"]["tariff_usd_kwh"] is not None
    assert "ValueError: no costs at this tariff" in aff["infeasible"]["reason"]


def test_every_run_ends_in_one_of_the_three_outcomes(client: TestClient) -> None:
    site = _site(client)
    run_id, _ = _run(client, site, {"offer": {"tariff_usd_per_kwh": 0.12}})
    aff = client.get(f"/api/runs/{run_id}/blocks/affordability").json()
    assert aff["status"] in OUTCOMES
    if aff["status"] == "never_meet":
        assert aff["reason"] and aff["verdict"]
    if aff["status"] == "fixed_point":
        assert aff["fixed_point"]["tariff_usd_kwh"] > 0


def test_every_point_carries_the_grant_beside_the_tariff_shortfall(client: TestClient) -> None:
    """Each point of the loop carries the grant per connection, block 9's capital gap in present
    value with the operating subsidy's where the running costs are not covered, over the connections
    in year 5, its parts under `gap.grant`; the tariff gap's present value per connection stays
    beside it under its own name and label. The run's own pass at the offer reads the same split as
    block 9's stored output, so its capital part is that output's capital gap to the cent."""
    site = _site(client)
    run_id, _ = _run(client, site, {"offer": {"tariff_usd_per_kwh": 0.12}})
    for lens in graph.LENSES:
        aff = client.get(f"/api/runs/{run_id}/blocks/affordability?lens={lens}").json()
        assert aff["code_version"] == "affordability/23"
        assert aff["labels"]["subsidy_pv_per_connection_usd"] == (
            "the present value of the tariff shortfall on billed sales"
        )
        b9 = client.get(f"/api/runs/{run_id}/blocks/block9?lens={lens}").json()
        assert "grant" not in b9["gap"]
        offer = aff["at_offer"]
        assert offer["gap"]["grant"]["capital_pv_usd"] == b9["gap"]["capital"]["pv_usd"]
        points = [offer, aff.get("fixed_point"), aff.get("at_affordable")]
        points.append((aff.get("least_subsidy") or {}).get("at"))
        for pt in [p for p in points if p and "gap" in p]:
            g = pt["gap"]["grant"]
            assert g["capital_pv_usd"] == pt["gap"]["capital"]["pv_usd"]
            if not pt["gap"]["operating"]["subsidy_usd_kwh"]:
                assert g["operating_pv_usd"] == 0.0
            if g["per_connection_usd"] is None:
                assert pt["grant_per_connection_usd"] is None
                continue
            assert pt["grant_per_connection_usd"] == g["per_connection_usd"]
            # the connections in year 5 are block 9's own (a P50 count, not whole), printed to
            # one place in both: the figure per connection is the PV over the unrounded count
            assert g["connections_year5"] == pt["connections_year5"]
            per = g["pv_usd"] / g["connections_year5"]
            assert abs(pt["grant_per_connection_usd"] - per) <= 1e-3 * per + 0.01
            assert (
                pt["subsidy_pv_per_connection_usd"] == pt["gap"]["subsidy"]["pv_per_connection_usd"]
            )
        for row in aff["passes"]:
            assert "grant_per_connection_usd" in row and "subsidy_pv_per_connection_usd" in row
