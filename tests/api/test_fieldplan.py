"""Block 11 through the API: the plan, the forms, the points, the return path into `ugc.uploads`,
the re-run with the field values, and the wipe.

The round trip: a synthetic household survey with known answers, uploaded
through the household schema, makes block 3's decision reproduce the file's customer
count exactly."""

from __future__ import annotations

import io
import json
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


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("field_data"))
    home = tmp_path_factory.mktemp("field_home")
    client = TestClient(create_app(profile="test", ctx=ctx, home=home))
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    return {"client": client, "run_id": run_id, "orch": orch, "home": home}


@pytest.fixture(autouse=True)
def _release_view(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests read the release view's plan, its homes as cells; the granular view the server
    serves until the release has its own test below (the release switch, `gisele.api.release`)."""
    monkeypatch.setenv("GISELE_VIEW", "release")


def test_plan_forms_and_points(env: dict[str, Any]) -> None:
    c, run_id = env["client"], env["run_id"]
    r = c.get(f"/api/runs/{run_id}/fieldplan")
    assert r.status_code == 200, r.text
    plan = r.json()
    assert [it["id"] for it in plan["items"][:2]] == ["land_tenure", "community_acceptance"]
    assert plan["sample_total"] > 0 and plan["schedule"]
    assert {s["kind"] for s in plan["schemas"]} >= {"household_survey", "price_quotes"}
    bases = plan["swing_bases"]
    assert bases["lens"] == "planner" and bases["engine"] == "preview"
    assert bases["items"].keys() == {
        it["id"] for it in plan["items"] if it["swing_usd"] is not None
    }
    assert any(
        basis["measures"] and basis["unit"] == "USD/connection"
        for basis in [*bases["items"].values(), *bases["desk_only"].values()]
    )
    # the days and dropped items redraw it, never dropping a prerequisite
    r2 = c.get(f"/api/runs/{run_id}/fieldplan?days=3&team=2&drop=land_tenure,prices").json()
    dropped = {it["id"]: it["dropped"] for it in r2["items"]}
    assert dropped["land_tenure"] is False and dropped["prices"] is True
    assert len(r2["schedule"]) == 3
    for form in ("household", "business", "key_informant", "prices"):
        x = c.get(f"/api/runs/{run_id}/fieldplan/forms/{form}.xlsx?lang=pt")
        assert x.status_code == 200 and x.content[:2] == b"PK"
    gpx = c.get(f"/api/runs/{run_id}/fieldplan/points.gpx")
    assert gpx.status_code == 200 and b"<gpx" in gpx.content
    gj = c.get(f"/api/runs/{run_id}/fieldplan/points.geojson").json()
    assert gj["type"] == "FeatureCollection"
    t = c.get(f"/api/runs/{run_id}/fieldplan/templates/household_survey.csv")
    assert t.text.startswith("cell_id,") and "building_id" not in t.text


def _buildings(orch: Any, run_id: str) -> list[dict[str, Any]]:
    from gisele.api import fieldplan as fpl

    return fpl.buildings_table(orch.read(run_id, "block2", "buildings.parquet"))


def _metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    import math

    k = 111_320.0 * math.cos(math.radians(b[1]))
    return math.hypot((a[0] - b[0]) * k, (a[1] - b[1]) * 110_574.0)


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_each_swing_is_rebuilt_from_the_measure_its_basis_names(
    env: dict[str, Any], lens: str
) -> None:
    """`swing_bases` names the measure behind each ranked item's swing. Rebuilt from block 9's
    stored tornado, that measure, over its denominator and times its multiplier, gives back the
    item's swing to the cent, and it is the one block 11's own `swing_per_connection` picks, so the
    route's account can never drift from the rank."""
    from gisele.core.block11.plan import swing_per_connection

    c, run_id, orch = env["client"], env["run_id"], env["orch"]
    plan = c.get(f"/api/runs/{run_id}/fieldplan?lens={lens}").json()
    bases = plan["swing_bases"]
    assert bases["lens"] == lens
    block9 = None
    for name in (f"block9@{lens}", "block9"):
        try:
            block9 = json.loads(orch.read(run_id, name, "output.json"))
            break
        except Exception:
            continue
    assert block9 is not None
    rows = {str(r["parameter"]): r for r in block9["tornado"]}
    checked = 0
    for item in plan["items"]:
        basis = bases["items"].get(item["id"])
        if basis is None:
            continue
        row = rows[item["parameter"]]
        values = []
        for measure in basis["measures"]:
            low, high = (float(row[path.rsplit(".", 1)[1]]) for path in measure["source"])
            value = abs(high - low)
            if measure["outcome"] == "net present value":
                connections = measure["denominator"]["value"]
                assert connections > 0
                value /= connections
            values.append(value)
        assert values, item["id"]
        swing = round(max(values), 2)
        connections = next(
            (
                m["denominator"]["value"]
                for m in basis["measures"]
                if m["outcome"] == "net present value"
            ),
            None,
        )
        if connections is not None:
            assert swing == swing_per_connection(row, connections), item["id"]
        multiplier = basis["multiplier"]
        if multiplier is not None:
            swing = round(swing * multiplier["value"], 2)
        assert swing == pytest.approx(item["swing_usd"], abs=0.01), item["id"]
        checked += 1
    assert checked >= 5


def test_no_point_in_either_file_lies_within_3_m_of_a_home(env: dict[str, Any]) -> None:
    """The points files give 100 m cells, never a home."""
    import xml.etree.ElementTree as ET

    c, run_id, orch = env["client"], env["run_id"], env["orch"]
    homes = [
        (float(b["lon"]), float(b["lat"]))
        for b in _buildings(orch, run_id)
        if b["class"] == "residential" and b.get("lon") is not None
    ]
    assert len(homes) > 20
    gj = c.get(f"/api/runs/{run_id}/fieldplan/points.geojson").json()
    every: list[tuple[float, float]] = []
    for f in gj["features"]:
        g = f["geometry"]
        if g["type"] == "Point":
            every.append(tuple(g["coordinates"]))  # type: ignore[arg-type]
        else:
            every += [tuple(xy) for ring in g["coordinates"] for xy in ring]  # type: ignore[misc]
    gpx = ET.fromstring(c.get(f"/api/runs/{run_id}/fieldplan/points.gpx").content)
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    every += [
        (float(w.get("lon") or 0), float(w.get("lat") or 0)) for w in gpx.findall("g:wpt", ns)
    ]
    assert len(every) > 10
    near = [xy for xy in every if any(_metres(xy, h) <= 3.0 for h in homes)]
    assert near == []
    # the page's plan holds no home either: its points and its businesses
    plan = c.get(f"/api/runs/{run_id}/fieldplan").json()
    listed = [(p["lon"], p["lat"]) for p in plan["points"]] + [
        (b["lon"], b["lat"]) for b in plan["businesses"] if b.get("lon") is not None
    ]
    assert not [xy for xy in listed if any(_metres(xy, h) <= 3.0 for h in homes)]
    assert {f["properties"]["id"] for f in gj["features"] if f["properties"]["kind"] == "cell"} == {
        cell["id"] for cell in plan["home_cells"]
    }


def test_until_the_release_the_plan_gives_its_sampled_homes_as_points(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The granular view, the default until the release: the plan and its points files give the
    sampled homes as their points, the same homes the release view puts in its cells."""
    from gisele.api import fieldplan as fpl
    from gisele.core.block11 import plan as fp

    c, run_id, orch = env["client"], env["run_id"], env["orch"]
    cells = c.get(f"/api/runs/{run_id}/fieldplan").json()
    monkeypatch.delenv("GISELE_VIEW")
    plan = c.get(f"/api/runs/{run_id}/fieldplan").json()
    assert plan["home_points"] is True and cells["home_points"] is False
    pool = fpl.sample_pool(_buildings(orch, run_id))
    sample = {
        f"building-{b['id']}" for _, b in fp.building_sample(pool, 5) if b["class"] == "residential"
    }
    shown = {p["id"] for p in plan["points"] if p["kind"] == "building"}
    assert sample and sample <= shown
    assert not [p for p in plan["points"] if p["kind"] == "cell"]
    assert plan["home_sample"] == cells["home_sample"] == len(sample)
    gj = c.get(f"/api/runs/{run_id}/fieldplan/points.geojson").json()
    points = {f["properties"]["id"] for f in gj["features"] if f["geometry"]["type"] == "Point"}
    assert sample <= points
    # the forms are the same in both views: a household answer names its cell
    t = c.get(f"/api/runs/{run_id}/fieldplan/templates/household_survey.csv")
    assert t.text.startswith("cell_id,")


def test_the_cells_counts_sum_to_the_sample_size(env: dict[str, Any]) -> None:
    from gisele.api import fieldplan as fpl
    from gisele.core.block11 import plan as fp

    c, run_id, orch = env["client"], env["run_id"], env["orch"]
    plan = c.get(f"/api/runs/{run_id}/fieldplan").json()
    pool = fpl.sample_pool(_buildings(orch, run_id))
    sample = [b for _, b in fp.building_sample(pool, 5) if b["class"] == "residential"]
    cells = [p for p in plan["points"] if p["kind"] == "cell"]
    assert sample and cells
    assert sum(p["homes"] for p in cells) == plan["home_sample"] == len(sample)
    assert all(p["rule"] for p in cells if p["homes"])


def test_a_return_keyed_by_cell_reaches_the_same_homes_as_the_sample(
    env: dict[str, Any],
) -> None:
    from gisele.api import fieldplan as fpl
    from gisele.core.block11 import plan as fp
    from gisele.core.block11 import returns as rt

    c, run_id, orch = env["client"], env["run_id"], env["orch"]
    cell_url = f"/api/runs/{run_id}/fieldplan/return-cells"
    before = {r["cell_id"]: r["accepted_count"] for r in c.get(cell_url).json()["cells"]}
    plan = c.get(f"/api/runs/{run_id}/fieldplan").json()
    lines = ["cell_id,would_connect"] + [
        f"{p['id']},yes" for p in plan["points"] if p["kind"] == "cell" for _ in range(p["homes"])
    ]
    up = c.post(
        f"/api/runs/{run_id}/fieldplan/uploads",
        json={"kind": "household_survey", "text": "\n".join(lines) + "\n", "who": "test"},
    ).json()
    assert up["validation"]["ok"], up["validation"]["problems"][:3]
    cells = c.get(cell_url).json()
    assert cells["status"] == "available"
    accepted = {r["cell_id"]: r["accepted_count"] for r in cells["cells"]}
    assert {
        key: count - before.get(key, 0)
        for key, count in accepted.items()
        if count != before.get(key)
    } == {p["id"]: p["homes"] for p in plan["points"] if p["kind"] == "cell" and p["homes"]}
    assert all(set(row) == {"cell_id", "accepted_count"} for row in cells["cells"])
    run = orch.registry.get_run(run_id)
    rows = _buildings(orch, run_id)
    v = rt.validate("household_survey", "\n".join(lines) + "\n")
    new, applied = fpl.rerun_params(
        {}, [("household_survey", v)], lambda _: {}, fpl.run_cells(run, rows)
    )
    sample = {
        str(b["id"])
        for _, b in fp.building_sample(fpl.sample_pool(rows), 5)
        if b["class"] == "residential"
    }
    assert set(new["households_surveyed"]) == sample
    assert applied == [f"household survey: {len(sample)} homes into block 3"]
    # a building id is no cell: a return keyed by building is refused
    bad = c.post(
        f"/api/runs/{run_id}/fieldplan/uploads",
        json={
            "kind": "household_survey",
            "text": f"building_id,would_connect\n{rows[0]['id']},yes\n",
        },
    ).json()
    assert bad["upload"] is None
    assert any(p["column"] == "cell_id" for p in bad["validation"]["problems"])
    assert c.get(cell_url).json() == cells


def _residential(orch: Any, run_id: str) -> list[str]:
    t = pq.read_table(io.BytesIO(orch.read(run_id, "block2", "buildings.parquet")))
    rows = t.select(["id", "class", "households", "served"]).to_pylist()
    return [
        str(r["id"])
        for r in rows
        if r["class"] == "residential" and not r["served"] and int(r["households"] or 0) > 0
    ]


def test_return_path_round_trip(env: dict[str, Any]) -> None:
    c, run_id, orch = env["client"], env["run_id"], env["orch"]
    from gisele.api import fieldplan as fpl

    ids = _residential(orch, run_id)
    assert len(ids) > 20
    yes = set(ids[: len(ids) // 3])
    # Every answer names its home's cell; a cell's answers go to its homes in order, so one answer
    # per home in the order the tool applies them says yes for exactly `yes`
    cells = fpl.run_cells(orch.registry.get_run(run_id), _buildings(orch, run_id))
    lines = ["cell_id,would_connect,household_size"] + [
        f"{cid},{'yes' if b in yes else 'no'},4" for cid, homes in cells.items() for b in homes
    ]
    bad = c.post(
        f"/api/runs/{run_id}/fieldplan/uploads",
        json={
            "kind": "household_survey",
            "text": "cell_id,would_connect\nnot-a-cell,yes\n",
        },
    ).json()
    assert bad["upload"] is None and not bad["validation"]["ok"]
    up = c.post(
        f"/api/runs/{run_id}/fieldplan/uploads",
        json={
            "kind": "household_survey",
            "text": "\n".join(lines) + "\n",
            "filename": "hh.csv",
            "who": "test",
        },
    ).json()
    assert up["validation"]["ok"], up["validation"]["problems"][:3]
    uid = up["upload"]["id"]
    listed = c.get(f"/api/runs/{run_id}/fieldplan/uploads").json()["uploads"]
    assert uid in [u["id"] for u in listed]
    assert listed[0]["bucket_key"].startswith("ugc/")
    r = c.post(f"/api/runs/{run_id}/fieldplan/rerun", json={"upload_ids": [uid]})
    assert r.status_code == 200, r.text
    field_run = r.json()["run_id"]
    assert field_run != run_id
    wait_finished(orch, field_run)
    b3 = json.loads(orch.read(field_run, "block3", "output.json"))
    bundle = b3["bundles"]["central"]
    band = bundle["connected_households"]["band"]
    assert band["p10"] == band["p50"] == band["p90"] == len(yes)
    assert any("household survey is in" in w for w in b3["warnings"])
    cmp = c.get(f"/api/runs/{run_id}/fieldplan/compare?field={field_run}").json()
    assert cmp["rows"] and {"desk", "field", "difference"} <= set(cmp["rows"][0])
    # the link back to the desk run is kept with the field run on the server (v3
    # corrections 8c), and it stays out of the run key
    params = orch.registry.get_run(field_run)["params"]
    params = json.loads(params) if isinstance(params, str) else params
    assert params["field_of"] == run_id
    # desk and field figures pair by their key within the lens, named by their quantity
    desk_v = c.get(f"/api/runs/{run_id}/verdict").json()
    field_v = c.get(f"/api/runs/{field_run}/verdict").json()
    for row in cmp["rows"]:
        lens = row["lens"]
        d = {f["key"]: f for f in desk_v["lenses"][lens]["figures"]}[row["key"]]
        f = {f["key"]: f for f in field_v["lenses"][lens]["figures"]}.get(row["key"]) or {}
        assert row["figure"] == d["quantity"] and row["desk"] == d["value"]
        assert row["field"] == f.get("value")
    # a run set against itself differs by nothing
    same = c.get(f"/api/runs/{run_id}/fieldplan/compare?field={run_id}").json()["rows"]
    assert same and all(r["difference"] in (0, None) for r in same)
    assert any(r["difference"] == 0 for r in same)


def test_the_desk_run_stays_out_of_the_run_key(env: dict[str, Any]) -> None:
    from gisele.api.runner import RunParams, aoi_of

    orch = env["orch"]
    run = orch.registry.get_run(env["run_id"])
    aoi = aoi_of(orch.registry.get_site(run["site_id"]))
    cat = orch.catalogue_digest(aoi)
    assert orch.run_key(aoi, RunParams(), cat) == orch.run_key(
        aoi, RunParams(field_of="r_desk"), cat
    )


def test_wipe(env: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    home = str(env["home"])
    assert cli(["ugc", "wipe", "--all", "--home", home]) == 2  # refuses without --yes
    assert cli(["ugc", "wipe", "--all", "--dry-run", "--home", home]) == 0
    out = capsys.readouterr().out
    assert "would delete" in out
    assert cli(["ugc", "wipe", "--who", "test", "--home", home]) == 0
    # the round trip's upload and the cell return's
    assert "uploads 2" in capsys.readouterr().out
    assert cli(["ugc", "wipe", "--all", "--yes", "--home", home]) == 0
    assert "uploads 0" in capsys.readouterr().out
