"""Tests of productive cases."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import productive_cases as pc
from gisele.api import report as rp
from gisele.api.app import create_app
from gisele.api.productive_wiring import CASES_FILE, FOUND
from gisele.core.block4.v2.business import priced
from gisele.core.block4.v2.engine import V0_TO_V2
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("cases_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("cases_home"))
    return TestClient(app)


def _orch(client: TestClient) -> Any:
    return client.app.state.services()[0]  # type: ignore[attr-defined]


@pytest.fixture(scope="module")
def run_id(client: TestClient) -> str:
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "c"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(_orch(client), rid)
    return rid


def _payload(client: TestClient, rid: str) -> dict[str, Any]:
    out = pc.stored(_orch(client).read(rid, "block4", CASES_FILE))
    assert out is not None
    return out


def test_block4_stores_its_cases_beside_an_output_that_holds_none(
    client: TestClient, run_id: str
) -> None:
    orch = _orch(client)
    index = json.loads(orch.read(run_id, "block4", "index.json"))
    assert set(index["files"]) >= {"load_8760.parquet", CASES_FILE}
    b4 = json.loads(orch.read(run_id, "block4", "output.json"))
    assert "business_cases" not in b4 and "kwh_by_activity" not in b4
    payload = _payload(client, run_id)
    assert payload["label"] == "potential" and payload["cases"]
    for c in payload["cases"]:
        assert (c["parts"] is None) == (c["status"] == "not_computed"), c["activity_id"]
    # how each activity is in the run is block 4's own count of it
    found = sum(ld["status"] in FOUND for ld in b4["loads"])
    sized = sum(ld["status"] == "candidate_v2" for ld in b4["loads"])
    in_found = sum(c["in_run"]["found"] for c in payload["cases"])
    pop = payload.get("population_productive")
    if pop:
        # the population plan, on by default: an activity's candidates in the run are its placements
        # active in year 5, the population plan's own count; the cases file names none of their
        # places
        assert not any({"building_id", "lat", "lon"} & set(r) for r in pop["placements"])
        # and v2's own candidates kept beside the plan, every year: the cases file counts both lists
        active = {r["id"] for r in pop["placements"] if 5 in r["years"]}
        kept = set((pop.get("machines") or {}).get("ids", ()))
        assert not active & kept
        assert sum(ld["status"] == "candidate_v2" and ld["id"] in active | kept
                   for ld in b4["loads"]) == len(active) + len(kept)  # fmt: skip
        sized = len(active) + len(kept)
    assert sum(c["in_run"]["candidate"] for c in payload["cases"]) == sized
    mapped = sum(
        ld["status"] in FOUND
        and V0_TO_V2.get(ld["type_id"], ld["type_id"])
        in {c["activity_id"] for c in payload["cases"]}
        for ld in b4["loads"]
    )
    assert in_found == mapped <= found


def test_the_kwh_by_activity_is_the_runs_productive_year(client: TestClient, run_id: str) -> None:
    payload = _payload(client, run_id)
    t = pq.read_table(io.BytesIO(_orch(client).read(run_id, "block4", "load_8760.parquet")))
    years = t.column("year").to_pylist()
    kw = t.column("productive_kw").to_pylist()
    for y, rows in payload["kwh_by_activity"].items():
        total = sum(float(k) for yy, k in zip(years, kw, strict=True) if yy == int(y))
        assert sum(r["kwh"] for r in rows) == pytest.approx(total, rel=1e-5, abs=1e-3), y


def test_a_stored_case_at_the_previews_tariff_gives_its_figures_to_the_cent(
    client: TestClient, run_id: str
) -> None:
    """Test 2: the stored case priced at the tariff the preview computed at gives the
    preview's electricity, operating cost, margin, payback and bill."""
    r = client.post(f"/api/runs/{run_id}/productive_v2", json={})
    assert r.status_code == 200, r.text
    preview = r.json()
    stored = {c["activity_id"]: c for c in _payload(client, run_id)["cases"]}
    compared = 0
    for c in preview["business_cases"]:
        s = stored.get(c["activity_id"])
        if s is None or s["parts"] is None:
            continue
        p = priced(s, preview["tariff_usd_kwh"], preview["reference_tariffs"])
        for f in ("electricity_usd", "opex_usd", "margin_usd", "payback_months", "bill_usd_month"):
            got, want = getattr(p, f), c[f]
            assert (got is None) == (want is None), (c["activity_id"], f)
            if want is not None:
                assert abs(got - want) <= 0.01, (c["activity_id"], f, got, want)
        assert p.payback_at_tariffs == c["payback_at_tariffs"]
        compared += 1
    assert compared >= 2


def test_the_bills_add_up_to_the_productive_energy_block9_bills(
    client: TestClient, run_id: str
) -> None:
    """Test 4: in the same year the bills by activity are block 9's productive kWh at its
    productive tariff, within USD 1."""
    from gisele.api import runner
    from gisele.api.app import AOI
    from tests.api.test_graph_declared import _state_of

    orch = _orch(client)
    run = orch.registry.get_run(run_id)
    site = orch.registry.get_site(run["site_id"])
    aoi = AOI(
        geometry=site["geom"],
        buffer_m=site["buffer_m"],
        crs=site["site_card"]["working_crs"],
        iso3=site["iso3"],
        admin={},
        hash=site["aoi_hash"],
    )
    params = runner.RunParams(**run["params"])
    state = _state_of(orch, run_id, params, aoi, orch.catalogue_digest(aoi))
    # blocks 6 to 9 run per lens: the planner's branch, as the report reads it
    lens = state.branch("planner")
    demand = runner.block9_inputs(lens).demand
    b9 = runner.output_json(lens, "block9")
    b6 = runner.output_json(lens, "block6")
    t = pc.billed_tariff(b9)
    assert t is not None
    served = 1.0 - (rp.num(b6, "shares", "unserved") or 0.0)
    kept = runner.kept_share(lens).get("productive_load", 1.0)
    payload = _payload(client, run_id)
    for year in (1, 5):
        b = pc.bills(payload, year, t, kept, served)
        assert b["year"] == year
        want = float(demand.kwh_productive[year - 1])
        assert abs(b["kwh"] - want) * t <= 1.0, (year, b["kwh"], want)
        assert b["usd_year"] == pytest.approx(b["kwh"] * t)


def test_the_report_shows_the_cases_at_the_billed_tariff(client: TestClient, run_id: str) -> None:
    """Tests 3 and 5: the caption names the tariff block 9 bills a productive kWh at, a
    service shows its bill and the generator spend, never a margin; the old line that the
    cases are not stored goes."""
    r = client.get(f"/api/runs/{run_id}/report.html")
    assert r.status_code == 200
    page = r.text
    # the report names block 9 by its page (Report's reader words)
    assert "the tariff the Business model step bills a productive kWh at" in page
    assert "are not stored with the run" not in page
    assert "bill a year" in page  # the bills table
    assert "collected a year" in page and "A flat energy rate" in page


def test_payback_words_flag_a_life_and_a_case_that_never_pays() -> None:
    """Tests 3 and 6: a margin at or below zero reads "does not pay back"; a payback past the
    machine's catalogue life is flagged."""
    assert rp.payback_words({"payback_months": None}) == "does not pay back"
    assert rp.payback_words({"payback_months": 30.0, "lifetime_years": 12.0}) == "30 months"
    assert (
        rp.payback_words({"payback_months": 200.0, "lifetime_years": 12.0, "beyond_life": True})
        == "200 months, longer than its 12-year life"
    )
    assert rp.in_run_words({"found": 2, "candidate": 0}) == "2 found"
    assert rp.in_run_words({"found": 0, "candidate": 1}) == "sized in"
    assert rp.in_run_words(None) == "not in the run"


def test_the_route_shows_the_stored_cases_and_their_bills(client: TestClient, run_id: str) -> None:
    """Test 8's server side: the Business cases tab with the preview off reads the run's
    cases priced from their stored parts, and each activity's bill."""
    body = client.get(f"/api/runs/{run_id}/productive_cases?lens=planner").json()
    assert body["stored"] is True and body["lens"] == "planner"
    assert body["tariff_usd_kwh"] > 0 and body["business_cases"]
    assert all(c["tariff_usd_kwh"] == body["tariff_usd_kwh"] for c in body["business_cases"])
    rows = body["bills"]["rows"]
    assert rows and sum(r["kwh"] for r in rows) == pytest.approx(body["bills"]["kwh"])


def test_the_bills_reconcile_to_block4s_load_and_are_collected_once(
    client: TestClient, run_id: str
) -> None:
    b = client.get(f"/api/runs/{run_id}/productive_cases?lens=planner").json()
    bills = b["bills"]
    assert bills["billed_kwh"] == pytest.approx(bills["kwh"], rel=1e-5)
    assert abs(bills["unallocated_kwh"]) <= pc.UNALLOCATED_MIN_KWH
    assert not any(r["kind"] == "unallocated" for r in bills["rows"]) and not bills["mismatch"]
    rate = b["payment_rate"]
    assert rate is not None and 0 < rate <= 1 and bills["collection"] == rate
    assert bills["collected_usd_year"] == pytest.approx(bills["gross_usd_year"] * rate)
    assert bills["gross_usd_year"] == pytest.approx(bills["usd_year"])
    for c in b["business_cases"]:
        if not c["capability"]["margin"]:
            assert c["margin_usd"] is None and c["payback_months"] is None, c["activity_id"]


def test_t14_the_stored_cases_and_what_is_shared_name_no_household(
    client: TestClient, run_id: str
) -> None:
    from tests.api.test_productive_bills import HOUSEHOLD_KEYS, keys_of

    assert not keys_of(_payload(client, run_id)) & HOUSEHOLD_KEYS
    body = client.get(f"/api/runs/{run_id}/productive_cases?lens=planner").json()
    assert not keys_of(body) & HOUSEHOLD_KEYS


def test_a_run_with_v2_off_stores_no_cases(client: TestClient, run_id: str) -> None:
    orch = _orch(client)
    site_id = orch.registry.get_run(run_id)["site_id"]
    r = client.post("/api/runs", json={"site_id": site_id, "params": {"productive_v2": "off"}})
    assert r.status_code == 200, r.text
    off = str(r.json()["run_id"])
    wait_finished(orch, off)
    index = json.loads(orch.read(off, "block4", "index.json"))
    assert CASES_FILE not in index["files"]
    assert client.get(f"/api/runs/{off}/productive_cases").json() == {"stored": False}
    page = client.get(f"/api/runs/{off}/report.html").text
    assert "This run stores no business cases" in page


def test_the_report_draws_each_machines_margin_at_its_tariff(
    client: TestClient, run_id: str
) -> None:
    """v8's C08: each machine case's margin a year, drawn at the tariff the edition's block 9 bills
    a productive kWh at, wherever the table of machine cases (the same figures, priced by
    `productive_cases.document`) is printed, and nowhere else."""
    page = client.get(f"/api/runs/{run_id}/report.html").text
    table = "Business case per activity" in page
    drawn = "Each machine case&#x27;s margin a year at" in page
    assert table and drawn == table


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_each_other_lens_copy_still_finds_its_part_on_a_full_run(
    client: TestClient, run_id: str, lens: str
) -> None:
    """v8's other-lens copies find their parts in each section by caption words
    (`report_finance.OTHER_LENS_KEEP`). On this full run, which stores the cases and every block,
    each phrase finds a part of the edition's own, so a reworded caption fails here rather than
    dropping a copy unseen."""
    from gisele.api import report_finance as rf

    page = rp.html.unescape(
        client.get(f"/api/runs/{run_id}/report.html", params={"lens": lens}).text
    )
    missing = [
        (copy, phrase)
        for copy, phrases in rf.OTHER_LENS_KEEP.items()
        for phrase in phrases
        if phrase not in page
    ]
    assert not missing
