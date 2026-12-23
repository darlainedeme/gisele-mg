"""Lever 3 on the synthetic site (offline). Off, and an explicit off, are the default's bytes in
every bundle; on, the bundles keep none, the top one and the top two uncommitted strong candidates,
at the retained throughput in years 1 to 3, and the productive kWh is ordered low <= central <= high
in every year."""

from __future__ import annotations

import io
import json
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.productive_wiring import CASES_FILE
from gisele.core import graph
from gisele.core.block4.lever3 import SWITCH
from gisele.data.adapters import MEMO
from tests.fixtures import output_forms, synthetic
from tests.fixtures.golden import block, client_on, new_site, run

FIXED = {"mode": "fixed_offer", "supply_engine": "preview_only"}
U = {"low": 0.1, "central": 0.3, "high": 0.6}
KEPT = {"low": 0, "central": 1, "high": 2}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return client_on(tmp_path_factory.mktemp("lever3_data"), tmp_path_factory.mktemp("l3_home"))


@pytest.fixture(scope="module")
def site(client: TestClient) -> str:
    return new_site(client)


@pytest.fixture(scope="module")
def load_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("lever3_load_data"))
    return TestClient(
        create_app(
            profile="test",
            ctx=ctx,
            home=tmp_path_factory.mktemp("lever3_load_home"),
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
def test_t1_off_is_main_and_absent_byte_for_byte(
    client: TestClient, site: str, bundle: str
) -> None:
    params = {**FIXED, "bundles": [bundle]}
    absent = run(client, site, params)
    off = run(client, site, {**params, "assumptions": {SWITCH: "off"}})
    for path in output_forms.SAME_WHEN_OFF:
        step, name = path.split("/")
        assert read(client, off, step, name) == read(client, absent, step, name), path
    assert read(client, off, "block4", CASES_FILE) == read(client, absent, "block4", CASES_FILE)
    assert b'"lever3"' not in read(client, off, "block4", CASES_FILE)
    assert b'"comparability"' not in read(client, off, "block4", CASES_FILE)
    assert "candidates_realised" not in block(client, off, "block4")["parameters"]
    rows = client.get(f"/api/runs/{off}/assumptions").json()["rows"]
    row = next(r for r in rows if r["key"] == SWITCH)
    assert row["value"] == row["default"] == "off" and row["page"] == "productive"


def test_the_switch_takes_off_or_on_only(client: TestClient, site: str) -> None:
    r = client.post("/api/runs", json={"site_id": site, "params": {"assumptions": {SWITCH: "2"}}})
    assert r.status_code == 422 and SWITCH in r.text


def _kwh(client: TestClient, rid: str) -> dict[int, float]:
    t = pq.read_table(io.BytesIO(read(client, rid, "block4", "load_8760.parquet")))
    years = t.column("year").to_numpy()
    kw = t.column("productive_kw").to_numpy()
    return {int(y): float(kw[years == y].sum()) for y in sorted(set(years.tolist()))}


@pytest.fixture(scope="module")
def runs(load_client: TestClient, load_site: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for b in ("low", "central", "high"):
        params: dict[str, Any] = {**FIXED, "bundles": [b]}
        out[b] = {
            "off": run(
                load_client,
                load_site,
                {**params, "assumptions": {"block4.population_productive": False}},
            ),
            "on": run(load_client, load_site, {**params, "assumptions": {SWITCH: "on"}}),
        }
    return out


def test_t5_on_keeps_the_bundles_prefix_and_orders_the_bundles(
    load_client: TestClient, runs: dict[str, dict[str, str]]
) -> None:
    client = load_client
    kwh = {b: _kwh(client, r["on"]) for b, r in runs.items()}
    years = sorted(kwh["central"])
    for y in years:
        assert kwh["low"][y] <= kwh["central"][y] + 1e-6 <= kwh["high"][y] + 2e-6, y
    records = {}
    for b, r in runs.items():
        payload = json.loads(read(client, r["on"], "block4", CASES_FILE))
        rec = payload["lever3"]
        records[b] = rec
        kept = [x["id"] for x in rec["ranked"] if x["kept"]]
        assert rec["bundle"] == b and rec["retained_throughput"] == U[b]
        assert rec["first_years"] == 3 and rec["tag"] == "D"
        assert len(kept) == min(KEPT[b], len(rec["ranked"]))
        assert not set(kept) & set(rec["committed"])  # never a second copy
        scores = [x["score"] for x in rec["ranked"]]
        assert scores == sorted(scores, reverse=True)
        # a kept candidate's case is labelled the reference-throughput case; no other is
        labelled = {c["activity_id"] for c in payload["cases"] if c.get("comparability")}
        assert labelled == set(kept)
        for c in payload["cases"]:
            if c.get("comparability"):
                assert c["comparability"]["status"] == "reference throughput"
                assert c["comparability"]["from_year"] == 4
                assert c["comparability"]["retained_throughput"] == U[b]
        on = block(client, r["on"], "block4")
        assert {ld["type_id"] for ld in on["loads"] if ld["status"] == "candidate_v2"} == set(kept)
        assert on["parameters"]["candidates_realised"]["value"] == "on"
        # the stored kWh by activity add up to the load the run sizes on, every year
        for y, rows in payload["kwh_by_activity"].items():
            assert sum(row["kwh"] for row in rows) == pytest.approx(
                kwh[b][int(y)], rel=1e-5, abs=1e-3
            )
    assert len(records["central"]["ranked"]) >= 2, "the synthetic site needs two candidates"
    high = [x["id"] for x in records["high"]["ranked"] if x["kept"]]
    central = [x["id"] for x in records["central"]["ranked"] if x["kept"]]
    assert central == high[:1]  # nested
    assert records["low"]["ranked"] and not any(x["kept"] for x in records["low"]["ranked"])


def test_t5_u_holds_in_years_1_to_3_then_reference_throughput(
    load_client: TestClient, runs: dict[str, dict[str, str]]
) -> None:
    """A kept candidate's year at reference throughput is its off-run year; in years 1 to 3
    its variable part runs at u. On less off equals the kept candidates' derated energy
    less every strong candidate's energy."""
    client = load_client
    for b in ("central", "high"):
        off = block(client, runs[b]["off"], "block4")
        payload = json.loads(read(client, runs[b]["on"], "block4", CASES_FILE))
        kept = {x["id"] for x in payload["lever3"]["ranked"] if x["kept"]}
        fixed = {"cold_room", "chest_freezer", "milk_chiller", "vaccine_fridge"}
        # A machine's day in the load is its year's average, so its year is its working day repeated
        # 365 times times its case's share of that (the case's `kwh_year` over its `daily_kwh` times
        # 365)
        cases = json.loads(read(client, runs[b]["off"], "block4", CASES_FILE))["cases"]
        share = {
            c["activity_id"]: min(c["kwh_year"] / (c["daily_kwh"] * 365.0), 1.0)
            for c in cases
            if c.get("daily_kwh") and c.get("kwh_year")
        }
        cand = {
            ld["type_id"]: ld["daily_kwh_year1"] * 365 * share.get(ld["type_id"], 1.0)
            for ld in off["loads"]
            if ld["status"] == "candidate_v2"
        }
        on_kwh, off_kwh = _kwh(client, runs[b]["on"]), _kwh(client, runs[b]["off"])
        for y in (1, 3, 4, 6):
            f = U[b] if y <= 3 else 1.0
            kept_kwh = sum(cand[a] * (1.0 if a in fixed else f) for a in kept)
            want = off_kwh[y] - sum(cand.values()) + kept_kwh
            assert on_kwh[y] == pytest.approx(want, rel=1e-5), (b, y)


def test_the_report_says_a_case_is_the_reference_throughput_one() -> None:
    from gisele.api import report as rp

    c = {
        "payback_months": 30.0,
        "comparability": {"status": "reference throughput", "from_year": 4},
    }
    assert rp.payback_words(c) == "30 months (reference throughput, from year 4)"
    assert rp.payback_words({"payback_months": 30.0}) == "30 months"
