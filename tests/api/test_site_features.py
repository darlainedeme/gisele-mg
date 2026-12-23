"""The map's edits stored per site and per author, and their routes."""

from __future__ import annotations

import io
from typing import Any

import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.cli import main as cli
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
# a second site that overlaps the first
OTHER = shapely.box(LON0 - 0.005, LAT0 - 0.005, LON0 + 0.015, LAT0 + 0.015)


def _square(lon: float, lat: float, d: float = 0.0001) -> dict[str, Any]:
    return shapely.geometry.mapping(shapely.box(lon - d, lat - d, lon + d, lat + d))


def _line(*pts: tuple[float, float]) -> dict[str, Any]:
    return shapely.geometry.mapping(shapely.LineString(pts))


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("edits_data"))
    home = tmp_path_factory.mktemp("edits_home")
    client = TestClient(create_app(profile="test", ctx=ctx, home=home))
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    site_id, run_id = r.json()["site"]["site_id"], r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    t = pq.read_table(io.BytesIO(orch.read(run_id, "block2", "buildings.parquet")))
    bid = str(t.column("id")[0])
    r2 = client.post(
        "/api/sites",
        json={"name": "test site", "geometry": shapely.geometry.mapping(OTHER), "auto_run": False},
    )
    assert r2.status_code == 200, r2.text
    return {
        "client": client,
        "site": site_id,
        "geometry": r.json()["geometry"],
        "other": r2.json()["site"]["site_id"],
        "bid": bid,
        "home": home,
    }


def _post(c: TestClient, site: str, **body: Any) -> Any:
    return c.post(f"/api/sites/{site}/features", json=body)


def _fields(r: Any) -> set[str]:
    assert r.status_code == 422, r.text
    return {".".join(str(x) for x in d["loc"][1:]) for d in r.json()["detail"]}


def test_a_feature_round_trips_and_a_deleted_one_goes(env: dict[str, Any]) -> None:
    """Test 1: posted, listed with id, kind, geometry, properties, who and created time;
    a soft-deleted one is not listed."""
    c, site = env["client"], env["site"]
    r = _post(
        c,
        site,
        kind="land_class",
        geometry=_square(LON0, LAT0, 0.001),
        properties={"land_class": "no_go_grid"},
        who="ana",
    )
    assert r.status_code == 200, r.text
    f = r.json()["feature"]
    assert f["id"].startswith("f_") and f["kind"] == "land_class"
    assert f["properties"] == {"land_class": "no_go_grid"} and f["who"] == "ana"
    assert f["geometry"]["type"] == "Polygon" and f["created"]
    road = _post(
        c,
        site,
        kind="road",
        geometry=_line((LON0, LAT0), (LON0 + 0.002, LAT0)),
        properties={"road_class": "track"},
        who="ana",
    ).json()["feature"]
    listed = c.get(f"/api/sites/{site}/features", params={"who": "ana"}).json()["features"]
    assert [x["id"] for x in listed] == [f["id"], road["id"]]
    # a building drawn takes the household class by default
    b = _post(c, site, kind="building_added", geometry=_square(LON0 + 0.003, LAT0), who="ana")
    assert b.status_code == 200, b.text
    assert b.json()["feature"]["properties"] == {"class": "residential", "subtype": "house"}
    # a building deleted names one of the site's buildings
    rm = _post(
        c,
        site,
        kind="building_removed",
        geometry=_square(LON0, LAT0 + 0.002),
        properties={"building_id": env["bid"]},
        who="ana",
    )
    assert rm.status_code == 200, rm.text
    # a change keeps the kind and checks the new geometry
    p = c.patch(
        f"/api/sites/{site}/features/{road['id']}",
        json={"who": "ana", "geometry": _line((LON0, LAT0), (LON0, LAT0 + 0.002))},
    )
    assert p.status_code == 200, p.text
    assert p.json()["feature"]["geometry"]["coordinates"][-1][1] == pytest.approx(LAT0 + 0.002)
    assert p.json()["feature"]["kind"] == "road"
    d = c.delete(f"/api/sites/{site}/features/{road['id']}", params={"who": "ana"})
    assert d.status_code == 200 and d.json() == {"deleted": road["id"]}
    left = c.get(f"/api/sites/{site}/features", params={"who": "ana"}).json()["features"]
    assert road["id"] not in {x["id"] for x in left} and len(left) == 3
    assert (
        c.delete(f"/api/sites/{site}/features/{road['id']}", params={"who": "ana"}).status_code
        == 404
    )


def test_each_kind_refuses_what_it_should_naming_the_field(env: dict[str, Any]) -> None:
    """Test 2: the wrong geometry type, more than 1 km outside the polygon, an unknown
    land class, a building the site doesn't have, a missing who: a 422 naming the field."""
    c, site = env["client"], env["site"]
    sq = _square(LON0, LAT0)
    assert _fields(
        _post(c, site, kind="road", geometry=sq, properties={"road_class": "track"}, who="ana")
    ) == {"geometry"}
    far = _square(LON0 + 0.03, LAT0)  # about 2.2 km east of the polygon's edge
    assert _fields(_post(c, site, kind="pv_area", geometry=far, who="ana")) == {"geometry"}
    near = _square(LON0 + 0.0105, LAT0)  # about 50 m outside: allowed
    assert _post(c, site, kind="pv_area", geometry=near, who="ana").status_code == 200
    assert _fields(
        _post(c, site, kind="land_class", geometry=sq, properties={"land_class": "lava"}, who="ana")
    ) == {"properties.land_class"}
    assert _fields(
        _post(
            c,
            site,
            kind="building_removed",
            geometry=sq,
            properties={"building_id": "nope"},
            who="ana",
        )
    ) == {"properties.building_id"}
    assert _fields(_post(c, site, kind="pv_area", geometry=sq)) == {"who"}
    assert _fields(_post(c, site, kind="pv_area", geometry=sq, who="x" * 65)) == {"who"}
    assert _fields(
        _post(c, site, kind="pv_area", geometry=sq, properties={"colour": "red"}, who="ana")
    ) == {"properties.colour"}
    assert _fields(_post(c, site, kind="volcano", geometry=sq, who="ana")) == {"kind"}
    # several problems at once, each named
    assert _fields(_post(c, site, kind="road", geometry=sq, properties={})) == {
        "who",
        "geometry",
        "properties.road_class",
    }


def test_features_are_per_site(env: dict[str, Any]) -> None:
    """Test 3: a feature on one site is never listed on another, even one overlapping it."""
    c = env["client"]
    mine = _post(
        c,
        env["other"],
        kind="land_class",
        geometry=_square(LON0, LAT0),
        properties={"land_class": "trees"},
        who="ana",
    ).json()["feature"]
    on_site = {
        x["id"]
        for x in c.get(f"/api/sites/{env['site']}/features", params={"who": "ana"}).json()[
            "features"
        ]
    }
    on_other = c.get(f"/api/sites/{env['other']}/features", params={"who": "ana"}).json()
    assert mine["id"] not in on_site
    assert [x["id"] for x in on_other["features"]] == [mine["id"]]
    # and it cannot be changed or deleted through the other site
    url = f"/api/sites/{env['site']}/features/{mine['id']}"
    assert c.delete(url, params={"who": "ana"}).status_code == 404
    assert (
        c.patch(url, json={"who": "ana", "properties": {"land_class": "water"}}).status_code == 404
    )


def test_features_are_per_author(env: dict[str, Any]) -> None:
    """Test 5: one who's feature is never listed, changed or deleted under another, and a list
    without a who is empty."""
    c, site = env["client"], env["site"]
    f = _post(
        c,
        site,
        kind="land_class",
        geometry=_square(LON0 - 0.002, LAT0),
        properties={"land_class": "water"},
        who="bea",
    ).json()["feature"]
    ana = {
        x["id"]
        for x in c.get(f"/api/sites/{site}/features", params={"who": "ana"}).json()["features"]
    }
    assert f["id"] not in ana
    assert c.get(f"/api/sites/{site}/features").json() == {"features": []}
    url = f"/api/sites/{site}/features/{f['id']}"
    assert (
        c.patch(url, json={"who": "ana", "properties": {"land_class": "trees"}}).status_code == 404
    )
    assert c.delete(url, params={"who": "ana"}).status_code == 404
    assert c.delete(url).status_code == 404
    bea = c.get(f"/api/sites/{site}/features", params={"who": "bea"}).json()["features"]
    assert [x["properties"] for x in bea] == [{"land_class": "water"}]


def test_wipe_counts_features_and_removes_them(
    env: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """Test 4, and the wipe removing live and soft-deleted rows (test 1)."""
    from gisele.core.geometry import site_hash

    home = str(env["home"])
    shash = site_hash(shapely.geometry.shape(env["geometry"]))
    assert (
        cli(
            [
                "ugc",
                "wipe",
                "--site",
                shash,
                "--kind",
                "building_added",
                "--dry-run",
                "--home",
                home,
            ]
        )
        == 0
    )
    assert "would delete: features 1," in capsys.readouterr().out
    assert cli(["ugc", "wipe", "--site", shash, "--home", home]) == 0
    out = capsys.readouterr().out
    assert "deleted: features " in out and "features 0," not in out
    c = env["client"]
    for who in ("ana", "bea"):
        assert c.get(f"/api/sites/{env['site']}/features", params={"who": who}).json() == {
            "features": []
        }
    assert cli(["ugc", "wipe", "--site", shash, "--dry-run", "--home", home]) == 0
    assert "features 0," in capsys.readouterr().out


def _ring(n: int) -> dict[str, Any]:
    """A polygon of exactly `n` GeoJSON positions, its closing one included."""
    import numpy as np

    t = np.linspace(0, 2 * np.pi, n - 1, endpoint=False)
    pts = [(LON0 + 0.003 + 0.001 * np.cos(a), LAT0 + 0.001 * np.sin(a)) for a in t]
    poly = shapely.Polygon(pts)
    assert shapely.get_num_coordinates(poly) == n and poly.is_valid
    return shapely.geometry.mapping(poly)


def test_an_edit_has_at_most_5000_vertices(env: dict[str, Any]) -> None:
    """A run tests each edit against every raster cell and graph edge, so a feature's vertices are
    capped (a D placeholder, `edits.MAX_VERTICES`)."""
    from gisele.core.edits import MAX_VERTICES

    assert MAX_VERTICES == 5000
    c, site = env["client"], env["site"]
    body = {"kind": "land_class", "properties": {"land_class": "trees"}, "who": "dense"}
    ok = _post(c, site, geometry=_ring(5000), **body)
    assert ok.status_code == 200, ok.text
    big = _post(c, site, geometry=_ring(5001), **body)
    assert _fields(big) == {"geometry"}
    assert "5,001 vertices, at most 5,000" in big.json()["detail"][0]["msg"]
    url = f"/api/sites/{site}/features/{ok.json()['feature']['id']}"
    assert _fields(c.patch(url, json={"who": "dense", "geometry": _ring(5001)})) == {"geometry"}


def test_an_author_has_at_most_500_live_edits_per_site(env: dict[str, Any]) -> None:
    """An author's live edits on a site are capped (a D placeholder, `edits.MAX_FEATURES`); a
    deleted edit frees its place, another author is unaffected."""
    from gisele.api.ugc import Ugc
    from gisele.core.edits import MAX_FEATURES
    from gisele.core.geometry import site_hash

    assert MAX_FEATURES == 500
    c, site = env["client"], env["site"]
    orch, _, reg = c.app.state.services()  # type: ignore[attr-defined]
    ugc = Ugc(reg.db, orch.runs)
    shash = site_hash(shapely.geometry.shape(env["geometry"]))
    water = {"land_class": "water"}
    for k in range(MAX_FEATURES - 1):
        ugc.add_feature(shash, "land_class", _square(LON0, LAT0 + k * 1e-6), water, "bulk")
    body = {"kind": "land_class", "geometry": _square(LON0, LAT0), "properties": water}
    last = _post(c, site, who="bulk", **body)
    assert last.status_code == 200, last.text
    over = _post(c, site, who="bulk", **body)
    assert over.status_code == 422
    assert over.json()["detail"][0]["msg"].startswith("at most 500 edits per author on a site")
    assert _post(c, site, who="someone else", **body).status_code == 200
    gone = c.delete(
        f"/api/sites/{site}/features/{last.json()['feature']['id']}", params={"who": "bulk"}
    )
    assert gone.status_code == 200
    assert _post(c, site, who="bulk", **body).status_code == 200
    assert ugc.count_features(shash, "bulk") == MAX_FEATURES
