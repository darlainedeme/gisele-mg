"""Find sites' rows as communities through the API: without a community table the rows are the
atlas's outlines, as before; once the 500 m table is built it is the default, each row carries its
members for "Run a study here", and a unit not built answers 404."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import dre
from gisele.api.app import create_app
from gisele.data import find_sites as fs
from gisele.data import find_sites_communities as fc
from gisele.data.adapters import MEMO
from tests.data.test_find_sites import layers
from tests.fixtures import synthetic

OFF = {
    "screens": {
        k: {"on": False}
        for k in (
            "unserved",
            "mv",
            "hv",
            "substation",
            "buildings",
            "density",
            "protected",
            "flood",
            "road",
            "cropland",
        )
    }
}


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    dre._INDEX.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("communities_api_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("communities_api_home"))
    )
    orch, _data_ctx, _ = client.app.state.services()  # type: ignore[attr-defined]
    lay = layers()
    t = fs.assemble(lay, log=lambda _m: None)
    fs.write(orch.runs, "MOZ", t, fs.version_of(lay), lay.sources)
    return {"client": client, "orch": orch, "settlements": t}


def _communities(env: dict[str, Any]) -> fs.Loaded:
    """The settlement table's first two rows as one community, the third alone."""
    cols = fs.as_columns(env["settlements"])
    lon, lat = cols["lon"], cols["lat"]
    tr = fc.projection(lon, lat)
    gm = fc.to_metres(np.asarray(shapely.buffer(shapely.points(lon, lat), 0.002), dtype=object), tr)
    t = fc.aggregate(cols, np.array([0, 0, 1]), gm, tr)
    meta = {
        fs.VERSION_KEY: b"find-sites/1;test;find-sites-communities/1;merge_m=500",
        fs.SOURCES_KEY: b"[]",
    }
    return fs.from_table(t.replace_schema_metadata(meta))


def test_without_a_community_table_the_rows_are_the_outlines(env: dict[str, Any]) -> None:
    c = env["client"]
    cfg = c.get("/api/find-sites/config").json()
    assert [u["key"] for u in cfg["countries"][0]["units"]] == ["outlines"]
    body = c.post("/api/find-sites", json={"iso3": "MOZ", "settings": OFF}).json()
    assert body["unit"] == "outlines" and body["region"]["count"] == 3
    assert all(r["members"] == 1 and r["member_ids"] == [r["dre_id"]] for r in body["rows"])
    assert not any("Each row is a community" in n for n in body["notes"])
    # a unit not built yet answers 404, and a unit that doesn't exist 422
    r = c.post("/api/find-sites", json={"iso3": "MOZ", "unit": "communities-500m"})
    assert r.status_code == 404 and "communities-500m" in r.json()["detail"]
    assert c.post("/api/find-sites", json={"iso3": "MOZ", "unit": "villages"}).status_code == 422


def test_once_built_the_500_m_communities_are_the_default(env: dict[str, Any]) -> None:
    c = env["client"]
    com = _communities(env)
    fs.write(env["orch"].runs, "MOZ", com.table, com.version, com.sources, unit="communities-500m")
    cfg = c.get("/api/find-sites/config").json()
    units = cfg["countries"][0]["units"]
    assert [u["key"] for u in units] == ["communities-500m", "outlines"]
    assert units[0]["rows"] == 2 and units[0]["merge_m"] == 500 and units[1]["rows"] == 3
    body = c.post("/api/find-sites", json={"iso3": "MOZ", "settings": OFF}).json()
    assert body["unit"] == "communities-500m" and body["region"]["count"] == 2
    assert "500 m" in body["unit_words"]
    assert any("Each row is a community" in n for n in body["notes"])
    rows = {r["dre_id"]: r for r in body["rows"]}
    # the anchor is the member with the most buildings; every member is passed on
    big = max(rows.values(), key=lambda r: r["members"])
    assert (
        big["members"] == 2
        and len(big["member_ids"]) == 2
        and big["dre_id"] == big["member_ids"][0]
    )
    assert big["values"]["num_buildings"] == pytest.approx(
        sum(env["settlements"].column("num_buildings").to_pylist()[:2])
    )
    # the outlines stay one switch away
    flat = c.post("/api/find-sites", json={"iso3": "MOZ", "unit": "outlines", "settings": OFF})
    assert flat.json()["unit"] == "outlines" and flat.json()["region"]["count"] == 3
    # regions count communities
    reg = c.get("/api/find-sites/regions", params={"iso3": "MOZ"}).json()
    assert reg["unit"] == "communities-500m" and sum(p["count"] for p in reg["provinces"]) == 2
    # the CSV says what a row is and lists the members
    r = c.post("/api/find-sites.csv", json={"iso3": "MOZ", "settings": OFF})
    assert (
        'filename="find-sites-moz-country-communities-500m.csv"' in r.headers["content-disposition"]
    )
    lines = r.text.splitlines()
    assert any(ln.startswith("# rows: communities") for ln in lines)
    head = next(ln for ln in lines if ln.startswith("rank,"))
    assert head.endswith("outlines in the row,member settlement ids (DRE Atlas geohash)")
    # the estimate reads the community's area: its members' outlines together
    e = c.get(f"/api/find-sites/{big['dre_id']}/estimate", params={"iso3": "MOZ"}).json()
    areas = env["settlements"].column("area_km2").to_pylist()[:2]
    assert e["area_km2"] == pytest.approx(sum(areas), rel=1e-4)


def test_a_cold_ask_reads_only_the_table_it_answers_from(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[str | None] = []
    real = fs.load

    def counted(private: Any, iso3: str, unit: str | None = None) -> fs.Loaded | None:
        read.append(unit)
        return real(private, iso3, unit)

    monkeypatch.setattr(fs, "load", counted)
    c = env["client"]
    assert c.post("/api/find-sites", json={"iso3": "MOZ", "settings": OFF}).json()["unit"] == (
        "communities-500m"
    )
    assert read == ["communities-500m"]
    read.clear()
    c.get("/api/find-sites/regions", params={"iso3": "MOZ", "unit": "outlines"})
    assert read == [None]
    read.clear()
    # a unit not built: only then is the settlement table read, to say which is missing
    r = c.post("/api/find-sites", json={"iso3": "MOZ", "unit": "communities-1000m"})
    assert r.status_code == 404 and "communities-1000m" in r.json()["detail"]
    assert read == ["communities-1000m", None]


def test_the_estimates_404_names_the_table_it_searched(env: dict[str, Any]) -> None:
    # point 3: a member that is not its community's anchor has no row of its own
    member = env["settlements"].column("geohash").to_pylist()[1]
    r = env["client"].get(f"/api/find-sites/{member}/estimate", params={"iso3": "MOZ"})
    assert r.status_code == 404
    assert r.json()["detail"] == f"no row {member} in the MOZ communities-500m table"
