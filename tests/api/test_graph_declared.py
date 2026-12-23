"""The run's declared graph against the code.

A synthetic run is made with every step's reads recorded: the upstream outputs it reads, the run
settings, the Assumptions edits, the country row and the catalogue rows. Each read must be declared,
and each must reach the step's key, or a change could be missed (a stale cache) or read before it is
there (a race). The five cache bugs are each one of these checks:

1. a run key without the steps' versions: every step's version is in the run key;
2. table versions missing from step keys: a new table version changes every key;
3. block 7 missing the MV rows: every catalogue row a step prices is declared, and an
   edit of an MV row re-keys block 7;
4. block 6 racing the cost cap: every output a step reads is one it waits for;
5. stale cached reruns: an edit re-keys exactly the steps the graph says read it.
"""

from __future__ import annotations

import dataclasses
import threading
from collections import defaultdict
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import graph
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
Log = set[tuple[str, str]]


# ------------------------------------------------------------------ recording proxies


class _Results(dict):  # type: ignore[type-arg]
    def __init__(self, base: dict[str, Any], log: Log) -> None:
        super().__init__(base)
        self._log = log

    def __getitem__(self, k: str) -> Any:
        self._log.add(("result", k))
        return super().__getitem__(k)

    def get(self, k: str, default: Any = None) -> Any:
        self._log.add(("result", k))
        return super().get(k, default)

    def __contains__(self, k: object) -> bool:
        self._log.add(("result", str(k)))
        return super().__contains__(k)


class _Edits(dict):  # type: ignore[type-arg]
    def __init__(self, base: dict[str, Any], log: Log) -> None:
        super().__init__(base)
        self._log = log

    def __getitem__(self, k: str) -> Any:
        self._log.add(("edit", k))
        return super().__getitem__(k)

    def get(self, k: str, default: Any = None) -> Any:
        self._log.add(("edit", k))
        return super().get(k, default)

    def __contains__(self, k: object) -> bool:
        self._log.add(("edit", str(k)))
        return super().__contains__(k)


class _Params:
    """RunParams with every read recorded; copies stay recorded."""

    def __init__(self, inner: Any, log: Log) -> None:
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_log", log)

    def __getattr__(self, name: str) -> Any:
        inner, log = self._inner, self._log
        if name == "for_block":

            def for_block(prefix: str) -> dict[str, Any]:
                log.add(("edits", prefix))
                result: dict[str, Any] = inner.for_block(prefix)
                return result

            return for_block
        if name == "assumptions":
            return _Edits(inner.assumptions, log)
        if name == "model_copy":
            return lambda **kw: _Params(inner.model_copy(**kw), log)
        if name == "model_dump":
            log.add(("param", "*"))
            return inner.model_dump
        log.add(("param", name))
        return getattr(inner, name)


_current = threading.local()  # the log of the step running on this thread


class _Catalogue(dict):  # type: ignore[type-arg]
    def __init__(self, base: dict[str, Any], log: Log | None) -> None:
        super().__init__(base)
        self._log = log

    def _add(self, k: str) -> None:
        if self._log is not None:
            self._log.add(("row", k))

    def __getitem__(self, k: str) -> Any:
        self._add(k)
        return super().__getitem__(k)

    def get(self, k: str, default: Any = None) -> Any:
        self._add(k)
        return super().get(k, default)

    def items(self) -> Any:
        self._add("*")
        return super().items()

    def values(self) -> Any:
        self._add("*")
        return super().values()


def _recording(run: Any, log: Log) -> Any:
    def wrapped(state: Any) -> Any:
        proxy = dataclasses.replace(
            state,
            results=_Results(state.results, log),
            params=_Params(state.params, log),
        )
        proxy._record_log = log
        _current.log = log
        try:
            return run(proxy)
        finally:
            _current.log = None

    return wrapped


# MicroGridsPy on a reduced year of eight days: the solve in seconds, as the suite needs
MGPY_SMALL = {
    "mgpy.representative_days": 4,
    "mgpy.reduced_year_days": 8,
    "mgpy.step_duration_years": 10,
}


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Log], TestClient, str]:
    from gisele.api import runner

    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("graph_data"))
    # every step, MicroGridsPy included, on a small reduced year so it solves in seconds
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("graph_home"), skip=())
    )
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    logs: dict[str, Log] = defaultdict(set)
    for name, spec in list(orch.specs.items()):
        orch.specs[name] = dataclasses.replace(spec, run=_recording(spec.run, logs[name]))
    real = runner.cost_catalogue

    def cost_catalogue(state: Any) -> Any:
        return _Catalogue(real(state), getattr(state, "_record_log", None))

    runner.cost_catalogue = cost_catalogue  # type: ignore[assignment]
    from gisele.api.sitedata import SiteData

    real_get = SiteData.get

    def get(self: Any, name: str) -> Any:
        log = getattr(_current, "log", None)
        if log is not None:
            log.add(("data", name))
        return real_get(self, name)

    SiteData.get = get  # type: ignore[method-assign]
    try:
        r = client.post(
            "/api/sites",
            json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
        )
        assert r.status_code == 200, r.text
        params = {"assumptions": MGPY_SMALL}
        rr = client.post(
            "/api/runs", json={"site_id": r.json()["site"]["site_id"], "params": params}
        )
        run_id = rr.json()["run_id"]
        wait_finished(orch, run_id)
    finally:
        runner.cost_catalogue = real  # type: ignore[assignment]
        SiteData.get = real_get  # type: ignore[method-assign]
    status = client.get(f"/api/runs/{run_id}").json()
    assert status["run"]["status"] == "done", status
    return dict(logs), client, run_id


# ------------------------------------------------------------------ helpers on the graph


def keyed_closure(step: str) -> set[str]:
    """Every step whose key reaches `step`'s key: its keyed upstream and soft steps, the
    upstream of its derived inputs, and theirs in turn."""
    by = graph.by_id()
    seen: set[str] = set()
    todo = [step]
    while todo:
        n = by[todo.pop()]
        nxt = [*n.keyed_upstream, *n.keyed_soft]
        for i in n.inputs:
            nxt += list(graph.INPUTS[i].upstream)
        for d in nxt:
            if d not in seen:
                seen.add(d)
                todo.append(d)
    return seen


def waited_closure(step: str) -> set[str]:
    """Every step finished before `step` starts: what it waits for, and what those
    waited for (a step finishes only after its own waits)."""
    by = graph.by_id()
    seen: set[str] = set()
    todo = [step]
    while todo:
        n = by[todo.pop()]
        for d in (*n.after, *n.soft):
            if d not in seen:
                seen.add(d)
                todo.append(d)
    return seen


def covering_inputs(step: str) -> set[str]:
    """The inputs whose values reach `step`'s key: its own and its keyed closure's."""
    by = graph.by_id()
    out = set(by[step].inputs)
    for d in keyed_closure(step):
        out.update(by[d].inputs)
    return out


def _covers_param(inputs: set[str], field: str) -> bool:
    return any(field in graph.INPUTS[i].params for i in inputs)


def _covers_edit(inputs: set[str], key: str) -> bool:
    return any(graph.input_reads(graph.INPUTS[i], key) for i in inputs)


def _covers_prefix(inputs: set[str], prefix: str) -> bool:
    if prefix == "catalogue":  # the rows a step prices are checked row by row
        return any(i.startswith("catalogue.") for i in inputs)
    return any(f"{prefix}.*" in graph._declared_edits(graph.INPUTS[i]) for i in inputs)


# ------------------------------------------------------------------ the declaration


def test_every_step_waits_only_for_steps_declared_before_it() -> None:
    order = [n.id for n in graph.nodes()]
    for k, n in enumerate(graph.nodes()):
        for d in (*n.after, *n.soft, *n.keyed_upstream, *n.keyed_soft):
            assert d in order[:k], (n.id, d)
        for i in n.inputs:
            assert i in graph.INPUTS, (n.id, i)
            for d in graph.INPUTS[i].upstream:
                assert d in (*n.after, *n.soft), (n.id, i, d)


def test_the_lens_splits_the_graph_at_block_6() -> None:
    """Blocks 0 to 5 do not vary on the lens, blocks 6 to 12 do; block 7's routing varies on none,
    its cap, search and choice on the lens."""
    lens = {n.id for n in graph.nodes() if n.varies_on_lens}
    assert lens == {
        "block7_connect",
        "block6_preview",
        "block7_search",
        "block7_chosen",
        "block7",
        "block6",
        "block8",
        "block9",
        "block9_rates",
        # The study rescores each lens's stored design
        "row11_study",
        "affordability",
        "affordability_range",
        "block6_mgpy",
        # Wind's and biomass's full checks read each lens's block 6
        "block6_wind_check",
        "block6_biomass_check",
        "block7_plots",
    }
    shared = {n.id for n in graph.nodes()} - lens
    assert shared == {
        "block1",
        "block2",
        "block3",
        "block3_high",
        "block4",
        "block5",
        "block5_pick",
        "block7_route",
        "grid_route",
        # The solar yield record reads block 5 only, the same on each lens
        "row11_yield",
    }
    by = graph.by_id()
    for s in shared:  # a shared step can never wait for one lens
        assert not (set(by[s].after) | set(by[s].soft)) & lens, s
    for n in graph.nodes():  # an input that differs by lens is read by lens steps only
        if any(graph.INPUTS[i].lens for i in n.inputs):
            assert n.varies_on_lens, n.id


def test_what_an_edit_reruns_reads_as_the_pages() -> None:
    assert graph.readers("block6.max_unserved_share") == [
        "block6_preview",
        "block6",
        "block6_mgpy",
        "block6_wind_check",
        "block6_biomass_check",
    ]
    # MicroGridsPy's re-cost runs the loop's final pass again (the preview-first design)
    assert graph.readers("run.mode") == ["affordability", "affordability_range", "block6_mgpy"]
    # MicroGridsPy sizes at the loop's verdict, so whatever moves the verdict re-runs it, and the
    # verdict's second line with it
    assert graph.reruns("block8.savings_rate_real") == [
        "block8",
        "block9",
        "affordability",
        "block9_rates",
        "row11_study",
        "affordability_range",
        "block6_mgpy",
    ]
    assert graph.reruns("mgpy.milp") == ["block6_mgpy"]
    # on the MicroGridsPy engine its settings size every step, and the switch re-runs them
    assert graph.reruns("mgpy.milp", "mgpy")[:2] == ["block6_preview", "block7_chosen"]
    assert "affordability" in graph.reruns("run.supply_engine")
    assert graph.rerun_text("loop.max_passes") == "changing this re-runs supply and business model"
    text = graph.rerun_text("block6.max_unserved_share")
    assert text == "changing this re-runs supply, network, costs and business model"
    ex = graph.export()
    assert {n["id"] for n in ex["nodes"]} == {n.id for n in graph.nodes()}
    assert ex["lenses"] == ["planner", "investor"] and ex["default_lens"] == "planner"


def test_the_micro_gridspy_engine_keys_on_its_code_version() -> None:
    """A new MicroGridsPy bridge re-sizes what the engine sized: on MicroGridsPy the
    engine's input carries the bridge's code version, so block 6 and the loop's passes on
    it re-key; on the preview it stays out of every key."""
    from types import SimpleNamespace

    from gisele.api.graph_inputs import _engine
    from gisele.api.runner import RunParams
    from gisele.core.block6.mgpy_bridge import CODE_VERSION

    on = _engine(SimpleNamespace(params=RunParams(supply_engine="mgpy")))
    assert on["engine"] == "mgpy" and on["code"] == CODE_VERSION
    assert _engine(SimpleNamespace(params=RunParams())) == "preview"


# ------------------------------------------------------------------ against the code


def test_every_read_is_declared_and_reaches_the_key(
    recorded: tuple[dict[str, Log], TestClient, str],
) -> None:
    """Bugs 3, 4 and 5: every output a step reads is one it waits for and one whose key
    reaches its own; every setting, edit, the country row and every catalogue row it
    reads is an input of its own or of a step its key reads."""
    logs, _, _ = recorded
    by = graph.by_id()
    assert set(logs) == set(by), set(by) ^ set(logs)
    problems: list[str] = []
    for step, reads in sorted(logs.items()):
        waits = waited_closure(step)
        keyed = keyed_closure(step)
        inputs = covering_inputs(step)
        for kind, name in sorted(reads):
            if kind == "result":
                if name not in waits:
                    problems.append(f"{step} reads {name} without waiting for it (a race)")
                if name not in keyed:
                    problems.append(f"{step} reads {name}, whose key never reaches its own")
            elif kind == "param" and name != "*" and not _covers_param(inputs, name):
                problems.append(f"{step} reads the run setting {name}, undeclared")
            elif kind == "param" and name == "*":
                problems.append(f"{step} reads every run setting at once")
            elif kind == "edits" and not _covers_prefix(inputs, name):
                problems.append(f"{step} reads the edits of {name}, undeclared")
            elif kind == "edit" and not _covers_edit(inputs, name):
                problems.append(f"{step} reads the edit {name}, undeclared")
            elif (
                kind == "data"
                and name == "country"
                and not any(graph.COUNTRY_TABLE in graph.INPUTS[i].tables for i in inputs)
            ):
                problems.append(f"{step} reads the country row, undeclared")
            elif kind == "row":
                if name == "*":
                    if "catalogue.all" not in inputs:
                        problems.append(f"{step} reads every catalogue row, undeclared")
                elif not _covers_edit(inputs, f"catalogue.{name}"):
                    problems.append(f"{step} prices catalogue.{name}, undeclared")
    assert problems == [], "\n".join(problems)


def test_block7_prices_the_mv_rows_it_declares(
    recorded: tuple[dict[str, Log], TestClient, str],
) -> None:
    """Bug 3: block 7's MV rows are among the rows its key reads."""
    logs, _, _ = recorded
    rows = {name for kind, name in logs["block7_search"] if kind == "row"}
    assert "*" not in rows and rows, rows
    for mv in ("mv_recloser", "step_up_transformer", "minigrid_mv_line_33kv"):
        assert "block7_search" in graph.readers(f"catalogue.{mv}"), mv


def test_keys_follow_the_declaration(recorded: tuple[dict[str, Log], TestClient, str]) -> None:
    """Bugs 1, 2 and 5 on the run's own state: a step's version is in the run key; a new
    table version re-keys every step; an edit re-keys exactly the steps whose declared
    inputs read it (with the same upstream keys), and no other."""
    from gisele.api.runner import RunParams

    _, client, run_id = recorded
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    run = orch.registry.get_run(run_id)
    params = RunParams(**run["params"])
    site = orch.registry.get_site(run["site_id"])
    from gisele.api.app import AOI

    aoi = AOI(
        geometry=site["geom"],
        buffer_m=site["buffer_m"],
        crs=site["site_card"]["working_crs"],
        iso3=site["iso3"],
        admin={},
        hash=site["aoi_hash"],
    )
    cat = orch.catalogue_digest(aoi)
    base = orch.run_key(aoi, params, cat)
    # 1: every step's version is in the run key
    for name, spec in list(orch.specs.items()):
        orch.specs[name] = dataclasses.replace(spec, code_version=spec.code_version + "+x")
        try:
            assert orch.run_key(aoi, params, cat) != base, name
        finally:
            orch.specs[name] = spec
    # the run's state, rebuilt from its outputs, to key each step as the run did, each step that
    # varies on the lens on its branch
    state = _state_of(orch, run_id, params, aoi, cat)
    keys = {name: orch.block_key(view, spec) for name, spec, view in _steps(orch, state)}
    blocks = {b["block"]: b["cache_key"] for b in orch.registry.get_blocks(run_id)}
    assert set(keys) == set(blocks), set(keys) ^ set(blocks)
    for name, k in keys.items():
        spec = orch.specs[graph.split_branch(name)[0]]
        if not spec.content_key and not spec.tolerant:
            assert blocks[name] == k, name
    # the two lenses of a step never share a key
    for n in graph.nodes():
        if n.varies_on_lens:
            a, b = (keys[graph.branch_name(n.id, x)] for x in graph.LENSES)
            assert a != b, n.id
    # 2: a new table version is a new snapshot, and re-keys every step
    other = dataclasses.replace(state, catalogue_digest=cat + "-v-next")
    for name, spec, view in _steps(orch, other):
        assert orch.block_key(view, spec) != keys[name], name
    # 5: an edit re-keys exactly its readers, on both lenses
    edits = {
        "block2.household_rule": "buildings",
        "block2.household_min_area_m2": 20.0,
        "block6.max_unserved_share": 0.03,
        "catalogue.mv_recloser": 5000.0,
        "catalogue.pv_module": 0.2,
        "country.vat_rate": 0.1,
        "block9.operating_model": "community",
        "loop.max_passes": 5,
        "finance.social_rate_real": 0.05,
        "block3.plateau": 0.7,
        "block3.all_public_facilities": True,
        "block1.hrea_threshold": 0.4,
    }
    by = graph.by_id()
    for key, value in edits.items():
        edited = params.model_copy(update={"assumptions": {**params.assumptions, key: value}})
        s2 = dataclasses.replace(state, params=edited)
        changed = {
            graph.split_branch(name)[0]
            for name, spec, view in _steps(orch, s2)
            if orch.block_key(view, spec) != keys[name]
        }
        readers = set(graph.readers(key))
        # a reader through a derived input (which design the lens keeps) re-keys only when
        # the derived value moves; a reader through the edit itself always does
        direct = {
            n
            for n in readers
            if any(
                graph.input_reads(graph.INPUTS[i], key) and not i.startswith("derived.")
                for i in by[n].inputs
            )
        }
        assert direct <= changed <= readers, (key, sorted(changed), sorted(readers))


def _steps(orch: Any, state: Any) -> list[tuple[str, Any, Any]]:
    """Every concrete step of the run: its registry name, its spec and the state it keys
    on (the run's own, or the lens's branch for a step that varies on the lens)."""
    out = []
    for name, spec in orch.specs.items():
        if graph.varies_on_lens(name):
            out += [(graph.branch_name(name, x), spec, state.branch(x)) for x in graph.LENSES]
        else:
            out.append((name, spec, state))
    return out


def _state_of(orch: Any, run_id: str, params: Any, aoi: Any, cat: str) -> Any:
    """A run's state from its stored outputs, with its keys: what keying needs."""
    import json

    from gisele.api.runner import BlockOutput, RunState, _Raw
    from gisele.api.sitedata import SiteData
    from gisele.core.block0.site import SiteCard

    site = orch.registry.get_site(orch.registry.get_run(run_id)["site_id"])
    card = SiteCard(**site["site_card"])
    data = SiteData(orch.ctx.for_run(), aoi, card, orch.data_pool)
    state = RunState(run_id, aoi, card, params, data, cat)
    for b in orch.registry.get_blocks(run_id):
        index = json.loads(orch.read(run_id, b["block"], "index.json"))
        files = {n: orch.read(run_id, b["block"], n) for n in index["files"]}
        out = _Raw(json.loads(orch.read(run_id, b["block"], "output.json")))
        state.results[b["block"]] = BlockOutput(output=out, files=files)
        state.keys[b["block"]] = b["cache_key"]
        spec = orch.specs[graph.split_branch(b["block"])[0]]
        if spec.content_key:
            import gisele.core.canonical as canonical

            state.keys[b["block"]] = canonical.digest(
                {"block": spec.name, "output": b["output_sha256"]}
            )
    return state


def test_the_background_steps_come_after_the_pages() -> None:
    """No page's step waits for any of them, and the whole range's step reads the headline's."""
    assert graph.background_steps() == {
        "block6_mgpy",
        "affordability_range",
        "block6_wind_check",
        "block6_biomass_check",
    }
    for n in graph.nodes():
        if n.id in graph.background_steps():
            continue
        assert not {*n.after, *n.soft} & graph.background_steps(), n.id
    assert "affordability" in graph.by_id()["affordability_range"].after
