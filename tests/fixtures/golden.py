"""No pytest here: the image has none."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
GOLDEN = Path(__file__).resolve().parents[1] / "api" / "golden" / "demand_defaults.json"
LENSES = ("planner", "investor")


def client_on(data_dir: Path, home: Path) -> TestClient:
    """The test app on the synthetic data."""
    MEMO.clear()
    ctx = synthetic.build(data_dir)
    return TestClient(create_app(profile="test", ctx=ctx, home=home))


def new_site(client: TestClient, name: str = "village") -> str:
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": name, "auto_run": False},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["site"]["site_id"])


def run(client: TestClient, site: str, params: dict[str, Any]) -> str:
    r = client.post("/api/runs", json={"site_id": site, "params": params})
    assert r.status_code == 200, r.text
    run_id = str(r.json()["run_id"])
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return run_id


def block(client: TestClient, run_id: str, name: str) -> dict[str, Any]:
    r = client.get(f"/api/runs/{run_id}/blocks/{name}")
    assert r.status_code == 200, f"{name}: {r.status_code}"
    out: dict[str, Any] = r.json()
    return out


def p50(x: Any) -> float | None:
    return None if x is None else float(x["p50"] if isinstance(x, dict) else x)


def figures(client: TestClient, run_id: str) -> dict[str, Any]:
    """The numbers the Demand fixes could move: take-up by year, block 4's users, new
    entrepreneurs and kWh by year, and each lens's verdict at the affordable tariff and at
    the offer (tariff, take-up, connections, subsidy per connection and in all, capex)."""
    b3 = block(client, run_id, "block3")["bundles"]["central"]
    b4 = block(client, run_id, "block4")
    out: dict[str, Any] = {
        "connected": [p50(y["connected"]) for y in b3["by_year"]],
        "connection_share": [p50(y["connection_share"]) for y in b3["by_year"]],
        "productive_users": [p50(y["users"]) for y in b4["by_year"]],
        "new_entrepreneurs": [p50(y["new_entrepreneurs"]) for y in b4["by_year"]],
        "productive_kwh": [p50(y["kwh"]) for y in b4["by_year"]],
    }
    for lens in LENSES:
        aff = block(client, run_id, f"affordability@{lens}")
        for at in ("at_affordable", "at_offer"):
            a = aff.get(at) or {}
            sub = (a.get("gap") or {}).get("subsidy") or {}
            out[f"{lens}.{at}"] = {
                "tariff_usd_kwh": a.get("tariff_usd_kwh"),
                "connection_share_p50": a.get("connection_share_p50"),
                "connections_year5": a.get("connections_year5"),
                "subsidy_pv_per_connection_usd": sub.get("pv_per_connection_usd"),
                "subsidy_pv_usd": sub.get("pv_usd"),
                "capex_usd": (a.get("costs") or {}).get("capex_usd"),
            }
    return out


def as_text(figs: dict[str, Any]) -> str:
    """The golden file's text."""
    return json.dumps(figs, indent=1, sort_keys=True) + "\n"
