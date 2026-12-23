"""FastAPI application factory, shared by the local, hosted and test profiles.

Endpoints:
- POST /api/sites               a site from a drawn polygon, a point and radius, a search hit
- POST /api/sites/upload        a site from a file (GeoJSON, KML, shapefile zip, GPKG, CSV)
- GET  /api/sites/{site_id}     the site card and its polygon
- POST /api/runs                start a run (compute ahead) with an offer, bundles, overrides
- GET  /api/runs                recent runs (Home page)
- GET  /api/runs/{run_id}       run and block status
- GET  /api/runs/{run_id}/blocks/{block}         a block's typed output
- GET  /api/runs/{run_id}/layers/{block}/{name}  a map layer (GeoJSON)
- GET  /api/runs/{run_id}/ledger                 the provenance ledger (data panel)
- GET  /api/runs/{run_id}/profile.csv            the hourly year of block 3
- GET  /api/search?q=                            place search (Nominatim, on submit only)
- GET  /api/tiles/{name}.pmtiles                 national vector tiles, served by byte range
Creating a site starts a run with the defaults at once: blocks 1, 2 and 3 begin
before the user moves to the next page.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, cast

import shapely
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from gisele.api import across as ax
from gisele.api import basemap as satellite
from gisele.api import report_cache as kept
from gisele.api import rwi_credit, supply_view
from gisele.api.dre import COMBINE_RADIUS_KM, MAX_PICKS
from gisele.api.find_sites import ISO3_PATTERN
from gisele.api.find_sites import Query as FindSitesQuery
from gisele.api.find_sites import Unit as FindSitesUnit
from gisele.api.http_cache import FinishedRunCache, asset_headers
from gisele.api.registry import Registry, named_card
from gisele.api.report_cache import (
    ANSWERS,
    ANSWERS_PREFIX,
    BANKABILITY,
    DEMAND_DAY,
    RISKS,
    KeptReports,
)
from gisele.api.run_changes import RunChanges, changed_keys, normalize_offer, with_changes
from gisele.api.runner import (
    BLOCK_TITLES,
    Orchestrator,
    RunParams,
    aoi_of,
    derived_params,
    is_run_key,
)
from gisele.core import graph
from gisele.core.block0.parsers import CrsRequired, UploadError, parse_upload
from gisele.core.block0.site import PARAMS as SITE_PARAMS
from gisele.core.block0.site import EntryMode, SiteInput, SiteResult, cluster_polygon, point_radius
from gisele.core.pins import Pin
from gisele.core.types import AOI
from gisele.core.version import CODE_VERSION, __version__, git_sha
from gisele.data import adapters, layout, scope
from gisele.data.adapters import NOMINATIM, DataContext
from gisele.data.cache import Cache
from gisele.data.storage import LocalStore, NotFound, StoreError

Profile = Literal["local", "test"]
# what a saved site is (registry.SITE_KINDS): the app saves studies, the smoke, overlap and probe
# runners say their own kind
SiteKind = Literal["study", "smoke", "probe", "test"]
STATIC = Path(__file__).parent / "static"
# The basemap (OpenFreeMap, keyless) is served through the app's own domain, so a browser behind a
# corporate filter talks to one host only.
BASEMAP_UPSTREAM = "https://tiles.openfreemap.org"
BASEMAP_STYLE = "/api/basemap/styles/liberty"
_BASEMAP_PATH = re.compile(r"[A-Za-z0-9._\-/{}, %+@]+")
_TILE_NAME = re.compile(r"[A-Za-z0-9._-]+")
# a finished run's stored answer (the map layers): five minutes fresh, then served from the browser
# while it checks again, for a day; the ETag makes each check a 304, and a deploy's change shows
# within minutes
STORED_CACHE = "private, max-age=300, stale-while-revalidate=86400"
_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
PV_PENDING = frozenset({"not_started", "queued", "running", "stale", "unavailable", "failed"})


class _BytesLRU:
    """A least-recently-used map of byte bodies, bounded by their total size."""

    def __init__(self, capacity_bytes: int) -> None:
        self.capacity = capacity_bytes
        self.size = 0
        self._d: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> tuple[bytes, str] | None:
        with self._lock:
            hit = self._d.get(key)
            if hit is not None:
                self._d.move_to_end(key)
            return hit

    def put(self, key: str, value: tuple[bytes, str]) -> None:
        with self._lock:
            old = self._d.pop(key, None)
            if old is not None:
                self.size -= len(old[0])
            self._d[key] = value
            self.size += len(value[0])
            while self.size > self.capacity and len(self._d) > 1:
                _, (body, _m) = self._d.popitem(last=False)
                self.size -= len(body)


# fifty Monte Carlo draws per site in a batch, 200 alone
BATCH_DRAWS = 50


def batch_mode(params: RunParams, mgpy: bool) -> RunParams:
    """A batch's run: batch mode on 50 draws, on block 6's quick
    sizing unless the batch shortlists the site for MicroGridsPy."""
    engine = "preview" if mgpy else "preview_only"
    return params.model_copy(update={"batch": True, "draws": BATCH_DRAWS, "supply_engine": engine})


# the longest name a rename takes
SITE_NAME_MAX = 120


class SiteRename(BaseModel):
    name: str


class AtlasSelection(BaseModel):
    dre_ids: list[str] = Field(min_length=1, max_length=MAX_PICKS)
    # `dre.PARAMS["atlas_combine_radius_km"]`: the default and the bound
    radius_km: float = Field(default=COMBINE_RADIUS_KM, gt=0, le=COMBINE_RADIUS_KM)


class SiteRequest(BaseModel):
    mode: EntryMode = EntryMode.DRAW
    geometry: dict[str, Any] | None = None
    point: tuple[float, float] | None = None  # lon, lat
    radius_m: float | None = None
    name: str | None = None
    as_of_year: int | None = None
    buffer_m: float = 200.0
    source_label: str | None = None
    auto_run: bool = True
    # the DRE Atlas settlement the site starts from; with no geometry its
    # outline as published, with one the outline as the user edited it
    dre_id: str | None = None
    dre_ids: list[str] | None = Field(default=None, min_length=1, max_length=MAX_PICKS)
    dre_radius_km: float = Field(default=COMBINE_RADIUS_KM, gt=0, le=COMBINE_RADIUS_KM)
    # block 13: the batch the site belongs to. Its run starts in batch mode with the batch's 50
    # draws, and the site and its runs stay off Home
    batch_id: str | None = Field(default=None, pattern=r"^b_[0-9a-z_]{6,60}$")
    # a batch site's run sizes on block 6's quick sizing alone, MicroGridsPy only when the batch
    # shortlists the site (after the cost probe); a single site's run always has MicroGridsPy after
    # the verdict, whatever this says
    mgpy: bool = False
    # a study unless a runner says otherwise: Home lists studies
    kind: SiteKind = "study"
    # the auto-run's edits of block parameters, "<block>.<name>": value, as the Assumptions drawer
    # sends them: a batch run with one set for all its sites; none by default
    assumptions: dict[str, Any] = Field(default_factory=dict)

    @field_validator("assumptions")
    @classmethod
    def _household_demand(cls, value: dict[str, Any]) -> dict[str, Any]:
        """The household energy inputs, checked before the site is made, as a run's
        are: a bad map answers 422 with its reason, never a failed auto-run."""
        from gisele.core.block3 import household_edits

        if household_edits.KEY in value:
            household_edits.read(value)
        return value


class RunRequest(BaseModel):
    site_id: str
    params: RunParams = RunParams()
    who: str | None = None
    # a sweep's run: the batch it belongs to, kept off Home and the run list and deleted with it, as
    # a batch site's run is. It is not a parameter, so it never enters the run's key. The run starts
    # in batch mode on the batch's 50 draws, on block 6's quick sizing unless `mgpy`, as `POST
    # /api/sites` starts a batch site's
    batch_id: str | None = Field(default=None, pattern=r"^b_[0-9a-z_]{6,60}$")
    mgpy: bool = False

    @model_validator(mode="before")
    @classmethod
    def _no_client_snapshot(cls, data: Any) -> Any:
        """A run's edits come from the store under `who`, never from the client (design
        pass 2.2): a request's own `params.features` is dropped before it is read, so a
        malformed one is ignored rather than refused."""
        if isinstance(data, dict) and isinstance(data.get("params"), dict):
            params = {k: v for k, v in data["params"].items() if k != "features"}
            data = {**data, "params": params}
        return data


class EditsRerun(BaseModel):
    who: str


class QuotesRequest(BaseModel):
    text: str  # the CSV as text


class FieldQuery(BaseModel):
    lens: str | None = None
    days: int | None = None
    team: int | None = None
    meeting: bool = True
    drop: str | None = None  # item ids, comma separated
    budget_cap: float | None = None
    per_diem: float | None = None
    closed: str | None = None  # block 10's rows the user closed on the Risks page


class FieldUpload(BaseModel):
    kind: str  # one of block 11's return schemas
    text: str  # the CSV as text
    filename: str | None = None
    who: str | None = None  # the browser's edit label, not authentication


class FieldRerun(BaseModel):
    upload_ids: list[str]


class FeatureIn(BaseModel):
    """One edit of the site's map: its kind, a GeoJSON geometry, the kind's properties and the
    browser's edit label."""

    kind: str
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = {}
    who: str | None = None


class FeaturePatch(BaseModel):
    """A change to one edit: its geometry, its properties or both; the kind stays."""

    who: str | None = None
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] | None = None


class ProductiveV2Request(BaseModel):
    """The preview's own what-ifs, on top of the run's: pins placed on the page and edits of the
    criteria table ("criteria.<activity>.<criterion>. weight" or ".gate",
    "weights.<group>.<component>")."""

    pins: tuple[Pin, ...] = ()
    overrides: dict[str, float] = {}


class ProductiveSurfaceRequest(ProductiveV2Request):
    """The score surfaces of the preview the page shows: its pins and criteria edits, and the
    activities to draw (every scored activity when empty)."""

    activities: tuple[str, ...] = ()


class ImportRequest(BaseModel):
    text: str  # the full assumptions CSV as text
    start: bool = True  # start the run (false: check the file and say what would re-run)
    lens: str | None = None  # the lens the file was exported under (planner by default)


OLD_LENS = {"public": "planner", "investor": "investor"}


# where the run store keeps a run's files: its bucket and the run's folder, and each step's output
# there. The registry keeps them for the server; a run's answer leaves them out, since the browser
# never reads them
SERVER_ONLY_RUN = ("folder_uri",)
SERVER_ONLY_BLOCK = ("output_uri",)

# an answer that changes as the run goes on, at an address that stays the same: Supply's
# selected figures turn from the preview to the detailed sizing in place
NO_STORE = {"Cache-Control": "private, no-store"}


def _browser_row(row: dict[str, Any], server_only: tuple[str, ...]) -> dict[str, Any]:
    """A registry row as a run's answer gives it to the browser."""
    return {k: v for k, v in row.items() if k not in server_only}


def _browser_run(run: dict[str, Any]) -> dict[str, Any]:
    """A run's row for the browser, its parameters without `fresh`: the web app starts its reruns
    from the parameters it was served, and a rerun of a `fresh` run is a user's run, never
    a full recompute."""
    params = run.get("params")
    if isinstance(params, dict) and "fresh" in params:
        run = {**run, "params": {k: v for k, v in params.items() if k != "fresh"}}
    return _browser_row(run, SERVER_ONLY_RUN)


def run_lenses(run: dict[str, Any], blocks: list[dict[str, Any]]) -> dict[str, Any]:
    """The lenses a run holds: both for a run with lens branches, the one it was run with for a run
    saved before them, which the page shows alone."""
    if any(graph.BRANCH_SEP in str(b.get("block")) for b in blocks):
        return {"branched": True, "lenses": list(graph.LENSES)}
    params = run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    old = str(params.get("lens") or "investor")
    return {"branched": False, "lenses": [OLD_LENS.get(old, old)]}


def _lens_arg(lens: str | None) -> str | None:
    """A lens the page names, checked: planner or investor."""
    if not lens:
        return None
    if lens not in graph.LENSES:
        raise HTTPException(422, f"no lens {lens!r}: {' or '.join(graph.LENSES)}")
    return lens


def _home(profile: Profile) -> Path:
    return Path(os.environ.get("GISELE_HOME", "~/.gisele")).expanduser()


# the steps the test profile leaves out unless a test asks for them: MicroGridsPy solves
# for a minute or two per lens, which every synthetic run of the suite would pay
TEST_SKIPS = ("block6_mgpy",)


CORS_METHODS = ["GET", "POST", "PATCH", "DELETE"]


def create_app(
    profile: Profile = "local",
    ctx: DataContext | None = None,
    home: Path | None = None,
    skip: tuple[str, ...] | None = None,
) -> FastAPI:
    """The API and web app. `skip` names steps this app does not run (a test's choice;
    the test profile skips TEST_SKIPS by default, the local one nothing)."""
    skipped = skip if skip is not None else (TEST_SKIPS if profile == "test" else ())
    state: dict[str, Any] = {}

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        # a redeploy stops this container: finish or fail its live runs first, then
        # stop the worker pools so the container exits at once
        if "orch" in state:
            failed = state["orch"].drain()
            if failed:
                print(f"shutdown: failed {len(failed)} unfinished run(s)", flush=True)
            state["orch"].close()

    app = FastAPI(title="GISEle-L", version=__version__, lifespan=lifespan)

    def _report_lookup(run_id: str) -> tuple[bool, list[str | None]]:
        """Whether a run is done, and what a kept report is stamped with beyond the deploy's
        commit: the digest of the run's stored outputs (each step's `output_sha256`, so outputs
        written again draw it again), the study's names and the release mode."""
        import hashlib

        from gisele.api import release
        from gisele.api.registry import site_name

        registry = app.state.services()[2]
        run = registry.get_run(run_id)
        if run is None or run.get("status") != "done":
            return False, []
        outputs = sorted(
            (str(b["block"]), str(b.get("output_sha256"))) for b in registry.get_blocks(run_id)
        )
        digest = hashlib.sha256(json.dumps(outputs).encode()).hexdigest()
        row = registry.get_site(str(run["site_id"]))
        return True, [digest, site_name(row) if row else None, run.get("name"), release.mode()]

    def _risks_lookup(run_id: str) -> tuple[bool, list[str | None]]:
        """A kept register's stamp: a report's, and the editions the register reads beyond the run
        (the hazard mirrors, WorldCover and the mini-grid list), so a mirror published or replaced
        builds it again, as the register's own key does."""
        from gisele.api import risks as rk
        from gisele.data import minigrids as dm

        done, stamp = _report_lookup(run_id)
        if not done:
            return False, []
        _, data_ctx, registry = app.state.services()
        run = registry.get_run(run_id) or {}
        row = registry.get_site(str(run.get("site_id")))
        if row is None:
            return False, []
        iso3 = _aoi_of(row).iso3
        mini = dm.minigrids_catalogue(data_ctx.public).current("minigrids", iso3)
        editions = [
            [mini.version, mini.checksum] if mini else None,
            rk.editions(data_ctx, str(iso3 or "")),
        ]
        return True, [*stamp, json.dumps(editions, sort_keys=True, default=str)]

    # a done run's reports, built once per deploy and kept in the run store.
    # Starlette puts the middleware added last outermost, so this one, added before GZip,
    # keeps the route's uncompressed answer
    app.add_middleware(
        KeptReports,
        lookup=_report_lookup,
        store=lambda: app.state.services()[0].runs,
        normalize=kept.report_query,
        # the last reports read or built, in this process: a preview is 6 to 8 MB of HTML
        memory_mb=64,
    )
    # the pages' own routes that compute from a done run when asked, kept the same way
    # (`ranks`, `model3d`, `assumptions`, `dre`, `fieldplan`)
    app.add_middleware(
        KeptReports,
        lookup=_report_lookup,
        store=lambda: app.state.services()[0].runs,
        pattern=ANSWERS,
        prefix=ANSWERS_PREFIX,
        memory_mb=16,
    )
    # the risk register, the same way, stamped with the editions it reads; a threshold
    # edited in place is answered as always and not kept (`risks_query`)
    app.add_middleware(
        KeptReports,
        lookup=_risks_lookup,
        store=lambda: app.state.services()[0].runs,
        pattern=RISKS,
        prefix=ANSWERS_PREFIX,
        normalize=kept.risks_query,
        memory_mb=4,
    )
    # the Bankability answer, its default only: a what-if is never kept
    app.add_middleware(
        KeptReports,
        lookup=_report_lookup,
        store=lambda: app.state.services()[0].runs,
        pattern=BANKABILITY,
        prefix=ANSWERS_PREFIX,
        normalize=kept.bankability_query,
        memory_mb=4,
    )
    # Demand's day and year (the breakdown in it), the default and the page's bundle
    app.add_middleware(
        KeptReports,
        lookup=_report_lookup,
        store=lambda: app.state.services()[0].runs,
        pattern=DEMAND_DAY,
        prefix=ANSWERS_PREFIX,
        normalize=kept.demand_day_query,
        memory_mb=4,  # a day answer is about 10 KB: hundreds held
    )

    def _run_done(run_id: str) -> bool:
        run = app.state.services()[2].get_run(run_id)
        return run is not None and run.get("status") == "done"

    # a finished run's reads: an ETag, 304 and a cache lifetime.
    # Starlette puts the middleware added last outermost, so this one, added before GZip,
    # hashes the uncompressed bytes, and after the kept answers, so an answer read from its
    # kept copy is tagged too
    app.add_middleware(FinishedRunCache, is_done=_run_done)
    app.add_middleware(GZipMiddleware, minimum_size=2048)

    @app.middleware("http")
    async def server_timing(request: Request, call_next: Any) -> Response:
        started = time.perf_counter()
        response: Response = await call_next(request)
        ms = (time.perf_counter() - started) * 1000
        response.headers["Server-Timing"] = f"app;dur={ms:.1f}"
        if request.url.path.startswith("/api/") and request.method == "POST":
            line = f"{request.method} {request.url.path} {response.status_code} {ms:.0f} ms"
            print(line, flush=True)
        return response

    origins = [o for o in os.environ.get("GISELE_CORS_ORIGINS", "").split(",") if o]
    if origins:  # a separately hosted web app  calling this API
        # every method a route answers: the site edits are changed with PATCH and removed
        # with DELETE, and a browser on another origin asks first; the household CSV's
        # provenance header is one it may read
        from gisele.api.household_exchange import METADATA_HEADER

        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=CORS_METHODS,
            expose_headers=[METADATA_HEADER],
        )
    home = home or _home(profile)
    lock = threading.Lock()

    def services() -> tuple[Orchestrator, DataContext, Registry]:
        """Built on first use, so importing the app (and the health check) is instant."""
        with lock:
            if "orch" not in state:
                registry = Registry.local(home / "registry.sqlite")
                runs = scope.Scoped(LocalStore(home))
                data_ctx = ctx or DataContext.from_env(cache=Cache.local(home))
                if profile == "local":
                    data_ctx.point_cache = data_ctx.point_cache or Cache.local(home)
                state["ctx"] = data_ctx
                state["registry"] = registry
                orch = Orchestrator(registry, runs, data_ctx, profile, skipped)
                state["orch"] = orch
            return state["orch"], state["ctx"], state["registry"]

    def warm() -> None:
        """Ahead of the first site: open the store connections, load the national
        layers of the extract countries and cache the footers of their extracts, so
        a site's reads go straight to the row groups it needs."""
        try:
            orch, data_ctx, _ = services()
            from gisele.api.pipeline import extract_countries
            from gisele.data import geoparquet
            from gisele.data.adapters import _key_of

            for store in (data_ctx.public, orch.runs):
                warm_store = getattr(store, "warm", None)
                if warm_store is not None:
                    warm_store()
            for iso3 in extract_countries(data_ctx):
                adapters.country_border(data_ctx, iso3)
                adapters.DIVISIONS.fetch_national(data_ctx, iso3)
                adapters.GRID_LINES.fetch_national(data_ctx, iso3)
                for entry in data_ctx.catalogue.entries:
                    if entry.iso3 == iso3 and entry.format == "geoparquet" and data_ctx.public:
                        geoparquet.footer(data_ctx.public, _key_of(data_ctx.public, entry.uri))
            # last, after what the first site card needs: the heavy imports the first
            # twin would otherwise pay (scikit-learn alone takes about 1.8 s)
            import rasterio  # noqa: F401
            import sklearn.cluster  # noqa: F401

            # and the PDF printer's own first print, about 7 s
            from gisele.api import report as rp

            rp.warm_printer()
        except Exception:  # warming is an optimisation only
            pass

    if profile != "test":
        threading.Thread(target=warm, daemon=True).start()

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        from gisele.api import release

        return {
            "status": "ok",
            "profile": profile,
            "version": __version__,
            "code_version": CODE_VERSION,
            "git_sha": git_sha(),
            # the release switch (`release.mode`): granular until the release
            "view": release.mode(),
        }

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        from gisele.api import release
        from gisele.core import keyed

        _, data_ctx, _ = services()
        from gisele.api.pipeline import extract_countries

        return {
            "profile": profile,
            "version": __version__,
            "basemap_style": BASEMAP_STYLE,
            "satellite": {
                "available": satellite.configured(),
                "reason": "MapTiler satellite, through this domain"
                if satellite.configured()
                else "not configured on this server",
                "tilejson": f"{satellite.ROUTE}/tile.json",
            },
            "countries_with_data": extract_countries(data_ctx),
            "minigrids": True,  # optional endpoint, absent on older servers
            "area_warn_km2": SITE_PARAMS["area_warn_km2"].value,
            "area_refuse_km2": SITE_PARAMS["area_refuse_km2"].value,
            "blocks": BLOCK_TITLES,
            "tiles": _tile_layers(data_ctx),
            # the keyed optional paths: present or not, never a value
            "keyed": keyed.status(os.environ),
            # the release switch (`release.mode`): "granular" until the release, the pages drawing
            # single homes; "release", the protections
            "view": release.mode(),
        }

    tile_sizes: dict[str, int] = {}
    basemap_cache = _BytesLRU(256 * 1024 * 1024)

    def _public_base(request: Request) -> str:
        """This app's origin as the browser sees it, behind a proxy or not."""
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        host = request.headers.get("x-forwarded-host") or request.headers.get("host")
        return f"{proto}://{host}" if host else str(request.base_url).rstrip("/")

    satellite_cache = _BytesLRU(128 * 1024 * 1024)

    # the satellite routes before the catch-all below
    @app.get(f"{satellite.ROUTE}/tile.json")
    def satellite_tilejson(request: Request) -> dict[str, Any]:
        if not satellite.configured():
            raise HTTPException(503, "satellite imagery is not configured on this server")
        orch, _, _ = services()
        return satellite.tilejson(_public_base(request), satellite_cache, orch.runs)

    @app.get(satellite.ROUTE + "/{z}/{x}/{y}.jpg")
    def satellite_tile(z: int, x: int, y: int) -> Response:
        if not satellite.configured():
            raise HTTPException(503, "satellite imagery is not configured on this server")
        if not satellite.valid(z, x, y):
            raise HTTPException(404, "no such tile")
        orch, _, _ = services()
        try:
            body, media = satellite.tile(z, x, y, satellite_cache, orch.runs)
        except satellite.Upstream as exc:
            code = 404 if exc.status == 404 else 502
            raise HTTPException(code, f"the satellite imagery host: {exc.why}") from None
        except satellite.NotConfigured:
            raise HTTPException(503, "satellite imagery is not configured on this server") from None
        return Response(
            content=body, media_type=media, headers={"Cache-Control": "public, max-age=86400"}
        )

    @app.get("/api/basemap/{path:path}")
    def basemap(path: str, request: Request) -> Response:
        """OpenFreeMap's style, TileJSON, vector tiles, glyphs and sprites through this
        domain. JSON answers have the upstream host rewritten to this route, so every
        request the map makes comes back here; bodies are kept in memory."""
        if not path or ".." in path or not _BASEMAP_PATH.fullmatch(path):
            raise HTTPException(404, "not a basemap path")
        hit = basemap_cache.get(path)
        if hit is None:
            import httpx

            host = BASEMAP_UPSTREAM.split("://", 1)[1]
            try:
                resp = httpx.get(f"{BASEMAP_UPSTREAM}/{path}", timeout=15.0, follow_redirects=True)
            except httpx.HTTPError as exc:
                raise HTTPException(
                    502, f"the basemap host {host} did not answer the API ({type(exc).__name__})"
                ) from None
            if resp.status_code == 404:
                raise HTTPException(404, f"{host} has no {path}")
            if resp.status_code != 200:
                raise HTTPException(502, f"the basemap host {host} answered {resp.status_code}")
            media = resp.headers.get("content-type", "application/octet-stream").split(";")[0]
            hit = (resp.content, media)
            basemap_cache.put(path, hit)
        body, media = hit
        if "json" in media:
            body = body.replace(
                BASEMAP_UPSTREAM.encode(), f"{_public_base(request)}/api/basemap".encode()
            )
        age = 3600 if "json" in media else 86400
        return Response(
            content=body, media_type=media, headers={"Cache-Control": f"public, max-age={age}"}
        )

    def _tile_layers(data_ctx: DataContext) -> list[dict[str, Any]]:
        from gisele.api.pipeline import extract_countries
        from gisele.data.mirror.tiles import tile_name

        out: list[dict[str, Any]] = []
        for iso3 in extract_countries(data_ctx):
            entry = data_ctx.entry("grid-lines-tiles", iso3)
            if entry is None:
                continue
            out.append(
                {
                    "id": f"grid-{iso3}",
                    "title": "Grid lines",
                    "iso3": iso3,
                    "url": f"/api/tiles/{tile_name(iso3, entry.version)}.pmtiles",
                    "layer": str(entry.extra.get("layer", "grid")),
                    "kind": "line",
                    "attribution": entry.attribution,
                }
            )
        from gisele.api import planned_words as pw
        from gisele.data import grid_planned as gp

        planned = gp.planned_catalogue(data_ctx.public)
        for iso3 in sorted({e.iso3 for e in planned.entries if e.iso3}):
            entry = planned.current("grid-planned-tiles", iso3)
            if entry is not None:
                data = planned.current("grid-planned", iso3)
                out.append(
                    {
                        "id": f"grid-planned-{iso3}",
                        # the plan's year on the layer
                        "title": pw.title_of(data),
                        "years": pw.years_of(data) if data is not None else [],
                        "iso3": iso3,
                        "url": f"/api/tiles/{gp.tile_name(iso3, entry.version)}.pmtiles",
                        "layer": "planned",
                        "kind": "planned",
                        # the sources that gave this country's lines (Kenya's: NRECA's
                        # plan), each with its year
                        "attribution": (
                            pw.credit_of(data) if data is not None else entry.attribution
                        ),
                    }
                )
        return out

    @app.get("/api/tiles/{name}.pmtiles")
    def tiles(name: str, request: Request) -> Response:
        """A PMTiles archive of the public bucket, by HTTP range (MapLibre's pmtiles://)."""
        _, data_ctx, _ = services()
        store = data_ctx.public
        if store is None or not _TILE_NAME.fullmatch(name):
            raise HTTPException(404, "no such tiles")
        key = layout.tile(name)
        size = tile_sizes.get(key)
        if size is None:
            try:
                size = store.size(key)
            except (NotFound, StoreError):
                raise HTTPException(404, "no such tiles") from None
            tile_sizes[key] = size
        headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "public, max-age=86400",
            "ETag": f'"{name}-{size}"',
        }
        media = "application/vnd.pmtiles"
        wanted = request.headers.get("range")
        if not wanted:
            return Response(store.get_bytes(key), media_type=media, headers=headers)
        m = _RANGE.fullmatch(wanted.strip())
        if m is None or m.group(1) == m.group(2) == "":
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        if m.group(1) == "":  # a suffix range, the last n bytes
            start, end = max(0, size - int(m.group(2))), size - 1
        else:
            start = int(m.group(1))
            end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        if start >= size or end < start:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        body = store.get_range(key, start, end - start + 1)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return Response(body, status_code=206, media_type=media, headers=headers)

    @app.get("/api/search")
    def search(q: str, country: str = "") -> dict[str, Any]:
        """Coordinates (decimal degrees, degrees minutes seconds, a pasted "lat, lon",
        a pair in the wrong order swapped with a note) answer at once, with no service;
        a place name or an address goes to Nominatim. Each hit carries its kind and the
        zoom the map flies to (a place 14, an address 16, coordinates 15)."""
        from gisele.api.pipeline import covered_country_at
        from gisele.core.geocode import parse_coordinates, prefer_country, with_zoom

        coords = parse_coordinates(q)
        if coords is not None:
            try:
                _, data_ctx, _ = services()
                coords = prefer_country(
                    coords, lambda lon, lat: covered_country_at(data_ctx, lon, lat)
                )
            except Exception:  # no borders to test against: the pair as typed
                pass
            return {"query": q, "results": [coords.hit()], "attribution": None}
        # the DRE Atlas by name or id, in the same box
        atlas: list[dict[str, Any]] = []
        try:
            from gisele.api import dre
            from gisele.api.pipeline import extract_countries

            _, data_ctx, _ = services()
            atlas = dre.search(data_ctx, q, extract_countries(data_ctx))
        except Exception:  # the Atlas is one way in; a place search never fails for it
            atlas = []
        if atlas and dre.is_atlas_query(q):
            return {"query": q, "results": atlas, "attribution": "DRE Atlas (VIDA), CC BY 4.0"}
        try:
            results = NOMINATIM.search(q, countrycodes=country)
        except Exception as exc:
            if atlas:
                return {"query": q, "results": atlas, "attribution": "DRE Atlas (VIDA), CC BY 4.0"}
            raise HTTPException(502, f"place search failed: {type(exc).__name__}") from None
        return {
            "query": q,
            "results": [with_zoom(r) for r in results] + atlas,
            "attribution": "© OpenStreetMap contributors, Nominatim"
            + ("; DRE Atlas (VIDA), CC BY 4.0" if atlas else ""),
        }

    def _site_store(card: Any, aoi: AOI) -> None:
        """The site store's columns, as every path that saves a site writes them
        (`pipeline.store_site`)."""
        from gisele.api.pipeline import store_site

        _, _, registry = services()
        store_site(registry, card, aoi)

    def _site_response(
        site: SiteResult,
        req: SiteRequest | None,
        params: RunParams | None,
        kind: SiteKind = "study",
        card_extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        orch, _, registry = services()
        if not site.ok or site.aoi is None or site.card is None:
            raise HTTPException(422, detail={"refused": site.refused})
        card = site.card
        # what the entry adds to the stored card beside block 0's own fields; a run reads the card
        # as block 0's `SiteCard`, which leaves any other field aside
        stored = {**card.model_dump(mode="json"), **(card_extra or {})}
        registry.upsert_site(
            card.site_id,
            card.aoi_hash,
            card.name,
            card.entry_mode.value,
            site.aoi.iso3,
            params.as_of_year if params else None,
            site.aoi.buffer_m,
            float(card.area_km2.value or 0),
            site.aoi.geometry,
            stored,
            batch_id=req.batch_id if req is not None else None,
            kind=req.kind if req is not None else kind,
        )
        _site_store(card, site.aoi)
        body: dict[str, Any] = {
            "site": stored,
            "geometry": site.aoi.geometry,
            "warnings": site.warnings,
        }
        if req is None or req.auto_run:
            if site.aoi.iso3 is None:
                body["run"] = None
                body["warnings"] = [
                    *site.warnings,
                    "no data for this country yet: the run did not start",
                ]
            else:
                batch_id = req.batch_id if req is not None else None
                run_params = params or RunParams()
                run_id, cached = orch.start_run(card.site_id, site.aoi, card, run_params, batch_id)
                if not cached and not batch_id and not run_params.batch:
                    # the background pass beside the run
                    context_launch(run_id)
                body["run"] = {"run_id": run_id, "cached": cached}
        return body

    def _make(geom: Any, inp: SiteInput) -> SiteResult:
        _, data_ctx, _ = services()
        from gisele.api.pipeline import make_site

        return make_site(data_ctx, geom, inp)

    def _named_or_refused(name: str | None, kind: str, batch_id: str | None) -> None:
        """A study needs a name: an empty one is refused, from any client. A
        batch's sites and the runners' (smoke, probe, test) are not studies on Home, so they may
        come without one."""
        if kind == "study" and not batch_id and not (name or "").strip():
            raise HTTPException(
                422,
                detail={
                    "name_required": True,
                    "message": "A study needs a name: send one, or ask "
                    "/api/name-suggestion for one to offer.",
                },
            )

    @app.post("/api/sites")
    def create_site(req: SiteRequest) -> dict[str, Any]:
        combined = None
        picks = list(dict.fromkeys(req.dre_ids or []))
        if req.dre_ids is not None and (
            req.dre_id or req.geometry is not None or req.point is not None
        ):
            raise HTTPException(422, "send the Atlas selection as the site's outline")
        if len(picks) == 1:
            # one distinct pick is the single-settlement entry, its id kept in the label for the
            # panel and the ranks
            req = _from_atlas(req.model_copy(update={"dre_id": picks[0], "dre_ids": None}))
        elif picks:
            combined = _atlas_selection(picks, req.dre_radius_km)
            req = req.model_copy(
                update={
                    "mode": EntryMode.DRE_ATLAS,
                    "geometry": combined["geometry"],
                    "name": req.name or combined["name"],
                    "source_label": combined["source_label"],
                }
            )
        elif req.dre_id:
            req = _from_atlas(req)
        _named_or_refused(req.name, req.kind, req.batch_id)
        inp = SiteInput(
            mode=req.mode,
            name=req.name,
            as_of_year=req.as_of_year,
            buffer_m=req.buffer_m,
            source_label=req.source_label,
        )
        if req.geometry is not None:
            try:
                geom = shapely.geometry.shape(req.geometry)
            except Exception:
                raise HTTPException(400, "geometry is not valid GeoJSON") from None
        elif req.point is not None and req.mode == EntryMode.POINT_CLUSTER:
            geom = _cluster_around(req.point, req.radius_m)
        elif req.point is not None:
            geom = point_radius(
                req.point[0], req.point[1], req.radius_m or float(SITE_PARAMS["radius_m"].value)
            )
        else:
            raise HTTPException(400, "send a geometry or a point")
        params = RunParams(as_of_year=req.as_of_year)
        if req.batch_id:
            params = batch_mode(params, req.mgpy)
        if req.assumptions:
            # a batch's edits for each of its sites' runs
            params = params.model_copy(update={"assumptions": dict(req.assumptions)})
        # the picks kept on the site card: ids, names, editions, distances, the licence, for the
        # panel and any page that names them
        selection = (
            None if combined is None else {k: v for k, v in combined.items() if k != "geometry"}
        )
        response = _site_response(
            _make(geom, inp),
            req,
            params,
            card_extra=None if selection is None else {"atlas_selection": selection},
        )
        if combined is not None:
            response["atlas_selection"] = selection
        return response

    def _from_atlas(req: SiteRequest) -> SiteRequest:
        """A site from a DRE Atlas settlement: its outline unless the user
        sent an edited one, and the entry recorded with the id and the release."""
        from gisele.api import dre
        from gisele.api.pipeline import extract_countries

        _, data_ctx, _ = services()
        for iso3 in extract_countries(data_ctx):
            s = dre.settlement(data_ctx, iso3, str(req.dre_id))
            if s is None:
                continue
            rel = dre.release(data_ctx, iso3)
            edited = req.geometry is not None
            name = str(s["row"].get("village_name") or req.dre_id)
            return req.model_copy(
                update={
                    "mode": EntryMode.DRE_ATLAS,
                    "geometry": req.geometry or shapely.geometry.mapping(s["geometry"]),
                    "name": req.name or name,
                    "source_label": dre.single_label(rel, str(req.dre_id), name, edited),
                }
            )
        raise HTTPException(404, f"no DRE Atlas settlement {req.dre_id}")

    def _attribution(dataset: str) -> str:
        from gisele.data.sources import SOURCES

        src = SOURCES[dataset]
        return f"{src.attribution} ({src.licence})"

    @app.get("/api/name-suggestion")
    def name_suggestion(bbox: str) -> dict[str, Any]:
        """A name to offer for a site not yet made: the largest DRE Atlas
        settlement the box touches, by its buildings, else the district (Overture's division) at the
        box's centre, else none. Read-only."""
        from gisele.api import dre
        from gisele.api.pipeline import extract_countries
        from gisele.core.block0.site import _admin

        try:
            w, s_, e, n = (float(x) for x in bbox.split(","))
        except ValueError:
            raise HTTPException(400, "bbox is west,south,east,north") from None
        if not (w < e and s_ < n) or (e - w) * (n - s_) > 1.0:
            raise HTTPException(422, "bbox must be a box of at most one square degree")
        _, data_ctx, _ = services()
        view = shapely.box(w, s_, e, n)
        lon, lat = (w + e) / 2, (s_ + n) / 2
        for iso3 in extract_countries(data_ctx):
            border = adapters.country_border(data_ctx, iso3)
            if border is None or not border.intersects(view):
                continue
            # the atlas's settlements touching the box, the largest first (`dre.in_view`)
            for f in dre.in_view(data_ctx, iso3, (w, s_, e, n))["features"]:
                props = f.get("properties") or {}
                village = str(props.get("village_name") or "").strip()
                if village:
                    return {
                        "name": village,
                        "kind": "settlement",
                        "source": _attribution("dre-atlas-settlements"),
                        "dre_id": props.get("geohash"),
                    }
            div = adapters.DIVISIONS.fetch_national(data_ctx, iso3)
            district, _ = _admin(div.payload if div.available else None, lon, lat, "county")
            if district:
                return {
                    "name": district,
                    "kind": "district",
                    "source": _attribution("overture-division-areas"),
                    "dre_id": None,
                }
        return {"name": None, "kind": None, "source": None, "dre_id": None}

    def _atlas_selection(ids: list[str], radius_km: float) -> dict[str, Any]:
        from gisele.api import dre
        from gisele.api.pipeline import extract_countries

        _, data_ctx, _ = services()
        try:
            return dre.combined_outline(data_ctx, extract_countries(data_ctx), ids, radius_km)
        except KeyError as exc:
            raise HTTPException(404, f"no DRE Atlas settlement {exc.args[0]}") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/dre/study-area")
    def atlas_study_area(selection: AtlasSelection) -> dict[str, Any]:
        """Preview the exact outline the site creation path would make from these picks, with block
        0's refusal and warnings as creating it would give them: the building count's refusal
        answers 422 here as it does there."""
        from gisele.api.pipeline import site_guards

        preview = _atlas_selection(selection.dre_ids, selection.radius_km)
        _, data_ctx, _ = services()
        inp = SiteInput(mode=EntryMode.DRE_ATLAS, source_label=preview["source_label"])
        site = site_guards(data_ctx, shapely.geometry.shape(preview["geometry"]), inp)
        if not site.ok or site.card is None:
            raise HTTPException(422, detail={"refused": site.refused})
        return {**preview, "buildings": site.card.buildings.value, "warnings": site.warnings}

    @app.get("/api/dre/settlements")
    def dre_settlements(bbox: str) -> Response:
        """The DRE Atlas settlements in view, outlines with the hover card's
        fields, the largest first, at most 1,500."""
        from gisele.api import dre
        from gisele.api.pipeline import extract_countries
        from gisele.core.canonical import canonical_json

        try:
            w, s, e, n = (float(x) for x in bbox.split(","))
        except ValueError:
            raise HTTPException(400, "bbox is west,south,east,north") from None
        if (e - w) * (n - s) > 1.0:
            return _json_bytes(
                canonical_json({"type": "FeatureCollection", "features": [], "too_large": True})
            )
        _, data_ctx, _ = services()
        view = shapely.box(w, s, e, n)
        for iso3 in extract_countries(data_ctx):
            border = adapters.country_border(data_ctx, iso3)
            if border is not None and border.intersects(view):
                return _json_bytes(canonical_json(dre.in_view(data_ctx, iso3, (w, s, e, n))))
        return _json_bytes(canonical_json({"type": "FeatureCollection", "features": []}))

    @app.get("/api/runs/{run_id}/dre")
    def run_dre(run_id: str) -> Response:
        """The "Built on the DRE Atlas" panel: the settlements the site
        overlaps with their inside shares, every Atlas attribute tagged proxy with the
        release, the figures side by side, and the Atlas rule on this run's buildings."""
        from gisele.api import dre
        from gisele.core.canonical import canonical_json

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(row)

        def read(name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, name, "output.json"))
            except NotFound:
                return None
            except (StoreError, ValueError) as e:
                kept.note_hole(f"{name}: {type(e).__name__}")
                return None
            return out

        try:
            parquet: bytes | None = orch.read(run_id, "block2", "buildings.parquet")
        except NotFound:
            parquet = None
        except StoreError:
            kept.note_hole("block2's buildings: StoreError")
            parquet = None
        body = dre.panel(
            data_ctx, str(aoi.iso3 or ""), aoi.shape(), row["site_card"], read, parquet
        )
        return _json_bytes(canonical_json(body))

    @app.get("/api/runs/{run_id}/served-areas")
    def run_served_areas(run_id: str) -> dict[str, Any]:
        """Served today read per lit area: lit buildings within the
        gap of one another form one area, and each area takes one reading from its
        buildings' served evidence, so neighbours agree on the map. Read from block 2's
        stored buildings; no count moves and no building id leaves."""
        import numpy as np
        import pyarrow.parquet as pq

        from gisele.core import lit_areas as la

        orch, _data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(site)
        gap = la.PARAMS["lit_area_gap_m"].as_value().model_dump(mode="json")
        try:
            raw = orch.read(run_id, "block2", "buildings.parquet")
        except (NotFound, StoreError):
            return {
                "status": "unavailable",
                "note": "the run has no stored buildings yet",
                "parameters": {"lit_area_gap_m": gap},
            }
        t = pq.read_table(io.BytesIO(raw), columns=["lon", "lat", "lit", "served_by"])
        areas = la.lit_areas(
            t.column("lon").to_numpy(zero_copy_only=False),
            t.column("lat").to_numpy(zero_copy_only=False),
            t.column("lit").to_numpy(zero_copy_only=False),
            np.asarray(t.column("served_by").to_pylist(), dtype=object),
            aoi.crs,
        )
        return {
            "status": "computed",
            "areas": la.feature_collection(areas),
            "summary": {
                "areas": len(areas),
                "lit_buildings": sum(a["lit_buildings"] for a in areas),
                "with_evidence": sum(a["with_evidence"] for a in areas),
                "readings": {
                    r: sum(a["reading"] == r for a in areas) for r in ("evidence", "partly", "none")
                },
            },
            "parameters": {"lit_area_gap_m": gap},
            "code_version": la.CODE_VERSION,
        }

    # ------------------------------------------- the ranks (LAYERS)
    @app.get("/api/runs/{run_id}/ranks")
    def run_ranks(run_id: str) -> dict[str, Any]:
        """Where the site's figures sit in its district, province and country:
        the site placed as the DRE Atlas settlement it holds, among the country's Atlas
        settlements, from the reference table built once per country.
        A lookup: nothing is computed when no table is
        built, and the page says so."""
        from gisele.data import ranks as dr
        from gisele.data import ranks_cells as rc

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(site)
        iso3 = str(aoi.iso3 or "")
        # the second part: the cell figures, placed among populated cells where the
        # country's cell table is built (`ranks_cells`), with or without a settlement
        cells_ref = rc.load(orch.runs, iso3) if iso3 else None
        ref = dr.load(orch.runs, iso3) if iso3 else None
        if cells_ref is None or ref is None:
            # a country's tables are built by a script, after runs and between deploys: an answer
            # without one is sent and never kept, so it is kept only once the table is read
            kept.note_hole("a country reference table is not built or not read")
        cells = (
            rc.site_ranks(data_ctx, cells_ref[0], cells_ref[1], aoi.shape(), iso3)
            if cells_ref is not None
            else {
                "status": "unavailable",
                "note": f"no cell set is built for {iso3 or 'this country'} yet",
            }
        )
        out = {**_settlement_ranks(site, ref), "cells": cells}
        # the ranks' stored source line in the wealth index's credit
        return cast(dict[str, Any], rwi_credit.credited_json(out))

    def _settlement_ranks(site: dict[str, Any], ref: Any = False) -> dict[str, Any]:
        """The site's settlement placed in its district, province and country, the first part of
        `/ranks`: the report's comparisons read it too. `ref`, the country's reference table as
        `/ranks` read it, else read here. A lookup: nothing is computed when no table is built, and
        the answer says so."""
        from gisele.api import dre as api_dre
        from gisele.data import ranks as dr

        orch, data_ctx, _ = services()
        aoi = _aoi_of(site)
        iso3 = str(aoi.iso3 or "")
        if ref is False:
            # the report's read: a country with no table built is a settled answer, and a kept
            # report may hold it (the next deploy restamps it); only a store that did not answer
            # keeps the report from being kept
            ref, failed = dr.reference(orch.runs, iso3) if iso3 else (None, False)
            if failed:
                kept.note_hole("a country reference table could not be read")
        if ref is None:
            return {
                "status": "unavailable",
                "note": f"no reference set is built for {iso3 or 'this country'} yet",
            }
        table, version = ref
        label = str((site.get("site_card") or {}).get("source_label") or "")
        held = dr.held_settlement(data_ctx, iso3, aoi.shape(), api_dre.atlas_id_of(label))
        if held is None:
            return {
                "status": "no_settlement",
                "note": "the site holds no DRE Atlas settlement (none has half its outline "
                "inside), so it has no settlement rank",
                "holds": 0,
                "reference_version": version,
            }
        body = dr.site_ranks(table, version, held, api_dre.release(data_ctx, iso3))
        return {"status": "computed", "settlement": held, **body}

    # -------------------------------------------
    @app.get("/api/ranks/{iso3}/rwi-map", response_model=None)
    def ranks_rwi_map(iso3: str, request: Request) -> Response:
        """The country's DRE Atlas settlements as points with their relative wealth index, for
        Wealth's national map: the ranks' national table, read as it is, each point its settlement's
        geohash decoded (`rwi_map`). The same in both views. Kept by the browser with a validator
        keyed on the table's version."""
        from gisele.api import rwi_map
        from gisele.data import ranks as dr

        code = iso3.upper()
        if len(code) != 3 or not code.isalpha():
            raise HTTPException(404, "no such country")
        orch, _, _ = services()
        ref = dr.load(orch.runs, code)
        if ref is None:
            return JSONResponse(rwi_map.unavailable(code), headers={"Cache-Control": "no-store"})
        table, version = ref
        tag = rwi_map.etag(code, version)
        headers = {
            "Cache-Control": "public, max-age=3600, stale-while-revalidate=86400",
            "ETag": tag,
        }
        if tag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        return Response(
            content=rwi_map.body(table, version, code),
            media_type="application/json",
            headers=headers,
        )

    # ------------------------------------------- Find sites
    def _find_table(iso3: str, unit: str | None = None) -> tuple[Any, str]:
        """The country's table for a unit, and the unit read: without one, the communities at 500 m
        where built, else the atlas's outlines (`find_sites_communities`). Only the table answered
        is read, so a cold ask reads one table, not two; the settlement table is read for a
        community unit only to say which of the two is missing."""
        from gisele.data import find_sites as fsd
        from gisele.data import find_sites_communities as fsc

        orch, _, _ = services()
        iso3 = iso3.upper()
        if unit is None:
            loaded = fsd.load(orch.runs, iso3, fsc.table_unit(fsc.DEFAULT_UNIT))
            if loaded is not None:
                return loaded, fsc.DEFAULT_UNIT
            unit = fsc.OUTLINES
        loaded = fsd.load(orch.runs, iso3, fsc.table_unit(unit))
        if loaded is not None:
            return loaded, unit
        if unit == fsc.OUTLINES or fsd.load(orch.runs, iso3) is None:
            raise HTTPException(
                404, f"no Find sites table is built for {iso3} yet (screening only)"
            )
        raise HTTPException(404, f"no {unit} table is built for {iso3} yet (screening only)")

    @app.get("/api/find-sites/config")
    def find_sites_config() -> dict[str, Any]:
        """What the Find sites tab draws its filters from (`gisele.core.screen.describe`),
        and the countries with a built table, each with its version, sources and coverage.
        Screening only: nothing here starts a study."""
        from gisele.api import find_sites as fsa
        from gisele.core import screen as cs
        from gisele.data import find_sites as fsd
        from gisele.data import find_sites_communities as fsc

        orch, data_ctx, _ = services()
        countries = []
        for iso3 in fsd.built_countries(orch.runs):
            loaded = fsd.load(orch.runs, iso3)
            if loaded is not None:
                units = fsa.units_built(orch.runs, iso3)
                countries.append(
                    {
                        "iso3": iso3,
                        "version": loaded.version,
                        "rows": loaded.table.num_rows,
                        "sources": fsa.served_sources(loaded, data_ctx.public, iso3),
                        "coverage": fsd.coverage(loaded.table),
                        # what a row can be, the default first, each with its row count
                        "units": [
                            {
                                "key": u,
                                "words": fsa.unit_words(u),
                                "merge_m": fsc.distance_of(u),
                                "rows": (
                                    t.table.num_rows
                                    if (t := fsd.load(orch.runs, iso3, fsc.table_unit(u)))
                                    else None
                                ),
                            }
                            for u in units
                        ],
                    }
                )
        # the screen's wealth note, terms and preset notes in the wealth index's credit, as the
        # answer serves them
        out = {**cs.describe(), "countries": countries}
        return cast(dict[str, Any], rwi_credit.credited_json(out))

    @app.get("/api/find-sites/regions")
    def find_sites_regions(
        iso3: str = Query("MOZ", pattern=ISO3_PATTERN), unit: FindSitesUnit | None = None
    ) -> dict[str, Any]:
        """The provinces and districts of a country's table, with how many rows (settlements, or
        communities) each holds. Where geoBoundaries' admin 1 is mirrored, only the country's own
        provinces are listed; a province named for a neighbour is left out, its rows kept in the
        country-wide view."""
        from gisele.api import find_sites as fsa

        loaded, read_as = _find_table(iso3, unit)
        _, data_ctx, _ = services()
        own = fsa.own_provinces(data_ctx.public, iso3.upper())
        listed, left_out = fsa.province_lists(loaded, own[0] if own else None)
        return {
            "iso3": iso3.upper(),
            "unit": read_as,
            "version": loaded.version,
            "provinces": listed,
            "left_out": [{"name": r["name"], "count": r["count"]} for r in left_out],
            "provinces_from": f"geoBoundaries gbOpen admin 1, {own[1]}" if own else None,
        }

    @app.post("/api/find-sites")
    def find_sites(query: FindSitesQuery) -> dict[str, Any]:
        """The region's settlements that pass the screens, best first, each with its values,
        sources and the reasons it passed; the counts each screen removed. Read-only."""
        from gisele.api import find_sites as fsa

        loaded, unit = _find_table(query.iso3, query.unit)
        _, data_ctx, _ = services()
        try:
            out, _r, _s, _m = fsa.find(
                loaded,
                query.iso3.upper(),
                {**query.model_dump(), "unit": unit},
                fsa.served_sources(loaded, data_ctx.public, query.iso3.upper()),
            )
        except fsa.BadRequest as exc:
            raise HTTPException(422, str(exc)) from None
        # the screen's stored wealth note and terms in the index's credit
        return cast(dict[str, Any], rwi_credit.credited_json(out))

    @app.post("/api/find-sites.csv")
    def find_sites_csv(query: FindSitesQuery) -> Response:
        """Every passing row of the region as CSV, its first lines naming the table's version,
        sources and the wealth index's non-commercial licence."""
        from gisele.api import find_sites as fsa

        loaded, unit = _find_table(query.iso3, query.unit)
        _, data_ctx, _ = services()
        try:
            text = fsa.to_csv(
                loaded,
                query.iso3.upper(),
                {**query.model_dump(), "unit": unit},
                fsa.served_sources(loaded, data_ctx.public, query.iso3.upper()),
            )
        except fsa.BadRequest as exc:
            raise HTTPException(422, str(exc)) from None
        where = query.admin2 or query.admin1 or "country"
        rows_as = "" if unit == "outlines" else f"-{unit}"
        name = f"find-sites-{query.iso3.lower()}-{where}{rows_as}"
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in name)
        return Response(
            text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'},
        )

    @app.get("/api/find-sites/{dre_id}/estimate")
    def find_sites_estimate(
        dre_id: str,
        iso3: str = Query("MOZ", pattern=ISO3_PATTERN),
        unit: FindSitesUnit | None = None,
    ) -> dict[str, Any]:
        """A study's time and compute cost for this settlement or community (the area of its
        members' outlines together), before it starts: the median of recent finished studies on
        sites of similar area, priced at the run worker's resources (the study's own compute cost).
        An estimate; nothing starts."""
        from gisele.api import find_sites as fsa

        loaded, read_as = _find_table(iso3, unit)
        row = fsa.row_of(loaded, dre_id)
        if row is None:
            # what was searched, by its unit: a community's id is its largest outline's, so another
            # member's id finds no row
            raise HTTPException(404, f"no row {dre_id} in the {iso3.upper()} {read_as} table")
        area = fsa.area_of(loaded, row)
        _, _, registry = services()
        samples, any_size = registry.similar_study_times(area)
        return {"dre_id": dre_id, **fsa.estimate(area, samples, any_size)}

    def _cluster_around(point: tuple[float, float], radius_m: float | None) -> Any:
        _, data_ctx, _ = services()
        lon, lat = point
        pad = 0.03
        from gisele.api.pipeline import resolve_country

        iso3, _, _ = resolve_country(data_ctx, lon, lat)
        b = adapters.BUILDINGS.read(
            data_ctx, (lon - pad, lat - pad, lon + pad, lat + pad), iso3
        ).payload
        if len(b) == 0:
            raise HTTPException(422, detail={"refused": "no buildings within 3 km of the point"})
        c = shapely.centroid(b.geometry)
        try:
            poly, _info = cluster_polygon(
                lon,
                lat,
                shapely.get_x(c),
                shapely.get_y(c),
                cap_km2=float(SITE_PARAMS["area_warn_km2"].value),
            )
        except ValueError as exc:
            raise HTTPException(422, detail={"refused": str(exc)}) from None
        return poly

    @app.post("/api/sites/upload")
    async def upload_site(
        file: UploadFile = File(...),
        crs: str | None = Form(None),
        name: str | None = Form(None),
        as_of_year: int | None = Form(None),
        kind: SiteKind = Form("study"),
    ) -> dict[str, Any]:
        # a study's upload names it too; a runner's may still take the file's name
        _named_or_refused(name, kind, None)
        data = await file.read()
        try:
            geom = parse_upload(file.filename or "upload", data, crs=crs)
        except CrsRequired as exc:
            raise HTTPException(422, detail={"crs_required": True, "message": str(exc)}) from None
        except UploadError as exc:
            raise HTTPException(422, detail={"refused": str(exc)}) from None
        inp = SiteInput(
            mode=EntryMode.UPLOAD,
            name=name or Path(file.filename or "site").stem,
            as_of_year=as_of_year,
            source_label=file.filename,
        )
        return _site_response(_make(geom, inp), None, RunParams(as_of_year=as_of_year), kind)

    @app.get("/api/sites/{site_id}")
    def get_site(site_id: str) -> dict[str, Any]:
        _, _, registry = services()
        row = registry.get_site(site_id)
        if row is None:
            raise HTTPException(404, "no such site")
        return {"site": named_card(row), "geometry": row["geom"]}

    @app.get("/api/sites/{site_id}/parameter-provenance")
    def site_parameter_provenance(site_id: str) -> dict[str, Any]:
        """Evidence for default-tagged values in the saved site card."""
        from gisele.api.parameter_provenance import fields

        _, _, registry = services()
        site = registry.get_site(site_id)
        if site is None:
            raise HTTPException(404, "no such site")
        return {"fields": fields("block0", named_card(site), str(site.get("iso3") or ""))}

    @app.patch("/api/sites/{site_id}")
    def rename_site(site_id: str, body: SiteRename) -> dict[str, Any]:
        """A site's name: display only. The registry's name changes and nothing else, so the site's
        id and outline hash, every block's key, every stored output and the code-versions lock stay
        as they were. Home, the header and the report's cover read it, the report when it is drawn
        (it is not stored)."""
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "a site's name can't be empty")
        if len(name) > SITE_NAME_MAX:
            raise HTTPException(422, f"a site's name is at most {SITE_NAME_MAX} characters")
        _, _, registry = services()
        if not registry.rename_site(site_id, name):
            raise HTTPException(404, "no such site")
        return get_site(site_id)

    @app.post("/api/sites/{site_id}/quotes")
    def load_quotes(site_id: str, body: QuotesRequest) -> dict[str, Any]:
        """A local quotes file (line id, value, unit, currency, supplier) as catalogue edits tagged
        measured, for this site's country. The page adds the edits to the run's assumptions; lines
        it refused come back with the file's line number."""
        from gisele.core.costs import parse_catalogue, parse_quotes

        _, data_ctx, registry = services()
        row = registry.get_site(site_id)
        if row is None:
            raise HTTPException(404, "no such site")
        iso3 = (row["site_card"].get("country") or {}).get("value")
        country, _ = adapters.COUNTRY_TABLE.row(None, str(iso3 or ""))
        country = country or {}
        text, _ = adapters.COST_CATALOGUE.text(data_ctx)
        fx = country.get("fx_per_usd")
        edits, errors = parse_quotes(
            body.text,
            parse_catalogue(text),
            currency=country.get("currency") or None,
            fx_per_usd=float(fx) if fx else None,
        )
        return {"assumptions": edits, "errors": errors, "lines": len(edits)}

    def _aoi_of(row: dict[str, Any]) -> AOI:
        return aoi_of(row)

    def _start_run(req: RunRequest, *, changes_from: str | None = None) -> dict[str, Any]:
        orch, _, registry = services()
        row = registry.get_site(req.site_id)
        if row is None:
            raise HTTPException(404, "no such site")
        from gisele.core.block0.site import SiteCard

        card = SiteCard(**row["site_card"])
        aoi = _aoi_of(row)
        params = req.params
        if params.fresh and req.batch_id:
            raise HTTPException(422, "fresh is a full recompute of one study, never of a batch")
        params = normalize_offer(params)
        if req.batch_id:
            params = batch_mode(params, req.mgpy)
        start_options = {} if changes_from is None else {"changes_from": changes_from}
        run_id, cached = orch.start_run(
            req.site_id, aoi, card, params, req.batch_id, **start_options
        )
        if not cached and not req.batch_id and not params.batch:
            # the Context page's land cover, Seen and said and history, beside the run; a batch run
            # has no page to read them
            context_launch(run_id)
        return {"run_id": run_id, "cached": cached}

    def _snapshot(req: RunRequest) -> RunRequest:
        from gisele.core.edits import check_who
        from gisele.core.features import Feature

        who = (req.who or "").strip()
        if not who:
            # no author, no edits: the site's store is not read at all
            if not req.params.features:
                return req
            return req.model_copy(update={"params": req.params.model_copy(update={"features": ()})})
        _, problems = check_who(who)
        if problems:
            raise HTTPException(422, [{"loc": ["body", "who"], "msg": p.message} for p in problems])
        _, _, shash = _edit_site(req.site_id)
        live = _ugc().list_features(shash, who)
        params = req.params.model_dump(mode="json")
        params.update(features=[Feature.model_validate(f) for f in live])
        return req.model_copy(update={"params": RunParams.model_validate(params)})

    @app.post("/api/runs")
    def start_run(req: RunRequest) -> dict[str, Any]:
        """Snapshot only this caller's live edits; client-supplied snapshots are ignored."""
        return _start_run(_snapshot(req))

    @app.post("/api/runs/{run_id}/changes")
    def run_changes(run_id: str, body: RunChanges) -> dict[str, Any]:
        """List the effective changes against this run and, with start=true, apply them once."""
        base, run = _run_params(run_id)
        try:
            proposed = with_changes(base, body.params)
        except ValidationError as exc:
            raise HTTPException(
                422, exc.errors(include_url=False, include_context=False, include_input=False)
            ) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        req = RunRequest(site_id=str(run["site_id"]), params=proposed, who=body.who)
        if (body.who or "").strip():
            req = _snapshot(req)
        keys = changed_keys(normalize_offer(base), req.params)
        result: dict[str, Any] = {"changed_keys": keys}
        if body.start:
            if keys:
                result.update(_start_run(req, changes_from=run_id))
            else:
                result.update(run_id=run_id, cached=True)
        return result

    @app.post("/api/runs/{run_id}/edits/rerun")
    def edits_rerun(run_id: str, body: EditsRerun) -> dict[str, Any]:
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        from gisele.core.edits import check_who

        who, problems = check_who(body.who)
        if problems:
            raise HTTPException(422, [{"loc": ["body", "who"], "msg": p.message} for p in problems])
        # an edits rerun is the caller's own study, not the field return it may start from:
        # `field_of` would label it one; nor a full recompute (`fresh`)
        params = derived_params(RunParams.model_validate(run["params"])).model_copy(
            update={"field_of": None}
        )
        return start_run(RunRequest(site_id=str(run["site_id"]), params=params, who=who))

    @app.post("/api/runs/{run_id}/move")
    def apply_move(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """The move block 7's plot search recommends, applied by the user from pages 5 and 8: a new
        run with the plot pinned, as a drag of the power house would start; 409 when the run has no
        move to make. The recommendation is the one under the lens the page shows."""
        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        params = orch.move_params(run_id, _lens_arg(lens))
        if params is None:
            raise HTTPException(409, "no move to apply: block 7 recommends no other plot here")
        return _start_run(RunRequest(site_id=str(run["site_id"]), params=params))

    @app.get("/api/studies")
    def list_studies(limit: int = 500, internal: bool = False) -> dict[str, Any]:
        """Saved studies: a site and its runs, with country, province, district, entry mode, area,
        run count and the latest run, to group and sort. Studies only; `internal` adds the smoke,
        probe and test runs.
        """
        _, _, registry = services()
        return {"studies": registry.list_studies(limit, internal)}

    @app.get("/api/runs")
    def list_runs(
        limit: int = 50, internal: bool = False, status: str | None = None
    ) -> dict[str, Any]:
        """The newest runs: of studies unless `internal`, of `status` when given; filtered first,
        then capped at `limit`."""
        _, _, registry = services()
        return {"runs": registry.list_runs(limit, internal, status)}

    # a running detailed sizing's estimate, read once per step of a run: the page polls the
    # run every two seconds while the sizing runs for minutes, and the notice's "about N
    # minutes left" counts down from one figure, not one that moves as other runs finish
    estimates: dict[tuple[str, str], int | None] = {}

    def _expected_ms(registry: Registry, run_id: str, step: str) -> int | None:
        from statistics import median

        from gisele.api.db import DatabaseError

        key = (run_id, step)
        if key in estimates:
            return estimates[key]
        try:
            times = registry.similar_sizing_times(run_id, step)
        except DatabaseError:
            return None  # asked again on the next poll
        if len(estimates) >= 1024:
            estimates.clear()
        estimates[key] = round(median(times)) if times else None
        return estimates[key]

    @app.get("/api/runs/{run_id}")
    def run_status(run_id: str) -> dict[str, Any]:
        from gisele.api.price_sources import price_sources

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        blocks = registry.get_blocks(run_id)
        # a dead run is failed rather than polled for ever; a finished one read as running gets back
        # the status it finished with
        if orch.settle_or_fail(run, blocks):
            run = registry.get_run(run_id) or run
            blocks = registry.get_blocks(run_id)
        browser_blocks = [_browser_row(b, SERVER_ONLY_BLOCK) for b in blocks]
        if (run.get("params") or {}).get("supply_engine", "preview") == "preview":
            for row in browser_blocks:
                step = str(row["block"])
                if row["status"] == "running" and graph.split_branch(step)[0] == "block6_mgpy":
                    row["expected_ms"] = _expected_ms(registry, run_id, step)
        return {
            "run": _browser_run(run),
            "blocks": browser_blocks,
            "price_sources": price_sources(str(run.get("iso3") or ""), run.get("params") or {}),
            **_run_views(orch, run, blocks),
            **_user_layer(run),
        }

    def _run_views(
        orch: Orchestrator, run: dict[str, Any], blocks: list[dict[str, Any]]
    ) -> dict[str, Any]:
        views = run_lenses(run, blocks)
        # once MicroGridsPy is done each lens reads its step's output and its detailed file,
        # cold on a study's first poll: the lenses read side by side, so the run's answer,
        # which every page waits for, costs two reads from the bucket rather than four
        chosen = {
            lens: orch.io_pool.submit(
                _select_supply, orch, run, blocks, lens if views["branched"] else None
            )
            for lens in views["lenses"]
        }
        views["supply"] = {lens: f.result() for lens, f in chosen.items()}
        return views

    def _select_supply(
        orch: Orchestrator, run: dict[str, Any], blocks: list[dict[str, Any]], lens: str | None
    ) -> supply_view.SupplySelection:
        def read(step: str, filename: str) -> bytes | None:
            try:
                return orch.read(run["run_id"], step, filename)
            except (NotFound, StoreError):
                return None

        return supply_view.select(
            read,
            {row["block"]: row["status"] for row in blocks},
            lens,
            (run.get("params") or {}).get("supply_engine"),
            run["status"],
        )

    def _user_layer(run: dict[str, Any]) -> dict[str, Any]:
        params = run.get("params") or {}
        used = params.get("features") or []
        if not used:
            return {}
        ids = {str(f["id"]) for f in used}
        missing = sorted(ids - _ugc().live_ids(_site_hash_of(run), ids))
        return {
            "user_layer": {
                "status": "user layer deleted" if missing else "available",
                "missing_ids": missing,
            }
        }

    def _read_block(run_id: str, block: str, lens: str | None, *rest: str) -> bytes:
        """A file a step wrote. A step that varies on the lens is stored once per lens,
        `<step>@<lens>`: its plain name reads the lens asked for, the planner's by default, and a
        run saved before the branches has it under its plain name. A branch's own name reads that
        branch."""
        orch, _, _ = services()
        for name in _block_names(block, lens):
            try:
                return orch.read(run_id, name, *rest)
            except NotFound:
                continue
            except StoreError:
                kept.note_hole(f"{name}: the store did not answer")
                continue
        raise HTTPException(404, "not ready or not found")

    def _block_names(block: str, lens: str | None) -> list[str]:
        """The stored names a step's files are read under, in order: a step that varies on
        the lens under the lens's branch first, then its plain name."""
        if graph.BRANCH_SEP not in block and graph.varies_on_lens(block):
            return [graph.branch_name(block, _lens_arg(lens) or graph.DEFAULT_LENS), block]
        return [block]

    def _json_bytes(body: bytes, media: str = "application/json") -> Response:
        return Response(
            content=body, media_type=media, headers={"Cache-Control": "private, max-age=3600"}
        )

    def _supply_week(run: dict[str, Any], stored_step: str, body: bytes) -> dict[str, Any]:
        from gisele.api import supply_week

        orch, _, _ = services()
        result = None

        def read(step: str, filename: str) -> bytes | None:
            try:
                return orch.read(run["run_id"], step, filename)
            except (NotFound, StoreError):
                return None

        # Older outputs can lack the inputs for the split. Serve the original figures
        # and an unavailable split even when one of those optional reads fails.
        with contextlib.suppress(ValueError, KeyError, TypeError, OSError):
            output = json.loads(body)
            week = output.get("first_week") if isinstance(output, dict) else None
            if isinstance(week, dict) and week.get("load"):
                params = RunParams.model_validate(run["params"])
                result = supply_week.first_week(output, stored_step, params, read)
        return {"first_week_by_class": result}

    @app.get("/api/runs/{run_id}/blocks/{block}")
    def block_output(run_id: str, block: str, lens: str | None = None) -> Response:
        """A step's stored output, its bytes unchanged after two members written in first:
        `output_format_version`, the format version the output prints, and `step_version`, the
        version of the step that computed it, both from the step's index beside it (memory-cached
        like the output). A run computed before the index named them serves both null, with
        `versions_note` saying so."""
        from gisele.api import step_versions as sv

        orch, _, _ = services()
        for name in _block_names(block, lens):
            # the index is read beside the output, not after it, so the first view of a
            # block still costs one round trip to the bucket
            beside = orch.io_pool.submit(orch.read, run_id, name, "index.json")
            try:
                body = orch.read(run_id, name, "output.json")
            except (NotFound, StoreError):
                continue
            try:
                index = json.loads(beside.result())
            except (NotFound, StoreError, ValueError):
                index = None
            members = sv.served(index if isinstance(index, dict) else None)
            # a stored note's older wording of the wealth index's terms in its credit
            return _json_bytes(sv.inject(rwi_credit.credited_bytes(body), members))
        raise HTTPException(404, "not ready or not found")

    @app.get("/api/runs/{run_id}/supply/selected")
    def supply_selected(run_id: str, lens: str | None = None) -> Response:
        """Supply's figures as the page shows them: the detailed sizing once it is ready for the
        lens, else the full sizing, else the quick one. Its own address, so `blocks/block6` stays
        the stored step. The answer is the selected file's bytes after members written in first: the
        two versions, as the block route serves them, and `supply`, which names the engine (preview
        or detailed), the stored file read, the state, and the step whose tables and download go
        with these figures, with their engine. Never cached: the same address answers the detailed
        figures once they land."""
        from gisele.api import step_versions as sv

        orch, _, registry = services()
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run", headers=NO_STORE)
        blocks = registry.get_blocks(run_id)
        branched = run_lenses(run, blocks)["branched"]
        chosen = _select_supply(orch, run, blocks, on if branched else None)
        source = chosen["source"]
        if source is None:
            raise HTTPException(404, "not ready or not found", headers=NO_STORE)
        detailed = graph.split_branch(source)[0] == "block6_mgpy"
        name = supply_view.DETAIL_FILE if detailed else "output.json"
        beside = orch.io_pool.submit(orch.read, run_id, source, "index.json")
        try:
            body = orch.read(run_id, source, name)
        except (NotFound, StoreError):
            raise HTTPException(404, "not ready or not found", headers=NO_STORE) from None
        try:
            raw = json.loads(beside.result())
        except (NotFound, StoreError, ValueError):
            raw = None
        index = raw if isinstance(raw, dict) else None
        if detailed and index is not None:
            # the step's version is MicroGridsPy's; the format is the file's own
            index = {**index, sv.FORMAT: sv.format_of(json.loads(body))}
        members = {
            **sv.served(index),
            "supply": supply_view.served(chosen, name, branched, on),
            **_supply_week(run, source, body),
        }
        return Response(
            content=sv.inject(body, members), media_type="application/json", headers=NO_STORE
        )

    @app.get("/api/runs/{run_id}/download/{block}")
    def step_download(run_id: str, block: str, lens: str | None = None) -> Response:
        """A step's output as it may be downloaded: its lists of buildings as 100 m cell totals, no
        id that joins to the building twin, no coordinate but the site's own
        (`downloads.step_download`), with the step's two versions first as the block route serves
        them. Where block 2's buildings table cannot be read, no building id can be recognised, so
        no download is served.

        That is the release view. Until the release the server serves the granular view
        (`release.mode`): the stored output as the block route serves it, one row per building,
        marked `download_view: "granular"`, with the demand step's 100 m squares beside its
        buildings for the heat map (`downloads.granular`)."""
        from gisele.api import downloads as dl
        from gisele.api import release
        from gisele.api import step_versions as sv

        orch, _, _ = services()
        granular = not release.protected()
        where: dict[str, tuple[float, float]] = {}
        # the release view needs the buildings to make any download safe; the granular view
        # reads them only for the demand step's squares
        if not granular or block.split("@")[0] == "block3":
            try:
                parquet = orch.read(run_id, "block2", "buildings.parquet")
            except (NotFound, StoreError):
                parquet = None
            where = dl.homes(parquet)
            if not granular and not where:
                raise HTTPException(
                    404, "the run's buildings table is not stored, so no download can be made safe"
                )
        for name in _block_names(block, lens):
            try:
                body = orch.read(run_id, name, "output.json")
            except (NotFound, StoreError):
                continue
            try:
                index = json.loads(orch.read(run_id, name, "index.json"))
            except (NotFound, StoreError, ValueError):
                index = None
            members = sv.served(index if isinstance(index, dict) else None)
            stored = json.loads(body)
            if granular:
                out = (
                    {
                        **members,
                        "download_view": release.GRANULAR,
                        **dl.granular(name, stored, where),
                    }
                    if isinstance(stored, dict)
                    else stored
                )
            else:
                out = dl.step_download(name, stored, where)
                if isinstance(out, dict):
                    out = {**members, **out}
            # the wealth index's credit: a stored note's older wording replaced, and the credit with
            # its two links where the run's households read the index
            out = rwi_credit.credited_json(out)
            if isinstance(out, dict) and _reads_index(run_id):
                out = {"rwi_credit": rwi_credit.FILE_LINE, **out}
            return Response(
                content=json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(),
                media_type="application/json",
                headers={
                    "Cache-Control": "private, max-age=3600",
                    "Content-Disposition": f'attachment; filename="{run_id}-{name}.json"',
                },
            )
        raise HTTPException(404, "not ready or not found")

    def _demand_run(run_id: str) -> tuple[RunParams, Callable[[str, str], bytes | None]]:
        """A run's parameters and a reader of its demand files, under one prefix for every
        demand view (`/demand/...`): the income pass's steps where the run turned income
        feedback on, since the Demand page's figures are the second pass's; a file the run
        doesn't hold reads as None, and a store failure is a 503."""
        from gisele.core.block3.income import enabled

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        raw = run.get("params") or {}
        params = RunParams.model_validate(json.loads(raw) if isinstance(raw, str) else raw)
        income = enabled(params.assumptions)

        def read(block: str, filename: str) -> bytes | None:
            try:
                return orch.read(run_id, f"{block}_income" if income else block, filename)
            except NotFound:
                return None
            except StoreError:
                raise HTTPException(
                    503, "the run's stored demand is unavailable just now"
                ) from None

        return params, read

    def _demand_stored(read: Callable[[str, str], bytes | None]) -> Any:
        """The stored basis for computing hours on request, or a `not_stored` answer."""
        from gisele.api import demand_breakdown as db

        basis = read("block3", db.END_USE_FILE)
        summary = read("block4", db.SUMMARY_FILE)
        if basis is None or summary is None:
            return db.not_stored("This run was made before demand was split by end use.")
        got = json.loads(summary)
        if got.get("status") != "available":
            return got
        profile = read("block3", "profile_8760.parquet")
        load = read("block4", "load_8760.parquet")
        if profile is None or load is None:
            return db.not_stored("This run's hourly loads are not stored.")
        try:
            return db.Stored(
                profile,
                load,
                json.loads(basis),
                read("block3", db.SHAPES_FILE),
                got["entrepreneurs_day_kw"],
            )
        except ValueError as exc:
            return db.not_stored(str(exc))

    @app.get("/api/runs/{run_id}/demand/day")
    def run_demand_day(run_id: str, bundle: str | None = None) -> dict[str, Any]:
        """Demand's day and year with productive use in it: block 3's day
        by customer class for years 1 and 5, plus block 4's productive load as its own class,
        each with its kWh a day and one ceiling for both years (`demand_day`). Read-only,
        computed on request from the stored outputs. The breakdown adds, where the run stored its
        basis, productive use's two parts and the end uses of the same days."""
        from gisele.api import demand_breakdown as db
        from gisele.api import demand_day
        from gisele.api.runner import run_bundle

        params, read = _demand_run(run_id)
        bundle = bundle or run_bundle(params)
        block3 = read("block3", "output.json")
        if block3 is None:
            raise HTTPException(404, "not ready or not found")
        load = read("block4", "load_8760.parquet")
        result = (json.loads(block3).get("bundles") or {}).get(bundle)
        if not isinstance(result, dict):
            raise HTTPException(422, "no such demand bundle")
        stored = _demand_stored(read)
        if isinstance(stored, dict):
            parts: dict[str, Any] = stored
        else:
            try:
                parts = {"status": "available", **db.day_parts(stored, bundle, demand_day.YEARS)}
            except ValueError as exc:
                parts = db.not_stored(str(exc))
        return demand_day.day(result, load, bundle, parts)

    @app.get("/api/runs/{run_id}/demand/years")
    def run_demand_years(run_id: str, bundle: str | None = None) -> dict[str, Any]:
        """A bundle's kWh in each project year and across them, by class, productive
        use's parts and end use, as the run stored them."""
        from gisele.api import demand_breakdown as db
        from gisele.api.runner import run_bundle

        params, read = _demand_run(run_id)
        bundle = bundle or run_bundle(params)
        data = read("block4", db.SUMMARY_FILE)
        if data is None:
            return db.not_stored("This run was made before demand was split by end use.")
        got: dict[str, Any] = json.loads(data)
        if got.get("status") != "available":
            return got
        bundles = got.pop("bundles")
        got.pop("entrepreneurs_day_kw", None)
        if bundle not in bundles:
            raise HTTPException(422, "no such demand bundle")
        return {**got, "bundle": bundle, **bundles[bundle]}

    @app.get("/api/runs/{run_id}/demand/hours")
    def run_demand_hours(
        run_id: str, year: int, bundle: str | None = None, view: str = "classes"
    ) -> dict[str, Any]:
        """The 8,760 hours of one project year (kW), by class and productive use's
        parts (`view=classes`) or by end use (`view=end_uses`), computed on request from the
        stored loads; each hour's parts add up to its total exactly."""
        from gisele.api import demand_breakdown as db
        from gisele.api.runner import run_bundle

        if view not in ("classes", "end_uses"):
            raise HTTPException(422, "view is classes or end_uses")
        params, read = _demand_run(run_id)
        bundle = bundle or run_bundle(params)
        stored = _demand_stored(read)
        if isinstance(stored, dict):
            return stored
        if bundle not in stored.bundles():
            raise HTTPException(422, "no such demand bundle")
        try:
            h = stored.hours(bundle, year)
        except LookupError as exc:
            raise HTTPException(422, str(exc)) from None
        except ValueError as exc:
            return db.not_stored(str(exc))

        def kw(series: Mapping[str, Any]) -> dict[str, list[float]]:
            return {k: v.tolist() for k, v in series.items()}

        out: dict[str, Any] = {
            "status": "available",
            "version": db.VERSION,
            "bundle": bundle,
            "year": year,
            "unit": "kW",
            "time_basis": "run profile hour, 0 to 8759; 365 days, one-hour intervals",
            "total_kw": h["total"].tolist(),
        }
        if view == "classes":
            out["by_class_kw"] = kw(h["classes"])
            out["productive_use_parts_kw"] = kw(h["parts"])
        else:
            out["by_end_use_kw"] = kw(h["end_uses"])
            keys = ("label", "method", "note", "tag", "source", "allocated")
            out["end_use_estimate"] = {k: stored.basis[k] for k in keys}
        return out

    @app.get("/api/runs/{run_id}/demand/surface")
    def run_demand_surface(run_id: str, year: int = 1, bundle: str | None = None) -> dict[str, Any]:
        """The heat map of one project year, each 100 m square's kWh by class. From the
        release a square with fewer than 3 homes shows no figures; until then every square shows its
        own (`release.mode`)."""
        from gisele.api import demand_breakdown as db
        from gisele.api import release
        from gisele.api.runner import run_bundle

        params, read = _demand_run(run_id)
        bundle = bundle or run_bundle(params)
        data, summary = read("block4", db.SURFACE_FILE), read("block4", db.SUMMARY_FILE)
        if data is None or summary is None:
            return db.not_stored("This run was made before demand was mapped by class.")
        got: dict[str, Any] = json.loads(summary)
        if got.get("status") != "available":
            return got
        basis = json.loads(data)
        if bundle not in got["bundles"]:
            raise HTTPException(422, "no such demand bundle")
        try:
            out = db.surface(basis, got, bundle, year, protect=release.protected())
        except LookupError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"status": "available", **out}

    def _facility_records(read: Callable[[str, str], bytes | None]) -> list[dict[str, Any]] | None:
        """The facility records (`facility_loads`), as this view serves them: from the release
        with no building id, each facility named by its place in the list (`facility-1`, ...), so no
        record joins back to a building of the twin."""
        from gisele.api import release

        block3 = read("block3", "output.json")
        records = json.loads(block3).get("facility_loads") if block3 is not None else None
        if not records:
            return None
        if not release.protected():
            return list(records)
        return [
            {**{k: v for k, v in r.items() if k != "building_id"}, "id": f"facility-{n}"}
            for n, r in enumerate(records, start=1)
        ]

    @app.get("/api/runs/{run_id}/demand/facilities")
    def run_demand_facilities(run_id: str) -> dict[str, Any]:
        """Each public facility's record and average day (kW), as block 3 stored them; one
        facility's 8,760 hours come on request (`/demand/facilities/{id}/hours`)."""
        from gisele.api import demand_breakdown as db
        from gisele.api.demand_classes import facility_shape_source

        _, read = _demand_run(run_id)
        records = _facility_records(read)
        if records is None:
            return db.not_stored(db.FACILITIES_NOT_STORED)
        return {
            "status": "available",
            "version": db.VERSION,
            "unit": "kW",
            # where each facility's hourly shape comes from, in words
            "facilities": [{**r, "shape_source": facility_shape_source(r)} for r in records],
            "basis": "Each facility's average day over the year; its daily energy and its "
            "timing each name their own source.",
        }

    def _facility_days(
        run_id: str, params: RunParams, block3: dict[str, Any] | None
    ) -> dict[str, tuple[list[float], str]] | None:
        """Each listed and pinned public facility's day, rebuilt from what the run stored as
        block 3 builds its kind's day (`demand_classes.facility_days`): block 2's buildings,
        block 3's rule for health shapes by class, and the hourly shapes block 3 recorded it
        read (`load_shapes`). Those are its placeholder shapes, or the RAMP release this
        server reads, at the zone, cooling regime and shift block 3 recorded, from the
        project's own mirror and held in memory for the process. A run that read another
        release, or keeps no record of its shapes, gets None, as does any part that can't be
        read (logged), so the answer says the day is not held."""
        import pyarrow.parquet as pq

        from gisele.api import demand_classes as dc
        from gisele.core.block3 import model as m3
        from gisele.core.params import resolve, values
        from gisele.data import archetypes as ar

        bundles: dict[str, Any] = (block3 or {}).get("bundles") or {}
        bundle: dict[str, Any] = bundles.get("central") or next(iter(bundles.values()), {})
        if not (bundle.get("listed_facilities") or bundle.get("pinned_facilities")):
            return None
        load_shapes: dict[str, Any] = (block3 or {}).get("load_shapes") or {}
        library = dc.shapes_library(load_shapes, f"{ar.RAMP.id}@{ar.RAMP.version}")
        log = logging.getLogger("gisele.api")
        if library is None:
            log.info("demand classes: the run's shapes are not this server's RAMP release")
            return None
        orch, data_ctx, registry = services()
        try:
            series: Any = None
            if library == "ramp":
                run = registry.get_run(run_id) or {}
                site = registry.get_site(str(run.get("site_id"))) or {}
                geom: Any = site.get("geom")
                shape = shapely.geometry.shape(json.loads(geom) if isinstance(geom, str) else geom)
                art = ar.RAMP.fetch(
                    data_ctx,
                    float(shape.centroid.y),
                    float(shape.centroid.x),
                    site.get("iso3"),
                    str(load_shapes.get("cooling_regime")),
                )
                series = art.payload if art.available else None
                if not dc.same_series(load_shapes, series):
                    log.info("demand classes: the RAMP series differ from the run's")
                    return None
            p3 = values(resolve(m3.PARAMS, params.for_block("block3"), "block3"))
            table = pq.read_table(io.BytesIO(orch.read(run_id, "block2", "buildings.parquet")))
            cols = {
                c: table.column(c).to_pylist()
                for c in ("id", "size_class", "facility_class")
                if c in table.column_names
            }
            return dc.facility_days(bundle, cols, series, bool(p3["health_shape_by_class"]))
        except Exception as exc:  # a part not readable leaves each facility's day not held
            log.warning("demand classes: facility days unreadable (%s)", type(exc).__name__)
            return None

    @app.get("/api/runs/{run_id}/demand/classes")
    def run_demand_classes(run_id: str, year: int = 5) -> dict[str, Any]:
        """Each customer class's appliances in one answer: households by service level (each
        appliance's count, watts, hours a day and months, and the level's average day), productive
        users by activity (the v0 type table's appliances or the v2 catalogue's parameters, each
        with its hours and hourly shape) and public facilities (kWh a day with basis and source, and
        where the hourly shape comes from). Read on each call from the run's stored files and the
        tables, written nowhere. Every field the run doesn't hold says so in words."""
        from gisele.api import demand_classes as dc
        from gisele.api import productive_cases as pc
        from gisele.api import productive_v2 as pv2
        from gisele.core.block4 import productive as b4
        from gisele.core.params import resolve, values
        from gisele.data import adapters

        params, read = _demand_run(run_id)
        _, data_ctx, _ = services()

        def doc(step: str, name: str) -> dict[str, Any] | None:
            raw = read(step, name)
            return json.loads(raw) if raw is not None else None

        cases = pc.stored(read("block4", pc.CASES_FILE))
        held = sorted(int(y) for y in ((cases or {}).get("kwh_by_activity") or {}))
        if held and year not in held:
            raise HTTPException(422, f"the run holds years {held[0]} to {held[-1]}")
        p4 = values(resolve(b4.PARAMS, params.assumptions, "block4"))
        machinery = {str(t) for t in p4["machinery_types"]}
        small = {
            str(t): float(w) for t, w in dict(p4["small_type_shares"]).items() if t not in machinery
        }
        try:
            cat, _, _ = pv2.tables(data_ctx)
            v0_text, v0_label = pv2._table_text(data_ctx, adapters.PRODUCTIVE_TYPES)
        except Exception as exc:  # a table that can't be read leaves its fields not held
            logging.getLogger("gisele.api").warning(
                "demand classes: tables unreadable (%s)", type(exc).__name__
            )
            cat, v0_text, v0_label = None, None, None
        block3 = doc("block3", "output.json")
        records = _facility_records(read)
        computed = None if records else _facility_days(run_id, params, block3)
        out = dc.document(
            doc("block3", "demand_end_uses.json"),
            block3,
            doc("block4", "output.json"),
            cases,
            cat,
            v0_text,
            year=year,
            small_shares=small,
            facility_records=records,
            computed_days=computed,
        )
        out["tables"] = {
            "catalogue": f"productive use v2 catalogue {cat.version}" if cat else "not read",
            "types": v0_label or "not read",
            "note": "the tables this server reads now; the versions the run read are in its ledger",
        }
        return out

    @app.get("/api/runs/{run_id}/demand/facilities/{facility_id}/hours")
    def run_demand_facility_hours(run_id: str, facility_id: str) -> dict[str, Any]:
        """One public facility's 8,760 hours (kW): its daily energy x 365 on its timing
        profile's unrounded shape, the arithmetic of the public load it is part of, the same
        in every project year."""
        from gisele.api import demand_breakdown as db

        _, read = _demand_run(run_id)
        records = _facility_records(read)
        if records is None:
            return db.not_stored(db.FACILITIES_NOT_STORED)
        record = next((r for r in records if r["id"] == facility_id), None)
        if record is None:
            raise HTTPException(404, "no such facility in this run")
        shapes = read("block3", db.FACILITY_SHAPES_FILE)
        if shapes is None:
            return db.not_stored("This run was made before each facility's year was kept.")
        try:
            hours = db.facility_hours(record, shapes)
        except LookupError as exc:
            return db.not_stored(str(exc))
        return {
            "status": "available",
            "version": db.VERSION,
            "id": facility_id,
            "unit": "kW",
            "time_basis": "run profile hour, 0 to 8759; 365 days, one-hour intervals",
            "hourly_kw": hours.tolist(),
            "annual_kwh": float(hours.sum()),
        }

    @app.get("/api/runs/{run_id}/households/by-type")
    def run_households_by_type(
        run_id: str, bundle: str | None = None, year: int = 1
    ) -> dict[str, Any]:
        """Block 3's households summed by type (Households by type): each type's count,
        connected households, kWh a year and RAMP appliance basket, with no household id. Read-only,
        computed on request from the stored record (`household_types`)."""
        from gisele.api import household_types, households, release

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        if bundle is None:
            bundles = (run.get("params") or {}).get("bundles") or ["central"]
            bundle = "central" if "central" in bundles else str(bundles[0])
        try:
            data = _read_block(run_id, "block3", None, households.FILE)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            return {
                "status": "unavailable",
                "version": household_types.VERSION,
                "basis": "This run stored no households to sum by type. "
                "Existing runs are not recomputed.",
            }
        try:
            output = _read_block(run_id, "block3", None, "output.json")
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            output = None
        try:
            # the few-households rule from the release; until then every type's figures
            out = household_types.summary(
                data,
                bundle,
                year,
                household_types.load_shapes_of(output),
                protect=release.protected(),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        from gisele.core.block3.income import enabled

        if enabled((run.get("params") or {}).get("assumptions") or {}):
            out["basis"] = f"{out['basis']} {households.FIRST_PASS}"
        return out

    @app.get("/api/runs/{run_id}/households")
    def run_households(
        run_id: str,
        bundle: str | None = None,
        draw: int | None = None,
        year: int = 1,
        sort: str = "id",
        descending: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        from gisele.api import households

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        if bundle is None:
            bundles = (run.get("params") or {}).get("bundles") or ["central"]
            bundle = "central" if "central" in bundles else str(bundles[0])
        if offset < 0 or not 1 <= limit <= 200:
            raise HTTPException(422, "offset must be non-negative and limit between 1 and 200")
        try:
            data = _read_block(run_id, "block3", None, households.FILE)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            return {
                "status": "unavailable",
                "basis": "This run has no stored household record. "
                "Existing runs are not recomputed.",
            }
        try:
            out = households.page(data, bundle, draw, year, sort, descending, offset, limit)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        from gisele.core.block3.income import enabled

        if enabled((run.get("params") or {}).get("assumptions") or {}):
            out["basis"] = f"{out['basis']} {households.FIRST_PASS}"
        return out

    @app.get("/api/runs/{run_id}/community/facilities")
    def community_facilities(run_id: str) -> dict[str, Any]:
        """Public facilities and nearest mapped points outside the study outline."""
        from gisele.api.community_facilities import answer

        block = json.loads(_read_block(run_id, "block2", None, "output.json"))
        try:
            layer = json.loads(_read_block(run_id, "block2", None, "layers", "facilities.json"))
        except (HTTPException, ValueError):
            return answer(block, None, None, {})
        _, _, registry = services()
        run = registry.get_run(run_id)
        site = registry.get_site(str(run["site_id"])) if run is not None else None
        editions = {row["dataset_id"]: row["version"] for row in registry.get_datasets(run_id)}
        return answer(block, layer, _aoi_of(site) if site is not None else None, editions)

    # ------------------------------------------------------- Household exchange
    def _household_exchange(
        run_id: str,
        bundle: str | None,
        draw: int | None,
        year: int,
        building_id: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        from gisele.api import household_exchange as exchange
        from gisele.api import households, release

        if release.protected():
            raise HTTPException(403, "Household files are not available in this view")
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        params = run.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        try:
            data = _read_block(run_id, "block3", None, households.FILE)
            twin = _read_block(run_id, "block2", None, "buildings.parquet")
            output = _read_block(run_id, "block3", None, "output.json")
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            raise HTTPException(
                409, "the stored household or building record is unavailable"
            ) from None
        try:
            view = exchange.record(
                run_id, params, data, twin, output, bundle, draw, year, building_id=building_id
            )
        except KeyError:
            raise HTTPException(404, "no such building in this run") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return view, {**run, "params": params}

    def _reads_index(run_id: str) -> bool:
        """Whether the run's households read the wealth index (block 3's stored source), the rule
        the pages show its credit by."""
        orch, _, _ = services()
        try:
            block3 = json.loads(orch.read(run_id, "block3", "output.json"))
        except (NotFound, StoreError, ValueError):
            return False
        return rwi_credit.reads_index(block3 if isinstance(block3, dict) else None)

    def _credit_line(run_id: str) -> str:
        """A study's CSV's first line: the wealth index's credit where its households read the
        index, else nothing."""
        return rwi_credit.comment_line() if _reads_index(run_id) else ""

    @app.get("/api/runs/{run_id}/households.csv")
    def household_csv(
        run_id: str, bundle: str | None = None, draw: int | None = None, year: int = 1
    ) -> Response:
        from gisele.api import household_exchange as exchange

        view, _ = _household_exchange(run_id, bundle, draw, year)
        return Response(
            _credit_line(run_id) + exchange.export(view),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="households.csv"',
                "Cache-Control": "no-store",
                exchange.METADATA_HEADER: json.dumps(view["metadata"], ensure_ascii=True),
            },
        )

    @app.post("/api/runs/{run_id}/households/upload")
    def household_csv_upload(
        run_id: str,
        file: UploadFile = File(...),
        bundle: str | None = None,
        draw: int | None = None,
        year: int = 1,
    ) -> dict[str, Any]:
        from gisele.api import household_exchange as exchange

        if not exchange.UPLOAD_OPEN:
            # off in every view before the release: nothing is read, no run starts
            raise HTTPException(403, exchange.UPLOAD_OFF)
        view, run = _household_exchange(run_id, bundle, draw, year)
        data = file.file.read(exchange.MAX_BYTES + 1)
        if len(data) > exchange.MAX_BYTES:
            raise HTTPException(413, "household CSV exceeds 32 MiB")
        try:
            params, changed = exchange.validate(data.decode("utf-8-sig"), view, run["params"])
        except (UnicodeError, ValueError) as exc:
            message = "household CSV must be UTF-8" if isinstance(exc, UnicodeError) else str(exc)
            raise HTTPException(422, message) from None
        if not changed:
            return {"run_id": run_id, "cached": True, "changed": 0, "source_run": run_id}
        rerun = derived_params(RunParams(**params)).model_copy(update={"field_of": None})
        started = _start_run(RunRequest(site_id=str(run["site_id"]), params=rerun))
        return {**started, "changed": changed, "source_run": run_id}

    @app.get("/api/runs/{run_id}/buildings/{building_id}")
    def building_detail(
        run_id: str,
        building_id: str,
        bundle: str | None = None,
        draw: int | None = None,
        year: int = 1,
    ) -> dict[str, Any]:
        from gisele.api import household_exchange as exchange

        view, _ = _household_exchange(run_id, bundle, draw, year, building_id)
        try:
            return exchange.detail(view, building_id)
        except KeyError:
            raise HTTPException(404, "no such building in this run") from None

    @app.get("/api/compare")
    def compare_runs(a: str, b: str) -> dict[str, Any]:
        """Two runs side by side: every block's headlines for both lenses with the difference, the
        assumption differences first, and whether they read the same data snapshot."""
        from gisele.api.compare import compare

        orch, _, registry = services()
        run_a, run_b = registry.get_run(a), registry.get_run(b)
        if run_a is None or run_b is None:
            raise HTTPException(404, "run not found")

        def read(rid: str, step: str) -> dict[str, Any] | None:
            try:
                return dict(json.loads(orch.read(rid, step, "output.json")))
            except (NotFound, StoreError, ValueError):
                return None

        return compare(run_a, run_b, read, registry.get_datasets)

    @app.get("/api/runs/{run_id}/network/motors")
    def network_motors(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """Motor checks with locators and exclusion reasons where the run recorded them."""
        from gisele.api import network_fields, release
        from gisele.core.block3.income import enabled

        on = _lens_arg(lens) or graph.DEFAULT_LENS
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        assumptions = (run.get("params") or {}).get("assumptions") or {}
        load_step = "block4_income" if enabled(assumptions) else "block4"
        network = json.loads(_read_block(run_id, "block7", on, "output.json"))
        try:
            loads = json.loads(_read_block(run_id, load_step, None, "output.json"))
        except HTTPException:
            loads = {}
        return {"lens": on, **network_fields.motors(network, loads, load_step, release.protected())}

    @app.get("/api/runs/{run_id}/network/voltage-profile", response_model=None)
    def network_voltage_profile(
        run_id: str,
        case: str = "p90_horizon",
        feeder: int | None = None,
        lens: str | None = None,
        step: str = "block7",
        fmt: str = Query("csv", alias="format"),
    ) -> Any:
        """The voltage profile along a feeder of one stored load case, read from block 7's
        design.npz (written only with block7.store_node_voltages on). Cases: p50, p90_horizon,
        p50_plain; on an MV+LV design also mv_p50, mv_p90, mv_p50_plain. `feeder` counts from 1
        (none: every feeder). CSV by default, `format=json` for rows."""
        import csv
        import io

        from gisele.core.block7.bom import profile_rows

        if step not in ("block7", "block7_chosen") or not re.fullmatch(r"[a-z0-9_]+", case):
            raise HTTPException(404, "no such profile")
        data = _read_block(run_id, step, lens, "design.npz")
        try:
            rows = profile_rows(data, case, feeder)
        except KeyError:
            raise HTTPException(
                404,
                f"no node voltages stored for case {case}: the run was made with "
                "block7.store_node_voltages off, or the case does not exist",
            ) from None
        if not rows:
            raise HTTPException(404, f"no feeder {feeder} in case {case}")
        if fmt == "json":
            return {"case": case, "feeder": feeder, "rows": rows}
        sink = io.StringIO()
        w = csv.DictWriter(sink, fieldnames=list(rows[0]), lineterminator=chr(10))
        w.writeheader()
        w.writerows(rows)
        name = f"voltage_profile_{run_id}_{case}" + ("" if feeder is None else f"_feeder{feeder}")
        return Response(
            content=sink.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
        )

    @app.get("/api/runs/{run_id}/network/alternatives")
    def network_alternatives(
        run_id: str, lens: str | None = None, option: str | None = None
    ) -> dict[str, Any]:
        """The evaluated alternatives, with saved route geometry for a requested option."""
        from pickle import UnpicklingError

        from gisele.api import network_fields

        on = _lens_arg(lens) or graph.DEFAULT_LENS
        table = json.loads(_read_block(run_id, "block7_search", on, "candidates.json"))
        options = network_fields.route_options(table)
        result: dict[str, Any] = {
            "lens": on,
            "options": options,
            "fields": {
                "feeders": {"source": "block7_search/candidates.json:lv.row.k", "unit": "count"},
                "system": {"source": "block7_search/candidates.json:mv.row.system", "unit": "type"},
                "transformers_asked": {
                    "source": "block7_search/candidates.json:mv.row.transformers_asked",
                    "unit": "count",
                },
                "passes_p50": {
                    "source": "block7_search/candidates.json:lv.row.feasible",
                    "unit": "boolean",
                },
                "passes_p90": {
                    "source": "block7_search/candidates.json:lv.row.feasible_p90",
                    "unit": "boolean",
                },
                "passes_evaluation": {
                    "source": "block7_search/candidates.json:mv.row.feasible",
                    "unit": "boolean",
                },
                "geometry": {
                    "source": ["block7_search/designs.pkl", "block7_route/route.npz"],
                    "unit": "WGS84 degrees",
                },
            },
        }
        if option is None:
            return result
        selected = next((r for r in options if r["id"] == option), None)
        if selected is None:
            raise HTTPException(404, "no such evaluated option")
        try:
            geometry = network_fields.route_geometry(
                selected,
                _read_block(run_id, "block7_search", on, "designs.pkl"),
                _read_block(run_id, "block7_route", None, "route.npz"),
                json.loads(_read_block(run_id, "block7_route", None, "output.json"))["crs"],
            )
        except (HTTPException, UnpicklingError, EOFError, KeyError, IndexError, ValueError):
            geometry = None
        return {**result, "selected": selected, "geometry": geometry}

    @app.get("/api/runs/{run_id}/blocks/{block}/index")
    def block_index(run_id: str, block: str, lens: str | None = None) -> Response:
        """The map layers and files a block wrote, so the web app knows what to draw."""
        return _json_bytes(_read_block(run_id, block, lens, "index.json"))

    @app.get("/api/runs/{run_id}/blocks/{block}/timings")
    def block_timings(run_id: str, block: str, lens: str | None = None) -> Response:
        """The wall-clock timings a step wrote beside its output (never in it, so the
        output stays the same on every profile)."""
        return _json_bytes(_read_block(run_id, block, lens, "timings.json"))

    @app.get("/api/runs/{run_id}/blocks/{block}/file/{name}")
    def block_file(run_id: str, block: str, name: str, lens: str | None = None) -> Response:
        """A JSON file a step wrote beside its output: MicroGridsPy's step writes blocks
        6, 8 and 9 at the verdict's point on its sizing, which the pages render once it is
        done (the preview-first design)."""
        if not re.fullmatch(r"[a-z0-9_]+(@[a-z]+)?", block) or not re.fullmatch(
            r"[a-z0-9_]+\.json", name
        ):
            raise HTTPException(404, "no such file")
        return _json_bytes(_read_block(run_id, block, lens, name))

    @app.get("/api/runs/{run_id}/layers/{block}/{name}")
    def layer(run_id: str, block: str, name: str, lens: str | None = None) -> Response:
        body = _read_block(run_id, block, lens, "layers", f"{name}.json")
        return _json_bytes(body, media="application/geo+json")

    @app.get("/api/runs/{run_id}/blocks/{block}/table/{name}")
    def block_table(
        run_id: str, block: str, name: str, limit: int = 5000, lens: str | None = None
    ) -> dict[str, Any]:
        """One of a block's Parquet files as JSON columns (the business page charts block
        9's year-by-year cash flows from annual.parquet)."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        if not re.fullmatch(r"[a-z0-9_]+(@[a-z]+)?", block) or not re.fullmatch(
            r"[a-z0-9_]+", name
        ):
            raise HTTPException(404, "no such table")
        data = _read_block(run_id, block, lens, f"{name}.parquet")
        table = pq.read_table(pa.BufferReader(data))
        n = min(table.num_rows, max(limit, 0))
        return {
            "columns": table.column_names,
            "rows": table.num_rows,
            "data": {c: table.column(c).slice(0, n).to_pylist() for c in table.column_names},
        }

    def _productive_step(params: RunParams) -> str:
        """Population evidence follows the same demand pass as the displayed study."""
        from gisele.core.block3.income import enabled
        from gisele.core.block4.population import is_on

        return (
            "block4_income"
            if is_on(params.assumptions) and enabled(params.assumptions)
            else "block4"
        )

    @app.get("/api/runs/{run_id}/bankability")
    def run_bankability(
        run_id: str,
        dscr: float | None = Query(None, ge=1.0, le=10.0, allow_inf_nan=False),
        tenor_years: int | None = Query(None, ge=1, le=40),
        rate_real: float | None = Query(None, ge=-0.5, le=1.0, allow_inf_nan=False),
        currency: str | None = Query(None, pattern="^(hard|local)$"),
        gearing_cap: float | None = Query(None, ge=0.0, le=1.0, allow_inf_nan=False),
    ) -> dict[str, Any]:
        """The Business model's Bankability sub-page, computed from the run's stored designs at the
        affordable and cost-covering tariffs, read only; the editable loan terms change the answer,
        never the run. Each term is bounded here and again in the module
        (`bankability.TERM_BOUNDS`): out of bounds, not finite or not a number answers 422."""
        from gisele.api import bankability as bank
        from gisele.data.adapters import COUNTRY_TABLE

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"])) or {}
        iso3 = site.get("iso3")
        row, _ = COUNTRY_TABLE.row(None, str(iso3)) if iso3 else (None, None)

        def read(step: str, lens: str, name: str) -> bytes | None:
            for stored in _block_names(step, lens):
                try:
                    return orch.read(run_id, stored, name)
                except NotFound:
                    continue
                except StoreError:  # a passing failure: this answer is never kept
                    kept.note_hole(f"{stored}/{name}: the store did not answer")
                    continue
            return None

        query = {
            "dscr": dscr,
            "tenor_years": tenor_years,
            "rate_real": rate_real,
            "currency": currency,
            "gearing_cap": gearing_cap,
        }
        try:
            return bank.answer(read, iso3, row or {}, query)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    def _productive_inputs(
        run_id: str,
    ) -> tuple[Any, DataContext, dict[str, Any], dict[str, Any], Any, bytes, dict[str, Any], bytes]:
        """What productive use v2 reads of a stored run: its twin, block 2's output and block
        4's output as the preview takes it. 409 until blocks 2 and 4 have landed."""
        from gisele.api import productive_v2

        orch, ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        params, _ = _run_params(run_id)
        try:
            twin = orch.read(run_id, "block2", "buildings.parquet")
            b2 = json.loads(orch.read(run_id, "block2", "output.json"))
            b4 = orch.read(run_id, _productive_step(params), "output.json")
        except NotFound:
            raise HTTPException(409, "waiting for blocks 2 and 4") from None
        except StoreError as e:
            # a read that failed, not a block still to land: whatever a caller builds on the 409's
            # fallback (the site context's lines) is sent, never kept
            kept.note_hole(f"blocks 2 and 4 for the site's inputs: {type(e).__name__}")
            raise HTTPException(409, "waiting for blocks 2 and 4") from None
        return orch, ctx, run, row, params, twin, b2, productive_v2.preview_b4(b4)

    # ------------------------------------------------------------
    @app.get("/api/runs/{run_id}/pv-siting", response_model=None)
    def run_pv_siting(run_id: str) -> dict[str, Any] | Response:
        """Opening a page never runs the fitter. Until the layout lands, the answer says `no-store`,
        so no browser keeps a pending status for a done run."""
        from gisele.api.pv_siting import page, run_params

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        body = page(orch.runs, run_id, run_params(run).assumptions)
        if body.get("status") in PV_PENDING:
            return JSONResponse(body, headers={"Cache-Control": "no-store"})
        return body

    # ------------------------------------------------------------
    @app.get("/api/runs/{run_id}/site-context", response_model=None)
    def run_site_context(
        run_id: str, asynchronous: bool = Query(False, alias="async")
    ) -> dict[str, Any] | Response:
        """The site's context lines. With async, read the prepared API cache only."""
        from gisele.api import context_pass as cp

        result = _site_context_body(run_id, saved_only=asynchronous is True)
        if result is not None:
            return result
        orch, _, _ = services()
        record = cp.status(orch.runs, run_id)
        return _context_availability(record, "site_context")

    def _site_context_body(
        run_id: str, *, saved_only: bool = False, require_loads: bool = False
    ) -> dict[str, Any] | None:
        """Resolve the site's cache identity and read or prepare its evidence."""
        import hashlib

        from gisele.api import productive_v2
        from gisele.api import site_context as sc

        _, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(row)
        try:
            _, ctx, _, _, params, twin, _, b4 = _productive_inputs(run_id)
        except HTTPException:
            if saved_only or require_loads:
                return None
            ctx, twin, b4, params = data_ctx, b"", b"", None
        _, _, _, versions = productive_v2._tables_and_versions(ctx, aoi)

        def features() -> tuple[dict[str, Any] | None, str | None]:
            if params is None:
                return None, "waiting for blocks 2 and 4"
            feats, _, _, _ = productive_v2.site_features_of(ctx, aoi, twin, b4, tuple(params.pins))
            return feats, None

        extra = hashlib.sha256(twin + b4).hexdigest()
        cache = data_ctx.cache or data_ctx.point_cache
        if saved_only:
            return sc.cached(ctx, aoi, cache, versions, extra)
        return sc.answer(ctx, aoi, row, features, cache, versions, extra)

    @app.get("/api/runs/{run_id}/productive")
    def productive_stored(run_id: str) -> dict[str, Any]:
        """The saved page contract, without computing or changing a run."""
        from gisele.api.productive_population import FILE, PREVIEW, SURFACE

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        params, _ = _run_params(run_id)
        step = _productive_step(params)
        try:
            record = json.loads(orch.read(run_id, step, FILE))
            return {
                **record,
                "status": "ready",
                "v2": json.loads(orch.read(run_id, step, PREVIEW)),
                "surface": json.loads(orch.read(run_id, step, SURFACE)),
            }
        except (NotFound, StoreError):
            try:
                orch.read(run_id, step, "output.json")
            except (NotFound, StoreError):
                return {
                    "status": "pending"
                    if run.get("status") not in ("failed", "done")
                    else "unavailable",
                    "message": "Productive use is not available yet. Check the study's progress.",
                }
            return {
                "status": "unavailable",
                "message": "This run has no saved population-based placements or suitability maps. "
                "Its existing productive loads remain available.",
            }

    def productive_v2_preview(run_id: str, body: ProductiveV2Request) -> dict[str, Any]:
        """Productive use v2, the preview behind the productive page's switch: computed on demand
        from the run's stored block 2 and block 4 outputs, written nowhere in the run. 409 until
        both have landed."""
        from gisele.api import productive_v2
        from gisele.core import household_size

        orch, ctx, run, row, params, twin, b2, preview_b4 = _productive_inputs(run_id)
        from gisele.api.productive_population import PREVIEW
        from gisele.core.block4 import bricks, business_sources, population

        if population.is_on(params.assumptions) and not body.pins and not body.overrides:
            try:
                return json.loads(  # type: ignore[no-any-return]
                    orch.read(run_id, _productive_step(params), PREVIEW)
                )
            except (NotFound, StoreError):
                raise HTTPException(409, "waiting for the stored productive-use result") from None
        verdict: dict[str, float | None] = {}
        for lens in graph.LENSES:
            try:
                aff = json.loads(
                    orch.read(run_id, graph.branch_name("affordability", lens), "output.json")
                )
                t = (aff.get("verdict_supply") or {}).get("tariff_usd_kwh")
                verdict[lens] = float(t) if t is not None else None
            except (NotFound, StoreError, ValueError):
                verdict[lens] = None
        ratio = float(params.assumptions.get("block9.productive_tariff_ratio", 1.0))
        return productive_v2.compute(
            ctx,
            _aoi_of(row),
            str(run["site_id"]),
            twin,
            preview_b4,
            pins=(*params.pins, *body.pins),
            overrides=dict(body.overrides),
            seed=params.seed,
            verdict_tariffs=verdict,
            productive_tariff_ratio=ratio,
            province=((row.get("site_card") or {}).get("province") or {}).get("value"),
            # the run's one persons per household, as block 2 recorded it
            household_size=household_size.used(b2.get("household_size")),
            # block 4's productive_fixes_bp2, as the run resolved it
            package=bricks.is_on(params.assumptions),
            bp3=business_sources.is_on(params.assumptions),
        )

    @app.post("/api/runs/{run_id}/productive_v2")
    def productive_v2_answer(
        run_id: str,
        body: ProductiveV2Request,
        asynchronous: bool = Query(False, alias="async"),
    ) -> Any:
        if not asynchronous:
            return productive_v2_preview(run_id, body)
        from gisele.api import productive_preview_jobs
        from gisele.core import canonical
        from gisele.core.block4.v2 import CODE_VERSION as V2_CODE_VERSION

        # Check existence/readiness before scheduling. A 409 is a pending run, not a broken model.
        # The job is keyed in the run's store, so a poll that reaches another container reads its
        # state instead of starting it again.
        orch, _, _, _, _, _, _, b4 = _productive_inputs(run_id)
        key = canonical.digest([body.model_dump(mode="json"), b4.hex(), V2_CODE_VERSION])
        result = productive_preview_jobs.answer(
            orch.runs, run_id, key, lambda: productive_v2_preview(run_id, body)
        )
        return JSONResponse(
            result,
            status_code=202 if result.get("status") == "computing" else 200,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/runs/{run_id}/productive_surface")
    def productive_surface(run_id: str, body: ProductiveSurfaceRequest) -> dict[str, Any]:
        """Where businesses could go: each activity's score per 100 m cell inside the outline, on
        the preview the page shows (its pins and criteria edits). Computed on request from the
        preview's own features and site, written nowhere in the run; a default rule (D). 409 until
        blocks 2 and 4 have landed."""
        from gisele.api import score_surface

        orch, ctx, _, row, params, twin, _, preview_b4 = _productive_inputs(run_id)
        from gisele.api.productive_population import SURFACE
        from gisele.core.block4 import population

        if population.is_on(params.assumptions) and not body.pins and not body.overrides:
            try:
                stored = json.loads(orch.read(run_id, _productive_step(params), SURFACE))
            except (NotFound, StoreError):
                raise HTTPException(409, "waiting for the stored suitability surface") from None
            if body.activities:
                stored["unknown"] = sorted(set(body.activities) - set(stored["activities"]))
                stored["activities"] = {
                    a: s for a, s in stored["activities"].items() if a in body.activities
                }
            return stored  # type: ignore[no-any-return]
        v2 = productive_v2_preview(run_id, body)
        return score_surface.compute(
            ctx,
            _aoi_of(row),
            twin,
            preview_b4,
            (*params.pins, *body.pins),
            v2,
            tuple(body.activities),
            dict(body.overrides),
        )

    @app.get("/api/runs/{run_id}/productive_cases")
    def productive_cases(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """Each activity's business case as the run stored it, at the tariff the lens's block 9
        bills a productive kWh at, on the engine the pages read, and each activity's bill for the
        design year. Computed from the stored parts on each call, written nowhere; `stored` is false
        for a run that keeps none (productive use v2 not on, or a run from before)."""
        from gisele.api import productive_cases as pc

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        engine, read, file = _engine_readers(run_id, run, on)
        payload = pc.stored(file("block4", pc.CASES_FILE))
        if payload is None:
            return {"stored": False}

        def br(step: str) -> dict[str, Any] | None:
            out: dict[str, Any] | None = read(graph.branch_name(step, on)) or read(step)
            return out

        shown = pc.document(
            payload,
            br("block9"),
            br("block6"),
            read("block7_connect"),
            file("block4", "load_8760.parquet"),
        )
        return {**shown, "lens": on, "engine": engine}

    @app.get("/api/runs/{run_id}/productive/activities")
    def productive_activities(run_id: str, year: int | None = None) -> dict[str, Any]:
        """Every productive activity the run assumes will start, in one table: how many, where from
        (found on the map, placed by the resource screen, placed from the household density, counted
        from households), the year's kWh and the source. Read from the stored cases file and block
        4's output on each call, written nowhere; `stored` is false for a run that keeps no cases
        file. `year` defaults to the year the Business cases cards count."""
        from gisele.api import productive_activities as pa
        from gisele.api import productive_cases as pc

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        _, read, file = _engine_readers(run_id, run, graph.DEFAULT_LENS)
        payload = pc.stored(file("block4", pc.CASES_FILE))
        if payload is None:
            return {"stored": False}
        from gisele.api import productive_v2 as pv2

        _, data_ctx, _ = services()
        sectors: dict[str, str] | None
        catalogue = "not read"
        try:
            cat, _, _ = pv2.tables(data_ctx)
            sectors = {k: a.sector for k, a in cat.activities.items()}
            catalogue = f"productive use v2 catalogue {cat.version}"
        except Exception as exc:  # an unreadable catalogue leaves the sectors not held
            logging.getLogger("gisele.api").warning(
                "productive activities: catalogue unreadable (%s)", type(exc).__name__
            )
            sectors = None
        try:
            out = pa.table(payload, read("block4"), year, sectors)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        out["catalogue"] = {
            "read": catalogue,
            "note": "the sectors come from the catalogue this server reads now; the version "
            "the run read is in its ledger",
        }
        return out

    @app.get("/api/runs/{run_id}/ledger")
    def ledger(run_id: str) -> dict[str, Any]:
        _, _, registry = services()
        # a dataset's stored note in the wealth index's credit
        return {"datasets": rwi_credit.credited_json(registry.get_datasets(run_id))}

    @app.get("/api/runs/{run_id}/manifest")
    def manifest(run_id: str) -> Response:
        orch, _, _ = services()
        try:
            return _json_bytes(orch.read(run_id, "manifest.json"))
        except (NotFound, StoreError):
            raise HTTPException(404, "not ready or not found") from None

    def _run_params(run_id: str) -> tuple[RunParams, dict[str, Any]]:
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        params = run["params"]
        if isinstance(params, str):
            params = json.loads(params)
        # every route that reads a run's parameters to start or price another run takes them without
        # `fresh`: the assumption change, the sensitivity
        try:
            checked = RunParams(**params)
        except ValidationError as exc:
            # a stored map the checks now refuse (the household edits): the reason,
            # never a server error, and no run is started or keyed from it
            reasons = "; ".join(str(e["msg"]).removeprefix("Value error, ") for e in exc.errors())
            raise HTTPException(422, f"this run's inputs are not valid: {reasons}") from None
        return derived_params(checked), run

    def _assumption_rows(
        run_id: str, lens: str | None = None
    ) -> tuple[RunParams, dict[str, Any], list[dict[str, Any]]]:
        """Every input the run used, with the value the blocks that ran used: the lens
        branch's for the steps that vary on it (the planner's unless `lens` says), the
        run's one lens for a run saved before the branches."""
        from gisele.api import assumptions as asm
        from gisele.api import pv_labels
        from gisele.api.runner import default_offer_for

        orch, data_ctx, registry = services()
        params, run = _run_params(run_id)
        site = registry.get_site(run["site_id"]) or {}
        iso3 = str((site.get("site_card", {}).get("country") or {}).get("value") or "")
        row, prov = adapters.COUNTRY_TABLE.row(None, iso3)
        text, _ = adapters.COST_CATALOGUE.text(data_ctx)
        blocks = registry.get_blocks(run_id)
        branched = run_lenses(run, blocks)["branched"]
        view = lens or graph.DEFAULT_LENS
        outputs: dict[str, Any] = {}
        for b in blocks:
            step, on = graph.split_branch(str(b["block"]))
            if on is not None and on != view:
                continue
            if b["status"] in ("done", "cached"):
                try:
                    outputs[step] = json.loads(orch.read(run_id, b["block"], "output.json"))
                except NotFound:
                    pass
                except (StoreError, ValueError) as e:
                    kept.note_hole(f"{b['block']}: {type(e).__name__}")
        rows = asm.table(
            params,
            text,
            row,
            f"{prov.dataset_id}@{prov.version}",
            default_offer_for(row),
            outputs,
            # a run saved before the lenses ran block 9's own operating model under its one
            lens=view if branched else None,
        )
        rows = pv_labels.rows(rows, params.assumptions)
        return params, run, rows

    @app.get("/api/runs/{run_id}/assumptions")
    def run_assumptions(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """Every input the run used, blocks 1 to 9 and the loop, with value, unit, default, source
        and tag, the edited ones marked, each with its page, subject, the steps it
        feeds and what a change re-runs, under the lens the page shows."""
        from gisele.api import assumptions as asm
        from gisele.api.parameter_provenance import assumption_evidence

        _, run, rows = _assumption_rows(run_id, _lens_arg(lens))
        country = str(run.get("iso3") or "")
        return {
            "run_id": run_id,
            "lens": _lens_arg(lens) or graph.DEFAULT_LENS,
            "rows": [assumption_evidence(row, country) for row in rows],
            "total": len(rows),
            "edited": sum(1 for r in rows if r["edited"]),
            "sections": {k: v[0] for k, v in asm.SECTIONS.items()},
        }

    @app.get("/api/runs/{run_id}/blocks/{block}/parameter-provenance")
    def parameter_provenance(
        run_id: str, block: str, lens: str | None = None, file: str = "output.json"
    ) -> dict[str, Any]:
        """Evidence for each saved default-tagged value, keyed by its JSON path."""
        from gisele.api import parameter_provenance as provenance
        from gisele.api.mgpy_run import VERDICT_FILES

        if not re.fullmatch(r"[a-z0-9_]+(@[a-z]+)?", block):
            raise HTTPException(404, "no such step")
        step, branch = graph.split_branch(block)
        if file != "output.json":
            if step != "block6_mgpy" or file not in VERDICT_FILES.values():
                raise HTTPException(404, "no provenance reader for this file")
            step = next(k for k, v in VERDICT_FILES.items() if v == file)
        on = _lens_arg(branch or lens) or graph.DEFAULT_LENS
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        output = json.loads(_read_block(run_id, block, on, file))
        return {
            "block": block,
            "file": file,
            "lens": on,
            "fields": provenance.fields(step, output, str(run.get("iso3") or "")),
        }

    @app.get("/api/runs/{run_id}/assumptions.csv")
    def export_assumptions(run_id: str, lens: str | None = None) -> Response:
        """Every parameter of every block: page, subject, id, name, default, current, unit, tag,
        source and the steps it feeds, one row each, as the lens the page shows used them."""
        from gisele.api import assumptions as asm

        _, _, rows = _assumption_rows(run_id, _lens_arg(lens))
        return Response(
            content=_credit_line(run_id) + asm.full_csv(rows),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="assumptions-{run_id}.csv"'},
        )

    def _minigrids(run_id: str, distance: str | None = None) -> dict[str, Any]:
        import math

        from gisele.core import minigrids as cm
        from gisele.core.block10 import register as rg
        from gisele.data import minigrids as dm

        _, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(site)
        params = run["params"]
        if isinstance(params, str):
            params = json.loads(params)
        raw = ((params or {}).get("assumptions") or {}).get(
            "block10.minigrid_near_km", rg.PARAMS["minigrid_near_km"].value
        )
        if isinstance(raw, dict):
            raw = raw.get("value")
        try:
            km = float(distance if distance is not None else raw)
        except (TypeError, ValueError):
            raise HTTPException(400, "t.minigrid_near_km is not a number") from None
        if not math.isfinite(km) or km < 0:
            raise HTTPException(400, "t.minigrid_near_km must be a finite non-negative distance")
        points = dm.fetch(data_ctx, str(aoi.iso3 or ""))
        nearby = cm.near(aoi, points, km)
        entry = dm.minigrids_catalogue(data_ctx.public).current("minigrids", aoi.iso3)
        return {
            **nearby.model_dump(mode="json"),
            "sentence": cm.sentence(nearby),
            "layer": cm.layer_geojson(aoi, points),
            "sources": entry.extra.get("sources", []) if entry else [],
        }

    @app.get("/api/runs/{run_id}/minigrids")
    def run_minigrids(run_id: str, request: Request) -> dict[str, Any]:
        return _minigrids(run_id, request.query_params.get("t.minigrid_near_km"))

    def _indexes(run_id: str) -> Any:
        """A run's step indexes by stored name, read in parallel and memory-cached: what each export
        reads a step's two versions from."""
        from gisele.api import step_versions as sv

        orch, _, _ = services()

        def read(names: Sequence[str]) -> dict[str, Any]:
            return sv.read_indexes(
                lambda name: orch.read(run_id, name, "index.json"), names, orch.io_pool
            )

        return read

    @app.get("/api/runs/{run_id}/layers")
    def run_layers(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """List the selected lens's saved vector layers without reading their geometry."""
        from gisele.api import layer_index, release
        from gisele.api import step_versions as sv

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        blocks = registry.get_blocks(run_id)
        held = run_lenses(run, blocks)
        requested = _lens_arg(lens)
        if held["branched"]:
            on = requested or graph.DEFAULT_LENS
        elif blocks:
            on = held["lenses"][0]
            if requested is not None and requested != on:
                raise HTTPException(404, "no layers for this lens")
        else:
            on = requested or graph.DEFAULT_LENS
        names = sv.order(
            b["block"]
            for b in blocks
            if b["status"] in ("done", "cached") and graph.split_branch(b["block"])[1] in (None, on)
        )
        # A saved branch supersedes that step's plain name if a legacy copy also exists.
        branched = {graph.split_branch(name)[0] for name in names if graph.BRANCH_SEP in name}
        indexes = _indexes(run_id)([name for name in names if name not in branched])
        return layer_index.manifest(run_id, on, indexes, release.protected())

    def _verdict(run_id: str, seen: list[str] | None = None) -> dict[str, Any]:
        """The run's verdict view; `seen`, when given, gathers the stored steps it read."""
        from gisele.api import verdict as vd

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        blocks = registry.get_blocks(run_id)
        held = run_lenses(run, blocks)

        def read(name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, name, "output.json"))
            except (NotFound, StoreError, ValueError):
                return None
            if seen is not None:
                seen.append(name)
            return out

        body = vd.view(
            run,
            blocks,
            read,
            list(held["lenses"]),
            bool(held["branched"]),
            _indexes(run_id),
        )
        # the sentence never fails the verdict: a stored distance that is not a number
        # (a 400 on /minigrids) or a list that cannot be read reads as no sentence here
        try:
            body["minigrid_sentence"] = _minigrids(run_id)["sentence"]
        except Exception as e:
            logging.getLogger("gisele.api").warning("no mini-grid sentence for %s: %s", run_id, e)
            body["minigrid_sentence"] = None
        return body

    @app.get("/api/runs/{run_id}/history")
    def run_history(run_id: str, asynchronous: bool = Query(False, alias="async")) -> Response:
        """How this place has changed (page #/context/2): the site's time series, growth and night
        lights. The background pass computes it when the run starts and stores it with the run
        (`context_pass`); until then the route says it is computing. Without a pass it is read from
        the site store or computed on this request and kept there, waiting for block 2's buildings
        (409 until they land). Never a step of the run, so the run is never slower for it."""
        from gisele.core.canonical import canonical_json

        got = _context_part(run_id, "history", lambda: _history_body(run_id), asynchronous)
        if isinstance(got, Response):
            return got
        return _json_bytes(canonical_json(got))

    def _history_body(run_id: str) -> dict[str, Any]:
        """The history as the route serves it, computed or read from the site store."""
        from gisele.api import history as hist

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        try:
            twin = json.loads(orch.read(run_id, "block2", "output.json"))
        except (NotFound, StoreError):
            raise HTTPException(409, "block 2's buildings have not landed yet") from None
        persons = ((twin.get("summary") or {}).get("persons") or {}).get("value")
        params = run["params"]
        if isinstance(params, str):
            params = json.loads(params)
        edits = dict((params or {}).get("assumptions") or {})
        thr = edits.get("block1.hrea_threshold")
        if isinstance(thr, dict):
            thr = thr.get("value")
        body, hit = hist.site_history(
            data_ctx,
            orch.runs,
            _aoi_of(row),
            lambda: orch.read(run_id, "block2", "buildings.parquet"),
            float(persons) if persons is not None else None,
            edits,
            float(thr) if thr is not None else None,
        )
        body["from_site_store"] = hit
        return body

    # ------------------------------------------------- the background pass
    def _context_part(
        run_id: str,
        part: str,
        compute: Callable[[], dict[str, Any]],
        asynchronous: bool = False,
    ) -> dict[str, Any] | Response:
        """Read saved Context parts. Async page reads report progress or availability.

        The synchronous route and the existing tile contract retain the first-read
        fallback for callers that still use it.
        """
        from gisele.api import context_pass as cp

        orch, _, registry = services()
        # `is True`: a route called as a function from the app's own code (the report reads the
        # history so) gets FastAPI's `Query` default, which is truthy
        asynchronous = asynchronous is True
        saved_only = asynchronous and part in ("history", "land_change", "seen")
        if saved_only and registry.get_run(run_id) is None:
            raise HTTPException(404, "no such run")
        version = _part_versions().get(part)
        stored = cp.read(orch.runs, run_id, part, version)
        if stored is not None:
            return stored
        record = cp.status(orch.runs, run_id)
        if saved_only:
            return _context_availability(record, part)
        if record is None or cp.lost(record):
            run = registry.get_run(run_id)
            if run is not None and not _is_batch(run) and context_launch(run_id):
                record = cp.status(orch.runs, run_id)
        if cp.working_on(record, part):
            if asynchronous:
                return JSONResponse(
                    cp.computing(record or {}, part),
                    status_code=202,
                    headers={"Cache-Control": "no-store"},
                )
            waited = cp.wait_for(orch.runs, run_id, part, version=version)
            if waited is not None:
                return waited
        return compute()

    def _context_availability(record: dict[str, Any] | None, part: str) -> Response:
        from gisele.api import context_pass as cp

        state = record or {}
        cache_warming = (
            part == "site_context"
            and state.get("status") in ("queued", "running")
            and not cp.lost(state)
        )
        headers = {"Cache-Control": "no-store"}
        if cache_warming or cp.working_on(record, part):
            return JSONResponse(cp.computing(state, part), status_code=202, headers=headers)
        part_state = (state.get("parts") or {}).get(part) or {}
        return JSONResponse(
            {
                "status": "unavailable",
                "part": part,
                "eta_s": None,
                "reason": "pass_failed" if part_state.get("status") == "failed" else "not_stored",
            },
            headers=headers,
        )

    def _immutable_json(body: dict[str, Any], request: Request) -> Response:
        """A finished run's stored answer: the same bytes FastAPI renders for the dict, with
        its ETag and a cache header (`STORED_CACHE`: five minutes fresh, then served from the
        browser while it checks again, for a day); a page that asks again with the ETag gets
        304 and no body."""
        data = JSONResponse(content=body).body
        tag = f'"{hashlib.sha256(data).hexdigest()[:32]}"'
        headers = {"Cache-Control": STORED_CACHE, "ETag": tag}
        wanted = request.headers.get("if-none-match", "")
        if tag in [t.strip() for t in wanted.split(",")]:
            return Response(status_code=304, headers=headers)
        return Response(data, media_type="application/json", headers=headers)

    def _part_versions() -> dict[str, str]:
        """The version of the code that makes each part today: a part stored under another is not
        served."""
        from gisele.api import landchange as lcv
        from gisele.api import raster_store, run_tiles, seen
        from gisele.core import history as core_history

        return {
            "land_change": lcv.CODE_VERSION,
            "seen": seen.CODE_VERSION,
            "history": f"{core_history.CODE_VERSION};{CODE_VERSION}",
            "rasters": raster_store.CODE_VERSION,
            "tiles": run_tiles.CODE_VERSION,
        }

    def _is_batch(run: dict[str, Any]) -> bool:
        params = run.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        return bool(run.get("batch_id")) or bool((params or {}).get("batch"))

    def context_enabled() -> bool:
        """The pass runs where a page reads it: in `gisele serve`, not in the
        test profile unless GISELE_CONTEXT_PASS=1; GISELE_CONTEXT_PASS=0 turns it off."""
        flag = os.environ.get("GISELE_CONTEXT_PASS")
        if flag is not None and flag.strip() != "":
            return flag.strip() != "0"
        return profile == "local"

    def context_build(run_id: str) -> dict[str, Any]:
        """The pass's whole work for one run (`context_pass.run`): land cover and Seen and
        said at once, the history once block 2's buildings have landed."""
        from gisele.api import context_pass as cp

        orch, _, registry = services()

        def buildings_landed() -> bool:
            try:
                orch.read(run_id, "block2", "output.json")
                return True
            except (NotFound, StoreError):
                pass
            # a run that ended without them: the history records why and waits no longer
            return str((registry.get_run(run_id) or {}).get("status")) in ("failed", "done")

        return cp.run(
            orch.runs,
            run_id,
            {
                "land_change": lambda: _land_change_body(run_id),
                "seen": lambda: _seen_body(run_id),
                "history": lambda: _history_body(run_id),
                # every raster the run reads, clipped and stored for the map tiles
                # (`raster_store`)
                "rasters": lambda: _rasters_body(run_id),
                # those rasters drawn as map tiles, once the store has landed,
                # with the nearest town
                "tiles": lambda: _tiles_body(run_id),
            },
            buildings_landed,
            versions=_part_versions(),
        )

    def _tiles_body(run_id: str) -> dict[str, Any]:
        """The stored rasters drawn as tiles, the nearest town, and the
        feedstock cells in the run's own biomass reach."""
        from gisele.api import run_tiles

        orch, data_ctx, _ = services()
        aoi, reach = _feedstock_of(run_id)
        return run_tiles.body(orch.runs, run_id, data_ctx, aoi, reach)

    def _feedstock_of(run_id: str) -> tuple[AOI | None, float]:
        """The run's site and its biomass reach (`biomass_radius_km`, its own setting or
        the default), for the feedstock cells on Site and resource, Biomass."""
        from gisele.api.runner import biomass_reach_km

        _, _, registry = services()
        run = registry.get_run(run_id)
        row = registry.get_site(str(run["site_id"])) if run is not None else None
        raw = (run or {}).get("params") or {}
        try:
            params = RunParams.model_validate(json.loads(raw) if isinstance(raw, str) else raw)
        except (ValueError, TypeError):
            params = RunParams()
        return (_aoi_of(row) if row is not None else None), biomass_reach_km(params)

    def _rasters_body(run_id: str) -> dict[str, Any]:
        """The raster store's manifest for the run, its bands stored beside it."""
        from gisele.api import raster_store

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        params = run.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        year = (params or {}).get("as_of_year")
        return raster_store.build(
            orch.runs, run_id, data_ctx, _aoi_of(row), int(year) if year is not None else None
        )

    def context_launch(run_id: str) -> bool:
        """Start the pass for a run on a thread. Marked queued first, so the pages say
        "computing" at once. Never a reason for a run or a page to fail."""
        from gisele.api import context_pass as cp

        if not context_enabled():
            return False
        orch, _, _ = services()
        try:
            cp.queued(orch.runs, run_id, "thread")
            threading.Thread(target=context_build, args=(run_id,), daemon=True).start()
        except Exception as exc:  # the pages compute on the ask, as before the pass
            logging.getLogger("gisele.api").warning("no background pass for %s: %s", run_id, exc)
            with contextlib.suppress(Exception):
                cp.abandoned(orch.runs, run_id, f"{type(exc).__name__}: {exc}")
            return False
        return True

    app.state.context_build = context_build
    app.state.context_launch = context_launch

    def _report_context(aoi: AOI, data_ctx: DataContext) -> dict[str, Any]:
        """The tool's own layers around the polygon for the report's maps: the country
        border, the grid lines, main roads and water of the district. Each is optional;
        a missing layer leaves its map lighter, never fails the report."""
        import numpy as np

        iso3 = aoi.iso3 or ""
        c = shapely.geometry.shape(aoi.geometry).centroid
        span = 0.2
        box = (c.x - span, c.y - span, c.x + span, c.y + span)
        out: dict[str, Any] = {"border": None, "grid": [], "water": [], "roads": []}
        with kept.lightens("a layer around the site"):  # a missing layer only lightens its map
            out["border"] = adapters.country_border(data_ctx, iso3)
        with kept.lightens("a layer around the site"):  # a missing layer only lightens its map
            fs = adapters.GRID_LINES.fetch_national(data_ctx, iso3).payload
            inside = shapely.intersects(fs.geometry, shapely.box(*box))
            vc, vs = fs.column("voltage_class", ""), fs.column("voltage_source", "")
            for i in np.flatnonzero(inside):
                kind = str(vc[i]).upper()
                if kind == "HV":
                    out["grid"].append((fs.geometry[i], "hv"))
                elif kind == "MV":
                    model = str(vs[i]).startswith("model")
                    out["grid"].append((fs.geometry[i], "mv_model" if model else "mv"))
        with kept.lightens("a layer around the site"):  # a missing layer only lightens its map
            fs = adapters.SEGMENTS.read(data_ctx, box, iso3).payload
            main = {"motorway", "trunk", "primary", "secondary", "tertiary"}
            cls = fs.column("class", "")
            out["roads"] = [g for g, k in zip(fs.geometry, cls, strict=True) if str(k) in main]
        with kept.lightens("a layer around the site"):  # a missing layer only lightens its map
            out["water"] = list(adapters.WATER.fetch(data_ctx, aoi, 0.01).payload.geometry)
        return out

    def _engine_readers(
        run_id: str, run: Mapping[str, Any], lens: str, engine: str | None = None
    ) -> tuple[str, Any, Any]:
        """The run's outputs as the pages drawn under `lens` read them (gisele.api.engine):
        MicroGridsPy's re-cost of the verdict's point once it is in, else the preview. The report,
        the risk register and the field plan read through these, so a document and the register and
        plan inside it read one engine. Returns the engine and the swapped output and file
        readers."""
        from gisele.api import engine as eng

        orch, _, _ = services()

        def read(name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, name, "output.json"))
            except NotFound:
                return None
            except (StoreError, ValueError) as exc:  # a failed read leaves a hole: never kept
                kept.note_hole(f"{name}: {type(exc).__name__}")
                return None
            return out

        def file(step: str, name: str) -> bytes | None:
            try:
                return bytes(orch.read(run_id, step, name))
            except NotFound:
                return None
            except StoreError as exc:  # a failed read leaves a hole: never kept
                kept.note_hole(f"{step}/{name}: {type(exc).__name__}")
                return None

        params = run.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        on: eng.Engine = (
            engine if engine in ("mgpy", "preview") else eng.engine_of(read, lens, params)  # type: ignore[assignment]
        )
        swapped_read, swapped_file = eng.reader(read, file, on, params)
        return on, swapped_read, swapped_file

    def _report(
        run_id: str, lens: str | None, distributed: bool = False, view: str | None = None
    ) -> tuple[dict[str, Any], str]:
        """Block 12, the report (Report v2): a pre-feasibility study drawn from the run's stored
        outputs and the tool's own layers, assembled on request (not a step of the run). Returns the
        model and the one HTML page the PDF prints from. `distributed` is a copy to hand out, with
        no individual home on a map; `view` names the Study options board's view rows the reader has
        on."""
        from gisele.api import report as rp

        return rp.build(_report_data(run_id, lens, distributed, view))

    def _report_data(
        run_id: str,
        lens: str | None,
        distributed: bool = False,
        view: str | None = None,
        shared: dict[str, Any] | None = None,
    ) -> Any:
        """What the report reads for a lens (`report.RunData`). `shared`, when given, keeps
        what is the same on every lens (the run, its layers, its history, its verdict) for
        the next lens's report, which reads it from there."""
        import datetime as dt

        from gisele.api import report as rp

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        # one engine for the whole document: the report's sections, its register and its field plan
        # all read MicroGridsPy's re-cost once it is in for the lens, else all the preview; the
        # stored readers go to RunData, which swaps them
        engine, _, _ = _engine_readers(run_id, run, on)

        def read(name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, name, "output.json"))
            except NotFound:
                return None
            except (StoreError, ValueError) as exc:  # a failed read leaves a hole: never kept
                kept.note_hole(f"{name}: {type(exc).__name__}")
                return None
            return out

        def file(step: str, name: str) -> bytes | None:
            try:
                return bytes(orch.read(run_id, step, name))
            except NotFound:
                return None
            except StoreError as exc:  # a failed read leaves a hole: never kept
                kept.note_hole(f"{step}/{name}: {type(exc).__name__}")
                return None

        def layer(step: str, name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, step, "layers", f"{name}.json"))
            except NotFound:
                return None
            except (StoreError, ValueError) as exc:  # a failed read leaves a hole: never kept
                kept.note_hole(f"{name}: {type(exc).__name__}")
                return None
            return out

        def keep(step: str, name: str, data: bytes) -> None:
            # A map the report drew from the run's stored layers, kept beside them
            orch.runs.put_bytes(layout.run_file(run_id, step, name), data, "image/png")

        def national_rwi() -> dict[str, Any] | None:
            # v8's P01: the ranks' national table, as Wealth's national map route reads it
            from gisele.api import rwi_map
            from gisele.data import ranks as dr

            code = str(row.get("iso3") or "").upper()
            ref = dr.load(orch.runs, code) if len(code) == 3 else None
            return None if ref is None else rwi_map.national(ref[0], ref[1], code)

        def raw(step: str, name: str) -> bytes | None:
            # The maps' bands and kept images, straight from the store, not through the read cache,
            # which holds 256 entries with no byte limit
            try:
                return orch.runs.get_bytes(layout.run_file(run_id, step, name))
            except NotFound:
                return None
            except StoreError as exc:  # a failed read leaves a hole: never kept
                kept.note_hole(f"{step}/{name}: {type(exc).__name__}")
                return None

        digests = {
            str(b["block"]): str(b.get("output_sha256") or "") for b in registry.get_blocks(run_id)
        }

        if shared is None or "hist" not in shared:
            try:
                hist = json.loads(bytes(run_history(run_id, asynchronous=False).body))
            except Exception as exc:  # the history is a panel of the report, never its failure
                kept.note_hole(f"history: {type(exc).__name__}")
                hist = None
            aoi = _aoi_of(row)
            around = _report_context(aoi, data_ctx)
            v2_country: list[str] = []
            # Annex B's ranking table; a catalogue that can't be read leaves the table out, never
            # fails the report
            with kept.lightens("Annex B's ranking table"):
                v2_country = rp.v2_country(data_ctx, aoi.iso3)
            # the district, province and country comparisons: `/ranks`'s first part, read where the
            # country's table is built; a country without one says so, and a lookup that fails
            # leaves them out, never fails the report
            ranks: dict[str, Any] | None = None
            with kept.lightens("the report's comparisons"):
                ranks = _settlement_ranks(row)
            same = {
                "hist": hist,
                "around": around,
                "v2_country": v2_country,
                "verdict": _verdict(run_id),
                "datasets": list(registry.get_datasets(run_id)),
                "generated": dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"),
                "ranks": ranks,
            }
            if shared is not None:
                shared.update(same)
        else:
            same = shared
        try:
            field: dict[str, Any] | None = _field(run_id, FieldQuery(lens=on), engine)[
                1
            ].model_dump(mode="json")
        except Exception as exc:  # the field plan is a section of the report, never its failure
            kept.note_hole(f"field plan: {type(exc).__name__}")
            field = None
        try:
            risks: dict[str, Any] | None = _risks(run_id, on, engine=engine)
        except Exception as exc:  # the register is a section of the report, never its failure
            kept.note_hole(f"register: {type(exc).__name__}")
            risks = None
        around = same["around"]
        return rp.RunData(
            run=run,
            site=row,
            read=read,
            file=file,
            layer=layer,
            keep=keep,
            national_rwi=national_rwi,
            raw=raw,
            digests=digests,
            lens=on,
            border=around["border"],
            grid=around["grid"],
            water=around["water"],
            district_roads=around["roads"],
            verdict=same["verdict"],
            hist=same["hist"],
            datasets=same["datasets"],
            assumptions=list(run_assumptions(run_id, on)["rows"]),
            fieldplan=field,
            risks=risks,
            generated=same["generated"],
            engine=engine,
            distributed=distributed,
            views=rp.views_of(view),
            # each step's index beside its output, for Annex C's versions
            indexes=_indexes(run_id),
            v2_country=same.get("v2_country") or (),
            ranks=same.get("ranks"),
        )

    @app.get("/api/runs/{run_id}/report")
    def run_report(
        run_id: str, response: Response, lens: str | None = None, view: str | None = None
    ) -> dict[str, Any]:
        """The report model as JSON: the run's identity, the sections in order, the
        figure and table counts and the headline numbers."""
        with kept.watching() as holes:
            model, _ = _report(run_id, lens, view=view)
        if holes:
            response.headers[kept.PARTIAL_HEADER.decode()] = str(len(holes))
        return model

    @app.get("/api/runs/{run_id}/report.html")
    def run_report_html(
        run_id: str, lens: str | None = None, download: bool = False, view: str | None = None
    ) -> Response:
        """The report as one self-contained HTML page (figures inline): the page the PDF prints
        from, with the screen's contents, folding annexes and searchable assumptions laid over it
        (`report_interactive`). The Report tab's preview gets the full page on the app's lens; a
        download is a copy to hand out, with the households only in 100 m cells and no single home,
        and both lenses in the one file with a switch between them, the asked lens first."""
        from gisele.api import report as rp
        from gisele.api.report_interactive import interactive

        with kept.watching() as holes:
            if download:
                from gisele.api import release

                first = _lens_arg(lens) or graph.DEFAULT_LENS
                second = next(x for x in graph.LENSES if x != first)
                shared: dict[str, Any] = {}
                # a copy to hand out in the release view; until the release, the preview's page
                # (`release.mode`)
                out = release.protected()
                page = rp.both_lenses(
                    _report_data(run_id, first, out, view, shared),
                    _report_data(run_id, second, out, view, shared),
                )
            else:
                _, page = _report(run_id, lens, view=view)
        headers = {"Cache-Control": "no-store"}
        if holes:  # a section a failure left out: this build is never kept
            headers[kept.PARTIAL_HEADER.decode()] = str(len(holes))
        if download:
            headers["Content-Disposition"] = f'attachment; filename="report-{run_id}.html"'
        return Response(content=interactive(page), media_type="text/html", headers=headers)

    def _kept_page(run_id: str, lens: str | None, view: str | None) -> str | None:
        """The page a PDF prints, taken from this report's kept preview, so a first PDF skips the
        assembly and the run's first reads. Only when it was built with exactly the arguments
        the PDF would use:
        - a hosted deploy (its commit in the stamp) and a done run;
        - the release view off, so the PDF's copy (`distributed`) is the preview's page;
        - the same lens and view rows, read as the preview's kept copy reads them
          (`report_query`), under the stamp it was kept with: this deploy's commit, the run's
          stored outputs, its names and the release mode;
        - and a kept body that is exactly the preview laid over one page
          (`report_interactive.printed`), the wealth credit in it as the page put it.
        Otherwise None, and the PDF is assembled as before."""
        from urllib.parse import urlencode

        from gisele.api import release
        from gisele.api.report_interactive import printed

        sha = kept.deploy()
        if sha is None or release.protected():
            return None
        try:
            done, names = _report_lookup(run_id)
            if not done:
                return None
            asked = [(n, v) for n, v in (("lens", lens), ("view", view)) if v is not None]
            query = kept.report_query("report.html", urlencode(asked).encode())
            raw = services()[0].runs.get_bytes(kept.key(run_id, "report.html", query))
            got = kept.unpack(raw, kept.stamp(sha, names))
        except Exception:  # no kept preview, or none readable: assemble as before
            return None
        return None if got is None else printed(got[1].decode("utf-8"))

    @app.get("/api/runs/{run_id}/report.pdf")
    def run_report_pdf(run_id: str, lens: str | None = None, view: str | None = None) -> Response:
        """The report as PDF, printed by WeasyPrint from the downloaded HTML: a copy to hand out in
        the release view, the preview's page until the release (`release.mode`)."""
        from gisele.api import release
        from gisele.api import report as rp

        with kept.watching() as holes:
            # the page the kept preview already assembled, when it is exactly this report's
            # (`_kept_page`); else assembled here as before
            page = _kept_page(run_id, lens, view)
            if page is None:
                _, page = _report(run_id, lens, distributed=release.protected(), view=view)
        pdf = rp.render_pdf(page)
        headers = {
            "Content-Disposition": f'attachment; filename="report-{run_id}.pdf"',
            "Cache-Control": "no-store",
        }
        if holes:  # a section a failure left out: this build is never kept
            headers[kept.PARTIAL_HEADER.decode()] = str(len(holes))
        return Response(content=pdf, media_type="application/pdf", headers=headers)

    @app.get("/api/runs/{run_id}/grid-planned")
    def run_grid_planned(run_id: str) -> dict[str, Any]:
        from gisele.api import planned_words as pw
        from gisele.core import grid_planned as cg
        from gisele.core import planned_headline as ph
        from gisele.data import grid_planned as gp

        _, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(site)
        iso3 = aoi.iso3 or "UNKNOWN"
        art = gp.fetch(data_ctx, iso3)
        entry = gp.planned_catalogue(data_ctx.public).current("grid-planned", iso3)
        sources = pw.described(entry.extra.get("sources", []) if entry else [])

        def headline(statuses: tuple[str, ...]) -> dict[str, Any] | None:
            # the nearest line from the site's edge, with its source in plain words and year
            line = ph.nearest_line(aoi, art, statuses)
            if line is None:
                return None
            src = next((s for s in sources if s.get("source") == line["source"]), None)
            return {
                **line,
                "source_name": pw.name_of(line["source"]),
                "year": pw.source_year(line["source_date"]),
                "link": src.get("link") if src else None,
            }

        planned = headline(ph.HEADLINE_STATUSES)
        study = headline(("under_study",))
        return {
            "available": art.available,
            "note": art.note,
            "rows": [row.model_dump(mode="json") for row in cg.distances(aoi, art)],
            "layer": cg.layer_geojson(aoi, art),
            "sources": sources,
            # the planned distance the page states, and the line it reads
            "distance_planned_km": planned["km"] if planned else None,
            "nearest_planned": planned,
            "distance_under_study_km": study["km"] if study else None,
            "nearest_under_study": study,
        }

    # -------------------------------------------------
    @app.get("/api/runs/{run_id}/grid-corridor")
    def run_grid_corridor(
        run_id: str, route: str | None = None, band_km: float = 2.0, lens: str | None = None
    ) -> dict[str, Any]:
        """The Grid corridor quick screen: the communities within `band_km` of the run's stored grid
        extension route, their people, energy and facilities, and the line's indicative cost shared
        among them (`grid_corridor`). Read only: it writes nothing, starts no run and moves no
        stored number; an answer is kept in this process per (run, route, band, lens)."""
        from gisele.api import grid_corridor as gc

        if band_km not in gc.BANDS:
            raise HTTPException(422, f"band_km is one of {', '.join(map(str, gc.BANDS))}")
        if route is not None and route not in gc.ROUTE_KEYS:
            raise HTTPException(422, f"route is one of {', '.join(gc.ROUTE_KEYS)}")
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")

        def make() -> dict[str, Any]:
            # a read the stored-output readers note as a hole (block 9, the route layer) makes the
            # answer partial, so it is given but never kept
            with kept.watching() as holes:
                got = _grid_corridor(run_id, run, site, route, float(band_km), on)
            return {**got, "partial": [*got.get("partial", []), *holes]} if holes else got

        return gc.KEPT.get((run_id, route, float(band_km), on), make)

    def _grid_corridor(
        run_id: str,
        run: Mapping[str, Any],
        site: dict[str, Any],
        route: str | None,
        band_km: float,
        lens: str,
    ) -> dict[str, Any]:
        from collections.abc import Iterator

        import numpy as np

        from gisele.api import dre as api_dre
        from gisele.api import grid_corridor as gc
        from gisele.core.block4.productive import type_of_place
        from gisele.core.block5.siting import PARAMS as P5
        from gisele.data import find_sites as fsd
        from gisele.data import find_sites_communities as fsc
        from gisele.data import ranks as dr

        orch, data_ctx, _ = services()
        aoi = _aoi_of(site)
        failed: list[str] = []

        @contextlib.contextmanager
        def reading(what: str) -> Iterator[None]:
            # a read that fails leaves its part out, says so, and the answer is not kept
            try:
                yield
            except Exception as exc:
                failed.append(f"{what}: {type(exc).__name__}")

        iso3 = aoi.iso3 or ""
        # the line: the run's stored route, one LineString per key
        try:
            layer = json.loads(_read_block(run_id, "grid_route", None, "layers", "routes.json"))
        except HTTPException:
            return {"status": "no_route", "message": "this run stores no grid extension route"}
        lines = {
            str((f.get("properties") or {}).get("key")): f
            for f in layer.get("features") or []
            if (f.get("geometry") or {}).get("type") == "LineString"
        }
        # block 9 as the pages read it (MicroGridsPy's re-cost where it is in)
        _, read, _ = _engine_readers(run_id, run, lens)
        b9: dict[str, Any] = {}
        for name in _block_names("block9", lens):
            got = read(name)
            if got is not None:
                b9 = got
                break
        comp = b9.get("grid_comparison") or {}
        priced = str(comp.get("headline_distance") or "current")
        key = route or (priced if priced in gc.ROUTE_KEYS else "current")
        feat = lines.get(key)
        if feat is None:
            return {
                "status": "no_route",
                "message": f"this run stores no route for {key}",
                "keys": [k for k in gc.ROUTE_KEYS if k in lines],
            }
        line = shapely.geometry.shape(feat["geometry"])
        props = feat.get("properties") or {}
        # the units: Find sites' communities at 500 m
        loaded = fsd.load(orch.runs, iso3, fsc.table_unit(gc.UNIT))
        if loaded is None:
            return {
                "status": "unavailable",
                "message": f"no Find sites community table is built for {iso3 or 'this country'}",
            }
        cols = loaded.columns
        tr = fsc.projection(fsd._f(cols["lon"]), fsd._f(cols["lat"]))
        _, band_ll = gc.band(line, band_km, tr)
        # read a little beyond the band, so a community's members just outside it are found
        box = shapely.box(*band_ll.bounds).buffer(0.02)
        reach = AOI(
            geometry=shapely.geometry.mapping(box),
            buffer_m=0,
            crs="EPSG:4326",
            iso3=iso3,
            # the box's own hash, so no cached read can hand one corridor's extract to another
            hash=hashlib.sha256(json.dumps([round(v, 5) for v in box.bounds]).encode()).hexdigest()[
                :16
            ],
        )
        sources: dict[str, str] = {
            "route": "the run's grid extension route (step grid_route), along Overture roads",
            "communities": (
                "Find sites' communities, the DRE Atlas's outlines merged at 500 m, "
                f"table {loaded.version}"
            ),
            "cost": (
                "block 9's MV line cost a km with operation "
                f"(grid_comparison.options.mv_line.per_km_with_om_pv_usd), {lens} view"
            ),
        }
        atlas: dict[str, dict[str, Any]] = {}
        with reading("the corridor's Atlas demand"):
            fs = adapters.DRE_SETTLEMENTS.fetch(data_ctx, reach).payload
            want = [c for c in ("demand", "num_connections", "has_nightlight", "population")
                    if c in fs.columns]  # fmt: skip
            ids = fs.column("geohash").astype(str)
            for i, g in enumerate(ids):
                atlas[str(g)] = {c: fs.column(c)[i] for c in want}
            sources["energy"] = (
                f"DRE Atlas settlements {api_dre.release(data_ctx, iso3) or ''}: its own demand "
                "and connections, summed over each community's members"
            ).replace("  ", " ")
        facilities: dict[str, gc.Points] = {}
        for k, adapter in (("health", adapters.HEALTH_FACILITIES), ("schools", adapters.SCHOOLS)):
            with reading(f"the corridor's {k}"):
                art = adapter.fetch(data_ctx, reach)
                if art.available:
                    facilities[k] = gc.Points.of(art.payload.geometry)
        with reading("the corridor's businesses"):
            places = adapters.PLACES.fetch(data_ctx, reach).payload
            if len(places):
                basic, cat = places.column("basic_category"), places.column("category")
                keep = np.asarray(
                    [type_of_place(basic[i], cat[i]) is not None for i in range(len(places))],
                    dtype=bool,
                )
                facilities["productive"] = gc.Points.of(np.asarray(places.geometry)[keep])
            else:
                facilities["productive"] = gc.Points.of([])
        # the study's own: the settlement the site is placed as, and a combined site's picks
        card = site.get("site_card") or {}
        study: set[str] = set()
        with reading("the study's own settlement"):
            held = dr.held_settlement(
                data_ctx, iso3, aoi.shape(), api_dre.atlas_id_of(str(card.get("source_label")))
            )
            if held:
                study.add(str(held["dre_id"]))
        study |= {str(p["dre_id"]) for p in api_dre.combined_picks(card) or []}
        row, _ = adapters.COUNTRY_TABLE.row(data_ctx, iso3)
        pph = float((row or {}).get("persons_per_household") or 4.4)
        distances = {str(d.get("key")): d for d in comp.get("distances") or []}
        answer = gc.corridor(
            gc.Inputs(
                line=line,
                route={
                    "key": key,
                    "label": props.get("label"),
                    "route_km": props.get("route_km"),
                    "keys": [k for k in gc.ROUTE_KEYS if k in lines],
                    "priced_by_block9": priced,
                    "source": sources["route"],
                },
                band_km=band_km,
                communities=cols,
                projection=tr,
                atlas=atlas,
                study_ids=study,
                site=aoi.shape(),
                per_km_usd=gc._num(
                    ((comp.get("options") or {}).get("mv_line") or {}).get("per_km_with_om_pv_usd")
                ),
                priced_km=gc._num((distances.get(key) or {}).get("priced_km")),
                at_grid_basis=gc.at_grid_basis(key),
                grid_per_connection_usd=gc._num(
                    (distances.get(key) or {}).get("grid_per_connection_usd")
                ),
                minigrid_per_connection_usd=gc._num(
                    ((comp.get("options") or {}).get("minigrid") or {}).get("per_connection_usd")
                ),
                study_connections=gc._num(comp.get("connections_year5")),
                persons_per_household=pph,
                kwh_per_household_day=float(P5["kwh_per_household_day"].value),
                facilities=facilities,
            )
        )
        return {
            "lens": lens,
            **answer,
            "sources": sources,
            **({"partial": failed} if failed else {}),
        }

    # ------------------------------------------------------------
    def _model3d_inputs(run_id: str) -> tuple[DataContext, AOI, bytes | None, Any]:
        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        try:
            raw: bytes | None = orch.read(run_id, "block2", "layers", "buildings.json")
        except NotFound:
            raw = None
        except StoreError:
            kept.note_hole("block2's buildings layer: StoreError")
            raw = None
        # hosted, the data cache is off and the point cache sits in the private bucket
        return data_ctx, _aoi_of(site), raw, data_ctx.cache or data_ctx.point_cache

    @app.get("/api/runs/{run_id}/model3d")
    def run_model3d(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """The 3D village view's heights and ground for a stored run: read on request from keyless
        public data and kept, never a step of the run."""
        from gisele.api import model3d as m3

        data_ctx, aoi, raw, cache = _model3d_inputs(run_id)
        from gisele.api.model3d_content import content

        on = _lens_arg(lens) or graph.DEFAULT_LENS
        _, _, registry = services()
        run = registry.get_run(run_id) or {}

        def stored(block: str, layer: str | None) -> dict[str, Any] | None:
            try:
                parts = ("layers", f"{layer}.json") if layer else ("output.json",)
                result: dict[str, Any] = json.loads(_read_block(run_id, block, on, *parts))
                return result
            except HTTPException as e:
                if e.status_code != 404:
                    raise
                return None

        return {
            **content(stored, run.get("params") or {}),
            "heights": m3.heights_view(raw, cache),
            "terrain": m3.terrain_view(run_id, m3.terrain(data_ctx, aoi, raw, cache)),
        }

    # ------------------------------------- the run's map tiles (LAYERS)
    @app.get("/api/runs/{run_id}/map-layers", response_model=None)
    def run_map_layers(
        run_id: str, request: Request, asynchronous: bool = Query(False, alias="async")
    ) -> dict[str, Any] | Response:
        """Every raster layer the run reads, as map tiles with a legend, the sub-pages that switch
        it on, and its source: drawn by the background pass once
        the raster store has landed (`run_tiles`), else drawn once on the first request from the
        stored rasters and stored as the pass stores it. A drawn manifest is served with a cache
        header and its ETag (no computing on page open)."""
        from gisele.api import context_pass as cp
        from gisele.api import raster_store, run_tiles

        orch, _, registry = services()
        if registry.get_run(run_id) is None:
            raise HTTPException(404, "no such run")

        def compute() -> dict[str, Any]:
            if raster_store.manifest(orch.runs, run_id) is None:
                return {
                    "version": run_tiles.VERSION,
                    "status": "unavailable",
                    "note": "the run's rasters are not stored yet",
                    "layers": [],
                }
            body = _tiles_body(run_id)
            # a run whose pass never stored this part: drawn once here and kept as the pass keeps
            # it, so every later request reads it
            cp.keep(orch.runs, run_id, run_tiles.PART, run_tiles.CODE_VERSION, body)
            return body

        got = _context_part(run_id, "tiles", compute, asynchronous)
        if not isinstance(got, dict) or got.get("status") is not None:
            return got  # still computing, or no rasters yet: asked again, never cached
        # a manifest drawn before the feedstock cells gets them here, from the memoised
        # national cuts, so no archive is drawn again and no stored part is written again
        # (Biomass)
        _, data_ctx, _ = services()
        aoi, reach = _feedstock_of(run_id)
        # the wealth layer's source in the index's credit, whatever words it was stored with:
        # replaced as served, so no stored part or cache version moves
        body = run_tiles.credited(run_tiles.with_feedstock(got, data_ctx, aoi, reach))
        return _immutable_json(body, request)

    @app.get("/api/runs/{run_id}/tiles/{name}.pmtiles")
    def run_tile_archive(run_id: str, name: str, request: Request) -> Response:
        """One of the run's tile archives, by HTTP range (MapLibre's pmtiles://)."""
        from gisele.api import run_tiles

        orch, _, _ = services()
        if not run_tiles.NAME.fullmatch(name) or not _TILE_NAME.fullmatch(run_id):
            raise HTTPException(404, "no such tiles")
        key = run_tiles.archive_path(run_id, name)
        try:
            size = orch.runs.size(key)
        except (NotFound, StoreError):
            raise HTTPException(404, "no such tiles") from None
        headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=86400",
            "ETag": f'"{run_id}-{name}-{size}"',
        }
        media = "application/vnd.pmtiles"
        wanted = request.headers.get("range")
        if not wanted:
            return Response(orch.runs.get_bytes(key), media_type=media, headers=headers)
        m = _RANGE.fullmatch(wanted.strip())
        if m is None or m.group(1) == m.group(2) == "":
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        if m.group(1) == "":
            start, end = max(0, size - int(m.group(2))), size - 1
        else:
            start = int(m.group(1))
            end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        if start >= size or end < start:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        body = orch.runs.get_range(key, start, end - start + 1)
        return Response(body, status_code=206, media_type=media, headers=headers)

    @app.get("/api/runs/{run_id}/land-change", response_model=None)
    def run_land_change(
        run_id: str, asynchronous: bool = Query(False, alias="async")
    ) -> dict[str, Any] | Response:
        """The Land cover tab's land use by year, tree cover lost and crops around a stored run's
        site, from keyless public data: computed by the background pass when the run starts
        (`context_pass`), else on request and kept, never a step of the run."""
        return _context_part(run_id, "land_change", lambda: _land_change_body(run_id), asynchronous)

    def _land_change_body(run_id: str) -> dict[str, Any]:
        from gisele.api import landchange as lcv

        _, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        # hosted, the data cache is off and the point cache sits in the private bucket
        cache = data_ctx.cache or data_ctx.point_cache
        return lcv.land_change_view(data_ctx, _aoi_of(site), cache)

    @app.get("/api/runs/{run_id}/model3d/terrain.png")
    def run_model3d_terrain(run_id: str) -> Response:
        """The ground under the view, Terrarium-encoded, true metres."""
        from gisele.api import model3d as m3

        data_ctx, aoi, raw, cache = _model3d_inputs(run_id)
        art = m3.terrain(data_ctx, aoi, raw, cache)
        if not art.available:
            raise HTTPException(404, art.note or "no elevation model here")
        return Response(
            content=m3.terrarium_png(art.payload),
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    # ------------------------------------------------------------
    @app.get("/api/runs/{run_id}/seen", response_model=None)
    def run_seen(
        run_id: str, asynchronous: bool = Query(False, alias="async")
    ) -> dict[str, Any] | Response:
        """Seen and said for a stored run's site: text, photos and news leads from keyless public
        services, read by the background pass when the run starts and stored with it
        (`context_pass`), else on request and kept for the day, never a step of the run."""
        result = _context_part(run_id, "seen", lambda: _seen_body(run_id), asynchronous)
        if (
            asynchronous is True
            and isinstance(result, dict)
            and isinstance(result.get("photos"), dict)
        ):
            photos = result["photos"]
            return {
                **result,
                "photos": {
                    **photos,
                    "source": "Wikimedia Commons",
                    "items": [
                        {**item, "page_url": item.get("link"), "thumbnail_url": item.get("thumb")}
                        for item in photos.get("items") or []
                    ],
                },
            }
        return result

    def _seen_body(run_id: str) -> dict[str, Any]:
        from gisele.api import seen

        _, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        site = registry.get_site(str(run["site_id"]))
        if site is None:
            raise HTTPException(404, "no such site")
        return seen.view(site, _aoi_of(site), data_ctx.cache or data_ctx.point_cache)

    # ------------------------------------------------------------ block 10, the risks
    risk_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def _risks(
        run_id: str,
        lens: str | None,
        edits: dict[str, Any] | None = None,
        closed: list[str] | None = None,
        engine: str | None = None,
    ) -> dict[str, Any]:
        """Block 10: the register and the screen from the run's stored outputs and the hazard
        mirrors, assembled on request (not a step of the run), on the engine the lens's pages read
        (MicroGridsPy's re-cost once it is in), or the one the report gives it."""
        from gisele.api import risks as rk

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        sized_on, read, _ = _engine_readers(run_id, run, on, engine)
        # a layer the store failed to give (not one the run never wrote): the register built from it
        # is not kept
        store_failed: list[str] = []

        def layer(block: str, name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, block, "layers", f"{name}.json"))
            except (NotFound, ValueError):
                return None
            except StoreError:
                store_failed.append(f"{block}/{name}")
                return None
            return out

        params = run["params"]
        if isinstance(params, str):
            params = json.loads(params)
        assumptions = {**dict((params or {}).get("assumptions") or {}), **(edits or {})}
        from gisele.data import minigrids as dm

        mini = dm.minigrids_catalogue(data_ctx.public).current("minigrids", _aoi_of(row).iso3)
        mini_version = (mini.version, mini.checksum) if mini else None
        # the same run, lens, engine, thresholds, closed rows and editions of the sources give the
        # same register: kept for the page, the field plan and the report, which all ask for it. The
        # hazard mirrors' editions are in the key, so a mirror published or replaced builds it again
        key = json.dumps(
            [
                run_id,
                on,
                sized_on,
                assumptions,
                sorted(closed or []),
                mini_version,
                rk.editions(data_ctx, str(_aoi_of(row).iso3 or "")),
            ],
            sort_keys=True,
            default=str,
        )
        with lock:
            hit = risk_cache.get(key)
        if hit is not None:
            return hit
        body = rk.register(data_ctx, _aoi_of(row), read, layer, on, assumptions, closed or [])
        # a register built while the mini-grid list could not be read is not kept, so the next
        # request reads the list again
        from gisele.core.block10.register import MINIGRID_FAILED

        failed = any(
            r.get("id") == "existing_minigrid"
            and str(r.get("evidence") or "").startswith(MINIGRID_FAILED)
            for r in body.get("rows") or []
        )
        # nor one built while a source failed: a WorldCover tile that could not be read, or a
        # layer the store failed to give
        failed = failed or bool(body.get("sources_unread")) or bool(store_failed)
        if failed:  # nor is a field plan or a report built on it
            kept.note_hole("the risk register: a source failed")
        else:
            with lock:
                risk_cache[key] = body
                while len(risk_cache) > 64:
                    risk_cache.popitem(last=False)
        return body

    def _risk_rows(
        run_id: str, lens: str, closed: list[str] | None = None, engine: str | None = None
    ) -> list[dict[str, Any]] | None:
        """The register's rows for the field plan and the report, or None when block 10
        cannot be assembled for this run (it never fails them)."""
        try:
            rows: list[dict[str, Any]] = _risks(run_id, lens, None, closed, engine)["rows"]
        except HTTPException:
            return None
        except Exception as e:
            kept.note_hole(f"the risk register: {type(e).__name__}")
            return None
        return rows

    @app.get("/api/runs/{run_id}/risks")
    def run_risks(
        run_id: str, request: Request, lens: str | None = None, closed: str | None = None
    ) -> Response:
        """The risk register and the E&S screen: the rows sorted by level, the
        screen under four frameworks, the lines proposed for block 8 and the parameters
        for block 9, the map layers. A threshold is edited in place as `?t.<name>=<value>`
        (block 10's parameters); `closed` lists the rows not sent to the field plan."""
        from gisele.core.canonical import canonical_json

        edits: dict[str, Any] = {}
        for k, v in request.query_params.items():
            if k.startswith("t."):
                try:
                    edits[f"block10.{k[2:]}"] = float(v)
                except ValueError:
                    raise HTTPException(400, f"{k} is not a number") from None
        body = _risks(run_id, lens, edits, [c for c in (closed or "").split(",") if c])
        return _json_bytes(canonical_json(body))

    # ------------------------------------------------------------ block 11, the field plan
    def _ugc() -> Any:
        from gisele.api.ugc import Ugc

        orch, _, registry = services()
        with lock:
            if "ugc" not in state:
                u = Ugc(registry.db, orch.runs)
                u.ensure()
                state["ugc"] = u
        return state["ugc"]

    def _context_checks(run_id: str) -> list[dict[str, Any]]:
        """The site context lines' field checks, or none when they cannot be read: they never hold
        up or fail the field plan."""
        from gisele.api import pv_siting as pv
        from gisele.api import site_context as sc

        try:
            body = _site_context_body(run_id)
            if body is None:  # nothing to check yet: a plan without them is sent, not kept
                kept.note_hole("the context lines are not in yet")
            rows = sc.field_checks(body or {})
        except Exception as e:
            kept.note_hole(f"the context lines' field checks: {type(e).__name__}")
            rows = []
        try:
            orch, _, registry = services()
            run = registry.get_run(run_id) or {}
            assumptions = pv.run_params(run).assumptions
            if pv.page(orch.runs, run_id, assumptions).get("status") in PV_PENDING:
                kept.note_hole("the PV layout is not in yet")
            rows = [*rows, *pv.field_checks(orch.runs, run_id, assumptions)]
        except Exception as e:
            kept.note_hole(f"the PV checks: {type(e).__name__}")
        return rows

    def _field(
        run_id: str, q: FieldQuery, engine: str | None = None
    ) -> tuple[dict[str, Any], Any, Any, str]:
        """Block 11: the plan from the run's stored outputs, assembled on request like the report
        (not a step of the run), on the engine the lens's pages read, or the one the report gives
        it."""
        from gisele.api import fieldplan as fpl
        from gisele.api import release
        from gisele.core.block11 import plan as fp

        orch, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        on = _lens_arg(q.lens) or graph.DEFAULT_LENS
        sized_on, read, _ = _engine_readers(run_id, run, on, engine)

        def layer(block: str, name: str) -> dict[str, Any] | None:
            try:
                out: dict[str, Any] = json.loads(orch.read(run_id, block, "layers", f"{name}.json"))
            except NotFound:
                return None
            except (StoreError, ValueError) as e:
                kept.note_hole(f"{block}/{name}: {type(e).__name__}")
                return None
            return out

        try:
            parquet: bytes | None = orch.read(run_id, "block2", "buildings.parquet")
        except (NotFound, StoreError):
            raise HTTPException(409, "block 2's buildings have not landed yet") from None
        inp = fpl.inputs(
            run,
            read,
            fpl.buildings_table(parquet),
            layer,
            on,
            days=q.days,
            team=q.team,
            meeting=q.meeting,
            dropped=[d for d in (q.drop or "").split(",") if d],
            budget_cap=q.budget_cap,
            per_diem=q.per_diem,
            risks=_risk_rows(run_id, on, [c for c in (q.closed or "").split(",") if c], sized_on),
            context_checks=_context_checks(run_id),
        )
        # the granular view until the release: the sampled homes as points (`release.mode`)
        plan = fp.build_plan(inp, home_points=not release.protected())
        return run, plan, inp, sized_on

    @app.get("/api/runs/{run_id}/fieldplan")
    def run_fieldplan(
        run_id: str,
        lens: str | None = None,
        days: int | None = None,
        team: int | None = None,
        meeting: bool = True,
        drop: str | None = None,
        budget_cap: float | None = None,
        per_diem: float | None = None,
        closed: str | None = None,
    ) -> Response:
        """The field verification plan: the ranked items with their two
        numbers, the samples, the lists, the schedule and the budget, the return
        schemas. The days, the team and the dropped items redraw it."""
        from gisele.api import fieldplan as fpl
        from gisele.core.block11 import returns as rt
        from gisele.core.canonical import canonical_json

        q = FieldQuery(
            lens=lens,
            days=days,
            team=team,
            meeting=meeting,
            drop=drop,
            budget_cap=budget_cap,
            per_diem=per_diem,
            closed=closed,
        )
        _, plan, inp, selected = _field(run_id, q)
        body = plan.model_dump(mode="json")
        body["schemas"] = [s.to_json() for s in rt.SCHEMAS.values()]
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        body["swing_bases"] = fpl.swing_bases(plan, inp, selected, on)
        return _json_bytes(canonical_json(body))

    @app.get("/api/runs/{run_id}/fieldplan/forms/{form}.xlsx")
    def fieldplan_form(
        run_id: str, form: str, lang: str = "en", lens: str | None = None
    ) -> Response:
        """A form as an XLSForm workbook for KoboToolbox or ODK, English and Portuguese
        labels, the run's language the default."""
        from gisele.api import fieldplan as fpl
        from gisele.core.block4.productive import load_types

        if form not in fpl.FORMS:
            raise HTTPException(404, "no such form")
        _, plan, inp, _ = _field(run_id, FieldQuery(lens=lens))
        _, data_ctx, _ = services()
        text, _ = adapters.PRODUCTIVE_TYPES.text(data_ctx)
        types = [(t.type_id, t.name) for t in load_types(text).values()]
        data = fpl.xlsx(
            fpl.form_rows(form, plan, inp.offer, types, lang if lang in ("en", "pt") else "en")
        )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{form}-{run_id}.xlsx"'},
        )

    @app.get("/api/runs/{run_id}/fieldplan/points.{fmt}")
    def fieldplan_points(run_id: str, fmt: str, lens: str | None = None) -> Response:
        """The points to visit, as GeoJSON or GPX, a label and a question each. In the release view
        a home is never a point: the sampled homes, and any point at a home, are their 100 m cell,
        with how many homes to visit there and the rule for choosing them. The GeoJSON draws a cell
        as its square and adds every other cell of homes, the GPX gives a cell to visit as its
        centre. Until the release the server serves the granular view, the sampled homes as their
        points (`release.mode`)."""
        from gisele.core.block11 import plan as fp

        _, plan, _, _ = _field(run_id, FieldQuery(lens=lens))
        if fmt == "geojson":
            body, media = (
                json.dumps(fp.geojson(plan.points, plan.home_cells)),
                "application/geo+json",
            )
        elif fmt == "gpx":
            body, media = (
                fp.gpx(plan.points, f"GISEle-L field points {run_id}"),
                "application/gpx+xml",
            )
        else:
            raise HTTPException(404, "geojson or gpx")
        return Response(
            content=body,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="points-{run_id}.{fmt}"'},
        )

    @app.get("/api/runs/{run_id}/fieldplan/templates/{kind}.csv")
    def fieldplan_template(run_id: str, kind: str, lens: str | None = None) -> Response:
        """The empty CSV of a return schema; the price sheet comes filled with the lines
        on defaults and the model's values."""
        from gisele.core.block11 import returns as rt

        if kind not in rt.SCHEMAS:
            raise HTTPException(404, "no such kind")
        body = rt.template(kind)
        if kind == "price_quotes":
            _, plan, _, _ = _field(run_id, FieldQuery(lens=lens))
            body = (
                "line_id,value,unit,currency,supplier,item,model_value_usd,share_of_capex\n"
                + "".join(
                    f'{p.line_id},,{p.unit},,,"{p.item}",{_blank(p.model_value)},'
                    f"{_blank(p.share_of_capex)}\n"
                    for p in plan.prices
                )
            )
        return Response(
            content=body,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{kind}-{run_id}.csv"'},
        )

    def _blank(v: float | None) -> str:
        return "" if v is None else f"{v:g}"

    def _site_hash_of(run: dict[str, Any]) -> str:
        from gisele.core.geometry import site_hash

        _, _, registry = services()
        row = registry.get_site(str(run["site_id"]))
        if row is None:
            raise HTTPException(404, "no such site")
        return site_hash(_aoi_of(row).shape())

    def _known(run_id: str, kind: str) -> dict[str, list[str]]:
        """The ids an upload's columns must come from: the run's cells of homes, the cost
        catalogue's lines, block 4's types."""
        from gisele.api import fieldplan as fpl
        from gisele.core.block4.productive import load_types
        from gisele.core.costs import parse_catalogue

        orch, data_ctx, registry = services()
        if kind == "household_survey":
            run = registry.get_run(run_id)
            try:
                rows = fpl.buildings_table(orch.read(run_id, "block2", "buildings.parquet"))
            except (NotFound, StoreError):
                return {}
            # A household answer names its home's 100 m cell, never its building
            return {"cell_id": list(fpl.run_cells(run or {}, rows))}
        if kind == "price_quotes":
            text, _ = adapters.COST_CATALOGUE.text(data_ctx)
            return {"line_id": list(parse_catalogue(text))}
        if kind == "business_survey":
            text, _ = adapters.PRODUCTIVE_TYPES.text(data_ctx)
            return {"type_id": list(load_types(text))}
        return {}

    @app.post("/api/runs/{run_id}/fieldplan/uploads")
    def fieldplan_upload(run_id: str, body: FieldUpload) -> dict[str, Any]:
        """A return file: validated against its schema, and, when it passes, stored as a
        `ugc.uploads` row with the file under `ugc/`. A file that fails is not stored; the problems
        come back with their row and column."""
        from gisele.core.block11 import returns as rt

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        v = rt.validate(body.kind, body.text, _known(run_id, body.kind))
        out: dict[str, Any] = {"validation": v.model_dump(mode="json"), "upload": None}
        if v.ok:
            out["upload"] = _ugc().add_upload(
                _site_hash_of(run),
                body.kind,
                body.filename or f"{body.kind}.csv",
                body.text.encode(),
                rt.SCHEMA_VERSION,
                (body.who or "").strip()[:80] or None,
                run_id,
                v.rows,
                v.summary,
            )
        return out

    @app.get("/api/runs/{run_id}/fieldplan/uploads")
    def fieldplan_uploads(run_id: str) -> dict[str, Any]:
        """The site's field returns, whichever run they came in on."""
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        return {"uploads": _ugc().list_uploads(_site_hash_of(run))}

    @app.get("/api/runs/{run_id}/fieldplan/return-cells")
    def fieldplan_return_cells(run_id: str) -> dict[str, Any]:
        """Accepted household responses counted at the field plan's 100 m cell resolution."""
        from gisele.api import fieldplan as fpl

        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        known = _known(run_id, "household_survey")
        if "cell_id" not in known:
            raise HTTPException(409, "block 2's buildings have not landed yet")
        ugc = _ugc()
        return fpl.return_cells(
            set(known["cell_id"]), ugc.list_uploads(_site_hash_of(run)), ugc.read_upload
        )

    @app.post("/api/runs/{run_id}/fieldplan/rerun")
    def fieldplan_rerun(run_id: str, body: FieldRerun) -> dict[str, Any]:
        """Re-run with the field values in the override slots: the household survey into block 3,
        the businesses into block 4, the prices into block 8. The new run's `field_of` names this
        one, so the desk-against-field table can pair them."""
        from gisele.api import fieldplan as fpl
        from gisele.core.block11 import returns as rt
        from gisele.core.costs import parse_catalogue, parse_quotes

        orch, data_ctx, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        shash = _site_hash_of(run)
        ug = _ugc()
        loaded: list[tuple[str, rt.Validation]] = []
        for uid in body.upload_ids:
            row = ug.get_upload(uid)
            data = ug.read_upload(uid)
            if row is None or data is None or row["site_hash"] != shash:
                raise HTTPException(404, f"no such upload for this site: {uid}")
            loaded.append((str(row["kind"]), rt.validate(str(row["kind"]), data.decode(), {})))
        iso3 = (registry.get_site(str(run["site_id"])) or {}).get("iso3")
        country, _ = adapters.COUNTRY_TABLE.row(None, str(iso3 or ""))
        country = country or {}
        cat_text, _ = adapters.COST_CATALOGUE.text(data_ctx)

        def quotes(text: str) -> dict[str, Any]:
            edits, _ = parse_quotes(
                text,
                parse_catalogue(cat_text),
                currency=country.get("currency") or None,
                fx_per_usd=float(country["fx_per_usd"]) if country.get("fx_per_usd") else None,
            )
            return edits

        params = run["params"]
        if isinstance(params, str):
            params = json.loads(params)
        cells: dict[str, list[str]] | None = None
        if any(kind == "household_survey" for kind, _ in loaded):
            # A household answer goes to a home in its cell, the plan's sampled ones first
            try:
                rows = fpl.buildings_table(orch.read(run_id, "block2", "buildings.parquet"))
            except (NotFound, StoreError):
                raise HTTPException(409, "block 2's buildings have not landed yet") from None
            cells = fpl.run_cells(run, rows)
        new, applied = fpl.rerun_params(params or {}, loaded, quotes, cells)
        # the link back to the desk run, kept with the field run on the server (v3
        # corrections 8c): the desk-against-field table pairs them from any browser
        new["field_of"] = run_id
        started = _start_run(
            RunRequest(site_id=str(run["site_id"]), params=derived_params(RunParams(**new)))
        )
        started["applied"] = applied
        started["desk_run"] = run_id
        return started

    # -------------------------------------------------------
    # the store of edits and its routes; a run keeps a snapshot of it. Edits are the site's, keyed
    # by its polygon's hash, and their author's: until sign-in a request sees, changes and deletes
    # only the features under its own `who`.
    def _edit_site(site_id: str) -> tuple[dict[str, Any], AOI, str]:
        from gisele.core.geometry import site_hash

        _, _, registry = services()
        row = registry.get_site(site_id)
        if row is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(row)
        return row, aoi, site_hash(aoi.shape())

    def _site_building_ids(site_id: str) -> set[str] | None:
        """The site's building ids from its newest run that holds block 2's buildings
        (ids come from the footprint table, so every run of the site has the same)."""
        from gisele.api import fieldplan as fpl

        orch, _, registry = services()
        for rid in registry.site_runs(site_id):
            try:
                rows = fpl.buildings_table(orch.read(rid, "block2", "buildings.parquet"))
            except (NotFound, StoreError):
                continue
            return {str(r["id"]) for r in rows}
        return None

    def _refuse(problems: list[Any]) -> HTTPException:
        """A 422 in FastAPI's own shape, each problem at the field it names."""
        return HTTPException(
            422,
            [
                {"loc": ["body", *p.field.split(".")], "msg": p.message, "type": "value_error"}
                for p in problems
            ],
        )

    def _checked(
        site_id: str,
        aoi: AOI,
        kind: str,
        geometry: dict[str, Any] | None,
        properties: dict[str, Any] | None,
        who: str | None,
    ) -> dict[str, Any]:
        from gisele.core import edits

        ids = _site_building_ids(site_id) if kind == "building_removed" else None
        out, problems = edits.check(kind, geometry, properties, who, aoi.shape(), aoi.crs, ids)
        if problems:
            raise _refuse(problems)
        return out

    @app.get("/api/sites/{site_id}/features")
    def site_features_list(site_id: str, who: str | None = None) -> dict[str, Any]:
        """The site's edits under this `who`; none without one."""
        _, _, shash = _edit_site(site_id)
        w = (who or "").strip()
        return {"features": _ugc().list_features(shash, w) if w else []}

    @app.post("/api/sites/{site_id}/features")
    def site_features_add(site_id: str, body: FeatureIn) -> dict[str, Any]:
        """An edit, checked against its kind (geometry type, within 1 km of the site
        polygon, its properties, a `who`) and stored; a refusal names each field."""
        from gisele.core.edits import MAX_FEATURES

        _, aoi, shash = _edit_site(site_id)
        f = _checked(site_id, aoi, body.kind, body.geometry, body.properties, body.who)
        if _ugc().count_features(shash, f["who"]) >= MAX_FEATURES:
            raise HTTPException(
                422,
                [
                    {
                        "loc": ["body"],
                        "msg": f"at most {MAX_FEATURES} edits per author on a site: "
                        "delete one before adding another",
                        "type": "value_error",
                    }
                ],
            )
        return {
            "feature": _ugc().add_feature(
                shash, f["kind"], f["geometry"], f["properties"], f["who"]
            )
        }

    @app.patch("/api/sites/{site_id}/features/{feature_id}")
    def site_features_change(site_id: str, feature_id: str, body: FeaturePatch) -> dict[str, Any]:
        """A new geometry or new properties for one of this `who`'s edits, checked as a
        new edit is."""
        _, aoi, shash = _edit_site(site_id)
        w = (body.who or "").strip()
        old = _ugc().get_feature(feature_id, w) if w else None
        if old is None or old["site_hash"] != shash:
            raise HTTPException(404, "no such feature of yours on this site")
        geometry = body.geometry if body.geometry is not None else old["geometry"]
        properties = body.properties if body.properties is not None else old["properties"]
        f = _checked(site_id, aoi, str(old["kind"]), geometry, properties, w)
        return {"feature": _ugc().update_feature(feature_id, w, f["geometry"], f["properties"])}

    @app.delete("/api/sites/{site_id}/features/{feature_id}")
    def site_features_delete(
        site_id: str, feature_id: str, who: str | None = None
    ) -> dict[str, Any]:
        """A soft delete of one of this `who`'s edits; the wipe removes it for good."""
        _, _, shash = _edit_site(site_id)
        w = (who or "").strip()
        old = _ugc().get_feature(feature_id, w) if w else None
        if old is None or old["site_hash"] != shash or not _ugc().delete_feature(feature_id, w):
            raise HTTPException(404, "no such feature of yours on this site")
        return {"deleted": feature_id}

    @app.get("/api/runs/{run_id}/fieldplan/compare")
    def fieldplan_compare(run_id: str, field: str) -> dict[str, Any]:
        """Desk against field (validation plan s7): every headline of the verdict under each lens,
        the desk run's beside the field run's, paired by the figure's key within the lens and named
        by its quantity."""
        desk, fld = _verdict(run_id), _verdict(field)
        rows = []
        for lens_name, dl in (desk.get("lenses") or {}).items():
            fl = (fld.get("lenses") or {}).get(lens_name) or {}
            fig_f = {f["key"]: f for f in fl.get("figures") or [] if f.get("key")}
            for f in dl.get("figures") or []:
                k = f.get("key")
                g = fig_f.get(k) or {} if k else {}
                a, b = f.get("value"), g.get("value")
                diff = b - a if isinstance(a, int | float) and isinstance(b, int | float) else None
                rows.append(
                    {
                        "lens": lens_name,
                        "key": k,
                        "figure": f.get("quantity") or k,
                        "unit": f.get("unit"),
                        "desk": a,
                        "field": b,
                        "difference": diff,
                    }
                )
        return {"desk_run": run_id, "field_run": field, "rows": rows}

    # ------------------------------------------------------------- batches (block 13)
    _batch_tables: dict[str, dict[str, Any]] = {}

    def _batch_doc(batch_id: str, name: str) -> dict[str, Any] | None:
        orch, _, _ = services()
        try:
            doc: dict[str, Any] = json.loads(orch.runs.get_bytes(layout.batch_file(batch_id, name)))
        except (NotFound, StoreError, ValueError):
            return None
        return doc

    def _batch_table(batch_id: str) -> dict[str, Any]:
        """A batch's portfolio table: one row per site of its plan, from its
        log and its runs. Built from the stored runs, in parallel; once every site is final
        it is kept, in memory and in the bucket, so the next page reads one object."""
        from concurrent.futures import ThreadPoolExecutor

        from gisele.api import portfolio as pf

        orch, data_ctx, registry = services()
        log = _batch_doc(batch_id, "log.json") or {}
        runs = registry.batch_runs(batch_id)
        # the log's last write, and the registry's, so a batch run without the script's
        # log is built again when its runs move on
        last = max((str(r.get("updated_at") or "") for r in runs), default="")
        stamp = f"{log.get('updated_at') or ''}|{last}|{len(runs)}"
        hit = _batch_tables.get(batch_id)
        if hit is not None and hit.get("log_updated_at") == stamp:
            return hit
        kept = _batch_doc(batch_id, pf.TABLE_FILE)
        if (
            kept is not None
            and kept.get("log_updated_at") == stamp
            and kept.get("version") == pf.VERSION
        ):
            _batch_tables[batch_id] = kept
            return kept
        plan = _batch_doc(batch_id, "manifest.json")
        if plan is None and not runs:
            raise HTTPException(404, "no such batch")
        sites = (plan or {}).get("sites") or pf.sites_from_runs(runs)
        by_n = {str(e.get("n")): e for e in log.get("sites") or []}
        iso3 = (plan or {}).get("iso3") or next(
            (r.get("iso3") for r in runs if r.get("iso3")), None
        )
        threshold = pf.threshold_default(iso3)
        # the country's dated grid plans, read once for the batch
        from gisele.core import grid_planned as cg
        from gisele.data import grid_planned as gp

        try:
            plans = gp.fetch(data_ctx, str(iso3)) if iso3 else None
        except Exception:  # a missing layer leaves the columns empty
            plans = None

        def planned_of(site_id: Any) -> tuple[float | None, str] | None:
            if plans is None or not site_id:
                return None
            try:
                stored = registry.get_site(str(site_id))
                return cg.nearest(cg.distances(_aoi_of(stored), plans)) if stored else None
            except Exception:  # an unreadable outline leaves them empty
                return None

        # each run's commit, as the registry has it
        shas = {str(r.get("run_id")): r.get("git_sha") for r in runs}

        def sha_of(rid: Any) -> str | None:
            if not rid:
                return None
            if str(rid) in shas:
                return shas[str(rid)]
            got = registry.get_run(str(rid))  # a run its chain continued in outside the batch
            return None if got is None else got.get("git_sha")

        def one(
            site: dict[str, Any],
        ) -> tuple[dict[str, Any], tuple[str, dict[str, Any]] | None]:
            entry = by_n.get(str(site.get("n"))) or pf.entry_from_runs(site, runs)
            rid = (entry or {}).get("run_id")
            view = None
            # the stored steps the view reads; the row adds its own, and reads the indexes of those
            # steps alone, in parallel, for its step versions
            seen: list[str] = []
            if rid and (entry or {}).get("status") == "done":
                try:
                    view = _verdict(str(rid), seen)
                except HTTPException:
                    view = None

            def read(step: str) -> dict[str, Any] | None:
                if not rid:
                    return None
                try:
                    return dict(json.loads(orch.read(str(rid), step, "output.json")))
                except (NotFound, StoreError, ValueError):
                    return None

            planned = planned_of((entry or {}).get("site_id"))
            row = pf.row(
                site,
                entry,
                view,
                read,
                threshold["value"],
                planned,
                code_sha=sha_of(rid),
                indexes=_indexes(str(rid)) if rid else None,
                steps=seen,
            )
            # the site's cash paths for the portfolio SPV, from a site its row counts as done (a
            # polygon with no buildings is a failure there)
            paths = pf.spv_paths(read) if row.get("status") == "done" else None
            return row, (str((entry or {}).get("site_id")), paths) if paths else None

        with ThreadPoolExecutor(max_workers=16) as pool:
            done = list(pool.map(one, sites))
        rows = [r for r, _ in done]
        spv = pf.spv_of([p for _, p in done if p is not None])
        table = {
            "batch_id": batch_id,
            "version": pf.VERSION,
            "log_updated_at": stamp,
            # the batch's country, as its threshold reads it
            "iso3": iso3,
            "plan": {k: v for k, v in (plan or {}).items() if k != "sites"},
            "summary": log.get("summary"),
            "threshold": threshold,
            "references": pf.references(),
            "columns": pf.columns(),
            "rows": rows,
            # only when a site took the portfolio structure, so a batch that left it has the table
            # it had
            **({} if spv is None else {"spv": spv}),
        }
        final = bool(rows) and all(r.get("status") in pf.FINAL for r in rows)
        if final:
            _batch_tables[batch_id] = table
            with contextlib.suppress(Exception):
                orch.runs.put_bytes(
                    layout.batch_file(batch_id, pf.TABLE_FILE),
                    json.dumps(table, default=str).encode(),
                )
        return table

    @app.get("/api/batches")
    def list_batches() -> dict[str, Any]:
        """Block 13's batches, newest first, with their runs by status. Their sites and runs never
        show among the saved studies."""
        _, _, registry = services()
        return {"batches": registry.list_batches()}

    @app.get("/api/batches/{batch_id}")
    def batch_table(batch_id: str) -> Response:
        """A batch's portfolio table: a row per site, its run's figures under each lens, the
        clearing threshold (none on record for Mozambique) and the two reference lines, tagged R."""
        if not re.fullmatch(r"b_[0-9a-z_]{6,60}", batch_id):
            raise HTTPException(404, "no such batch")
        table = _batch_table(batch_id)
        # the coverage line: read at each answer, never kept with the table, so a country's new
        # mirror shows the next time the page asks
        cov = _coverage(ax.iso3_of(table))
        return _json_bytes(json.dumps({**table, "coverage": cov}, default=str).encode())

    def _coverage(iso3: str | None) -> dict[str, Any] | None:
        if not iso3:
            return None
        _, data_ctx, _ = services()
        return ax.coverage(iso3, ax.inputs_of(iso3, data_ctx.entry))

    def _across(batches: str | None, lens: str, threshold: float | None) -> dict[str, Any]:
        """The countries side by side and the pooled curve, from each named batch's table (default:
        each country's newest batch the script drew)."""
        from concurrent.futures import ThreadPoolExecutor

        if lens not in ("planner", "investor"):
            raise HTTPException(400, "lens is planner or investor")
        _, data_ctx, registry = services()
        ids = (
            [b for b in (batches or "").split(",") if b]
            if batches
            else ax.country_batches(registry.list_batches())
        )
        if not ids:
            raise HTTPException(404, "no country batch")
        if len(ids) > 12 or len(set(ids)) != len(ids):
            raise HTTPException(400, "up to 12 different batches")
        for b in ids:
            if not re.fullmatch(r"b_[0-9a-z_]{6,60}", b):
                raise HTTPException(404, f"no such batch {b}")
        with ThreadPoolExecutor(max_workers=6) as pool:
            tables = list(pool.map(_batch_table, ids))
        has: dict[str | None, dict[str, bool]] = {}

        def has_of(iso3: str | None) -> dict[str, bool]:
            if iso3 not in has:
                has[iso3] = ax.inputs_of(iso3, data_ctx.entry) if iso3 else {}
            return has[iso3]

        return ax.across(tables, has_of, lens, threshold)

    @app.get("/api/across")
    def across_view(
        batches: str | None = None, lens: str = "planner", threshold: float | None = None
    ) -> Response:
        """The countries side by side: each country's key as P10, P50 and P90 on both lenses, its
        share clearing against its own threshold (or the user's), the flips and rank correlation
        between the two lenses, the coverage line, and its supply curve, with the pooled curve on
        `lens`. `batches` names them, comma-separated."""
        return _json_bytes(json.dumps(_across(batches, lens, threshold), default=str).encode())

    @app.get("/api/across/schedule.csv")
    def across_schedule(
        batches: str | None = None, lens: str = "planner", threshold: float | None = None
    ) -> Response:
        """The programme's schedule: the pooled curve as rows, site, country, connections, grant per
        connection, need and the cumulative cost."""
        view = _across(batches, lens, threshold)
        return Response(
            ax.schedule_csv(view),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="schedule-{lens}.csv"'},
        )

    @app.get("/api/batches/{batch_id}/portfolio.csv")
    def batch_csv(batch_id: str, threshold: float | None = None) -> Response:
        """The portfolio table as CSV. `threshold` (USD per connection) is the user's
        clearing threshold, in place of the country's default."""
        from gisele.api import portfolio as pf
        from gisele.core import batch as cb

        if not re.fullmatch(r"b_[0-9a-z_]{6,60}", batch_id):
            raise HTTPException(404, "no such batch")
        table = _batch_table(batch_id)
        rows = table["rows"]
        th = dict(table["threshold"])
        if threshold is not None:
            th = {
                **th,
                "value": threshold,
                "tag": "user",
                "label": f"USD {threshold:,.0f} per connection (user)",
            }
            rows = [
                {
                    **r,
                    **{
                        f"clears@{lens}": cb.clears(pf.row_figure(r, lens), threshold)
                        if r.get("status") == "done"
                        else None
                        for lens in pf.LENSES
                    },
                }
                for r in rows
            ]
        return Response(
            pf.to_csv(rows, th),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="portfolio-{batch_id}.csv"'},
        )

    def _zip_fetch(run_id: str, lens: str) -> tuple[bytes, bytes]:
        """A ranked site's report for the zip: the Report tab's page and its PDF, as a copy to hand
        out, the households only in cells on its maps, in the release view; the preview's page until
        the release (`release.mode`)."""
        from gisele.api import release
        from gisele.api import report as rp

        _, page = _report(run_id, lens, distributed=release.protected())
        # the zip's page has no screen overlay, so no map to draw: it stays the page it was
        return rp.MAP_ATTR.sub("", page).encode(), rp.render_pdf(page)

    def zip_build(
        batch_id: str, lens: str, top: int, threshold: float | None, key: str | None = None
    ) -> dict[str, Any]:
        """Build and keep a batch's portfolio zip, the job's whole work."""
        from gisele.api import portfolio_zip as pz

        orch, _, registry = services()
        # each site's name as the registry holds it now, the one its report's cover reads, in
        # the comparison, the spreadsheet, the CSV and the folders too (zip format 11)
        table = pz.with_names(_batch_table(batch_id), registry.batch_names(batch_id))
        return pz.run(orch.runs, table, lens, top, threshold, _zip_fetch, key)

    def zip_launch(payload: dict[str, Any]) -> None:
        """On a thread of its own, so the API never prints twenty PDFs while it answers
        the map."""
        threading.Thread(target=zip_build, kwargs=payload, daemon=True).start()

    app.state.zip_fetch = _zip_fetch
    app.state.zip_build = zip_build
    app.state.zip_launch = zip_launch

    def _zip_args(batch_id: str, lens: str, key: str | None = None) -> None:
        from gisele.api import portfolio as pf

        if not re.fullmatch(r"b_[0-9a-z_]{6,60}", batch_id):
            raise HTTPException(404, "no such batch")
        if lens not in pf.LENSES:
            raise HTTPException(422, f"lens must be one of {', '.join(pf.LENSES)}")
        if key is not None and not re.fullmatch(r"[0-9a-f]{16}", key):
            raise HTTPException(404, "no such report")

    @app.post("/api/batches/{batch_id}/report")
    def batch_report_start(
        batch_id: str, lens: str = "planner", top: int | None = None, threshold: float | None = None
    ) -> dict[str, Any]:
        """Ask for the portfolio report as a zip: the comparison report, the spreadsheet and the top
        N sites' own reports. Answers the kept zip's status when one was built from the same table,
        lens, N and threshold, or the running job's, or starts the job. Poll the status, then
        download."""
        from gisele.api import portfolio_zip as pz

        _zip_args(batch_id, lens)
        table = _batch_table(batch_id)
        n = pz.clamp_top(top)
        orch, _, registry = services()
        # the names as the registry holds them now, so a renamed site is drawn again
        k = pz.key(table, lens, n, threshold, registry.batch_names(batch_id))
        doc = pz.read_status(orch.runs, batch_id, k)
        if doc is not None:
            if doc.get("status") == "done" and orch.runs.exists(pz.zip_path(batch_id, k)):
                return doc
            if doc.get("status") in ("queued", "building") and not pz.stale(doc):
                return doc
        doc = {
            "batch_id": batch_id,
            "lens": lens,
            "top": n,
            "threshold": threshold,
            "status": "queued",
            "done": 0,
            "of": None,
        }
        pz.write_status(orch.runs, batch_id, k, doc)
        app.state.zip_launch(
            {"batch_id": batch_id, "lens": lens, "top": n, "threshold": threshold, "key": k}
        )
        return pz.read_status(orch.runs, batch_id, k) or {**doc, "key": k}

    @app.get("/api/batches/{batch_id}/report/{key}")
    def batch_report_status(batch_id: str, key: str) -> dict[str, Any]:
        """A portfolio zip's status: queued, building (sites done of N), done or failed."""
        from gisele.api import portfolio_zip as pz

        _zip_args(batch_id, "planner", key)
        orch, _, _ = services()
        doc = pz.read_status(orch.runs, batch_id, key)
        if doc is None:
            raise HTTPException(404, "no such report")
        if pz.stale(doc):
            doc = {**doc, "status": "failed", "error": "the job stopped answering"}
        return doc

    @app.get("/api/batches/{batch_id}/report/{key}/download")
    def batch_report_download(batch_id: str, key: str) -> Response:
        """The kept portfolio zip."""
        from gisele.api import portfolio_zip as pz

        _zip_args(batch_id, "planner", key)
        orch, _, _ = services()
        doc = pz.read_status(orch.runs, batch_id, key) or {}
        try:
            data = orch.runs.get_bytes(pz.zip_path(batch_id, key))
        except (NotFound, StoreError) as exc:
            raise HTTPException(404, "the report is not built yet") from exc
        name = f"portfolio-{batch_id}-{doc.get('lens') or 'report'}-top{doc.get('top') or ''}.zip"
        return Response(
            # the wealth index's credit as a file in the zip
            content=rwi_credit.with_zip_note(data),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/runs/{run_id}/verdict")
    def run_verdict(run_id: str) -> dict[str, Any]:
        """The verdict's figures under each lens as the report reads them (the
        preview-first design): MicroGridsPy's when its sizing is done, the preview's
        until then, each with its engine and the note the verdict page carries."""
        return _verdict(run_id)

    @app.get("/api/runs/{run_id}/business/capital-gap-swings")
    def capital_gap_swings(run_id: str, lens: str | None = None) -> dict[str, Any]:
        """Tested capital-gap swings and their connection basis, for What moves it."""
        on = _lens_arg(lens) or graph.DEFAULT_LENS
        _, _, registry = services()
        run = registry.get_run(run_id)
        if run is None:
            raise HTTPException(404, "no such run")
        engine, read, _ = _engine_readers(run_id, run, on)
        block = read(graph.branch_name("block9", on)) or read("block9") or {}
        rows = []
        for row in block.get("tornado") or []:
            lo = row.get("capital_gap_low_usd")
            hi = row.get("capital_gap_high_usd")
            rows.append(
                {
                    "parameter": row.get("parameter"),
                    "range": row.get("range"),
                    "low": lo,
                    "high": hi,
                    "swing": round(abs(hi - lo), 2) if lo is not None and hi is not None else None,
                }
            )
        largest = max(
            (row for row in rows if row["swing"] is not None),
            key=lambda row: float(row["swing"]),
            default=None,
        )
        return {
            "lens": on,
            "engine": engine,
            "status": "available" if largest is not None else "unavailable",
            "unit": "USD/connection",
            "basis": "capital grant as spent in real USD, divided by each case's connections "
            "in year five or the last modeled year if shorter, irrigation points left out "
            "",
            "denominator_source": "block9.cashflow.gap_split, Demand.counted()",
            "source": {
                "parameter": "block9.tornado.parameter",
                "range": "block9.tornado.range",
                "low": "block9.tornado.capital_gap_low_usd",
                "high": "block9.tornado.capital_gap_high_usd",
                "swing": "absolute difference of the two saved capital-gap endpoints",
            },
            "rows": rows,
            "largest": largest,
        }

    @app.get("/api/runs/{run_id}/verdict.csv")
    def export_verdict(run_id: str) -> Response:
        """The verdict's figures as CSV, a row per figure and lens; every row names its
        sizing, "preview sizing, MicroGridsPy pending" when exported before it is done."""
        from gisele.api import verdict as vd

        return Response(
            content=_credit_line(run_id) + vd.to_csv(_verdict(run_id)),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="verdict-{run_id}.csv"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/runs/{run_id}/assumptions")
    def import_run_assumptions(run_id: str, body: ImportRequest) -> dict[str, Any]:
        """The full CSV back onto this run: ids and units checked, the values applied, the new run
        started. Returns its key, whether it is this very run (the file unchanged), the inputs that
        changed and the steps the graph says re-run. A file with errors starts nothing."""
        from gisele.api import assumptions as asm

        orch, _, registry = services()
        params, run, rows = _assumption_rows(run_id, _lens_arg(body.lens))
        try:
            new, changed, errors = asm.apply_full(body.text, params, rows)
        except ValidationError as exc:
            raise HTTPException(
                422, detail=exc.errors(include_context=False, include_input=False)
            ) from None
        site = registry.get_site(run["site_id"])
        if site is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(site)
        key = orch.run_key(aoi, new, orch.catalogue_digest(aoi))
        out: dict[str, Any] = {
            "run_key": key,
            "same_run_key": is_run_key(key, run),
            "changed": changed,
            "recompute": asm.recompute(changed, asm.run_engine(new)),
            "errors": errors,
            "params": new.model_dump(mode="json"),
        }
        if body.start and not errors:
            started = _start_run(RunRequest(site_id=str(run["site_id"]), params=new))
            out.update(started)
        return out

    @app.get("/api/runs/{run_id}/sensitivities/{name}")
    def sensitivity_run(run_id: str, name: str) -> dict[str, Any]:
        """A named sensitivity that is a run of its own (the verdict with the served buildings
        excluded, the served rule's switch off): the edit it makes and the finished run that holds
        it, if one was run. It never starts one; the page does, on request, with these
        parameters."""
        from gisele.core.block2 import served_rule as srule

        if name != srule.SENSITIVITY:
            raise HTTPException(404, "no such sensitivity")
        orch, _, registry = services()
        params, run = _run_params(run_id)
        edit = {"block2.whole_community_unelectrified": srule.OFF}
        new = params.model_copy(update={"assumptions": {**params.assumptions, **edit}})
        site = registry.get_site(run["site_id"])
        if site is None:
            raise HTTPException(404, "no such site")
        aoi = _aoi_of(site)
        key = orch.run_key(aoi, new, orch.catalogue_digest(aoi))
        return {
            "name": name,
            "edits": edit,
            "this_run": is_run_key(key, run),
            "run_id": run_id if is_run_key(key, run) else registry.find_done_run(key),
            "params": new.model_dump(mode="json"),
        }

    @app.post("/api/assumptions/import")
    def import_assumptions(body: QuotesRequest) -> dict[str, Any]:
        """An assumption set's CSV back to run parameters (key, value, unit, source); lines it
        refuses come back with their number."""
        from gisele.api import assumptions as asm

        return asm.import_set(body.text)

    @app.get("/api/graph")
    def run_graph(income_feedback: bool = False) -> dict[str, Any]:
        """The run's declared graph: every step with its version, what it waits for, the inputs it
        reads and the axes it varies on, for the run map."""
        from gisele.core import graph

        return graph.export(income_feedback=income_feedback)

    @app.get("/api/runs/{run_id}/profile.csv")
    def profile_csv(run_id: str, bundle: str = "central", year: int = 1) -> Response:
        import pyarrow as pa
        import pyarrow.csv as pacsv
        import pyarrow.parquet as pq

        from gisele.core.block3.income import enabled

        orch, _, registry = services()
        run = registry.get_run(run_id) or {}
        raw = run.get("params") or {}
        params = json.loads(raw) if isinstance(raw, str) else raw
        step = "block3_income" if enabled(params.get("assumptions") or {}) else "block3"
        try:
            data = orch.read(run_id, step, "profile_8760.parquet")
        except (NotFound, StoreError):
            raise HTTPException(404, "not ready or not found") from None
        table = pq.read_table(pa.BufferReader(data))
        mask = pa.compute.and_(
            pa.compute.equal(table["bundle"], bundle), pa.compute.equal(table["year"], year)
        )
        sink = io.BytesIO()
        pacsv.write_csv(table.filter(mask), sink)
        return Response(content=sink.getvalue(), media_type="text/csv")

    # the web app, when built into the package (SPA: unknown paths serve index.html)
    if STATIC.exists():

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> Response:
            if path == "api" or path.startswith("api/"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            target = (STATIC / path).resolve()
            if path and target.is_file() and target.is_relative_to(STATIC.resolve()):
                return FileResponse(target, headers=asset_headers(path))
            index = STATIC / "index.html"
            if index.exists():
                return FileResponse(index, headers={"Cache-Control": "no-cache"})
            return JSONResponse({"detail": "web app not built"}, status_code=404)

    app.state.services = services
    return app


__all__ = ["create_app", "json"]
