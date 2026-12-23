"""Each lens's whole-range search (`affordability_range`) in a spawned process of its own: the two
lenses' searches otherwise share one interpreter lock, and a pass holds it, so side by side on
threads they take as long as one after the other.

The run worker hands the child what names the run, never its objects: the run's id, the
lens, its site, parameters and catalogue, and how to open its stores (`store_recipe`). The
child opens the same stores from its own environment, reads the run's stored outputs the
range step can see (each step had stored its output before its future was done), rebuilds
the lens's state on the parent's catalogue, runs the unchanged `affordability_range` and
returns its output, files and layers with the datasets it read. The parent stores them as
it stores its own.

A switch, GISELE_RANGE_PROCESS=1, off by default (the local profile and the tests); the
hosted image turns it on. Any failure of the child (an exception, a broken pool, no answer
within `TIMEOUT_S`) falls back to the step in this process, which gives the same output,
and logs one line."""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from typing import Any

from gisele.core import graph

LOG = logging.getLogger("gisele.range_process")
SWITCH = "GISELE_RANGE_PROCESS"
STEP = "affordability_range"
TIMEOUT_S = 300.0
# the children's priority below the run's process (GISELE_RANGE_NICE, as MicroGridsPy's
# GISELE_MGPY_NICE): their warm-up never slows the pages' steps beside it, and once the
# parent waits they have the worker's cores to themselves
NICE = 10

# one child per lens (two at most, the two lenses' searches at once): a lens's search goes
# to the process its warm-up readied, never queues behind the other lens's warm-up
_POOLS: dict[str, ProcessPoolExecutor] = {}
_LOCK = threading.Lock()
_EXIT = threading.Event()


def enabled() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def _pool(lens: str | None) -> ProcessPoolExecutor:
    key = str(lens)
    with _LOCK:
        if key not in _POOLS:
            from gisele.api.pools import spawn_pool_below

            if not _EXIT.is_set():
                import atexit

                atexit.register(close)
                _EXIT.set()
            _POOLS[key] = spawn_pool_below(1, int(os.environ.get("GISELE_RANGE_NICE", str(NICE))))
        return _POOLS[key]


def close(lens: str | None = None) -> None:
    """End the lens's child (every child without a lens), busy or not; the next search
    starts a new one."""
    from gisele.api.pools import close_pool

    with _LOCK:
        keys = list(_POOLS) if lens is None else [str(lens)]
        pools = [_POOLS.pop(k) for k in keys if k in _POOLS]
    for pool in pools:
        close_pool(pool)


def store_recipe(store: Any) -> Any:
    """How a child opens the same store from its own environment: the store's kind and
    where it is, never a client or a key."""
    from gisele.data.scope import Scoped
    from gisele.data.storage import HttpStore, LocalStore, S3Store

    if store is None:
        return None
    if isinstance(store, Scoped):
        return ("scoped", store_recipe(store.store))
    if isinstance(store, S3Store):
        return ("s3", store.bucket)
    if isinstance(store, LocalStore):
        return ("local", str(store.root))
    if isinstance(store, HttpStore):
        return ("http", store.base_url)
    raise TypeError(f"no recipe for a {type(store).__name__}")


def open_store(recipe: Any) -> Any:
    from gisele.data.scope import Scoped
    from gisele.data.storage import HttpStore, LocalStore, S3Store

    if recipe is None:
        return None
    kind, where = recipe
    if kind == "scoped":
        return Scoped(open_store(where))
    if kind == "s3":
        return S3Store(bucket=where)
    if kind == "local":
        return LocalStore(where)
    if kind == "http":
        return HttpStore(base_url=where)
    raise ValueError(f"unknown store recipe {kind!r}")


def _cache_recipe(cache: Any) -> Any:
    return None if cache is None else (store_recipe(cache.store), cache.cap_bytes)


def _open_cache(recipe: Any) -> Any:
    from gisele.data.cache import Cache

    return None if recipe is None else Cache(open_store(recipe[0]), recipe[1])


def job(state: Any, runs: Any) -> dict[str, Any]:
    """What the child needs, all of it plain data: the run, the lens, the stored steps the
    lens's range step can see, the stores' recipes and the parent's catalogue."""
    root, lens, ctx = state.root, state.lens, state.data.ctx
    background = graph.background_steps()
    stored: list[str] = []
    for name in list(root.results):
        step, on = graph.split_branch(name)
        if on not in (None, lens) or step == STEP:
            continue
        fut = root.futures.get(name)
        if step in background and (fut is None or not fut.done()):
            continue  # a background step still storing its output
        if fut is not None and not fut.done():
            continue
        stored.append(name)
    return {
        "run_id": state.run_id,
        "lens": lens,
        "aoi": state.aoi.model_dump(mode="json"),
        "card": state.card.model_dump(mode="json"),
        "params": state.params.model_dump(mode="json"),
        "catalogue_digest": state.catalogue_digest,
        "stored": sorted(stored),
        "runs": store_recipe(runs),
        "public": store_recipe(ctx.public),
        "cache": _cache_recipe(ctx.cache),
        "point_cache": _cache_recipe(ctx.point_cache),
        "keys": dict(ctx.keys),
        "catalogue": ctx.catalogue.entries,
    }


# in a child: the last run's site data (its layers as fetched), its stored folders as read
# and its pass memo, kept from the warm-up to the search, so the search reads none of them
# again; one run at a time
_SITE: dict[str, Any] = {}
_DATA_POOL: ThreadPoolExecutor | None = None


def _rebuild(j: dict[str, Any]) -> Any:
    """In a child: the run's state from its stored outputs, on the parent's catalogue and
    stores, with the run's site data, the stored folders already read and the pass memo
    kept from an earlier task on this run (a step's folder is written once a run, before its
    future is done, so a folder read once is read whole)."""
    import json

    from gisele.api.pass_memo import PassMemo
    from gisele.api.runner import Orchestrator, RunParams, new_state
    from gisele.core.block0.site import SiteCard
    from gisele.core.types import AOI
    from gisele.data import layout
    from gisele.data.adapters import DataContext
    from gisele.data.catalogue import Catalogue

    global _DATA_POOL
    if _DATA_POOL is None:
        _DATA_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="range-data")
    site_key = json.dumps(
        [j["run_id"], j["params"], j["aoi"], j["card"], j["catalogue_digest"]], sort_keys=True
    )
    if _SITE.get("key") != site_key:
        ctx = DataContext(
            public=open_store(j["public"]),
            catalogue=Catalogue(j["catalogue"]),
            cache=_open_cache(j["cache"]),
            keys=dict(j["keys"]),
            point_cache=_open_cache(j["point_cache"]),
        )
        _SITE.clear()
        _SITE.update(key=site_key, ctx=ctx, data=None, folders={}, memo=PassMemo())
    kept: dict[str, tuple[dict[str, Any], dict[str, bytes]]] = _SITE["folders"]
    runs = open_store(j["runs"])
    folders = [layout.run_file(j["run_id"], n) for n in j["stored"]]
    new = [f for f in folders if f not in kept]
    with ThreadPoolExecutor(max_workers=16, thread_name_prefix="range-io") as io:
        indexes = list(io.map(lambda f: _index(runs, f), new))
        wanted = [(f, n) for f, ix in zip(new, indexes, strict=True) for n in _names(ix)]
        data = list(io.map(lambda w: runs.get_bytes(f"{w[0]}/{w[1]}"), wanted))
    blobs: dict[str, dict[str, bytes]] = {f: {} for f in new}
    for (f, n), b in zip(wanted, data, strict=True):
        blobs[f][n] = b
    for f, ix in zip(new, indexes, strict=True):
        kept[f] = (ix, blobs[f])
    root = new_state(
        _SITE["ctx"],
        _DATA_POOL,
        j["run_id"],
        AOI.model_validate(j["aoi"]),
        SiteCard.model_validate(j["card"]),
        RunParams.model_validate(j["params"]),
        j["catalogue_digest"],
        prefetch=False,
    )
    if _SITE["data"] is None:
        _SITE["data"] = root.data
    root.data = _SITE["data"]
    for name, f in zip(j["stored"], folders, strict=True):
        root.results[name] = Orchestrator._output_of(*kept[f])
    return root


def warm_child(j: dict[str, Any]) -> float:
    """In a child, while the parent computes the affordability step: the run's state and
    one pass at the run's offer, so the search finds this process's imports, data and
    caches ready. The pass's result is dropped; nothing of it reaches an output."""
    t0 = time.perf_counter()
    from gisele.api.affordability import _Design, run_pass
    from gisele.api.income_feedback import compute_state
    from gisele.api.pass_memo import using
    from gisele.api.runner import run_tariff

    view = compute_state(_rebuild(j).branch(j["lens"]), "affordability")
    # the search computes and reports its own passes
    with contextlib.suppress(Exception), using(_SITE["memo"]):
        run_pass(view, _Design(view), run_tariff(view))
    return time.perf_counter() - t0


def run_child(j: dict[str, Any]) -> dict[str, Any]:
    """In the child: the lens's range step on the run's stored outputs, with its phases'
    seconds (for the step's timings.json, never its output)."""
    t0 = time.perf_counter()
    from gisele.api.affordability import affordability_range
    from gisele.api.income_feedback import compute_state
    from gisele.api.pass_memo import using

    root = _rebuild(j)
    view = compute_state(root.branch(j["lens"]), STEP)
    t_state = time.perf_counter()
    with using(_SITE["memo"]) as memo:
        out = affordability_range(view)
    phases = {
        "state_s": round(t_state - t0, 3),
        "search_s": round(time.perf_counter() - t_state, 3),
        "memo_hits": memo.hits,
        "memo_misses": memo.misses,
    }
    return {"out": out, "ledger": root.data.ctx.ledger.rows(), "phases": phases}


def warm(state: Any, runs: Any) -> None:
    """In the parent, as a lens's affordability step starts: a child readies itself for the
    search (`warm_child`) on a core the parent leaves idle. Never waited on; a warm-up that
    fails costs the search only its own start."""
    try:
        fut = _pool(state.lens).submit(warm_child, job(state, runs))
        fut.add_done_callback(lambda f: f.exception())
    except Exception as exc:
        LOG.warning("%s: no warm-up for the range's child (%s)", state.run_id, exc)


def _index(runs: Any, folder: str) -> dict[str, Any]:
    import json

    index: dict[str, Any] = json.loads(runs.get_bytes(f"{folder}/index.json"))
    return index


def _names(index: dict[str, Any]) -> list[str]:
    from gisele.api.runner import Orchestrator

    return Orchestrator._names(index)


def range_step(state: Any, runs: Any, in_process: Callable[[], Any]) -> Any:
    """The lens's range step in a spawned child, else in this process (`in_process`, the
    step's own function on its view), with the same output either way."""
    from concurrent.futures import TimeoutError as FutureTimeout
    from concurrent.futures.process import BrokenProcessPool

    t0 = time.perf_counter()
    try:
        j = job(state, runs)
        got = _pool(state.lens).submit(run_child, j).result(timeout=TIMEOUT_S)
    except Exception as exc:
        if isinstance(exc, (FutureTimeout, BrokenProcessPool)):
            close(state.lens)  # a child that hung or died: the next search starts anew
        LOG.warning(
            "%s %s@%s: the spawned child failed (%s: %s), computed in this process",
            state.run_id,
            STEP,
            state.lens,
            type(exc).__name__,
            str(exc)[:300],
        )
        return in_process()
    state.data.ctx.ledger.record(got["ledger"])
    out = got["out"]
    phases = {**got["phases"], "child_s": round(time.perf_counter() - t0, 3)}
    LOG.info("%s %s@%s in a spawned child: %s", state.run_id, STEP, state.lens, phases)
    return _with_phases(out, phases)


def _with_phases(out: Any, phases: dict[str, float]) -> Any:
    """The step's output with the child's seconds beside its own in timings.json (wall
    clock, never in the output)."""
    import json
    from dataclasses import replace

    files = dict(out.files or {})
    if "timings.json" not in files:
        return out
    timings = json.loads(files["timings.json"])
    timings["process"] = phases
    files["timings.json"] = json.dumps(timings, sort_keys=True).encode()
    return replace(out, files=files)
