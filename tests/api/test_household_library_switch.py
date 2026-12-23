"""Off, and an explicit off, are the default's bytes in every bundle; on, block 3 draws from the
library, and with the placeholder household types (D) every number is the default ladder's: only the
source's provenance moves."""

from __future__ import annotations

import io
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.core.block3.library_source import PLACEHOLDER_BASIS, SWITCH, VERSION
from tests.fixtures import output_forms
from tests.fixtures.golden import block, client_on, new_site, run

FIXED = {"mode": "fixed_offer", "supply_engine": "preview_only"}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return client_on(tmp_path_factory.mktemp("lib_data"), tmp_path_factory.mktemp("lib_home"))


@pytest.fixture(scope="module")
def site(client: TestClient) -> str:
    return new_site(client)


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
    rows = client.get(f"/api/runs/{off}/assumptions").json()["rows"]
    row = next(r for r in rows if r["key"] == SWITCH)
    assert row["value"] == row["default"] == "off"


def test_the_switch_takes_off_or_on_only(client: TestClient, site: str) -> None:
    r = client.post("/api/runs", json={"site_id": site, "params": {"assumptions": {SWITCH: "1"}}})
    assert r.status_code == 422 and SWITCH in r.text


def _strip(b3: dict[str, Any]) -> dict[str, Any]:
    out = dict(b3)
    out.pop("household_source", None)
    params = dict(out.get("parameters") or {})
    levels = dict(params.pop("household_levels"))
    levels.pop("note", None)
    params["household_levels"] = levels
    out["parameters"] = params
    return out


def test_on_draws_from_the_library_and_moves_only_its_provenance(
    client: TestClient, site: str
) -> None:
    """On, block 3's source is the library (id, version, tag D, the placeholder basis);
    with the placeholder types, its levels, draws, profile and every figure are off's."""
    params = {**FIXED, "bundles": ["central"]}
    off = run(client, site, params)
    on = run(client, site, {**params, "assumptions": {SWITCH: "on"}})
    b_off, b_on = block(client, off, "block3"), block(client, on, "block3")
    assert b_on["household_source"]["id"] == "household-library"
    assert b_on["household_source"]["version"] == VERSION
    assert b_on["household_source"]["tag"] == "default"
    assert b_on["parameters"]["household_levels"]["note"] == PLACEHOLDER_BASIS
    assert (
        b_on["parameters"]["household_levels"]["value"]
        == b_off["parameters"]["household_levels"]["value"]
    )
    assert _strip(b_on) == _strip(b_off)
    # the stored parquet files are the same bytes, not only equal tables
    for name in ("draws.parquet", "profile_8760.parquet"):
        raw_off, raw_on = read(client, off, "block3", name), read(client, on, "block3", name)
        assert pq.read_table(io.BytesIO(raw_on)).equals(pq.read_table(io.BytesIO(raw_off))), name
        assert raw_on == raw_off, name
    # Nothing household-level is added to what block 3 serves
    assert set(b_on) == set(b_off)
