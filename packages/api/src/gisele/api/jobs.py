"""The data-building jobs behind `gisele mirror` and `gisele precompute`.

A job kind is a plain function from a JSON payload to a JSON result, so the same code
runs here or on a machine of your own.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

JobFn = Callable[[dict[str, Any]], dict[str, Any]]
_REGISTRY: dict[str, JobFn] = {}


def job(kind: str) -> Callable[[JobFn], JobFn]:
    def register(fn: JobFn) -> JobFn:
        _REGISTRY[kind] = fn
        return fn

    return register


def execute(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    if kind not in _REGISTRY:
        raise KeyError(f"unknown job kind {kind!r}")
    started = time.perf_counter()
    result = _REGISTRY[kind](payload)
    result.setdefault("elapsed_s", round(time.perf_counter() - started, 3))
    return result


def kinds() -> list[str]:
    return sorted(_REGISTRY)


HISTORY_MIRRORS = (
    "ntl-li",
    "ntl-black-marble",
    "ghsl-built-s",
    "ghsl-pop",
    "worldpop-series",
    "worldpop-agesex",
    "ob-index",
)

# block 10's hazard layers (gisele.data.mirror.risks)
RISK_MIRRORS = ("risks-flood", "risks-ucdp", "risks-ibtracs")


@job("mirror")
def mirror(payload: dict[str, Any]) -> dict[str, Any]:
    """Build one mirror into the public bucket and return its catalogue entries."""
    from gisele.data.storage import public_store

    store = public_store()
    if store is None:
        raise RuntimeError("no public bucket configured")
    name = str(payload["name"])
    iso3 = str(payload.get("iso3", "MOZ"))
    log_lines: list[str] = []

    def log(msg: str) -> None:
        log_lines.append(msg)
        print(msg, flush=True)

    if name == "overture":
        from gisele.data.mirror import overture_extract

        themes = tuple(payload.get("themes") or ())
        bounds = tuple(payload["bounds"]) if payload.get("bounds") else None
        kwargs: dict[str, Any] = {"log": log, "bounds": bounds}
        if themes:
            kwargs["themes"] = themes
        result = overture_extract.run(store, iso3, **kwargs)
    elif name == "worldpop":
        from gisele.data.mirror import rasters

        result = rasters.mirror_worldpop(store, iso3, log=log)
    elif name == "ghsl":
        from gisele.data.mirror import rasters

        result = rasters.mirror_ghsl_smod(store, iso3, log=log)
    elif name == "ghsl-pop-100m":
        # its own name: `ghsl-pop` is the history series, published in its own namespace, and the
        # raster under that name built here, then failed to publish there
        from gisele.data.mirror import rasters

        result = rasters.mirror_ghsl_pop(store, iso3, log=log)
    elif name == "grid":
        from gisele.data.mirror import grid

        result = grid.run(store, iso3, log=log)
    elif name == "tiles":
        from gisele.data.mirror import tiles

        result = tiles.grid_tiles(store, iso3, log=log)
    elif name == "dre":
        from gisele.data.mirror import dre

        result = dre.run(store, iso3, log=log)
    elif name == "misau":
        from gisele.data.mirror import facilities

        result = facilities.run_misau(store, iso3, log=log)
    elif name == "ingd":
        from gisele.data.mirror import facilities

        result = facilities.run_ingd(store, iso3, log=log)
    elif name == "wind":
        # the 50 m layer stays as stored: a hand download in incoming/ is checked against it and
        # nothing is written
        from gisele.data.catalogue import Catalogue
        from gisele.data.mirror import wind
        from gisele.data.storage import private_store

        stored = Catalogue.load(store).current(wind.DATASET, iso3)
        if stored is None:
            raise ValueError(f"{iso3}: no stored Global Wind Atlas 50 m entry to check against")
        result = {"entries": [], "info": wind.check_50m(private_store(), stored, iso3, log=log)}
    elif name == "wind10":
        # the 10 m layer beside the 50 m one, from the hand download in the private bucket's
        # incoming/: the atlas's terms forbid automatic access
        from gisele.data.mirror import wind

        result = wind.run(store, iso3, log=log, height_m=10)
    elif name == "ramp":
        from gisele.data.mirror import ramp

        result = ramp.run(store, log=log)
    elif name == "gsa":
        from gisele.data.mirror import gsa

        result = gsa.run(store, iso3, log=log)
    elif name == "worldcover":
        from gisele.data.adapters import DataContext, country_border
        from gisele.data.mirror import worldcover

        border = country_border(DataContext.from_env(), iso3)
        if border is None:
            raise RuntimeError(f"no country polygon for {iso3}")
        result = worldcover.run(store, iso3, border, log=log)
    elif name == "minigrids":
        from gisele.data import minigrids
        from gisele.data.storage import private_store

        entries = minigrids.run(store, private_store(), iso3, log=log)
        result = {"entries": [e.model_dump(mode="json") for e in entries]}
    elif name == "grid-planned":
        from gisele.data import grid_planned
        from gisele.data.storage import private_store

        entries = grid_planned.run(store, private_store(), iso3, log=log)
        result = {"entries": [e.model_dump(mode="json") for e in entries]}
    elif name in RISK_MIRRORS:
        from gisele.data.mirror import risks

        result = risks.JOBS[name](store, iso3, log=log)
    elif name in HISTORY_MIRRORS:
        from gisele.data.mirror import history

        kwargs = {}
        if name == "ntl-black-marble":
            from gisele.data.history import load_catalogue

            li = load_catalogue(store).current("ntl-li-harmonised", iso3)
            kwargs["li_url"] = li.uri if li is not None else None
        result = history.JOBS[name](store, iso3, log=log, **kwargs)
    else:
        raise KeyError(f"unknown mirror {name!r}")
    result["log"] = log_lines[-200:]
    return result


@job("relayout_theme")
def relayout_theme(payload: dict[str, Any]) -> dict[str, Any]:
    """Re-lay out a base-theme extract (water, land use) into a new version."""
    from gisele.data.mirror import relayout
    from gisele.data.storage import public_store

    store = public_store()
    if store is None:
        raise RuntimeError("no public bucket configured")
    return relayout.run_theme(store, str(payload.get("iso3", "MOZ")), str(payload["theme"]))


@job("precompute")
def precompute(payload: dict[str, Any]) -> dict[str, Any]:
    """Compute and write a list of resolution-5 partitions (one container's share).

    With `relayout_from`, rewrite that version's partitions into `version` with smaller row groups
    instead of computing them."""
    from gisele.data.adapters import DataContext
    from gisele.data.precompute import PRECOMPUTE_VERSION, relayout_partitions, run_partitions

    ctx = DataContext.from_env()
    if payload.get("relayout_from"):
        return relayout_partitions(
            ctx,
            str(payload.get("iso3", "MOZ")),
            list(payload["partitions"]),
            src=str(payload["relayout_from"]),
            dst=str(payload.get("version", PRECOMPUTE_VERSION)),
        )
    result = run_partitions(
        ctx,
        str(payload.get("iso3", "MOZ")),
        list(payload["partitions"]),
        version=str(payload.get("version", PRECOMPUTE_VERSION)),
        skip_existing=bool(payload.get("skip_existing", True)),
    )
    return result
