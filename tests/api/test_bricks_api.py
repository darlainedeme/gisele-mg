"""Off, none of it. Open Buildings is not in the synthetic data, so the growth it reads is handed
in: 300 buildings a year, 2018 to 2023."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.productive_population import FILE, PACKAGE_VERSION
from gisele.core import graph
from gisele.core.block4 import bricks
from gisele.core.block4.population import SWITCH
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.golden import block, new_site, run

GROWTH = {y: 1000.0 + 300.0 * (y - 2016) for y in range(2016, 2024)}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    return TestClient(
        create_app(
            profile="test",
            ctx=synthetic.build(tmp_path_factory.mktemp("bricks_data")),
            home=tmp_path_factory.mktemp("bricks_home"),
            skip=tuple(
                n.id for n in graph.nodes() if n.id not in {"block1", "block2", "block3", "block4"}
            ),
        )
    )


@pytest.fixture(scope="module")
def runs(client: TestClient) -> Iterator[dict[str, str]]:
    from gisele.api import productive_population as pp

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pp, "_growth", lambda state, twin, poly, ring: (GROWTH, GROWTH, None, ""))
        site = new_site(client)
        base: dict[str, Any] = {"mode": "fixed_offer", "supply_engine": "preview_only"}
        every = {"low": 1.0, "central": 1.0, "high": 1.0}
        yield {
            name: run(client, site, {**base, "assumptions": edits})
            for name, edits in {
                "on": {SWITCH: True, "block4.brick_wall_share": every},
                "few": {
                    SWITCH: True,
                    "block4.brick_wall_share": {"low": 0.01, "central": 0.01, "high": 0.01},
                },
                "off": {SWITCH: True, bricks.SWITCH: False},
                "province": {SWITCH: True},
            }.items()
        }


def read(client: TestClient, rid: str, name: str) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(
        bytes(client.app.state.services()[0].read(rid, "block4", name))
    )
    return out


def test_presses_stand_beside_the_plan_with_their_dry_season(
    client: TestClient, runs: dict[str, str]
) -> None:
    rec = read(client, runs["on"], FILE)
    b = rec["bricks"]
    assert b["status"] == "computed" and b["placed"] >= 1 and b["needed"] <= 2
    assert b["dry_months"] == [3, 4, 5, 6, 7, 8, 9]  # the southern zone, Inhambane
    ids = [p["id"] for p in b["placements"]]
    assert ids and all(i.startswith("bricks:brick_press:") for i in ids)
    # beside the plan, as the machines are: their ids, one unit each, outside its total
    assert set(ids) <= set(rec["machines"]["ids"])
    assert rec["machines"]["by_activity"]["brick_press"] == len(ids)
    for row in rec["by_year"].values():
        assert row["target"] == row["found"] + row["added"]
    # the plan's split places neither the press nor the barber
    assert not {"brick_press", "barber"} & set(rec["mix_weights"])
    assert not any(p["activity_id"] in {"brick_press", "barber"} for p in rec["placements"])
    assert rec["package"]["switch"] == bricks.SWITCH and rec["code_version"] == PACKAGE_VERSION
    out = block(client, runs["on"], "block4")
    loads = {ld["id"]: ld for ld in out["loads"]}
    for i in ids:
        assert loads[i]["rated_kw"] == 7.5 and loads[i]["three_phase"] is True
    # the year's energy is the demand's, carried on the average day
    for y in ("1", "5"):
        day = out["daily_by_activity_kw"][f"year{y}"]["candidate, brick_press"]
        assert sum(day) * 365 == pytest.approx(b["kwh_year"], rel=1e-3)
        assert max(day) * max(b["factors"]) <= 7.5 * len(ids) + 1e-6
    # never more than the presses can make in their season
    assert b["blocks_served"] <= b["placed"] * b["capacity"] + 1e-6
    # the seasonality switch moves it into the dry months, as it does the harvest's machines
    note = out["parameters"]["productive_seasonality"]["note"]
    assert "brick press" in note.lower()


def test_a_low_share_places_no_press_and_says_why(client: TestClient, runs: dict[str, str]) -> None:
    rec = read(client, runs["few"], FILE)
    b = rec["bricks"]
    assert b["wall_share"] == 0.01 and b["placed"] == 0 and "so no press" in b["note"]
    assert "brick_press" not in (rec.get("machines") or {}).get("by_activity", {})


def test_off_is_the_plan_before_the_package(client: TestClient, runs: dict[str, str]) -> None:
    rec = read(client, runs["off"], FILE)
    assert "bricks" not in rec and "package" not in rec
    assert rec["code_version"] != PACKAGE_VERSION
    # on, the split is the one before less the press and the barber
    on = read(client, runs["on"], FILE)
    assert set(on["mix_weights"]) == set(rec["mix_weights"]) - {"brick_press", "barber"}


def test_bp3_takes_iofs_wall_share_for_the_province(
    client: TestClient, runs: dict[str, str]
) -> None:
    b = read(client, runs["province"], FILE)["bricks"]
    assert b["wall_share"] == 0.222 and "Inhambane" in b["wall_share_from"]
    # an entered share is the user's
    assert read(client, runs["few"], FILE)["bricks"]["wall_share_from"] is None
