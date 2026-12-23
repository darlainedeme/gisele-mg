"""Off, the default, neither appears: the off goldens (`tests/api/golden/*_off.json`) and the demand
golden prove the default's bytes."""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.golden import LENSES
from tests.fixtures.golden import block as _block
from tests.fixtures.golden import run as _run

SITE = shapely.box(
    synthetic.LON0 - 0.012, synthetic.LAT0 - 0.012, synthetic.LON0 + 0.012, synthetic.LAT0 + 0.012
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    """The synthetic site with Mozambique's official lists, which place its Rural I centre
    (`test_official_facilities.py`)."""
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="critical_"))
    ctx = synthetic.build(tmp / "data", official=True)
    return TestClient(create_app(profile="test", ctx=ctx, home=tmp / "home"))


@pytest.fixture(scope="module")
def run_id(client: TestClient) -> str:
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    site = str(r.json()["site"]["site_id"])
    return _run(client, site, {"assumptions": {"block3.critical_screen": True}})


def test_block3_records_the_listed_centres_critical_subset(client: TestClient, run_id: str) -> None:
    b3 = _block(client, run_id, "block3")
    rec = b3["critical"]
    assert rec["status"] == "computed" and b3["parameters"]["critical_screen"]["value"] is True
    rows = {r["class"]: r for r in rec["facilities"]}
    rural1 = rows["Centro de Saúde Rural I"]
    assert rural1["share"] == 0.8058
    assert rural1["critical_kwh_day"] == pytest.approx(0.8058 * rural1["kwh_day"], abs=1e-4)
    assert rec["not_designated_facilities"] >= 1  # the listed and tagged schools
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    t = pq.read_table(io.BytesIO(orch.read(run_id, "block3", "profile_8760.parquet")))
    assert "p50_critical_kw" in t.column_names
    c, p50 = t["p50_critical_kw"].to_numpy(), t["p50_kw"].to_numpy()
    assert (c >= 0).all() and (c <= p50 + 1e-4).all()
    assert float(c[:8760].sum()) / 365 == pytest.approx(rec["kwh_day"]["value"], rel=1e-4)


def test_block6_reports_the_exposed_critical_load_on_each_lens(
    client: TestClient, run_id: str
) -> None:
    kwh_day = _block(client, run_id, "block3")["critical"]["kwh_day"]["value"]
    for lens in LENSES:
        b6 = _block(client, run_id, f"block6@{lens}")
        rec = b6["critical"]
        assert rec["status"] == "computed", lens
        assert rec["mode"].startswith("assessment only")
        # at the busbar: the meters' critical load plus its share of margin and losses,
        # less any facility the connection cost cap leaves out
        assert 0 < rec["critical_kwh"]["value"] <= kwh_day * 365 * 1.5, lens
        lo, hi = (
            rec["critical_unserved_kwh_low"]["value"],
            rec["critical_unserved_kwh_high"]["value"],
        )
        assert 0 <= lo <= hi <= rec["exposed_critical_kwh"]["value"] + 1e-6, lens
        assert rec["exposed_hours"]["value"] >= 0
