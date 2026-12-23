"""Productive seasonality through a run, on the synthetic site, which lies in Inhambane, FEWS NET's
southern zone (main harvest March to May).

On, the default, a mill found or pinned puts more of its energy in March to May and keeps its
year's, and a business with no harvest link keeps its day. Block 4's stored output and the hourly
year blocks 6 to 9 size on are the same bytes whether the switch is absent or set to True (the
demand golden, tests/api/test_demand_fixes.py, holds every number of the default run). Off, an
explicit False, block 4 stores what it stored before the switch, without the switch's row.
"""

from __future__ import annotations

import io
import json
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core.block4.season import HOUR_MONTH
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
SWITCH = "block4.productive_seasonality"
# block 4 does not read the mode (its declared inputs, gisele.core.graph), so its output and its
# hourly year are the default run's, at a fixed offer that skips the loop's passes calibrated on the
# preset list: the population plan off throughout
POP_OFF = {"block4.population_productive": False}
FIXED = {"mode": "fixed_offer", "assumptions": POP_OFF}
ON = {**FIXED, "assumptions": {**POP_OFF, SWITCH: True}}
OFF = {**FIXED, "assumptions": {**POP_OFF, SWITCH: False}}
MARCH_TO_MAY = (HOUR_MONTH >= 2) & (HOUR_MONTH <= 4)
# a pin is a business on the ground given by the user; without a point it counts in the
# demand and the supply (block 7 lists it as not placed)
MILL = {"kind": "milling", "source": "the field team saw it"}
WELDER = {"kind": "welding", "source": "the field team saw it"}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("season_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("season_home"))
    return TestClient(app)


@pytest.fixture(scope="module")
def site(client: TestClient) -> str:
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["site"]["site_id"])


def _run(client: TestClient, site: str, params: dict[str, Any]) -> str:
    r = client.post("/api/runs", json={"site_id": site, "params": params})
    assert r.status_code == 200, r.text
    run_id = str(r.json()["run_id"])
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return run_id


def _read(client: TestClient, run_id: str, name: str) -> bytes:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    return bytes(orch.read(run_id, "block4", name))


def _productive(client: TestClient, run_id: str) -> dict[int, np.ndarray]:
    """Block 4's hourly productive load (kW) by year, as blocks 6 to 9 read it."""
    t = pq.read_table(io.BytesIO(_read(client, run_id, "load_8760.parquet")))
    years = t.column("year").to_numpy()
    kw = t.column("productive_kw").to_numpy().astype(np.float64)
    return {int(y): kw[years == y] for y in sorted(set(years.tolist()))}


def test_on_is_the_default_the_same_bytes_absent_or_true(client: TestClient, site: str) -> None:
    absent = _run(client, site, FIXED)
    true = _run(client, site, ON)
    assert absent != true  # an explicit True is an edit, a run of its own
    for name in ("load_8760.parquet",):
        assert _read(client, absent, name) == _read(client, true, name), name
    out = json.loads(_read(client, absent, "output.json"))
    out_true = json.loads(_read(client, true, "output.json"))
    assert out["parameters"]["productive_seasonality"]["value"] is True
    assert out["parameters"]["productive_seasonality"]["tag"] == "default"
    assert out_true["parameters"]["productive_seasonality"]["tag"] == "user"
    for o in (out, out_true):
        o["parameters"].pop("productive_seasonality")
    assert out == out_true
    # the drawer lists the switch, on and tagged D by default
    rows = client.get(f"/api/runs/{absent}/assumptions").json()["rows"]
    row = next(r for r in rows if r["key"] == SWITCH)
    assert row["value"] is True and row["default"] is True and row["tag"] == "default"
    assert "FEWS NET" in row["source"] and row["page"] == "productive"


def test_off_stores_no_row_and_one_day_all_year(client: TestClient, site: str) -> None:
    """Off, an explicit False, block 4 stores what it stored before the switch: no row, and
    one productive day repeated all year, where the default's year moves the harvest
    machines among v2's candidates here."""
    off = _run(client, site, OFF)
    out = json.loads(_read(client, off, "output.json"))
    assert "productive_seasonality" not in out["parameters"]
    year = _productive(client, off)
    for kw in year.values():
        days = kw.reshape(365, 24)
        assert np.array_equal(days, np.tile(days[0], (365, 1)))
    on = _run(client, site, FIXED)
    assert _read(client, off, "load_8760.parquet") != _read(client, on, "load_8760.parquet")
    rows = client.get(f"/api/runs/{off}/assumptions").json()["rows"]
    row = next(r for r in rows if r["key"] == SWITCH)
    assert row["value"] is False and row["default"] is True and row["tag"] == "user"


def test_on_v2s_harvest_candidates_follow_the_southern_harvest(
    client: TestClient, site: str
) -> None:
    """The default run sizes v2's strong-band candidates, among them a hammer mill, a
    thresher or sheller and a grain dryer here: on, they follow March to May."""
    off_id = _run(client, site, OFF)
    on_id = _run(client, site, FIXED)
    off, on = _productive(client, off_id), _productive(client, on_id)
    for y in off:
        assert on[y][MARCH_TO_MAY].sum() > off[y][MARCH_TO_MAY].sum()
        assert on[y].sum() == pytest.approx(off[y].sum(), rel=1e-6)
    b4 = json.loads(_read(client, on_id, "output.json"))
    note = b4["parameters"]["productive_seasonality"]["note"]
    acts = {ld["type_id"] for ld in b4["loads"] if ld["status"] == "candidate_v2"}
    for act in {"hammer_mill", "thresher_sheller", "grain_dryer", "rice_huller"} & acts:
        assert f"v2:{act}" in note, act
    for act in acts - {"hammer_mill", "thresher_sheller", "grain_dryer", "rice_huller"}:
        assert f"v2:{act}" not in note, act


def test_on_a_pinned_mill_moves_into_march_to_may_and_keeps_its_year(
    client: TestClient, site: str
) -> None:
    base = {**FIXED, "productive_v2": "found_only", "pins": [MILL]}
    off_id = _run(client, site, {**base, "assumptions": {**POP_OFF, SWITCH: False}})
    on_id = _run(client, site, {**base, "assumptions": {**POP_OFF, SWITCH: True}})
    off, on = _productive(client, off_id), _productive(client, on_id)
    for y in off:
        assert on[y][MARCH_TO_MAY].sum() > off[y][MARCH_TO_MAY].sum() * 1.01
        assert on[y][~MARCH_TO_MAY].sum() < off[y][~MARCH_TO_MAY].sum()
        # the year's energy, to the float32 the file stores (1e-9 on the float64 year:
        # tests/core/test_block4_season.py)
        assert on[y].sum() == pytest.approx(off[y].sum(), rel=1e-6)
    b4_off = json.loads(_read(client, off_id, "output.json"))
    b4_on = json.loads(_read(client, on_id, "output.json"))
    # block 4's own figures are the year's, which the switch keeps
    assert b4_on["by_year"] == b4_off["by_year"] and b4_on["loads"] == b4_off["loads"]
    note = b4_on["parameters"]["productive_seasonality"]["note"]
    assert b4_on["parameters"]["productive_seasonality"]["tag"] == "user"
    assert "hammer mill" in note and "southern zone" in note and "months 3 to 5" in note
    # the supply sizes on it: block 6 reads the new hourly year
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    keys = {b["block"]: b["cache_key"] for b in orch.registry.get_blocks(on_id)}
    keys_off = {b["block"]: b["cache_key"] for b in orch.registry.get_blocks(off_id)}
    assert keys["block6_preview@planner"] != keys_off["block6_preview@planner"]


def test_on_a_business_with_no_harvest_link_keeps_its_day(client: TestClient, site: str) -> None:
    base = {**FIXED, "productive_v2": "found_only", "pins": [WELDER]}
    off_id = _run(client, site, {**base, "assumptions": {**POP_OFF, SWITCH: False}})
    on_id = _run(client, site, {**base, "assumptions": {**POP_OFF, SWITCH: True}})
    assert _read(client, on_id, "load_8760.parquet") == _read(client, off_id, "load_8760.parquet")
    note = json.loads(_read(client, on_id, "output.json"))["parameters"]["productive_seasonality"]
    assert note["value"] is True and "every load keeps its day" in note["note"]
