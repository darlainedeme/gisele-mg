"""The national wealth map: the ranks' national table served as points with their index, each point
its settlement's geohash decoded, the credit word for word, the same in both views, and nothing
computed where no table is built."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient

from gisele.api import dre, rwi_credit, rwi_map
from gisele.api.app import create_app
from gisele.data import ranks as dr
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic

CREDIT_LINE = (
    "Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock "
    "(2022), PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and "
    "used as a demand input). Non-commercial use only."
)


def test_a_geohash_decodes_to_its_cells_centre() -> None:
    lon, lat = rwi_map.decode(["kgbsy662zc", "ezs42", "EZS42"])
    assert lon[0] == pytest.approx(34.731211, abs=1e-5)
    assert lat[0] == pytest.approx(-23.058793, abs=1e-5)
    assert (round(lon[1], 3), round(lat[1], 3)) == (-5.603, 42.605)
    assert lon[2] == lon[1] and lat[2] == lat[1]
    # an empty hash or one outside the alphabet is no point
    lon, lat = rwi_map.decode(["", "kgbsy662za", "kv"])
    assert np.isnan(lon[0]) and np.isnan(lon[1]) and np.isfinite(lon[2])
    assert rwi_map.decode([])[0].size == 0


def test_the_answer_is_every_settlement_with_an_index_poorest_first() -> None:
    table = pa.table(
        {
            "geohash": ["kgbsy662zc", "kgbsy662zd", "kgbsy662ze", None, "kgbsy662zf"],
            "mean_rwi": [-0.2, 0.83, None, 0.1, -1.04],
        }
    )
    got = rwi_map.national(table, "ranks/1;test", "MOZ")
    assert got["status"] == "computed" and got["count"] == 3 and got["left_out"] == 2
    assert got["rwi"] == [-1.04, -0.2, 0.83]
    assert got["range"] == {"min": -1.04, "max": 0.83}
    assert got["lon"][1] == 34.73 and got["lat"][1] == -23.06
    assert len(got["lon"]) == len(got["lat"]) == 3
    assert got["credit"] == CREDIT_LINE == rwi_map.RWI_CREDIT == rwi_credit.CREDIT
    assert got["credit_links"] == {
        "data": "https://data.humdata.org/dataset/relative-wealth-index",
        "licence": "https://creativecommons.org/licenses/by-nc/4.0/legalcode",
    }
    assert "CIESIN" not in str(got) and "fine for research" not in str(got)
    # the atlas by its release, as the ranks name it
    assert (
        got["source"]
        == "DRE Atlas settlements; each dot at its settlement's own point, to about 1 km"
    )
    assert rwi_map.source("ranks/1;dre-atlas-settlements=2025-06-10;lit=x").startswith(
        "DRE Atlas settlements, 2025-06-10; each dot"
    )


def test_the_validator_is_the_same_in_every_container() -> None:
    a = rwi_map.etag("MOZ", "ranks/1;x")
    assert a == rwi_map.etag("MOZ", "ranks/1;x") and a.startswith('W/"MOZ-')
    assert a != rwi_map.etag("MOZ", "ranks/1;y") and a != rwi_map.etag("RWA", "ranks/1;x")


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    dre._INDEX.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("rwi_map_data"))
    return TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("rwi_map_home"))
    )


def test_the_route_reads_the_ranks_table_and_keeps_its_answer(client: TestClient) -> None:
    c = client
    # no table built: said, never kept, nothing computed
    r = c.get("/api/ranks/moz/rwi-map")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json()["status"] == "unavailable" and r.json()["credit"] == CREDIT_LINE
    assert c.get("/api/ranks/mozz/rwi-map").status_code == 404
    assert c.get("/api/ranks/m1z/rwi-map").status_code == 404
    orch, ctx, _ = c.app.state.services()  # type: ignore[attr-defined]
    table, version = dr.build(ctx, orch.runs, "MOZ")
    # the synthetic atlas carries no index: two values, as Mozambique's table holds them
    i = table.schema.get_field_index("mean_rwi")
    table = table.set_column(i, "mean_rwi", pa.array([0.4, -0.3][: table.num_rows]))
    dr.write(orch.runs, "MOZ", table, version)
    r = c.get("/api/ranks/MOZ/rwi-map")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    assert body["status"] == "computed" and body["reference_version"] == version
    assert body["count"] == 2 and body["rwi"] == [-0.3, 0.4]
    assert len(body["lon"]) == len(body["lat"]) == 2
    assert body["credit"] == CREDIT_LINE
    tag = r.headers["etag"]
    assert tag == rwi_map.etag("MOZ", version) and "max-age" in r.headers["cache-control"]
    again = c.get("/api/ranks/MOZ/rwi-map", headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.content == b""


def test_the_release_view_serves_the_same_map(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the release view protects is household-level data; a settlement's wealth is not."""
    granular = client.get("/api/ranks/MOZ/rwi-map").content
    monkeypatch.setenv("GISELE_VIEW", "release")
    assert client.get("/api/ranks/MOZ/rwi-map").content == granular
