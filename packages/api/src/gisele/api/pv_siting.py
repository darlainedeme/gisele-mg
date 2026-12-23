"""The PV job runs after the run, on a remote function of its own, or a
thread on the local profile: the run's pages and times never wait on it, and a page read
never starts it (`stored` only reads). It reads the run's stored outputs, fetches the
public inputs (`gisele.data.pv_sources`), fits and ranks the plots, and stores the result
beside the run. With the Study options switch `pv_siting.activation` on, the plots landing
start a continuation run on the first plot (`continuation`), as the plot-PV loop and a
moved power house continue a run; the continuation never fits again.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Executor
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from gisele.core import canonical, graph
from gisele.core.pv_siting import (
    CELL_LIMIT,
    CODE_VERSION,
    FROM_RUN,
    PLOT,
    Capacity,
    Request,
    Source,
    Terrain,
    activation_on,
)
from gisele.data.pv_siting import cache_key, catalogue_rows, compute
from gisele.data.storage import NotFound, ObjectStore

if TYPE_CHECKING:
    from gisele.api.runner import Orchestrator

# The fit's worker processes: the run worker's four cores by default (GISELE_PV_SITING_WORKERS;
# 1 fits in the calling process). They run PV_NICE steps below it, as MicroGridsPy's do, so a
# run's own steps win the cores when both want them.
WORKERS_ENV = "GISELE_PV_SITING_WORKERS"
DEFAULT_WORKERS = 4
PV_NICE = 10


def fit_workers() -> int:
    return max(1, int(os.environ.get(WORKERS_ENV, str(DEFAULT_WORKERS))))


@contextmanager
def _fit_pool(initializer: Callable[..., None], initargs: tuple[Any, ...]) -> Iterator[Executor]:
    """Spawned workers (never forked) that end with this process, and on leaving."""
    from gisele.api.pools import close_pool, spawn_pool_below_with

    pool = spawn_pool_below_with(fit_workers(), PV_NICE, initializer, initargs)
    try:
        yield pool
    finally:
        close_pool(pool)


def block7_line_rules(read: Callable[[str], dict[str, Any]], lens: str) -> tuple[str, bool]:
    """Block 7's LV mode and whether its MV option is allowed, for the design lens
    (pv-siting/6): the line's cable and the river rule's MV long span follow the run's own
    network settings. A run saved before the lenses keeps one `block7`; a run with neither
    keeps Block 7's defaults (overhead, MV allowed)."""
    for step in (graph.branch_name("block7", lens), "block7"):
        try:
            out = read(step)
        except Exception:
            continue
        params = out.get("parameters") or {}

        def value(name: str, default: Any, _params: dict[str, Any] = params) -> Any:
            got = _params.get(name)
            return got.get("value", default) if isinstance(got, dict) else (got or default)

        mode = str(out.get("mode") or value("mode", "overhead"))
        return mode, str(value("mv_option", "automatic")) != "lv_only"
    return "overhead", True


def request_from_run(
    outline: dict[str, Any],
    read: Callable[[str], dict[str, Any]],
    sources: tuple[Source, ...],
    *,
    seed: int,
    selected_candidate: str | None = None,
    metric_crs: str | None = None,
) -> Request:
    """Read the run's own sizes/peak on both lenses, with no prototype constants, and the
    design lens's Block 7 LV mode and MV option for the line's cable."""
    b5 = read("block5")
    centre = b5["load_centre"]
    capacities = {}
    basis = {}

    def number(value: Any) -> float:
        if isinstance(value, dict):
            value = value.get("value")
        if value is None:
            raise ValueError("PV layout waits for the run's complete supply result")
        return float(value)

    for lens in ("planner", "investor"):
        supply = read(graph.branch_name("block6", lens))
        sizes = supply["sizes"]
        peak_source = graph.branch_name("block6", lens)
        peak = supply.get("inputs", {}).get("peak_kw")
        if peak is None:
            # Preview SupplyResult has no all-year peak. The detailed stored run does;
            # do not substitute the design-year/night floor or generation capacity.
            peak_source = graph.branch_name("block6_mgpy", lens)
            peak = read(peak_source).get("inputs", {}).get("peak_kw")
        capacities[lens] = Capacity(
            pv_kwp=number(sizes["pv_kwp"]),
            battery_usable_kwh=number(sizes["battery_kwh_usable"]),
            peak_kw=number(peak),
        )
        basis[lens] = f"block6@{lens}.sizes; {peak_source}.inputs.peak_kw (all years)"
    design = max(sorted(capacities), key=lambda k: capacities[k].pv_kwp)
    mode, mv_allowed = block7_line_rules(read, design)
    return Request(
        outline=outline,
        load_centre=(centre["lon"], centre["lat"]),
        capacities=capacities,
        sources=sources,
        seed=seed,
        selected_candidate=selected_candidate,
        capacity_basis=basis,
        metric_crs=metric_crs,
        lv_mode=mode,
        mv_allowed=mv_allowed,
    )


def run_stored(
    orch: Orchestrator,
    run_id: str,
    terrain: Terrain,
    sources: tuple[Source, ...],
    *,
    selected_candidate: str | None = None,
) -> dict[str, Any]:
    """Worker hook for the existing engine; its scheduling/activation stays held."""
    record = orch.registry.get_run(run_id)
    if record is None:
        raise ValueError("No such run")
    manifest = json.loads(orch.read(run_id, "manifest.json"))

    def read(step: str) -> dict[str, Any]:
        return dict(json.loads(orch.read(run_id, step, "output.json")))

    request = request_from_run(
        manifest["aoi"]["geometry"],
        read,
        sources,
        seed=int(manifest["seed"]),
        metric_crs=manifest["aoi"]["crs"],
        selected_candidate=selected_candidate,
    )
    ctx = orch.ctx.for_run()
    rates = catalogue_rows(ctx, manifest["params"].get("assumptions", {}))
    return run(orch.runs, run_id, request, terrain, rates, catalogue_sources=ctx.ledger.to_json())


def _status_key(run_id: str) -> str:
    if not run_id or any(
        c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in run_id
    ):
        raise ValueError("Invalid run identifier")
    return f"runs/{run_id}/pv-siting/status.json"


def _result_key(key: str) -> str:
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Invalid PV siting cache key")
    return f"cache/pv-siting/{key}/output.json"


def stored(store: ObjectStore, run_id: str) -> dict[str, Any]:
    """Read only results made by this version; absent data never starts work."""
    try:
        state = json.loads(store.get_bytes(_status_key(run_id)))
    except NotFound:
        return {"status": "not_started", "activation": "held", "code_version": CODE_VERSION}
    if state.get("code_version") != CODE_VERSION:
        return {"status": "stale", "activation": "held", "code_version": CODE_VERSION}
    if state["status"] != "done":
        return dict(state)
    try:
        result = json.loads(store.get_bytes(_result_key(state["cache_key"])))
    except NotFound:
        return {"status": "unavailable", "activation": "held", "code_version": CODE_VERSION}
    if result.get("code_version") != CODE_VERSION:
        return {"status": "stale", "activation": "held", "code_version": CODE_VERSION}
    return dict(result)


def run(
    store: ObjectStore,
    run_id: str,
    request: Request,
    terrain: Terrain,
    rows: Mapping[str, Any] | None = None,
    *,
    catalogue_sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A separately scheduled worker."""
    status_key = _status_key(run_id)
    rates = dict(rows) if rows is not None else catalogue_rows()
    key = cache_key(request, terrain, rates)
    result_key = _result_key(key)

    def status(state: str, **extra: Any) -> None:
        store.put_bytes(
            status_key,
            canonical.canonical_json(
                {
                    "status": state,
                    "code_version": CODE_VERSION,
                    "cache_key": key,
                    "activation": "held",
                    **extra,
                }
            ),
            "application/json",
        )

    try:
        cached = json.loads(store.get_bytes(result_key))
    except NotFound:
        cached = None
    if cached is not None and cached.get("code_version") == CODE_VERSION:
        status("done", cached=True)
        return dict(cached)
    status("running", completed=0, total=None)
    last_progress = float("-inf")

    def progress(done: int, total: int) -> None:
        nonlocal last_progress
        now = time.monotonic()
        if done == total or now - last_progress >= 5:
            status("running", completed=done, total=total)
            last_progress = now

    try:
        result = compute(
            request,
            terrain,
            rates,
            progress=progress,
            pool=_fit_pool if fit_workers() > 1 else None,
        )
    except Exception:
        # Neither exception text nor paths are persisted: adapter failures may carry URLs.
        status("failed", reason="PV siting did not complete; inspect the worker locally")
        raise
    result["cache_key"] = key
    result["catalogue_sources"] = catalogue_sources or []
    layers = result.pop("layers", None)
    if layers is not None:
        body = canonical.canonical_json(layers)
        mask_key = f"cache/pv-siting/{key}/masks.geojson"
        store.put_bytes(mask_key, body, "application/geo+json")
        result["layers"] = {"key": mask_key, "bytes": len(body), "format": "GeoJSON"}
    body = canonical.canonical_json(result)
    store.put_bytes(result_key, body, "application/json")
    status("done", cached=False, result_bytes=len(body))
    return result


# the Sentinel-2 seasons the job reads: January to March and July to October of this
# year, as the timing job and the review studies read them; recorded in every source
SCENE_YEAR = 2025
TOO_LARGE = (
    "Too large for PV siting: this search needs {cells:,} one-metre cells, over the "
    "{limit:,} the PV job holds, so the preview's plot stands. A larger search awaits a "
    "reviewed strategy."
)
FAILED = "PV siting did not complete; the preview's plot stands"


def _put_status(store: ObjectStore, run_id: str, state: str, **extra: Any) -> None:
    store.put_bytes(
        _status_key(run_id),
        canonical.canonical_json(
            {"status": state, "code_version": CODE_VERSION, "activation": "held", **extra}
        ),
        "application/json",
    )


def run_params(run: Mapping[str, Any]) -> Any:
    from gisele.api.runner import RunParams

    raw = run.get("params") or {}
    return RunParams.model_validate(json.loads(raw) if isinstance(raw, str) else raw)


def should_start(params: Any) -> bool:
    """Whether a finished run starts the PV job: the switch on, an interactive run, and
    not a continuation of the PV job's own (it never fits again)."""
    if getattr(params, "batch", False):
        return False
    assumptions = dict(getattr(params, "assumptions", {}) or {})
    return activation_on(assumptions) and FROM_RUN not in assumptions


def footprints(orch: Orchestrator, run_id: str) -> tuple[tuple[Any, ...], str]:
    """The run's own building footprints (geometry only) and their checksum."""
    import hashlib
    import io

    import numpy as np
    import pyarrow.parquet as pq
    import shapely

    body = orch.read(run_id, "block2", "buildings.parquet")
    table = pq.read_table(io.BytesIO(body), columns=["geometry"])
    geoms = shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))
    kept = tuple(g for g in geoms if g is not None and not g.is_empty)
    digest = hashlib.sha256(b"".join(sorted(shapely.to_wkb(np.asarray(kept, dtype=object)))))
    return kept, digest.hexdigest()


def job(orch: Orchestrator, run_id: str, *, year: int = SCENE_YEAR) -> dict[str, Any]:
    """The PV job for one finished run: the size guard, the public inputs, the fit, and
    with the switch on the continuation. Every outcome is written to the run's PV status,
    which the page reads."""
    import tempfile
    from pathlib import Path

    from gisele.data import pv_sources
    from gisele.data.pv_siting import search_cells
    from gisele.data.storage import LocalStore

    manifest = json.loads(orch.read(run_id, "manifest.json"))
    outline, crs = manifest["aoi"]["geometry"], manifest["aoi"]["crs"]
    cells = search_cells(outline, crs)
    if cells > CELL_LIMIT:
        _put_status(
            orch.runs,
            run_id,
            "too_large",
            cells=cells,
            limit=CELL_LIMIT,
            reason=TOO_LARGE.format(cells=cells, limit=CELL_LIMIT),
        )
        return {"run_id": run_id, "status": "too_large", "cells": cells}
    _put_status(orch.runs, run_id, "running", stage="reading the public inputs")
    try:
        with tempfile.TemporaryDirectory(prefix="pv-inputs-") as tmp:
            data = LocalStore(Path(tmp))
            ext = pv_sources.extents(outline, crs)
            got = pv_sources.acquire(data, ext, year)
            failed = sorted(k for k, v in got["sources"].items() if "error" in v)
            if failed:
                raise RuntimeError("PV inputs unavailable: " + ", ".join(failed))
            buildings, digest = footprints(orch, run_id)
            retrieved = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            terrain, sources, _ = pv_sources.assemble(
                data, got["manifest"], ext, crs, buildings, digest, run_id, year, retrieved
            )
            result = run_stored(orch, run_id, terrain, sources)
    except Exception:
        # no exception text or path is stored: adapter failures may carry URLs
        _put_status(orch.runs, run_id, "failed", reason=FAILED)
        raise
    out = {"run_id": run_id, "status": result.get("status"), "chosen": result.get("chosen")}
    run = orch.registry.get_run(run_id) or {}
    if should_start(run_params(run)) and result.get("candidates"):
        out["continued_in"] = continuation(orch, run_id, result)
    return out


# What the catalogue's civil works row covers (cost catalogue v9, `civil_works`, "Civil works on the
# plot", USD 3,000 / 8,000 / 15,000 a site, placeholder, local quotes): one lump for the works on
# the power-house plot, the track to it split out to `access_track` in v9. It names no part that is
# the PV field's own groundworks (no clearing, grading or field drainage line: the building is
# `powerhouse` per m2 and the mounting `pv_mounting` per Wp), so nothing is taken out of it when the
# plot's works are added (nothing counted twice).
CIVIL_FIELD_SHARE = 0.0


def continuation_params(
    params: Any, result: Mapping[str, Any], run_id: str, catalogue_civil_usd: float
) -> Any:
    """The run again on the PV job's first plot, through the parameters blocks 5 to 8
    already read:
    - the power house at the plot's power house (`root_point`): block 5's pick roots the
      network there and block 7 routes from it;
    - `block5.m2_per_kwp` from the fitted fence over the fitted kWp and block 5's spacing
      factor, so block 8's fenced field, fence and land lease follow the fitted plot;
    - `catalogue.civil_works` the catalogue's civil works plus the plot's site works on and to it
      (access track, clearing, earthworks, HAND and water allowances): the power house still needs
      its foundations on any plot, and the track is counted once, inside the plot's works. Its fence
      and cropland lease stay with block 8's own fence and lease lines;
    - those three read as the tool's, tagged proxy (P), wherever a reader sees them
      (`gisele.api.pv_labels`; U would be wrong); no block's code moves, so a run with the switch
      off keeps its key;
    - the marker (`pv_siting.from_run`, `pv_siting.plot`), so the continuation never fits.
    """
    from gisele.core.block5.siting import PARAMS as P5

    first = result["candidates"][0]
    lon, lat = (float(v) for v in first["power_house"]["coordinates"][:2])
    spacing = float(resolve_block5(params, P5)["spacing_factor"].value)
    m2_per_kwp = float(first["fence_area_m2"]) / (float(first["fitted_kwp"]) * spacing)
    works = first["cost"]["site_works_usd"]
    plot_works = sum(float(v) for k, v in works.items() if k not in ("fence", "cropland_lease_pv"))
    catalogue_part = float(catalogue_civil_usd) * (1.0 - CIVIL_FIELD_SHARE)
    note = f"the PV siting's plot {first['candidate_id']} (run {run_id})"
    assumptions = {
        **dict(params.assumptions),
        "block5.m2_per_kwp": {"value": m2_per_kwp, "note": note + ": fitted fence over kWp"},
        "catalogue.civil_works": {
            "value": catalogue_part + plot_works,
            "note": note
            + f": the catalogue's civil works USD {catalogue_part:.2f} plus its site works "
            f"USD {plot_works:.2f}",
        },
        FROM_RUN: run_id,
        PLOT: first["candidate_id"],
    }
    return params.model_copy(
        update={
            "assumptions": assumptions,
            "root_point": (lon, lat),
            "plot_rank": None,
            "power_house_move": None,
            "power_house_tried": (),
            "plot_fit": None,
        }
    )


def catalogue_civil_works(orch: Orchestrator, params: Any) -> float:
    """The run's own catalogue civil works (its catalogue version, mode and the user's edits),
    the value the continuation adds the plot's works to."""
    rows = catalogue_rows(orch.ctx.for_run(), dict(params.assumptions or {}))
    return float(rows["civil_works"]["rate"])


def resolve_block5(params: Any, block5_params: Mapping[str, Any]) -> dict[str, Any]:
    from gisele.core.params import resolve

    return resolve(block5_params, params.for_block("block5"), "block5")


def continuation(orch: Orchestrator, run_id: str, result: Mapping[str, Any]) -> str | None:
    """Start the run again on the first plot; the first run points to it, as a moved power
    house's and the plot-PV loop's runs do. None when the run moved on already."""
    from gisele.api.runner import aoi_of
    from gisele.core.block0.site import SiteCard

    run = orch.registry.get_run(run_id) or {}
    if run.get("moved_to"):
        return None
    base = run_params(run)
    params = continuation_params(base, result, run_id, catalogue_civil_works(orch, base))
    site = orch.registry.get_site(str(run["site_id"]))
    if site is None:
        return None
    aoi = aoi_of(site)
    new_id, _ = orch.start_run(str(run["site_id"]), aoi, SiteCard(**site["site_card"]), params)
    orch.registry.set_moved_to(run_id, new_id)
    return new_id


def page(store: ObjectStore, run_id: str, assumptions: Mapping[str, Any] | None) -> dict[str, Any]:
    """What PV layout shows, from stored results only: a page read never starts the job.
    Off: the preview's plot stands. On: a placeholder until the plots land, then the three
    plots, or "too large for PV siting" over the bound."""
    if not activation_on(dict(assumptions or {})) and FROM_RUN not in (assumptions or {}):
        return {"status": "off", "code_version": CODE_VERSION}
    return stored(store, (assumptions or {}).get(FROM_RUN) or run_id)


def field_checks(
    store: ObjectStore, run_id: str, assumptions: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    """Field plan's What to check, on request: the PV job's checks on the first plot (the
    waterlogging check and its reasons, the wet-season flag among them), as the site
    context lines' checks are passed (id, item, why, field_check, sets)."""
    got = page(store, run_id, assumptions)
    rows = []
    first = (got.get("candidates") or [None])[0]
    for check in got.get("field_checks") or []:
        hand = (first or {}).get("evidence", {}).get("minimum_hand_m")
        why = "; ".join(check.get("reasons") or [])
        crossing = str(check.get("id", "")).startswith("pv_connection_crossing")
        where = ""
        if crossing:
            # pv-siting/6's river rule: how the priced line crosses, and over how much water
            over = check.get("metres_over_water") or 0.0
            if check.get("crossing") == "lv_routed":
                lon, lat = (check.get("at") or [None, None])[:2]
                why += f" ({over:,.0f} m over water, priced as LV on the mapped way)"
                where = f"go to the crossing at {lat:.5f}, {lon:.5f}" if lon is not None else ""
            else:
                why += (
                    f" ({over:,.0f} m of it, priced as an MV long span; the crossing's USD "
                    f"{check.get('crossing_usd') or 0:,.0f} is a placeholder, not yet sourced)"
                )
                where = "walk both banks on the straight line to the centre of the load"
        elif hand is not None:
            why += f" (lowest HAND {hand:.1f} m on the 30 m DEM, a coarse screen)"
        effect = check.get("effect_usd")
        rows.append(
            {
                "id": f"pv_{check.get('id', 'check')}",
                "item": check.get("question") or "Confirm the PV plot",
                "why": why,
                "field_check": (
                    (where or f"walk the fence line of plot {(first or {}).get('candidate_id')}")
                    + (
                        f"; moving to plot {check.get('alternative')} adds USD {effect:,.0f}"
                        if effect is not None
                        else ""
                    )
                ),
                "sets": "the PV plot (block 5's power house, block 8's site works)",
            }
        )
    return rows
