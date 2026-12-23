"""Author snapshots, cache boundaries, and runs surviving a wipe."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace
from typing import Any

import pyarrow.parquet as pq
import pytest
import shapely

from gisele.api.runner import RunParams
from gisele.core import canonical, graph
from gisele.core.features import Feature
from gisele.core.version import CODE_VERSION
from tests.fixtures.golden import LAT0, LON0, block, client_on, new_site
from tests.fixtures.runs import wait_finished


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    c = client_on(tmp_path_factory.mktemp("edits_data"), tmp_path_factory.mktemp("edits_home"))
    site = new_site(c)
    orch, _, reg = c.app.state.services()
    # These API tests exercise the readers through routing, without the tariff searches.
    readers = {
        "block1",
        "block2",
        "block3",
        "block3_high",
        "block4",
        "block5",
        "block5_pick",
        "block7_route",
    }
    orch.specs = {name: spec for name, spec in orch.specs.items() if name in readers}
    return {"client": c, "site": site, "orch": orch, "registry": reg}


@pytest.fixture(scope="module")
def studied(env: dict[str, Any]) -> dict[str, Any]:
    c, site, orch = env["client"], env["site"], env["orch"]
    base = c.post("/api/runs", json={"site_id": site}).json()["run_id"]
    assert wait_finished(orch, base)["status"] == "done"
    env["base"] = base
    return env


def posted(env: dict[str, Any], who: str, kind: str, geometry: Any, **props: Any) -> dict:
    r = env["client"].post(
        f"/api/sites/{env['site']}/features",
        json={
            "who": who,
            "kind": kind,
            "geometry": shapely.geometry.mapping(geometry),
            "properties": props,
        },
    )
    assert r.status_code == 200, r.text
    return dict(r.json()["feature"])


def started(env: dict[str, Any], who: str | None, **params: Any) -> str:
    r = env["client"].post("/api/runs", json={"site_id": env["site"], "who": who, "params": params})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run_id"])
    assert wait_finished(env["orch"], rid)["status"] == "done"
    return rid


def table(env: dict[str, Any], rid: str) -> Any:
    return pq.read_table(io.BytesIO(env["orch"].read(rid, "block2", "buildings.parquet")))


@pytest.fixture(scope="module")
def added(studied: dict[str, Any]) -> tuple[str, dict]:
    env = studied
    f = posted(
        env,
        "builder",
        "building_added",
        shapely.box(LON0 + 0.017, LAT0 - 0.010, LON0 + 0.0171, LAT0 - 0.0099),
    )
    # Geometry changes need the full twin/demand/network path, with the fixed-offer
    # sensitivity avoiding an unrelated tariff search for each edited geometry.
    return started(env, "builder", mode="fixed_offer"), f


def test_empty_snapshot_and_other_authors_keep_the_run_key(studied: dict[str, Any]) -> None:
    env = studied
    orch, reg, base = env["orch"], env["registry"], env["base"]
    run = reg.get_run(base)
    params = RunParams.model_validate(run["params"])
    site = reg.get_site(env["site"])
    from gisele.api.runner import aoi_of

    aoi = aoi_of(site)
    cat = canonical.digest([orch.catalogue_digest(aoi), orch.productive_v2_digest(aoi)])
    # the wind reading is on by default, so the atlas's 10 m layer enters the
    # catalogue part as `run_key` mixes it in
    from gisele.api.runner import wind_digest

    cat = canonical.digest([cat, wind_digest(orch.ctx, aoi)])
    # The key's recipe before edits existed.
    old_versions: dict[str, str] = {}
    assert "features" not in run["params"] and "feature_author" not in run["params"]
    expected = canonical.digest(
        {
            "aoi": aoi.hash,
            # older params had no `fresh`: it stays out of every key, so the older recipe leaves it
            # out too
            "params": params.model_dump(mode="json", exclude={"field_of", "fresh"}),
            "public_facilities": False,
            "catalogue": cat,
            "code": CODE_VERSION,
            "blocks": {
                name: [old_versions.get(name, spec.code_version), *spec.uses]
                for name, spec in sorted(orch.specs.items())
            },
        }
    )
    assert run["run_key"] == expected
    f = posted(
        env, "other", "building_added", shapely.box(LON0, LAT0, LON0 + 0.0001, LAT0 + 0.0001)
    )
    assert started(env, None, features=[f], feature_author="other") == base
    assert started(env, "empty") == base
    # Trees and mountains are snapshotted and shown, but no block consumes them.
    for lc in ("trees", "mountain"):
        posted(
            env, "display", "land_class", shapely.Point(LON0, LAT0).buffer(0.0002), land_class=lc
        )
    shown = started(env, "display")
    assert shown != base
    before = {b["block"]: b["output_sha256"] for b in reg.get_blocks(base)}
    after = {b["block"]: b["output_sha256"] for b in reg.get_blocks(shown)}
    assert before == after


def test_a_run_without_who_reads_no_edit_store(
    studied: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review nit: the site's edit store is read only for a caller with a `who`."""
    import gisele.core.geometry as geometry

    calls: list[Any] = []
    real = geometry.site_hash
    monkeypatch.setattr(geometry, "site_hash", lambda shape: calls.append(shape) or real(shape))
    assert started(studied, None) == studied["base"]
    assert calls == []
    assert started(studied, "nobody yet") == studied["base"]
    assert calls


@pytest.mark.parametrize(
    "features", ["not a list", [{"kind": "no such kind"}], [{"id": "x", "geometry": 3}]]
)
def test_a_malformed_client_snapshot_is_ignored(studied: dict[str, Any], features: Any) -> None:
    """Review nit: a client's own `params.features` is dropped before validation, as the
    server ignores client snapshots, rather than refused with a 422."""
    for who in (None, "empty"):
        assert started(studied, who, features=features) == studied["base"]


def test_an_edits_rerun_is_not_labelled_a_field_rerun(
    studied: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review nit: a rerun with the caller's edits drops the `field_of` link a field
    return's run carries, so it is not shown as that field rerun."""
    env = studied
    orch, reg = env["orch"], env["registry"]
    field_run = {
        **reg.get_run(env["base"]),
        "params": {**reg.get_run(env["base"])["params"], "field_of": env["base"]},
    }
    real_get = reg.get_run
    monkeypatch.setattr(
        reg, "get_run", lambda rid: field_run if rid == "r_field" else real_get(rid)
    )
    seen: list[RunParams] = []
    monkeypatch.setattr(
        orch,
        "start_run",
        lambda site, aoi, card, params, *a: seen.append(params) or ("r_new", False),
    )
    r = env["client"].post("/api/runs/r_field/edits/rerun", json={"who": "empty"})
    assert r.status_code == 200, r.text
    assert r.json()["run_id"] == "r_new"
    assert RunParams.model_validate(field_run["params"]).field_of == env["base"]
    assert seen[0].field_of is None and seen[0].features == ()


@pytest.mark.parametrize(
    ("kind", "props", "reader"),
    [
        ("building_added", {}, "block2"),
        ("building_removed", {"building_id": "b0001"}, "block2"),
        ("land_class", {"land_class": "no_go_pv"}, "block5"),
        ("land_class", {"land_class": "water"}, "block5"),
        ("pv_area", {}, "block5"),
        ("road", {"road_class": "track"}, "block7_route"),
        ("land_class", {"land_class": "no_go_grid"}, "block7_route"),
        ("land_class", {"land_class": "trees"}, None),
        ("land_class", {"land_class": "mountain"}, None),
    ],
)
def test_feature_content_order_and_only_its_readers_rekey(
    env: dict[str, Any],
    kind: str,
    props: dict,
    reader: str | None,
) -> None:
    from gisele.api.runner import aoi_of

    orch = env["orch"]
    aoi = aoi_of(env["registry"].get_site(env["site"]))
    geom = (
        shapely.LineString([(LON0, LAT0), (LON0 + 0.001, LAT0)])
        if kind == "road"
        else (shapely.box(LON0, LAT0, LON0 + 0.001, LAT0 + 0.001))
    )
    f = Feature(id="z", kind=kind, geometry=shapely.geometry.mapping(geom), properties=props)
    other = Feature(
        id="a", kind="land_class", geometry=f.geometry, properties={"land_class": "trees"}
    )
    p = RunParams(features=(f, other))
    cat = orch.catalogue_digest(aoi)
    assert orch.run_key(aoi, p, cat) == orch.run_key(aoi, RunParams(features=(other, f)), cat)
    geometry = json.loads(json.dumps(f.geometry))
    if kind == "road":
        geometry["coordinates"][1][0] += 0.0000000001
    else:
        # Move one corner inward while leaving the bounding box unchanged.
        geometry["coordinates"][0][1][0] -= 0.0000000001
    moved = f.model_copy(update={"geometry": geometry})
    assert orch.run_key(aoi, p, cat) != orch.run_key(aoi, RunParams(features=(moved, other)), cat)
    # the data context: the wind, biomass and hydro readings are on by default, and their keys read
    # the catalogue's digests for the site
    state = SimpleNamespace(
        aoi=aoi,
        params=RunParams(),
        catalogue_digest=cat,
        keys={n.id: n.id for n in graph.nodes()},
        data=SimpleNamespace(ctx=orch.ctx),
    )
    changed = []
    for name in ("block1", "block2", "block5", "block7_route"):
        spec = orch.specs[name]
        # Same upstream keys isolate the direct reader, then graph.downstream is the
        # declaration of all the downstream reruns.
        if orch.block_key(state, spec) != orch.block_key(
            SimpleNamespace(**{**vars(state), "params": p}), spec
        ):
            changed.append(name)
    assert changed == ([reader] if reader else [])
    if reader:
        reruns = graph.downstream([reader])
        assert "block1" not in reruns
        if reader != "block2":
            assert "block2" not in reruns and "block3" not in reruns
        if reader == "block7_route":
            assert "block5" not in reruns and "block5_pick" not in reruns


def test_drawn_building_is_manual_and_removed_buildings_leave_every_output(
    env: dict[str, Any],
    added: tuple[str, dict],
) -> None:
    c, base = env["client"], env["base"]
    rid, f = added
    t = table(env, rid).to_pydict()
    k = t["id"].index(f["id"])
    assert t["class"][k] == "residential" and t["class_rule"][k] == "manual"
    assert t["households"][k] >= 1
    layer = c.get(f"/api/runs/{rid}/layers/block2/buildings").json()
    drawn = next(x["properties"] for x in layer["features"] if x["properties"]["id"] == f["id"])
    assert drawn["class_confidence"] == 1
    before, after = block(c, base, "block2"), block(c, rid, "block2")
    assert after["summary"]["households"]["value"] > before["summary"]["households"]["value"]
    b3, e3 = block(c, base, "block3"), block(c, rid, "block3")

    def expected_connections(b3: dict) -> float:
        return sum(
            b["households"] * b["connection_probability"]
            for b in b3["bundles"]["central"]["buildings"]
        )

    def expected_kwh_day(b3: dict) -> float:
        return sum(
            b["households"] * b["connection_probability"] * b["kwh_day"]
            for b in b3["bundles"]["central"]["buildings"]
        )

    def p50_kwh(b3: dict) -> float:
        return float(b3["bundles"]["central"]["by_year"][-1]["residential_kwh"]["p50"])

    # One extra household need not move the median of 200 draws, of connections or of
    # kWh: block 3 keys every draw by its building's id, and the drawn building's id is
    # random, so whether its draws cross the median depends on the id (with
    # f_eff48209188d3072 the kWh median stays where it was). Its probability-weighted
    # connections and load must grow, and since the other buildings draw the same
    # numbers, no draw falls and neither can the median.
    assert expected_connections(e3) > expected_connections(b3)
    drawn_demand = next(b for b in e3["bundles"]["central"]["buildings"] if b["id"] == f["id"])
    assert drawn_demand["kwh_day"] > 0 and drawn_demand["connection_probability"] > 0
    assert expected_kwh_day(e3) > expected_kwh_day(b3)
    assert p50_kwh(e3) >= p50_kwh(b3)
    r0, r1 = block(c, base, "block7_route"), block(c, rid, "block7_route")
    assert r1["routing"]["tree_length_m"] > r0["routing"]["tree_length_m"]
    bid = str(table(env, base).column("id")[0].as_py())
    posted(
        env,
        "remover",
        "building_removed",
        shapely.Point(LON0, LAT0).buffer(0.0001),
        building_id=bid,
    )
    removed = started(env, "remover", mode="fixed_offer")
    assert bid not in table(env, removed).column("id").to_pylist()

    def contains_id(value: Any) -> bool:
        if isinstance(value, dict):
            return any(contains_id(v) for v in value.values())
        if isinstance(value, list):
            return any(contains_id(v) for v in value)
        return isinstance(value, str) and value == bid

    for step in ("block2", "block3", "block4", "block7_route"):
        assert not contains_id(block(c, removed, step))
    layer = c.get(f"/api/runs/{removed}/layers/block2/buildings").json()
    assert not contains_id(layer)
    from gisele.core.block7.graph import route_from_bytes

    routed = route_from_bytes(env["orch"].read(removed, "block7_route", "route.npz"))
    assert bid not in routed.building_ids.tolist()


def test_a_run_with_features_returns_and_stores_no_author_label(
    env: dict[str, Any],
    added: tuple[str, dict],
) -> None:
    """The `who` label alone scopes 9.1's change and delete routes until sign-in, so a
    run's page, manifest and stored params, open to anyone with its link, never carry it."""
    c, reg = env["client"], env["registry"]
    rid, f = added
    assert f["who"] == "builder"
    bodies = {
        "run": c.get(f"/api/runs/{rid}"),
        "manifest": c.get(f"/api/runs/{rid}/manifest"),
        "runs": c.get("/api/runs", params={"internal": True}),
        "studies": c.get("/api/studies", params={"internal": True}),
    }
    for name, r in bodies.items():
        assert r.status_code == 200, name
        assert "feature_author" not in r.text and '"builder"' not in r.text, name
    assert rid in bodies["runs"].text
    stored = reg.get_run(rid)["params"]
    assert [x["id"] for x in stored["features"]] == [f["id"]]
    assert "feature_author" not in stored and "builder" not in json.dumps(stored)
    assert "feature_author" not in RunParams.model_fields
    from gisele.data import layout

    manifest = json.loads(env["orch"].runs.get_bytes(layout.run_file(rid, "manifest.json")))
    assert manifest["feature_ids"] == [f["id"]] and "builder" not in json.dumps(manifest)


def test_a_drawn_road_enters_routing_and_keeps_upstream_caches(studied: dict[str, Any]) -> None:
    env = studied
    posted(
        env,
        "router",
        "road",
        shapely.LineString([(LON0 + 0.018, LAT0 - 0.010), (LON0 + 0.019, LAT0 - 0.010)]),
        road_class="track",
    )
    rid = started(env, "router", mode="fixed_offer")
    statuses = {b["block"]: b["status"] for b in env["registry"].get_blocks(rid)}
    assert all(statuses[s] == "cached" for s in ("block1", "block2", "block5", "block5_pick"))
    assert statuses["block7_route"] == "done"
    routed = block(env["client"], rid, "block7_route")
    baseline = block(env["client"], env["base"], "block7_route")
    # Routing keeps block 7's own printed version: the `features.block7` input moves its key.
    # Since the input guard (block7/34) a route prints 32, the version the guard leaves alone
    from gisele.core.block7.network import OUTPUT_VERSION as B7

    assert routed["code_version"] == B7
    assert routed["routing"]["road_nodes"] > baseline["routing"]["road_nodes"]


def test_alternative_power_houses_skip_grid_exclusions() -> None:
    from gisele.api.network_run import other_plots

    b5 = {
        "candidates": [{"rank": k, "lon": LON0 + (k - 1) * 0.002, "lat": LAT0} for k in (1, 2, 3)]
    }
    state = SimpleNamespace(params=RunParams())
    assert [p["rank"] for p in other_plots(state, b5, LON0, LAT0)[0]] == [2, 3]
    barrier = Feature(
        id="barrier",
        kind="land_class",
        properties={"land_class": "no_go_grid"},
        geometry=shapely.geometry.mapping(
            shapely.box(LON0 + 0.0015, LAT0 - 0.001, LON0 + 0.0025, LAT0 + 0.001)
        ),
    )
    state.params = RunParams(features=(barrier,))
    assert [p["rank"] for p in other_plots(state, b5, LON0, LAT0)[0]] == [3]
    wide = barrier.model_copy(
        update={
            "geometry": shapely.geometry.mapping(
                shapely.box(LON0 + 0.001, LAT0 - 0.001, LON0 + 0.005, LAT0 + 0.001)
            )
        }
    )
    state.params = RunParams(features=(wide,))
    plots, reason = other_plots(state, b5, LON0, LAT0)
    assert not plots and "no_go_grid" in reason


def test_manifest_wipe_and_rerun_take_live_content_and_keep_old_snapshot(
    env: dict[str, Any],
    added: tuple[str, dict],
) -> None:
    c = env["client"]
    rid, f = added
    manifest = c.get(f"/api/runs/{rid}/manifest").json()
    assert manifest["feature_ids"] == [f["id"]]
    snapshot = manifest["params"]["features"]
    assert set(snapshot[0]) == {"id", "kind", "geometry", "properties"}
    assert c.get(f"/api/runs/{rid}").json()["user_layer"]["status"] == "available"
    edited_geometry = shapely.geometry.mapping(
        shapely.box(LON0 + 0.017, LAT0 - 0.010, LON0 + 0.0172, LAT0 - 0.0099)
    )
    r = c.patch(
        f"/api/sites/{env['site']}/features/{f['id']}",
        json={"who": "builder", "geometry": edited_geometry},
    )
    assert r.status_code == 200
    r = c.post(f"/api/runs/{rid}/edits/rerun", json={"who": "builder"})
    assert r.status_code == 200, r.text
    new = r.json()["run_id"]
    assert new != rid
    assert wait_finished(env["orch"], new)["status"] == "done"
    statuses = {b["block"]: b["status"] for b in env["registry"].get_blocks(new)}
    assert statuses["block1"] == "cached"
    assert all(statuses[step] == "done" for step in ("block2", "block5", "block7_route"))
    assert (
        env["registry"].get_run(new)["params"]["features"][0]["geometry"] != snapshot[0]["geometry"]
    )
    # The endpoint uses the caller, never the original run's author.
    other = c.post(f"/api/runs/{rid}/edits/rerun", json={"who": "empty"})
    assert wait_finished(env["orch"], other.json()["run_id"])["status"] == "done"
    assert other.json()["run_id"] == started(env, "empty", mode="fixed_offer")
    from gisele.api.runner import aoi_of
    from gisele.api.ugc import Ugc
    from gisele.core.geometry import site_hash

    ugc = Ugc(env["registry"].db, env["orch"].runs)
    ugc.wipe(
        site_hash=site_hash(aoi_of(env["registry"].get_site(env["site"])).shape()), who="builder"
    )
    page = c.get(f"/api/runs/{rid}")
    assert page.status_code == 200
    assert page.json()["user_layer"] == {"status": "user layer deleted", "missing_ids": [f["id"]]}
    assert c.get(f"/api/runs/{rid}/manifest").json()["params"]["features"] == snapshot
    assert f["id"] in table(env, rid).column("id").to_pylist()
    assert c.post(f"/api/runs/{rid}/edits/rerun", json={"who": ""}).status_code == 422
    assert c.post("/api/runs/missing/edits/rerun", json={"who": "builder"}).status_code == 404


def test_a_moved_pole_reroutes_block7_and_keeps_upstream_caches(
    studied: dict[str, Any],
) -> None:
    """The edit is stored and snapshotted, block 7's route reruns with the moved pole as a forced
    node and reports it, and every step above it answers from the cache."""
    env = studied
    f = posted(
        env,
        "lineman",
        "pole_moved",
        shapely.Point(LON0 + 0.0102, LAT0 - 0.0100),
        **{"from": [LON0 + 0.0100, LAT0 - 0.0100]},
    )
    assert f["kind"] == "pole_moved" and f["properties"]["from"][0] == LON0 + 0.0100
    rid = started(env, "lineman", mode="fixed_offer")
    statuses = {b["block"]: b["status"] for b in env["registry"].get_blocks(rid)}
    assert all(statuses[s] == "cached" for s in ("block1", "block2", "block5", "block5_pick"))
    assert statuses["block7_route"] == "done"
    params = env["registry"].get_run(rid)["params"]
    params = json.loads(params) if isinstance(params, str) else params
    assert [x["kind"] for x in params["features"]] == ["pole_moved"]
    routed = block(env["client"], rid, "block7_route")
    (rec,) = routed["routing"]["moved_poles"]
    assert rec["status"] in ("connected", "unreachable")
    assert rec["old_node"] in ("removed", "none within one span")
    assert "moved_poles" not in block(env["client"], env["base"], "block7_route")["routing"]
