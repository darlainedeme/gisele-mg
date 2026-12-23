"""The value of every declared input for a run.

`gisele.core.graph` declares, for each step of a run, the inputs its key reads. This
module gives each input its value on a run's state, once, so a step's key is the
values of the inputs it declares and nothing hand-built beside them. A lens branch's
state resolves the lens inputs to its own lens (`state.lens`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from gisele.core.block9.sensitivity import KEYS as _ROW11_STUDY
from gisele.core.graph import ROW11_YIELD_KEYS as _ROW11_YIELD

Resolver = Callable[[Any], Any]


def _p(name: str) -> Resolver:
    return lambda s: getattr(s.params, name)


def _edits(prefix: str) -> Resolver:
    return lambda s: s.params.for_block(prefix)


def _productive_edits(s: Any) -> dict[str, Any]:
    """Block 4 also reads the appliance finance switch under its `ws03.` key."""
    from gisele.api.runner import block4_assumptions
    from gisele.core.block4 import population

    edits = block4_assumptions(s.params)
    if population.is_on(s.params.assumptions):
        edits = {**edits, "population_code_version": population.CODE_VERSION}
    return edits


def _demand_edits(s: Any) -> dict[str, Any]:
    from gisele.core.block3.household_edits import for_key

    return for_key(s.params.for_block("block3"))


def _engine(s: Any) -> Any:
    """The engine a sizing step uses: on block 6's LP nothing of MicroGridsPy's, so a
    MicroGridsPy setting re-keys only MicroGridsPy's own step; on MicroGridsPy its code
    version, its settings and the calendar it dates its years by (the preview-first
    design), so a new bridge re-sizes what it sized."""
    from gisele.api.runner import supply_engine
    from gisele.core.block6.mgpy_bridge import CODE_VERSION

    if supply_engine(s.params) != "mgpy":
        return "preview"
    return {
        "engine": "mgpy",
        "code": CODE_VERSION,
        "mgpy": s.params.for_block("mgpy"),
        "as_of_year": s.params.as_of_year,
    }


def _keys(keys: tuple[str, ...]) -> Resolver:
    """The edits of exactly these keys."""
    return lambda s: {k: s.params.assumptions[k] for k in keys if k in s.params.assumptions}


def _wind_data(s: Any) -> Any:
    """The atlas's 10 m layer for the site's country, only with the wind reading on; None off, so
    block 5's key is as before the switch existed."""
    from gisele.api.runner import wind_digest, wind_option

    return wind_digest(s.data.ctx, s.aoi) if wind_option(s.params) else None


def _biomass_data(s: Any) -> Any:
    """MapSPAM 2020 and GLW4 for the site's country, only with the biomass reading on; None off, so
    block 5's key is as before the switch existed."""
    from gisele.api.runner import biomass_digest, biomass_option, residue_seasonal

    if not biomass_option(s.params):
        return None
    # the GGCMI calendar keys block 5 only with the seasonal residue limit on
    return biomass_digest(s.data.ctx, s.aoi, residue_seasonal(s.params))


def _hydro_data(s: Any) -> Any:
    """The HydroRIVERS cut and RiverATLAS's discharge for the site's country, and whether a batch
    may size the reaches that pass, only with the hydro reading on; None off, so block 5's key is as
    before the switch existed, and the data context is never read with the switch off, as the wind
    and biomass resolvers read theirs."""
    from gisele.api.runner import hydro_data, hydro_option

    return hydro_data(s.data.ctx, s.aoi, s.params) if hydro_option(s.params) else None


def _edit(key: str) -> Resolver:
    return lambda s: s.params.assumptions.get(key)


def _public_facilities(s: Any) -> bool:
    from gisele.api.public_facilities import enabled

    return enabled(s)


def _filled(s: Any) -> dict[str, Any]:
    """The homestead tables block 2's switches ask for: the filled ones, rule 2's (caps and
    width by the main building) or both, so a run with either on never takes a step a run
    without it stored; nothing with both off (keys as before)."""
    from gisele.api.runner import homestead_caps, households_fill
    from gisele.data.homesteads import asked

    want = asked(households_fill(s.params), homestead_caps(s.params))
    return {"homesteads_tables": want} if want else {}


def _household_rule(s: Any) -> Any:
    from gisele.core.block2.household_rule import CONTEXT_EDITS

    own = {k: s.params.assumptions[k] for k in CONTEXT_EDITS if k in s.params.assumptions}
    return {**own, **_filled(s)}


def _pins_public(s: Any) -> Any:
    from gisele.api.public_facilities import enabled
    from gisele.core.pins import public_pins

    if enabled(s):
        return s.params.pins  # stable point ids include each pin's position in its group
    return public_pins(s.params.pins)


def _pins_productive(s: Any) -> Any:
    from gisele.core.pins import productive_pins

    return productive_pins(s.params.pins)


def _pin_nodes(s: Any) -> Any:
    from gisele.core.pins import units

    return [(u, p.building_id, p.lon, p.lat) for u, p in units(s.params.pins)]


def _productive_v2(s: Any) -> Any:
    """The mode and the v2 tables read by v2 or appliance finance, outside the shared snapshot."""
    from gisele.core.block4.appliance_finance import model_of

    mode = s.params.productive_v2
    if mode == "off" and model_of(s.params.assumptions) == "off":
        return mode
    from gisele.api.productive_wiring import FINANCE_CASES_VERSION, v2_digest

    if model_of(s.params.assumptions) != "off":
        # finance on: the stored cases carry the financed energy and the pre-finance mark, so a
        # finance-on block 4 cached before that never serves; finance off, the key is the default's
        return [mode, v2_digest(s.data.ctx, s.aoi), FINANCE_CASES_VERSION]
    return [mode, v2_digest(s.data.ctx, s.aoi)]


def _moved(s: Any) -> Any:
    from gisele.api.runner import moved_source

    return moved_source(s.params.power_house_move)


def _hydro_bus(s: Any) -> Any:
    from gisele.api.runner import hydro_bus_key

    return hydro_bus_key(s)


def _twin_edits(s: Any) -> Any:
    from gisele.api.runner import twin_edits

    return {**twin_edits(s.params), **_filled(s)}


def _catalogue(block: str) -> Resolver:
    def f(s: Any) -> Any:
        from gisele.api.runner import catalogue_edits

        return catalogue_edits(s.params, block)

    return f


def _lens(s: Any) -> Any:
    from gisele.api.runner import lens_of

    return lens_of(s)


def _rate(s: Any) -> Any:
    from gisele.api.runner import lens_of, run_discount_rate

    rate = run_discount_rate(s)
    # the lens too: the steps that read the rate say whose it is, so two lenses whose
    # rates happen to agree never share an output labelled with the other's
    return {
        "lens": lens_of(s),
        "value": rate.value,
        "tag": rate.tag,
        "finance": s.params.for_block("finance"),
    }


def _operating_model(s: Any) -> Any:
    from gisele.api.network_run import operating_model
    from gisele.api.runner import lens_of

    return operating_model(s.params, lens_of(s))


def _loss_value(s: Any) -> Any:
    from gisele.api.runner import loss_value

    return loss_value(s)


def _supply_source(s: Any) -> Any:
    from gisele.api.network_run import supply_source_kw

    return supply_source_kw(s)[0]


def _loss_levels(s: Any) -> Any:
    from gisele.api.runner import loss_levels

    return loss_levels(s)


def _chosen_design(s: Any) -> Any:
    from gisele.api.network_run import chosen_design

    return chosen_design(s)


def _grid_targets(s: Any) -> Any:
    from gisele.api.runner import output_json

    return output_json(s, "block1").get("grid_targets")


RESOLVERS: dict[str, Resolver] = {
    "run.as_of_year": _p("as_of_year"),
    "run.overrides": _p("overrides"),
    "features.block2": lambda s: _features(s, "block2"),
    "features.block5": lambda s: _features(s, "block5"),
    "features.block7": lambda s: _features(s, "block7"),
    "run.offer": _p("offer"),
    "run.bundles": _p("bundles"),
    "run.pinned": _p("pinned"),
    "run.households_surveyed": _p("households_surveyed"),
    "run.draws": _p("draws"),
    "run.seed": _p("seed"),
    "run.anchors": _p("anchors"),
    "run.anchor_points": lambda s: [(a.lon, a.lat) for a in s.params.anchors],
    "run.anchor_nodes": lambda s: [(a.building_id, a.lon, a.lat) for a in s.params.anchors],
    "run.survey": _p("survey"),
    "run.financing": _p("appliance_financing"),
    "run.pins": _p("pins"),
    "run.pins_public": _pins_public,
    "run.pins_productive": _pins_productive,
    "run.pin_nodes": _pin_nodes,
    "run.productive_v2": _productive_v2,
    "run.plot_rank": _p("plot_rank"),
    "run.root_point": _p("root_point"),
    "run.plot_fit": _p("plot_fit"),
    "data.wind": _wind_data,
    "data.biomass": _biomass_data,
    "data.hydro": _hydro_data,
    "run.moved": _moved,
    "run.hydro_bus": _hydro_bus,
    "run.tried": lambda s: list(s.params.power_house_tried),
    "run.placed": lambda s: [s.params.root_point, s.params.plot_rank],
    "run.supply": _p("supply"),
    "run.configuration": lambda s: s.params.supply.configuration,
    "run.mode": _p("mode"),
    "run.batch": _p("batch"),
    "run.supply_engine": _p("supply_engine"),
    "derived.engine": _engine,
    "edits.block1": _edits("block1"),
    "edit.household_rule": _household_rule,
    "edits.block2": _twin_edits,
    "edit.persons_per_household": _edit("country.persons_per_household"),
    "edits.block3": _demand_edits,
    "edit.public_facilities": _public_facilities,
    "edit.wealth_between": _edit("block1.wealth_between_share"),
    "edit.fill_wealth": _edit("block1.fill_wealth_from_site"),
    "edit.wealth_tables": _edit("block1.wealth_rank_run_tables"),
    "edit.horizon_bundle": _edit("block7.horizon_bundle"),
    "edit.productive_tariff_ratio": _edit("block9.productive_tariff_ratio"),
    "edit.income_feedback": _edit("ws03.productive_income_feedback"),
    "edit.income_design_year": _edit("block6.design_year"),
    "edits.block4": _productive_edits,
    "edits.block5": _edits("block5"),
    "edits.block6": _edits("block6"),
    "edits.ws05": _edits("ws05"),
    "edits.block7": _edits("block7"),
    "edits.block8": _edits("block8"),
    "edits.block9": _edits("block9"),
    "edits.ws10": _edits("ws10"),
    "edits.row11_yield": _keys(_ROW11_YIELD),
    "edits.row11_study": _keys(_ROW11_STUDY),
    "edits.ws07": _edits("ws07"),
    "edits.finance": _edits("finance"),
    "edits.loop": _edits("loop"),
    "edits.mgpy": _edits("mgpy"),
    "edit.grid_offroad": _edit("block9.grid_offroad_multiplier"),
    "catalogue.all": _catalogue("all"),
    "catalogue.block6": _catalogue("block6"),
    "catalogue.block7": _catalogue("block7"),
    "catalogue.access": _catalogue("access"),
    "country": _edits("country"),
    # the table's version is in the dataset snapshot every key reads
    "productive_types": lambda s: None,
    "lens": _lens,
    "lens.rate": _rate,
    "lens.operating_model": _operating_model,
    "derived.loss_value": _loss_value,
    "derived.supply_source_kw": _supply_source,
    "derived.loss_levels": _loss_levels,
    "derived.chosen_design": _chosen_design,
    "derived.grid_targets": _grid_targets,
}


def _features(state: Any, block: str) -> Any:
    from gisele.core.features import content, for_block

    selected = for_block(state.params.features, block)
    return content(selected) if selected else None


def key_inputs(state: Any, inputs: tuple[str, ...]) -> dict[str, Any]:
    """The values of a step's declared inputs, by input id."""
    out = {i: RESOLVERS[i](state) for i in inputs}
    # drawn features, the plot-PV loop's pass, the wind layer and the biomass cells key only when a
    # run has them, so the keys of runs without them are as before
    return {i: v for i, v in out.items() if not (i.startswith("features.") or i in OPTIONAL) or v}


OPTIONAL = frozenset({"run.plot_fit", "data.wind", "data.biomass", "data.hydro", "run.hydro_bus"})
