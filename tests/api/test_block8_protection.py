"""The acceptance tests of the switch PR."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.core import graph
from tests.fixtures.golden import block, client_on, new_site, run

OFF = {"block8.outside_meter_box": False, "block8.failed_screen_rcd": False}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return client_on(tmp_path_factory.mktemp("d2223_data"), tmp_path_factory.mktemp("d2223_home"))


@pytest.fixture(scope="module")
def runs(client: TestClient) -> tuple[str, str]:
    site = new_site(client)
    # the switches off first, then today's defaults (both on)
    return run(client, site, {"assumptions": OFF}), run(client, site, {})


def _value(x: Any) -> float:
    return float(x["value"] if isinstance(x, dict) else x)


def test_switching_on_reruns_block_8_onward_alone(
    client: TestClient, runs: tuple[str, str]
) -> None:
    status = client.get(f"/api/runs/{runs[1]}").json()
    blocks = {b["block"]: b["status"] for b in status["blocks"]}
    # block9_rates reads the affordability step, so it reruns with it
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


def test_the_runner_feeds_the_screen_and_the_box(client: TestClient, runs: tuple[str, str]) -> None:
    off, on = runs
    b6 = block(client, on, "block6")
    b7 = block(client, on, "block7")
    b8 = block(client, on, "block8")
    screen = b8["protection_screen"]
    assert screen["inverter_kw"] == pytest.approx(_value(b6["sizes"]["battery_inverter_kw"]))
    grown = {str(k): float(v) for k, v in b7["growth"]["breakers_grown_a"].items()}
    assert {str(k): float(v) for k, v in screen["breakers_a"].items()} == grown
    lines = {x["line"]: x for x in b8["capex_lines"]}
    meters = sum(lines[m]["quantity"] for m in ("meter_1ph", "meter_3ph") if m in lines)
    if meters:
        assert lines["meter_box_outside"]["quantity"] == meters
    failed = len(screen["failed"])
    if failed:
        assert lines["rcd_feeder"]["quantity"] == failed
        assert any("protection screen" in w for w in b8["warnings"])
    else:
        assert "rcd_feeder" not in lines
    # off (the run before): the screen is recorded, nothing is added
    b8_off = block(client, off, "block8")
    assert b8_off["protection_screen"]["status"] == screen["status"]
    assert not {x["line"] for x in b8_off["capex_lines"]} & {"meter_box_outside", "rcd_feeder"}
    assert b8_off["parameters"]["outside_meter_box"]["value"] is False
    assert b8["parameters"]["failed_screen_rcd"]["value"] is True
