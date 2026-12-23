"""A site's name: `PATCH /api/sites/{id}` renames a site for display only. The registry's name
changes and nothing else: the site's id and outline hash, block 0's stored card, every block's key
and stored output, and the run key stay as they were. Home (`/api/studies`), the header (`GET
/api/sites/{id}`) and the report's cover, drawn on request, read the new name."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import SITE_NAME_MAX
from gisele.api.registry import Registry, named_card, site_name
from tests.fixtures.golden import client_on, new_site, run

PARAMS: dict[str, Any] = {"draws": 12}


@pytest.fixture(scope="module")
def stored(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str, str]:
    client = client_on(tmp_path_factory.mktemp("rn_data"), tmp_path_factory.mktemp("rn_home"))
    site = new_site(client)
    return client, site, run(client, site, PARAMS)


def _registry(client: TestClient) -> Registry:
    reg: Registry = client.app.state.services()[2]  # type: ignore[attr-defined]
    return reg


def _held(client: TestClient, site: str, run_id: str) -> dict[str, Any]:
    """Everything a rename must leave alone: the site's row but its name, and each block's
    key, stored output and digest for the run."""
    reg = _registry(client)
    row = dict(reg.get_site(site) or {})
    row.pop("name")
    blocks = {
        b["block"]: (b["status"], b["cache_key"], b["output_uri"], b["output_sha256"])
        for b in reg.get_blocks(run_id)
    }
    return {"site": row, "blocks": blocks, "run_key": (reg.get_run(run_id) or {})["run_key"]}


def _rename(client: TestClient, site: str, name: str) -> Any:
    return client.patch(f"/api/sites/{site}", json={"name": name})


def test_a_rename_round_trips_through_get_and_studies(
    stored: tuple[TestClient, str, str],
) -> None:
    client, site, _ = stored
    assert client.get(f"/api/sites/{site}").json()["site"]["name"] == "village"
    r = _rename(client, site, "  Ndirande east \n")
    assert r.status_code == 200, r.text
    assert r.json()["site"]["name"] == "Ndirande east"  # trimmed
    assert r.json() == client.get(f"/api/sites/{site}").json()
    studies = {s["site_id"]: s for s in client.get("/api/studies").json()["studies"]}
    assert studies[site]["name"] == "Ndirande east"


def test_a_rename_moves_no_key_and_no_stored_output(stored: tuple[TestClient, str, str]) -> None:
    client, site, run_id = stored
    before = _held(client, site, run_id)
    assert before["blocks"], "the run stored its blocks"
    assert _rename(client, site, "Chiperoni hill").status_code == 200
    after = _held(client, site, run_id)
    assert after == before
    # block 0's card keeps the name the site was saved with; only the pages read the new one
    assert after["site"]["site_card"]["name"] == "village"
    # the same run asked again is the stored one: the run key did not move
    again = client.post("/api/runs", json={"site_id": site, "params": PARAMS})
    assert again.status_code == 200, again.text
    assert again.json() == {"run_id": run_id, "cached": True}


def test_the_report_cover_shows_the_new_name(stored: tuple[TestClient, str, str]) -> None:
    client, site, run_id = stored
    assert _rename(client, site, "Mulanje south").status_code == 200
    model = client.get(f"/api/runs/{run_id}/report").json()
    assert model["meta"]["site_name"] == "Mulanje south"
    page = client.get(f"/api/runs/{run_id}/report.html").text
    assert "<h1>Mulanje south</h1>" in page
    assert "GISEle-L pre-feasibility: Mulanje south" in page


def test_an_unknown_site_is_404_and_a_bad_name_422(stored: tuple[TestClient, str, str]) -> None:
    client, site, _ = stored
    assert _rename(client, "s_0000000000000000", "Anywhere").status_code == 404
    named = client.get(f"/api/sites/{site}").json()["site"]["name"]
    for bad in ("", "   \t", "x" * (SITE_NAME_MAX + 1)):
        assert _rename(client, site, bad).status_code == 422, repr(bad)
    assert client.patch(f"/api/sites/{site}", json={}).status_code == 422
    assert client.get(f"/api/sites/{site}").json()["site"]["name"] == named  # refused, kept
    longest = "y" * SITE_NAME_MAX
    assert _rename(client, site, longest).json()["site"]["name"] == longest


def test_a_site_never_renamed_reads_its_card(tmp_path: Path) -> None:
    """Every save writes the name column and the card from the same input, so the pages
    read a site saved before this route exactly as before; a row with no name in its
    column still reads the card's."""
    card = {"site_id": "s_a", "name": "Riverbend"}
    assert site_name({"name": "Riverbend", "site_card": card}) == "Riverbend"
    assert site_name({"name": None, "site_card": card}) == "Riverbend"
    assert site_name({"name": None, "site_card": {"name": None}}) is None
    assert named_card({"name": None, "site_card": card}) == card
    assert named_card({"name": "Riverbend 2", "site_card": card}) == {**card, "name": "Riverbend 2"}
    reg = Registry.local(tmp_path / "r.db")
    assert reg.rename_site("s_missing", "x") is False
