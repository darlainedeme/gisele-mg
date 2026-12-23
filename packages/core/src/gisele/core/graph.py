"""The run's declared graph.

Every step of a run is declared here once: what it waits for, what it reads, which
axes of the run it varies on and its code version. The orchestrator builds every cache
key from this declaration and nothing else (a step's key is its version, the versions
of the helpers it uses, the site, the dataset snapshot, the values of the inputs it
declares and the keys of the steps it declares as keyed upstream), so a change the
graph says a step reads always re-runs it and a change it says the step does not read
never does. The web app draws the same declaration on the run map, and the
Assumptions drawer and its CSV say, for every input, which steps it feeds and what a
change re-runs.

Three axes are declared once: the scenario bundle, the lens and the Monte Carlo draw. A step says
which it varies on. Blocks 0 to 5 are shared by the two lenses; blocks 6 to 12 run once per lens
inside the same run, their steps named `<step>@<lens>` in the registry and the run folder. Block 7's
routing varies on none; its cost cap, design search and choice vary on the lens because the
operating model that leads under each lens sets the cap.

Inputs are named once too (`INPUTS`), each with the run settings, the edits
(`<prefix>.<name>` keys of the Assumptions drawer), the tables and the upstream
outputs it reads. The API layer gives each input its value for a run
(`gisele.api.graph_inputs`); a test records what every step actually reads on a
synthetic run and fails on anything undeclared.

This module is pure data: no I/O, no cloud SDK, no adapter.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from typing import Any

from gisele.core.block2.household_rule import CONTEXT_EDITS
from gisele.core.block5.yield_record import PARAMS as _ROW11_YIELD_PARAMS
from gisele.core.block9.sensitivity import KEYS as _ROW11_STUDY

ROW11_YIELD_KEYS = tuple(f"row11.{k}" for k in _ROW11_YIELD_PARAMS)
_ROW11_YIELD = ROW11_YIELD_KEYS

LENSES: tuple[str, ...] = ("planner", "investor")
DEFAULT_LENS = "planner"
BRANCH_SEP = "@"

# the published tables a run can read, beside the site's datasets
COUNTRY_TABLE = "country-table"
COST_CATALOGUE = "cost-catalogue"
PRODUCTIVE_TYPES = "productive-use-types"

# the unit-cost catalogue's rows block 6 prices (the power house); block 7's are in
# gisele.core.block7.pricing (the cables start lv_, the rest are listed)
BLOCK6_ROWS: tuple[str, ...] = (
    "pv_module",
    "pv_mounting",
    "pv_dc_bos",
    "inverter_pv",
    "battery_lfp",
    "battery_leadacid",
    "battery_bms_enclosure",
    "battery_inverter",
    "genset",
    "installation_labour",
    "design_engineering",
    "project_development",
    "contingency",
    "om_pv",
    "om_battery",
    "om_genset",
    "life_pv",
    "life_inverter",
    "life_battery_lfp",
    "life_battery_leadacid",
    "life_genset",
)


@dataclass(frozen=True)
class Axis:
    id: str
    label: str
    values: tuple[str, ...]
    note: str


AXES: tuple[Axis, ...] = (
    Axis(
        "bundle",
        "scenario bundle",
        ("low", "central", "high"),
        "block 3 computes every bundle the run asks for; blocks 4 to 12 read the run's own "
        "bundle, central or else the first one asked for",
    ),
    Axis(
        "lens",
        "lens",
        LENSES,
        "the planner discounts at the country's social rate, the public operating model leads "
        "and the connection cost cap is off; the investor discounts at the country's cost of "
        "capital, the private operating model leads and the cap is on. Blocks 0 to 5 are "
        "shared, blocks 6 to 12 run once per lens in the same run, and the page switches "
        "between them with no recompute",
    ),
    Axis(
        "draw",
        "Monte Carlo draw",
        (),
        "the draws of willingness to pay, take-up and unit costs live inside blocks 3, 8 and "
        "9's outputs as bands; no step runs once per draw",
    ),
)


@dataclass(frozen=True)
class Input:
    """One thing a step's key reads. `edits` are Assumptions keys, exact or a prefix
    ending in `*`; `params` the run settings; `upstream` the steps whose outputs it is
    computed from; `lens` whether it differs between the two lenses."""

    id: str
    label: str
    params: tuple[str, ...] = ()
    edits: tuple[str, ...] = ()
    upstream: tuple[str, ...] = ()
    tables: tuple[str, ...] = ()
    lens: bool = False

    def reads_edit(self, key: str) -> bool:
        return any(key.startswith(e[:-1]) if e.endswith("*") else key == e for e in self.edits)


def _block7_catalogue_edits() -> tuple[str, ...]:
    from gisele.core.block7.pricing import BLOCK7_ROWS

    return (
        "catalogue.mode",
        "catalogue.regional",
        "catalogue.lv_*",
        *(f"catalogue.{r}" for r in BLOCK7_ROWS),
    )


INPUTS: dict[str, Input] = {
    i.id: i
    for i in (
        # run settings
        Input("run.as_of_year", "the as-of year of a back-cast", params=("as_of_year",)),
        Input("run.overrides", "the user's building reclassifications", params=("overrides",)),
        Input("features.block2", "drawn and removed buildings", params=("features",)),
        Input("features.block5", "PV exclusions and required areas", params=("features",)),
        Input("features.block7", "drawn roads and grid exclusions", params=("features",)),
        Input("run.offer", "the offer (tariff, fee, blocks, wiring)", params=("offer",)),
        Input("run.bundles", "the scenario bundles the run asks for", params=("bundles",)),
        Input("run.pinned", "the households the user pins as connected", params=("pinned",)),
        Input(
            "run.households_surveyed",
            "block 3's surveyed households, from block 11's return path (measured)",
            params=("households_surveyed",),
        ),
        Input("run.draws", "the number of Monte Carlo draws", params=("draws",)),
        Input("run.seed", "the run's seed", params=("seed",)),
        Input("run.anchors", "the anchor loads", params=("anchors",)),
        Input("run.anchor_points", "the anchor loads' points", params=("anchors",)),
        Input("run.anchor_nodes", "the anchor loads' buildings and points", params=("anchors",)),
        Input("run.survey", "block 4's surveyed businesses (measured)", params=("survey",)),
        Input("run.financing", "appliance financing on or off", params=("appliance_financing",)),
        Input("run.pins", "the facilities the user pins", params=("pins",)),
        Input("run.pins_public", "the public facilities the user pins", params=("pins",)),
        Input("run.pins_productive", "the productive loads the user pins", params=("pins",)),
        Input(
            "run.productive_v2",
            "productive use v2 sized into the run, and its datasets' versions",
            params=("productive_v2",),
        ),
        Input(
            "edit.productive_tariff_ratio",
            "the productive tariff's ratio to the verdict tariff, which v2 prices at",
            edits=("block9.productive_tariff_ratio",),
        ),
        Input("run.pin_nodes", "the pinned facilities' buildings and points", params=("pins",)),
        Input("run.plot_rank", "a lower-ranked plot the user picks", params=("plot_rank",)),
        Input("run.root_point", "the power house dragged on the map", params=("root_point",)),
        Input(
            "run.plot_fit",
            "the plot-PV loop's pass: block 6's PV the plot is sized for",
            params=("plot_fit",),
        ),
        Input(
            "run.moved",
            "block 7's recommended move of the power house",
            params=("power_house_move",),
        ),
        Input("run.tried", "the plots a move already tried", params=("power_house_tried",)),
        Input(
            "run.hydro_bus",
            "where a hydro scheme's tie runs to: the run's power house pins, keyed only with a "
            "scheme",
            params=("plot_rank", "root_point", "power_house_move"),
        ),
        Input(
            "run.placed",
            "whether the user placed or pinned the power house",
            params=("root_point", "plot_rank"),
        ),
        Input("run.supply", "the supply settings", params=("supply",)),
        Input("run.configuration", "the supply configuration", params=("supply",)),
        Input("run.mode", "cost-reflective or fixed offer", params=("mode",)),
        Input("run.batch", "batch mode (block 13)", params=("batch",)),
        Input(
            "run.supply_engine",
            "the engine that sizes the supply: block 6's LP with MicroGridsPy after the verdict "
            "(single sites and a batch's shortlist), block 6's LP alone, or MicroGridsPy "
            "everywhere (the loop re-run on it)",
            params=("supply_engine",),
        ),
        Input(
            "derived.engine",
            "the engine a sizing step uses: the preview's LP alone, or MicroGridsPy with "
            "its settings and calendar (the loop re-run on MicroGridsPy)",
            params=("supply_engine", "as_of_year"),
            edits=("mgpy.*",),
        ),
        # the user's edits, by block
        Input("edits.block1", "block 1's parameters", edits=("block1.*",)),
        Input(
            "edit.household_rule",
            "block 2's household rule, which block 1's population and consumption count by",
            edits=CONTEXT_EDITS,
        ),
        Input(
            "edits.block2",
            "block 2's parameters, with block 1's served threshold, drop and MV ceiling",
            edits=(
                "block2.*",
                "block1.hrea_threshold",
                "block1.drop_distance_m",
                "block1.mv_max_kv",
            ),
        ),
        Input(
            "edit.persons_per_household",
            "the country table's persons per household",
            edits=("country.persons_per_household",),
            tables=(COUNTRY_TABLE,),
        ),
        Input("edits.block3", "block 3's parameters", edits=("block3.*",)),
        Input(
            "edit.public_facilities",
            "all public facility loads",
            edits=("block3.all_public_facilities",),
        ),
        Input(
            "edit.wealth_between",
            "block 1's share of wealth variance between the relative wealth index's cells, "
            "which block 3's wealth score reads too",
            edits=("block1.wealth_between_share",),
        ),
        Input(
            "edit.fill_wealth",
            "block 1's switch for the wealth of the households the census fill adds, which "
            "block 3's scores and consumption read too",
            edits=("block1.fill_wealth_from_site",),
        ),
        Input(
            "edit.wealth_tables",
            "block 1's switch for the homestead tables a homestead's wealth is ranked in, which "
            "block 3's scores and consumption read too",
            edits=("block1.wealth_rank_run_tables",),
        ),
        Input(
            "edit.horizon_bundle",
            "the design horizon's bundle (a named sensitivity)",
            edits=("block7.horizon_bundle",),
        ),
        Input(
            "edit.income_feedback",
            "one-pass productive income sensitivity",
            edits=("ws03.productive_income_feedback",),
        ),
        Input(
            "edit.income_design_year",
            "the baseline design year for the income residual",
            edits=("block6.design_year",),
        ),
        Input("edits.block4", "block 4's parameters", edits=("block4.*", "ws03.appliance_finance")),
        Input("edits.block5", "block 5's parameters", edits=("block5.*",)),
        # the atlas's 10 m layer, out of the catalogue digest: block 5 keys on it only with the wind
        # reading on
        Input(
            "data.wind",
            "the Global Wind Atlas 10 m layer, with the wind reading on",
            edits=("block5.wind_option",),
        ),
        # MapSPAM 2020 and GLW4, out of the catalogue digest: block 5 keys on them only with the
        # biomass reading on
        Input(
            "data.biomass",
            "MapSPAM 2020 and GLW4, with the biomass reading on",
            edits=("block5.biomass_option",),
        ),
        # the HydroRIVERS cut and RiverATLAS's discharge, private and out of the catalogue digest:
        # block 5 keys on them only with the hydro reading on, with whether a batch may size the
        # reaches that pass, which reads the run's batch setting (declared when the
        # hydro reading went on by default and the graph test first saw the read)
        Input(
            "data.hydro",
            "HydroRIVERS and RiverATLAS, with the hydro reading on",
            params=("batch",),
            edits=("block5.hydro_option",),
        ),
        Input("edits.block6", "block 6's parameters", edits=("block6.*",)),
        Input("edits.ws05", "asset ageing", edits=("ws05.*",)),
        Input("edits.block7", "block 7's parameters", edits=("block7.*",)),
        Input("edits.block8", "block 8's parameters", edits=("block8.*",)),
        Input("edits.block9", "block 9's parameters", edits=("block9.*",)),
        Input("edits.ws07", "dated grant and loan terms", edits=("ws07.*",)),
        Input("edits.ws10", "discount-rate scenarios", edits=("ws10.*",)),
        Input("edits.row11_yield", "the solar yield record", edits=_ROW11_YIELD),
        Input(
            "edits.row11_study",
            "the user-chosen sensitivity study",
            edits=_ROW11_STUDY,
        ),
        Input("edits.finance", "the cost of capital's parameters", edits=("finance.*",)),
        Input("edits.loop", "the affordability loop's parameters", edits=("loop.*",)),
        Input(
            "edits.mgpy",
            "MicroGridsPy's settings: the expansion step, the MILP sensitivity, the resolution",
            edits=("mgpy.*",),
        ),
        Input(
            "edit.grid_offroad",
            "the grid route's off-road multiplier",
            edits=("block9.grid_offroad_multiplier",),
        ),
        Input(
            "catalogue.all",
            "every unit cost of the catalogue",
            edits=("catalogue.*",),
            tables=(COST_CATALOGUE,),
        ),
        Input(
            "catalogue.block6",
            "the unit costs block 6 prices (the power house)",
            edits=(
                "catalogue.mode",
                "catalogue.regional",
                *(f"catalogue.{r}" for r in BLOCK6_ROWS),
            ),
            tables=(COST_CATALOGUE,),
        ),
        Input(
            "catalogue.block7",
            "the unit costs block 7 prices (cables, poles, transformers, MV)",
            edits=("catalogue.*",),  # narrowed in _declared_edits (block 7's rows)
            tables=(COST_CATALOGUE,),
        ),
        Input(
            "catalogue.access",
            "the access track's unit cost, which the plot ranking adds to each plot",
            edits=("catalogue.mode", "catalogue.regional", "catalogue.access_track"),
            tables=(COST_CATALOGUE,),
        ),
        Input(
            "country",
            "the user's edits of the country table's row",
            edits=("country.*",),
            tables=(COUNTRY_TABLE,),
        ),
        Input(
            "productive_types",
            "the productive-use types table",
            tables=(PRODUCTIVE_TYPES,),
        ),
        # the lens the lens is the branch a step computes on, not a run setting
        Input(
            "lens",
            "the lens's name, which the output records",
            lens=True,
        ),
        Input(
            "lens.rate",
            "the lens's discount rate, with the lens it belongs to: the social rate for the "
            "planner, the country's cost of capital for the investor",
            edits=("finance.*",),
            tables=(COUNTRY_TABLE,),
            lens=True,
        ),
        Input(
            "lens.operating_model",
            "the operating model that leads under the lens: public for the planner, private "
            "local for the investor, unless the user sets one",
            edits=("block9.operating_model",),
            lens=True,
        ),
        # derived from upstream outputs
        Input(
            "derived.loss_value",
            "the supply preview's generation cost, the value block 7 puts on lost energy",
            upstream=("block6_preview",),
            lens=True,
        ),
        Input(
            "derived.supply_source_kw",
            "the supply preview's battery inverter and generator, what carries a motor's start",
            upstream=("block6_preview",),
            lens=True,
        ),
        Input(
            "derived.loss_levels",
            "block 7's losses as block 6 reads them",
            upstream=("block7",),
            lens=True,
        ),
        Input(
            "derived.chosen_design",
            "which design the lens keeps on lifetime cost, and the year its reported losses "
            "are read on, the plant's where it is set before the load (13 Dec 2026)",
            edits=(
                "finance.*",
                "ws05.asset_ageing_enabled",
                "ws05.asset_ageing_design",
                "block6.design_year",
            ),
            upstream=("block7_search", "block6_preview"),
            lens=True,
        ),
        Input(
            "derived.grid_targets",
            "block 1's grid connection points",
            upstream=("block1",),
        ),
    )
}


@dataclass(frozen=True)
class Node:
    """One step of a run. `after` are the steps it waits for and fails without, `soft` the steps it
    waits for and reads when they finished. The key reads the upstream keys of `key_upstream` (all
    of `after` when None) and `key_soft` (all of `soft` when None). A `content_key` step hands its
    output's hash downstream instead of its inputs, so an edit that leaves its output unchanged
    re-runs nothing below it. A `tolerant` step runs even when a step it waits for failed, and says
    so in its output (the affordability loop's infeasible outcome). A `background` step comes after
    the pages: it starts once every other step of the run has landed on both lenses, so it never
    slows a verdict (MicroGridsPy, the whole range's smallest subsidy)."""

    id: str
    title: str
    page: str | None
    version: str
    after: tuple[str, ...] = ()
    soft: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    axes: tuple[str, ...] = ()
    key_upstream: tuple[str, ...] | None = None
    key_soft: tuple[str, ...] | None = None
    content_key: bool = False
    uses: tuple[str, ...] = ()
    tolerant: bool = False
    background: bool = False
    note: str = ""

    @property
    def keyed_upstream(self) -> tuple[str, ...]:
        return self.after if self.key_upstream is None else self.key_upstream

    @property
    def keyed_soft(self) -> tuple[str, ...]:
        return self.soft if self.key_soft is None else self.key_soft

    @property
    def varies_on_lens(self) -> bool:
        return "lens" in self.axes

    @property
    def tables(self) -> tuple[str, ...]:
        out: list[str] = []
        for i in self.inputs:
            for t in INPUTS[i].tables:
                if t not in out:
                    out.append(t)
        return tuple(out)


PAGES: dict[str, str] = {
    "site": "Site",
    "context": "Context",
    "community": "Community",
    "demand": "Demand",
    "productive": "Productive use",
    "resource": "Site and resource",
    "supply": "Supply",
    "network": "Network",
    "costs": "Costs",
    "business": "Business model",
}

# the loads block 7 designs on and the cap reads (block 4's and the pins)
_B7_LOADS = ("edits.block4", "run.anchors", "run.pins")

# what a step that sizes the supply reads of the engine: only which engine on block 6's LP, and
# MicroGridsPy's settings and calendar too when it is MicroGridsPy
_ENGINE = ("derived.engine",)


@lru_cache(maxsize=2)
def nodes(income_feedback: bool = False) -> tuple[Node, ...]:
    """Every step of a run, each after the steps it waits for."""
    from gisele.core.block1.context import CODE_VERSION as B1
    from gisele.core.block2.twin import CODE_VERSION as B2
    from gisele.core.block3.facilities import CODE_VERSION as PUBLIC_FACILITIES
    from gisele.core.block3.model import CODE_VERSION as B3
    from gisele.core.block4.productive import CODE_VERSION as B4
    from gisele.core.block5.pick import CODE_VERSION as PICK
    from gisele.core.block5.siting import CODE_VERSION as B5
    from gisele.core.block5.yield_record import CODE_VERSION as Y11
    from gisele.core.block6.mgpy_bridge import CODE_VERSION as MGPY
    from gisele.core.block6.supply import CODE_VERSION as B6
    from gisele.core.block7.network import CODE_VERSION as B7
    from gisele.core.block8.costing import CODE_VERSION as B8
    from gisele.core.block9.loop import AFFORDABILITY_VERSION as AFF
    from gisele.core.block9.model import CODE_VERSION as B9
    from gisele.core.block9.rate_scenarios import CODE_VERSION as B9R
    from gisele.core.block9.route import GRID_ROUTE_VERSION as GR
    from gisele.core.block9.sensitivity import CODE_VERSION as S11
    from gisele.core.finance import CODE_VERSION as FIN
    from gisele.core.quantiles import QUANTILES_VERSION as QV

    if income_feedback:
        return income_nodes()
    lens = ("lens",)
    return (
        Node(
            "block1",
            "Context",
            "context",
            B1,
            inputs=("run.as_of_year", "edits.block1", "edit.household_rule", "country"),
            content_key=True,
            note="keyed on its output below it: an edit of the country's row that leaves the "
            "context alone re-runs neither the grid route nor block 9",
        ),
        Node(
            "block2",
            "Community",
            "community",
            B2,
            inputs=(
                "run.as_of_year",
                "run.overrides",
                "features.block2",
                "edits.block2",
                "edit.persons_per_household",
            ),
        ),
        Node(
            "block3",
            "Demand",
            "demand",
            B3,
            after=("block2",),
            inputs=(
                "run.offer",
                "run.bundles",
                "run.pinned",
                "run.households_surveyed",
                "run.draws",
                "run.seed",
                "edits.block3",
                "edit.public_facilities",
                "edit.wealth_between",
                "edit.fill_wealth",
                "edit.wealth_tables",
                "run.pins_public",
                "country",
            ),
            axes=("bundle", "draw"),
        ),
        Node(
            "block3_high",
            "Design horizon",
            "network",
            B3,
            after=("block2",),
            inputs=(
                "run.offer",
                "run.pinned",
                "run.households_surveyed",
                "run.draws",
                "run.seed",
                "edits.block3",
                "edit.public_facilities",
                "edit.wealth_between",
                "edit.fill_wealth",
                "edit.wealth_tables",
                "run.pins_public",
                "edit.horizon_bundle",
                "country",
            ),
            axes=("draw",),
            note="the high growth bundle, run only under the named sensitivity "
            "horizon_high_growth; by default it records 'not needed'",
        ),
        Node(
            "block4",
            "Productive use",
            "productive",
            B4,
            after=("block3",),
            inputs=(
                "run.offer",
                "run.bundles",
                "edits.block4",
                "run.anchors",
                "run.survey",
                "run.financing",
                "run.seed",
                "run.pins_productive",
                "run.productive_v2",
                "edit.productive_tariff_ratio",
                "country",
                "productive_types",
            ),
            axes=("bundle",),
        ),
        Node(
            "block5",
            "Site and resource",
            "resource",
            B5,
            after=("block2",),
            inputs=(
                "edits.block5",
                "run.anchor_points",
                "features.block5",
                "run.plot_fit",
                "data.wind",
                "data.biomass",
                "data.hydro",
            ),
        ),
        Node(
            "block5_pick",
            "Power house plot",
            "resource",
            PICK,
            after=("block5",),
            inputs=("run.plot_rank", "run.root_point", "run.moved"),
        ),
        Node(
            "block7_route",
            "Routing",
            "network",
            B7,
            after=("block2", "block5", "block5_pick"),
            inputs=(
                "edit.public_facilities",
                "edits.block7",
                "run.anchor_nodes",
                "run.pin_nodes",
                "run.tried",
                "features.block7",
            ),
            note="the tree is routed once for full uptake and shared by both lenses",
            uses=(PUBLIC_FACILITIES,),
        ),
        Node(
            "block7_connect",
            "Connection cost cap",
            "network",
            B7,
            after=("block7_route", "block3", "block4"),
            inputs=(
                "edits.block7",
                *_B7_LOADS,
                "catalogue.block7",
                "lens.operating_model",
                "country",
            ),
            axes=lens,
            content_key=True,
        ),
        Node(
            "block6_preview",
            "Supply preview",
            "supply",
            B6,
            after=("block4", "block5"),
            soft=("block7_connect",),
            inputs=(
                "lens.rate",
                "catalogue.block6",
                "edits.block6",
                "edits.ws05",
                "run.supply",
                "country",
                *_ENGINE,
            ),
            axes=lens,
            uses=(FIN,),
        ),
        Node(
            "block7_search",
            "Network search",
            "network",
            B7,
            after=("block7_route", "block3", "block4", "block3_high"),
            soft=("block7_connect",),
            inputs=(
                "edits.block7",
                *_B7_LOADS,
                "catalogue.block7",
                "run.configuration",
                "run.seed",
                "lens.operating_model",
                "country",
            ),
            axes=lens,
            note="designs every feeder and transformer count on the loads alone, keyed "
            "without the rate: both lenses share it when their operating models and "
            "connected sets agree",
        ),
        Node(
            "block7_chosen",
            "Kept design",
            "network",
            B7,
            after=("block7_search", "block7_route", "block3", "block4", "block3_high"),
            soft=("block7_connect", "block6_preview"),
            inputs=("derived.chosen_design",),
            axes=lens,
            key_upstream=("block7_search",),
            key_soft=(),
            uses=(FIN,),
        ),
        Node(
            "block7",
            "Network",
            "network",
            B7,
            after=("block7_chosen", "block7_search", "block7_route", "block3", "block4"),
            soft=("block7_connect", "block6_preview"),
            inputs=(
                "derived.loss_value",
                "derived.supply_source_kw",
                "lens.rate",
                "edits.finance",
                "edits.block7",
                "country",
            ),
            axes=lens,
            key_upstream=("block7_chosen", "block7_search"),
            key_soft=(),
            uses=(FIN,),
        ),
        Node(
            "block6",
            "Supply",
            "supply",
            B6,
            after=("block4", "block5"),
            # E7: the power house plot, where a hydro scheme's tie runs to, read once it is
            # there; it keys only through `run.hydro_bus`, a run with a scheme and a pin
            soft=("block7_connect", "block7", "block5_pick"),
            inputs=(
                "lens.rate",
                "catalogue.block6",
                "edits.block6",
                "edits.ws05",
                "run.supply",
                "derived.loss_levels",
                "country",
                "run.hydro_bus",
                *_ENGINE,
            ),
            axes=lens,
            key_soft=("block7_connect",),
            uses=(FIN,),
        ),
        Node(
            "block8",
            "Costs",
            "costs",
            B8,
            # block 5's pick: the power-house plot's access track
            after=("block3", "block4", "block5", "block5_pick", "block6", "block7"),
            inputs=(
                "edits.block8",
                "edits.ws05",
                "catalogue.all",
                "lens.rate",
                "run.supply",
                "run.seed",
                "lens.operating_model",
                "country",
            ),
            axes=lens,
            uses=(FIN,),
        ),
        Node(
            "grid_route",
            "Grid route",
            "context",
            GR,
            after=("block1", "block5_pick"),
            inputs=("derived.grid_targets", "edit.grid_offroad"),
            key_upstream=("block5_pick",),
            note="the MV route to the grid, shared by both lenses",
        ),
        Node(
            "block9",
            "Business model",
            "business",
            B9,
            after=("block1", "block3", "block4", "block6", "block8"),
            soft=("block7_connect", "grid_route"),
            inputs=(
                "edits.block9",
                "edits.ws07",
                "catalogue.all",
                "lens.rate",
                "edits.block8",
                "edits.ws05",
                "lens.operating_model",
                "lens",
                "run.seed",
                "country",
            ),
            axes=lens,
            uses=(FIN,),
        ),
        Node(
            "affordability",
            "Affordability loop",
            "business",
            AFF,
            after=(
                "block3",
                "block4",
                "block5",
                "block6",
                "block7",
                "block7_route",
                "block8",
                "block9",
            ),
            soft=("block7_connect", "grid_route"),
            inputs=("run.mode", "edits.loop", "lens", "country", *_ENGINE),
            axes=lens,
            tolerant=True,
            note="always ends in one of three outcomes: price and uptake meet, they never "
            "meet (with the least-gap tariff and why), or infeasible (the step and why)",
        ),
        Node(
            "row11_yield",
            "Solar yield record and P values",
            "supply",
            Y11,
            after=("block5",),
            inputs=("edits.row11_yield",),
            uses=(QV,),
            note="reads block 5's stored solar years; nothing reads it back",
        ),
        Node(
            "block9_rates",
            "Discount-rate scenarios (block 9)",
            "business",
            B9R,
            after=("affordability",),
            inputs=("edits.ws10",),
            axes=lens,
            note="finance-only rescoring of the headline's affordable-tariff design; no sizing",
        ),
        Node(
            "row11_study",
            "User-chosen sensitivity, a rescore of the fixed design",
            "business",
            S11,
            after=("affordability",),
            inputs=("edits.row11_study",),
            axes=lens,
            note="one-at-a-time and named scenarios on the affordable-tariff design's stored "
            "finance; finance only, never a redesign",
        ),
        Node(
            "affordability_range",
            "The whole range's smallest subsidy",
            "business",
            AFF,
            after=(
                "affordability",
                "block3",
                "block4",
                "block5",
                "block6",
                "block7",
                "block7_route",
                "block8",
                "block9",
            ),
            soft=("block7_connect", "grid_route"),
            inputs=("run.mode", "edits.loop", "lens", "country", *_ENGINE),
            axes=lens,
            tolerant=True,
            background=True,
            note="the verdict's second line where price and uptake never meet: the whole "
            "range's smallest subsidy, searched and sized on the full year after the "
            "headline, so the page reads as a finished verdict first",
        ),
        Node(
            "block6_mgpy",
            "MicroGridsPy",
            "supply",
            MGPY,
            # the loop's final point, costed again on MicroGridsPy's sizing (the
            # preview-first design): it re-runs that pass, as the loop does
            after=(
                "affordability",
                "block3",
                "block4",
                "block5",
                "block6",
                "block7",
                "block7_route",
                "block8",
                "block9",
            ),
            soft=("block7_connect", "grid_route"),
            inputs=(
                "lens.rate",
                "catalogue.block6",
                "edits.block6",
                "edits.ws05",
                "edits.finance",
                "edits.mgpy",
                "run.supply",
                "run.as_of_year",
                "run.supply_engine",
                "run.mode",
                "edits.loop",
                "lens",
                "country",
            ),
            axes=lens,
            uses=(FIN,),
            background=True,
            note="MicroGridsPy 2.1 sizes the supply again at the verdict's tariff, year by "
            "year with capacity expansion, on a worker of its own, and the verdict's "
            "point is costed again on its sizing: its numbers replace the preview's there "
            "(the preview-first design)",
        ),
        Node(
            "block6_wind_check",
            "Wind machines, every count, and the optimistic case",
            "supply",
            B6,
            # The every-count search with whole generator units, after the pages, beside the
            # machines block 6's quick search chose
            after=("block6", "block4", "block5"),
            soft=("block7_connect", "block7"),
            inputs=(
                "lens.rate",
                "catalogue.block6",
                "edits.block6",
                "edits.ws05",
                "run.supply",
                "derived.loss_levels",
                "country",
                *_ENGINE,
            ),
            axes=lens,
            key_soft=("block7_connect",),
            uses=(FIN,),
            background=True,
            note="the wind machine counts searched in full after the pages, every count solved "
            "on the replayed cost with whole generator units: where it chooses other machines "
            "than the pages' quick search, Supply says so and offers the re-run that searches "
            "every count (the numbers on the pages are the quick search's); and wind's two cases "
            "beside the run, the optimistic case on the windiest cell nearby and the low-price "
            "sensitivity, sized on the pages' run and never its sizing",
        ),
        Node(
            "block6_biomass_check",
            "Biomass units, whole generator units",
            "supply",
            B6,
            # The biomass units' count search with whole generator units, after the pages, beside
            # the units block 6's quick search chose
            after=("block6", "block4", "block5"),
            soft=("block7_connect", "block7"),
            inputs=(
                "lens.rate",
                "catalogue.block6",
                "edits.block6",
                "edits.ws05",
                "run.supply",
                "derived.loss_levels",
                "country",
                *_ENGINE,
            ),
            axes=lens,
            key_soft=("block7_connect",),
            uses=(FIN,),
            background=True,
            note="the biomass units searched again after the pages, on the replayed cost with "
            "whole generator units: where it chooses other units than the pages' quick search, "
            "Supply says so and offers the re-run with whole units in the search (the numbers "
            "on the pages are the quick search's)",
        ),
        Node(
            "block7_plots",
            "Plot search",
            "network",
            B7,
            after=(
                "block7",
                "block2",
                "block3",
                "block4",
                "block3_high",
                "block5",
                "block5_pick",
                "block7_route",
                "affordability",
            ),
            soft=("block7_connect", "block6_preview"),
            inputs=(
                "edits.block7",
                "edits.block4",
                "catalogue.block7",
                "catalogue.access",
                "run.configuration",
                "run.anchor_nodes",
                "run.pin_nodes",
                "run.seed",
                "lens.operating_model",
                "run.placed",
                "run.tried",
                "run.batch",
                "country",
            ),
            axes=lens,
            key_upstream=(
                "block7",
                "block2",
                "block3",
                "block4",
                "block3_high",
                "block5",
                "block5_pick",
                "block7_route",
            ),
            note="block 5's other plots, weighed after the verdict and only when the kept "
            "design's LV run from the power house passes the reach",
        ),
    )


def income_nodes() -> tuple[Node, ...]:
    """Two extra steps, with downstream inputs redirected only for an on run."""
    from gisele.core.block3.income import CODE_VERSION, LOOP_VERSION
    from gisele.core.block4.income import CODE_VERSION as PRODUCTIVE_VERSION

    base = {n.id: n for n in nodes()}
    income3 = Node(
        "block3_income",
        "Demand with income feedback",
        "demand",
        CODE_VERSION,
        after=("block2", "block3", "block4"),
        inputs=(
            *base["block3"].inputs,
            "edit.income_feedback",
            "edit.income_design_year",
            "edit.horizon_bundle",
        ),
        axes=base["block3"].axes,
        note="one pass, first project year on baseline cash, fixed margins from stored cases",
    )
    income4 = replace(
        base["block4"],
        id="block4_income",
        title="Productive use with income feedback",
        version=PRODUCTIVE_VERSION,
        after=("block2", "block3_income"),
        uses=(CODE_VERSION,),
    )
    out = []
    downstream = False

    def redirected(names: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            {"block3": "block3_income", "block4": "block4_income"}.get(n, n) for n in names
        )

    for n in nodes():
        if n.id == "block3_high":
            continue
        if n.id == "block3":
            n = replace(
                n,
                inputs=(*n.inputs, "edit.income_feedback", "edit.horizon_bundle"),
                uses=(*n.uses, CODE_VERSION),
            )
        if n.id in ("affordability", "affordability_range"):
            # the loop's passes rerun demand with the fixed budgets (reading 2)
            n = replace(n, uses=(*n.uses, LOOP_VERSION))
        if downstream:
            n = replace(
                n,
                after=redirected(n.after),
                soft=redirected(n.soft),
                key_upstream=None if n.key_upstream is None else redirected(n.key_upstream),
                key_soft=None if n.key_soft is None else redirected(n.key_soft),
            )
        out.append(n)
        if n.id == "block4":
            out.extend(
                (
                    income3,
                    income4,
                    replace(
                        base["block3_high"],
                        after=("block3_income",),
                        uses=(*base["block3_high"].uses, CODE_VERSION),
                        note="reuse the income pass's high bundle, no additional demand run",
                    ),
                )
            )
            downstream = True
    return tuple(out)


@lru_cache(maxsize=1)
def by_id() -> dict[str, Node]:
    return {n.id: n for n in nodes()}


def _block6_catalogue_edits() -> tuple[str, ...]:
    """Block 6's rows, and those it reads only with the wind reading on: the turbine package, the
    tie line's life and O&M, the LV cables and block 7's poles, transformers and MV lines the tie
    can price."""
    from gisele.core.block7.pricing import BLOCK7_ROWS

    wind = ("wind_small", "life_cable", "om_network", *BLOCK7_ROWS)
    return (
        "catalogue.mode",
        "catalogue.lv_*",
        *(f"catalogue.{r}" for r in dict.fromkeys((*BLOCK6_ROWS, *wind))),
    )


def _declared_edits(inp: Input) -> tuple[str, ...]:
    if inp.id == "catalogue.block7":
        return _block7_catalogue_edits()
    if inp.id == "catalogue.block6":
        return _block6_catalogue_edits()
    return inp.edits


def input_reads(inp: Input, key: str) -> bool:
    """Whether an input reads the Assumptions key `key` (`<prefix>.<name>`)."""
    edits = _declared_edits(inp)
    return any(key.startswith(e[:-1]) if e.endswith("*") else key == e for e in edits)


RUN_PREFIXES = ("offer", "supply", "run")


def readers(key: str, engine: str = "preview", income_feedback: bool = False) -> list[str]:
    """The steps whose key reads an input: an Assumptions key (`block6.x`,
    `catalogue.pv_module`, `country.vat_rate`) or a run setting (`offer.tariff_usd_per_kwh`,
    `supply.configuration`, `run.mode`). On block 6's LP (`engine`, the default) the
    sizing steps read none of MicroGridsPy's settings; on MicroGridsPy they all do. The
    engine switch itself re-keys them on either."""
    prefix, _, name = key.partition(".")
    out: list[str] = []
    for n in nodes(income_feedback):
        for i in n.inputs:
            if i == "derived.engine" and engine != "mgpy" and key != "run.supply_engine":
                continue
            inp = INPUTS[i]
            hit = False
            if prefix in RUN_PREFIXES:
                field_name = {"offer": "offer", "supply": "supply"}.get(prefix, name)
                if prefix == "run" and name == "bundles":
                    field_name = "bundles"
                hit = field_name in inp.params
                if prefix == "supply" and i == "run.configuration":
                    hit = name == "configuration"
            else:
                hit = input_reads(inp, key)
            if hit:
                out.append(n.id)
                break
    return out


def downstream(start: Iterable[str], income_feedback: bool = False) -> list[str]:
    """Every step whose key can change when the steps in `start` change: through the
    keyed upstream and soft edges and the upstream of derived inputs. Content-keyed
    steps may stop the change where their output does not move."""
    todo = list(start)
    income_feedback = income_feedback or bool({"block3_income", "block4_income"} & set(todo))
    seen = set(todo)
    edges: dict[str, set[str]] = {n.id: set() for n in nodes(income_feedback)}
    for n in nodes(income_feedback):
        for d in (*n.keyed_upstream, *n.keyed_soft):
            edges[d].add(n.id)
        for i in n.inputs:
            for d in INPUTS[i].upstream:
                edges[d].add(n.id)
    while todo:
        cur = todo.pop()
        for nxt in sorted(edges.get(cur, ())):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    order = [n.id for n in nodes(income_feedback)]
    return sorted(seen, key=order.index)


def reruns(key: str, engine: str = "preview") -> list[str]:
    """What a change to `key` re-runs: its readers and everything keyed below them, on the
    run's supply engine."""
    income_feedback = key == "ws03.productive_income_feedback"
    return downstream(readers(key, engine, income_feedback), income_feedback)


def pages_of(steps: Iterable[str]) -> list[str]:
    """The pages the steps fill, in page order."""
    order = list(PAGES)
    steps = tuple(steps)
    ns = {n.id: n for n in nodes(bool({"block3_income", "block4_income"} & set(steps)))}
    wanted = {ns[s].page for s in steps if s in ns and ns[s].page}
    return [p for p in order if p in wanted]


def rerun_text(key: str, engine: str = "preview") -> str:
    """ "changing this re-runs supply, network, costs and business model"."""
    pages = [PAGES[p].lower() for p in pages_of(reruns(key, engine))]
    if not pages:
        return "changing this re-runs nothing"
    if len(pages) == 1:
        return f"changing this re-runs {pages[0]}"
    return f"changing this re-runs {', '.join(pages[:-1])} and {pages[-1]}"


@lru_cache(maxsize=1)
def lens_steps() -> frozenset[str]:
    """The steps that run once per lens (blocks 6 to 12)."""
    return frozenset(n.id for n in nodes() if n.varies_on_lens)


def varies_on_lens(step: str) -> bool:
    return step in lens_steps()


@lru_cache(maxsize=1)
def background_steps() -> frozenset[str]:
    """The steps that come after the pages (MicroGridsPy, the whole range's smallest
    subsidy): the pages never wait for them, and they wait for everything else."""
    return frozenset(n.id for n in nodes() if n.background)


def branch_name(step: str, lens: str | None) -> str:
    """The registry and folder name of a step's branch: `block6@planner`."""
    return f"{step}{BRANCH_SEP}{lens}" if lens else step


def split_branch(name: str) -> tuple[str, str | None]:
    step, sep, lens = name.partition(BRANCH_SEP)
    return step, (lens if sep else None)


def expanded(lenses: tuple[str, ...] = LENSES) -> list[tuple[Node, str | None]]:
    """Every concrete step of a run in order: shared steps once, lens steps once per
    lens, each after the steps it waits for."""
    out: list[tuple[Node, str | None]] = []
    for n in nodes():
        if n.varies_on_lens:
            out += [(n, lens) for lens in lenses]
        else:
            out.append((n, None))
    return out


def export(lenses: tuple[str, ...] = LENSES, income_feedback: bool = False) -> dict[str, Any]:
    """The declaration as JSON, for the run map and the report's annex."""
    ns = []
    for n in nodes(income_feedback):
        d = asdict(n)
        d["tables"] = list(n.tables)
        d["key_upstream"] = list(n.keyed_upstream)
        d["key_soft"] = list(n.keyed_soft)
        d["starts_when_site_fixed"] = not n.after and not n.soft
        ns.append(d)
    inputs = []
    for i in INPUTS.values():
        if not income_feedback and i.id in ("edit.income_feedback", "edit.income_design_year"):
            continue
        d = asdict(i)
        d["edits"] = list(_declared_edits(i))
        d["read_by"] = [n.id for n in nodes(income_feedback) if i.id in n.inputs]
        inputs.append(d)
    return {
        "nodes": ns,
        "inputs": inputs,
        "axes": [asdict(a) for a in AXES],
        "lenses": list(lenses),
        "default_lens": DEFAULT_LENS,
        "pages": PAGES,
        "branch_separator": BRANCH_SEP,
    }


@dataclass
class Instance:
    """A run's concrete steps, for tests and the run map: name, step, lens."""

    steps: list[tuple[str, str, str | None]] = field(default_factory=list)


def instance(lenses: tuple[str, ...] = LENSES) -> Instance:
    return Instance([(branch_name(n.id, lens), n.id, lens) for n, lens in expanded(lenses)])
