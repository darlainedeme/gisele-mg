"""The API end to end on the synthetic site (tests A2 and caching)."""

from __future__ import annotations

import datetime as dt
import json

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import graph
from gisele.data.adapters import MEMO
from tests.core.test_block0 import _kml, _shapefile_zip
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("api_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("api_home"))
    return TestClient(app)


def _wait(client: TestClient, run_id: str) -> dict:
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return client.get(f"/api/runs/{run_id}").json()


def _post(client: TestClient, geom: shapely.Geometry, **kw: object) -> dict:
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(geom), **kw}
    )
    assert r.status_code == 200, r.text
    return r.json()


def _rows(status: dict, lens: str = "planner") -> dict[str, dict]:
    """The run's steps as one lens sees them: the shared ones and that lens's branch of the others,
    by their plain names."""
    out: dict[str, dict] = {}
    for b in status["blocks"]:
        step, on = graph.split_branch(b["block"])
        if on is None or on == lens:
            out[step] = b
    return out


def _blocks(status: dict, lens: str = "planner") -> dict[str, str]:
    return {k: b["status"] for k, b in _rows(status, lens).items()}


def test_a_runs_answer_keeps_the_run_store_on_the_server(client: TestClient) -> None:
    """Where the run store keeps a run's files, its bucket and folder and each step's output, never
    reaches the browser: the registry keeps them, a run's answer leaves them out."""
    run_id = _post(client, SITE, name="village")["run"]["run_id"]
    status = _wait(client, run_id)
    assert status["run"]["run_id"] == run_id and status["blocks"]
    assert "folder_uri" not in status["run"]
    assert all("output_uri" not in b for b in status["blocks"])
    registry = client.app.state.services()[2]  # type: ignore[attr-defined]
    assert registry.get_run(run_id)["folder_uri"]
    assert any(b["output_uri"] for b in registry.get_blocks(run_id))
    # Price dates are browser metadata only: neither the stored run nor outputs change.
    before = registry.get_run(run_id)
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    output = orch.read(run_id, "block1", "output.json")
    again = client.get(f"/api/runs/{run_id}").json()
    assert again["price_sources"]["diesel_usd_l"]["date"] == "2026-05-07"
    assert again["price_sources"]["fx_per_usd"]["date"] == "2026-09-22"
    assert again["run"]["created_at"] == status["run"]["created_at"]
    assert registry.get_run(run_id) == before
    assert orch.read(run_id, "block1", "output.json") == output


def test_site_starts_blocks_1_to_3_at_once(client: TestClient) -> None:
    body = _post(client, SITE, name="village")
    assert body["site"]["country"]["value"] == "MOZ"
    assert _wait(client, body["run"]["run_id"])["run"]["status"] == "done"
    # the network's checks below are on block 4's own loads: productive use v2 adds candidates that
    # reach past the LV range, so they read the run with it off, which is the run before v2
    params = {"productive_v2": "off"}
    run = client.post("/api/runs", json={"site_id": body["site"]["site_id"], "params": params})
    assert run.status_code == 200, run.text
    run_id = run.json()["run_id"]
    status = _wait(client, run_id)
    assert status["run"]["status"] == "done"
    blocks = {b["block"]: b for b in status["blocks"]}
    assert {"block1", "block2", "block3"} <= set(blocks)
    # blocks 1 to 3 answer from the default run's cache
    assert all(b["status"] in ("done", "cached") for b in blocks.values())
    assert all(len(b["output_sha256"]) == 64 for b in blocks.values())
    ctx_out = client.get(f"/api/runs/{run_id}/blocks/block1").json()
    assert {f["key"] for f in ctx_out["flags"]} == {
        "already_electrified",
        "grid_arriving",
        "grid_location_uncertain",
        "inside_protected_area",
        "protected_area",
    }
    twin = client.get(f"/api/runs/{run_id}/blocks/block2").json()
    assert twin["summary"]["buildings"]["value"] > 0
    # by default the whole community is a customer, the lit cluster by the power line too, so an LV
    # run from the power house passes the reach and block 5's other plots are weighed after the
    # verdict, the choice record saying why; with the served cluster excluded they are not needed
    # (the served test below)
    gate = client.get(f"/api/runs/{run_id}/blocks/block7").json()["choice"]["plot_search"]
    plots = client.get(f"/api/runs/{run_id}/blocks/block7_plots").json()
    assert gate["status"] == "needed" and "past the 1,000 m reach" in gate["reason"]
    assert plots["status"] == "considered" and plots["gate"] == gate
    # the design horizon is the run's own growth bundle: nothing more runs
    b7 = client.get(f"/api/runs/{run_id}/blocks/block7").json()
    case = b7["electrical"]["horizon"]["case"]
    assert case.startswith("the final design year (20) of the run's own growth bundle (central)")
    assert client.get(f"/api/runs/{run_id}/blocks/block3_high").json()["status"] == "not needed"
    buildings = client.get(f"/api/runs/{run_id}/layers/block2/buildings").json()
    assert len(buildings["features"]) == twin["summary"]["buildings"]["value"]
    # block 4 writes the site's hourly year for block 6: 20 years of 8,760 hours
    index4 = client.get(f"/api/runs/{run_id}/blocks/block4/index").json()
    assert "load_8760.parquet" in index4["files"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    import pyarrow as pa
    import pyarrow.parquet as pq

    load = pq.read_table(pa.BufferReader(orch.read(run_id, "block4", "load_8760.parquet")))
    assert load.num_rows == 20 * 8760
    prod4 = client.get(f"/api/runs/{run_id}/blocks/block4").json()
    assert prod4["scenario"] == "central" and prod4["by_year"][0]["year"] == 1
    site5 = client.get(f"/api/runs/{run_id}/blocks/block5").json()
    assert site5["resource"]["source"] == "pvgis"
    demand = client.get(f"/api/runs/{run_id}/blocks/block3").json()
    central = demand["bundles"]["central"]
    band = central["connected_households"]["band"]
    assert band["p10"] <= band["p50"] <= band["p90"]
    assert demand["offer"]["tariff_usd_per_kwh"]["tag"] == "default"
    # Mozambique's default is what FUNAE mini-grid customers pay, the EDM domestic tariff as ARENE
    # sets it in meticais, USD at the table's rate; USD 0.14 as Come Zebra et al. report it stays as
    # a named sensitivity
    assert demand["offer"]["tariff_usd_per_kwh"]["value"] == pytest.approx(6.63 / 63.82, abs=1e-4)
    assert "FUNAE" in demand["offer"]["tariff_usd_per_kwh"]["note"]
    local = demand["offer"]["local"]
    assert local["tariff_per_kwh"]["value"] == 6.63 and local["currency"] == "MZN"
    assert local["label"] == (
        "USD 0.1039 (EDM domestic tariff as FUNAE applies it, Come Zebra et al. 2026), "
        "MZN 6.63/kWh as set since 2019"
    )
    sens = demand["offer"]["sensitivities"]
    assert sens == [
        {
            "name": "Come Zebra 2026, USD as reported",
            "tariff_usd_per_kwh": 0.14,
            "source": "country table",
        }
    ]
    ledger = client.get(f"/api/runs/{run_id}/ledger").json()["datasets"]
    assert any(d["dataset_id"] == "overture-buildings" for d in ledger)
    csv = client.get(f"/api/runs/{run_id}/profile.csv").text.splitlines()
    assert len(csv) == 8761
    # block 6 sizes the supply on block 4's year and block 5's sun
    supply = client.get(f"/api/runs/{run_id}/blocks/block6").json()
    assert supply["status"] == "computed" and supply["configuration"] == "off_grid"
    # the planner lens by default: the social rate
    assert supply["discount_rate"]["note"].startswith("planner lens")
    # the investor's branch of the same run: the WACC from its placeholder components,
    # Mozambique's 32% corporate tax from the country table, until a country rate is entered
    rate = client.get(f"/api/runs/{run_id}/blocks/block6?lens=investor").json()["discount_rate"]
    assert rate["value"] == pytest.approx(0.6 * 0.08 * (1 - 0.32) + 0.4 * 0.22)
    assert rate["tag"] == "default" and "placeholder until a published country rate" in rate["note"]
    assert supply["sizes"]["pv_kwp"]["value"] >= 0 and supply["npc"]["total"]["value"] > 0
    dispatch = pq.read_table(
        pa.BufferReader(orch.read(run_id, "block6@planner", "dispatch_8760.parquet"))
    )
    assert dispatch.num_rows == 8760 and "genset_kw" in dispatch.column_names
    # block 7 routes once block 5 has the power house and designs on blocks 3 and 4
    routed = client.get(f"/api/runs/{run_id}/blocks/block7_route").json()
    assert routed["potential_customers"] > 0 and routed["crs"].startswith("EPSG:327")
    assert not any(k.endswith("_s") for k in routed["routing"])
    net = client.get(f"/api/runs/{run_id}/blocks/block7").json()
    assert net["status"] in ("computed", "infeasible")
    assert "timings" not in net
    # the MV option is designed beside the LV-only network
    assert net["mv_option"]["status"] in ("computed", "infeasible")
    assert net["mv_option"]["chosen"] in ("lv_only", "mv_lv", None)
    sets = net["connected_set"]
    assert 0 < sets["meters_p50"] <= sets["meters_all_potential"]
    index7 = client.get(f"/api/runs/{run_id}/blocks/block7/index").json()
    assert "timings.json" in index7["files"]
    if net["status"] == "computed":
        assert "design.npz" in index7["files"] and "backbone" in index7["layers"]
        assert (
            net["bill"]["meters_single_phase"]["value"] + net["bill"]["meters_three_phase"]["value"]
            == sets["meters_p50"]
        )


def test_identical_request_returns_at_once(client: TestClient) -> None:
    first = _post(client, SITE, name="village")
    _wait(client, first["run"]["run_id"])
    again = _post(client, SITE, name="village")
    assert again["run"]["cached"] is True
    assert again["run"]["run_id"] == first["run"]["run_id"]


def test_new_offer_reruns_block3_only(client: TestClient) -> None:
    body = _post(client, SITE, name="village")
    site_id = body["site"]["site_id"]
    _wait(client, body["run"]["run_id"])
    offer = {"tariff_usd_per_kwh": 0.14, "connection_fee_usd": 25.0}
    r = client.post(
        "/api/runs",
        json={
            "site_id": site_id,
            "params": {"offer": offer, "bundles": ["low", "central", "high"]},
        },
    )
    run_id = r.json()["run_id"]
    status = _wait(client, run_id)
    blocks = {b["block"]: b["status"] for b in status["blocks"]}
    assert blocks["block1"] == blocks["block2"] == "cached"
    assert blocks.get("block5", "cached") == "cached"  # the offer does not touch siting
    assert blocks["block3"] == "done"
    demand = client.get(f"/api/runs/{run_id}/blocks/block3").json()
    assert set(demand["bundles"]) == {"low", "central", "high"}
    assert demand["offer"]["connection_fee_usd"]["tag"] == "user"  # a what-if
    assert demand["offer"]["wiring_usd"]["tag"] == "default"  # left to the USD 145 default
    assert demand["offer"]["effective_price_usd"]["value"] == 170.0


@pytest.mark.parametrize("fmt", ["geojson", "kml", "zip"])
def test_uploads(client: TestClient, fmt: str) -> None:
    data = {
        "geojson": json.dumps(
            {"type": "Feature", "geometry": shapely.geometry.mapping(SITE), "properties": {}}
        ).encode(),
        "kml": _kml(SITE),
        "zip": _shapefile_zip(SITE),
    }[fmt]
    r = client.post("/api/sites/upload", files={"file": (f"site.{fmt}", data)}, data={"name": "up"})
    assert r.status_code == 200, r.text
    assert r.json()["site"]["province"]["value"] == "Inhambane"


def test_shapefile_without_prj_asks_for_crs(client: TestClient) -> None:
    r = client.post(
        "/api/sites/upload",
        files={"file": ("site.zip", _shapefile_zip(SITE, prj=False))},
        data={"name": "up"},
    )
    assert r.status_code == 422 and r.json()["detail"]["crs_required"] is True
    r = client.post(
        "/api/sites/upload",
        files={"file": ("site.zip", _shapefile_zip(SITE, prj=False))},
        data={"crs": "EPSG:4326", "name": "up"},
    )
    assert r.status_code == 200


def test_large_polygon_refused_with_message(client: TestClient) -> None:
    big = shapely.box(LON0 - 0.05, LAT0 - 0.05, LON0 + 0.05, LAT0 + 0.05)  # above 80 km2
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(big)}
    )
    assert r.status_code == 422
    assert "limit" in r.json()["detail"]["refused"]


def test_empty_area_runs_without_crash(client: TestClient) -> None:
    sea = shapely.box(LON0 + 0.2, LAT0 + 0.2, LON0 + 0.21, LAT0 + 0.21)
    body = _post(client, sea)
    status = _wait(client, body["run"]["run_id"])
    assert status["run"]["status"] == "done"
    demand = client.get(f"/api/runs/{body['run']['run_id']}/blocks/block3").json()
    assert demand["bundles"]["central"]["connected_households"]["value"] == 0


def test_point_radius_site(client: TestClient) -> None:
    r = client.post(
        "/api/sites",
        json={"name": "test site", "mode": "point_radius", "point": [LON0, LAT0], "radius_m": 500},
    )
    assert r.status_code == 200
    assert 0.7 < r.json()["site"]["area_km2"]["value"] < 0.85


def test_a_block_code_change_is_a_new_run(client: TestClient) -> None:
    """The run cache is keyed on every block's code version, not only the app's."""
    import dataclasses

    from gisele.api.runner import RunParams

    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    aoi = synthetic_aoi()
    params = RunParams()
    before = orch.run_key(aoi, params, "cat")
    spec = orch.specs["block3"]
    orch.specs["block3"] = dataclasses.replace(spec, code_version=spec.code_version + "-next")
    try:
        assert orch.run_key(aoi, params, "cat") != before
    finally:
        orch.specs["block3"] = spec
    assert orch.run_key(aoi, params, "cat") == before


def synthetic_aoi():  # type: ignore[no-untyped-def]
    from gisele.core.types import AOI

    return AOI(
        geometry=shapely.geometry.mapping(SITE), buffer_m=0.0, crs="EPSG:4326", iso3="MOZ", hash="h"
    )


def test_one_run_holds_both_lenses(client: TestClient) -> None:
    """Planner and investor are branches of one run. Blocks 1 to 5, the routing and the grid route
    run once; every step from the cost cap on runs once per lens, `<step>@<lens>`, so the switch is
    display only. The planner discounts at the social rate with the public operating model leading
    (the cost cap off), the investor at the private cost of capital with a local private developer
    leading (the cap on). The same request is the same run, both lenses in it."""
    body = _post(client, SITE, name="village")
    run_id = body["run"]["run_id"]
    status = _wait(client, run_id)
    assert status["run"]["status"] == "done"
    assert status["branched"] is True and status["lenses"] == ["planner", "investor"]
    names = {b["block"] for b in status["blocks"]}
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    for n in graph.nodes():
        if n.id not in orch.specs:
            continue  # a step the test profile leaves out (MicroGridsPy, tested apart)
        if n.varies_on_lens:
            assert {graph.branch_name(n.id, x) for x in graph.LENSES} <= names, n.id
            assert n.id not in names, n.id
        else:
            assert n.id in names and not any(x.startswith(n.id + "@") for x in names), n.id
    assert "run.lens" not in {
        r["key"] for r in client.get(f"/api/runs/{run_id}/assumptions").json()["rows"]
    }

    def get(block: str, lens: str) -> dict:
        r = client.get(f"/api/runs/{run_id}/blocks/{block}?lens={lens}")
        assert r.status_code == 200, (block, lens)
        return r.json()

    # the plain name reads the planner's branch, the branch's own name reads that branch
    assert client.get(f"/api/runs/{run_id}/blocks/block6").json() == get("block6", "planner")
    assert client.get(f"/api/runs/{run_id}/blocks/block6@investor").json() == get(
        "block6", "investor"
    )
    assert client.get(f"/api/runs/{run_id}/blocks/block6?lens=banker").status_code == 422
    planner, investor = get("block6", "planner"), get("block6", "investor")
    assert planner["discount_rate"]["value"] == 0.06
    assert planner["discount_rate"]["note"].startswith("planner lens")
    assert investor["discount_rate"]["value"] != 0.06
    assert investor["discount_rate"]["note"].startswith("investor lens")
    # the operating model that leads, and the cost cap it sets
    for lens, model, cap in (("planner", "public", "off"), ("investor", "private_local", None)):
        b9 = get("block9", lens)
        assert b9["parameters"]["operating_model"]["value"] == model, lens
        assert b9["parameters"]["operating_model"]["tag"] == "default", lens
        # block 9 reads Mozambique's row of the country table past block 8's replacement
        # rows (a loop over them once overwrote it, and the defaults ran without a word)
        assert get("block8", lens)["replacements"], lens
        assert b9["cost_of_capital"]["components"]["corporate_tax_rate"] == 0.32, lens
        utility = [b for b in b9["benchmarks"] if b["benchmark"].startswith("utility_")]
        assert utility and all(b["usd_kwh"] is not None for b in utility), lens
        b8 = get("block8", lens)
        assert b8["parameters"]["operating_model"]["value"] == model, lens
        c = get("block7_connect", lens)
        assert (c["status"] == "off") == (cap == "off"), (lens, c["status"])
    # block 7's choice values losses at the lens's own rate
    for lens, sup in (("planner", planner), ("investor", investor)):
        b7 = get("block7", lens)
        if b7["status"] == "computed":
            assert b7["choice"]["discount_rate"] == pytest.approx(sup["discount_rate"]["value"])
    # both loops ran, each ending in one of its three outcomes
    for lens in graph.LENSES:
        assert get("affordability", lens)["status"] in (
            "fixed_point",
            "never_meet",
            "infeasible",
            "fixed_offer",
        )
    # the same request is the same run, both lenses in it
    again = client.post("/api/runs", json={"site_id": body["site"]["site_id"], "params": {}})
    assert again.json() == {"run_id": run_id, "cached": True}


def test_an_old_lens_in_the_params_is_read_past(client: TestClient) -> None:
    body = _post(client, SITE, name="village")
    first = body["run"]["run_id"]
    _wait(client, first)
    for old in ("public", "investor"):
        r = client.post(
            "/api/runs", json={"site_id": body["site"]["site_id"], "params": {"lens": old}}
        )
        assert r.json() == {"run_id": first, "cached": True}, old


def test_the_served_sensitivity_is_found_by_its_key_and_never_started(client: TestClient) -> None:
    """The business page's served line is this run with 'Treat the whole community as unelectrified'
    switched off. The lookup names the edit and the finished run that holds it, starts nothing, and
    knows a run that already has the switch off."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    # on block 4's own loads, like the village's network checks: productive use v2 adds candidates
    # past the LV range, which need the plot search on their own, and the end of this test checks
    # what the served cluster's exclusion needs.
    params = {
        "productive_v2": "off",
        "assumptions": {
            "catalogue.mode": "current_v5_0147",
            "block7.coincident_design_load": False,
            "block3.household_peak_by_level": False,
        },
    }
    run = client.post("/api/runs", json={"site_id": site_id, "params": params})
    assert run.status_code == 200, run.text
    first = run.json()["run_id"]
    _wait(client, first)
    url = f"/api/runs/{first}/sensitivities/served_excluded"
    look = client.get(url).json()
    assert look["edits"] == {"block2.whole_community_unelectrified": "off"}
    assert look["this_run"] is False and look["run_id"] is None
    assert client.get(url).json()["run_id"] is None  # asking twice starts nothing
    assert look["params"]["assumptions"]["block2.whole_community_unelectrified"] == "off"
    assert look["params"]["productive_v2"] == "off"  # the run's own parameters, kept
    # the page's button: the same parameters with the edit, a run of its own
    r = client.post("/api/runs", json={"site_id": site_id, "params": look["params"]})
    off = r.json()["run_id"]
    assert off != first
    blocks = _blocks(_wait(client, off))
    assert blocks["block1"] == "cached" and blocks["block2"] == "done"  # the switch is block 2's
    assert client.get(url).json()["run_id"] == off
    mine = client.get(f"/api/runs/{off}/sensitivities/served_excluded").json()
    assert mine["this_run"] is True and mine["run_id"] == off
    rule = {
        k: client.get(f"/api/runs/{k}/blocks/block2").json()["served_rule"] for k in (first, off)
    }
    assert rule[first]["unelectrified"] is True and rule[first]["excluded"] == 0
    assert rule[off]["unelectrified"] is False and rule[off]["excluded"] > 0
    # with the served cluster out, the village keeps MV and LV with no LV run from the power house
    # past the reach: block 5's other plots cannot matter, and the choice record says so
    gate = client.get(f"/api/runs/{off}/blocks/block7").json()["choice"]["plot_search"]
    plots = client.get(f"/api/runs/{off}/blocks/block7_plots").json()
    assert gate["status"] == "not needed" and plots["status"] == "not needed"
    assert plots["reason"] == gate["reason"] and plots["plots"] == []
    assert client.get(f"/api/runs/{first}/sensitivities/nothing").status_code == 404


def test_the_served_sensitivity_on_the_prices_the_app_ships(client: TestClient) -> None:
    """Only the plot-search check differs, because it is about prices: here the village keeps an LV
    run from the power house past the reach, so block 7 searches block 5's other plots for its
    prices, and the choice record says so."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    params = {"productive_v2": "off"}
    run = client.post("/api/runs", json={"site_id": site_id, "params": params})
    assert run.status_code == 200, run.text
    first = run.json()["run_id"]
    _wait(client, first)
    url = f"/api/runs/{first}/sensitivities/served_excluded"
    look = client.get(url).json()
    assert look["edits"] == {"block2.whole_community_unelectrified": "off"}
    assert look["this_run"] is False and look["run_id"] is None
    assert client.get(url).json()["run_id"] is None  # asking twice starts nothing
    # productive use v2 off: the population plan, on by default, yields and the run says so
    assert look["params"]["assumptions"] == {
        "block2.whole_community_unelectrified": "off",
        "block4.population_productive": False,
    }
    assert look["params"]["productive_v2"] == "off"
    r = client.post("/api/runs", json={"site_id": site_id, "params": look["params"]})
    off = r.json()["run_id"]
    assert off != first
    blocks = _blocks(_wait(client, off))
    # block 2 reads no catalogue, so the test above's run of the same edit may hold it
    assert blocks["block1"] == "cached" and blocks["block2"] in ("done", "cached")
    assert client.get(url).json()["run_id"] == off
    mine = client.get(f"/api/runs/{off}/sensitivities/served_excluded").json()
    assert mine["this_run"] is True and mine["run_id"] == off
    rule = {
        k: client.get(f"/api/runs/{k}/blocks/block2").json()["served_rule"] for k in (first, off)
    }
    assert rule[first]["unelectrified"] is True and rule[first]["excluded"] == 0
    assert rule[off]["unelectrified"] is False and rule[off]["excluded"] > 0
    gate = client.get(f"/api/runs/{off}/blocks/block7").json()["choice"]["plot_search"]
    plots = client.get(f"/api/runs/{off}/blocks/block7_plots").json()
    assert gate["status"] == "needed"
    assert gate["longest_lv_run_from_power_house_m"] > gate["reach_m"]
    assert plots["status"] == "considered" and plots["reason"] == gate["reason"]
    assert plots["plots"]
    assert client.get(f"/api/runs/{first}/sensitivities/nothing").status_code == 404


def test_the_drops_saving_is_measured_on_request(client: TestClient) -> None:
    """With block7.compare_every_building on, the routing step also
    routes a tree to every building and reports the backbone's share of it; blocks 1
    to 6 come from the cache (the flag is block 7's alone)."""
    body = _post(client, SITE, name="village", auto_run=False)
    params = {"assumptions": {"block7.compare_every_building": True}}
    rr = client.post("/api/runs", json={"site_id": body["site"]["site_id"], "params": params})
    run_id = rr.json()["run_id"]
    status = _wait(client, run_id)
    routed = client.get(f"/api/runs/{run_id}/blocks/block7_route").json()
    share = routed["routing"]["backbone_share_of_that_tree"]
    assert routed["routing"]["tree_to_every_building_m"] >= routed["routing"]["tree_length_m"]
    assert 0 < share <= 1
    blocks = {b["block"]: b["status"] for b in status["blocks"]}
    assert blocks["block7_route"] == "done"


def test_block8_costs_the_run(client: TestClient) -> None:
    body = _post(client, SITE, name="village", auto_run=False)
    rr = client.post("/api/runs", json={"site_id": body["site"]["site_id"], "params": {}})
    run_id = rr.json()["run_id"]
    status = _wait(client, run_id)
    blocks = _blocks(status)
    assert blocks["block8"] in ("done", "cached"), status
    costs = client.get(f"/api/runs/{run_id}/blocks/block8").json()
    assert costs["taxes"]["vat_rate"]["value"] == 0.16
    assert costs["taxes"]["import_duty_rate"]["value"] == 0.075
    assert costs["taxes"]["solar_exemption"]["value"] is False
    assert "Law 22/2022" in costs["taxes"]["vat_rate"]["note"]
    assert costs["headlines"]["capex_total"]["value"] > 0
    assert costs["capex"]["by_group"]["generation_storage"]["value"] > 0
    for line in costs["capex_lines"]:
        assert line["unit_cost"]["sources"], line["line"]
    assert len(costs["streams"]["capex"]) == 21 and len(costs["streams"]["opex"]) == 21
    index = client.get(f"/api/runs/{run_id}/blocks/block8/index").json()
    assert {"capex.parquet", "opex.parquet", "replacements.parquet"} <= set(index["files"])


def test_a_unit_cost_edit_reruns_block8_alone(client: TestClient) -> None:
    """Spec 14 B.3 test 2: editing one unit cost re-runs blocks 8 onward (block 9 reads
    its costs) and no block upstream (a meter is priced by block 8 only)."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    first = client.post("/api/runs", json={"site_id": site_id, "params": {}}).json()["run_id"]
    _wait(client, first)
    params = {"assumptions": {"catalogue.meter_1ph": {"value": 95.0, "measured": True}}}
    second = client.post("/api/runs", json={"site_id": site_id, "params": params})
    status = _wait(client, second.json()["run_id"])
    blocks = {b["block"]: b["status"] for b in status["blocks"]}
    rerun = (
        "block8",
        "block9",
        "affordability",
        "block9_rates",
        "row11_study",
        "affordability_range",
    )
    upstream = [b for b in blocks if graph.split_branch(b)[0] not in rerun]
    assert all(blocks[b] == "cached" for b in upstream), {
        b: blocks[b] for b in upstream if blocks[b] != "cached"
    }
    # on both lenses
    for lens in graph.LENSES:
        assert all(blocks[graph.branch_name(b, lens)] == "done" for b in rerun), blocks
    costs = client.get(f"/api/runs/{second.json()['run_id']}/blocks/block8").json()
    meter = [x for x in costs["capex_lines"] if x["line"] == "meter_1ph"]
    if meter:  # the synthetic site's network may connect nobody single-phase
        assert meter[0]["unit_cost"]["value"] == 95.0
        assert meter[0]["unit_cost"]["tag"] == "measured"


def test_a_quotes_file_becomes_measured_edits(client: TestClient) -> None:
    body = _post(client, SITE, name="village", auto_run=False)
    text = (
        "line_id,value,unit,currency,supplier\n"
        "pv_module,0.21,USD/Wp,USD,Supplier A\n"
        "meter_1ph,5105.6,MZN/each,MZN,Supplier B\n"
        "no_such_line,1,USD/m,USD,Supplier C\n"
    )
    r = client.post(f"/api/sites/{body['site']['site_id']}/quotes", json={"text": text})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["lines"] == 2 and len(out["errors"]) == 1
    meter = out["assumptions"]["catalogue.meter_1ph"]
    assert meter["measured"] is True
    assert meter["value"] == pytest.approx(5105.6 / 63.82)


def test_the_connection_cap_runs_before_the_supply(client: TestClient) -> None:
    """The connection cost cap runs on the routed tree before block 6, which serves only the
    customers it keeps; its count reaches block 7's connected set. Keyed on its output: a block 7
    edit that leaves the connected set alone re-runs block 7, never the supply."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    first = client.post("/api/runs", json={"site_id": site_id, "params": {}}).json()["run_id"]
    status = _wait(client, first)
    blocks = _blocks(status, "investor")
    assert blocks["block7_connect"] in ("done", "cached")
    # the investor's branch, where the cap is on (a private developer leads)
    cap = client.get(f"/api/runs/{first}/blocks/block7_connect?lens=investor").json()
    assert cap["status"] == "computed" and cap["label"] == "not connected: too costly to reach"
    assert cap["cap_usd"]["value"] == 1500.0
    assert set(cap["kept_share"]) >= {"households", "residential_public_load", "productive_load"}
    net = client.get(f"/api/runs/{first}/blocks/block7?lens=investor").json()
    if net["status"] == "computed":
        gone = net["connected_set"]["not_connected"]
        assert gone["buildings"] == cap["counts"]["buildings"]
    # the planner's, where it is off (a public agency leads): nobody left out
    off = client.get(f"/api/runs/{first}/blocks/block7_connect").json()
    assert off["status"] == "off" and off["not_connected"] == []
    # an MV voltage-limit edit re-runs block 7 and the cap; the cap's output is the same
    # and so are the chosen network's losses, so block 6 comes from the cache (the MV
    # voltage itself prices the cap's spurs), on both lenses
    params = {"assumptions": {"block7.mv_v_min_pu": 0.94}}
    second = client.post("/api/runs", json={"site_id": site_id, "params": params})
    status = _wait(client, second.json()["run_id"])
    for lens in graph.LENSES:
        blocks = _blocks(status, lens)
        assert blocks["block7"] == "done" and blocks["block6"] == "cached", (lens, blocks)
    # switched off on the investor too: nobody left out, and the supply serves everyone
    params = {"assumptions": {"block7.connection_cost_cap_on": False}}
    third = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()
    _wait(client, third["run_id"])
    off = client.get(f"/api/runs/{third['run_id']}/blocks/block7_connect?lens=investor").json()
    assert off["status"] == "off" and off["not_connected"] == []


def test_the_grid_route_runs_beside_the_blocks_and_block9_prices_it(client: TestClient) -> None:
    """The grid extension's MV line runs along the roads from the power
    house to the connection point block 1 found, attaching anywhere on the line; block
    9 prices its route, not the straight line times the detour factor. The off-road
    multiplier re-routes and re-runs block 9, nothing upstream."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    first = client.post("/api/runs", json={"site_id": site_id, "params": {}}).json()["run_id"]
    status = _wait(client, first)
    blocks = _blocks(status)
    assert blocks["grid_route"] in ("done", "cached")
    gr = client.get(f"/api/runs/{first}/blocks/grid_route").json()
    assert gr["status"] == "computed" and gr["roads"]["segments"] > 0
    cur = gr["routes"]["current"]
    assert cur["route_km"] >= cur["straight_km"] - 1e-6
    assert cur["priced_km"] == pytest.approx(cur["road_km"] + 1.5 * cur["offroad_km"], abs=2e-3)
    layer = client.get(f"/api/runs/{first}/layers/grid_route/routes").json()
    assert {f["properties"]["key"] for f in layer["features"]} == set(gr["routes"])
    b9 = client.get(f"/api/runs/{first}/blocks/block9").json()
    row = next(x for x in b9["grid_comparison"]["distances"] if x["key"] == "current")
    assert row["priced_by"] == "route along the roads"
    assert row["priced_km"] == pytest.approx(cur["priced_km"], abs=1e-3)
    params = {"assumptions": {"block9.grid_offroad_multiplier": 3.0}}
    second = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()
    status = _wait(client, second["run_id"])
    for lens in graph.LENSES:
        blocks = _blocks(status, lens)
        assert blocks["grid_route"] == "done" and blocks["block9"] == "done", blocks
        assert all(blocks[f"block{i}"] == "cached" for i in range(1, 9)), blocks


def test_moving_the_power_house_reruns_block7_onward(client: TestClient) -> None:
    """Block 5's plot analysis (its plots, their land checks, the solar fetch) stays cached; its
    light pick step re-runs and puts the power house where it moved. Block 6 serves block 7's
    losses: it re-runs only when they move. With the connection cost cap off (the public model) the
    load block 6 serves is block 4's, with no safety margin on top while its switch is off, the
    default, and its year of losses is block 7's own, which block 9 prices at the generation
    cost."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    base = {"assumptions": {"block9.operating_model": "public", "block3.population_growth": 0}}
    first = client.post("/api/runs", json={"site_id": site_id, "params": base}).json()["run_id"]
    _wait(client, first)
    b6 = client.get(f"/api/runs/{first}/blocks/block6").json()
    b7 = client.get(f"/api/runs/{first}/blocks/block7").json()
    if b7["status"] == "computed":
        lost = b6["network_losses"]["annual_kwh"]["value"]
        assert lost == pytest.approx(b7["losses"]["annual_kwh"]["value"], rel=1e-3)
        energy = b6["energy_kwh"]
        meters = energy["load_at_meters"]["value"]
        assert energy["safety_margin"]["value"] == 0.0
        assert energy["load"]["value"] == pytest.approx(meters + lost, abs=2e-3)
        b9 = client.get(f"/api/runs/{first}/blocks/block9").json()
        tl = b9["technical_losses"]
        assert tl["annual_kwh"] == pytest.approx(lost, abs=0.1)
        cost = lost * b6["lcoe_usd_kwh"]["value"]
        assert tl["cost_usd_year"] == pytest.approx(cost, rel=1e-3)
        per_kwh = cost / energy["load_at_meters"]["value"]
        # The losses are under a quarter of what they were, so the figure block 9 prints to five
        # places is compared at those five places
        assert tl["usd_per_kwh_sold"] == round(per_kwh, 5)
        # block 9 compares the operating models on block 8's own staff costs
        b8 = client.get(f"/api/runs/{first}/blocks/block8").json()
        staff8 = sum(o["by_year"][0] for o in b8["opex_lines"] if o["line"].startswith("staff_"))
        row = next(m for m in b9["operating_models"] if m["model"] == "public")
        assert row["staff_usd_year1"] == pytest.approx(staff8, abs=0.05)
    b5 = client.get(f"/api/runs/{first}/blocks/block5").json()
    moved = [b5["root"]["lon"] + 0.0006, b5["root"]["lat"]]  # about 60 m east
    changes: list[dict[str, object]] = [{"root_point": moved}]
    if len(b5["candidates"]) > 1:
        changes.append({"plot_rank": 2})
    upstream = ("block1", "block2", "block3", "block4", "block5")
    for change in changes:
        run = client.post("/api/runs", json={"site_id": site_id, "params": {**base, **change}})
        status = _wait(client, run.json()["run_id"])
        blocks = _blocks(status)
        assert all(blocks[b] == "cached" for b in upstream), (change, blocks)
        # the pick alone re-runs in block 5, and moves the power house
        assert blocks["block5_pick"] == "done", (change, blocks)
        rid = run.json()["run_id"]
        pick = client.get(f"/api/runs/{rid}/blocks/block5_pick").json()
        if "plot_rank" in change:
            assert pick["chosen"]["rank"] == 2 and pick["how"] == "picked_by_user"
            assert pick["root"]["source"] == "plot 2, picked by the user"
        else:
            assert pick["chosen"] is None and pick["how"] == "placed_by_user"
            assert [pick["root"]["lon"], pick["root"]["lat"]] == pytest.approx(moved)
        assert blocks["block7_route"] == "done" and blocks["block7"] == "done", (change, blocks)
        assert blocks["block6"] in ("done", "cached"), (change, blocks)
        assert blocks["block9"] == "done", (change, blocks)
        b7 = client.get(f"/api/runs/{run.json()['run_id']}/blocks/block7").json()
        assert b7["status"] in ("computed", "infeasible"), b7.get("message")


def test_the_plot_search_waits_for_the_verdict_and_the_move_waits_for_the_user(
    client: TestClient,
) -> None:
    """Block 5's other plots are weighed only when the kept design's LV run from the power house
    passes the reach, and after the verdict, which uses the current plot. A recommended plot waits
    for the user, whose move is the same pinned rerun a drag starts; only a batch run moves by
    itself. LV only on a small site runs past the 1.0 km reach; a threshold below zero makes the
    cheapest plot the recommendation."""
    small = shapely.box(LON0 - 0.006, LAT0 - 0.006, LON0 + 0.006, LAT0 + 0.006)
    site_id = _post(client, small, name="small", auto_run=False)["site"]["site_id"]
    edits = {
        "block9.operating_model": "public",
        "block7.mv_option": "lv_only",
        "block7.power_house_move_min_saving": -0.01,
    }
    base = {"mode": "fixed_offer", "assumptions": edits}
    run_id = client.post("/api/runs", json={"site_id": site_id, "params": base}).json()["run_id"]
    status = _wait(client, run_id)
    assert status["run"]["status"] == "done" and status["run"]["moved_to"] is None
    for lens in graph.LENSES:
        blocks = _rows(status, lens)
        assert blocks["block7_plots"]["started_at"] >= blocks["affordability"]["finished_at"]
    gate = client.get(f"/api/runs/{run_id}/blocks/block7").json()["choice"]["plot_search"]
    assert gate["status"] == "needed" and "past the 1,000 m reach" in gate["reason"]
    plots = client.get(f"/api/runs/{run_id}/blocks/block7_plots").json()
    assert plots["status"] == "considered" and plots["gate"] == gate
    rec = plots["recommended_plot"]
    assert rec["rank"] == plots["plots"][0]["rank"] and rec["rank"] != 1
    assert plots["move"].startswith("the user applies the move")
    # the user's click: the same pinned rerun a drag starts, blocks 1 to 5 from the cache
    moved = client.post(f"/api/runs/{run_id}/move")
    assert moved.status_code == 200, moved.text
    new = _wait(client, moved.json()["run_id"])
    params = new["run"]["params"]
    assert params["plot_rank"] == rec["rank"] and params["root_point"] is None
    assert params["power_house_move"]["from_run"] == run_id
    assert params["power_house_move"]["to_plot_rank"] == rec["rank"]
    after = _blocks(new)
    assert all(after[f"block{i}"] == "cached" for i in range(1, 6)), after
    pick = client.get(f"/api/runs/{new['run']['run_id']}/blocks/block5_pick").json()
    assert pick["how"] == "recommended_by_block7" and pick["chosen"]["rank"] == rec["rank"]
    again = client.get(f"/api/runs/{new['run']['run_id']}/blocks/block7_plots").json()
    assert again["recommended_plot"] is None
    assert client.post(f"/api/runs/{new['run']['run_id']}/move").status_code == 409
    # batch mode: no user to click, the orchestrator moves by itself
    batch = {**base, "batch": True}
    first = client.post("/api/runs", json={"site_id": site_id, "params": batch}).json()["run_id"]
    status = _wait(client, first)
    follow = status["run"]["moved_to"]
    assert follow is not None
    cont = _wait(client, follow)
    assert cont["run"]["params"]["plot_rank"] == rec["rank"] and cont["run"]["params"]["batch"]
    # the planner's recommendation leads the move of the run's one power house
    assert cont["run"]["params"]["power_house_move"]["lens"] == "planner"
    assert cont["run"]["moved_to"] is None  # at most one move a run


def _stamp(x: str) -> dt.datetime:
    return dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))


def test_where_they_never_meet_the_loop_names_the_smallest_subsidy(client: TestClient) -> None:
    """With PV modules at ten times their price the cost outruns every tariff the loop reads. The
    result says so, with the tariff whose subsidy per connection is smallest over the whole range
    (from the lowest tariff the loop runs to the ceiling), that subsidy and the gap per kWh there on
    the full year, the curve it was read from and whether one tariff stands out; only the steps
    after the edited unit cost re-run."""
    from gisele.api.affordability import least_subsidy_headline, statement_text, with_range
    from gisele.core.block9.loop import LoopParams

    body = _post(client, SITE, name="village", auto_run=False)
    # on block 4's own loads (v2 off): v2's productive load lets price and uptake meet here
    params = {"assumptions": {"catalogue.pv_module": 2.0}, "productive_v2": "off"}
    run = client.post("/api/runs", json={"site_id": body["site"]["site_id"], "params": params})
    _wait(client, run.json()["run_id"])
    rid = run.json()["run_id"]
    aff = client.get(f"/api/runs/{rid}/blocks/affordability").json()
    assert aff["status"] == "never_meet" and aff["verdict"].startswith("No tariff"), aff
    ls = aff["least_subsidy"]
    assert aff.get("least_gap") is None
    lo, hi = ls["searched_usd_kwh"]
    # the whole range, below the offer too
    assert lo == pytest.approx(LoopParams().min_tariff) and hi == aff["ceiling_usd_kwh"]
    assert lo < aff["passes"][0]["tariff_usd_kwh"]
    assert lo <= ls["tariff_usd_kwh"] <= hi
    assert ls["subsidy_pv_per_connection_usd"] > 0 and ls["gap_usd_kwh"] > 0
    at = ls["at"]
    assert at["subsidy_pv_per_connection_usd"] == ls["subsidy_pv_per_connection_usd"]
    assert at["cost_reflective_usd_kwh"] - at["tariff_usd_kwh"] == pytest.approx(
        ls["gap_usd_kwh"], abs=1e-4
    )
    assert at["supply"]["resolution"].startswith("8,760 hours")
    # the offer run again on representative days opens the search, then the grid
    rules = [r["rule"] for r in ls["scan"]]
    assert rules[0].endswith("the offer again, on representative days")
    assert all(r.startswith("the least-subsidy search") for r in rules)
    # the headline stays at or below the affordable tariff when block 9 has one inside the range,
    # the whole range's smallest beside it
    b9 = client.get(f"/api/runs/{rid}/blocks/block9").json()
    t_a = b9["tariffs"]["affordable"]["tariff_usd_kwh"]
    bound = ls["bound_usd_kwh"]
    if t_a is not None and lo * 1.01 < t_a < hi * 0.99:
        assert bound == pytest.approx(t_a, abs=1e-4) and ls["tariff_usd_kwh"] <= bound + 1e-9
        assert ls["bound_basis"].startswith(f"at or below USD {bound:.3f}/kWh, the affordable")
        assert aff["statement"]["bound_usd_kwh"] == bound
        # the headline first: the whole range's smallest is the next step's, which lands after every
        # page step on both lenses
        assert ls["range"] == "pending" and ls["unbounded"] is None
        assert max(r["tariff_usd_kwh"] for r in ls["curve"]) <= hi
        rg = client.get(f"/api/runs/{rid}/blocks/affordability_range").json()
        assert rg["status"] == "computed", rg
        merged = with_range(aff, rg)
        mls = merged["least_subsidy"]
        assert mls["range"] == "done"
        # the words with no figure name where the whole range's smallest sits once it lands
        assert rg["where"] in ("floor", "interior", "ceiling", "priced_out"), rg["where"]
        assert merged["verdict"] == least_subsidy_headline(rg["where"])
        m_tariffs = [r["tariff_usd_kwh"] for r in mls["curve"]]
        assert m_tariffs == sorted(m_tariffs) and max(m_tariffs) > bound
        ub = mls["unbounded"]
        if ub is not None:
            assert ub["tariff_usd_kwh"] > bound and ub["at"]["supply"]["resolution"].startswith(
                "8,760 hours"
            )
            assert merged["statement"]["unbounded"]["tariff_usd_kwh"] == ub["tariff_usd_kwh"]
            full = statement_text(merged["statement"], at, ub) or ""
            assert f"Without that bound it is smallest at USD {ub['tariff_usd_kwh']:.3f}" in full
        rows = client.get(f"/api/runs/{rid}").json()["blocks"]
        background = (
            "affordability_range",
            "block6_mgpy",
            "block6_wind_check",
            "block6_biomass_check",
        )
        pages_done = max(
            _stamp(r["finished_at"])
            for r in rows
            if r["block"].split("@")[0] not in background and r.get("finished_at")
        )
        for r in rows:
            if r["block"].startswith("affordability_range") and r.get("started_at"):
                assert _stamp(r["started_at"]) >= pages_done, r
    else:
        assert bound is None and ls["bound_basis"].startswith("no bound")
    # the smallest is no larger than any other point the search counted at or below the bound: the
    # grant per connection, the tariff shortfall beside it
    counted = [
        r
        for r in ls["curve"]
        if r["counted"] and (bound is None or r["tariff_usd_kwh"] <= bound + 1e-9)
    ]
    assert ls["grant_loop_usd"] <= min(r["grant_per_connection_usd"] for r in counted) + 1e-6
    assert ls["grant_per_connection_usd"] == at["grant_per_connection_usd"] > 0
    assert at["gap"]["grant"]["capital_pv_usd"] == at["gap"]["capital"]["pv_usd"]
    assert all(r["subsidy_pv_per_connection_usd"] is not None for r in counted)
    tariffs = [r["tariff_usd_kwh"] for r in ls["curve"]]
    assert tariffs == sorted(tariffs) and {r["from"] for r in ls["curve"]} >= {"grid", "offer"}
    # what says whether one tariff stands out, and the words from the point's fields
    assert ls["end"] in (None, "floor", "ceiling") and isinstance(ls["flat"], bool)
    assert lo <= ls["near_usd_kwh"][0] <= ls["tariff_usd_kwh"] <= ls["near_usd_kwh"][1] <= hi
    st = aff["statement"]
    assert st["id"] == "least_subsidy" and st["tariff_usd_kwh"] == ls["tariff_usd_kwh"]
    words = statement_text(st, at)
    assert words and f"USD {ls['subsidy_pv_per_connection_usd']:.0f} per connection" in words
    # the first sentence is complete from the headline alone: the tariff, the subsidy per connection
    # and the share connecting
    if bound is not None:
        first = words.split(". No tariff")[0]
        assert f"USD {ls['tariff_usd_kwh']:.3f}/kWh" in first
        assert f"{100 * ls['connection_share_p50']:.1f}% of households connecting" in first
    # public loads billed at the regulated tariff, in words on block 9's offer
    assert b9["offer"]["public_billing"]["text"].startswith("Public loads billed at")


def test_the_affordability_loop_meets_or_says_it_never_does(client: TestClient) -> None:
    """Its first pass is the run's own, at the offer; it ends at a fixed point (sized again on the
    full year) or says why price and uptake never meet. Fixed-offer mode reports the gap at the
    offer, and only the loop step re-runs."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    first = client.post("/api/runs", json={"site_id": site_id, "params": {}}).json()["run_id"]
    status = _wait(client, first)
    blocks = _blocks(status)
    assert blocks["affordability"] in ("done", "cached"), status
    aff = client.get(f"/api/runs/{first}/blocks/affordability").json()
    b3 = client.get(f"/api/runs/{first}/blocks/block3").json()
    b9 = client.get(f"/api/runs/{first}/blocks/block9").json()
    assert aff["mode"] == "cost_reflective"
    assert aff["status"] in ("fixed_point", "never_meet", "not_converged"), aff["message"]
    passes = aff["passes"]
    assert passes[0]["tariff_usd_kwh"] == pytest.approx(b3["offer"]["tariff_usd_per_kwh"]["value"])
    cr = b9["tariffs"]["cost_reflective"]["tariff_usd_kwh"]
    assert passes[0]["cost_reflective_usd_kwh"] == pytest.approx(cr, abs=1e-5)
    # bracketed but not settled after max_passes, the loop runs as many passes again in the bracket
    # only, each one marked so
    most = aff["parameters"]["max_passes"]["value"]
    assert len(passes) <= 1 + 2 * most
    assert all("(the bracket's extra passes)" in q["rule"] for q in passes[1 + most :])
    if aff["status"] == "fixed_point":
        last = passes[-1]
        assert abs(last["gap_usd_kwh"]) <= max(0.002, 0.01 * last["tariff_usd_kwh"])
        fp = aff["fixed_point"]
        assert fp["tariff_usd_kwh"] == pytest.approx(last["tariff_usd_kwh"])
        # never on the ceiling, nor needing it
        top = aff["ceiling_usd_kwh"] - 1e-9
        assert last["tariff_usd_kwh"] < top and last["cost_reflective_usd_kwh"] < top
        assert fp["supply"]["resolution"].startswith("8,760 hours")
        h = fp["households"]
        assert h["p10"] <= h["p50"] <= h["p90"]
        assert fp["costs"]["capex_usd"] > 0
    else:
        assert aff["message"] and aff["fixed_point"] is None
    gapped = ("above_ceiling", "households_priced_out")
    if aff["status"] == "never_meet" and aff["reason"] in gapped:
        # The result says so, with the tariff whose subsidy is smallest
        ls = aff["least_subsidy"]
        lo, hi = ls["searched_usd_kwh"]
        assert lo <= ls["tariff_usd_kwh"] <= hi and aff["verdict"].startswith("No tariff")
        assert ls["at"]["supply"]["resolution"].startswith("8,760 hours")
        assert all(r["rule"].startswith("the least-subsidy search") for r in ls["scan"][1:])
    else:
        assert aff["least_subsidy"] is None and aff["verdict"] is None
    for row in passes[1:]:
        assert row["rule"]
    # the business page charts block 9's year-by-year table through the table endpoint
    table = client.get(f"/api/runs/{first}/blocks/block9/table/annual").json()
    assert {"year", "project_real_usd"} <= set(table["columns"]) and table["rows"] > 0
    assert len(table["data"]["year"]) == table["rows"]
    assert client.get(f"/api/runs/{first}/blocks/block9/table/Annual").status_code == 404
    assert client.get(f"/api/runs/{first}/blocks/block9/table/nothing").status_code == 404
    # fixed-offer mode: the gap at the offer, blocks 1 to 9 from the cache
    params = {"mode": "fixed_offer"}
    second = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()
    status = _wait(client, second["run_id"])
    blocks = {b["block"]: b["status"] for b in status["blocks"]}
    assert all(
        s == "cached"
        for b, s in blocks.items()
        if graph.split_branch(b)[0]
        not in ("affordability", "block9_rates", "row11_study", "affordability_range")
    ), blocks
    fixed = client.get(f"/api/runs/{second['run_id']}/blocks/affordability").json()
    assert fixed["status"] == "fixed_offer" and fixed["passes"] == []
    assert fixed["at_offer"]["gap"]["capital"] == b9["gap"]["capital"]


def test_the_supply_preview_and_block7s_losses(client: TestClient) -> None:
    """Block 6 sizes a preview on the meters alone as soon as the load and the cost cap land; page 7
    shows it until the full sizing with the network's losses replaces it, and only the full sizing
    feeds blocks 8 and 9. Block 7 waits for the preview, values each design's losses at its
    generation cost and chooses on lifetime cost; it reports its losses on the load block 6 serves,
    after the cap, so the two agree within 1% with the cap off (the public model) and on (the
    private model's default cap, which leaves buildings of the test village out)."""
    body = _post(client, SITE, name="village", auto_run=False)
    site_id = body["site"]["site_id"]
    no_growth = {"block3.population_growth": 0}
    cases = {
        "cap off": {"block9.operating_model": "public", **no_growth},
        "cap on": {"block9.operating_model": "private_local", **no_growth},
    }
    for label, edits in cases.items():
        run = client.post("/api/runs", json={"site_id": site_id, "params": {"assumptions": edits}})
        run_id = run.json()["run_id"]
        status = _wait(client, run_id)
        rows = _rows(status)
        get = {
            b: client.get(f"/api/runs/{run_id}/blocks/{b}").json()
            for b in ("block7_connect", "block6_preview", "block6", "block7", "block8", "block9")
        }
        cap, pv, b6, b7, b8 = (get[b] for b in list(get)[:5])
        assert (cap["status"] == "off") == (label == "cap off"), label
        if label == "cap on":
            assert cap["counts"]["buildings"] > 0  # the cap leaves someone out
        assert pv["status"] == "computed" and "representative days" in pv["resolution"]
        assert not pv["network_losses"] and not pv["sensitivities"]
        # blocks 8 and 9 read the full sizing, never the preview
        assert b6["resolution"].startswith("8,760 hours")
        pv_line = next(x for x in b8["capex_lines"] if x["line"] == "pv_module")
        assert pv_line["quantity"] == pytest.approx(b6["sizes"]["pv_kwp"]["value"], abs=1e-3)
        assert get["block9"]["technical_losses"]["annual_kwh"] is not None
        # the preview comes first, block 7 after it, the full sizing after block 7
        if all(rows[b]["status"] == "done" for b in ("block6_preview", "block7", "block6")):
            assert rows["block6_preview"]["finished_at"] <= rows["block7"]["started_at"]
            assert rows["block7"]["finished_at"] <= rows["block6"]["started_at"]
        if b7["status"] != "computed":
            continue
        ch = b7["choice"]
        assert ch["chosen_on"] == "lifetime cost"
        assert ch["loss_value_usd_kwh"] == pytest.approx(pv["lcoe_usd_kwh"]["value"], abs=1e-4)
        lost6 = b6["network_losses"]["annual_kwh"]["value"]
        assert lost6 == pytest.approx(b7["losses"]["annual_kwh"]["value"], rel=0.01), label


def test_a_finished_runs_reads_carry_a_tag_and_a_304(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A done run's outputs answer with a weak ETag and a set lifetime, the same bytes as before,
    and a 304 for the tag sent back; the run's own record, which a rename changes, has none."""
    from gisele.api import http_cache as hc

    run_id = _post(client, SITE)["run"]["run_id"]
    assert _wait(client, run_id)["run"]["status"] == "done"
    url = f"/api/runs/{run_id}/blocks/block1"
    first = client.get(url)
    assert first.status_code == 200 and first.headers["etag"].startswith('W/"')
    assert first.headers["cache-control"] == hc.FINISHED_RUN_CACHE
    assert first.headers["etag"] == hc.etag_of(first.content).decode()
    again = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    assert "etag" not in client.get(f"/api/runs/{run_id}").headers
    pv = client.get(f"/api/runs/{run_id}/pv-siting")
    assert pv.status_code == 200 and pv.json()["status"] == "off" and pv.headers["etag"]
    # its layout still to come on a done run: never kept by a browser
    from gisele.api import pv_siting

    monkeypatch.setattr(pv_siting, "page", lambda store, rid, a: {"status": "not_started"})
    pv = client.get(f"/api/runs/{run_id}/pv-siting")
    assert pv.status_code == 200 and pv.json()["status"] == "not_started"
    assert pv.headers["cache-control"] == "no-store" and "etag" not in pv.headers
