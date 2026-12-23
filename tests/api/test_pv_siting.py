"""Tests of pv siting."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from gisele.api import pv_siting as job
from gisele.core import canonical
from gisele.core.pv_siting import CODE_VERSION, Capacity
from gisele.data import adapters
from gisele.data.catalogue import Catalogue
from gisele.data.pv_siting import catalogue_rows
from gisele.data.storage import LocalStore
from tests.fixtures import example, golden
from tests.fixtures.pv_layout_recording import extract_recording
from tests.fixtures.pv_siting import inputs


def test_request_uses_both_stored_lenses_and_run_peak() -> None:
    request, _ = inputs()
    records = {"block5": {"load_centre": {"lon": 33, "lat": -24}}}
    for lens, pv, battery, peak in (("planner", 119.3, 205, 42.76), ("investor", 132, 180, 40)):
        records[f"block6@{lens}"] = {
            "sizes": {"pv_kwp": {"value": pv}, "battery_kwh_usable": {"value": battery}},
            "inputs": {"peak_kw": peak},
        }
    out = job.request_from_run(request.outline, records.__getitem__, request.sources, seed=17)
    lens, capacity = out.design()
    assert lens == "investor"
    assert capacity == Capacity(pv_kwp=132, battery_usable_kwh=205, peak_kw=42.76)
    assert out.seed == 17
    records["block6@planner"].pop("inputs")
    records["block6_mgpy@planner"] = {"inputs": {"peak_kw": 48}}
    preview = job.request_from_run(request.outline, records.__getitem__, request.sources, seed=17)
    assert preview.capacities["planner"].peak_kw == 48
    assert "block6_mgpy@planner.inputs.peak_kw" in preview.capacity_basis["planner"]
    records["block6@investor"]["sizes"]["pv_kwp"]["value"] = None
    with pytest.raises(ValueError, match="waits for"):
        job.request_from_run(request.outline, records.__getitem__, request.sources, seed=17)


def test_worker_cache_progress_and_run_bytes_are_separate(tmp_path, monkeypatch) -> None:
    store = LocalStore(tmp_path)
    request, terrain = inputs()
    originals = {
        f"runs/r_existing/{step}/output.json": canonical.canonical_json({"value": i})
        for i, step in enumerate(
            (
                "block5",
                "block6@planner",
                "block6@investor",
                "block7@planner",
                "block8@planner",
                "block9@planner",
            )
        )
    }
    for key, value in originals.items():
        store.put_bytes(key, value)
    calls = []

    def compute(req, terr, rows, progress, **_):
        calls.append(req)
        progress(1, 2)
        assert job.stored(store, "r_existing")["completed"] == 1
        return {"status": "complete", "code_version": CODE_VERSION, "activation": "held"}

    monkeypatch.setattr(job, "compute", compute)
    result = job.run(store, "r_existing", request, terrain)
    assert job.stored(store, "r_existing") == result
    assert job.run(store, "r_existing", request, terrain) == result
    assert len(calls) == 1
    assert {k: store.get_bytes(k) for k in originals} == originals
    changed = request.model_copy(update={"seed": 17})
    assert job.run(store, "r_existing", changed, terrain)["cache_key"] != result["cache_key"]
    assert len(calls) == 2


def test_failed_fit_is_retryable_and_never_exposes_exception_text(tmp_path, monkeypatch) -> None:
    store = LocalStore(tmp_path)
    request, terrain = inputs()

    def fail(*args, **kwargs):
        raise ValueError("internal-path-detail")

    monkeypatch.setattr(job, "compute", fail)
    with pytest.raises(ValueError, match="internal-path-detail"):
        job.run(store, "r_failed", request, terrain)
    state = job.stored(store, "r_failed")
    assert state["status"] == "failed"
    assert "internal-path-detail" not in json.dumps(state)
    assert not store.list("cache/pv-siting/")
    monkeypatch.setattr(
        job, "compute", lambda *a, **k: {"status": "no_fit", "code_version": CODE_VERSION}
    )
    assert job.run(store, "r_failed", request, terrain)["status"] == "no_fit"
    store.put_bytes("runs/r_failed/pv-siting/status.json", b'{"code_version":"old"}')
    assert job.stored(store, "r_failed")["status"] == "stale"


def test_read_endpoint_never_starts_worker(tmp_path, monkeypatch) -> None:
    client = golden.client_on(tmp_path / "data", tmp_path / "home")
    site = golden.new_site(client)
    orch, _, registry = client.app.state.services()
    registry.create_run("r_sidecar", site, "key", "test", "version", "fixture", 1, {}, "local")

    def forbidden(*args, **kwargs):
        pytest.fail("Opening the page must not run E16")

    monkeypatch.setattr(job, "compute", forbidden)
    monkeypatch.setattr(job, "job", forbidden)
    before = orch.runs.list("runs/r_sidecar/")
    response = client.get("/api/runs/r_sidecar/pv-siting")
    assert response.status_code == 200
    # the switch off (the default): the preview's plot stands
    assert response.json() == {"status": "off", "code_version": CODE_VERSION}
    registry.create_run(
        "r_on",
        site,
        "key2",
        "test",
        "version",
        "fixture",
        1,
        {"assumptions": {"pv_siting.activation": True}},
        "local",
    )
    assert client.get("/api/runs/r_on/pv-siting").json() == {
        "status": "not_started",
        "activation": "held",
        "code_version": CODE_VERSION,
    }
    assert orch.runs.list("runs/r_sidecar/") == before
    assert client.get("/api/runs/r_absent/pv-siting").status_code == 404


def test_zero_pv_worker_has_no_layout_or_site_costs(tmp_path) -> None:
    request, terrain = inputs()
    request = request.model_copy(
        update={
            "capacities": {
                "planner": Capacity(pv_kwp=0, battery_usable_kwh=0, peak_kw=1),
            }
        }
    )
    result = job.run(LocalStore(tmp_path), "r_zero", request, terrain, catalogue_rows())
    assert result["status"] == "no_pv"
    assert result["candidates"] == [] and result["chosen"] is None


def test_worker_hook_reads_immutable_run_geometry_and_no_household_records(
    tmp_path, monkeypatch
) -> None:
    request, terrain = inputs()
    manifest = {
        "aoi": {"geometry": request.outline, "crs": "EPSG:32736"},
        "seed": 17,
        "params": {"assumptions": {"catalogue.mode": "current_v5_0147", "catalogue.fencing": 123}},
    }
    blocks = {
        "block5": {"load_centre": {"lon": request.load_centre[0], "lat": request.load_centre[1]}}
    }
    for lens in ("planner", "investor"):
        blocks[f"block6@{lens}"] = {
            "sizes": {"pv_kwp": {"value": 22}, "battery_kwh_usable": {"value": 44}}
        }
        blocks[f"block6_mgpy@{lens}"] = {"inputs": {"peak_kw": 10}}
    seen = []

    def read(run_id, *parts):
        seen.append(parts)
        return json.dumps(manifest if parts == ("manifest.json",) else blocks[parts[0]]).encode()

    def worker(store, run_id, req, terr, rows, *, catalogue_sources):
        assert canonical.canonical_json(req.outline) == canonical.canonical_json(request.outline)
        assert req.seed == 17
        assert terr is terrain
        assert req.metric_crs == "EPSG:32736"
        assert rows["fencing"]["rate"] == 123
        assert rows["fencing"]["tag"] == "user"
        assert rows["fencing"]["mode"] == "current_v5_0147"
        assert {p["dataset_id"] for p in catalogue_sources} == {
            "cost-catalogue",
            "cost-catalogue-06-revised",
        }
        return {"status": "complete"}

    monkeypatch.setattr(job, "run", worker)
    orch = SimpleNamespace(
        registry=SimpleNamespace(get_run=lambda _: {"site_id": "s_old"}),
        runs=LocalStore(tmp_path),
        read=read,
        ctx=adapters.DataContext(public=None, catalogue=Catalogue()),
    )
    assert job.run_stored(orch, "r_example", terrain, request.sources)["status"] == "complete"
    # block 7's output for its LV mode and MV option (pv-siting/6): it holds no household
    # record; this run stores none, so the lens's and the plain step are tried and missed.
    # The design lens is the request's (`Request.design`): on a tie, the first sorted
    assert {p[0] for p in seen} == {
        "manifest.json",
        "block5",
        "block6@planner",
        "block6@investor",
        "block6_mgpy@planner",
        "block6_mgpy@investor",
        "block7@investor",
        "block7",
    }


def test_the_request_reads_the_design_lenss_lv_mode_and_mv_option() -> None:
    """pv-siting/6: the line goes to the load centre, on Block 7's LV mode and MV option for the
    design lens; with no stored Block 7, Block 7's defaults. No LV tree is read."""
    request, _ = inputs()
    lon, lat = request.load_centre
    blocks = {"block5": {"load_centre": {"lon": lon, "lat": lat}}}
    for lens, pv in (("planner", 22), ("investor", 11)):
        blocks[f"block6@{lens}"] = {
            "sizes": {"pv_kwp": {"value": pv}, "battery_kwh_usable": {"value": 44}},
            "inputs": {"peak_kw": 10},
        }
    blocks["block7@planner"] = {
        "mode": "underground",
        "parameters": {"mv_option": {"value": "lv_only"}},
    }
    seen = []

    def read(step):
        seen.append(step)
        return blocks[step]

    got = job.request_from_run(request.outline, read, request.sources, seed=1)
    assert got.load_centre == (lon, lat)
    assert got.lv_mode == "underground" and got.mv_allowed is False
    assert not hasattr(got, "lv_tree") and "block7@investor" not in seen
    # the investor lens designs when its PV is larger; it stores no Block 7, so the plain step
    # is tried, then Block 7's defaults
    blocks["block6@investor"]["sizes"]["pv_kwp"]["value"] = 30
    none = job.request_from_run(request.outline, read, request.sources, seed=1)
    assert none.lv_mode == "overhead" and none.mv_allowed is True


def test_request_reads_a_stored_run_s_supply_schema() -> None:
    request, _ = inputs()
    records = example.steps()
    out = job.request_from_run(request.outline, records.__getitem__, request.sources, seed=17)
    assert out.capacities["planner"].pv_kwp == 44.36
    assert out.capacities["investor"].pv_kwp == 34.1
    assert out.capacities["planner"].peak_kw == 7.391


def test_village_geometry_extraction_strips_all_home_attributes():
    request, context, audit = extract_recording()
    assert request["target_kwp"] == 119.3 and request["battery_usable_kwh"] == 205
    elevations = request["flood"]["dem"]["elevation_m"]
    assert min(min(row) for row in elevations) == pytest.approx(22.9, abs=0.1)
    assert max(max(row) for row in elevations) == pytest.approx(86.0, abs=0.1)
    assert request["flood"]["water"] == []
    assert request["exclusions"]
    assert all(set(g) == {"type", "coordinates"} for g in request["exclusions"])
    assert 1200 < audit["recorded_plot_area_m2"] < 1300
    squares = [f for f in context if f["properties"]["role"] == "comparison_100m_squares"]
    assert len(squares) == 5 and all(f["properties"]["area_m2"] == 10000 for f in squares)
    serialized = json.dumps({"request": request, "context": context})
    for forbidden in (
        '"households"',
        '"facility_name"',
        '"served"',
        '"hrea"',
        '"roof_material"',
        '"meter"',
    ):
        assert forbidden not in serialized


def test_masks_are_separate_and_progress_is_throttled(tmp_path, monkeypatch) -> None:
    store = LocalStore(tmp_path)
    request, terrain = inputs()
    clock = iter([0, 1, 2, 6, 7])
    monkeypatch.setattr(job.time, "monotonic", lambda: next(clock))
    masks = {"type": "FeatureCollection", "features": []}

    def compute(req, terr, rows, progress, **_):
        for done, expected in ((1, 1), (2, 1), (3, 1), (4, 4), (5, 5)):
            progress(done, 5)
            assert job.stored(store, "r_masks")["completed"] == expected
        return {"status": "no_fit", "code_version": CODE_VERSION, "layers": masks}

    monkeypatch.setattr(job, "compute", compute)
    result = job.run(store, "r_masks", request, terrain)
    assert "features" not in result["layers"]
    body = store.get_bytes(result["layers"]["key"])
    assert json.loads(body) == masks
    assert result["layers"]["bytes"] == len(body)
    assert job.stored(store, "r_masks") == result


def test_four_workers_give_the_bytes_of_one(tmp_path, monkeypatch) -> None:
    """The fit spread over four spawned workers stores exactly what one process stores:
    candidates go out and come back in the same order, whatever the worker count."""
    from tests.fixtures.pv_siting import three_plots

    request, terrain = three_plots()
    rows = catalogue_rows()
    stores, seen = {}, {}
    real = job.compute
    for workers in (1, 4):
        monkeypatch.setenv(job.WORKERS_ENV, str(workers))
        calls: list[tuple[int, int]] = []

        def compute(*args, _calls=calls, _real=real, _workers=workers, **kwargs):
            inner = kwargs["progress"]

            def progress(done: int, total: int) -> None:
                _calls.append((done, total))
                inner(done, total)

            assert (kwargs["pool"] is None) == (_workers == 1)
            return _real(*args, **{**kwargs, "progress": progress})

        monkeypatch.setattr(job, "compute", compute)
        stores[workers] = LocalStore(tmp_path / str(workers))
        job.run(stores[workers], "r_workers", request, terrain, rows)
        seen[workers] = calls
    one, four = ({k: s.get_bytes(k) for k in s.list("cache/")} for s in stores.values())
    assert len(one) == 2 and one == four
    result = json.loads(next(v for k, v in one.items() if k.endswith("output.json")))
    assert result["status"] == "complete" and len(result["attempts"]) == 6
    assert seen[1] == seen[4] == [(i, 6) for i in range(1, 7)]


def test_default_workers_are_the_run_workers_four(monkeypatch) -> None:
    monkeypatch.delenv(job.WORKERS_ENV, raising=False)
    assert job.fit_workers() == 4
    monkeypatch.setenv(job.WORKERS_ENV, "0")
    assert job.fit_workers() == 1


# ---------------------------------------------------------------- activation part 2b


def _fake_orch(tmp_path, params, outline, *, moved_to=None):
    store = LocalStore(tmp_path / "runs")
    store.put_bytes(
        "runs/r_pv/manifest.json",
        json.dumps({"aoi": {"geometry": outline, "crs": "EPSG:32736"}, "seed": 1}).encode(),
    )
    started = []
    registry = SimpleNamespace(
        get_run=lambda rid: {
            "run_id": rid,
            "site_id": "s1",
            "params": params,
            "moved_to": moved_to,
        },
        get_site=lambda sid: {"site_card": {}},
        set_moved_to=lambda a, b: started.append(("moved_to", a, b)),
    )
    orch = SimpleNamespace(
        runs=store,
        registry=registry,
        read=lambda rid, *parts: store.get_bytes("/".join(["runs", rid, *parts])),
        start_run=lambda *a, **k: started.append(("start", a)) or ("r_next", False),
    )
    return orch, store, started


def _result():
    first = {
        "candidate_id": "Pfirst",
        "power_house": {"type": "Point", "coordinates": [33.1, -24.2]},
        "fence_area_m2": 1500.0,
        "fitted_kwp": 132.0,
        "cost": {
            "site_works_usd": {
                "fence": 4000.0,
                "cropland_lease_pv": 200.0,
                "access_track": 1400.0,
                "earthworks": 3800.0,
                "flood_margin_penalty": 3600.0,
                "tree_crowns": 0,
                "canopy_area": 0.0,
                "seasonal_water_allowance": 0,
            }
        },
        "evidence": {"minimum_hand_m": 3.9},
    }
    return {
        "status": "complete",
        "chosen": "Pfirst",
        "candidates": [first],
        "field_checks": [
            {
                "id": "pv_waterlogging",
                "question": "Confirm the plot does not waterlog in the rains",
                "reasons": ["minimum HAND under 5 m"],
                "alternative": "Psecond",
                "effect_usd": 15831.27,
            }
        ],
    }


def test_the_switch_never_reaches_a_block_so_off_is_exact() -> None:
    """Switch-off exactness: `pv_siting.*` is its own prefix, read by no block, so a run's
    every block sees the same parameters with it on or off; off, nothing starts and the
    page says the preview's plot stands."""
    from gisele.api.runner import RunParams
    from gisele.core.pv_siting import SWITCH, activation_on

    off, on = RunParams(), RunParams(assumptions={SWITCH: True})
    for block in (
        "block1",
        "block2",
        "block3",
        "block4",
        "block5",
        "block6",
        "block7",
        "block8",
        "block9",
        "block10",
        "block11",
        "catalogue",
        "country",
    ):
        assert off.for_block(block) == on.for_block(block)
    assert "pv_siting" not in json.dumps(off.model_dump(mode="json"))
    assert not activation_on(off.assumptions) and activation_on(on.assumptions)
    assert not job.should_start(off) and job.should_start(on)
    assert not job.should_start(on.model_copy(update={"batch": True}))
    cont = RunParams(assumptions={SWITCH: True, "pv_siting.from_run": "r_first"})
    assert not job.should_start(cont)  # the continuation never fits again


def test_finished_run_starts_the_job_only_with_the_switch_on(monkeypatch) -> None:
    from gisele.api.runner import Orchestrator, RunParams
    from gisele.core.pv_siting import SWITCH

    launched = []
    for params, expect in ((RunParams(), []), (RunParams(assumptions={SWITCH: True}), ["r1"])):
        orch = SimpleNamespace(pv_launcher=launched.append)
        state = SimpleNamespace(
            run_id="r1", params=params, moved_to=None, plot_fit=None, loop_rerun=None
        )
        Orchestrator._pv_after(orch, state)  # type: ignore[arg-type]
        assert launched == expect
    # a run that continues elsewhere is not fitted: its last run is
    state = SimpleNamespace(
        run_id="r2",
        params=RunParams(assumptions={SWITCH: True}),
        moved_to={"run_id": "r3"},
        plot_fit=None,
        loop_rerun=None,
    )
    Orchestrator._pv_after(SimpleNamespace(pv_launcher=launched.append), state)
    assert launched == ["r1"]


def test_too_large_answers_before_any_download(tmp_path, monkeypatch) -> None:
    from shapely.geometry import box, mapping

    from gisele.data import pv_sources

    def forbidden(*a, **k):
        pytest.fail("a search over the bound must not download anything")

    monkeypatch.setattr(pv_sources, "acquire", forbidden)
    huge = mapping(box(33.0, -24.0, 33.06, -23.94))  # about 6 x 6.7 km
    orch, store, started = _fake_orch(tmp_path, {}, huge)
    out = job.job(orch, "r_pv")
    assert out["status"] == "too_large" and out["cells"] > 25_000_000
    state = job.stored(store, "r_pv")
    assert state["status"] == "too_large"
    assert state["reason"].startswith("Too large for PV siting")
    assert "preview's plot stands" in state["reason"]
    assert started == []


def test_job_failure_is_generic_and_success_continues_only_when_on(tmp_path, monkeypatch) -> None:
    from shapely.geometry import box, mapping

    from gisele.core.pv_siting import SWITCH
    from gisele.data import pv_sources

    small = mapping(box(33.0, -24.0, 33.004, -23.996))
    orch, store, started = _fake_orch(tmp_path, {}, small)
    monkeypatch.setattr(
        pv_sources,
        "acquire",
        lambda *a, **k: {"sources": {"osm": {"error": "HTTPError: http://secret"}}, "manifest": {}},
    )
    with pytest.raises(RuntimeError):
        job.job(orch, "r_pv")
    state = job.stored(store, "r_pv")
    assert state["status"] == "failed" and "secret" not in json.dumps(state)

    monkeypatch.setattr(pv_sources, "acquire", lambda *a, **k: {"sources": {}, "manifest": {}})
    monkeypatch.setattr(pv_sources, "assemble", lambda *a, **k: (None, (), {}))
    monkeypatch.setattr(job, "footprints", lambda *a: ((), "x"))
    monkeypatch.setattr(job, "run_stored", lambda *a, **k: _result())
    out = job.job(orch, "r_pv")
    assert out["chosen"] == "Pfirst" and "continued_in" not in out and started == []

    on = {"assumptions": {SWITCH: True}}
    orch, store, started = _fake_orch(tmp_path / "on", on, small)
    monkeypatch.setattr(job, "continuation", lambda o, rid, res: "r_next")
    assert job.job(orch, "r_pv")["continued_in"] == "r_next"


def test_continuation_takes_the_first_plot_through_existing_parameters() -> None:
    from gisele.api.runner import RunParams
    from gisele.core.pv_siting import FROM_RUN, PLOT, SWITCH

    params = RunParams(assumptions={SWITCH: True}, plot_rank=2)
    cont = job.continuation_params(params, _result(), "r_first", 8000.0)
    assert cont.root_point == (33.1, -24.2)
    assert cont.plot_rank is None and cont.plot_fit is None
    a = cont.assumptions
    assert a[FROM_RUN] == "r_first" and a[PLOT] == "Pfirst" and a[SWITCH] is True
    assert a["block5.m2_per_kwp"]["value"] == pytest.approx(1500.0 / (132.0 * 1.5))
    # the catalogue's civil works plus the works on and to the plot, once: its fence and cropland
    # lease stay block 8's own; the catalogue's row names no PV-field groundworks, so none of it is
    # taken out
    assert job.CIVIL_FIELD_SHARE == 0.0
    assert a["catalogue.civil_works"]["value"] == pytest.approx(8000 + 1400 + 3800 + 3600)
    assert (
        "civil works USD 8000.00 plus its site works USD 8800.00"
        in a["catalogue.civil_works"]["note"]
    )
    assert not job.should_start(cont)


def test_the_catalogue_civil_works_are_the_runs_own() -> None:
    """The value the plot's works are added to: the run's catalogue row, or the user's edit."""
    from types import SimpleNamespace

    from gisele.api.runner import RunParams
    from gisele.data.adapters import DataContext

    orch = SimpleNamespace(ctx=DataContext.from_env(cache=None))
    assert job.catalogue_civil_works(orch, RunParams()) == 8000.0
    edited = RunParams(assumptions={"catalogue.civil_works": 5000})
    assert job.catalogue_civil_works(orch, edited) == 5000.0


def test_page_and_field_checks_read_only_what_the_job_stored(tmp_path) -> None:
    from gisele.core.pv_siting import FROM_RUN, SWITCH

    store = LocalStore(tmp_path)
    assert job.page(store, "r1", {}) == {"status": "off", "code_version": CODE_VERSION}
    assert job.page(store, "r1", {SWITCH: True})["status"] == "not_started"
    assert job.field_checks(store, "r1", {SWITCH: True}) == []
    key = "a" * 64
    store.put_bytes(
        "runs/r1/pv-siting/status.json",
        canonical.canonical_json(
            {"status": "done", "code_version": CODE_VERSION, "cache_key": key}
        ),
    )
    store.put_bytes(
        f"cache/pv-siting/{key}/output.json",
        canonical.canonical_json({**_result(), "code_version": CODE_VERSION}),
    )
    assert job.page(store, "r1", {SWITCH: True})["chosen"] == "Pfirst"
    # the continuation shows the plots of the run it took them from
    assert job.page(store, "r2", {FROM_RUN: "r1"})["chosen"] == "Pfirst"
    rows = job.field_checks(store, "r1", {SWITCH: True})
    assert len(rows) == 1 and rows[0]["id"] == "pv_pv_waterlogging"
    assert "30 m DEM, a coarse screen" in rows[0]["why"]
    assert "USD 15,831" in rows[0]["field_check"]
    # pv-siting/6: each crossing on a road or path names what to verify and where; a long
    # span says its price is not yet sourced
    crossing = {
        "id": "pv_connection_crossing_1",
        "question": "Confirm what carries the mapped road or path over the water here: a "
        "bridge, a ford or a culvert, and whether a line can follow it",
        "reasons": ["connection crosses mapped water on a mapped road or path"],
        "crossing": "lv_routed",
        "metres_over_water": 85.3,
        "at": [36.12345, -16.54321],
        "alternative": "Psecond",
        "effect_usd": 237.71,
    }
    span = {
        "id": "pv_connection_crossing",
        "question": "Confirm the line can span the water: a long-span structure on each bank",
        "reasons": ["connection crosses mapped water on a long span"],
        "crossing": "mv_long_span",
        "metres_over_water": 161.0,
        "crossing_usd": 1492.48,
        "alternative": None,
        "effect_usd": None,
    }
    body = {**_result(), "code_version": CODE_VERSION}
    body["field_checks"] = [*body["field_checks"], crossing, span]
    store.put_bytes(f"cache/pv-siting/{key}/output.json", canonical.canonical_json(body))
    rows = job.field_checks(store, "r1", {SWITCH: True})
    assert [r["id"] for r in rows] == [
        "pv_pv_waterlogging",
        "pv_pv_connection_crossing_1",
        "pv_pv_connection_crossing",
    ]
    assert "a bridge, a ford or a culvert" in rows[1]["item"]
    assert "85 m over water" in rows[1]["why"] and "-16.54321, 36.12345" in rows[1]["field_check"]
    assert "USD 1,492 is a placeholder, not yet sourced" in rows[2]["why"]
    assert rows[2]["field_check"].startswith("walk both banks")
