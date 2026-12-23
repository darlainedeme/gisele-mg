"""The Assumptions drawer and assumption sets, on the synthetic site."""

from __future__ import annotations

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


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory):  # type: ignore[no-untyped-def]
    MEMO.clear()
    return synthetic.build(tmp_path_factory.mktemp("asm_data"))


@pytest.fixture(scope="module")
def client(ctx, tmp_path_factory: pytest.TempPathFactory) -> TestClient:  # type: ignore[no-untyped-def]
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("asm_home"))
    return TestClient(app)


def _site(client: TestClient) -> str:
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["site"]["site_id"])


def _run(client: TestClient, site_id: str, params: dict) -> tuple[str, dict[str, str]]:
    r = client.post("/api/runs", json={"site_id": site_id, "params": params})
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    status = client.get(f"/api/runs/{run_id}").json()
    assert status["run"]["status"] == "done", status
    return run_id, {b["block"]: b["status"] for b in status["blocks"]}


FIXED = {"mode": "fixed_offer"}  # the loop is not what these tests look at


def test_the_drawer_lists_every_input_with_its_default_source_and_tag(
    client: TestClient,
) -> None:
    from gisele.api.assumptions import param_tables
    from gisele.core.costs import parse_catalogue
    from gisele.data import adapters

    site = _site(client)
    run_id, _ = _run(client, site, FIXED)
    body = client.get(f"/api/runs/{run_id}/assumptions").json()
    rows = body["rows"]
    keys = {r["key"] for r in rows}
    # every parameter of blocks 1 to 9, the cost of capital and the loop
    for prefix, (defaults, _) in param_tables({}, "private_local").items():
        assert {f"{prefix}.{n}" for n in defaults} <= keys, prefix
    # every unit cost, the country's row, the offer, the supply and run settings
    text, _ = adapters.COST_CATALOGUE.text(None)
    assert {f"catalogue.{rid}" for rid in parse_catalogue(text)} <= keys
    assert "country.diesel_usd_l" in keys and "country.vat_rate" in keys
    assert {"offer.tariff_usd_per_kwh", "supply.configuration", "run.mode"} <= keys
    assert "run.lens" not in keys  # a view, not an input
    for r in rows:
        assert set(r) >= {"value", "unit", "default", "source", "tag", "edited", "reruns"}
        assert r["tag"] in ("default", "proxy", "measured", "user", "reference"), r
    # nothing edited but the run's mode, which these tests set to fixed-offer
    assert body["edited"] == 1 and {r["key"] for r in rows if r["edited"]} == {"run.mode"}
    # a block that has run reports the value it used: block 7's cap follows the model
    # that leads under the lens, public under the planner (the page's default lens), a
    # local private developer under the investor
    cap = next(r for r in rows if r["key"] == "block7.connection_cost_cap_on")
    assert cap["value"] is False and "public" in cap["note"] and not cap["edited"]
    model = next(r for r in rows if r["key"] == "block9.operating_model")
    assert model["value"] == model["default"] == "public" and model["tag"] == "default"
    investor = client.get(f"/api/runs/{run_id}/assumptions?lens=investor").json()
    assert investor["lens"] == "investor" and investor["edited"] == 1
    irows = {r["key"]: r for r in investor["rows"]}
    cap = irows["block7.connection_cost_cap_on"]
    assert cap["value"] is True and "private_local" in cap["note"] and not cap["edited"]
    assert irows["block9.operating_model"]["value"] == "private_local"
    assert irows["block8.operating_model"]["value"] == "private_local"
    # public loads billed at the country's regulated tariff, tagged default, the billing and who
    # pays in words beside it
    pub = irows["block9.public_tariff_usd_kwh"]  # Mozambique's: MZN 6.63, USD 0.1039
    assert pub["default"] == pytest.approx(0.1039) and pub["value"] == pytest.approx(0.1039)
    assert pub["tag"] == "default" and not pub["edited"]
    assert "regulated tariff" in str(pub["note"]) and "MZN 6.63" in str(pub["note"])
    bill = irows["block9.public_billing"]
    assert bill["value"] == "regulated" and bill["tag"] == "default"
    assert str(bill["note"]).startswith("Public loads billed at USD")
    assert "paid by the ministry's or the facility's budget" in str(bill["note"])
    # A line the operating-cost factor scales shows the rate the run applied, staff (no longer
    # scaled) do not
    om = next(r for r in rows if r["key"] == "catalogue.om_pv")
    assert "applied in this run: 1 x 0.168 = 0.168 % of PV capex/yr" in str(om["note"])
    assert "applied in this run" in str(irows["catalogue.insurance"]["note"])
    assert "applied in this run" not in str(irows["catalogue.staff_guard"]["note"])
    # precompute inputs are listed, and say why they are not edited here
    road = next(r for r in rows if r["key"] == "block2.road_search_m")
    assert road["editable"] is False and "precompute" in road["reason"]


def test_edits_are_tagged_user_or_measured_and_rerun_only_downstream(
    client: TestClient,
) -> None:
    site = _site(client)
    first, _ = _run(client, site, FIXED)
    params = {
        **FIXED,
        "assumptions": {
            "block3.wiring_usd": 90.0,  # a what-if: U
            "catalogue.meter_1ph": {"value": 95.0, "measured": True, "note": "quote"},  # M
        },
    }
    second, blocks = _run(client, site, params)
    rows = {r["key"]: r for r in client.get(f"/api/runs/{second}/assumptions").json()["rows"]}
    w, m = rows["block3.wiring_usd"], rows["catalogue.meter_1ph"]
    assert w["edited"] and w["tag"] == "user" and w["value"] == 90.0 and w["default"] == 145.0
    assert m["edited"] and m["tag"] == "measured" and m["value"] == 95.0
    assert all(blocks[b] == "cached" for b in ("block1", "block2", "block5", "block7_route"))
    assert blocks["block3"] == "done"
    # block 1's own input re-runs block 1 and what reads its output (block 9 and the
    # loop), not the grid route, which keys on block 1's connection points alone
    params = {**FIXED, "assumptions": {"block1.asof_candidates": 5}}
    _, blocks = _run(client, site, params)
    rerun = {
        "block1",
        "block9",
        "affordability",
        "block9_rates",
        "row11_study",
        "affordability_range",
    }
    assert {"block9@planner", "block9@investor", "affordability@investor"} <= set(blocks)
    assert all(s == "done" for b, s in blocks.items() if graph.split_branch(b)[0] in rerun)
    assert all(s == "cached" for b, s in blocks.items() if graph.split_branch(b)[0] not in rerun), (
        blocks
    )
    # the twin's household rule re-runs block 2 and changes its households; block 1 counts its
    # population's households by the same rule, so it re-runs too
    params = {**FIXED, "assumptions": {"block2.household_area_m2": 60.0}}
    third, blocks = _run(client, site, params)
    assert blocks["block2"] == "done" and blocks["block1"] == "done"
    before = client.get(f"/api/runs/{first}/blocks/block2").json()
    after = client.get(f"/api/runs/{third}/blocks/block2").json()
    assert after["summary"]["households"]["value"] > before["summary"]["households"]["value"]
    assert after["parameters"]["household_area_m2"]["tag"] == "user"
    # a country-table edit applies to this run: the blocks that read the row re-run,
    # the twin, the siting and the routing do not
    params = {**FIXED, "assumptions": {"country.diesel_usd_l": {"value": 1.75, "measured": True}}}
    fourth, blocks = _run(client, site, params)
    assert all(blocks[b] == "cached" for b in ("block2", "block5", "block7_route")), blocks
    assert blocks["block6@planner"] == blocks["block6@investor"] == "done"
    supply = client.get(f"/api/runs/{fourth}/blocks/block6").json()
    assert supply["fuel"]["diesel_usd_l"]["value"] == 1.75
    row = next(
        r
        for r in client.get(f"/api/runs/{fourth}/assumptions").json()["rows"]
        if r["key"] == "country.diesel_usd_l"
    )
    assert row["edited"] and row["tag"] == "measured" and row["value"] == 1.75


# three full runs, one in a fresh app with no cache: about 265 s alone, over the suite's 300 s on a
# slow runner
@pytest.mark.timeout(900)
def test_an_exported_set_imports_back_and_reproduces_the_run_byte_for_byte(
    client: TestClient, ctx, tmp_path_factory: pytest.TempPathFactory
) -> None:  # type: ignore[no-untyped-def]
    """B12 on the full CSV: export the run's every input, import the file into a fresh app with no
    cache, and every block's output is the same to the byte."""
    site = _site(client)
    params = {
        "mode": "fixed_offer",
        "offer": {"tariff_usd_per_kwh": 0.2, "connection_fee_usd": 10.0, "tag": "measured"},
        "assumptions": {
            "block1.asof_candidates": 5,
            "block2.max_sections": 6,
            "block3.wiring_usd": 90.0,
            "block7.pole_span_m": 50.0,
            "block9.affordable_share_of_offer": 0.8,
            "catalogue.meter_1ph": {"value": 95.0, "measured": True},
            "country.diesel_usd_l": 1.6,
            "finance.debt_share": 0.5,
            "loop.max_passes": 6,
        },
    }
    first, _ = _run(client, site, params)
    text = client.get(f"/api/runs/{first}/assumptions.csv").text
    assert text.splitlines()[0] == "page,subject,id,name,default,current,unit,tag,source,blocks_fed"
    # a fresh app with no cache: the file on the same polygon computes every block again,
    # to the same bytes
    fresh = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("asm_fresh"))
    )
    site2 = _site(fresh)
    base, _ = _run(fresh, site2, {})
    back = fresh.post(f"/api/runs/{base}/assumptions", json={"text": text}).json()
    assert back["errors"] == [], back["errors"]
    second = back["run_id"]
    wait_finished(fresh.app.state.services()[0], second)  # type: ignore[attr-defined]

    def shas(c: TestClient, run_id: str) -> dict[str, str]:
        st = c.get(f"/api/runs/{run_id}").json()
        return {b["block"]: b["output_sha256"] for b in st["blocks"]}

    assert shas(fresh, second) == shas(client, first)


def test_the_full_csv_round_trips_to_the_same_run_key(client: TestClient) -> None:
    """C1: the file has a row for every parameter of every block; imported unchanged it
    gives the same run key (the same run); one value edited, the new run computes again
    exactly the steps the graph says and takes the rest from the cache."""
    import csv
    import io

    from gisele.api.assumptions import FULL_COLUMNS, param_tables
    from gisele.core import graph
    from gisele.core.costs import parse_catalogue
    from gisele.data import adapters

    site = _site(client)
    run_id, _ = _run(client, site, FIXED)
    text = client.get(f"/api/runs/{run_id}/assumptions.csv").text
    rows = list(csv.DictReader(io.StringIO(text)))
    assert tuple(rows[0]) == FULL_COLUMNS
    ids = {r["id"] for r in rows}
    for prefix, (defaults, _) in param_tables({}, "private_local").items():
        assert {f"{prefix}.{n}" for n in defaults} <= ids, prefix
    cat, _ = adapters.COST_CATALOGUE.text(None)
    assert {f"catalogue.{rid}" for rid in parse_catalogue(cat)} <= ids
    assert {"offer.tariff_usd_per_kwh", "supply.configuration", "run.mode"} <= ids
    assert all(r["page"] in graph.PAGES and r["subject"] for r in rows), rows[:3]
    fed = {r["id"]: r["blocks_fed"].split() for r in rows}
    assert fed["block6.max_unserved_share"] == [
        "block6_preview",
        "block6",
        "block6_mgpy",
        "block6_wind_check",
        "block6_biomass_check",
    ]
    # unchanged: the same run key, so the same run, from either lens's file (the lens a
    # view of the one run, the defaults it leads with are not edits)
    same = client.post(f"/api/runs/{run_id}/assumptions", json={"text": text}).json()
    assert same["errors"] == [] and same["same_run_key"] and same["changed"] == []
    assert same["run_id"] == run_id and same["cached"] is True
    itext = client.get(f"/api/runs/{run_id}/assumptions.csv?lens=investor").text
    assert itext != text  # the investor's operating model and cost cap
    body = {"text": itext, "lens": "investor"}
    same = client.post(f"/api/runs/{run_id}/assumptions", json=body).json()
    assert same["errors"] == [] and same["same_run_key"] and same["changed"] == []
    # one value edited: exactly the graph's steps compute again
    edited = []
    for r in rows:
        if r["id"] == "block8.savings_rate_real":
            r = {**r, "current": "0.07"}
        edited.append(r)
    sink = io.StringIO()
    w = csv.DictWriter(sink, fieldnames=list(FULL_COLUMNS), lineterminator="\n")
    w.writeheader()
    w.writerows(edited)
    out = client.post(f"/api/runs/{run_id}/assumptions", json={"text": sink.getvalue()}).json()
    assert out["errors"] == [] and out["changed"] == ["block8.savings_rate_real"]
    assert out["recompute"] == graph.reruns("block8.savings_rate_real")
    assert out["recompute"] == [
        "block8",
        "block9",
        "affordability",
        "block9_rates",
        "row11_study",
        "affordability_range",
        "block6_mgpy",
    ]
    new = out["run_id"]
    wait_finished(client.app.state.services()[0], new)  # type: ignore[attr-defined]
    blocks = {b["block"]: b["status"] for b in client.get(f"/api/runs/{new}").json()["blocks"]}
    # on both lenses, and nothing else (the steps this app runs: the test profile leaves
    # MicroGridsPy out)
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    done = {b for b, st in blocks.items() if st == "done"}
    assert done == {
        graph.branch_name(b, x) for b in out["recompute"] if b in orch.specs for x in graph.LENSES
    }
    row = next(
        r
        for r in client.get(f"/api/runs/{new}/assumptions").json()["rows"]
        if r["key"] == "block8.savings_rate_real"
    )
    assert row["edited"] and row["value"] == 0.07 and row["tag"] == "user"
    # an unknown id and a wrong unit are refused with their line, and nothing starts
    bad = text + "costs,general,block6.no_such,no_such,1,2,,user,,\n"
    bad = bad.replace(",block6.diesel_usd_l,diesel_usd_l,", ",block6.diesel_usd_l,diesel_usd_l,")
    lines = bad.splitlines()
    k = next(i for i, ln in enumerate(lines) if ",block6.max_unserved_share," in ln)
    cells = next(csv.reader([lines[k]]))
    cells[FULL_COLUMNS.index("unit")] = "kWh"
    lines[k] = ",".join(f'"{c}"' if "," in c else c for c in cells)
    refused = client.post(
        f"/api/runs/{run_id}/assumptions", json={"text": "\n".join(lines) + "\n"}
    ).json()
    assert "run_id" not in refused and len(refused["errors"]) == 2, refused["errors"]
    assert any("no input 'block6.no_such'" in e for e in refused["errors"])
    assert any("block6.max_unserved_share is in share of energy" in e for e in refused["errors"])


def test_an_import_refuses_what_it_does_not_know(client: TestClient) -> None:
    text = (
        "block,key,value,unit,source,note\n"
        "block3,block3.no_such_input,1,,user,\n"
        'offer,offer.colour,"red",,user,\n'
        "block6,block6.diesel_usd_l,1.3,USD/l,measured,pump survey\n"
    )
    out = client.post("/api/assumptions/import", json={"text": text}).json()
    assert out["lines"] == 1 and len(out["errors"]) == 2
    assert out["assumptions"] == {
        "block6.diesel_usd_l": {"value": 1.3, "measured": True, "note": "pump survey"}
    }


def test_the_household_rule_is_a_choice_of_three(client: TestClient) -> None:
    """The drawer lists the three rules by name, the default homesteads; an import that names
    another is refused with its line; each choice is its own run."""
    import csv
    import io

    from gisele.api.assumptions import FULL_COLUMNS

    site = _site(client)
    run_id, _ = _run(client, site, FIXED)
    rows = {r["key"]: r for r in client.get(f"/api/runs/{run_id}/assumptions").json()["rows"]}
    rule = rows["block2.household_rule"]
    assert rule["value"] == rule["default"] == "homesteads" and rule["editable"]
    assert [c["value"] for c in rule["choices"]] == [
        "homesteads",
        "buildings",
        "buildings_min_area",
    ]
    assert rule["choices"][2]["label"] == "Each building is a household, ignoring small buildings"
    assert rule["subject"] == "households"
    area = rows["block2.household_min_area_m2"]
    assert area["value"] == 15.0 and area["unit"] == "m2" and "choices" not in area
    text = client.get(f"/api/runs/{run_id}/assumptions.csv").text
    lines = list(csv.DictReader(io.StringIO(text)))
    for r in lines:
        if r["id"] == "block2.household_rule":
            r["current"] = "every hut"
    sink = io.StringIO()
    w = csv.DictWriter(sink, fieldnames=list(FULL_COLUMNS), lineterminator="\n")
    w.writeheader()
    w.writerows(lines)
    refused = client.post(f"/api/runs/{run_id}/assumptions", json={"text": sink.getvalue()}).json()
    assert "run_id" not in refused
    assert any("block2.household_rule is one of" in e for e in refused["errors"]), refused
    # each choice is its own run, and the default's choice lands on the default's run
    other, _ = _run(client, site, {**FIXED, "assumptions": {"block2.household_rule": "buildings"}})
    assert other != run_id
    again = client.post(
        "/api/runs", json={"site_id": site, "params": {**FIXED, "assumptions": {}}}
    ).json()
    assert again["run_id"] == run_id and again["cached"]


def test_each_default_carries_its_evidence_beside_an_unchanged_source(
    client: TestClient,
) -> None:
    """Rule 7's evidence through the route: every default row gains its source status, reference and
    recorded source, and keeps the `source` the drawer shows today, the same as the route's own CSV
    export, which never carries the evidence."""
    import csv
    import io

    from gisele.api.parameter_provenance import NOT_SOURCED, _audit

    site = _site(client)
    run_id, _ = _run(client, site, FIXED)
    rows = client.get(f"/api/runs/{run_id}/assumptions").json()["rows"]
    export = client.get(f"/api/runs/{run_id}/assumptions.csv").text
    shown = {r["id"]: r["source"] for r in csv.DictReader(io.StringIO(export))}
    statuses = {"sourced", "proxy", "model choice", NOT_SOURCED}
    defaults = [r for r in rows if r["tag"] == "default"]
    assert defaults
    for r in rows:
        assert str(r.get("source") or "") == shown[r["key"]], r["key"]
        if r["tag"] == "default":
            assert r["source_status"] in statuses, r["key"]
            assert {"reference", "source_evidence"} <= r.keys()
        else:
            assert not {"source_status", "reference", "source_evidence"} & r.keys()
    # a key the audit rules a model choice in every row it has says so through the route
    rulings: dict[str, set[str]] = {}
    for (k, _country), a in _audit().items():
        rulings.setdefault(k, set()).add(a["audit"])
    choices = {k for k, said in rulings.items() if said == {"model_choice"}}
    chosen = [r for r in defaults if r["key"] in choices]
    assert chosen and all(r["source_status"] == "model choice" for r in chosen)
