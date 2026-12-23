"""The portfolio SPV on a batch's table. A site whose run took the portfolio structure stores its
cash paths in block 9's record; the table pools the sites that did, under the investor lens, and
carries no SPV key when none did. A batch's sites take one set of edits through the site request."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import portfolio as pf
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import golden, synthetic
from tests.fixtures.runs import wait_finished
from tests.fixtures.synthetic import LAT0, LON0


def _rec(cash: list[float], draws: int = 10, **kw: Any) -> dict[str, Any]:
    return {
        "structure": "portfolio",
        "status": "paths",
        "paths_usd": [list(cash) for _ in range(draws)],
        "cap_usd": kw.get("cap", 1e9),
        "debt_share_cap": 0.6,
        "rate_real": 0.0,
        "inflation_usd": 0.0,
        "tenor_years": 2,
        "grace_years": 0,
        "dscr_target": 1.2,
        "dsra_months": 6.0,
        "seed": 20260924,
        "draws": draws,
    }


def _reader(outputs: dict[str, Any]) -> Any:
    return outputs.get


def test_a_site_carries_paths_only_under_the_portfolio_structure() -> None:
    rec = _rec([0, 60, 60])
    assert pf.spv_paths(_reader({"block9@investor": {"toggles": {"finance_structure": rec}}}))
    # the single-lens store's block 9 is read when there is no investor step
    assert pf.spv_paths(_reader({"block9": {"toggles": {"finance_structure": rec}}}))
    project = {"structure": "project", "status": "computed"}
    for b9 in (
        {"toggles": {}},
        {"toggles": {"finance_structure": project}},
        {"toggles": {"finance_structure": {**rec, "status": "no_debt", "paths_usd": []}}},
    ):
        assert pf.spv_paths(_reader({"block9@investor": b9})) is None
    assert pf.spv_paths(_reader({})) is None


def test_the_table_pools_the_sites_that_stored_paths() -> None:
    assert pf.spv_of([]) is None
    out = pf.spv_of([("s1", _rec([0, 60, 60])), ("s2", _rec([0, 60, 60]))])
    assert out is not None and out["status"] == "computed"
    assert out["site_ids"] == ["s1", "s2"]
    assert out["pooled"]["debt_usd"] == pytest.approx(200.0)
    assert out["overhead_usd_year"] is None
    lone = pf.spv_of([("s1", _rec([0, 60, 60]))])
    assert lone is not None and lone["status"] == "not_assessed"
    np.testing.assert_allclose(out["pooled"]["service_usd"], [0.0, 100.0, 100.0])


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("spv_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("spv_home"))
    return TestClient(app)


def test_a_batch_sites_edits_reach_its_run_and_a_plain_batch_has_no_spv(
    client: TestClient,
) -> None:
    # no buildings here: the run is quick, and its params are what this test reads
    empty = shapely.box(LON0 + 0.2, LAT0 + 0.2, LON0 + 0.21, LAT0 + 0.21)
    edits = {"block9.finance_structure": "portfolio"}
    r = client.post(
        "/api/sites",
        json={
            "geometry": shapely.geometry.mapping(empty),
            "batch_id": "b_spv_000001",
            "assumptions": edits,
        },
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    run = client.get(f"/api/runs/{run_id}").json()["run"]
    assert run["params"]["assumptions"] == edits and run["params"]["batch"] is True
    # a site that never reached block 9 stores no paths: the table has no SPV
    assert "spv" not in client.get("/api/batches/b_spv_000001").json()

    plain = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(empty), "batch_id": "b_spv_000002"},
    )
    rid = plain.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    params = client.get(f"/api/runs/{rid}").json()["run"]["params"]
    assert params.get("assumptions", {}) == {}
    assert "spv" not in client.get("/api/batches/b_spv_000002").json()


def test_two_batch_sites_under_the_portfolio_structure_pool_on_the_table(
    client: TestClient,
) -> None:
    """Two overlapping villages run as one batch with the portfolio structure: each stores
    its paths, and the table's SPV pools them on one set of terms."""
    edits = {"block9.finance_structure": "portfolio"}
    smaller = shapely.box(LON0 - 0.009, LAT0 - 0.009, LON0 + 0.009, LAT0 + 0.009)
    rids = []
    for i, geom in enumerate((golden.SITE, smaller)):
        r = client.post(
            "/api/sites",
            json={
                "geometry": shapely.geometry.mapping(geom),
                "name": f"village {i}",
                "batch_id": "b_spv_000003",
                "assumptions": edits,
            },
        )
        assert r.status_code == 200, r.text
        rids.append(r.json()["run"]["run_id"])
    for rid in rids:
        wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    t = client.get("/api/batches/b_spv_000003").json()
    assert [row["status"] for row in t["rows"]] == ["done", "done"]
    spv = t["spv"]
    assert spv["structure"] == "portfolio" and spv["sites"] == 2, spv
    assert spv["status"] == "computed", spv.get("reason")
    # block 9's own draws for the P90 (its `draws`, 200), not the batch's 50 for block 3
    assert spv["draws"] == 200 and spv["terms"]["tenor_years"] == 10
    by_site = {x["site"]: x["debt_usd"] for x in spv["single_sites"]["by_site"]}
    assert len(by_site) == 2
    assert spv["single_sites"]["debt_usd"] == pytest.approx(sum(by_site.values()), abs=0.01)
    assert spv["difference_usd"] == pytest.approx(
        spv["pooled"]["debt_usd"] - spv["single_sites"]["debt_usd"], abs=0.01
    )
