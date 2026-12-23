"""Runs: block specs, the orchestrator, and the block runners.

Compute ahead of the user: when a site is fixed, every
block subscribed to the `site_fixed` event starts at once. Each block waits only
for its own dependencies, so blocks 1 and 2 run side by side while the data they
share is fetched in parallel, and block 3 starts the moment block 2 lands. Later
blocks attach to the same hook with `Orchestrator.register` (and a remote
backend for heavy ones).

Caching: a run's key is sha256 of the AOI hash, the parameters, the catalogue snapshot and the code
version; a repeated identical request returns the earlier run at once. Each block also has its own
key, so a new offer re-runs block 3 only.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import logging
import math
import os
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from pydantic import (
    BaseModel,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from gisele.api import graph_inputs, range_process, step_versions
from gisele.api.registry import Registry, now
from gisele.api.sitedata import SiteData
from gisele.core import canonical, graph
from gisele.core import features as map_features
from gisele.core.amda import amda_region
from gisele.core.block0.site import SiteCard
from gisele.core.block2.twin import Override
from gisele.core.block3 import model as m3
from gisele.core.block3 import profiles as prof
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.block4.anchor import Anchor
from gisele.core.block4.productive import SurveyedBusiness
from gisele.core.block6.supply import FloorInputs, SupplyConfig
from gisele.core.geojson import Layer, layer_bytes
from gisele.core.params import resolve, values, with_defaults
from gisele.core.pins import Pin, productive_pins, public_pins
from gisele.core.types import AOI, FeatureSet, Tag, Value
from gisele.core.version import CODE_VERSION, git_sha
from gisele.data import geoparquet, layout, scope
from gisele.data.adapters import DataContext
from gisele.data.storage import NotFound, ObjectStore, StoreError

# what a batch run does by itself: a move of the power house, the loop re-run on MicroGridsPy
BATCH_LOG = logging.getLogger("gisele.batch")

BLOCK_TITLES = {
    "block1": "Context",
    "block2": "Community",
    "block3": "Demand",
    "block4": "Productive use",
    "block5": "Site and resource",
    "block6_preview": "Supply preview",
    "block6": "Supply",
    "block7": "Network",
    "block8": "Costs",
    "block9": "Business model",
    "affordability": "Affordability loop",
}


class RunParams(BaseModel):
    # the author's snapshot. No author label is kept: it is the only thing scoping the edit routes
    # until sign-in, and a run's params go to anyone with its link
    features: tuple[map_features.Feature, ...] = ()

    @model_validator(mode="after")
    def _feature_order(self) -> RunParams:
        self.features = tuple(sorted(self.features, key=lambda f: f.id))
        if len({f.id for f in self.features}) != len(self.features):
            raise ValueError("duplicate feature ids")
        return self

    @model_serializer(mode="wrap")
    def _snapshot_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        out: dict[str, Any] = handler(self)
        if not self.features:
            out.pop("features", None)
        # and a run the plot-PV loop does not continue as before it
        if self.plot_fit is None:
            out.pop("plot_fit", None)
        return out

    as_of_year: int | None = None
    offer: m3.Offer | None = None
    bundles: tuple[str, ...] = ("central",)
    overrides: dict[str, Override] = Field(default_factory=dict)
    pinned: dict[str, bool] = Field(default_factory=dict)
    draws: int = 200
    seed: int = 20260924
    # User edits of any block parameter, "<block>.<name>": value (the Assumptions drawer), anchor
    # loads, and the power-house point dragged on the map or a lower-ranked plot picked (both read
    # by block 7 onward only)
    assumptions: dict[str, Any] = Field(default_factory=dict)
    anchors: tuple[Anchor, ...] = ()
    survey: tuple[SurveyedBusiness, ...] = ()  # block 4's override slot (measured)
    # block 3's override slot (measured), from block 11's return path: building id -> the
    # household's answer to "would you connect at this offer"
    households_surveyed: dict[str, bool] = Field(default_factory=dict)
    appliance_financing: bool = False
    # productive use v2 sized into the run: "on" (the default) keeps the productive activities found
    # on the ground and adds the candidates that pass their gates in the strong band; "found_only"
    # and "none" are its sensitivity lines; "off" is block 4 as before v2 (today's numbers)
    productive_v2: Literal["on", "found_only", "none", "off"] = "on"
    root_point: tuple[float, float] | None = None
    plot_rank: int | None = None
    # the power house moved to block 7's recommended plot: the run it came from, the plots and their
    # lifetime network costs; the move's rerun pins `plot_rank` with it, the user's from pages 5 and
    # 8, the orchestrator's in batch mode
    power_house_move: dict[str, Any] | None = None
    # the plots a move already tried, kept when the user resets the power house to block 5's own
    # plot after a move: block 7 never moves it back to one of them
    power_house_tried: tuple[int, ...] = ()
    # a run in batch mode (block 13) has no user to apply a recommended move: the orchestrator
    # applies it by itself; interactive runs never do. Nor to press "re-run loop on MicroGridsPy":
    # when MicroGridsPy's re-cost of the verdict's point turns the loop's outcome, the orchestrator
    # re-runs the site's loop on MicroGridsPy by itself, logged with both outcomes
    batch: bool = False
    supply: SupplyConfig = Field(default_factory=SupplyConfig)
    # facilities the user pins, tagged U with their source: public buildings for block 3, productive
    # loads for block 4; the default run pins nothing
    pins: tuple[Pin, ...] = ()
    mode: Literal["cost_reflective", "fixed_offer"] = "cost_reflective"
    # the engine that sizes the supply: "preview", the default for single sites and batch runs
    # alike, sizes with block 6's LP everywhere, the loop's passes included, and MicroGridsPy sizes
    # and re-costs the loop's final point after the verdict; "mgpy" sizes with MicroGridsPy
    # everywhere, the loop's passes included (the banner's "re-run loop on MicroGridsPy", and a
    # batch run whose outcome MicroGridsPy's re-cost turns); "preview_only" sizes with block 6's LP
    # everywhere and never runs MicroGridsPy, a batch run's default since the cost probe, the sites
    # the batch shortlists for MicroGridsPy excepted
    supply_engine: Literal["preview", "mgpy", "preview_only"] = "preview"
    # the batch run whose loop this run re-runs on MicroGridsPy, and both outcomes per lens; no step
    # reads it, the manifest records it
    loop_rerun: dict[str, Any] | None = None
    # the plot-PV loop's pass (block 5's Study options switch plot_fit_loop): the run it continues,
    # block 6's PV on the larger lens, which block 5 sizes the plot for here, and the plot that did
    # not hold it. Read by block 5 (`run.plot_fit`); left out of every other run's parameters, so
    # their keys are as before
    plot_fit: dict[str, Any] | None = None
    # a field re-run's desk run: the run whose field returns it re-ran with (the
    # return path), so the desk-against-field table pairs them from any browser. No
    # step reads it, and it stays out of the run key: the inputs alone decide a run's reuse
    field_of: str | None = None
    # a full recompute (`fresh`): no finished run is reused and no step is read from the step
    # cache or written to it, and the run is registered under a key of its own, so no other request
    # reuses it. External data caches (the point APIs, the mirrors) are still read: they are inputs,
    # not code. No step reads it, and it stays out of the run key, so every other key is as before
    fresh: bool = False

    @model_validator(mode="after")
    def _catalogue_mode(self) -> RunParams:
        from gisele.core.costs import CATALOGUE_MODES, DEFAULT_CATALOGUE_MODE

        mode = self.assumptions.get("catalogue.mode", DEFAULT_CATALOGUE_MODE)
        if mode not in CATALOGUE_MODES:
            raise ValueError(f"unknown catalogue mode {mode!r}")
        if mode == DEFAULT_CATALOGUE_MODE:
            self.assumptions = {k: v for k, v in self.assumptions.items() if k != "catalogue.mode"}
        # The regional table, kept out of the key at its default
        from gisele.core.costs_regional import DEFAULT_REGIONAL, REGIONAL_CATALOGUES

        regional = self.assumptions.get("catalogue.regional", DEFAULT_REGIONAL)
        if regional not in REGIONAL_CATALOGUES:
            raise ValueError(f"unknown regional catalogue {regional!r}")
        if regional == DEFAULT_REGIONAL:
            self.assumptions = {
                k: v for k, v in self.assumptions.items() if k != "catalogue.regional"
            }
        return self

    @model_validator(mode="after")
    def _appliance_finance(self) -> RunParams:
        from gisele.core.block4.appliance_finance import MODELS, SWITCH, model_of

        model = model_of(self.assumptions)
        if model not in MODELS:
            raise ValueError(f"{SWITCH} must be one of {', '.join(MODELS)}")
        if self.appliance_financing and model != "off":
            raise ValueError(
                f"appliance_financing and {SWITCH} cannot both be on (D_uptake row 6a)"
            )
        return self

    @model_validator(mode="after")
    def _move_holds_on_its_plot(self) -> RunParams:
        """Block 7's move holds while the power house stands on the plot it moved to. A new run
        keeps the params it came from, so a plot the user picks, a point they drag or a reset to
        block 5's own plot drops the move with it."""
        move = self.power_house_move
        if move and (self.root_point is not None or self.plot_rank != move.get("to_plot_rank")):
            self.power_house_move = None
            if self.root_point is None and self.plot_rank is None:
                # a reset to block 5's own plot: the move's plots stay tried
                tried = move.get("tried_plots") or [
                    move.get("from_plot_rank"),
                    move.get("to_plot_rank"),
                ]
                keep = {int(x) for x in [*self.power_house_tried, *tried] if x is not None}
                self.power_house_tried = tuple(sorted(keep))
        return self

    @model_validator(mode="after")
    def _population_productive(self) -> RunParams:
        from gisele.core.block4 import bricks, business_sources, lever3, population

        population.validate(self.assumptions)
        bricks.validate(self.assumptions)
        business_sources.validate(self.assumptions)
        rest = {k: v for k, v in self.assumptions.items() if k not in population.KEYS}
        explicit = population.SWITCH in self.assumptions
        if explicit and not population.is_on(self.assumptions):
            # off, since the population plan is on by default: the preset list, its rate edits with
            # it; the plain False stays so the run is keyed apart from the default
            self.assumptions = {**rest, population.SWITCH: False}
        elif not explicit and (self.productive_v2 != "on" or lever3.is_on(self.assumptions)):
            self.assumptions = {**rest, population.SWITCH: False}
        elif self.productive_v2 != "on":
            raise ValueError("population_productive requires productive_v2 on")
        elif lever3.is_on(self.assumptions):
            raise ValueError("population_productive and candidates_realised are alternative counts")
        elif explicit:
            # on is the default: an explicit on is the run with the switch absent, key and all
            self.assumptions = {k: v for k, v in self.assumptions.items() if k != population.SWITCH}
        return self

    @model_validator(mode="after")
    def _lever3_default(self) -> RunParams:
        """Lever 3's switch takes off or on; off is dropped, so an explicit off is the run
        with the switch absent, cache key and all."""
        from gisele.core.block4.lever3 import SWITCH

        raw = self.assumptions.get(SWITCH, "off")
        value = raw.get("value", "off") if isinstance(raw, dict) else raw
        if value not in ("off", "on"):
            raise ValueError(f"{SWITCH} must be off or on")
        if value == "off" and SWITCH in self.assumptions:
            self.assumptions = {k: v for k, v in self.assumptions.items() if k != SWITCH}
        return self

    @model_validator(mode="after")
    def _household_library_default(self) -> RunParams:
        """The household library's switch takes off or on; off is dropped, so an explicit off is the
        run with the switch absent, cache key and all."""
        from gisele.core.block3.library_source import SWITCH

        raw = self.assumptions.get(SWITCH, "off")
        value = raw.get("value", "off") if isinstance(raw, dict) else raw
        if value not in ("off", "on"):
            raise ValueError(f"{SWITCH} must be off or on")
        if value == "off" and SWITCH in self.assumptions:
            self.assumptions = {k: v for k, v in self.assumptions.items() if k != SWITCH}
        return self

    @model_validator(mode="after")
    def _public_facilities_default(self) -> RunParams:
        from gisele.core.block3 import facilities as fac
        from gisele.core.block3.model import PARAMS

        default = PARAMS[fac.KEY].value
        value = fac.switch_value(self.assumptions.get(fac.SWITCH, default))
        if value == default and fac.SWITCH in self.assumptions:
            self.assumptions = {k: v for k, v in self.assumptions.items() if k != fac.SWITCH}
        return self

    @model_validator(mode="after")
    def _connection_share(self) -> RunParams:
        """The share is off (-1) or a share from 0 to 1, checked here so a bad value
        answers 422 rather than failing the run inside block 3."""
        from gisele.core.block3.model import CONNECTION_SHARE_KEY, connection_share

        key = f"block3.{CONNECTION_SHARE_KEY}"
        if key in self.assumptions:
            raw = self.assumptions[key]
            connection_share(raw.get("value") if isinstance(raw, dict) else raw)
        return self

    @model_validator(mode="after")
    def _income_default(self) -> RunParams:
        from gisele.core.block3.income import KEY

        raw = self.assumptions.get(KEY, False)
        value = raw.get("value", False) if isinstance(raw, dict) else raw
        if not isinstance(value, bool):
            raise ValueError(f"{KEY} must be a boolean")
        if value is False and KEY in self.assumptions:
            self.assumptions = {k: v for k, v in self.assumptions.items() if k != KEY}
        return self

    @model_validator(mode="after")
    def _household_demand(self) -> RunParams:
        """The household energy inputs are checked where the run's parameters are
        read, so a bad map answers 422 with its reason and never reaches the run key or
        block 3. Absent, the default, nothing is read and nothing changes."""
        from gisele.core.block3 import household_edits

        if household_edits.KEY in self.assumptions:
            household_edits.read(self.assumptions)
        return self

    def for_block(self, prefix: str) -> dict[str, Any]:
        return {k: v for k, v in sorted(self.assumptions.items()) if k.startswith(prefix + ".")}


def library_source_of(params: RunParams) -> dict[str, Any]:
    """The household library as block 3's household source with its switch on; off, nothing, so
    block 3 keeps its default source and the default's bytes."""
    from gisele.core.block3.library_source import LibraryHouseholdSource, is_on

    return {"household_source": LibraryHouseholdSource()} if is_on(params.assumptions) else {}


def block4_assumptions(params: RunParams) -> dict[str, Any]:
    """Block 4's edits and the one productive-use edit it reads, the appliance finance switch."""
    from gisele.core.block4.appliance_finance import SWITCH

    edits = params.for_block("block4")
    if SWITCH in params.assumptions:
        edits[SWITCH] = params.assumptions[SWITCH]
    from gisele.core.block4 import population

    if population.is_on(params.assumptions):
        edits.setdefault("block4.household_entrepreneurs", True)
    else:
        # off reads block 4 as before the population plan: the switch's False stays out of its
        # edits, so an off run's block 4 keeps the bytes of the earlier runs
        edits = {k: v for k, v in edits.items() if k not in population.KEYS}
    return edits


@dataclass
class BlockOutput:
    output: BaseModel
    layers: dict[str, Layer | dict[str, Any]] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    # False: the run keeps and serves the output, later runs never answer from it (a
    # solve that failed on its time limit or its machine may pass on the next attempt)
    cache: bool = True
    # what the output rests on that the step's inputs don't say (block 5's solar year from NASA
    # POWER while PVGIS is down): folded into the key the steps below read, so none of them shares a
    # cache entry with the output its inputs normally give
    key_note: str | None = None


@dataclass
class RunState:
    run_id: str
    aoi: AOI
    card: SiteCard
    params: RunParams
    data: SiteData
    catalogue_digest: str
    # a lens branch sees these through `Branch`, which maps its lens's steps to their
    # `<step>@<lens>` entries of the run's own
    results: MutableMapping[str, BlockOutput] = field(default_factory=dict)
    keys: MutableMapping[str, str] = field(default_factory=dict)
    futures: MutableMapping[str, Future[Any]] = field(default_factory=dict)
    # the rerun block 7 started by moving the power house
    moved_to: dict[str, Any] | None = None
    # the rerun a batch run started on MicroGridsPy when its re-cost turned the loop's outcome
    loop_rerun: dict[str, Any] | None = None
    # the run the plot-PV loop continues this one in, and why
    plot_fit: dict[str, Any] | None = None
    # the lens this state computes under: a branch's; None on the run itself
    lens: str | None = None
    # the steps that failed, with the reason, for the loop's infeasible outcome
    failures: MutableMapping[str, str] = field(default_factory=dict)
    # the run a lens branch belongs to
    parent: RunState | None = None
    # Selected before steps run, so the off graph reads no new step input.
    income_feedback: bool = False

    def branch(self, lens: str) -> RunState:
        """The run seen from one lens: its steps that vary on the lens read and write
        `<step>@<lens>`, the shared ones their plain names, so a step's function is the same on both
        branches and on a run saved before them."""
        varying = graph.lens_steps()
        return replace(
            self,
            results=Branch(self.results, lens, varying),
            keys=Branch(self.keys, lens, varying),
            futures=Branch(self.futures, lens, varying),
            failures=Branch(self.failures, lens, varying),
            lens=lens,
            parent=self,
        )

    @property
    def root(self) -> RunState:
        return self.parent.root if self.parent is not None else self


class Branch(MutableMapping[str, Any]):
    """One lens's view of a run-wide mapping (outputs, keys, futures, failures): a step
    that varies on the lens is stored as `<step>@<lens>` and read by its plain name."""

    def __init__(self, base: MutableMapping[str, Any], lens: str, varying: frozenset[str]):
        self.base, self.lens, self.varying = base, lens, varying

    def _k(self, name: str) -> str:
        return graph.branch_name(name, self.lens) if name in self.varying else name

    def __getitem__(self, name: str) -> Any:
        return self.base[self._k(name)]

    def __setitem__(self, name: str, value: Any) -> None:
        self.base[self._k(name)] = value

    def __delitem__(self, name: str) -> None:
        del self.base[self._k(name)]

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self._k(name) in self.base

    def __iter__(self) -> Iterator[str]:
        for key in list(self.base):
            step, lens = graph.split_branch(key)
            if (lens is None and step not in self.varying) or lens == self.lens:
                yield step

    def __len__(self) -> int:
        return sum(1 for _ in self)


@dataclass
class BlockSpec:
    """A step of the run, from its declaration in `gisele.core.graph` and the function that computes
    it. Its key reads the values of its declared inputs and nothing else (`key_inputs`)."""

    name: str
    depends_on: tuple[str, ...]
    run: Callable[[RunState], BlockOutput]
    inputs: tuple[str, ...]
    code_version: str
    trigger: str = "site_fixed"
    backend: str = "inline"
    # waited for, read when they finish, never a reason to fail (block 6 and the cost cap)
    soft: tuple[str, ...] = ()
    # downstream keys read this block's output, not its inputs: an edit that leaves the
    # output unchanged re-runs nothing below it
    content_key: bool = False
    # the dependencies whose keys enter this block's key (all of them when None): a block
    # that reads one field of an upstream output keys on that field in its inputs instead
    key_upstream: tuple[str, ...] | None = None
    # the same for the soft inputs: block 6 keys on the losses it reads from block 7, not
    # on block 7's whole key
    key_soft: tuple[str, ...] | None = None
    # the versions of the helpers it computes with (the cost of capital)
    uses: tuple[str, ...] = ()
    # the run's axes it varies on (bundle, lens, draw)
    axes: tuple[str, ...] = ()
    # runs even when a step it waits for failed, and says so in its output
    tolerant: bool = False
    # comes after the pages: starts once every other step has landed on both lenses
    background: bool = False

    def key_inputs(self, state: RunState) -> dict[str, Any]:
        return graph_inputs.key_inputs(state, self.inputs)


# ------------------------------------------------------------------ the block runners


def context_edits(params: RunParams) -> dict[str, Any]:
    """The edits block 1 reads: its own, and block 2's household rule, which its population and its
    households' consumption count by."""
    from gisele.core.block2.household_rule import CONTEXT_EDITS

    shared = {k: params.assumptions[k] for k in CONTEXT_EDITS if k in params.assumptions}
    return {**params.for_block("block1"), **shared}


def _block1(state: RunState) -> BlockOutput:
    from gisele.api.pipeline import run_context

    sheet, layers = run_context(state.data, context_edits(state.params))
    return BlockOutput(output=sheet, layers=layers)


# block 1's served-evidence inputs, which block 2 reads too so the two blocks agree
SHARED_SERVED = ("block1.hrea_threshold", "block1.drop_distance_m", "block1.mv_max_kv")


def twin_edits(params: RunParams) -> dict[str, Any]:
    """The edits block 2 reads: its own, and block 1's served threshold, drop and MV
    ceiling."""
    shared = {k: params.assumptions[k] for k in SHARED_SERVED if k in params.assumptions}
    return {**params.for_block("block2"), **shared}


def _block2(state: RunState) -> BlockOutput:
    from gisele.api.pipeline import run_twin

    twin = run_twin(
        state.data,
        state.params.overrides,
        twin_edits(state.params),
        map_features.for_block(state.params.features, "block2"),
    )
    layers = twin.layers
    files = {"buildings.parquet": geoparquet.to_bytes(geoparquet.to_arrow(twin.table))}
    summary = twin.model_copy(update={"layers": {}, "table": None})
    return BlockOutput(output=summary, layers=layers, files=files)


def twin_table(state: RunState) -> FeatureSet:
    """Block 2's building table, exact (Parquet), whether block 2 ran or came from the cache."""
    data = state.results["block2"].files["buildings.parquet"]
    return geoparquet.from_arrow(pq.read_table(pa.BufferReader(data)))


def default_offer(state: RunState) -> tuple[m3.Offer, bool]:
    """The user's offer, or the country's: the tariff mini-grid customers pay where the country
    table has one (Mozambique: FUNAE's), else the utility's standard domestic tariff, else USD
    0.15."""
    if state.params.offer is not None:
        return state.params.offer, False
    row, _ = state.data.get("country")
    return default_offer_for(row), True


def default_offer_for(row: dict[str, Any] | None) -> m3.Offer:
    """The country's default offer from its table row."""
    for col in ("minigrid_tariff_usd_kwh", "utility_standard_usd_kwh"):
        if row and row.get(col):
            # tariffs are set in the country's currency: USD at the table's rate where the table has
            # the tariff as set
            local = row.get(col.replace("_usd_kwh", "_local_kwh"))
            fx = row.get("fx_per_usd")
            tariff = round(float(local) / float(fx), 4) if local and fx else float(row[col])
            break
    else:
        tariff = 0.15
    return m3.Offer(tariff_usd_per_kwh=tariff, connection_fee_usd=0.0, tag=Tag.DEFAULT)


def public_tariff_default(row: dict[str, Any] | None) -> tuple[float, str]:
    """The tariff public facilities are billed at, fixed: the country's regulated tariff as the
    table sets it, the one the default offer reads, with its basis."""
    row = row or {}
    tariff = float(default_offer_for(row).tariff_usd_per_kwh)
    col = next(
        (c for c in ("minigrid_tariff_usd_kwh", "utility_standard_usd_kwh") if row.get(c)), None
    )
    if col is None:
        return tariff, "no regulated tariff in the country table: USD 0.15 placeholder"
    source = (
        row.get("minigrid_tariff_source")
        if col == "minigrid_tariff_usd_kwh"
        else row.get("utility_standard_label")
    ) or "country table"
    local = row.get(col.replace("_usd_kwh", "_local_kwh"))
    fx = row.get("fx_per_usd")
    cur = str(row.get("currency") or "").strip()
    set_as = f", {cur} {float(local):g}/kWh at {cur} {float(fx):g} per USD" if local and fx else ""
    return tariff, f"the country's regulated tariff: {source}{set_as}"


def offer_basis(state: RunState) -> dict[str, Any]:
    """Where the default tariff comes from, and the tariff as set in the country's currency where
    the table has it from a source."""
    row, _ = state.data.get("country")
    row = row or {}
    col = next(
        (c for c in ("minigrid_tariff_usd_kwh", "utility_standard_usd_kwh") if row.get(c)), None
    )
    note = {
        "minigrid_tariff_usd_kwh": row.get("minigrid_tariff_note")
        or "the country's mini-grid tariff (country table)",
        "utility_standard_usd_kwh": row.get("utility_standard_note")
        or "the utility's standard domestic tariff (country table)",
    }.get(col or "", "no tariff in the country table: USD 0.15 placeholder")
    source = {
        "minigrid_tariff_usd_kwh": row.get("minigrid_tariff_source")
        or "the country's mini-grid tariff, country table",
        "utility_standard_usd_kwh": row.get("utility_standard_label")
        or "the utility's standard domestic tariff, country table v0",
    }.get(col or "", "placeholder, no tariff in the country table")
    local = row.get(col.replace("_usd_kwh", "_local_kwh")) if col else None
    fx = row.get("fx_per_usd")
    sensitivities: list[dict[str, Any]] = []
    if col == "minigrid_tariff_usd_kwh" and row.get("minigrid_tariff_sensitivity_usd_kwh"):
        sensitivities.append(
            {
                "name": row.get("minigrid_tariff_sensitivity_name") or "sensitivity",
                "tariff_usd_per_kwh": float(row["minigrid_tariff_sensitivity_usd_kwh"]),
                "source": "country table",
            }
        )
    return {
        "offer_note": note,
        "offer_source": source,
        "offer_year": (row.get("minigrid_tariff_year") or None)
        if col == "minigrid_tariff_usd_kwh"
        else None,
        "offer_sensitivities": tuple(sensitivities),
        "offer_local_per_kwh": float(local) if local else None,
        "currency": row.get("currency") or None,
        "fx_per_usd": float(fx) if fx else None,
        "fx_basis": row.get("fx_basis") or None,
    }


def archetypes_for(state: RunState) -> prof.Archetypes | None:
    """The RAMP series block 3 uses: the site's prefetched set, or the cooling
    regime the user chose instead (`block3.cooling_regime`)."""
    from gisele.data import archetypes

    choice = str(
        values(resolve(m3.PARAMS, state.params.for_block("block3"), "block3"))["cooling_regime"]
    )
    if choice == "auto":
        art = state.data.get("archetypes")
    else:
        lat, lon = state.data.lat, state.data.lon
        art = archetypes.RAMP.fetch(state.data.ctx, lat, lon, state.aoi.iso3, choice)
    return art.payload if art.available else None


def wealth_between_share(params: RunParams) -> float:
    """Block 1's share of wealth variance between the index's cells, with the user's edit
    of it: the one block 1 input block 3 reads, as its key declares."""
    from gisele.core.block1.context import PARAMS as B1

    edit = params.assumptions.get("block1.wealth_between_share")
    edits = {} if edit is None else {"block1.wealth_between_share": edit}
    return float(values(resolve(B1, edits, "block1"))["wealth_between_share"])


def fill_wealth_from_site(params: RunParams) -> bool:
    """Block 1's switch for the wealth of the households the census fill adds, with the user's edit
    of it: block 3 reads it too, as its key declares."""
    return _block1_switch(params, "fill_wealth_from_site")


def wealth_rank_run_tables(params: RunParams) -> bool:
    """Block 1's switch for the homestead tables a homestead's wealth is ranked in, with the user's
    edit of it: block 3 reads it too, as its key declares."""
    return _block1_switch(params, "wealth_rank_run_tables")


def _block1_switch(params: RunParams, name: str) -> bool:
    from gisele.core.block1.context import PARAMS as B1

    edit = params.assumptions.get(f"block1.{name}")
    edits = {} if edit is None else {f"block1.{name}": edit}
    return bool(values(resolve(B1, edits, "block1"))[name])


def _payload(state: RunState, name: str) -> Any:
    art = state.data.get(name)
    return art.payload if art.available else None


def household_size_of(state: RunState) -> Any:
    """The one persons per household block 2 resolved and recorded, which blocks 3 and 4 read: None
    where block 2 kept its own value (no census or survey for the country), and each block then
    keeps its own."""
    from gisele.core import household_size as hsz

    return hsz.used(output_json(state, "block2").get("household_size"))


def household_size_own_of(state: RunState) -> Any:
    """Block 2's own value (the country table's), with the table's note on its figure, for block 3's
    consumption read where no census or survey covers the country: None where block 2 resolved a
    census, survey or edited size."""
    from gisele.core import household_size as hsz

    row, _ = state.data.get("country")
    basis = str(row.get("persons_per_household_note") or "") if row else ""
    return hsz.own_of(output_json(state, "block2").get("household_size"), basis or None)


def demand_bundles(state: RunState, bundles: tuple[str, ...] | None = None) -> tuple[str, ...]:
    """The bundles block 3 runs: the run's, and with income feedback on the high bundle a high
    horizon asks for, so its copy comes from the same two passes."""
    requested = tuple(bundles or state.params.bundles)
    if getattr(state, "income_feedback", False):
        horizon = state.params.assumptions.get("block7.horizon_bundle")
        if isinstance(horizon, dict):
            horizon = horizon.get("value")
        if horizon == "high" and "high" not in requested:
            requested = (*requested, "high")
    return requested


def household_index(state: RunState) -> dict[str, Any]:
    """Population growth (block3.population_growth, 0 by default): block 3's household index and its
    record for `DemandInputs`; nothing with growth off."""
    from gisele.core.block3.model import PARAMS as P3
    from gisele.data import population_growth as pg

    p = resolve(P3, state.params.for_block("block3"), "block3")
    if pg.off(p["population_growth"].value):
        return {}

    def card(name: str) -> str | None:
        v = getattr(getattr(state.card, name, None), "value", None)
        return str(v) if v else None

    g = pg.index(
        state.data.ctx,
        str(state.aoi.iso3 or ""),
        p["population_growth"].value,
        district=card("district"),
        province=card("province"),
        run_year=int(state.card.run_year),
        residence=str(p["population_growth_residence"].value),
        years=int(p["horizon_years"].value),
    )
    if g is None:
        return {}
    return {"household_index": g.values, "household_index_record": g.record}


def grown_households(b3: Mapping[str, Any]) -> list[float]:
    """Block 3's household index by year, as it reports it; empty without growth."""
    return [float(x) for x in (b3.get("household_growth") or {}).get("by_year") or []]


def _block3(
    state: RunState,
    curves: bool = True,
    bundles: tuple[str, ...] | None = None,
    income_monthly: Mapping[str, Mapping[str, float]] | None = None,
) -> BlockOutput:
    """Block 3 at the run's offer; `curves` False for the affordability loop's passes.
    `income_monthly` holds each bundle's additions, by owning building."""
    from gisele.api import public_facilities
    from gisele.core.block3 import facilities as fac

    requested = demand_bundles(state, bundles)
    offer, is_default = default_offer(state)
    stratum = state.card.stratum.value if isinstance(state.card.stratum.value, str) else None
    result = run_demand(
        DemandInputs(
            site_id=state.card.site_id,
            aoi_hash=state.aoi.hash,
            buildings=twin_table(state),
            offer=offer,
            bundles=requested,
            stratum=stratum,
            draws=state.params.draws,
            seed=state.params.seed,
            pinned=state.params.pinned,
            surveyed=state.params.households_surveyed,
            offer_is_default=is_default,
            archetypes=archetypes_for(state),
            assumptions=state.params.for_block("block3"),
            pins=state.params.pins
            if public_facilities.enabled(state)
            else public_pins(state.params.pins),
            facility_points=public_facilities.points(state),
            region=amda_region(state.aoi.iso3),
            curves=curves,
            income_monthly=income_monthly,
            wealth=_payload(state, "wealth"),
            consumption=_payload(state, "consumption"),
            household_size=_payload(state, "household_size"),
            persons_per_household=household_size_of(state),
            own_household_size=household_size_own_of(state),
            wealth_between_share=wealth_between_share(state.params),
            fill_wealth_from_site=fill_wealth_from_site(state.params),
            wealth_rank_run_tables=wealth_rank_run_tables(state.params),
            **library_source_of(state.params),
            **offer_basis(state),
            **household_index(state),
        )
    )
    files = {"profile_8760.parquet": _profile_8760(result), "draws.parquet": _draws(result)}
    if curves:
        # the end-use basis beside the loads; a failure stores its reason, never fails the
        # run
        from gisele.api import demand_breakdown as db

        files.update(db.guarded(db.END_USE_FILE, lambda: db.write_demand(result)))
    if result.households:
        from gisele.api import households

        files[households.FILE] = households.write(result.households)
    out = result.model_copy(
        update={"draws": {}, "series": {}, "households": {}, "facility_shapes": {}}
    )
    layers: dict[str, Layer | dict[str, Any]] = {}
    if public_facilities.enabled(state):
        layers["facilities"] = fac.layer(result.facility_loads)
    return BlockOutput(output=out, files=files, layers=layers)


def _block3_high(state: RunState) -> BlockOutput:
    """The high demand-growth bundle, for block 7's design horizon under the named sensitivity
    horizon_high_growth: block 3 on the same households, draws and offer, the high bundle alone (a
    bundle's result does not depend on the others run beside it), its output only. By default the
    horizon is the run's own bundle, in block 3's output: nothing to run."""
    from gisele.core.block7.network import PARAMS as N_PARAMS

    # the one block 7 input this step reads, and its key declares (gisele.core.graph)
    edit = state.params.assumptions.get("block7.horizon_bundle")
    p7 = values(
        resolve(N_PARAMS, {} if edit is None else {"block7.horizon_bundle": edit}, "block7")
    )
    if str(p7["horizon_bundle"]) != "high":
        return BlockOutput(
            output=_Raw(
                {
                    "status": "not needed",
                    "reason": "the design horizon is the run's own growth bundle, in block 3; "
                    "the named sensitivity horizon_high_growth (block7.horizon_bundle = high) "
                    "runs the high bundle here",
                }
            )
        )
    if getattr(state, "income_feedback", False):
        recorded = output_json(state, "block3_income")
        return BlockOutput(
            output=_Raw({**recorded, "bundles": {"high": recorded["bundles"]["high"]}})
        )
    out = _block3(state, curves=False, bundles=("high",))
    return BlockOutput(output=out.output)


def _draws(result: Any) -> bytes:
    """Block 3's per-draw connected households and residential kWh by year and bundle."""
    cols: dict[str, list[Any]] = {"bundle": [], "draw": [], "year": [], "connected": [], "kwh": []}
    for name, d in sorted(result.draws.items()):
        conn, kwh = np.asarray(d["connected"]), np.asarray(d["residential_kwh"])
        draws, years = conn.shape
        for i in range(draws):
            cols["bundle"] += [name] * years
            cols["draw"] += [i] * years
            cols["year"] += list(range(1, years + 1))
            cols["connected"] += conn[i].tolist()
            cols["kwh"] += kwh[i].tolist()
    table = pa.table(
        {
            "bundle": pa.array(cols["bundle"], pa.string()),
            "draw": pa.array(cols["draw"], pa.int16()),
            "year": pa.array(cols["year"], pa.int16()),
            "connected": pa.array(cols["connected"], pa.float64()),
            "kwh": pa.array(cols["kwh"], pa.float64()),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue()


def run_bundle(params: Any) -> str:
    """The bundle blocks 4 to 12 read: central when the run asks for it, else the first
    one it asks for (a run on the low or the high bundle alone)."""
    bundles = tuple(getattr(params, "bundles", None) or ("central",))
    return "central" if "central" in bundles else str(bundles[0])


def bundle_of(b3: dict[str, Any], params: Any) -> dict[str, Any]:
    """Block 3's output for the run's own bundle."""
    bundles: dict[str, Any] = b3.get("bundles") or {}
    got = bundles.get(run_bundle(params))
    return got if got is not None else next(iter(bundles.values()))


def block3_draws(state: RunState, bundle: str | None = None) -> dict[str, np.ndarray]:
    """draws x years arrays of connected households and residential kWh (block 3), on the run's own
    bundle unless another is asked for. Reading central on a run of the low or the high bundle alone
    found no draws and failed block 9 and the loop with "int() argument must be ... not
    'NoneType'"."""
    bundle = bundle or run_bundle(state.params)
    table = pq.read_table(pa.BufferReader(state.results["block3"].files["draws.parquet"]))
    t = table.filter(pc.equal(table["bundle"], bundle))
    draws = int(pc.max(t["draw"]).as_py()) + 1
    years = int(pc.max(t["year"]).as_py())
    return {
        "connected": t["connected"].to_numpy().reshape(draws, years),
        "kwh": t["kwh"].to_numpy().reshape(draws, years),
    }


def output_json(state: RunState, block: str) -> dict[str, Any]:
    """A block's output as its canonical JSON, the same whether it ran or came from cache."""
    parsed: dict[str, Any] = json.loads(canonical.canonical_json(state.results[block].output))
    return parsed


def run_tariff(state: RunState) -> float:
    """The per-kWh tariff the run starts from: the offer's, or the default offer's."""
    offer, _ = default_offer(state)
    return float(offer.tariff_usd_per_kwh)


def _block4(state: RunState) -> BlockOutput:
    from gisele.api import public_facilities
    from gisele.core.block3 import facilities as fac
    from gisele.core.block4.productive import ProductiveInputs, load_types, run_productive
    from gisele.data import adapters

    data = state.data
    text, _prov = adapters.PRODUCTIVE_TYPES.text(data.ctx)
    types = load_types(text)
    d3 = block3_draws(state)
    b3 = output_json(state, "block3")
    bundle = bundle_of(b3, state.params)
    row, _ = data.get("country")
    roads = data.get("roads").payload
    has_road = bool(len(roads)) and bool(
        np.any(shapely.intersects(roads.geometry, state.aoi.shape().buffer(0.002)))
    )
    from gisele.core.block4.lever3 import core_assumptions

    result = run_productive(
        ProductiveInputs(
            site_id=state.card.site_id,
            aoi_hash=state.aoi.hash,
            buildings=twin_table(state),
            places=data.get("places").payload,
            types=types,
            connected_by_year=d3["connected"],
            residential_daily_kw={
                k: bundle["daily_profile_kw"][k] for k in ("year1_p50", "year5_p50")
            },
            tariff_usd_kwh=run_tariff(state),
            diesel_usd_l=float(row["diesel_usd_l"]) if row and row.get("diesel_usd_l") else None,
            has_road=has_road,
            anchors=state.params.anchors,
            survey=state.params.survey,
            financing=state.params.appliance_financing,
            # the run's own growth bundle, the one block 3's input above is: central unless the run
            # is on the low or the high bundle alone
            scenario=run_bundle(state.params),
            seed=state.params.seed,
            # lever 3's keys are read by the v2 wiring, not the core block
            assumptions=core_assumptions(block4_assumptions(state.params)),
            pins=productive_pins(state.params.pins),
            public_pin_kinds=frozenset(p.kind for p in state.params.pins if fac.public_pin(p))
            if public_facilities.enabled(state)
            else frozenset(),
            public_building_ids=frozenset(
                r["id"] for r in bundle["buildings"] if r["customer_class"].startswith("public/")
            )
            if public_facilities.enabled(state)
            else frozenset(),
            region=amda_region(state.aoi.iso3),
        )
    )
    cases = None
    population_plan = None
    if state.params.productive_v2 != "off":
        from gisele.api.productive_wiring import apply_v2
        from gisele.core.block4 import population

        if population.is_on(state.params.assumptions):
            from gisele.api.productive_population import prepare

            population_plan = prepare(state, result)
        result, cases = apply_v2(state, result, state.params.productive_v2, population_plan)
    from gisele.core.block4.appliance_finance import apply_finance, model_of

    if model_of(state.params.assumptions) != "off":
        from gisele.api.productive_v2 import tables

        before = result
        result = apply_finance(result, tables(data.ctx)[0], state.params.assumptions)
        if cases is not None:
            # the cases made coherent with the financed load
            from gisele.api.productive_wiring import finance_extra, with_finance

            extra, financed = finance_extra(before, result)
            if population_plan is not None:
                from gisele.api.productive_population import finance_extra as yearly_finance_extra

                extra, financed = yearly_finance_extra(before, result)
            from gisele.core.block4.appliance_finance import UPLIFT

            uplift = UPLIFT[result.scenario]
            model = model_of(state.params.assumptions)
            cases = with_finance(cases, extra, financed, model, uplift)
    files = {"load_8760.parquet": _load_8760(state, result)}
    if population_plan is not None:
        from gisele.api.productive_population import FILE, PREVIEW, SURFACE, encoded, record_classes

        record_classes(population_plan, result)
        files[FILE] = encoded(population_plan.record)
        files[PREVIEW] = encoded(
            {**population_plan.preview, "population_productive": population_plan.record}
        )
        files[SURFACE] = encoded(population_plan.surface)
        if cases is not None:
            from gisele.api.productive_wiring import without_places

            # the cases file names no place: the placements' buildings and coordinates stay in item
            # 12's own file
            cases = encoded(
                {
                    **json.loads(cases),
                    "population_productive": without_places(population_plan.record),
                }
            )
    from gisele.api import demand_breakdown as db
    from gisele.api.downloads import homes

    # every bundle's years by class and end use, and the heat map's squares, beside the
    # load; a failure stores its reason, never fails the run
    demand_files = state.results["block3"].files
    if db.END_USE_FILE in demand_files:
        files.update(
            db.guarded(
                db.SUMMARY_FILE,
                lambda: db.write_community(
                    result,
                    files["load_8760.parquet"],
                    demand_files["profile_8760.parquet"],
                    demand_files[db.END_USE_FILE],
                    demand_files.get(db.SHAPES_FILE),
                    output_json(state, "block3"),
                    homes(state.results["block2"].files.get("buildings.parquet")),
                ),
            )
        )
    if cases is not None:
        # each activity's business case in tariff-free parts
        from gisele.api.productive_wiring import CASES_FILE

        files[CASES_FILE] = cases
    layers = result.layers
    out = result.model_copy(update={"layers": {}, "hourly": {}, "draws": None})
    return BlockOutput(output=out, layers=layers, files=files)


def _load_8760(state: RunState, result: Any) -> bytes:
    """The site's hourly year by year (the run's bundle): block 3's residential and public P50 plus
    block 4's productive P50, what block 6 sizes on, before block 3's safety margin, which block 6
    serves on top when its switch is on (`safety_margin`). Block 4's day repeats all year; with
    productive seasonality on the parts that follow the harvest are scaled by month, each year's
    energy unchanged."""
    from gisele.core.block4.season import year_8760

    table3 = pq.read_table(pa.BufferReader(state.results["block3"].files["profile_8760.parquet"]))
    bundle = run_bundle(state.params)
    t3 = table3.filter(pc.equal(table3["bundle"], bundle))
    years = sorted(set(t3["year"].to_pylist()))
    res = t3["p50_kw"].to_numpy().astype(np.float64).reshape(len(years), 8760)
    cols: dict[str, Any] = {
        "year": [],
        "hour": [],
        "residential_public_kw": [],
        "productive_kw": [],
    }
    for i, y in enumerate(years):
        prod_day = np.asarray(result.hourly.get(str(y), np.zeros(24)), dtype=np.float64)
        parts = [(p["day"][str(y)], p["factors"]) for p in result.seasonal if str(y) in p["day"]]
        prod_year = year_8760(prod_day, parts) if parts else np.tile(prod_day, 365)
        cols["year"].append(np.full(8760, y, dtype=np.int16))
        cols["hour"].append(np.arange(8760, dtype=np.int16))
        cols["residential_public_kw"].append(res[i].astype(np.float32))
        cols["productive_kw"].append(prod_year.astype(np.float32))
    table = pa.table(
        {
            "year": pa.array(np.concatenate(cols["year"])),
            "hour": pa.array(np.concatenate(cols["hour"])),
            "residential_public_kw": pa.array(np.concatenate(cols["residential_public_kw"])),
            "productive_kw": pa.array(np.concatenate(cols["productive_kw"])),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue()


def site_load(state: RunState, year: int) -> np.ndarray:
    """The site's hourly load (kW) in one year, from block 4's file."""
    table = pq.read_table(pa.BufferReader(state.results["block4"].files["load_8760.parquet"]))
    t = table.filter(pc.equal(table["year"], year))
    total: np.ndarray = t["residential_public_kw"].to_numpy().astype(np.float64) + t[
        "productive_kw"
    ].to_numpy().astype(np.float64)
    return total


def _profile_8760(result: Any) -> bytes:
    """The hourly year per bundle and year (P50, P10, P90 site totals): the residential year of the
    draw at each percentile, grown and ramped, plus the public buildings, on the RAMP shapes. Beside
    them the P50 total's households' part alone (`p50_residential_kw`), which block 6's power floor
    lifts by block 3's coincidence factor. With block 3's critical screen on, the public facilities'
    critical subset beside them (`p50_critical_kw`, the same every year, as the public load is);
    off, no such column: the default's bytes. With electric cooking on, each row's cooking year, its
    participants ramped as the connections are, is in the site totals, and the P50's alone beside
    them (`p50_cooking_kw`); it stays out of `p50_residential_kw`, which the power floor lifts by
    the households' coincidence: the cooking template is an energy share, not a peak. Off, no such
    column: the default's bytes. With "Everyone connects from year N" on, the years from N read
    every household's year (`everyone`), the factor holding no ramp from then; off, the default's
    bytes."""
    cols: dict[str, list[Any]] = {
        "bundle": [],
        "year": [],
        "hour": [],
        "p50_kw": [],
        "p10_kw": [],
        "p90_kw": [],
        "p50_residential_kw": [],
    }
    if any("critical" in result.series[name] for name in result.bundles):
        cols["p50_critical_kw"] = []
    if any("cooking" in result.series[name] for name in result.bundles):
        cols["p50_cooking_kw"] = []
    hours = np.arange(8760, dtype=np.int16)
    for name in result.bundles:
        s = result.series[name]
        public = np.asarray(s["public"], dtype=np.float64)
        for i, f in enumerate(np.asarray(s["factor"], dtype=np.float64)):
            cols["bundle"].append(pa.array([name] * 8760, pa.string()))
            cols["year"].append(pa.array(np.full(8760, i + 1, dtype=np.int16)))
            cols["hour"].append(pa.array(hours))
            # From year N, every household's year in place of the model's
            every = "everyone" in s and i + 1 >= int(s["everyone_from"])
            main = s["everyone"] if every else s
            first = s.get("everyone_first", main) if every else s.get("first", s)
            cook = (s["cooking_first"] if i == 0 else s["cooking"]) if "cooking" in s else None
            if cook is not None and every:
                cook = s["everyone_cooking_first"] if i == 0 else s["everyone_cooking"]
            ramp = float(s["ramp"][i]) if cook is not None else 0.0
            if cook is not None and "household_index" in s:
                ramp *= float(s["household_index"][i])
            for q in ("p50", "p10", "p90"):
                shape = first[q] if i == 0 else main[q]
                series = np.asarray(shape, dtype=np.float64) * f + public
                if cook is not None:
                    series = series + np.asarray(cook[q], dtype=np.float64) * ramp
                cols[f"{q}_kw"].append(pa.array(series.astype(np.float32)))
            if "p50_cooking_kw" in cols:
                c50 = np.asarray(cook["p50"], dtype=np.float64) * ramp if cook else np.zeros(8760)
                cols["p50_cooking_kw"].append(pa.array(c50.astype(np.float32)))
            shape = first["p50"] if i == 0 else main["p50"]
            residential = np.asarray(shape, dtype=np.float64) * f
            cols["p50_residential_kw"].append(pa.array(residential.astype(np.float32)))
            if "p50_critical_kw" in cols:
                critical = np.asarray(s["critical"], dtype=np.float64)
                cols["p50_critical_kw"].append(pa.array(critical.astype(np.float32)))
    table = pa.table({k: pa.concat_arrays(v) for k, v in cols.items()})
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue()


def moved_source(move: dict[str, Any] | None) -> str | None:
    """The power house's source when block 7 moved it."""
    if not move:
        return None
    return (
        f"plot {move['to_plot_rank']}, recommended by block 7: an LV network from it costs "
        f"USD {move['to_lifetime_usd']:,.0f} over its life against "
        f"USD {move['from_lifetime_usd']:,.0f} from plot {move['from_plot_rank']}"
    )


def _block5(state: RunState) -> BlockOutput:
    from gisele.core.block5.siting import SitingInputs, run_siting
    from gisele.data import resource

    data = state.data
    divisions = data.get("divisions")
    solar = data.get("solar")
    fit = state.params.plot_fit
    if fit is not None:
        # the plot-PV loop's pass: block 6's PV is the plot's hint, and the layers reach the wider
        # search
        roads, water, land_use = (
            data.get("roads_wide").payload,
            data.get("water_wide").payload,
            data.get("protected_wide").payload,
        )
        landcover, dem = data.get("landcover_wide"), data.get("dem_wide")
        roads_access = data.get("roads_access_wide").payload
        roads_access_bounds = state.aoi.bounds(data.access_pad_deg(wide=True))
    else:
        roads, water, land_use = (
            data.get("roads").payload,
            data.get("water").payload,
            data.get("protected").payload,
        )
        landcover, dem = data.get("landcover_search"), data.get("dem")
        roads_access = data.get("roads_access").payload
        roads_access_bounds = state.aoi.bounds(data.access_pad_deg(wide=False))
    water_hydro, dem_hydro, reaches_hydro, reaches_failed = _hydro_inputs(state)
    result = run_siting(
        SitingInputs(
            site_id=state.card.site_id,
            aoi=state.aoi,
            buildings=twin_table(state),
            roads=roads,
            water=water,
            land_use=land_use,
            landcover=landcover,
            dem=dem,
            solar=solar,
            solar_atlas=data.get("solar_atlas"),
            divisions=divisions.payload if divisions.available else None,
            wind_atlas=data.get("wind_atlas"),
            # the wind reading's inputs, fetched only with the switch on
            wind_cells=data.get("wind_cells") if wind_option(state.params) else None,
            wind_point=data.get("wind_point") if wind_option(state.params) else None,
            # the biomass reading's cells, fetched only with the switch on
            biomass_cells=data.get("biomass_cells") if biomass_option(state.params) else None,
            # the hydro reading's water lines and DEM, fetched only with the switch on
            water_hydro=water_hydro,
            dem_hydro=dem_hydro,
            # the HydroRIVERS reaches with RiverATLAS's discharge, the same switch
            reaches_hydro=reaches_hydro,
            # read only with the hydro reading on, where block 5's key carries it (data.hydro)
            batch=bool(state.params.batch) if hydro_option(state.params) else False,
            anchors=[
                (a.lon, a.lat)
                for a in state.params.anchors
                if a.lon is not None and a.lat is not None
            ],
            kwp_hint=float(fit["kwp_hint"]) if fit is not None else None,
            hint_from=(
                {"lens": fit.get("lens"), "from_run_id": fit.get("from_run_id")}
                if fit is not None
                else {}
            ),
            assumptions=state.params.for_block("block5"),
            features=map_features.for_block(state.params.features, "block5"),
            roads_access=roads_access,
            roads_access_bounds=roads_access_bounds,
        )
    )
    files = {}
    if result.series:
        cols = {"hour": pa.array(np.arange(8760, dtype=np.int16))}
        for name, arr in result.series.items():
            cols[name] = pa.array(np.asarray(arr, dtype=np.float32))
        sink = io.BytesIO()
        pq.write_table(pa.table(cols), sink, compression="zstd")
        files["resource_8760.parquet"] = sink.getvalue()
    layers = result.layers
    # a solar year from the fallback, or none, is kept with the run but never answers a later run,
    # and the steps below key on it apart: a PVGIS outage lasts one run
    source = resource.source_of(solar) if solar.available else None
    note = None if source == "pvgis" else f"solar:{source or 'unavailable'}"
    # a hydro reading left not evaluated (its water lines or DEM missing) is kept with the run and
    # never answers a later one, which reads them again; off, there is no reading and the cache is
    # as before the reaches are the same: a read that failed while the tables exist is never kept to
    # answer a later run, but a country with no river tables is keyed as such (its digest is None in
    # block 5's key) and is kept like any other run
    hydro_missing = (
        result.hydro is not None and result.hydro.status == "not_evaluated"
    ) or reaches_failed
    return BlockOutput(
        output=result.model_copy(update={"layers": {}, "series": {}}),
        layers=layers,
        files=files,
        cache=note is None and not hydro_missing,
        key_note=note,
    )


def _hydro_inputs(state: RunState) -> tuple[FeatureSet | None, Any, Any, bool]:
    """The hydro reading's water lines and DEM and the HydroRIVERS reaches with RiverATLAS's
    discharge, with block5.hydro_option on; off, none is fetched. A fetch that fails is
    handed in as missing, so the reading says not evaluated with its reason, never that there is no
    stream, and block 5's other fields keep their inputs. The last item says the reaches failed to
    read although the country's tables exist."""
    if not hydro_option(state.params):
        return None, None, None, False
    water: FeatureSet | None = None
    dem: Any = None
    reaches: Any = None
    try:
        water = state.data.get("water_hydro").payload
    except Exception:
        logging.getLogger(__name__).warning("the hydro water lines failed", exc_info=True)
    try:
        dem = state.data.get("dem_hydro")
    except Exception:
        logging.getLogger(__name__).warning("the hydro DEM failed", exc_info=True)
    try:
        from gisele.data import rivers

        reaches = rivers.reaches_in(
            state.data.ctx,
            state.aoi.iso3 or "",
            hydro_bounds(state.aoi, hydro_reach_m(state.params)),
        )
    except Exception:
        logging.getLogger(__name__).warning("the hydro reaches failed", exc_info=True)
    failed = reaches is None
    if reaches is not None and not reaches.available:
        try:
            from gisele.data import rivers

            failed = rivers.digest(state.data.ctx, state.aoi.iso3 or "") is not None
        except Exception:
            failed = True
    return water, dem, reaches, failed


def hydro_bounds(aoi: AOI, reach_m: float) -> tuple[float, float, float, float]:
    """The outline's box widened by the hydro reading's radius, degrees, with a cell of slack
    so a reach touching the disk is never left out of the box."""
    x0, y0, x1, y1 = aoi.shape().bounds
    lat = math.radians((y0 + y1) / 2.0)
    dlat = reach_m / 110574.0 + 0.001
    dlon = reach_m / (111320.0 * max(math.cos(lat), 1e-6)) + 0.001
    return (x0 - dlon, y0 - dlat, x1 + dlon, y1 + dlat)


def hydro_data(ctx: DataContext, aoi: AOI, params: RunParams) -> Any:
    """What block 5 keys on for the reaches: the river tables' digest, and whether a
    batch may size the reaches that pass. Only with the hydro reading on; None off, so the key
    is as before the switch existed."""
    if not hydro_option(params):
        return None
    from gisele.core.block5.siting import PARAMS as P5
    from gisele.data import rivers

    sizing = bool(resolve(P5, params.for_block("block5"), "block5")["hydro_batch_sizing"].value)
    return {
        "rivers": rivers.digest(ctx, aoi.iso3 or ""),
        "batch_schemes": bool(params.batch and sizing),
    }


def _block5_pick(state: RunState) -> BlockOutput:
    """Which plot the power house goes on: the analysis's plots, and the run's pin, the user's point
    or block 7's recommended move. The only part of block 5 a move re-runs."""
    from gisele.core.block5.pick import PickInputs, pick_plot
    from gisele.core.block5.siting import Plot

    b5 = output_json(state, "block5")
    pick = pick_plot(
        PickInputs(
            site_id=state.card.site_id,
            candidates=[Plot.model_validate(c) for c in b5.get("candidates") or []],
            proposed_root=dict(b5.get("root") or {}),
            load_centre=dict(b5.get("load_centre") or {}),
            plot_rank=state.params.plot_rank,
            root_point=state.params.root_point,
            pinned_source=moved_source(state.params.power_house_move),
        )
    )
    return BlockOutput(output=pick.model_copy(update={"layers": {}}), layers=pick.layers)


def resource_series(state: RunState) -> dict[str, np.ndarray]:
    """Block 5's typical solar year and per-year series, kW per kWp."""
    data = state.results["block5"].files.get("resource_8760.parquet")
    if not data:
        return {}
    table = pq.read_table(pa.BufferReader(data))
    return {
        n: table.column(n).to_numpy().astype(np.float64) for n in table.column_names if n != "hour"
    }


def lens_of(state: Any) -> str:
    """The lens a state computes under: its branch's, the default lens for blocks run outside the
    orchestrator's branches (the CLI)."""
    lens = getattr(state, "lens", None)
    return str(lens) if lens else graph.DEFAULT_LENS


def run_discount_rate(state: RunState) -> Any:
    """The lens's rate, the one input blocks 6 and 9 discount with."""
    from gisele.core import finance

    row, prov = state.data.get("country")
    lens: finance.Lens = "investor" if lens_of(state) == "investor" else "planner"
    return finance.discount_rate(
        lens,
        row,
        state.params.for_block("finance"),
        f"{prov.dataset_id}@{prov.version}",
    )


def cost_catalogue(state: RunState) -> dict[str, Any]:
    """The unit-cost catalogue with the user's edits (`catalogue.<id>`)."""
    from gisele.core.costs import DEFAULT_CATALOGUE_MODE, apply_edits, apply_mode, parse_catalogue
    from gisele.data import adapters

    text, _prov = adapters.COST_CATALOGUE.text(state.data.ctx)
    mode = state.params.assumptions.get("catalogue.mode", DEFAULT_CATALOGUE_MODE)
    rows = apply_mode(parse_catalogue(text), mode, adapters.COST_CATALOGUE_06.package_text())
    rows = regional_catalogue(rows, state)
    edits = {k: v for k, v in state.params.for_block("catalogue").items() if k != REGIONAL_KEY}
    return apply_edits(rows, edits)


# Which regional price table a run reads (`costs.REGIONAL_CATALOGUES`)
REGIONAL_KEY = "catalogue.regional"


def regional_catalogue(rows: dict[str, Any], state: RunState) -> dict[str, Any]:
    """The run's regional prices over the generic ones, for a site in the table's country; a site
    anywhere else keeps the generic prices."""
    from gisele.core.costs_regional import DEFAULT_REGIONAL, REGIONAL_CATALOGUES, apply_regional
    from gisele.data.regional_tables import COST_CATALOGUE_MOZ

    name = state.params.assumptions.get(REGIONAL_KEY, DEFAULT_REGIONAL)
    if REGIONAL_CATALOGUES.get(name) is None or REGIONAL_CATALOGUES[name] != (state.aoi.iso3 or ""):
        return rows
    return apply_regional(rows, COST_CATALOGUE_MOZ.package_text(), name)


def kept_share(state: RunState) -> dict[str, float]:
    """The shares the connection cost cap keeps (block7_connect), empty when it is off
    or did not run: households, productive users, public facilities, and the
    residential-and-public and productive loads."""
    if "block7_connect" not in state.results:
        return {}
    out = output_json(state, "block7_connect")
    if out.get("status") != "computed":
        return {}
    return {k: float(v) for k, v in (out.get("kept_share") or {}).items()}


def recorded_count(years: np.ndarray, horizon: int) -> int:
    """How many years, 1 on, a per-year table records without a gap, up to the horizon: the years a
    series is read for, its last then held to the horizon by the step that reads it, never charged
    at zero."""
    have = {int(y) for y in np.unique(years)}
    n = 0
    while n < horizon and n + 1 in have:
        n += 1
    return n


def served_load(state: RunState) -> tuple[np.ndarray, np.ndarray]:
    """Block 4's hourly load by year less the customers the connection cost cap leaves
    out (the residential-and-public and the productive parts each scaled by the share
    of its expected load kept): the years and the kW."""
    table = pq.read_table(pa.BufferReader(state.results["block4"].files["load_8760.parquet"]))
    years = table["year"].to_numpy()
    share = kept_share(state)
    total = table["residential_public_kw"].to_numpy().astype(np.float64) * share.get(
        "residential_public_load", 1.0
    ) + table["productive_kw"].to_numpy().astype(np.float64) * share.get("productive_load", 1.0)
    return years, total


def safety_margin(state: RunState) -> Value | None:
    """Block 3's safety margin, with the user's edit, as block 3 resolves it, when block 6's switch
    `serve_safety_margin` is on: block 6 then serves it on top of the meters' load on both engines
    ("applied to the energy block 6 sees"). Blocks 7, 8 and 9 read the load without it either
    way."""
    from gisele.core.block3.model import PARAMS as P3
    from gisele.core.block6.supply import PARAMS as P6

    switch = resolve(P6, state.params.for_block("block6"), "block6")["serve_safety_margin"]
    if not bool(switch.value):
        return None
    return resolve(P3, state.params.for_block("block3"), "block3")["safety_margin"].as_value()


def floor_inputs(state: RunState) -> FloorInputs | None:
    """What block 6's power floor reads of block 3: the households' part of the load at the meters
    each hour of each year, block 3's P50 residential year scaled as the served load scales it after
    the connection cost cap; the households connected each year, block 3's P50 after the cap; and
    block 3's coincidence factor at them, block 3's own function. None for a block 3 stored without
    the households' part, whose floor is then the hourly peak."""
    table3 = pq.read_table(pa.BufferReader(state.results["block3"].files["profile_8760.parquet"]))
    if "p50_residential_kw" not in table3.column_names:
        return None
    bundle = run_bundle(state.params)
    t3 = table3.filter(pc.equal(table3["bundle"], bundle))
    years = sorted(set(t3["year"].to_pylist()))
    res = t3["p50_residential_kw"].to_numpy().astype(np.float64).reshape(len(years), 8760)
    kept = kept_share(state)
    rows = bundle_of(output_json(state, "block3"), state.params).get("by_year") or []
    connected = {
        int(r["year"]): float((r.get("connected") or {}).get("p50") or 0.0)
        * kept.get("households", 1.0)
        for r in rows
    }
    return FloorInputs(
        residential_by_year={
            int(y): res[i] * kept.get("residential_public_load", 1.0) for i, y in enumerate(years)
        },
        households_by_year={int(y): connected.get(int(y), 0.0) for y in years},
        coincidence_by_year={
            int(y): prof.coincidence(max(int(connected.get(int(y), 0.0)), 1)) for y in years
        },
        source=f"block 3 ({run_bundle(state.params)} bundle, P50)",
    )


def critical_inputs(state: RunState) -> dict[int, np.ndarray] | None:
    """What block 6 reads of block 3's critical screen: the public facilities' critical subset at
    the meters each hour of each year, block 3's column scaled as the served load scales the
    residential and public load after the connection cost cap. None for a block 3 without the
    column, the default: the screen is off."""
    table3 = pq.read_table(pa.BufferReader(state.results["block3"].files["profile_8760.parquet"]))
    if "p50_critical_kw" not in table3.column_names:
        return None
    t3 = table3.filter(pc.equal(table3["bundle"], run_bundle(state.params)))
    years = sorted(set(t3["year"].to_pylist()))
    crit = t3["p50_critical_kw"].to_numpy().astype(np.float64).reshape(len(years), 8760)
    kept = kept_share(state).get("residential_public_load", 1.0)
    return {int(y): crit[i] * kept for i, y in enumerate(years)}


def ecooking_inputs(state: RunState) -> dict[str, Any] | None:
    """What block 6 reads of block 3's electric cooking for its coincident-draw check: the case's
    status, the run bundle's P50 participants at the plateau (before the adoption ramp) times the
    share of households the connection cost cap keeps, and the device's input power, each with its
    tag. None for a block 3 without cooking, the default."""
    if "block3" not in state.results:
        return None
    # only the cooking parts, as canonical JSON: block 3's whole output carries every
    # building's row, and with cooking off (the default) nothing is read at all
    out = state.results["block3"].output
    raw = getattr(out, "ecooking", None)
    if not raw:
        return None
    rec: dict[str, Any] = json.loads(canonical.canonical_json(raw))
    b = (getattr(out, "bundles", None) or {}).get(run_bundle(state.params))
    cook = (b.get("ecooking") if isinstance(b, dict) else getattr(b, "ecooking", None)) or {}
    bundle: dict[str, Any] = json.loads(canonical.canonical_json(cook))
    part = bundle.get("participants") or {}
    dev = (rec.get("device") or {}).get("input_kw") or {}
    if rec.get("status") != "computed" or not part or dev.get("value") is None:
        return {"status": "not_evaluated", "reason": rec.get("reason")}
    kept = kept_share(state).get("households", 1.0)
    return {
        "status": "computed",
        "participants": float(part["value"]) * kept,
        "participants_tag": part.get("tag") or "default",
        "participants_note": (
            "block 3's P50 participants at the plateau, before the adoption ramp (the check's "
            "worst year)"
            + (
                f", times the {kept:.0%} of households the connection cost cap keeps"
                if kept < 1
                else ""
            )
        ),
        "device_kw": float(dev["value"]),
        "device_tag": dev.get("tag") or "proxy",
        "device_note": dev.get("note") or "",
    }


def loss_levels(state: RunState) -> dict[str, Any] | None:
    """What block 6 reads of block 7's losses: the load losses of the chosen network at a fifth,
    half and all of the peak, its no-load losses, the design year its power flows stand for and
    which network it is; None when block 7 did not design one (block 6 then serves the meters
    alone)."""
    if "block7" not in state.results:
        return None
    b7 = output_json(state, "block7")
    if b7.get("status") != "computed":
        return None
    lo = b7.get("losses") or {}
    return {
        "peak": _num(lo, "peak_kw"),
        "half": _num(lo, "half_load_kw"),
        "fifth": _num(lo, "fifth_load_kw"),
        "no_load_kw": _num(lo, "no_load_kw"),
        "design_year": int((b7.get("connected_set") or {}).get("design_year") or 0),
        # the load the three flows stand at (block7.losses_at_flow_peak); 0 off
        "reference_kw": _num(lo, "reference_peak_kw") or 0.0,
        "network": "MV+LV" if (b7.get("mv_option") or {}).get("chosen") == "mv_lv" else "LV",
    }


def network_losses(
    state: RunState, years: np.ndarray, total: np.ndarray, reference_kw: float | None = None
) -> tuple[dict[int, np.ndarray] | None, dict[str, Any]]:
    """Block 7's losses hour by hour in each year of the served load: the no-load
    losses every hour, and the load losses at the hour's load as a share of the peak
    block 7's power flows stand for, the served load's peak in block 7's design year
    (the run's, `reference_kw`, in the affordability loop's passes, whose network is the
    run's pruned). None, and no losses served, when block 7 designed no network."""
    from gisele.core.block7.network import load_losses_kw

    lv = loss_levels(state)
    if lv is None or not len(total):
        return None, {}
    by_year = {int(y): total[years == y] for y in sorted(set(years.tolist()))}
    if reference_kw is None and lv["reference_kw"]:
        reference_kw = float(lv["reference_kw"])
    if reference_kw is None:
        dy = lv["design_year"]
        if dy not in by_year:
            dy = max(by_year, key=lambda y: float(by_year[y].sum()))
        reference_kw = float(np.max(by_year[dy]))
    if reference_kw <= 0:
        return None, {}
    levels = {k: float(lv[k]) for k in ("peak", "half", "fifth")}
    no_load = float(lv["no_load_kw"])
    losses = {
        y: no_load + load_losses_kw(levels, load, reference_kw) for y, load in by_year.items()
    }
    info = {
        "no_load_kw": no_load,
        "peak_load_loss_kw": levels["peak"],
        "reference_peak_kw": reference_kw,
        "basis": f"block 7's {lv['network']} network: the no-load losses every hour, the "
        "load losses on the quadratic through its three power flows at each hour's load",
    }
    return losses, info


def supply_engine(params: RunParams) -> str:
    """The engine that sizes a run's supply: MicroGridsPy when the loop is re-run on it, block 6's
    LP otherwise, a batch run's too, with MicroGridsPy after the verdict or without it
    (`mgpy_after`)."""
    return "mgpy" if params.supply_engine == "mgpy" else "preview"


def mgpy_after_range() -> bool:
    """Whether MicroGridsPy starts only once the verdict's second line has landed on both lenses
    (GISELE_MGPY_AFTER_RANGE=1). Off by default: the smoke's second line shares the run worker's
    four cores with both of MicroGridsPy's solves, and this is the fix being measured, not yet a
    default."""
    return os.environ.get("GISELE_MGPY_AFTER_RANGE", "0") == "1"


def mgpy_after(params: RunParams) -> bool:
    """Whether MicroGridsPy sizes and re-costs the loop's final point after the verdict: on every
    run on block 6's LP but a batch run left on its quick sizing (after the cost probe)."""
    return params.supply_engine == "preview"


# how long a run's call waits for its steps on the run worker: MicroGridsPy's solves run to
# convergence, held only by their two-hour safety limit (mgpy.safety_limit_s), so the call waits
# past it, five minutes inside the container's four hours
RUN_TIMEOUT_S = 14_100.0

# why a run is failed when a call restarted on a newer deploy finds it unfinished
REPLACED = "the server computing this run was replaced by a new deploy"

# how many times a submitted set of changes looks for, then claims, its run's id:
# two submissions racing need two looks, the loser's second finding the winner's row
CHANGE_CLAIMS = 3


def started_by_other_code(run: Mapping[str, Any]) -> bool:
    """Whether another code started the run: its row records a git sha or a code version
    that is not this process's. A sha nobody knows ("unknown", or none) reads as the same."""
    sha, here = run.get("git_sha"), git_sha()
    if sha not in (None, "", "unknown") and here != "unknown" and sha != here:
        return True
    version = run.get("code_version")
    return bool(version) and version != CODE_VERSION


def run_solar(state: Any) -> dict[str, Any]:
    """The solar year a run sized on, from block 5's record (a cached block 5 included),
    else the run's own fetch; none when neither has one (block 5 failed: PVGIS gave no year
    and the switch was off)."""
    from gisele.core.solar import solar_source

    try:
        rec = (output_json(state, "block5").get("resource") or {}).get("solar_source")
    except KeyError:
        rec = None
    fut = getattr(state.data, "_futures", {}).get("solar")
    fetched = (
        solar_source(fut.result().provenance)
        if fut is not None and fut.done() and fut.exception() is None
        else None
    )
    if rec:
        # block 5 keeps no read time (its bytes repeat); the run's own read of the point has it
        out = dict(rec)
        if fetched and fetched.get("source") == out.get("source") and fetched.get("retrieved_at"):
            out["retrieved_at"] = fetched["retrieved_at"]
        return out
    return fetched or {"source": None, "label": None, "tag": None}


def plot_fit_on(params: RunParams) -> bool:
    """Whether the plot-PV loop runs: block 5's Study options switch `plot_fit_loop`, on by
    default."""
    from gisele.core.block5.siting import PARAMS as P5

    return bool(resolve(P5, params.for_block("block5"), "block5")["plot_fit_loop"].value)


def plot_reach_m(params: RunParams) -> float:
    """How far the plot-PV loop's pass reads block 5's layers: its wider search, never less than its
    own."""
    from gisele.core.block5.siting import PARAMS as P5

    p = resolve(P5, params.for_block("block5"), "block5")
    return max(float(p["wide_search_m"].value), float(p["search_buffer_m"].value))


def wind_option(params: RunParams) -> bool:
    """Whether block 5 reads wind at the hub: the Study options switch "Wind reading", block 5's
    `wind_option`."""
    from gisele.core.block5.siting import PARAMS as P5

    return bool(resolve(P5, params.for_block("block5"), "block5")["wind_option"].value)


def wind_inputs(state: RunState) -> Any:
    """Block 5's wind reading as block 6 sizes it, or None with `wind_option` off: each placement's
    classes that pass the entry rule there, each with its net output per kW every hour, the generic
    curve on its hub's hours with the losses applied once (block 5's parameters). A class without
    hours is not sized: missing weather is never calm weather."""
    if not wind_option(state.params):
        return None
    from gisele.core.block5.siting import PARAMS as P5
    from gisele.core.block5.wind import power_curve
    from gisele.core.block6 import wind_supply as ws

    reading = output_json(state, "block5").get("wind")
    if not isinstance(reading, dict):
        why = "not evaluated: block 5 wrote no wind reading"
        return ws.WindInputs(
            default=None,
            optimistic=None,
            note="block 5 wrote no wind reading",
            missing=(("plot", why), ("windiest", why)),
        )
    p5 = resolve(P5, state.params.for_block("block5"), "block5")
    cut_in, rated, cut_out = (
        float(p5[k].value) for k in ("wind_cut_in_ms", "wind_rated_ms", "wind_cut_out_ms")
    )
    retained = 1.0 - float(p5["wind_losses_pct"].value) / 100.0
    series = resource_series(state)
    cases: dict[str, Any] = {}
    missing: dict[str, str] = {}
    for pl in reading.get("placements") or []:
        kind = str(pl.get("placement"))
        classes = []
        lacks: list[str] = []
        for c in pl.get("classes") or []:
            name = str(c.get("turbine_class"))
            mean = c.get("hub_mean_ms") or {}
            if mean.get("value") is None:
                lacks.append(f"{name}: no hub mean ({mean.get('note') or 'not evaluated'})")
                continue
            if not (c.get("entry") or {}).get("passes"):
                continue
            hours = series.get(f"wind_ms_{kind}_{float(c['hub_m']):g}m")
            if hours is None:
                lacks.append(f"{name}: passes the entry rule but has no hourly wind")
                continue
            classes.append(
                ws.WindClass(
                    name=str(c["turbine_class"]),
                    rated_kw=float(c["rated_kw"]),
                    hub_m=float(c["hub_m"]),
                    hub_mean_ms=float((c.get("hub_mean_ms") or {}).get("value") or 0.0),
                    capacity_factor=float((c.get("capacity_factor") or {}).get("value") or 0.0),
                    profile=power_curve(hours, cut_in, rated, cut_out) * retained,
                )
            )
        if classes:
            cases[kind] = ws.WindCase(
                placement=kind,
                label=str(pl.get("label") or kind),
                distance_m=float(pl.get("distance_m") or 0.0),
                classes=tuple(classes),
            )
        elif lacks:
            missing[kind] = (
                "not evaluated: " + "; ".join(lacks) + " (missing weather is never calm weather)"
            )
    return ws.WindInputs(
        default=cases.get("plot"),
        optimistic=cases.get("windiest"),
        atlas=str(reading.get("atlas") or ""),
        note=str(reading.get("note") or ""),
        missing=tuple(sorted(missing.items())),
    )


def biomass_held(state: RunState, hold: bool = False) -> Any:
    """With `hold` (the affordability loop's passes), the whole biomass units the run's own block 6
    chose on the full year with their stores priced, held and never searched again, as hydro's
    scheme is; a pass on the representative days could not price a store. None otherwise, or
    when the run's block 6 ran no whole-unit search."""
    if not hold or "block6" not in state.results:
        return None
    units = (output_json(state, "block6").get("biomass") or {}).get("units")
    if not isinstance(units, dict) or not isinstance(units.get("chosen"), dict):
        return None
    from gisele.core.block6.supply import BiomassHeld

    chosen = {str(pool): float(kw or 0.0) for pool, kw in units["chosen"].items()}
    return BiomassHeld(kw_by_pool=chosen, record=units)


BIOMASS_HELD_NOTE = "the run's block 6 choice, held on this pass and not searched again"


def wind_held(state: RunState, hold: bool = False) -> Any:
    """None otherwise, or when block 6 ran no search."""
    if not hold or "block6" not in state.results:
        return None
    d = (output_json(state, "block6").get("wind") or {}).get("default") or {}
    search = d.get("search")
    if not isinstance(search, dict) or d.get("status") not in ("built", "none_built"):
        return None
    from gisele.core.block6.supply import UNPRICED, WindHeld

    units = int(d.get("units") or 0)
    return WindHeld(
        turbine_class=d.get("turbine_class") if units > 0 else None,
        rated_kw=0.0,
        units=units,
        price_usd_kw=UNPRICED,
        npc_per_kw=UNPRICED,
        record=search,
    )


def hydro_inputs(state: RunState, hold: bool = False) -> Any:
    """Block 5's hydro schemes as block 6 sizes them, or None with `hydro_option` off. A single
    site's scheme is the reach the user confirmed; a batch's are the reaches that pass every test,
    with its own switch on, UNCONFIRMED. With `hold` (the affordability loop's passes), the scheme
    the run's own block 6 sized the run on is held, never chosen again."""
    if not hydro_option(state.params):
        return None
    from gisele.core.block6 import hydro_supply as hs

    held = None
    if hold and "block6" in state.results:
        reach = (output_json(state, "block6").get("hydro") or {}).get("run_sizing")
        held = None if reach is None else int(reach)

    reading = output_json(state, "block5").get("hydro_reaches")
    if not isinstance(reading, dict):
        return hs.HydroInputs(
            schemes=(), iso3=state.aoi.iso3, note="block 5 wrote no reaches reading", held=held
        )
    schemes = tuple(hs.SchemeIn.read(s) for s in reading.get("schemes") or ())
    note = None
    if not schemes:
        note = str(
            reading.get("confirmed_note")
            or reading.get("reason")
            or "no scheme: no reach confirmed, and no batch reach passes every test"
        )
    params = output_json(state, "block5").get("parameters") or {}
    gate = (params.get("hydro_gate_dry_kw") or {}).get("value")
    return hs.HydroInputs(
        schemes=schemes,
        iso3=state.aoi.iso3,
        note=note,
        held=held,
        bus=hydro_bus(state),
        gate_dry_kw=5.0 if gate is None else float(gate),
    )


def hydro_bus(state: RunState) -> Any:
    """E7: the mini-grid power house a scheme's tie runs to, block 5's proposed root frozen as the
    receiving bus, or where the run moved the power house (the plot picked, the user's point, block
    7's move), with the proposed root beside it when they differ. None when no point is known."""
    from gisele.core.block6 import hydro_supply as hs

    proposed = output_json(state, "block5").get("root") or {}
    picked = (
        output_json(state, "block5_pick").get("root") or {}
        if "block5_pick" in getattr(state, "results", {})
        else {}
    )
    root = picked if picked.get("lon") is not None else proposed
    if root.get("lon") is None or root.get("lat") is None:
        return None
    here = (float(root["lon"]), float(root["lat"]))
    first = (
        None
        if proposed.get("lon") is None or proposed.get("lat") is None
        else (float(proposed["lon"]), float(proposed["lat"]))
    )
    moved = first is not None and max(abs(here[0] - first[0]), abs(here[1] - first[1])) > 1e-9
    return hs.Bus(
        lon=here[0],
        lat=here[1],
        source=str(root.get("source") or ""),
        moved=moved,
        earlier=first if moved else None,
    )


def hydro_bus_key(state: RunState) -> Any:
    """What block 6 keys on for the tie's bus ("fresh sizing needs a way in"): with a hydro scheme
    in block 5's output, the run's pins of the power house (the plot picked, the user's point, block
    7's move), so a moved power house sizes the scheme again and never inherits the earlier root's
    result. None with no scheme or no pin, so every other run keys as before."""
    if not hydro_option(state.params) or "block5" not in getattr(state, "results", {}):
        return None
    reading = output_json(state, "block5").get("hydro_reaches")
    if not isinstance(reading, dict) or not reading.get("schemes"):
        return None
    p = state.params
    pins = {
        "plot_rank": p.plot_rank,
        "root_point": None if p.root_point is None else list(p.root_point),
        "moved": moved_source(p.power_house_move),
    }
    kept = {k: v for k, v in pins.items() if v is not None}
    return kept or None


def biomass_inputs(state: RunState) -> Any:
    """Block 5's biomass reading as block 6 sizes it, or None with `biomass_option` off: each fuel
    the reading found, with its year of net electricity and the fuel's mass a net kWh on block 5's
    one conversion route (dry residue at `gasifier_kg_per_kwh`; fresh dung at one over
    `biogas_m3_per_kg` times `biogas_kwh_per_m3`). A fuel without its dataset is left out, never
    read as zero."""
    if not biomass_option(state.params):
        return None
    from gisele.core.block6 import biomass_supply as bs

    reading = output_json(state, "block5").get("biomass")
    if not isinstance(reading, dict):
        return bs.BiomassInputs(fuels=(), note="block 5 wrote no biomass reading")
    fuels = []
    missing: list[tuple[str, str]] = []
    for pool, key in (("residues", "residues"), ("dung", "biogas")):
        f = reading.get(key) or {}
        if not f.get("available"):
            continue
        kg, why = fuel_kg_per_kwh(pool, f)
        if kg is None:
            missing.append((pool, why))
            continue
        # the seasonal residue limit: the residues as cohorts, their total the gasifier's year; a
        # crop with no calendar is not in it
        season = f.get("season") if pool == "residues" else None
        cohorts: tuple[Any, ...] = ()
        if isinstance(season, dict):
            cohorts = tuple(
                bs.FuelCohort(
                    crop=str(c["crop"]),
                    released=str(c["released"]),
                    expires=str(c["expires"]),
                    kwh=float(c["kwh"]),
                    release=int(c["release_index"]),
                    usable=int(c["usable_days"]),
                )
                for c in season.get("cohorts") or []
            )
        fuels.append(
            bs.BiomassFuel(
                pool=pool,
                budget_kwh=float(
                    season.get("kwh_year") or 0.0
                    if isinstance(season, dict)
                    else f.get("kwh_year") or 0.0
                ),
                fuel_amount=float(f.get("fuel_amount") or 0.0),
                fuel_unit=str(f.get("fuel_unit") or ""),
                kg_per_kwh=kg,
                source=str(f.get("source") or ""),
                cohorts=cohorts,
                opening=str(season.get("opening") or "steady")
                if isinstance(season, dict)
                else "steady",
                **(_season_left_out(season) if isinstance(season, dict) else {}),
            )
        )
    return bs.BiomassInputs(
        fuels=tuple(fuels),
        attributions=tuple(dict(a) for a in reading.get("attributions") or []),
        note=str(reading.get("note") or ""),
        missing=tuple(missing),
    )


def _season_left_out(season: dict[str, Any]) -> dict[str, Any]:
    """The seasonal residue limit's flag and what block 5 left out of it, with each reason: block 6
    then says a fuel with no cohort dated is not evaluated, never sized on a zero budget."""
    from gisele.core.block6 import biomass_supply as bs

    return {
        "seasonal": True,
        "left_out": tuple(
            bs.LeftOut(
                crop=str(r.get("crop") or ""),
                residue_t=float(r.get("residue_t") or 0.0),
                kwh=float(r.get("kwh") or 0.0),
                reason=str(r.get("reason") or ""),
            )
            for r in season.get("not_evaluated") or []
            if isinstance(r, dict)
        ),
        "season_reason": str(season.get("reason") or ""),
    }


def fuel_kg_per_kwh(pool: str, fuel: Mapping[str, Any]) -> tuple[float | None, str]:
    """A fuel's mass at the plant gate a net kWh, read from the reading's own named conversion on
    block 5's feedstock contract, never rebuilt from the settings or from rounded totals: dry
    residue at the gasifier's kg a net kWh; fresh dung at one over its m3 of raw biogas a kg times
    the net kWh a m3. A conversion that is missing, not finite or not positive leaves the fuel not
    evaluated, with why, never a zero coefficient."""
    from gisele.core.block5.biomass import CONTRACT

    if fuel.get("contract") != CONTRACT:
        return None, f"the reading's {pool} record is not on block 5's {CONTRACT} contract"
    conv = fuel.get("conversion") or {}

    def usable(x: Any) -> float | None:
        try:
            v = float(x)
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) and v > 0 else None

    if pool == "residues":
        kg = usable(conv.get("value"))
        if kg is None:
            return None, (
                f"the gasifier's conversion ({conv.get('value')!r} kg a net kWh) is not a "
                "usable positive number"
            )
        return kg, ""
    kwh_m3, m3_kg = usable(conv.get("value")), usable(conv.get("m3_per_kg"))
    if kwh_m3 is None or m3_kg is None:
        return None, (
            f"the biogas conversion ({conv.get('m3_per_kg')!r} m3 a kg, "
            f"{conv.get('value')!r} net kWh a m3) is not a usable positive number"
        )
    return 1.0 / (m3_kg * kwh_m3), ""


def wind_reach_m(params: RunParams) -> float:
    """How far around the site the wind reading's cells reach: the plot search (the wider
    one on the plot-PV loop's pass) plus the optimistic case's search."""
    from gisele.core.block5.siting import PARAMS as P5

    p = resolve(P5, params.for_block("block5"), "block5")
    return plot_reach_m(params) + float(p["wind_search_m"].value)


def wind_digest(ctx: DataContext, aoi: AOI) -> str:
    """The wind reading's datasets for the site's country: the atlas's 10 m layer, kept out of the
    catalogue digest so a run with the switch off keeps its key. The 50 m layer is in the catalogue
    already."""
    from gisele.data import resource

    rows = [
        (e.dataset_id, e.version, e.iso3 or "", e.checksum or "")
        for e in ctx.catalogue.entries
        if not e.superseded_by
        and e.iso3 in (None, aoi.iso3)
        and e.dataset_id in resource.WIND_DATASETS
    ]
    return canonical.digest(sorted(rows))


# the datasets the biomass reading reads, from productive use v2's catalogue
BIOMASS_DATASETS = ("mapspam-2020", "glw4")
# the calendar the seasonal residue limit reads, keyed only with it on
SEASON_CALENDAR_DATASET = "ggcmi-crop-calendar"


def biomass_option(params: RunParams) -> bool:
    """Whether block 5 reads crop residues and cattle dung: the Study options switch "Biomass
    reading", block 5's `biomass_option`."""
    from gisele.core.block5.siting import PARAMS as P5

    return bool(resolve(P5, params.for_block("block5"), "block5")["biomass_option"].value)


def hydro_option(params: RunParams) -> bool:
    """Whether block 5 reads the mapped streams near the site and their fall: the Study options
    switch "Hydro reading", block 5's `hydro_option`."""
    from gisele.core.block5.siting import PARAMS as P5

    return bool(resolve(P5, params.for_block("block5"), "block5")["hydro_option"].value)


def hydro_reach_m(params: RunParams) -> float:
    """The hydro reading's radius beyond the outline, m."""
    from gisele.core.block5.siting import PARAMS as P5

    return 1000.0 * float(
        resolve(P5, params.for_block("block5"), "block5")["hydro_radius_km"].value
    )


def residue_seasonal(params: RunParams) -> bool:
    """Whether the gasifier's residues are limited by season: the Study options switch "Seasonal
    residue limit", block 5's `residue_seasonal`, on by default, read only with the biomass reading
    on."""
    from gisele.core.block5.siting import PARAMS as P5

    return biomass_option(params) and bool(
        resolve(P5, params.for_block("block5"), "block5")["residue_seasonal"].value
    )


def biomass_reach_km(params: RunParams) -> float:
    """The biomass reading's disk beyond the outline's equivalent radius, km."""
    from gisele.core.block5.siting import PARAMS as P5

    return float(resolve(P5, params.for_block("block5"), "block5")["biomass_radius_km"].value)


def biomass_digest(ctx: DataContext, aoi: AOI, seasonal: bool = False) -> str:
    """The biomass reading's datasets for the site's country: MapSPAM 2020 and GLW4 from productive
    use v2's catalogue, which the shared catalogue digest leaves out, so block 5 keys on them only
    with the switch on."""
    from gisele.api.productive_v2 import v2_catalogue

    rows = [
        (e.dataset_id, e.version, e.iso3 or "", e.checksum or "")
        for e in v2_catalogue(ctx).entries
        if not e.superseded_by
        and e.iso3 in (None, aoi.iso3)
        and (
            e.dataset_id in BIOMASS_DATASETS
            or (seasonal and e.dataset_id == SEASON_CALENDAR_DATASET)
        )
    ]
    return canonical.digest(sorted(rows))


def households_fill(params: RunParams) -> bool:
    """Whether the run reads the homesteads with the districts short of the census filled: block 2's
    `households_fill_census`, on by default."""
    from gisele.core.block2.household_rule import fill_on

    return fill_on(params.for_block("block2"))


def homestead_caps(params: RunParams) -> bool:
    """Whether the run reads the homesteads grouped by rule 2, a building cap and a width limit by
    the main building's area: block 2's `homestead_caps_by_size`, on by default."""
    from gisele.core.block2.household_rule import caps_on

    return caps_on(params.for_block("block2"))


def solar_fallback(params: RunParams) -> bool:
    """Whether the run takes NASA POWER's year when PVGIS gives none: the Study options switch
    "Solar source when PVGIS is down", block 5's `solar_fallback_nasa`, off by default, so the run
    fails instead."""
    from gisele.core.block5.siting import PARAMS as P5

    return bool(resolve(P5, params.for_block("block5"), "block5")["solar_fallback_nasa"].value)


def worker_job(run_id: str) -> str:
    """The id of a run's job on the run worker."""
    return f"{run_id}/run"


def aoi_of(row: dict[str, Any]) -> AOI:
    """A site's AOI from its registry row."""
    card = SiteCard(**row["site_card"])
    geom = row["geom"]
    if geom.get("type") == "MultiPolygon" and len(geom["coordinates"]) == 1:
        geom = {"type": "Polygon", "coordinates": geom["coordinates"][0]}
    return AOI(
        geometry=geom,
        buffer_m=row["buffer_m"],
        crs=card.working_crs,
        iso3=row["iso3"],
        admin={},
        hash=row["aoi_hash"],
    )


def diesel_price(state: RunState) -> Value:
    """The diesel pump price: the country table's, or the user's edit."""
    row, prov = state.data.get("country")
    diesel = Value(
        value=float(row["diesel_usd_l"]) if row and row.get("diesel_usd_l") else 1.2,
        unit="USD/l",
        tag=Tag.PROXY if row and row.get("diesel_usd_l") else Tag.DEFAULT,
        sources=(f"{prov.dataset_id}@{prov.version}",),
        note="country table diesel pump price",
    )
    return _edited(diesel, state.params.for_block("block6").get("block6.diesel_usd_l"))


def size_supply(
    state: RunState,
    resolution: str = "full",
    lite: bool = False,
    loss_reference_kw: float | None = None,
    with_losses: bool = True,
) -> BlockOutput:
    """Block 6's output on the run's engine: block 6's LP, or MicroGridsPy in block 6's shape
    (`supply_engine`)."""
    if (
        supply_engine(state.params) == "mgpy"
        and not wind_option(state.params)
        and not biomass_option(state.params)
        and not hydro_option(state.params)
    ):
        from gisele.api.mgpy_run import mgpy_supply

        out: BlockOutput = mgpy_supply(state, resolution, lite, loss_reference_kw, with_losses)
        return out
    return _block6(state, resolution, lite, loss_reference_kw, with_losses)


def _block6_step(state: RunState) -> BlockOutput:
    return size_supply(state)


def _block6(
    state: RunState,
    resolution: str = "full",
    lite: bool = False,
    loss_reference_kw: float | None = None,
    with_losses: bool = True,
) -> BlockOutput:
    """Block 6 on the served load and block 7's losses; the affordability loop's passes
    size on the representative days (`resolution`) without sensitivities or frontier
    (`lite`), their losses scaled to the run's peak (`loss_reference_kw`); the preview on
    the meters alone (`with_losses` off)."""
    from gisele.core.block6.supply import run_supply

    inp = supply_inputs(state, resolution, lite, loss_reference_kw, with_losses)
    result = run_supply(inp)
    held_bio = inp.biomass_held
    if held_bio is not None and result.biomass:
        units = {**dict(held_bio.record), "held": BIOMASS_HELD_NOTE}
        result = result.model_copy(update={"biomass": {**result.biomass, "units": units}})
    files = {}
    if result.dispatch:
        cols = {"hour": pa.array(np.arange(8760, dtype=np.int16))}
        for name, arr in result.dispatch.items():
            cols[name] = pa.array(np.asarray(arr, dtype=np.float32))
        sink = io.BytesIO()
        pq.write_table(pa.table(cols), sink, compression="zstd")
        files["dispatch_8760.parquet"] = sink.getvalue()
    if result.timings:
        files["timings.json"] = json.dumps(result.timings, sort_keys=True).encode()
    out = result.model_copy(update={"dispatch": {}, "timings": {}})
    return BlockOutput(output=out, files=files)


def supply_inputs(
    state: RunState,
    resolution: str = "full",
    lite: bool = False,
    loss_reference_kw: float | None = None,
    with_losses: bool = True,
) -> Any:
    """Block 6's inputs as `_block6` sizes on them, for the step and its background check
    (`block6_wind_check`)."""
    from gisele.core import finance
    from gisele.core.block6.supply import SupplyInputs

    years, total = served_load(state)
    load_by_year = {int(y): total[years == y] for y in sorted(set(years.tolist()))}
    losses, losses_info = (
        network_losses(state, years, total, loss_reference_kw) if with_losses else (None, {})
    )
    series = resource_series(state)
    b5 = output_json(state, "block5")
    wind = (b5.get("flags") or {}).get("wind") or {}
    resource = b5.get("resource") or {}
    diesel = diesel_price(state)
    twin = twin_table(state)
    health = bool(len(twin)) and bool(np.any(twin.column("subtype") == "health"))
    return SupplyInputs(
        site_id=state.card.site_id,
        load_by_year=load_by_year,
        pv_per_kwp=series.get("typical", np.zeros(8760)),
        catalogue=cost_catalogue(state),
        diesel_usd_l=diesel,
        discount_rate=run_discount_rate(state),
        project_years=finance.project_years(state.params.for_block("finance")),
        config=state.params.supply,
        wind_flag=wind.get("value") if isinstance(wind.get("value"), bool) else None,
        has_health_facility=health,
        assumptions=state.params.for_block("block6"),
        asset_ageing=state.params.for_block("ws05"),
        resource_note=resource.get("note") if isinstance(resource, dict) else None,
        resolution="representative" if resolution == "representative" else "full",
        lite=lite,
        losses_by_year=losses,
        losses_info=losses_info,
        safety_margin=safety_margin(state),
        power_floor=floor_inputs(state),
        critical_by_year=critical_inputs(state),
        ecooking=ecooking_inputs(state),
        wind=wind_inputs(state),
        # E2: the affordability loop's passes hold block 6's machines, never searched again
        wind_held=wind_held(state, hold=lite and with_losses),
        biomass=biomass_inputs(state),
        # the affordability loop's passes (lite, with the network's losses) hold the run's
        # scheme; the preview (no losses) runs before block 6 and holds none
        hydro=hydro_inputs(state, hold=lite and with_losses),
        # and the run's whole biomass units, with the store its block 6 bought (step 4)
        biomass_held=biomass_held(state, hold=lite and with_losses),
    )


def block6_wind_check(state: RunState) -> BlockOutput:
    """After the pages, the every-count search with whole generator units on the inputs block 6
    sized on, beside the machines the pages' quick search chose. It never moves the run's numbers:
    where it chose other machines, Supply says so and offers the re-run with every count searched
    (`block6.wind_search_every_count`). Not needed, and nothing solved, when the run searched no
    wind, ran every count itself, or has whole units off.

    Since block6/32 it also sizes the two side cases block 6 leaves to it, wind's optimistic case
    and its low-price sensitivity: the run sized as the pages size it, then the side runs on it,
    their records under `sides`, as block 6 wrote them before. Beside the run and never its sizing,
    so no number on the pages moves."""
    import time
    from dataclasses import replace

    from gisele.core.block6 import wind_supply as ws
    from gisele.core.block6.supply import run_supply

    out = output_json(state, "block6")
    w = out.get("wind") or {}
    pages = (w.get("default") or {}).get("search")
    params = out.get("parameters") or {}

    def on(key: str) -> bool:
        v = params.get(key)
        return bool(v.get("value")) if isinstance(v, dict) else False

    reason = None
    if not isinstance(pages, dict):
        reason = ws.CHECK_NOT_NEEDED_NONE
    elif on("wind_search_every_count"):
        reason = ws.CHECK_NOT_NEEDED_EVERY
    elif not on("genset_units"):
        reason = ws.CHECK_NOT_NEEDED_OFF
    sides_needed = ws.sides_after_pages(w)
    if reason is not None and not sides_needed:
        return BlockOutput(output=_Raw({"status": "not_needed", "note": reason}))
    inp = supply_inputs(state)
    rec: dict[str, Any] = {"status": "not_needed", "note": reason}
    if reason is None:
        t0 = time.perf_counter()
        chk = run_supply(replace(inp, wind_check_only=True))
        seconds = time.perf_counter() - t0
        check = ((chk.wind or {}).get("default") or {}).get("search")
        if not isinstance(check, dict):
            rec = {"status": "not_needed", "note": ws.CHECK_NOT_NEEDED_NONE}
        else:
            assert isinstance(pages, dict)
            rec = ws.check_record(pages, check, seconds)
    files: dict[str, bytes] = {}
    if sides_needed:
        t1 = time.perf_counter()
        try:
            sides = run_supply(replace(inp, wind_sides_only=True))
            got = {k: v for k, v in (sides.wind or {}).items() if k in ("optimistic", "low_price")}
            timings = dict(sides.timings)
        except Exception as e:  # a side case never fails the check, as it never failed block 6
            why = f"the side cases could not be sized ({type(e).__name__}: {e})"
            got = {
                "optimistic": {"label": ws.OPTIMISTIC, "status": "not_evaluated", "note": why},
                "low_price": {"label": ws.LOW_PRICE, "status": "not_evaluated", "note": why},
            }
            timings = {}
        # each case block 6 left to the check, and only those
        left = {k for k in ("optimistic", "low_price") if ws.left_to_check(w.get(k))}
        rec["sides"] = {k: v for k, v in got.items() if k in left}
        seconds = round(time.perf_counter() - t1, 3)
        files["timings.json"] = json.dumps({**timings, "sides_s": seconds}, sort_keys=True).encode()
    return BlockOutput(output=_Raw(rec), files=files)


def block6_biomass_check(state: RunState) -> BlockOutput:
    """After the pages, the biomass units' count search with whole generator units, on the inputs
    block 6 sized on and the wind machines it chose, beside the units the pages' quick search chose.
    Since E3's clock it also holds the full year's candidates with their fuel stores, which the
    pages leave to it. It never moves the run's numbers: where it chose other units, Supply says so
    and offers the re-run with the full search on the pages (`block6.biomass_search_whole_units`).
    Not needed, and nothing solved, when the run searched no biomass units or ran the full search
    itself."""
    import time
    from dataclasses import replace

    from gisele.core.block6 import biomass_supply as bs
    from gisele.core.block6.supply import run_supply

    out = output_json(state, "block6")
    pages = (out.get("biomass") or {}).get("units")
    params = out.get("parameters") or {}

    def on(key: str) -> bool:
        v = params.get(key)
        return bool(v.get("value")) if isinstance(v, dict) else False

    reason = None
    if not isinstance(pages, dict) or "chosen" not in pages:
        reason = bs.CHECK_NOT_NEEDED_NONE
    elif on("biomass_search_whole_units"):
        reason = bs.CHECK_NOT_NEEDED_WHOLE
    # with whole generator units off the check is still needed: the pages leave the full
    # year's candidates with their stores to it (E3's clock)
    if reason is not None:
        return BlockOutput(output=_Raw({"status": "not_needed", "note": reason}))
    t0 = time.perf_counter()
    inp = replace(supply_inputs(state), biomass_check_only=True, wind_held=wind_held(state, True))
    chk = run_supply(inp)
    seconds = time.perf_counter() - t0
    check = (chk.biomass or {}).get("units")
    if not isinstance(check, dict):
        return BlockOutput(output=_Raw({"status": "not_needed", "note": bs.CHECK_NOT_NEEDED_NONE}))
    assert isinstance(pages, dict)
    return BlockOutput(output=_Raw(bs.check_record(pages, check, seconds)))


def _block6_preview(state: RunState) -> BlockOutput:
    """The supply sized on the meters alone as soon as the load and the cost cap land: block 6 on
    its representative days, no sensitivities, no network losses. Page 7 shows it until the full
    sizing replaces it; block 7 values each design's losses at its generation cost. It feeds neither
    block 8 nor block 9. On the MicroGridsPy engine (the loop re-run on it) MicroGridsPy sizes it
    too."""
    return size_supply(state, "representative", lite=True, with_losses=False)


def loss_value(state: RunState) -> float | None:
    """The supply preview's generation cost, USD/kWh, the value block 7 puts on the
    energy its designs lose; None when the preview sized nothing."""
    if "block6_preview" not in state.results:
        return None
    out = output_json(state, "block6_preview")
    if out.get("status") != "computed":
        return None
    v = _num(out, "lcoe_usd_kwh")
    return round(v, 4) if v > 0 else None


def _country_taxes(state: RunState) -> Any:
    """VAT, import duty and the solar exemption from the country table, tagged with the
    table's source; zero with a note where the country has no tax row yet."""
    from gisele.core.block8.costing import Taxes

    row, prov = state.data.get("country")
    row = row or {}
    src = (f"{prov.dataset_id}@{prov.version}",)
    note = row.get("tax_note") or "no tax row for this country in the country table: none applied"

    def rate(col: str) -> Value:
        raw = row.get(col)
        return Value(
            value=float(raw) if raw not in (None, "") else 0.0,
            unit="share",
            tag=Tag.DEFAULT,
            sources=src,
            note=note,
        )

    exempt = str(row.get("solar_exemption") or "").strip().lower() in ("true", "yes", "1")
    # the lines whose HS code has a row for the country; none yet
    from gisele.core.block8.costing import LineTax
    from gisele.data import tax_hs

    by_line = {
        line: LineTax(
            hs_code=str(t["hs_code"]),
            duty=t["duty"],
            vat=t["vat"],
            exempt=bool(t["exempt"]),
            basis=str(t["basis"]),
        )
        for line, t in tax_hs.line_taxes(row.get("iso3")).items()
    }
    return Taxes(
        vat=rate("vat_rate"),
        duty=rate("import_duty_rate"),
        solar_exemption=Value(value=exempt, tag=Tag.DEFAULT, sources=src, note=note),
        by_line=by_line,
    )


def _block8_assumptions(state: RunState) -> dict[str, Any]:
    """Block 8's edits."""
    return state.params.for_block("block8")


def lead_defaults(state: RunState, block: str) -> dict[str, tuple[Any, str]]:
    """The defaults the lens hands blocks 8 and 9: the operating model that leads under it, tagged
    default with its basis, which a user's edit still overrides."""
    from gisele.api.network_run import lead_models
    from gisele.core.block8.costing import mode_defaults
    from gisele.core.costs import DEFAULT_CATALOGUE_MODE

    defaults: dict[str, tuple[Any, str]] = {
        "operating_model": lead_models(state.params, lens_of(state))[block]
    }
    if block == "block8":
        defaults.update(
            mode_defaults(state.params.assumptions.get("catalogue.mode", DEFAULT_CATALOGUE_MODE))
        )
        # the planner's view is an economic analysis: no import duty and no VAT in its capital,
        # unless the user says otherwise (block 8's planner_tax_exempt)
        from gisele.core.block8.costing import PARAMS as P8
        from gisele.core.params import resolve as _resolve

        on = _resolve(P8, state.params.for_block("block8"), "block8")["planner_tax_exempt"].value
        if on is True and lens_of(state) == "planner":
            defaults["tax_exempt"] = (
                True,
                "the planner view is an economic analysis: its capital carries no import duty "
                "and no VAT; the investor view keeps both",
            )
    return defaults


def genset_equipment(b6: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """Block 6's chosen equipment price and provenance, when supplied."""
    units = b6.get("genset_units") or {}
    if not (units.get("on") or {}).get("value"):
        return None, None
    equipment = units.get("equipment_usd") or {}
    usd = equipment.get("value")
    return (float(usd), equipment.get("note")) if usd is not None else (None, None)


def plot_access(pick: dict[str, Any], p5: dict[str, Any]) -> tuple[float | None, str | None]:
    """The power-house plot's distance to the nearest mapped road that block 8 prices as an access
    track, or None and why it is not priced."""
    from gisele.core.block5.siting import priced_access_m

    rule = p5.get("road_exclusion")
    if (rule.get("value") if isinstance(rule, dict) else rule) is True:
        return None, (
            "the 300 m road rule (block5.road_exclusion, a sensitivity): the access track is "
            "not priced"
        )
    chosen = pick.get("chosen") if isinstance(pick, dict) else None
    if not chosen:
        return None, (
            "the power house is not on one of block 5's plots (placed by the user, or the load "
            "centre): its access is not priced"
        )
    m = chosen.get("access_road_m")
    if m is None:
        return None, chosen.get("access_note")
    priced = priced_access_m(float(m), p5)
    if priced is None:
        return None, f"the plot is {float(m):,.0f} m from a mapped road: no access track"
    return priced, None


def hydro_quantities(b6: Mapping[str, Any]) -> dict[str, Any]:
    """The hydro scheme block 6's run holds, as block 8's
    quantities: its bill line by line, its tie line and its label; none where block 6
    holds no scheme (the switch off, an unconfirmed scheme, a priced subtotal, no winner)."""
    from gisele.core.block8.costing import HydroBillLine

    held = (b6.get("hydro") or {}).get("run") or {}
    bill = tuple(
        HydroBillLine(
            item=str(x["item"]),
            label=str(x.get("label") or x["item"]),
            quantity=float(x["quantity"]),
            unit=str(x.get("unit") or ""),
            installed_usd=float(x["installed_usd"]),
            labour_usd=float(x.get("labour_usd") or 0.0),
            om_usd_year=float(x.get("om_usd_year") or 0.0),
            life_years=float(x["life_years"]),
            markup_eligible=bool(x.get("markup_eligible", True)),
        )
        for x in ((held.get("bill") or {}).get("lines") or ())
    )
    if not bill:
        return {}
    return {
        "hydro_bill": bill,
        "hydro_tie": held.get("tie_line"),
        "hydro_label": str(held.get("label") or "") or None,
    }


def biomass_fuel_years(
    procurement: Mapping[str, Any], horizon: int, built: bool
) -> tuple[float, ...]:
    """Block 6's consumed biomass fuel by year as block 8 charges it: the years block 6 recorded,
    year 1 on, which block 8 holds at the last to the horizon (`fuel_series`); none when no biomass
    genset is built. An earlier version filled every year block 6 had not recorded with zero."""
    from gisele.core.block8.costing import recorded_years

    return recorded_years(procurement.get("consumed_usd_by_year"), horizon) if built else ()


def _block8(state: RunState) -> BlockOutput:
    """Block 8 on blocks 3 to 7: the central bundle's connections (block 7 designs for
    the same set), block 6's sizes and dispatch, block 7's bill of quantities."""
    from gisele.core import finance
    from gisele.core.block7.catalogue import (
        ABC,
        MV_ACSR,
        MV_WIRES,
        NAYY,
        TX_1PH_SMALL,
        TX_3PH_SMALL,
        tx_row,
    )
    from gisele.core.block7.pricing import mv_line_row
    from gisele.core.block8.costing import CostInputs, Quantities, run_costs

    b3 = output_json(state, "block3")
    b4 = output_json(state, "block4")
    b5 = output_json(state, "block5")
    b6 = output_json(state, "block6")
    b7 = output_json(state, "block7")
    horizon = finance.project_years(state.params.for_block("finance"))

    def v(o: Any, *path: str, default: float = 0.0) -> float:
        for k in path:
            o = o.get(k) if isinstance(o, dict) else None
        if isinstance(o, dict):
            o = o.get("value")
        return float(o) if isinstance(o, (int, float)) and not isinstance(o, bool) else default

    bundle = bundle_of(b3, state.params)
    # less the customers the connection cost cap leaves out (block7_connect)
    share = kept_share(state)
    public = float(bundle.get("public_facilities") or 0) * share.get("public_facilities", 1.0)
    households = [
        float(r["connected"]["p50"]) * share.get("households", 1.0) for r in bundle["by_year"]
    ]
    productive = [
        max(float(r["users"]["p50"]) - float(r["new_entrepreneurs"]["p50"]), 0.0)
        * share.get("productive_users", 1.0)
        for r in b4.get("by_year", [])
    ]
    n = max(len(households), len(productive), horizon)
    households += [households[-1] if households else 0.0] * (n - len(households))
    productive += [productive[-1] if productive else 0.0] * (n - len(productive))
    connections = [households[i] + productive[i] + public for i in range(horizon)]
    # With the population growing in the mapped homesteads, the service drops follow the houses as
    # they connect, not the households; None without growth
    grown = grown_households(b3)
    buildings_by_year = (
        [households[i] / (grown[min(i, len(grown) - 1)] or 1.0) for i in range(horizon)]
        if grown
        else None
    )

    years, total = served_load(state)
    unserved = v(b6, "shares", "unserved")
    # the years the load and block 6's fuel record, each held at its last to the horizon by
    # block 8 (`run_costs`): a project that outlasts them is never billed at zero kWh or litres
    kwh = [
        float(total[years == y].sum()) * (1.0 - unserved)
        for y in range(1, recorded_count(years, horizon) + 1)
    ]

    sizes = b6.get("sizes") or {}
    from gisele.core.block8.costing import recorded_years

    fuel = list(recorded_years(b6.get("fuel", {}).get("litres_by_year") or {}, horizon))
    chem = str(b6.get("parameters", {}).get("battery_chemistry", {}).get("value") or "lfp")
    p5 = b5.get("parameters") or {}
    pv_kwp = v(sizes, "pv_kwp")
    field_m2 = pv_kwp * v(p5, "m2_per_kwp", default=8.0) * v(p5, "spacing_factor", default=1.5)

    notes: list[str] = []
    cost_id = {c.name: c.cost_id for c in (*ABC, *NAYY)}
    cable: dict[str, float] = {}
    unpriced: dict[str, float] = {}
    bill = b7.get("bill") or {}
    for name, m in (b7.get("cable_m") or {}).items():
        rid = cost_id.get(name)
        metres = v(m)
        if rid:
            cable[rid] = cable.get(rid, 0.0) + metres
        else:
            unpriced[name] = metres
    network_missing = None
    if b7.get("status") != "computed":
        network_missing = f"block 7: {b7.get('status')}, {b7.get('message') or 'no design'}"
    # the MV option's quantities, when block 7 chose MV+LV
    mv_record = b7.get("mv_option") or {}
    mv_q: dict[str, Any] = {}
    if b7.get("status") == "computed" and mv_record.get("chosen") == "mv_lv":
        design = mv_record.get("design") or {}
        system = str(design.get("system") or "three_phase")
        wires = MV_WIRES.get(system, 3) / 3.0
        ids = {c.name: str(c.cost_id) for c in MV_ACSR}
        mv_m = {name: v(m) for name, m in (b7.get("mv_cable_m") or {}).items()}
        mv_q = {
            "mv_line_row": mv_line_row(system, float(mv_record.get("mv_kv") or 33.0)),
            "mv_km": sum(mv_m.values()) / 1000.0,
            "mv_conductor_km": {
                ids[name]: m / 1000.0 * wires
                for name, m in mv_m.items()
                if name in ids and name != MV_ACSR[0].name
            },
            "transformers": int(v(bill, "transformers")),
            "transformer_kva": v(bill, "transformer_kva"),
            "transformer_units": {
                rid: v(bill, rid)
                for rid in [
                    *(str(tx_row(x, True)) for x in TX_1PH_SMALL),
                    *(str(tx_row(x, False)) for x in TX_3PH_SMALL),
                ]
                if rid in bill
            },
            "step_up_kva": v(bill, "step_up_kva"),
            "mv_reclosers": int(v(bill, "mv_reclosers")),
        }
    cset = b7.get("connected_set") or {}
    design_year = int(cset.get("design_year") or b6.get("design_year") or 1)
    supply = state.params.supply
    genset_usd, genset_source = genset_equipment(b6)
    access_m, access_note = plot_access(output_json(state, "block5_pick"), p5)
    # The default case's wind, with block 6's D O&M share and life
    wind_kw = v(sizes, "wind_kw")
    wind_default = (b6.get("wind") or {}).get("default") or {}
    # The biomass gensets, with block 6's D package prices, O&M and life, and the fuel on the run's
    # procurement case (consumed, or the committed D case)
    pars = b6.get("parameters") or {}
    gasifier_kw, biogas_kw = v(sizes, "gasifier_kw"), v(sizes, "biogas_kw")
    procurement = (b6.get("biomass") or {}).get("procurement") or {}
    bought = "committed" if procurement.get("case") == "committed" else "consumed"
    # The seasonal store block 6's chosen gasifier buys
    store = ((b6.get("biomass") or {}).get("units") or {}).get("store_bought") or {}
    hydro = hydro_quantities(b6)
    q = Quantities(
        wind_kw=wind_kw,
        wind_om_share=v(b6, "unit_costs", "wind_om_share") if wind_kw > 0 else 0.0,
        wind_life_years=v(b6, "unit_costs", "wind_life_years", default=20.0),
        # Block 6's whole machines at their installed class price
        wind_usd_kw=(
            v(b6, "unit_costs", "wind_usd_kw")
            if wind_kw > 0
            and ((b6.get("unit_costs") or {}).get("wind_price_installed") or {}).get("value")
            is True
            else 0.0
        ),
        wind_class=(wind_default.get("turbine_class") if wind_kw > 0 else None),
        wind_units=int(wind_default.get("units") or 0) if wind_kw > 0 else 0,
        gasifier_kw=gasifier_kw,
        gasifier_usd_kw=v(pars, "gasifier_genset_usd_kw") if gasifier_kw > 0 else 0.0,
        gasifier_om_share=v(pars, "gasifier_om_share") if gasifier_kw > 0 else 0.0,
        gasifier_life_years=v(pars, "gasifier_life_years", default=10.0),
        biogas_kw=biogas_kw,
        biogas_usd_kw=v(pars, "biogas_plant_usd_kw") if biogas_kw > 0 else 0.0,
        biogas_om_share=v(pars, "biogas_om_share") if biogas_kw > 0 else 0.0,
        biogas_life_years=v(pars, "biogas_life_years", default=15.0),
        biomass_fuel_usd_year=v(procurement, f"{bought}_usd_year")
        if gasifier_kw > 0 or biogas_kw > 0
        else 0.0,
        biomass_procurement=bought,
        biomass_fuel_usd_by_year=biomass_fuel_years(
            procurement, horizon, built=gasifier_kw > 0 or biogas_kw > 0
        ),
        biomass_store_m2=float(store.get("area_m2") or 0.0) if gasifier_kw > 0 else 0.0,
        biomass_store_usd_m2=float(store.get("usd_m2") or 0.0) if gasifier_kw > 0 else 0.0,
        pv_kwp=pv_kwp,
        pv_inverter_kw=v(sizes, "pv_inverter_kw"),
        battery_kwh=v(sizes, "battery_kwh_usable"),
        battery_inverter_kw=v(sizes, "battery_inverter_kw"),
        battery_chemistry=chem,
        genset_new_kw=v(sizes, "genset_new_kw"),
        genset_equipment_usd=genset_usd,
        genset_equipment_source=genset_source,
        genset_existing_kw=v(sizes, "genset_existing_kept_kw"),
        existing_genset_remaining_years=getattr(supply, "existing_genset_remaining_years", None),
        cable_m=cable,
        cable_unpriced_m=unpriced,
        poles=int(v(bill, "poles_total")),
        stays=int(v(bill, "stays")),
        earthing_sets=int(v(bill, "earthing_sets")),
        switches=int(v(bill, "switches_sectionalising")),
        breakers=int(v(bill, "breakers_feeder")),
        feeder_breakers_a={
            str(k): float(rating)
            for k, rating in ((b7.get("growth") or {}).get("breakers_grown_a") or {}).items()
        }
        if b7.get("status") == "computed"
        else {},
        trench_m=v(bill, "trench_road_verge_m") + v(bill, "trench_field_m"),
        lv_m=v(b7, "lengths", "cable_total_m"),
        drops=int(v(bill, "service_drops")),
        drop_m=v(bill, "service_drop_m"),
        meters_1ph=int(v(bill, "meters_single_phase")),
        meters_3ph=int(v(bill, "meters_three_phase")),
        households=int(cset.get("households_in_set_p50") or 0),
        productive=int(cset.get("productive_users") or 0),
        motor_equipment=tuple(
            (((b7.get("electrical") or {}).get("motor_starting") or {}).get("costed") or {}).get(
                "items"
            )
            or ()
        ),
        pv_field_m2=field_m2,
        access_road_m=access_m,
        access_note=access_note,
        **hydro,
        **mv_q,
    )
    offer = b3.get("offer") or {}
    row, _ = state.data.get("country")
    row = row or {}
    fx = row.get("fx_per_usd")
    result = run_costs(
        CostInputs(
            site_id=state.card.site_id,
            catalogue=cost_catalogue(state),
            quantities=q,
            connections_by_year=connections,
            buildings_by_year=buildings_by_year,
            second_step=b6.get("second_step") or None,
            design_year=design_year,
            wiring_operator_usd=v(offer, "wiring_operator_usd"),
            wiring_subsidy_usd=v(offer, "wiring_subsidy_usd"),
            wiring_note=f"block 3's offer: {offer.get('wiring_payer', {}).get('note') or ''}",
            fuel_litres_by_year=fuel,
            diesel_usd_l=Value(**(b6.get("fuel", {}).get("diesel_usd_l") or {"value": 0.0})),
            genset_hours_per_year=v(b6, "genset", "running_hours_per_year"),
            battery_life_years=v(b6, "battery", "life_years_used", default=10.0),
            genset_life_years=v(b6, "genset", "life_years_used", default=7.0),
            kwh_sold_by_year=kwh,
            discount_rate=run_discount_rate(state),
            taxes=_country_taxes(state),
            currency=row.get("currency") or None,
            fx_per_usd=float(fx) if fx else None,
            fx_basis=row.get("fx_basis") or None,
            assumptions=_block8_assumptions(state),
            uncounted=irrigation_points_kept(b4, share),
            asset_ageing=state.params.for_block("ws05"),
            ageing_ledger=b6.get("fuel", {}).get("asset_ageing"),
            seed=state.params.seed,
            project_years=horizon,
            notes=notes,
            network_missing=network_missing,
            defaults=lead_defaults(state, "block8"),
        )
    )
    files = {
        "capex.parquet": _table(
            [
                {
                    "line": x.line,
                    "group": x.group,
                    "item": x.item,
                    "quantity": x.quantity,
                    "unit": x.unit,
                    "unit_cost": float(x.unit_cost.value or 0.0),
                    "unit_cost_unit": x.unit_cost.unit or "",
                    "tag": x.unit_cost.tag.value if x.unit_cost.tag else "",
                    "source": ";".join(x.unit_cost.sources),
                    "amount_usd": float(x.amount_usd.value or 0.0),
                    "amount_p10": x.amount_usd.band.p10 if x.amount_usd.band else None,
                    "amount_p90": x.amount_usd.band.p90 if x.amount_usd.band else None,
                }
                for x in result.capex_lines
            ]
        ),
        "opex.parquet": _table(
            [
                {"line": o.line, "item": o.item, "year": y + 1, "usd": o.by_year[y]}
                for o in result.opex_lines
                for y in range(len(o.by_year))
            ]
        ),
        "replacements.parquet": _table([r.model_dump() for r in result.replacements]),
    }
    return BlockOutput(output=result, files=files)


def _num(o: Any, *path: str, default: float = 0.0) -> float:
    for k in path:
        o = o.get(k) if isinstance(o, dict) else None
    if isinstance(o, dict):
        o = o.get("value")
    return float(o) if isinstance(o, (int, float)) and not isinstance(o, bool) else default


def _block9(state: RunState) -> BlockOutput:
    """Block 9 on blocks 1, 3, 4, 6 and 8 (and the cost cap's kept shares)."""
    from gisele.core.block9.model import run_business

    result = run_business(block9_inputs(state))
    files = {}
    if result.annual:
        files["annual.parquet"] = _table(
            [
                dict(zip(result.annual.keys(), vals, strict=True))
                for vals in zip(*result.annual.values(), strict=True)
            ]
        )
    out = result.model_copy(update={"annual": None})
    return BlockOutput(output=out, files=files)


def mv_ceiling_kv(b1: Mapping[str, Any], block1_edits: Mapping[str, Any]) -> float:
    """The MV ceiling block 1 drew the grid connection point with: the one its output records, else
    its parameter under the run's edits."""
    mv = (b1.get("parameters") or {}).get("mv_max_kv")
    if isinstance(mv, dict) and mv.get("value") is not None:
        return float(mv["value"])
    from gisele.core.block1.context import PARAMS as P1

    return float(values(resolve(P1, block1_edits, "block1"))["mv_max_kv"])


def connection_point_label(kv: float) -> str:
    """The headline distance's label, with the run's own MV ceiling (33 kV by default)
    where it said "up to 66 kV" whatever the ceiling."""
    return f"grid connection point today (mapped MV line up to {kv:g} kV or substation)"


def irrigation_points_kept(b4: Mapping[str, Any], share: Mapping[str, float]) -> float:
    """Block 4's irrigation points (`productive_wiring.irrigation_points`) as block 8 counts
    them among its connections: each a productive user, at the cost cap's kept share."""
    n = float(((b4.get("irrigation_points") or {}).get("points")) or 0.0)
    return n * float(share.get("productive_users", 1.0)) if n else 0.0


def block9_inputs(state: RunState, lite: bool = False) -> Any:
    """Block 9's inputs from blocks 1, 3, 4, 6 and 8 (and the cost cap's kept shares):
    the demand by class and year, block 8's streams, the country row, the cost of
    capital, block 3's take-up curve, and the grid comparison's distances from block 1.
    `lite` for the affordability loop's passes: the tariffs and the gap, nothing else."""
    import ast

    from gisele.core import finance
    from gisele.core.block3.model import DEFAULT_BLOCKS, WEEKS_PER_MONTH
    from gisele.core.block8.costing import PARAMS as P8
    from gisele.core.block8.costing import staff_costs
    from gisele.core.block9 import cashflow as cf
    from gisele.core.block9 import grid as gm
    from gisele.core.block9.model import OPERATING_MODELS, BusinessInputs
    from gisele.core.block9.model import PARAMS as P9
    from gisele.core.costs import DEFAULT_CATALOGUE_MODE, V5_CATALOGUE_MODE

    b1 = output_json(state, "block1")
    b3 = output_json(state, "block3")
    b4 = output_json(state, "block4")
    b6 = output_json(state, "block6")
    b8 = output_json(state, "block8")
    fin = state.params.for_block("finance")
    horizon = finance.project_years(fin)
    share = kept_share(state)
    row, prov = state.data.get("country")
    row = dict(row or {})
    source = f"{prov.dataset_id}@{prov.version}"

    def pad(x: list[float], n: int) -> np.ndarray:
        x = list(x)[:n]
        return np.asarray(x + [x[-1] if x else 0.0] * (n - len(x)), dtype=np.float64)

    # demand by class and year, less the customers the cap leaves out, served
    bundle = bundle_of(b3, state.params)
    hh = pad(
        [float(r["connected"]["p50"]) * share.get("households", 1.0) for r in bundle["by_year"]],
        horizon,
    )
    years, total = served_load(state)
    table = pq.read_table(pa.BufferReader(state.results["block4"].files["load_8760.parquet"]))
    rp = table["residential_public_kw"].to_numpy().astype(np.float64) * share.get(
        "residential_public_load", 1.0
    )
    pr = table["productive_kw"].to_numpy().astype(np.float64) * share.get("productive_load", 1.0)
    served = 1.0 - _num(b6, "shares", "unserved")
    # the load's recorded years, the last held to the horizon (`pad`), never zero after it
    n_served = recorded_count(years, horizon)
    rp_y = pad([float(rp[years == y].sum()) * served for y in range(1, n_served + 1)], horizon)
    pr_y = pad([float(pr[years == y].sum()) * served for y in range(1, n_served + 1)], horizon)
    pub_y = np.minimum(
        _num(bundle, "public_kwh_day") * 365.0 * share.get("public_facilities", 1.0) * served, rp_y
    )
    streams = b8.get("streams") or {}
    conn = pad([float(x) for x in (streams.get("connections") or [0.0])[1:]], horizon)
    # a placed irrigation case's pumps: in block 8's connections, not behind a per-connection
    # figure; None where no irrigation case is placed
    points = irrigation_points_kept(b4, share)
    demand = cf.Demand(
        households=hh,
        kwh_residential=rp_y - pub_y,
        kwh_productive=pr_y,
        kwh_public=pub_y,
        connections=np.maximum(conn, hh),
        uncounted=np.full(horizon, points) if points else None,
    )
    # block 8's streams and shares
    lines = b8.get("capex_lines") or []
    amt = {
        k: sum(_num(x, "amount_usd") for x in lines if x.get("bought") == k)
        for k in ("imported", "local", "n/a")
    }
    # the local-content slider moves its share of the imported hardware to local; block 8 records it
    # only when set, so unset this is the default's split
    moved = _num((b8.get("parameters") or {}).get("local_content_share") or {}, "value")
    if moved > 0:
        hw = sum(
            _num(x, "amount_usd")
            for x in lines
            if x.get("bought") == "imported" and x.get("group") not in ("taxes", "soft")
        )
        amt["imported"] -= hw * min(moved, 1.0)
        amt["local"] += hw * min(moved, 1.0)
    priced = sum(amt.values())
    groups = (b8.get("capex") or {}).get("by_group") or {}
    capex_total = (b8.get("capex") or {}).get("total") or {}
    band = capex_total.get("band") or {}
    # each year's replacements' life, weighted by amount (block 8's rows)
    rep_amt = np.zeros(horizon + 1)
    rep_life = np.zeros(horizon + 1)
    for rep in b8.get("replacements") or []:
        y, life = int(rep.get("year") or 0), rep.get("life_years")
        if 0 <= y <= horizon and life:
            rep_amt[y] += float(rep.get("amount_usd") or 0.0)
            rep_life[y] += float(rep.get("amount_usd") or 0.0) * float(life)
    costs = cf.Costs(
        capex=pad(streams.get("capex") or [0.0], horizon + 1),
        opex=pad(streams.get("opex") or [0.0], horizon + 1),
        replacement=pad(streams.get("replacement") or [0.0], horizon + 1),
        capex_imported=amt["imported"] / priced if priced > 0 else 0.7,
        opex_imported=0.0,
        replacement_imported=1.0,
        replacement_life=np.divide(rep_life, rep_amt, out=np.zeros(horizon + 1), where=rep_amt > 0),
    )
    p9_in = values(resolve(P9, state.params.for_block("block9"), "block9"))
    residual = None
    if p9_in["residual_value"]:
        from gisele.core.block9.residual import LIFE_ROWS
        from gisele.core.block9.residual import residual as assets_left

        catalogue = cost_catalogue(state)
        lives = {k: float(catalogue[k].central) for k in LIFE_ROWS if k in catalogue}
        residual = assets_left(
            lines,
            b8.get("replacements") or [],
            lives,
            horizon,
            float(finance.discount_rate("public", row, fin, source).value or 0.06),
        )
    # staffing by operating model as block 8 costs it (its table, rates, size scaling and, the
    # sector's minimum wage at the country's exchange rate), so block 9 swaps like for like
    p8_in = resolve(
        with_defaults(P8, lead_defaults(state, "block8")), _block8_assumptions(state), "block8"
    )
    p8 = values(p8_in)
    cat = cost_catalogue(state)
    edited = p8_in["staffing"].tag != Tag.DEFAULT
    staff: dict[str, np.ndarray] = {}
    for model in OPERATING_MODELS:
        fx = row.get("fx_per_usd")
        roles = staff_costs(
            p8, cat, model, conn, edited, row.get("currency") or None, float(fx) if fx else None
        )
        yearly = np.sum(list(roles.values()), axis=0) if roles else np.zeros(horizon)
        staff[model] = np.concatenate([[0.0], yearly])
    # the cost of capital: the lens's, the investor's WACC whatever the lens, the social
    wacc = finance.discount_rate("investor", row, fin, source)
    social = finance.discount_rate("public", row, fin, source)
    comps = finance.components(row, fin, source)
    # block 3: the curve, the draws, the service levels, the spend
    curve = bundle.get("affordability_tariff") or {}
    draws = block3_draws(state)["connected"] * share.get("households", 1.0)
    levels = [(float(b.power_w), float(b.kwh_week) * WEEKS_PER_MONTH) for b in DEFAULT_BLOCKS]
    try:
        medians = ast.literal_eval(str(bundle["parameters"]["monthly_median_usd"]["value"]))
        spend = float(medians.get(amda_region(state.aoi.iso3), next(iter(medians.values()))))
    except (KeyError, ValueError, SyntaxError, StopIteration, AttributeError):
        spend = None
    ls = bundle.get("level_shares") or {}
    cum, level_w = 0.0, levels[0][0]
    for w, _ in levels:
        cum += float(ls.get(f"{w:g} W", 0.0))
        if cum >= 0.5:
            level_w = w
            break
    level_kwh = next(k for w, k in levels if w == level_w)
    # block 1: the grid's distances and the uncertainty flag
    ind = {i["key"]: i["value"] for i in b1.get("indicators") or []}
    flags = {f["key"]: f for f in b1.get("flags") or []}
    as_of, run_year = int(b1.get("as_of_year") or 0), int(state.card.run_year)

    # the grid route step's routes along the roads (soft: absent, block 9 falls back to
    # the straight line times the detour factor)
    routes: dict[str, Any] = {}
    if "grid_route" in state.results:
        gr = output_json(state, "grid_route")
        if gr.get("status") == "computed":
            routes = gr.get("routes") or {}

    def dist(key: str, ikey: str, label: str, kind: str) -> gm.Distance:
        v = ind.get(ikey) or {}
        km = v.get("value") if v.get("status") == "computed" else None
        r = routes.get(key) or {}
        return gm.Distance(
            key,
            label,
            None if km is None else float(km),
            v.get("note") or "",
            kind,
            route_km=None if km is None or not r else float(r["route_km"]),
            priced_km=None if km is None or not r else float(r["priced_km"]),
            road_share=None if km is None or not r else float(r["road_share"]),
            route_status=None if km is None or not r else str(r["status"]),
        )

    distances = [
        dist(
            "current",
            "grid.mapped.edge_km",
            connection_point_label(mv_ceiling_kv(b1, state.params.for_block("block1"))),
            "connection point",
        ),
        dist(
            "as_of",
            "grid.mapped_asof.edge_km",
            f"grid connection point as of {as_of}",
            "connection point",
        ),
        dist(
            "gridfinder",
            "grid.mv_model.edge_km",
            "gridfinder predicted MV line (estimate)",
            "predicted",
        ),
        dist(
            "hv_corridor",
            "grid.hv_corridor.edge_km",
            "HV corridor, needs a new substation",
            "hv corridor",
        ),
    ]
    p9 = values(resolve(P9, state.params.for_block("block9"), "block9"))
    for named in p9["grid_distances_named"] or []:
        distances.append(
            gm.Distance(
                "named",
                str(named.get("label")),
                float(named.get("km")),
                str(named.get("source") or ""),
                "published",
            )
        )
    unc = flags.get("grid_location_uncertain") or {}
    b6p = b6.get("parameters") or {}
    rows = {rid: r.central for rid, r in cat.items()}
    grid_in = gm.GridInputs(
        distances=distances,
        headline="as_of" if as_of and as_of < run_year else "current",
        uncertain=unc.get("state"),
        uncertain_evidence=unc.get("evidence") or [],
        peak_kw=float(total[years == int(b6.get("design_year") or 1)].max()) if len(total) else 0.0,
        kwh_by_year=demand.kwh(),
        network_capex_usd=_num(groups, "network") + _num(groups, "connections"),
        households_year5=float(hh[min(4, horizon - 1)]),
        connections_year5=float(demand.connections[min(4, horizon - 1)]),
        service_kwh_month=level_kwh,
        service_w=level_w,
        voll_usd_kwh=_num(b6p, "cost_of_lost_load_usd_kwh", default=1.0),
        minigrid_unserved_share=_num(b6, "shares", "unserved"),
        predicted_flag_text=str(p9["grid_predicted_flag_text"]),
        predicted_flag_country_note=str(
            (p9["grid_predicted_flag_country_notes"] or {}).get(state.aoi.iso3, "")
        ),
        predicted_flag_lit_text=str(p9["grid_predicted_flag_lit_text"]),
        settlement_lit_year=p9["grid_settlement_lit_year"],
        site_note=str(p9["grid_site_note"]),
        detour_factor=float(p9["grid_detour_factor"]),
        utility_rate_real=float(p9["utility_rate_real"]),
        # 06's sourced lines: the band is the row's own, terrain a sensitivity
        terrain_separate=state.params.assumptions.get("catalogue.mode", DEFAULT_CATALOGUE_MODE)
        != V5_CATALOGUE_MODE,
    )
    offer = b3.get("offer") or {}
    # the network's losses block 6 serves, for the line that prices them
    nl = b6.get("network_losses") or {}
    technical = (
        {
            "annual_kwh": _num(nl, "annual_kwh"),
            "share": _num(nl, "share"),
            "generation_cost_usd_kwh": _num(b6, "lcoe_usd_kwh"),
            "meter_kwh": _num(b6, "energy_kwh", "load_at_meters"),
            "year": int(b6.get("design_year") or 0),
        }
        if nl
        else None
    )
    return BusinessInputs(
        site_id=state.card.site_id,
        demand=demand,
        served_years=n_served,
        costs=costs,
        residual=residual,
        growing=bool(grown_households(b3)),
        offer_tariff_usd_kwh=_num(offer, "tariff_usd_per_kwh"),
        connection_fee_usd=_num(offer, "connection_fee_usd"),
        instalment_months=int(_num(offer, "instalment_months")),
        # the instalments carry the fee and the household's wiring after its upfront share; a block
        # 3 output from before keeps everything upfront
        upfront_share=_num(offer, "upfront_share", default=1.0),
        wiring_household_usd=_num(offer, "wiring_household_usd"),
        lens=lens_of(state),
        discount_rate=run_discount_rate(state),
        wacc=wacc,
        social_rate=float(social.value or 0.06),
        finance_components={k: float(comps[k].value) for k in finance.COUNTRY_COMPONENTS},
        # the debt's currency and the hedge's cost; hard by default
        debt_currency=str(comps["debt_currency"].value or "hard"),
        hedge_cost_points=float(comps["hedge_cost_points"].value or 0.0),
        country=row,
        country_source=source,
        capex_band=(float(band["p10"]), float(band["p50"]), float(band["p90"])) if band else None,
        tax_share_of_capex=_num(groups, "taxes") / max(_num(capex_total), 1.0),
        # block 8's VAT line alone, for the VAT recovery
        vat_share_of_capex=sum(_num(x, "amount_usd") for x in lines if x.get("line") == "vat")
        / max(_num(capex_total), 1.0),
        staff_by_model=staff,
        block8_model=str(p8["operating_model"]),
        consumption=(b3.get("wealth") or {}).get("consumption"),
        curve_x=[float(x) for x in curve.get("x") or []],
        curve_share=[float(b["p50"]) for b in curve.get("share") or []],
        offer_share=_num(curve, "current_share", "p50") if curve.get("current_share") else None,
        household_draws=draws,
        service_levels=levels,
        monthly_spend_usd=spend,
        diesel_usd_l=_num(b6, "fuel", "diesel_usd_l") or None,
        genset_kwh_per_litre=_num(b4.get("parameters") or {}, "genset_kwh_per_litre") or None,
        catalogue=rows,
        catalogue_bands={rid: (r.low, r.central, r.high) for rid, r in cat.items()},
        shs_product_facts={rid: r.product_facts for rid, r in cat.items() if r.product_facts},
        grid=grid_in,
        assumptions={**state.params.for_block("block9"), **state.params.for_block("ws07")},
        seed=state.params.seed,
        technical_losses=technical,
        lite=lite,
        defaults={
            **lead_defaults(state, "block9"),
            "public_tariff_usd_kwh": public_tariff_default(row),
        },
    )


def _table(rows: list[dict[str, Any]]) -> bytes:
    sink = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), sink, compression="zstd")
    return sink.getvalue()


def _edited(v: Value, raw: Any) -> Value:
    """A Value with the user's edit applied (a bare value is a what-if, a dict with
    "measured" a quote)."""
    if raw is None:
        return v
    value, measured = raw, False
    if isinstance(raw, dict) and "value" in raw:
        value, measured = raw["value"], bool(raw.get("measured"))
    return v.model_copy(
        update={
            "value": float(value),
            "tag": Tag.MEASURED if measured else Tag.USER,
            "note": f"entered by the user; default {v.value!r}: {v.note}",
        }
    )


# the catalogue rows each block reads, so an edited unit cost re-runs only the blocks
# that use it: block 6 prices the power house, block 7 the cables
# and the feeder breakers, block 8 every line (declared in gisele.core.graph)
BLOCK6_ROWS = frozenset(graph.BLOCK6_ROWS)


# the rows block 6 reads with the wind reading on: the turbine package, the tie line's life and O&M,
# and every row the tie can price
BLOCK6_WIND_ROWS = frozenset({"wind_small", "life_cable", "om_network"})


def _lv_row(key: str) -> bool:
    """An LV cable row: the tie's LV cable, priced at the next larger size where unpriced."""
    return key.split(".", 1)[1].startswith("lv_")


def block6_wind_rows(params: RunParams) -> set[str]:
    """The catalogue rows block 6 prices with the wind reading on: the turbine package, the
    tie line's life and O&M rows, block 7's poles, transformers and MV lines, and the two
    rows the tie's own settings name (`wind_tie_lv_row`, `wind_tie_mv_row`)."""
    from gisele.core.block6.supply import PARAMS as P6
    from gisele.core.block7.pricing import BLOCK7_ROWS

    p6 = resolve(P6, params.for_block("block6"), "block6")
    tie = {str(p6["wind_tie_lv_row"].value), str(p6["wind_tie_mv_row"].value)}
    return set(BLOCK6_WIND_ROWS) | set(BLOCK7_ROWS) | tie


def catalogue_edits(params: RunParams, block: str) -> dict[str, Any]:
    from gisele.core.costs import DEFAULT_CATALOGUE_MODE, V5_CATALOGUE_MODE
    from gisele.data.adapters import COST_CATALOGUE_06

    edits = params.for_block("catalogue")
    # the mode enters below, never as a user edit: v5 named keeps the keys runs had before,
    # so their stored steps are reused, and a revised mode carries 06's version
    mode = edits.pop("catalogue.mode", DEFAULT_CATALOGUE_MODE)
    # Every catalogue reader's key carries the regional table, with its version
    regional = edits.pop("catalogue.regional", None)
    if block == "block6":
        # with the rows it reads only with the wind reading on, whatever the switch: the
        # graph declares one set of readers, and an edit re-keys every step it declares.
        # A run with no catalogue edit, every default run, keys as before
        keep = set(BLOCK6_ROWS) | block6_wind_rows(params)
        edits = {k: v for k, v in edits.items() if k.split(".", 1)[1] in keep or _lv_row(k)}
    if block == "access":  # the plot ranking's access track
        edits = {k: v for k, v in edits.items() if k == "catalogue.access_track"}
    if block == "block7":  # the design and the connection cost cap: LV cables and the rest
        from gisele.core.block7.pricing import BLOCK7_ROWS

        edits = {
            k: v
            for k, v in edits.items()
            if k.split(".", 1)[1].startswith("lv_") or k.split(".", 1)[1] in BLOCK7_ROWS
        }
    if mode != V5_CATALOGUE_MODE:
        edits.update(
            {"catalogue.mode": mode, "catalogue.revised_version": COST_CATALOGUE_06.version}
        )
    if regional is not None:
        from gisele.data.regional_tables import COST_CATALOGUE_MOZ

        edits.update(
            {
                "catalogue.regional": regional,
                "catalogue.regional_table": hashlib.sha256(
                    COST_CATALOGUE_MOZ.package_text().encode("utf-8")
                ).hexdigest()[:16],
            }
        )
    return edits


def runners() -> dict[str, Callable[[RunState], BlockOutput]]:
    """The function that computes each declared step."""
    from gisele.api.affordability import affordability, affordability_range
    from gisele.api.grid_route import grid_route
    from gisele.api.income_feedback import block3_income, block4_income
    from gisele.api.mgpy_run import block6_mgpy
    from gisele.api.network_run import (
        block7,
        block7_chosen,
        block7_connect,
        block7_plots,
        block7_route,
        block7_search,
    )
    from gisele.api.rate_scenarios import block9_rates
    from gisele.api.sensitivity import row11_study
    from gisele.api.yield_record import row11_yield

    return {
        "block1": _block1,
        "block2": _block2,
        "block3": _block3,
        "block3_high": _block3_high,
        "block4": _block4,
        "block3_income": block3_income,
        "block4_income": block4_income,
        "block5": _block5,
        "block5_pick": _block5_pick,
        "block7_route": block7_route,
        "block7_connect": block7_connect,
        "block6_preview": _block6_preview,
        "block7_search": block7_search,
        "block7_chosen": block7_chosen,
        "block7": block7,
        "block6": _block6_step,
        "block8": _block8,
        "grid_route": grid_route,
        "block9": _block9,
        "block9_rates": block9_rates,
        "row11_yield": row11_yield,
        "row11_study": row11_study,
        "affordability": affordability,
        "affordability_range": affordability_range,
        "block6_mgpy": block6_mgpy,
        "block6_wind_check": block6_wind_check,
        "block6_biomass_check": block6_biomass_check,
        "block7_plots": block7_plots,
    }


def default_specs(income_feedback: bool = False) -> list[BlockSpec]:
    """The steps of a run as `gisele.core.graph` declares them, each after the steps it
    waits for (a step's thread looks its dependencies up when it starts)."""
    run = runners()
    return [
        BlockSpec(
            n.id,
            n.after,
            run[n.id],
            n.inputs,
            n.version,
            soft=n.soft,
            content_key=n.content_key,
            key_upstream=n.key_upstream,
            key_soft=n.key_soft,
            uses=n.uses,
            axes=n.axes,
            tolerant=n.tolerant,
            background=n.background,
        )
        for n in graph.nodes(income_feedback)
    ]


# ------------------------------------------------------------------ the orchestrator


def fail_run(registry: Registry, run_id: str, reason: str) -> None:
    """Mark a dead run and its unfinished blocks failed, with the reason, so the page
    says so and offers to start again instead of polling (also used by the deploy)."""
    for b in registry.get_blocks(run_id):
        if b["status"] in ("pending", "waiting", "running"):
            registry.upsert_block(
                run_id, b["block"], "failed", error=f"{reason}; start the run again"
            )
    registry.set_run_status(run_id, "failed")


def stopping() -> bool:
    """Whether this interpreter is shutting down."""
    import concurrent.futures.thread as cft
    import sys

    return bool(getattr(cft, "_shutdown", False)) or sys.is_finalizing()


class CutOff(RuntimeError):
    """A step that did not finish because its call was cut off: nothing is recorded, and
    the call the host restarts with the same input computes it."""


class _LRU:
    def __init__(self, capacity: int = 256) -> None:
        self._d: OrderedDict[str, bytes] = OrderedDict()
        self._lock = threading.Lock()
        self.capacity = capacity

    def get(self, key: str) -> bytes | None:
        with self._lock:
            v = self._d.get(key)
            if v is not None:
                self._d.move_to_end(key)
            return v

    def put(self, key: str, value: bytes) -> None:
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.capacity:
                self._d.popitem(last=False)


def fresh_key(key: str, run_id: str) -> str:
    """The key a fresh run is registered under: its own run id salts it, so `find_done_run` never
    hands it to another request."""
    return canonical.digest({"run_key": key, "fresh": run_id})


def derived_params(params: RunParams) -> RunParams:
    """A stored run's parameters as a run a user starts from it takes them: never fresh. The full
    recompute is a run of its own; a rerun, a move, a field return or an assumption change
    started from that run is a user's run, and reuses finished runs and cached steps as any other
    does."""
    return params.model_copy(update={"fresh": False})


def is_run_key(key: str, run: Mapping[str, Any]) -> bool:
    """Whether `key` is the stored run's own. A fresh run is registered under its key
    salted with its run id (`fresh_key`), which a key computed now never equals."""
    stored = run.get("run_key")
    if key == stored:
        return True
    return bool(run.get("run_id")) and fresh_key(key, str(run["run_id"])) == stored


def new_state(
    ctx: DataContext,
    pool: ThreadPoolExecutor,
    run_id: str,
    aoi: AOI,
    card: SiteCard,
    params: RunParams,
    cat: str,
    prefetch: bool = True,
) -> RunState:
    """A run's state on a fresh ledger of `ctx`: the run's own (`Orchestrator._state`), or
    the one a spawned child rebuilds for the range step (`range_process`, which reads each
    layer when a step asks for it, `prefetch` False)."""
    data = SiteData(
        ctx.for_run(),
        aoi,
        card,
        pool,
        as_of_year=params.as_of_year,
        country_edits=params.for_block("country"),
        solar_fallback=solar_fallback(params),
    )
    if params.plot_fit is not None:
        # the plot-PV loop's pass reads block 5's layers around its wider search
        data.wide, data.plot_reach_m = True, plot_reach_m(params)
    if wind_option(params):
        # the wind reading's cells and hours, with the switch on
        data.wind, data.wind_reach_m = True, wind_reach_m(params)
    if biomass_option(params):
        # the biomass reading's cells, with the switch on
        data.biomass, data.biomass_reach_km = True, biomass_reach_km(params)
        # the residue cohorts' calendar, with that switch on too
        data.residue_seasonal = residue_seasonal(params)
    if hydro_option(params):
        # the hydro reading's water lines and DEM over its radius
        data.hydro, data.hydro_reach_m = True, hydro_reach_m(params)
    # the homesteads with the districts short of the census filled, with the switch on
    data.homesteads_fill = households_fill(params)
    # the homesteads grouped by rule 2 (caps and width by the main building), with its switch on
    data.homesteads_caps = homestead_caps(params)
    if prefetch:
        data.prefetch()
    from gisele.core.block3.income import enabled

    return RunState(
        run_id, aoi, card, params, data, cat, income_feedback=enabled(params.assumptions)
    )


class Orchestrator:
    def __init__(
        self,
        registry: Registry,
        runs: ObjectStore,
        ctx: DataContext,
        profile: str,
        skip: tuple[str, ...] = (),
    ) -> None:
        self.registry = registry
        self.runs = runs
        self.ctx = ctx
        self.profile = profile
        self.specs: dict[str, BlockSpec] = {}
        self.pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="gisele-run")
        self.data_pool = ThreadPoolExecutor(max_workers=48, thread_name_prefix="gisele-data")
        self.io_pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="gisele-io")
        self.memory = _LRU()
        self.live: dict[str, RunState] = {}
        # the runs whose call was cut off here (`execute`), left unfinished
        self.cut_off: set[str] = set()
        self._move_lock = threading.Lock()
        # starts a run's computation away from this process: the hosted profile's run worker, a
        # remote function (nothing a run computes blocks the page). Called with the run's id once
        # its rows exist, it answers with the call's reference; the worker computes every step there
        # (`execute`) and this process only reads the results.
        self.launcher: Callable[[str], str | None] | None = None
        # a batch run's launcher, when it has its own: a remote function, on the
        # broad "us" region; the launcher above when None
        self.batch_launcher: Callable[[str], str | None] | None = None
        self.pv_launcher: Callable[[str], str | None] | None = None
        for spec in default_specs():
            # a step no other waits for may be left out (the test profile's MicroGridsPy);
            # the run key lists the steps, so such runs never share a key with full ones
            if spec.name not in skip:
                self.register(spec)

    def register(self, spec: BlockSpec) -> None:
        """Attach a block to the compute-ahead hook (blocks 4 to 13 later). Its
        dependencies must be registered first: a block's thread looks them up as it
        starts, and one submitted later would be missed."""
        late = [d for d in (*spec.depends_on, *spec.soft) if d not in self.specs]
        if late:
            raise ValueError(f"{spec.name} registered before {', '.join(late)}")
        self.specs[spec.name] = spec

    def specs_for(self, params: RunParams) -> dict[str, BlockSpec]:
        from gisele.core.block3.income import enabled

        if not enabled(params.assumptions):
            return self.specs
        on = {s.name: s for s in default_specs(True)}
        return {
            name: (
                replace(
                    self.specs[name],
                    depends_on=s.depends_on,
                    inputs=s.inputs,
                    soft=s.soft,
                    key_upstream=s.key_upstream,
                    key_soft=s.key_soft,
                    uses=s.uses,
                )
                if name in self.specs
                else s
            )
            for name, s in on.items()
            if name in self.specs or name in ("block3_income", "block4_income")
        }

    def step_names(self, params: RunParams | None = None) -> list[str]:
        """Every step a run computes, by its name in the registry and the run's folder: a shared
        step once, a step that varies on the lens once per lens, `<step>@<lens>`."""
        out: list[str] = []
        for spec in (self.specs_for(params) if params is not None else self.specs).values():
            if "lens" in spec.axes:
                out += [graph.branch_name(spec.name, lens) for lens in graph.LENSES]
            else:
                out.append(spec.name)
        return out

    @staticmethod
    def _name(state: RunState, spec: BlockSpec) -> str:
        """A step's name on this state: `<step>@<lens>` on a lens branch for a step that
        varies on the lens, its plain name otherwise."""
        if state.lens and "lens" in spec.axes:
            return graph.branch_name(spec.name, state.lens)
        return spec.name

    # -------------------------------------------------------------- keys
    def catalogue_digest(self, aoi: AOI) -> str:
        """The datasets a run can read: the bucket catalogue's entries for the site, and
        the tables shipped in the package (the country table, the productive-use types,
        the cost catalogue), so a new table version is a new key for every block."""
        from gisele.data import adapters, resource

        rows = [
            (e.dataset_id, e.version, e.iso3 or "", e.checksum or "")
            for e in self.ctx.catalogue.entries
            if not e.superseded_by
            and (e.iso3 in (None, aoi.iso3))
            and e.dataset_id not in adapters.PRODUCTIVE_V2_DATASETS
            and e.dataset_id not in resource.WIND_DATASETS
        ]
        rows.append((adapters.COUNTRY_TABLE.id, adapters.COUNTRY_TABLE.version, "package", ""))
        rows += [(t.id, t.version, "package", "") for t in adapters.PUBLISHED_TABLES]
        # tax by HS code: only for a country with rows, so the others keep their keys
        from gisele.data import tax_hs

        rows += tax_hs.digest_rows(aoi.iso3)
        # the dated plans keep their own index (gisele.data.grid_planned); block 1 reads them
        # for the grid-arrival evidence, so a new plan version is a new key
        from gisele.data import grid_planned

        plan = (
            grid_planned.planned_catalogue(self.ctx.public).current("grid-planned", aoi.iso3)
            if aoi.iso3 and self.ctx.public is not None
            else None
        )
        if plan is not None:
            rows.append((plan.dataset_id, plan.version, plan.iso3 or "", plan.checksum or ""))
        return canonical.digest(sorted(rows))

    def productive_v2_digest(self, aoi: AOI) -> str:
        """V2's datasets and tables, read when v2 sizing or appliance finance is enabled."""
        from gisele.api.productive_wiring import v2_digest

        return v2_digest(self.ctx, aoi)

    def run_key(self, aoi: AOI, params: RunParams, cat: str) -> str:
        """A run is reused only for the same site, parameters, catalogue and code, the code
        including every step's own version and its helpers' (a step change is a new run). V2's
        datasets enter the catalogue's digest when v2 or appliance finance reads its catalogue, and
        stay out with both off. The resolved public-facility switch is in every key, off
        included, so a later flip of its default never reuses a run computed the other way; adding
        it moved every run's key once. A preview salts the key with its app (`scope.key`),
        so it never reuses a production run, nor production one of its own."""
        from gisele.api.public_facilities import switch_value
        from gisele.core.block3 import household_edits
        from gisele.core.block4.appliance_finance import model_of

        if params.productive_v2 != "off" or model_of(params.assumptions) != "off":
            cat = canonical.digest([cat, self.productive_v2_digest(aoi)])
        if wind_option(params):
            # the atlas's 10 m layer, read with the wind switch on
            cat = canonical.digest([cat, wind_digest(self.ctx, aoi)])
        key_params = params.model_dump(mode="json", exclude={"field_of", "fresh"})
        if household_edits.KEY in params.assumptions:
            key_params["assumptions"] = household_edits.for_key(params.assumptions)
        if params.features:
            # Coordinates use full float precision, not display rounding: even a
            # sub-centimetre vertex move must invalidate its consuming steps.
            key_params["features"] = map_features.content(params.features)
        return scope.key(
            canonical.digest(
                {
                    "aoi": aoi.hash,
                    # provenance only, as `field_of` is: out of the key, so every run's key
                    # from before it stays the same
                    "params": key_params,
                    # A later default flip must not reuse a completed off-run.
                    "public_facilities": switch_value(params.assumptions),
                    "catalogue": cat,
                    "code": CODE_VERSION,
                    "blocks": {
                        name: [spec.code_version, *spec.uses]
                        for name, spec in sorted(self.specs_for(params).items())
                    },
                }
            )
        )

    def block_key(self, state: RunState, spec: BlockSpec) -> str:
        """A step's key from its declaration: its version and its helpers', the site, the dataset
        snapshot, the values of its declared inputs and the keys of its keyed upstream steps.
        Nothing else enters it. A preview salts it with its app (`scope.key`), so the step
        cache it reads and writes is its own."""
        key = canonical.digest(
            {
                "block": spec.name,
                "code": spec.code_version,
                "uses": list(spec.uses),
                "code_version": CODE_VERSION,
                "aoi": state.aoi.hash,
                "catalogue": state.catalogue_digest,
                "inputs": spec.key_inputs(state),
                "upstream": [
                    state.keys[d]
                    for d in (spec.depends_on if spec.key_upstream is None else spec.key_upstream)
                ],
                **(
                    {
                        "soft": [
                            state.keys.get(d, "absent")
                            for d in (spec.soft if spec.key_soft is None else spec.key_soft)
                        ]
                    }
                    if spec.soft
                    else {}
                ),
            }
        )
        return scope.key(key)

    @staticmethod
    def _content(state: RunState, spec: BlockSpec, sha: str) -> None:
        if spec.content_key:
            state.keys[spec.name] = canonical.digest({"block": spec.name, "output": sha})

    # -------------------------------------------------------------- runs
    def change_run_id(self, site_id: str, base_run_id: str, key: str) -> tuple[str, bool]:
        """Find the active submission or the next id after its failed attempts.

        A failed run is never handed back as the answer: an attempt is returned only while it is
        queued or running, or done with every step's output in the block cache. One that failed, or
        finished with an output kept out of the cache (MicroGridsPy's solve or pass failed), is
        passed over for the next id, so the same draft starts again inside the daily cap, as `POST
        /api/runs` tries again where `find_done_run` reuses nothing."""
        attempt = 0
        while True:
            token = canonical.digest([self.profile, site_id, base_run_id, key, attempt])[:24]
            run_id = f"r_changes_{token}"
            row = self.registry.get_run(run_id)
            if row is None:
                return run_id, False
            if row["status"] == "running" and self.settle_or_fail(
                row, self.registry.get_blocks(run_id)
            ):
                row = self.registry.get_run(run_id) or row
            failed = row["status"] == "failed" or (
                row["status"] == "done" and self.registry.kept_out_of_cache(run_id)
            )
            if not failed:
                return run_id, True
            attempt += 1

    def start_run(
        self,
        site_id: str,
        aoi: AOI,
        card: SiteCard,
        params: RunParams,
        batch_id: str | None = None,
        *,
        changes_from: str | None = None,
    ) -> tuple[str, bool]:
        """Start a run, or return the finished run with the same key. `batch_id` marks a block 13
        batch's run (kept off Home, deleted with its batch); it is not a parameter, so it never
        enters the run's key. A submitted set of changes claims one id in the registry before
        dispatching, including across API workers."""
        cat = self.catalogue_digest(aoi)
        key = self.run_key(aoi, params, cat)
        existing = None if params.fresh else self.registry.find_done_run(key)
        if existing:
            if params.batch:
                self._continue_again(existing, site_id, aoi, card, batch_id)
            return existing, True
        run_id = f"r_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
        # a claim that loses the insert to a concurrent one reads the winner's row on its
        # next look; a conflict on a row this app cannot read (another app's) would never
        # resolve, so the claim stops after a few looks rather than spin
        for _ in range(CHANGE_CLAIMS):
            if changes_from is not None:
                run_id, reused = self.change_run_id(site_id, changes_from, key)
                if reused:
                    return run_id, True
            created = self.registry.create_run(
                run_id,
                site_id,
                fresh_key(key, run_id) if params.fresh else key,
                self.profile,
                CODE_VERSION,
                git_sha(),
                params.seed,
                params.model_dump(mode="json"),
                self.runs.uri(layout.run_folder(run_id)),
                batch_id=batch_id,
                ignore_conflict=changes_from is not None,
            )
            if changes_from is None or created:
                break
        else:
            raise RuntimeError(f"the changed run's id {run_id} could not be claimed")
        try:
            for name in self.step_names(params):
                self.registry.upsert_block(run_id, name, "pending")
        except Exception:
            if changes_from is not None:
                with contextlib.suppress(Exception):
                    self.fail_run(run_id, "the changed run could not be prepared")
            raise
        if self._call(run_id, params.batch):
            return run_id, False
        self._launch(self._state(run_id, aoi, card, params, cat))
        return run_id, False

    def _call(self, run_id: str, batch: bool) -> bool:
        """The run computed by a call of its own on the run worker, with its job: the host restarts
        the call if its container goes, and the job's touches keep the run alive meanwhile. The run
        worker's own orchestrator has the launchers too, so a second run it starts (a moved power
        house, the plot-PV loop's pass, a loop re-run on MicroGridsPy) is such a call, not threads
        of the first run's call that die with its container. False
        where there is no launcher: the run is computed in this process."""
        launcher = (batch and self.batch_launcher) or self.launcher
        if launcher is None:
            return False
        job = worker_job(run_id)
        try:
            self.registry.put_job(job, run_id, "run", "worker", None, "starting")
            ref = launcher(run_id)
            self.registry.put_job(job, run_id, "run", "worker", ref, "running")
        except Exception as exc:  # the page says why rather than polling a run for ever
            why = f"the run worker could not be started: {type(exc).__name__}: {exc}"
            with contextlib.suppress(Exception):
                self.registry.put_job(job, run_id, "run", "worker", None, "failed", why)
            self.fail_run(run_id, why)
        return True

    def resume_next(self, run_id: str) -> str | None:
        """The run this one continues in, started again where nobody computes it: failed,
        or left running with no worker's touch. A call the host restarts for a first run it
        finds finished returns at once, and a second run computed in the first call's
        container died with it and was never resumed. The second run is resumed under its own id,
        so the first still points to it, every step it finished coming from the cache. Answers the
        run resumed, if any."""
        nxt = (self.registry.get_run(run_id) or {}).get("moved_to")
        cont = self.registry.get_run(str(nxt)) if nxt else None
        if cont is None or cont.get("status") == "done":
            return None
        own_call = any(j.get("block") == "run" for j in self.registry.get_jobs(str(nxt)))
        dead = (
            cont.get("status") == "failed"
            # with no call of its own, the first run's call computed it, and the call
            # restarted here means that one is gone: the watchdog's five minutes would
            # read it alive until after the host's restart, two minutes on
            or (not own_call and str(nxt) not in self.live)
            or self.orphan_reason(cont, self.registry.get_blocks(str(nxt))) is not None
        )
        if not dead:
            return None  # computed elsewhere, or still starting
        raw = cont.get("params") or {}
        params = RunParams.model_validate(json.loads(raw) if isinstance(raw, str) else raw)
        BATCH_LOG.info("%s resumes %s, its second run, left unfinished", run_id, nxt)
        if not self._call(str(nxt), params.batch):
            self.execute(str(nxt))
        return str(nxt)

    def _state(
        self, run_id: str, aoi: AOI, card: SiteCard, params: RunParams, cat: str
    ) -> RunState:
        return new_state(self.ctx, self.data_pool, run_id, aoi, card, params, cat)

    def _launch(self, state: RunState) -> None:
        """Every step of the run on this process's pools, and its finish."""
        self.live[state.run_id] = state
        # both lenses in the one run: blocks 0 to 5, the routing and the grid route once, every step
        # that varies on the lens once per lens on its branch
        branches = [state.branch(lens) for lens in graph.LENSES]
        # the background steps last, so every step they wait for is in `futures` first
        for spec in sorted(self.specs_for(state.params).values(), key=lambda s: s.background):
            if spec.trigger != "site_fixed":
                continue
            for s in branches if "lens" in spec.axes else [state]:
                s.futures[spec.name] = self.pool.submit(self._step, s, spec)
        self.pool.submit(self._finish, state)

    # -------------------------------------------------------------- the run worker
    # a worker computing a run touches it this often, so any API container sees it alive
    HEARTBEAT_S = 30.0
    HEARTBEAT_ALIVE_S = 120.0

    def execute(self, run_id: str, timeout: float = RUN_TIMEOUT_S) -> str:
        """A run whose rows the API created, computed here, on the run worker: its
        parameters and site read from the registry, every step computed as the API would,
        its outputs in the run's folder and its rows in the registry, touched every 30 s
        while it computes. Returns the run's final status.

        The host restarts a preempted call with the same input. A run the cut-off call left
        unfinished is computed again here, every step that finished there coming from the
        cache, and a run it had finished is not. A run another code started (a restart on
        a newer deploy) is failed with its reason, never computed here."""
        run = self.registry.get_run(run_id)
        if run is None:
            raise KeyError(f"no run {run_id}")
        status = str(run.get("status"))
        if status in ("done", "failed") and self.runs.exists(
            layout.run_file(run_id, "manifest.json")
        ):
            # finished by an earlier call, cut off after the run's last word, perhaps with
            # its second run unfinished
            with contextlib.suppress(Exception):
                self.registry.touch_job(worker_job(run_id), "done")
            with contextlib.suppress(Exception):
                self.resume_next(run_id)
            return status
        if started_by_other_code(run):
            # a call the host restarted on a newer deploy, which stops the old containers: this code
            # did not start the run, and a run computed by two codes would record only the first. It
            # is failed with its reason, the steps it finished kept as they were, and its page
            # offers to start it again. A run the deploy failed stays failed.
            if status != "failed":
                fail_run(self.registry, run_id, REPLACED)
            with contextlib.suppress(Exception):
                self.registry.touch_job(worker_job(run_id), "done")
            return "failed"
        self.cut_off.discard(run_id)
        if status == "failed":
            # failed while no worker computed it: a page's poll found no touch for two
            # minutes before the host restarted the call. This call computes it, so it is
            # running again
            self.registry.set_run_status(run_id, "running")
        site = self.registry.get_site(str(run["site_id"]))
        if site is None:
            raise KeyError(f"no site {run['site_id']} for run {run_id}")
        raw = run["params"]
        params = RunParams.model_validate(json.loads(raw) if isinstance(raw, str) else raw)
        aoi = aoi_of(site)
        state = self._state(
            run_id, aoi, SiteCard(**site["site_card"]), params, self.catalogue_digest(aoi)
        )
        job = worker_job(run_id)
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.HEARTBEAT_S):
                with contextlib.suppress(Exception):
                    self.registry.touch_job(job)

        self.registry.touch_job(job)
        heart = threading.Thread(target=beat, name=f"heartbeat-{run_id}", daemon=True)
        heart.start()
        deadline = time.time() + timeout
        try:
            self._launch(state)
            self.wait(run_id, timeout=timeout)
            # The call returns once every run it computes has finished.
            self.wait_all(deadline)
        except BaseException:
            # the call was cut off: the host preempting or stopping the container ends it with an
            # exception here while the steps go on in this process's threads, and its interpreter
            # shuts down. Every run computed here is left unfinished for the call the host restarts
            # with the same input
            self.cut_off.update([run_id, *self.live])
            raise
        finally:
            stop.set()
            # a touch in flight lands before the last word, never after it, where it would
            # write "running" over "done" and leave the job open
            heart.join(timeout=30.0)
            status = str((self.registry.get_run(run_id) or {}).get("status"))
            with contextlib.suppress(Exception):
                self.registry.touch_job(job, "done" if status in ("done", "failed") else status)
        if status in ("done", "failed"):
            # a call restarted mid-run finishes the first run, whose second run, started
            # by the call cut off, may have died with it
            with contextlib.suppress(Exception):
                self.resume_next(run_id)
        return status

    def _step(self, state: RunState, spec: BlockSpec) -> None:
        """A step of the run, then what its landing starts (`_after`), done or failed. A
        run whose call was cut off starts nothing: the restarted call does."""
        try:
            self._run_block(state, spec)
        except CutOff:
            raise
        except Exception as exc:
            self._unrecorded_failure(state, spec, exc)
            raise
        finally:
            if not self.is_cut_off(state.run_id):
                self._after(state, spec.name)

    def _unrecorded_failure(self, state: RunState, spec: BlockSpec, exc: Exception) -> None:
        """A step that raised outside the paths that record a failure (a registry or storage write,
        its key): recorded as failed with its error and logged, so it is never left pending with the
        error held in its future, and the step waiting on it says it did not finish (one run's
        investor lens, still pending)."""
        if spec.name in state.failures or self.is_cut_off(state.run_id):
            return
        error = f"{type(exc).__name__}: {exc}"[:2000]
        state.failures[spec.name] = error
        traceback.print_exc()
        with contextlib.suppress(Exception):
            self.registry.upsert_block(
                state.run_id, self._name(state, spec), "failed", error=error, finished_at=now()
            )

    def is_cut_off(self, run_id: str) -> bool:
        """Whether the run's call was cut off, or this interpreter is shutting down: a
        step that fails then is not recorded as failed, nor the run, so the run stays
        unfinished for the call the host restarts with the same input."""
        return run_id in self.cut_off or stopping()

    def _run_block(self, state: RunState, spec: BlockSpec) -> None:
        name = self._name(state, spec)
        if spec.background:
            self._after_pages(state, spec.name)
        for dep in spec.soft:
            if dep in state.futures:
                with contextlib.suppress(Exception):
                    state.futures[dep].result()
            if dep not in state.results:
                state.keys.pop(dep, None)  # an absent soft input keys as absent
        missing: list[str] = []
        for dep in spec.depends_on:
            if dep in state.futures:
                self.registry.upsert_block(state.run_id, name, "waiting")
                # a failed dependency is reported below, never left "waiting"
                with contextlib.suppress(Exception):
                    state.futures[dep].result()
            if dep not in state.results:
                if self.is_cut_off(state.run_id):
                    raise CutOff(f"{dep} did not finish: the call was cut off")
                if spec.tolerant:
                    missing.append(dep)
                    continue
                state.failures.setdefault(spec.name, f"{dep} did not finish")
                self.registry.upsert_block(
                    state.run_id,
                    name,
                    "failed",
                    error=f"{dep} did not finish",
                    finished_at=now(),
                )
                raise RuntimeError(f"{dep} did not finish")
        if missing:
            self._run_tolerant(state, spec, missing)
            return
        from gisele.api.income_feedback import compute_state

        view = compute_state(state, spec.name)
        key = self.block_key(view, spec)
        state.keys[spec.name] = key
        started = time.perf_counter()
        self.registry.upsert_block(state.run_id, name, "running", cache_key=key, started_at=now())
        # a full recompute reads no step from the cache
        hit = None if state.params.fresh else self.registry.cache_get(key)
        if hit is not None:
            try:
                out = self._load_cached(state, spec, hit["output_uri"])
                state.results[spec.name] = out
                self.registry.upsert_block(
                    state.run_id,
                    name,
                    "cached",
                    cache_key=key,
                    output_uri=hit["output_uri"],
                    output_sha256=hit["output_sha256"],
                    finished_at=now(),
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
                self._content(state, spec, str(hit["output_sha256"]))
                return
            except (NotFound, KeyError, ValueError):
                pass  # a cache entry whose files are gone: compute again
        if spec.name == "affordability" and range_process.enabled():
            # the lens's range child readies itself while the verdict computes
            range_process.warm(state, self.runs)
        try:
            if spec.name == range_process.STEP and range_process.enabled():
                # each lens's whole-range search in a spawned child of its own
                out = range_process.range_step(state, self.runs, lambda: spec.run(view))
            else:
                out = spec.run(view)
        except Exception as exc:
            if self.is_cut_off(state.run_id):
                raise CutOff(f"{type(exc).__name__}: {exc}"[:2000]) from exc
            state.failures[spec.name] = f"{type(exc).__name__}: {exc}"[:2000]
            self.registry.upsert_block(
                state.run_id,
                name,
                "failed",
                error=f"{type(exc).__name__}: {exc}"[:2000],
                finished_at=now(),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            traceback.print_exc()
            raise
        state.results[spec.name] = out
        uri, sha = self._store(state.run_id, name, out, spec.code_version)
        self._content(state, spec, sha)
        if out.key_note:
            state.keys[spec.name] = canonical.digest(
                {"key": state.keys[spec.name], "note": out.key_note}
            )
        self.registry.upsert_block(
            state.run_id,
            name,
            "done",
            cache_key=key,
            output_uri=uri,
            output_sha256=sha,
            finished_at=now(),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        if out.cache and not state.params.fresh:  # and writes none back
            self.registry.cache_put(key, name, uri, sha)

    def _after_pages(self, state: RunState, step: str | None = None) -> None:
        """A background step waits until every other step of the run has landed, done or failed, on
        both lenses: the verdict never shares the process with MicroGridsPy or the whole range's
        search. With GISELE_MGPY_AFTER_RANGE=1, MicroGridsPy waits for the second line too, so the
        range has the cores to itself (a measurement's switch, off by default)."""
        root = state.root
        for stored, fut in list(root.futures.items()):
            if graph.split_branch(stored)[0] in graph.background_steps():
                continue
            with contextlib.suppress(Exception):
                fut.result()
        if step == "block6_mgpy" and mgpy_after_range():
            for stored, fut in list(root.futures.items()):
                if graph.split_branch(stored)[0] == "affordability_range":
                    with contextlib.suppress(Exception):
                        fut.result()

    def _run_tolerant(self, state: RunState, spec: BlockSpec, missing: list[str]) -> None:
        """A tolerant step whose inputs failed (the affordability loop): it runs anyway and
        says so in its output, which is stored with the run and never cached, since its
        key cannot read the failed steps' keys."""
        name = self._name(state, spec)
        started = time.perf_counter()
        key = canonical.digest({"block": name, "run": state.run_id, "missing": missing})
        state.keys[spec.name] = key
        self.registry.upsert_block(state.run_id, name, "running", cache_key=key, started_at=now())
        out = spec.run(state)
        state.results[spec.name] = out
        uri, sha = self._store(state.run_id, name, out, spec.code_version)
        self.registry.upsert_block(
            state.run_id,
            name,
            "done",
            cache_key=key,
            output_uri=uri,
            output_sha256=sha,
            finished_at=now(),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def _after(self, state: Any, name: str) -> None:
        """What a step's landing starts: in any run with the switch on, the plot-PV loop
        after block 6; in a batch run, which has no page to offer it, a move of the power
        house after the plot search, the loop re-run on MicroGridsPy after MicroGridsPy's
        re-cost."""
        if name == "block6":
            self._plot_fit(state)
        if not state.params.batch:
            return
        if name == "block7_plots":
            self._batch_move(state)
        elif name == "block6_mgpy":
            self._batch_loop_on_mgpy(state)

    def _batch_move(self, state: Any) -> None:
        """When block 7's plot search recommends another of block 5's plots in a batch run, start
        the run again with that plot pinned, as if the user had moved the power house there: blocks
        1 to 5 come from the cache, and the plot, the grid route and every page follow it. The first
        run finishes as it was and points to the new one; both manifests record the move. An
        interactive run never moves by itself: pages 5 and 8 offer the move, which `apply_move`
        makes. The guards are `move_to`'s: at most one move a run, a power house the user placed
        never moves, never back to a plot already tried.

        The power house is the run's, shared by both lenses: the move waits until the plot search
        has landed on every lens, done or failed, then takes the planner's recommendation, the
        investor's when the planner's has none."""
        from gisele.api.network_run import move_to

        root = getattr(state, "root", state)
        on_branch = getattr(state, "lens", None) is not None
        views = [root.branch(lens) for lens in graph.LENSES] if on_branch else [state]
        with self._move_lock:
            if root.moved_to is not None or root.plot_fit is not None:
                return  # moved already, or the plot-PV loop continues the run
            if (self.registry.get_run(root.run_id) or {}).get("moved_to"):
                # continued already, by the call this one restarts: a second move started a second
                # continuation beside the first
                return
            if any(
                "block7_plots" not in v.results and "block7_plots" not in getattr(v, "failures", {})
                for v in views
            ):
                return  # another lens's plot search is still to land
            for v in views:
                if "block7_plots" not in v.results:
                    continue
                moved = move_to(
                    v.params,
                    v.run_id,
                    output_json(v, "block7"),
                    output_json(v, "block7_plots"),
                    output_json(v, "block5_pick"),
                )
                if moved is None:
                    continue
                params, move = moved
                if on_branch:  # the lens whose plot search recommended the move
                    move = {**move, "lens": v.lens}
                    params = params.model_copy(update={"power_house_move": move})
                new_id, _ = self.start_run(
                    root.card.site_id, root.aoi, root.card, params, self._batch_of(root.run_id)
                )
                root.moved_to = {"run_id": new_id, **move}
                self.registry.set_moved_to(root.run_id, new_id)
                return

    def _plot_fit(self, state: Any) -> None:
        """The plot-PV loop, by block 5's Study options switch `plot_fit_loop`: once block 6 has
        sized the PV on every lens, done or failed, the field and power house of the larger lens are
        tested against the plot the run chose (`gisele.core.block5.fit`). Where they fit, nothing
        happens. Where they do not, or no plot was found, the run starts again with that PV as block
        5's plot hint, blocks 1 to 4 from the cache and block 5 onward recomputed, in a run and a
        page alike, as a move of the power house does: the first run finishes as it was and points
        to the new one, and both manifests record why.

        Once a chain: the loop's own pass never loops again, so a field that still
        overflows there (block 6's PV moves with block 7's losses on the new plot) is
        said, not sized again. A plot or point the user chose, or a PV area they drew, is
        never replaced. A move of the power house (batch) comes first; the loop's pass
        drops it, since block 5's plots are new, and block 7 may move it again there."""
        from gisele.core.block5.fit import check

        if state.params.plot_fit is not None or not plot_fit_on(state.params):
            return
        params = state.params
        user_placed = params.root_point is not None or (
            params.plot_rank is not None and params.power_house_move is None
        )
        if user_placed or any(f.kind == "pv_area" for f in params.features):
            return
        root = getattr(state, "root", state)
        on_branch = getattr(state, "lens", None) is not None
        views = [root.branch(lens) for lens in graph.LENSES] if on_branch else [state]
        with self._move_lock:
            if root.moved_to is not None or root.plot_fit is not None:
                return
            if (self.registry.get_run(root.run_id) or {}).get("moved_to"):
                return  # continued already, by a call this one restarts
            if any("block6" not in v.results and "block6" not in v.failures for v in views):
                return  # another lens's block 6 is still to land
            if "block5" not in root.results:
                return
            b5 = output_json(root, "block5")
            pick = output_json(root, "block5_pick") if "block5_pick" in root.results else {}
            chosen = pick.get("chosen") or b5.get("chosen")
            kwps: dict[str, float | None] = {}
            for v in views:
                if "block6" in v.results:
                    sizes = output_json(v, "block6").get("sizes") or {}
                    raw = sizes.get("pv_kwp")
                    raw = raw.get("value") if isinstance(raw, dict) else raw
                    kwps[getattr(v, "lens", None) or "run"] = (
                        float(raw) if isinstance(raw, (int, float)) else None
                    )
            plot_m2 = float(chosen["area_m2"]) if chosen else None
            got = check(b5.get("parameters") or {}, plot_m2, kwps)
            if got.fits:
                return
            assert got.kwp is not None
            record = {
                "event": "plot-PV loop",
                "from_run_id": root.run_id,
                "kwp_hint": got.kwp,
                "lens": got.lens,
                "need_m2": got.need_m2,
                "plot_m2": plot_m2,
                "plot_rank": chosen.get("rank") if chosen else None,
                "kwp_by_lens": kwps,
            }
            if params.power_house_move is not None:
                record["move_dropped"] = params.power_house_move
            new_params = root.params.model_copy(
                update={
                    "plot_fit": record,
                    "plot_rank": None,
                    "power_house_move": None,
                    "power_house_tried": (),
                }
            )
            new_id, _ = self.start_run(
                root.card.site_id, root.aoi, root.card, new_params, self._batch_of(root.run_id)
            )
            root.plot_fit = {"run_id": new_id, **record}
            self.registry.set_moved_to(root.run_id, new_id)
            BATCH_LOG.info(
                "plot-PV loop: %s continues in %s; %.1f kWp on the %s lens needs %.0f m2, "
                "the plot holds %s",
                root.run_id,
                new_id,
                got.kwp,
                got.lens,
                got.need_m2 or 0.0,
                f"{plot_m2:.0f} m2" if plot_m2 is not None else "none",
            )

    def _continue_again(
        self, run_id: str, site_id: str, aoi: AOI, card: SiteCard, batch_id: str | None
    ) -> None:
        """A batch run found done by its key whose chain ends in a failed continuation (a moved
        power house, a loop re-run on MicroGridsPy) starts that continuation again, with its own
        parameters, and the run before it points to the new one. A batch site posted again after its
        worker stopped mid-continuation then computes what is missing, rather
        than reading the same failure."""
        seen: set[str] = set()
        while run_id not in seen:
            seen.add(run_id)
            nxt = (self.registry.get_run(run_id) or {}).get("moved_to")
            if not nxt:
                return
            cont = self.registry.get_run(str(nxt)) or {}
            if cont.get("status") == "done":
                run_id = str(nxt)
                continue
            if cont.get("status") != "failed":
                return  # still computing
            raw = cont.get("params") or {}
            params = RunParams(**(json.loads(raw) if isinstance(raw, str) else raw))
            new_id, _ = self.start_run(
                site_id, aoi, card, params, batch_id or self._batch_of(run_id)
            )
            self.registry.set_moved_to(run_id, new_id)
            return

    def _batch_of(self, run_id: str) -> str | None:
        """The batch a run belongs to, which the run it continues in inherits."""
        row = self.registry.get_run(run_id) or {}
        b = row.get("batch_id")
        return str(b) if b else None

    def _batch_loop_on_mgpy(self, state: Any) -> None:
        """A batch run waits for MicroGridsPy's re-cost of the verdict's point, and has no page to
        offer "re-run loop on MicroGridsPy": when the re-cost turns the loop's outcome on a lens,
        the site's run starts again on MicroGridsPy, the loop's passes included, blocks 1 to 5 from
        the cache. It waits until MicroGridsPy has landed on every lens, done or failed. A move of
        the power house comes first (the moved run re-costs its own verdict), a run already on
        MicroGridsPy never re-runs, and nothing re-runs twice. Logged as "loop re-run on
        MicroGridsPy" with both outcomes per lens, in both runs' manifests; the first run points to
        the new one as a move does."""
        if supply_engine(state.params) == "mgpy":
            return
        root = getattr(state, "root", state)
        on_branch = getattr(state, "lens", None) is not None
        views = [root.branch(lens) for lens in graph.LENSES] if on_branch else [state]
        with self._move_lock:
            if root.moved_to is not None or root.loop_rerun is not None or root.plot_fit:
                return
            if (self.registry.get_run(root.run_id) or {}).get("moved_to"):
                return  # continued already, by the call this one restarts
            if any(
                "block6_mgpy" not in v.results and "block6_mgpy" not in getattr(v, "failures", {})
                for v in views
            ):
                return  # another lens's MicroGridsPy is still to land
            outcomes: dict[str, Any] = {}
            for v in views:
                if "block6_mgpy" not in v.results:
                    continue
                verdict = output_json(v, "block6_mgpy").get("verdict") or {}
                if verdict.get("status") != "computed":
                    continue
                o = verdict.get("outcome") or {}
                outcomes[getattr(v, "lens", None) or "run"] = {
                    "kind": verdict.get("kind"),
                    "tariff_usd_kwh": verdict.get("tariff_usd_kwh"),
                    "preview": o.get("preview"),
                    "mgpy": o.get("mgpy"),
                    "flips": bool(o.get("flips")),
                    # the verdict's own offer: none with wind, biomass or a held hydro scheme in the
                    # run and none by itself where the re-run would turn readings off: that offer is
                    # the user's to take
                    "rerun_offered": verdict.get("rerun") is not None
                    and "assumptions" not in (verdict.get("rerun") or {}),
                }
            if not any(x["flips"] and x["rerun_offered"] for x in outcomes.values()):
                return
            record = {
                "event": "loop re-run on MicroGridsPy",
                "from_run_id": root.run_id,
                "outcomes": outcomes,
            }
            params = root.params.model_copy(update={"supply_engine": "mgpy", "loop_rerun": record})
            new_id, _ = self.start_run(
                root.card.site_id, root.aoi, root.card, params, self._batch_of(root.run_id)
            )
            root.loop_rerun = {"run_id": new_id, **record}
            self.registry.set_moved_to(root.run_id, new_id)
            BATCH_LOG.info(
                "loop re-run on MicroGridsPy: %s continues in %s; %s",
                root.run_id,
                new_id,
                "; ".join(
                    f"{lens}: {x['preview']} on the preview, {x['mgpy']} on MicroGridsPy "
                    f"at USD {x['tariff_usd_kwh']}/kWh"
                    for lens, x in outcomes.items()
                ),
            )

    def move_params(self, run_id: str, lens: str | None = None) -> RunParams | None:
        """The parameters of the move the user applies from pages 5 and 8: the run's own with block
        7's recommended plot pinned, the same pinned rerun a drag of the power house starts; None
        when the run has no move to make. The recommendation is the one of the lens the page shows
        (the planner's by default); a run saved before the lenses has its one."""
        from gisele.api.network_run import move_to

        run = self.registry.get_run(run_id)
        if run is None:
            return None
        branch = lens or graph.DEFAULT_LENS

        def read(block: str) -> dict[str, Any]:
            names = [graph.branch_name(block, branch), block]
            for name in names if graph.varies_on_lens(block) else [block]:
                try:
                    out: dict[str, Any] = json.loads(self.read(run_id, name, "output.json"))
                except (NotFound, StoreError):
                    continue
                return out
            return {}

        params = derived_params(RunParams(**(run.get("params") or {})))
        moved = move_to(params, run_id, read("block7"), read("block7_plots"), read("block5_pick"))
        return None if moved is None else moved[0]

    def _store(
        self, run_id: str, block: str, out: BlockOutput, step_version: str
    ) -> tuple[str, str]:
        """Write a block's output, layers, files and index, all in one parallel round; the output
        and layers stay in memory for the web app's next request. The index names the step's two
        versions beside the output, never in it: `step_version`, the executing step's
        `spec.code_version` (a lens branch's, its step's), and `output_format_version`, the format
        version the output prints."""
        body = canonical.canonical_json(out.output)
        writes: list[tuple[str, bytes, str | None]] = []
        key = layout.run_file(run_id, block, "output.json")
        self.memory.put(key, body)
        writes.append((key, body, "application/json"))
        for name, layer in out.layers.items():
            lb = layer_bytes(layer)
            lk = layout.run_file(run_id, block, "layers", f"{name}.json")
            self.memory.put(lk, lb)
            writes.append((lk, lb, "application/geo+json"))
        for name, data in out.files.items():
            writes.append((layout.run_file(run_id, block, name), data, None))
        index = {
            "layers": sorted(out.layers),
            "files": sorted(out.files),
            "sha256": canonical.sha256_hex(body),
            **step_versions.fields(step_version, out.output),
        }
        ik = layout.run_file(run_id, block, "index.json")
        ib = json.dumps(index).encode()
        self.memory.put(ik, ib)
        writes.append((ik, ib, "application/json"))
        list(self.io_pool.map(lambda w: self.runs.put_bytes(w[0], w[1], w[2]), writes))
        return self.runs.uri(layout.run_file(run_id, block)), canonical.sha256_hex(body)

    def _folder_key(self, uri: str) -> str:
        """A stored folder's key from its URI. A local store's file URI quotes the `@` of
        a lens branch's name (`block6%40planner`), so the key is read unquoted."""
        from urllib.parse import unquote

        base = self.runs.uri("")
        key = uri[len(base) :].lstrip("/") if uri.startswith(base) else uri.split("/", 3)[-1]
        return unquote(key)

    @staticmethod
    def _names(index: dict[str, Any]) -> list[str]:
        layers = [f"layers/{n}.json" for n in index["layers"]]
        return ["output.json", *layers, *(str(n) for n in index["files"])]

    def _read_folders(self, folders: list[str]) -> list[tuple[dict[str, Any], dict[str, bytes]]]:
        """Stored outputs' indexes and files, every read of each round in parallel (one
        round for the indexes, one for the files, never a pool task waiting on another)."""
        indexes = list(
            self.io_pool.map(lambda f: json.loads(self.runs.get_bytes(f"{f}/index.json")), folders)
        )
        wanted = [
            (f, n) for f, index in zip(folders, indexes, strict=True) for n in self._names(index)
        ]
        data = list(self.io_pool.map(lambda w: self.runs.get_bytes(f"{w[0]}/{w[1]}"), wanted))
        blobs: dict[str, dict[str, bytes]] = {f: {} for f in folders}
        for (f, n), b in zip(wanted, data, strict=True):
            blobs[f][n] = b
        return [(index, blobs[f]) for f, index in zip(folders, indexes, strict=True)]

    @staticmethod
    def _output_of(index: dict[str, Any], blobs: dict[str, bytes]) -> BlockOutput:
        layers: dict[str, Layer | dict[str, Any]] = {
            n: Layer(blobs[f"layers/{n}.json"]) for n in index["layers"]
        }
        files = {n: blobs[n] for n in index["files"]}
        return BlockOutput(
            output=_Raw(json.loads(blobs["output.json"])), layers=layers, files=files
        )

    def _remember(self, target: str, index: dict[str, Any], blobs: dict[str, bytes]) -> None:
        """A stored output and its layers in memory, for the web app's next request."""
        for n, b in blobs.items():
            if n == "output.json" or n.startswith("layers/"):
                self.memory.put(f"{target}/{n}", b)
        self.memory.put(f"{target}/index.json", json.dumps(index).encode())

    def _load_cached(self, state: RunState, spec: BlockSpec, uri: str) -> BlockOutput:
        """Reload a cached block into this run (its output feeds downstream blocks).

        Layers and files are copied byte for byte, so a cached run serves exactly
        what the run that computed them wrote."""
        [(index, blobs)] = self._read_folders([self._folder_key(uri)])
        out = self._output_of(index, blobs)
        if not step_versions.recorded(index) or step_versions.RECORDED in index:
            # an entry computed before the index named the versions, or named them only by a
            # backfill: this run records its own, the same key meaning the same step version,
            # the current spec's, and the format the output's own
            kept = {k: v for k, v in index.items() if k != step_versions.RECORDED}
            index = {**kept, **step_versions.fields(spec.code_version, out.output)}
        target = layout.run_file(state.run_id, self._name(state, spec))
        writes = [(f"{target}/{n}", b) for n, b in blobs.items()]
        writes.append((f"{target}/index.json", json.dumps(index).encode()))
        list(self.io_pool.map(lambda w: self.runs.put_bytes(w[0], w[1]), writes))
        self._remember(target, index, blobs)
        return out

    def _finish(self, state: RunState) -> None:
        ok = True
        for f in state.futures.values():
            try:
                f.result()
            except Exception:
                ok = False
        if not ok and self.is_cut_off(state.run_id):
            # no manifest and no status: the run stays unfinished, as do the steps the
            # cut-off stopped, for the call the host restarts with the same input
            self.live.pop(state.run_id, None)
            print(f"{state.run_id}: the call was cut off, the run is left unfinished", flush=True)
            return
        # every site fetch recorded, not only those a block waited for (a block served
        # from the cache reads nothing), so the ledger is the same on both profiles
        unsettled = state.data.settle()
        ledger = state.data.ctx.ledger
        self.registry.add_datasets(state.run_id, ledger.rows())
        manifest = {
            "run_id": state.run_id,
            "site": state.card.model_dump(mode="json"),
            "aoi": state.aoi.model_dump(mode="json"),
            "params": state.params.model_dump(mode="json"),
            "profile": self.profile,
            "code_version": CODE_VERSION,
            "git_sha": git_sha(),
            "seed": state.params.seed,
            # both lenses in the one run: a step that varies on the lens is stored once per lens,
            # `<step>@<lens>`
            "lenses": list(graph.LENSES),
            "catalogue": self.ctx.catalogue.snapshot(ledger.used()),
            "ledger": ledger.to_json(),
            "timings": state.data.timings,
            "fetches_unsettled": unsettled,
            "block_sha256": {
                b["block"]: b["output_sha256"] for b in self.registry.get_blocks(state.run_id)
            },
            # block 7 moved the power house: the run this one continues in, or the run this one
            # continues and the move
            "power_house_move": state.moved_to or state.params.power_house_move,
            # a batch run's loop re-run on MicroGridsPy: the run this one continues in and both
            # outcomes per lens, or the run this one re-runs
            "loop_rerun_on_mgpy": state.loop_rerun or state.params.loop_rerun,
            # the solar year the run sized on: PVGIS's service, version and dataset, or NASA POWER's
            # by the Study options switch, with its tag
            "solar": run_solar(state),
            "finished_at": now(),
        }
        if state.params.features:
            manifest["feature_ids"] = [f.id for f in state.params.features]
        # the plot-PV loop: the run this one continues in, or the run this one continues and why
        if state.plot_fit or state.params.plot_fit:
            manifest["plot_fit"] = state.plot_fit or state.params.plot_fit
        self.runs.put_bytes(
            layout.run_file(state.run_id, "manifest.json"),
            json.dumps(manifest, indent=2).encode(),
            "application/json",
        )
        self.registry.set_run_status(state.run_id, "done" if ok else "failed")
        self.live.pop(state.run_id, None)
        if ok:
            self._pv_after(state)

    def _pv_after(self, state: RunState) -> None:
        """Nothing waits on it: the run is done, its pages show, and PV layout says the plots are
        being computed. Off, the default, nothing starts."""
        from gisele.api.pv_siting import should_start

        if not should_start(state.params):
            return
        if state.moved_to is not None or state.plot_fit is not None or state.loop_rerun:
            return  # the run continues elsewhere: the last run of the chain is fitted
        if self.pv_launcher is not None:
            try:
                self.pv_launcher(state.run_id)
            except Exception:
                BATCH_LOG.exception("PV job: launch failed for %s", state.run_id)
            return
        threading.Thread(
            target=self._pv_local, args=(state.run_id,), name="pv-siting", daemon=True
        ).start()

    def _pv_local(self, run_id: str) -> None:
        from gisele.api.pv_siting import job

        try:
            job(self, run_id)
        except Exception:
            BATCH_LOG.exception("PV job: %s did not complete", run_id)

    # -------------------------------------------------------------- dead runs
    # A run lives in the process that computes it: the run worker on the hosted profile,
    # which touches the run's job every 30 s, the server itself elsewhere. A redeploy or a
    # crash ends that process and leaves the run "running" in the registry, and a page
    # would poll it for ever. A run nobody computes is failed with the
    # reason: on the worker, once its job goes two minutes untouched.
    ORPHAN_AFTER_S = 300.0  # no block of the run moved for this long
    REDEPLOY_AFTER_S = 60.0  # started by an earlier deploy's code and not live here
    # without a worker's touch (a run of an earlier deploy, computed in the API's own process):
    # MicroGridsPy may solve for 15 minutes while nothing else of the run moves, and on the
    # MicroGridsPy engine the loop's passes call it one after another inside one step, so such a run
    # is given longer
    MGPY_AFTER_S = 960.0
    MGPY_LOOP_AFTER_S = 3600.0

    # a block in one of these is not finished; `fail_run` fails exactly these
    UNFINISHED_BLOCKS = ("pending", "waiting", "running")

    def orphan_reason(self, run: dict[str, Any], blocks: list[dict[str, Any]]) -> str | None:
        """Why a run that reads running is dead, or None while it is alive or was finished. A run
        whose manifest is written and whose every block finished was finished by `_finish`, which
        writes the manifest just before the run's status: reading it as running is a stale read or a
        race in the run's last word, never a dead run."""
        reason = self._dead_reason(run, blocks)
        if reason is not None and self.finished_status(str(run["run_id"]), blocks) is not None:
            return None
        return reason

    def finished_status(self, run_id: str, blocks: list[dict[str, Any]]) -> str | None:
        """The status `_finish` wrote, read back from what it leaves: with the manifest
        written and no block unfinished, "failed" when a block failed, else "done". None
        when either is missing. Reads the bucket, so it is asked only of a run the dead-run
        check would fail."""
        if any(b.get("status") in self.UNFINISHED_BLOCKS for b in blocks):
            return None
        try:
            written = self.runs.exists(layout.run_file(run_id, "manifest.json"))
        except Exception:  # an unreadable bucket proves nothing: the old answer stands
            return None
        if not written:
            return None
        return "failed" if any(b.get("status") == "failed" for b in blocks) else "done"

    def settle_or_fail(self, run: dict[str, Any], blocks: list[dict[str, Any]]) -> bool:
        """A page's poll of a run that reads running: a dead run is failed with the reason,
        and a finished one (`finished_status`) is given back the status it finished with.
        True when the row was written."""
        reason = self._dead_reason(run, blocks)
        if reason is None:
            return False
        run_id = str(run["run_id"])
        status = self.finished_status(run_id, blocks)
        if status is None:
            self.fail_run(run_id, reason)
        else:
            self.registry.set_run_status(run_id, status)
        return True

    def _dead_reason(self, run: dict[str, Any], blocks: list[dict[str, Any]]) -> str | None:
        if run.get("status") != "running" or run["run_id"] in self.live:
            return None

        def ts(x: Any) -> float:
            try:
                return dt.datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()
            except ValueError:
                return 0.0

        jobs = [j for j in self.registry.get_jobs(run["run_id"]) if j.get("block") == "run"]
        if jobs:
            # a run on the run worker: alive while the worker touches it, or while it is
            # being started; gone when the touches stop
            job = jobs[-1]
            quiet = time.time() - ts(job.get("updated_at"))
            if job.get("status") in ("starting", "running") and quiet < self.HEARTBEAT_ALIVE_S:
                return None
            return (
                f"its worker stopped: no sign of it for {quiet / 60:.0f} minutes"
                if job.get("status") in ("starting", "running")
                else f"its worker ended ({job.get('status')}) without finishing it"
            )
        stamps = [ts(run.get("created_at")), ts(run.get("updated_at"))]
        stamps += [ts(b.get(k)) for b in blocks for k in ("started_at", "finished_at") if b.get(k)]
        last = max(stamps)
        age = time.time() - last
        if run.get("git_sha") not in (None, "", "unknown", git_sha()) and (
            time.time() - ts(run.get("created_at")) > self.REDEPLOY_AFTER_S
        ):
            return "the server computing this run was replaced by a new deploy"
        limit = self.ORPHAN_AFTER_S
        running = {
            graph.split_branch(str(b["block"]))[0] for b in blocks if b.get("status") == "running"
        }
        params = run.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        if running and params.get("supply_engine") == "mgpy":
            limit = self.MGPY_LOOP_AFTER_S
        elif running and running <= {"block6_mgpy", "block6_wind_check", "block6_biomass_check"}:
            # wind's and biomass's full checks run after the pages beside MicroGridsPy
            limit = self.MGPY_AFTER_S
        if age > limit:
            return f"no block of this run has moved for {age / 60:.0f} minutes: its server stopped"
        return None

    def fail_run(self, run_id: str, reason: str) -> None:
        fail_run(self.registry, run_id, reason)

    def drain(self, timeout: float = 25.0) -> list[str]:
        """On shutdown: let the live runs finish for up to `timeout` seconds, then fail
        the rest. Returns the runs failed."""
        deadline = time.time() + timeout
        for run_id in list(self.live):
            with contextlib.suppress(Exception):
                self.wait(run_id, timeout=max(0.1, deadline - time.time()))
        failed = list(self.live)
        for run_id in failed:
            with contextlib.suppress(Exception):
                self.fail_run(run_id, "the server was shut down for a new deploy")
        return failed

    def close(self) -> None:
        """Stop the worker pools, so a container being replaced exits at once. Idle workers held one
        for up to 30 s after a deploy, and the host still routed a request to it (a 500 after 23 s
        in the smoke test)."""
        for pool in (self.pool, self.data_pool, self.io_pool):
            pool.shutdown(wait=False, cancel_futures=True)

    # -------------------------------------------------------------- reads
    def read(self, run_id: str, *parts: str) -> bytes:
        key = layout.run_file(run_id, *parts)
        hit = self.memory.get(key)
        if hit is not None:
            return hit
        data = self.runs.get_bytes(key)
        self.memory.put(key, data)
        return data

    def wait_all(self, deadline: float) -> None:
        """Until every run this process computes has finished, or until `deadline`."""
        while self.live and time.time() < deadline:
            for rid in list(self.live):
                self.wait(rid, timeout=max(0.1, deadline - time.time()))

    def wait(self, run_id: str, timeout: float = 120.0) -> None:
        """Until the run has finished, its manifest written and its status set, or for
        `timeout` seconds. The finish had only 5 s of its own after the blocks."""
        state = self.live.get(run_id)
        if state is None:
            return
        deadline = time.time() + timeout
        for f in state.futures.values():
            with contextlib.suppress(Exception):
                f.result(timeout=max(0.1, deadline - time.time()))
        while run_id in self.live and time.time() < deadline:
            time.sleep(0.05)


class _Raw(BaseModel):
    """A cached block output, already in canonical JSON form."""

    model_config = {"extra": "allow"}

    def __init__(self, data: dict[str, Any]) -> None:
        super().__init__(**data)


def run_site_blocks(
    ctx: DataContext, aoi: AOI, card: SiteCard, params: dict[str, Any]
) -> dict[str, Any]:
    """Blocks 1 to 3 in this process, outputs as plain JSON (the command line)."""
    from gisele.api.pipeline import new_pool

    rp = RunParams(**params)
    data = SiteData(
        ctx.for_run(),
        aoi,
        card,
        new_pool(),
        as_of_year=rp.as_of_year,
        country_edits=rp.for_block("country"),
        solar_fallback=solar_fallback(rp),
    )
    data.homesteads_fill = households_fill(rp)
    data.homesteads_caps = homestead_caps(rp)
    data.prefetch()
    from gisele.core.block3.income import enabled

    state = RunState("local", aoi, card, rp, data, "", income_feedback=enabled(rp.assumptions))
    outputs: dict[str, Any] = {"block0": card.model_dump(mode="json")}
    from gisele.api.income_feedback import compute_state

    for spec in default_specs(enabled(rp.assumptions)):
        view = compute_state(state, spec.name)
        state.results[spec.name] = spec.run(view)
        outputs[spec.name] = json.loads(canonical.canonical_json(state.results[spec.name].output))
    return outputs
