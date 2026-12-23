"""Every input a run used, and assumption sets.

`table` lists every input of blocks 1 to 9 and the loop: each block's parameters, the
unit-cost catalogue, the country table's row, the cost of capital, the offer and the
run's own settings, with the value used, its unit, the default, the source and the
tag. A user edit is tagged U, or M when the user marks it as a quote or survey
figure. Where a block has run, the value is the one its output says it used (a
default can depend on the site, the country or the operating model).

An assumption set is what the user changed: the edits (`<prefix>.<name>`), the offer
fields they set, the run settings off their defaults, and the supply settings. As a
CSV (block, key, value, unit, source, note) it reads back to the same run parameters:
values are written as JSON where they are not text, so a number, a switch or a list
comes back as it went out.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from enum import Enum
from types import SimpleNamespace
from typing import Any, cast

from pydantic import BaseModel

from gisele.api import rwi_credit
from gisele.core.block3.model import CONNECTION_SHARE_KEY, connection_share
from gisele.core.block9.sensitivity import KEYS as _ROW11_STUDY
from gisele.core.params import Param, param, resolve

# the page each group of inputs belongs to (the drawer groups parameters by page, then by subject,
# in the page order); the run's own settings go by field
PAGE_OF: dict[str, str] = {
    "block1": "context",
    "block2": "community",
    "block3": "demand",
    "block4": "productive",
    "block5": "resource",
    "block6": "supply",
    "block7": "network",
    "block8": "costs",
    "block9": "business",
    "finance": "business",
    "ws10": "business",
    "row11": "supply",
    "row11_study": "business",
    "ws07": "business",
    "ws03": "productive",
    "ws03_income": "demand",
    "loop": "business",
    "mgpy": "supply",
    "ws05": "supply",
    "catalogue": "costs",
    "country": "context",
    "offer": "demand",
    "supply": "supply",
}
RUN_PAGE: dict[str, str] = {
    "as_of_year": "site",
    "bundles": "demand",
    "draws": "demand",
    "seed": "demand",
    "appliance_financing": "productive",
    "productive_v2": "productive",
    "mode": "business",
}
# the subject of a parameter within its page: the first rule whose prefix the name starts
# with (the catalogue's rows go by their category, the country's columns by these rules)
SUBJECT_RULES: dict[str, tuple[tuple[str, str], ...]] = {
    "block1": (
        ("hrea_", "served buildings"),
        ("served_", "served buildings"),
        ("drop_", "served buildings"),
        ("protected_", "protected areas"),
        ("", "the grid"),
    ),
    "block2": (
        ("whole_community", "served buildings"),
        ("household", "households"),
        ("max_households", "households"),
        ("hrea_", "served buildings"),
        ("h3_", "survey sections"),
        ("partition_", "survey sections"),
        ("buildings_per_section", "survey sections"),
        ("max_sections", "survey sections"),
        ("min_face", "survey sections"),
        ("official_", "public facilities"),
        ("", "classification"),
    ),
    "block3": (
        ("conn_", "connection curve"),
        ("plateau", "connection curve"),
        ("instalment", "fee and instalments"),
        ("upfront", "fee and instalments"),
        ("wiring", "house wiring"),
        ("monthly_", "willingness to pay"),
        ("wealth", "willingness to pay"),
        ("realisation", "willingness to pay"),
        ("landlord", "willingness to pay"),
        ("tenant", "willingness to pay"),
        ("households_jitter", "design adjustments"),
        ("safety", "design adjustments"),
        ("technical_losses", "design adjustments"),
        ("adoption", "growth"),
        ("growth", "growth"),
        ("horizon", "growth"),
        ("migration", "growth"),
        ("cooling", "load profiles"),
        ("draws", "Monte Carlo"),
        ("seed", "Monte Carlo"),
        ("", "calibration"),
    ),
    "block4": (
        ("es_generator", "diesel baseline"),
        ("genset", "diesel baseline"),
        ("reference_tariff", "price response"),
        ("elasticity", "price response"),
        ("volume", "price response"),
        ("anchor", "anchor loads"),
        ("three_phase", "loads"),
        ("logistic", "uptake"),
        ("household_entrepreneurs", "uptake"),
        ("lever2", "uptake"),
        ("productive_seasonality", "loads"),
        ("amda", "calibration"),
        ("", "what is there"),
    ),
    "block5": (
        ("penalty", "ranking"),
        ("weight_", "ranking"),
        ("candidates", "ranking"),
        ("kwh_per_household", "load centre"),
        ("public_kwh", "load centre"),
        ("wind", "wind"),
        ("m2_per", "plot size"),
        ("spacing", "plot size"),
        ("powerhouse", "plot size"),
        ("plot_growth", "plot size"),
        ("pv_oversize", "plot size"),
        ("solar_fallback", "the sun"),
        ("solar_uncertainty", "the sun"),
        ("", "land checks"),
    ),
    "block6": (
        ("max_unserved", "reliability"),
        ("cost_of_lost", "reliability"),
        ("genset", "generator"),
        ("diesel", "generator"),
        ("battery", "battery"),
        ("pv_", "PV"),
        ("fuel_sensitivity", "sensitivities"),
        ("", "sizing"),
    ),
    "block7": (
        ("connection_cost_cap", "connection cost cap"),
        ("reuse_existing", "existing lines"),
        ("mv_", "MV option"),
        ("swer", "MV option"),
        ("transformer", "transformers"),
        ("single_phase", "transformers"),
        ("lv_max_reach", "LV reach"),
        ("horizon", "design horizon"),
        ("power_house", "power house"),
        ("max_drop", "service drops"),
        ("drop_", "service drops"),
        ("min_drop", "service drops"),
        ("pole_span", "poles"),
        ("earthing", "poles"),
        ("angle", "poles"),
        ("switch", "switches"),
        ("v_min", "electrical checks"),
        ("thermal", "electrical checks"),
        ("lv_kv", "electrical checks"),
        ("power_factor", "electrical checks"),
        ("sc_grid", "electrical checks"),
        ("productive_load", "loads"),
        ("guard_", "input guard"),
        ("k_", "feeder search"),
        ("lv_feeders", "feeder search"),
        ("draws", "Monte Carlo"),
        ("", "routing"),
    ),
    "block8": (
        ("staffing", "staffing"),
        ("typical", "operating costs"),
        ("opex", "operating costs"),
        ("operating_model", "operating model"),
        ("powerhouse", "power house"),
        ("fence", "power house"),
        ("pole_material", "network"),
        ("draws", "spread"),
        ("spread", "spread"),
        ("", "finance and tax"),
    ),
    "block9": (
        ("operating_model", "operating model"),
        # how public facilities are billed and who pays, together
        ("public_", "public facilities"),
        ("tariff", "tariffs"),
        ("productive_tariff", "tariffs"),
        ("fixed_charge", "tariffs"),
        ("affordable_share_of_offer", "tariffs"),
        ("metering", "collection"),
        ("channel", "collection"),
        ("payment", "collection"),
        ("collection", "collection"),
        ("non_technical", "collection"),
        ("instalment", "collection"),
        ("debt", "financing"),
        ("dscr", "financing"),
        ("working_capital", "financing"),
        ("regulatory", "financing"),
        ("community_grant", "financing"),
        ("inflation", "currency"),
        ("depreciation", "currency"),
        ("devaluation", "currency"),
        ("arrival", "grid arrival"),
        ("grid_", "grid comparison"),
        ("utility_rate", "grid comparison"),
        ("draws", "Monte Carlo"),
        ("", "subsidies and instruments"),
    ),
    "finance": (("project_years", "horizon"), ("", "cost of capital")),
    "loop": (("", "affordability loop"),),
    "mgpy": (("", "MicroGridsPy"),),
    "country": (
        ("minigrid_tariff", "tariffs"),
        ("utility_", "tariffs"),
        ("tariff_", "tariffs"),
        ("connection_fee", "tariffs"),
        ("vat", "taxes"),
        ("import_duty", "taxes"),
        ("solar_exemption", "taxes"),
        ("corporate_tax", "taxes"),
        ("tax_", "taxes"),
        ("wacc", "cost of capital"),
        ("inflation", "currency"),
        ("fx_", "currency"),
        ("currency", "currency"),
        ("rbf", "subsidies"),
        ("persons_per_household", "households"),
        ("diesel", "fuel"),
        ("", "regulation"),
    ),
    "offer": (("", "the offer"),),
    "supply": (("", "supply settings"),),
    "run": (("", "the run"),),
}


def subject_of(prefix: str, name: str, category: str | None = None) -> str:
    """The subject a parameter is grouped under on its page."""
    if prefix == "catalogue" and category:
        return category.replace("_", " ")
    for start, subject in SUBJECT_RULES.get(prefix, ()):
        if name.startswith(start):
            return subject
    return "general"


SECTIONS: dict[str, tuple[str, str]] = {
    # prefix: (title, the first block an edit re-runs)
    "block1": ("Context", "block1"),
    "block2": ("Community", "block2"),
    "block3": ("Demand", "block3"),
    "block4": ("Productive use", "block4"),
    "block5": ("Site and resource", "block5"),
    "block6": ("Supply", "block6"),
    "block7": ("Network", "block7"),
    "block8": ("Costs", "block8"),
    "block9": ("Business model", "block9"),
    "finance": ("Cost of capital", "block6"),
    "loop": ("Affordability loop", "affordability"),
    "ws10": ("Discount-rate scenarios", "block9_rates"),
    "row11": ("Solar yield record", "row11_yield"),
    "row11_study": ("User-chosen sensitivity", "row11_study"),
    "ws07": ("Dated grant and loan ledgers", "block9"),
    "ws03": ("Productive appliance finance", "block4"),
    "ws03_income": ("Income feedback", "block3_income"),
    "mgpy": ("MicroGridsPy", "block6_mgpy"),
    "ws05": ("Asset ageing", "block6"),
    "catalogue": ("Unit costs", "block6"),
    "country": ("Country table", "block1"),
    "offer": ("The offer", "block3"),
    "supply": ("Supply settings", "block6"),
    "run": ("The run", "block1"),
}
# a key filed under another group than its prefix's: the two `ws03.` switches sit on different
# pages, each with its own heading and first step
GROUP_OF: dict[str, str] = {
    "ws03.productive_income_feedback": "ws03_income",
    **dict.fromkeys(_ROW11_STUDY, "row11_study"),
}
# the run settings an assumption set carries, and their defaults
RUN_FIELDS = (
    "mode",
    "bundles",
    "draws",
    "seed",
    "as_of_year",
    "appliance_financing",
    "productive_v2",
)
RETIRED_RUN_FIELDS = {"lens": "every run holds both lenses: the lens is a view now"}
# inputs a file saved before them can name and that no longer exist, read past with a note
RETIRED_INPUTS = {
    "block3.instalment_default_rate": "one number in one place: the share of "
    "instalments never paid is block9.instalment_default",
    "mgpy.time_limit_s": "a solve stops when it converges, never on the clock: "
    "mgpy.safety_limit_s is the safety stop, which "
    "fails the step with no answer",
    "block4.lever1_growth": "block 4's generic growth of the businesses found (lever 1, 10, 30 "
    "and 50% by bundle) is removed: only "
    "firm-specific trends remain",
}
COUNTRY_SKIP_SUFFIXES = ("_note", "_source", "_label", "_basis", "_url")
COUNTRY_SKIP = ("iso3", "name", "country")
# a country column whose note sits in a column not named `<column>_note`: the drawer's basis reads
# it there, so a placeholder's note shows as its basis (the register)
COUNTRY_NOTE_OF = {
    "inflation_differential": "inflation_note",
    "minigrid_tariff_usd_kwh": "minigrid_tariff_note",
    "minigrid_tariff_local_kwh": "minigrid_tariff_note",
    "utility_standard_usd_kwh": "utility_standard_note",
    "utility_standard_local_kwh": "utility_standard_note",
    "vat_rate": "tax_note",
    "import_duty_rate": "tax_note",
    "solar_exemption": "tax_note",
    "corporate_tax_rate": "corporate_tax_note",
    "tax_depreciation_years": "corporate_tax_note",
    "tax_loss_carry_years": "corporate_tax_note",
    "rbf_usd_per_connection": "rbf_note",
    "lv_voltage_tolerance": "lv_voltage_note",
}


def _plain(v: Any) -> Any:
    """A JSON-safe value (tuples as lists, enums as their value, models as dicts)."""
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, BaseModel):
        return v.model_dump(mode="json")
    if isinstance(v, tuple | list):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    return v


def _num(raw: Any) -> Any:
    """A country-table cell as a number where it is one."""
    if raw in (None, ""):
        return None
    try:
        f = float(raw)
    except (TypeError, ValueError):
        return raw
    return int(f) if f.is_integer() and "." not in str(raw) else f


# inputs the runner reads for a block outside its parameter table
EXTRA: dict[str, dict[str, Param]] = {
    "block6": {
        "diesel_usd_l": param(
            None,
            "USD/l",
            "the pump price block 6 prices the generator's fuel at: the country table's "
            "diesel price unless edited here",
        )
    }
}


def param_tables(
    assumptions: Mapping[str, Any],
    operating_model: str,
    lead: Mapping[str, tuple[Any, str]] | None = None,
    handed: Mapping[str, Mapping[str, tuple[Any, str]]] | None = None,
) -> dict[str, tuple[dict[str, Param], dict[str, Param]]]:
    """Each block's parameters: (the defaults, the values under the user's edits). `lead` is the
    operating model the lens hands blocks 8 and 9 as their default, `handed` the other defaults the
    run hands a block by name (block 9's public tariff, the country's regulated one)."""
    from gisele.core.block1.context import PARAMS as P1
    from gisele.core.block2.attributes import PARAMS as P2A
    from gisele.core.block2.household_rule import PARAMS as P2H
    from gisele.core.block2.lone_small_homes import PARAMS as P2L
    from gisele.core.block2.official import PARAMS as P2O
    from gisele.core.block2.sections import PARAMS as P2S
    from gisele.core.block2.served_rule import PARAMS as P2R
    from gisele.core.block3.income import PARAMS as P3I
    from gisele.core.block3.library_source import PARAMS as P3L
    from gisele.core.block3.model import PARAMS as P3
    from gisele.core.block4.appliance_finance import PARAMS as P4F
    from gisele.core.block4.bricks import PARAMS as P4B
    from gisele.core.block4.business_sources import PARAMS as P4S3
    from gisele.core.block4.lever3 import PARAMS as P4L
    from gisele.core.block4.population import PARAMS as P4P
    from gisele.core.block4.productive import PARAMS as P4
    from gisele.core.block4.productive import SCENARIOS as P4S
    from gisele.core.block4.productive import lever2_with_note
    from gisele.core.block5.siting import PARAMS as P5
    from gisele.core.block5.yield_record import PARAMS as P11
    from gisele.core.block6.ageing import PARAMS as PA
    from gisele.core.block6.mgpy_bridge import PARAMS as PM
    from gisele.core.block6.supply import PARAMS as P6
    from gisele.core.block7.guard import resolved as g7
    from gisele.core.block7.network import resolved as p7
    from gisele.core.block8.costing import PARAMS as P8
    from gisele.core.block9.instruments import PARAMS as P7
    from gisele.core.block9.loop import PARAMS as PL
    from gisele.core.block9.model import PARAMS as P9
    from gisele.core.block9.rate_scenarios import PARAMS as P10
    from gisele.core.block9.sensitivity import PARAMS as P11S
    from gisele.core.block9.vat import PARAMS as P7V
    from gisele.core.finance import PARAMS as PF
    from gisele.core.household_size import PARAMS as P2Z
    from gisele.core.params import with_defaults

    lead = lead or {}

    def led(block: str, params: Mapping[str, Param]) -> dict[str, Param]:
        given = {"operating_model": lead[block]} if block in lead else {}
        return with_defaults(params, {**given, **dict((handed or {}).get(block) or {})})

    plain: dict[str, dict[str, Param]] = {
        "block1": P1,
        "block2": {**P2H, **P2L, **P2Z, **P2R, **P2A, **P2S, **P2O},
        "block3": {**P3, **P3L},
        # lever 2's share, 0% on every bundle: a row so the user can enter one, which the run then
        # tags theirs with the note
        "block4": {
            **P4,
            **P4L,
            **P4P,
            **P4B,
            **P4S3,
            "lever2_share": P4S["central"]["lever2_share"],
        },
        "ws03": {**P4F, **P3I},
        "block5": P5,
        "block6": {**P6, **EXTRA["block6"]},
        "block8": led("block8", P8),
        "block9": led("block9", P9),
        "finance": PF,
        "ws10": P10,
        "row11": {**P11, **P11S},
        "ws07": {**P7, **P7V},
        "loop": PL,
        "mgpy": PM,
        "ws05": PA,
    }
    from gisele.core.block4.population import (
        CENSUS_HOME_SHOPS,
        ENTREPRENEURS_NOTE,
        HOME_SHARE,
        RULING,
        SHOPS_RULING,
        is_on,
    )

    if is_on(assumptions or {}):
        plain["block4"]["household_entrepreneurs"] = P4["household_entrepreneurs"].model_copy(
            update={
                "value": True,
                "basis": ENTREPRENEURS_NOTE,
                "sources": (RULING, HOME_SHARE, CENSUS_HOME_SHOPS, SHOPS_RULING),
            }
        )
    out = {k: (dict(v), resolve(v, assumptions, k)) for k, v in plain.items()}
    used4 = out["block4"][1]
    used4["lever2_share"] = lever2_with_note(used4["lever2_share"])
    # the input guard's two limits are block 7's too, kept out of its stored `parameters` so
    # a run the guard does not stop keeps its bytes (block7/33)
    out["block7"] = (
        {**p7({}, operating_model), **g7(None)},
        {**p7(assumptions, operating_model), **g7(assumptions)},
    )
    return out


def _landed_tag(landed: Any, is_edit: bool, own: str) -> str:
    """The tag a row shows: what the block reported, except that a value the run handed
    the block (block 8's operating model, from block 9's) is not the user's edit."""
    if not landed or (not is_edit and str(landed) in ("user", "measured")):
        return str(own)
    return str(landed)


# inputs outside `ws07.` that are the user's alone, blank by default (tag U, no value)
USER_BLANKS = frozenset({"block8.local_content_share"})


def _row(
    prefix: str,
    name: str,
    value: Any,
    default: Any,
    unit: str | None,
    tag: str,
    source: str,
    note: str,
    edited: bool,
    editable: bool = True,
    reason: str | None = None,
    category: str | None = None,
    choices: tuple[tuple[str, str], ...] = (),
) -> dict[str, Any]:
    from gisele.core import graph

    key = f"{prefix}.{name}"
    group = GROUP_OF.get(key, prefix)
    title, reruns = SECTIONS[group]
    page = RUN_PAGE.get(name, "business") if prefix == "run" else PAGE_OF[group]
    feeds = graph.readers(key, income_feedback=key == "ws03.productive_income_feedback")
    return {
        # an input chosen from named values: the drawer shows a list, and an import refuses a value
        # that is not one of them
        **({"choices": [{"value": v, "label": lab} for v, lab in choices]} if choices else {}),
        "block": group,
        "section": title,
        "page": page,
        "page_title": graph.PAGES.get(page, page),
        "subject": subject_of(prefix, name, category),
        "key": key,
        "name": name,
        "value": _plain(value),
        "default": _plain(default),
        "unit": unit,
        "tag": tag,
        "source": source,
        "note": note,
        "edited": edited,
        "editable": editable,
        "reason": reason,
        # the first step an edit re-runs (kept for older pages), the steps whose key reads it and
        # every step a change re-runs, from the run's declared graph
        "reruns": reruns,
        "feeds": feeds,
        "recomputes": graph.downstream(feeds),
        "rerun_text": graph.rerun_text(key),
    }


def table(
    params: Any,
    catalogue_text: str,
    country_row: Mapping[str, Any] | None,
    country_source: str,
    default_offer: Any,
    outputs: Mapping[str, Mapping[str, Any]] | None = None,
    lens: str | None = None,
) -> list[dict[str, Any]]:
    """Every input the run used, grouped by block. `params` is the run's RunParams;
    `outputs` the block outputs that have landed (their parameters are the values used), under
    `lens` for the steps that vary on it."""
    from gisele.api.network_run import lead_models, operating_model
    from gisele.api.runner import SHARED_SERVED, lead_defaults, public_tariff_default
    from gisele.core.block2.twin import PRECOMPUTE_PARAMS
    from gisele.core.block3 import household_edits
    from gisele.core.block8.costing import CALIBRATED_LINES, mode_defaults
    from gisele.core.costs import (
        CATALOGUE_MODES,
        DEFAULT_CATALOGUE_MODE,
        apply_edits,
        apply_mode,
        parse_catalogue,
    )
    from gisele.data.adapters import COST_CATALOGUE_06

    edits = dict(params.assumptions)
    outputs = outputs or {}
    rows: list[dict[str, Any]] = []
    mode = edits.get("catalogue.mode", DEFAULT_CATALOGUE_MODE)
    # block 8's tax default under the lens, as the run took it (`runner.lead_defaults`: the
    # planner's capital without duty and VAT), so a file
    # exported from a lens's run reads back as that run; none for a run saved before the lenses
    taxed = (
        lead_defaults(cast(Any, SimpleNamespace(params=params, lens=lens)), "block8").get(
            "tax_exempt"
        )
        if lens
        else None
    )
    handed = {
        "block8": {**mode_defaults(mode), **({"tax_exempt": taxed} if taxed else {})},
        "block9": {"public_tariff_usd_kwh": public_tariff_default(dict(country_row or {}))},
    }
    tables = param_tables(edits, operating_model(params, lens), lead_models(params, lens), handed)
    if (params.offer or default_offer).instalment_months == 0:
        from gisele.core.block3.library_source import PARAMS as P3L
        from gisele.core.block3.model import CASH_INSTALMENT_PARAM
        from gisele.core.block3.model import PARAMS as P3

        cash = {**P3, **P3L, "instalment_wtp_multiplier": CASH_INSTALMENT_PARAM}
        tables["block3"] = (dict(cash), resolve(cash, edits, "block3"))
    for prefix, (defaults, used) in tables.items():
        landed = (outputs.get(prefix) or {}).get("parameters") or {}
        for name, d in defaults.items():
            u = used[name]
            key = f"{prefix}.{name}"
            got = landed.get(name) if isinstance(landed.get(name), dict) else None
            editable, reason = True, None
            if prefix == "block2" and name in PRECOMPUTE_PARAMS:
                editable = False
                reason = "set by the per-building precompute; an edit needs a live recompute"
            if prefix == "block2" and name == "hrea_threshold":
                editable = False
                reason = "block 1's served threshold, which both blocks read (edit it there)"
            shared = key.replace("block2.", "block1.") if prefix == "block2" else None
            is_edit = key in edits or (shared in SHARED_SERVED and shared in edits)
            # a block's output carries list and dict parameters as text: the value it used
            # is the resolved one then, so the CSV writes JSON and reads it back
            landed_value = got.get("value") if got else u.value
            if isinstance(u.value, list | tuple | dict):
                landed_value = u.value
            rows.append(
                _row(
                    prefix,
                    name,
                    landed_value,
                    d.value,
                    u.unit,
                    # a block handed a value by the run (block 8 its operating model, from
                    # block 9's) reports it as set; only the user's edits are U or M here
                    _landed_tag((got or {}).get("tag"), is_edit, u.tag.value),
                    "; ".join(u.sources) or ("the user" if is_edit else "default"),
                    str((got or {}).get("note") or u.basis),
                    is_edit,
                    editable,
                    reason,
                    choices=d.choices,
                )
            )
    if household_edits.KEY in edits:
        count = len(household_edits.read(edits))
        rows.append(
            _row(
                "block3",
                "household_demand_kwh_month",
                f"edited households: {count}",
                "edited households: 0",
                None,
                "user",
                "Household CSV upload",
                household_edits.BASIS,
                bool(count),
                False,
                "Edit individual household use in the household CSV.",
            )
        )
    # block 6's diesel price: the country's unless edited, as block 6 used it
    fuel = ((outputs.get("block6") or {}).get("fuel") or {}).get("diesel_usd_l") or {}
    for x in rows:
        if x["key"] == "block6.diesel_usd_l" and fuel:
            x["value"] = fuel.get("value")
            x["tag"] = str(fuel.get("tag") or x["tag"])
            x["source"] = "; ".join(fuel.get("sources") or []) or x["source"]
            if not x["edited"]:
                x["default"] = fuel.get("value")
    # the unit-cost catalogue, central values
    rows.append(
        _row(
            "catalogue",
            "mode",
            mode,
            DEFAULT_CATALOGUE_MODE,
            None,
            "user" if "catalogue.mode" in edits else "default",
            "cost-catalogue v5 and cost-catalogue-06-revised v2",
            "06's sourced central values and 06's own low and high, with the re-solved factor "
            "0.168005, uncalibrated at 1, or v5's placeholders "
            "and bands at 0.147",
            "catalogue.mode" in edits,
            choices=tuple(
                zip(
                    CATALOGUE_MODES,
                    (
                        "Current v5 (0.147)",
                        "Revised, recalibrated (0.168005)",
                        "Revised, uncalibrated (1)",
                    ),
                    strict=True,
                )
            ),
        )
    )
    base = apply_mode(parse_catalogue(catalogue_text), mode, COST_CATALOGUE_06.package_text())
    cat = apply_edits(base, params.for_block("catalogue"))
    # A line the operating-cost factor scales shows the rate the run applied beside the sourced one,
    # read from block 8's own record
    factor = ((outputs.get("block8") or {}).get("opex_split") or {}).get("factors") or {}
    k_other = factor.get("other")
    for rid, r in sorted(cat.items()):
        c0 = base[rid]
        applied = ""
        if (
            rid in CALIBRATED_LINES
            and k_other is not None
            and r.tag.value not in ("measured", "user")
        ):
            k = float(k_other)
            applied = (
                f"; applied in this run: {r.central:g} x {k:.3g} = {r.central * k:.3g} "
                f"{r.unit} (the operating-cost factor, calibrated to AMDA 2024; staff are "
                "not scaled)"
            )
        rows.append(
            _row(
                "catalogue",
                rid,
                r.central,
                c0.central,
                r.unit,
                r.tag.value,
                c0.source,
                (r.edit_note + "; " if r.edit_note else "")
                + f"{c0.item}: low {c0.low:g}, high {c0.high:g} ({c0.status})"
                + (f"; {c0.notes}" if c0.notes else "")
                + applied,
                f"catalogue.{rid}" in edits,
                category=c0.category,
            )
        )
        if r.bought_edit:  # a line flipped imported or local, for this run
            rows.append(
                _row(
                    "catalogue",
                    f"{rid}.bought",
                    r.bought,
                    c0.bought,
                    None,
                    "user",
                    c0.source,
                    f"{c0.item}: {r.bought_edit}; an imported line pays duty on its hardware "
                    "part, a local one VAT alone",
                    True,
                    category=c0.category,
                    choices=(("imported", "Imported"), ("local", "Bought locally")),
                )
            )
    # the country table's row, for this run only when edited
    row = dict(country_row or {})
    for col in sorted(row):
        if col in COUNTRY_SKIP or col.endswith(COUNTRY_SKIP_SUFFIXES):
            continue
        key = f"country.{col}"
        raw = edits.get(key)
        measured = isinstance(raw, dict) and bool(raw.get("measured"))
        value = (raw.get("value") if isinstance(raw, dict) else raw) if key in edits else None
        rows.append(
            _row(
                "country",
                col,
                value if key in edits else _num(row[col]),
                _num(row[col]),
                None,
                ("measured" if measured else "user") if key in edits else "default",
                country_source,
                str(row.get(COUNTRY_NOTE_OF.get(col, f"{col}_note")) or ""),
                key in edits,
            )
        )
    # the offer: the user's, or the country's default
    offer = params.offer or default_offer
    set_fields = params.offer.model_fields_set if params.offer is not None else set()
    for name in type(offer).model_fields:
        if name in ("mode",):
            continue
        rows.append(
            _row(
                "offer",
                name,
                getattr(offer, name),
                getattr(default_offer, name),
                None,
                str(offer.field_tag(name).value) if name in set_fields else "default",
                "the user" if name in set_fields else "block 3 default or the country table",
                "",
                name in set_fields,
            )
        )
    # the supply settings and the run's own
    from gisele.api.runner import RunParams
    from gisele.core.block6.supply import SupplyConfig

    sup0 = SupplyConfig()
    for name in SupplyConfig.model_fields:
        v, d = getattr(params.supply, name), getattr(sup0, name)
        rows.append(
            _row("supply", name, v, d, None, "user" if v != d else "default", "", "", v != d)
        )
    run0 = RunParams()
    for name in RUN_FIELDS:
        v, d = getattr(params, name), getattr(run0, name)
        rows.append(_row("run", name, v, d, None, "user" if v != d else "default", "", "", v != d))
    engine = run_engine(params)
    if engine != "preview":
        # on MicroGridsPy the sizing steps read its settings too (the preview-first design)
        from gisele.core import graph

        for x in rows:
            x["feeds"] = graph.readers(x["key"], engine)
            x["recomputes"] = graph.downstream(x["feeds"])
            x["rerun_text"] = graph.rerun_text(x["key"], engine)
    return rows


def run_engine(params: Any) -> str:
    """The run's supply engine as the graph names it: MicroGridsPy when the loop was re-run
    on it, block 6's LP (the preview) otherwise, a batch run's too."""
    from gisele.api.runner import supply_engine

    return supply_engine(params)


# ------------------------------------------------------------------ assumption sets

CSV_COLUMNS = ("block", "key", "value", "unit", "source", "note")


def _cell(value: Any) -> str:
    v = _plain(value)
    return v if isinstance(v, str) else json.dumps(v, sort_keys=True)


def export_set(params: Any) -> list[dict[str, str]]:
    """The run's assumption set: its edits, the offer fields it set, the supply and run
    settings off their defaults, as CSV rows."""
    from gisele.api.runner import RunParams
    from gisele.core.block6.supply import SupplyConfig

    out: list[dict[str, str]] = []
    for key, raw in sorted(params.assumptions.items()):
        measured = isinstance(raw, dict) and bool(raw.get("measured"))
        value = raw["value"] if isinstance(raw, dict) and "value" in raw else raw
        note = str(raw.get("note") or "") if isinstance(raw, dict) else ""
        out.append(
            {
                "block": key.split(".", 1)[0],
                "key": key,
                "value": _cell(value),
                "unit": "",
                "source": "measured" if measured else "user",
                "note": note,
            }
        )
    if params.offer is not None:
        for name in sorted(params.offer.model_fields_set):
            out.append(
                {
                    "block": "offer",
                    "key": f"offer.{name}",
                    "value": _cell(getattr(params.offer, name)),
                    "unit": "",
                    "source": "user",
                    "note": "",
                }
            )
    sup0 = SupplyConfig()
    for name in SupplyConfig.model_fields:
        v = getattr(params.supply, name)
        if v != getattr(sup0, name):
            out.append(
                {
                    "block": "supply",
                    "key": f"supply.{name}",
                    "value": _cell(v),
                    "unit": "",
                    "source": "user",
                    "note": "",
                }
            )
    run0 = RunParams()
    for name in RUN_FIELDS:
        v = getattr(params, name)
        if v != getattr(run0, name):
            out.append(
                {
                    "block": "run",
                    "key": f"run.{name}",
                    "value": _cell(v),
                    "unit": "",
                    "source": "user",
                    "note": "",
                }
            )
    return out


def to_csv(rows: list[dict[str, str]]) -> str:
    sink = io.StringIO()
    w = csv.DictWriter(sink, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in CSV_COLUMNS})
    return sink.getvalue()


def _parse(raw: str, text_default: bool) -> Any:
    if text_default:
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def import_set(text: str) -> dict[str, Any]:
    """An assumption set's CSV back to run parameters: {"assumptions", "offer",
    "supply", "run", "errors", "lines"}. A key the tool does not know is refused with
    its line number, never trusted."""
    from gisele.api.runner import RunParams
    from gisele.core.block3.model import Offer
    from gisele.core.block6.supply import SupplyConfig

    known = {
        f"{prefix}.{name}"
        for prefix, (defaults, _) in param_tables({}, "private_local").items()
        for name in defaults
    }
    text_keys = {
        f"{prefix}.{name}"
        for prefix, (defaults, _) in param_tables({}, "private_local").items()
        for name, d in defaults.items()
        if isinstance(d.value, str)
    }
    assumptions: dict[str, Any] = {}
    offer: dict[str, Any] = {}
    supply: dict[str, Any] = {}
    run: dict[str, Any] = {}
    errors: list[str] = []
    notes: list[str] = []
    # the export's first line is the wealth index's credit, skipped as written
    reader = csv.DictReader(io.StringIO(rwi_credit.without_comments(text)))
    missing = [c for c in ("key", "value") if c not in (reader.fieldnames or [])]
    if missing:
        return {
            "assumptions": {},
            "offer": None,
            "supply": None,
            "run": {},
            "errors": [f"the file has no {' or '.join(missing)} column"],
            "notes": [],
            "lines": 0,
        }
    lines = 0
    for n, r in enumerate(reader, start=2):
        key = str(r.get("key") or "").strip()
        raw = str(r.get("value") or "")
        prefix, _, name = key.partition(".")
        note = str(r.get("note") or "").strip()
        measured = str(r.get("source") or "").strip().lower() in ("measured", "m")
        if prefix == "offer":
            if name not in Offer.model_fields:
                errors.append(f"line {n}: the offer has no field {name!r}")
                continue
            offer[name] = _parse(raw, isinstance(Offer.model_fields[name].default, str))
        elif prefix == "supply":
            if name not in SupplyConfig.model_fields:
                errors.append(f"line {n}: the supply settings have no field {name!r}")
                continue
            supply[name] = _parse(raw, name == "configuration")
        elif prefix == "run":
            if name in RETIRED_RUN_FIELDS:
                notes.append(f"line {n}: run.{name} read past, {RETIRED_RUN_FIELDS[name]}")
                continue
            if name not in RUN_FIELDS:
                errors.append(f"line {n}: {name!r} is not a run setting a set carries")
                continue
            run[name] = _parse(raw, name == "mode")
        elif key in RETIRED_INPUTS:
            notes.append(f"line {n}: {key} read past, {RETIRED_INPUTS[key]}")
            continue
        elif key in known or prefix in ("catalogue", "country"):
            value = _parse(raw, key in text_keys)
            from gisele.core.block3 import facilities as fac

            if key == f"block3.{CONNECTION_SHARE_KEY}":
                try:
                    connection_share(value)
                except ValueError as exc:
                    errors.append(f"line {n}: {exc}")
                    continue
            if key == fac.SWITCH:
                try:
                    fac.switch_value(value)
                except ValueError as exc:
                    errors.append(f"line {n}: {exc}")
                    continue
            if measured or note:
                entry: dict[str, Any] = {"value": value}
                if measured:
                    entry["measured"] = True
                if note:
                    entry["note"] = note
                assumptions[key] = entry
            else:
                assumptions[key] = value
        else:
            errors.append(f"line {n}: no input {key!r}")
            continue
        lines += 1
    _ = RunParams  # the fields the set's run rows name are RunParams'
    return {
        "assumptions": assumptions,
        "offer": offer or None,
        "supply": supply or None,
        "run": run,
        "errors": errors,
        "notes": notes,
        "lines": lines,
    }


# ------------------------------------------------------------------ the full CSV

# every parameter of every block, one row each: where it sits, its default and current value, unit,
# tag, source and the steps whose key reads it
FULL_COLUMNS = (
    "page",
    "subject",
    "id",
    "name",
    "default",
    "current",
    "unit",
    "tag",
    "source",
    "blocks_fed",
)
EDIT_TAGS = ("user", "measured")


def full_rows(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The drawer's rows as the full CSV: values as text where the default is text,
    JSON otherwise, so a number, a switch or a list reads back as it went out."""
    out: list[dict[str, str]] = []
    for r in rows:
        text = isinstance(r["default"], str) or (
            r["default"] is None and isinstance(r["value"], str)
        )
        out.append(
            {
                "page": str(r.get("page") or ""),
                "subject": str(r.get("subject") or ""),
                "id": r["key"],
                "name": r["name"],
                "default": _text_cell(r["default"], text),
                "current": _text_cell(r["value"], text),
                "unit": str(r.get("unit") or ""),
                "tag": str(r.get("tag") or ""),
                "source": str(r.get("source") or ""),
                "blocks_fed": " ".join(r.get("feeds") or []),
            }
        )
    return out


def _text_cell(value: Any, text: bool) -> str:
    v = _plain(value)
    if text and isinstance(v, str):
        return v
    return json.dumps(v, sort_keys=True)


def full_csv(rows: list[dict[str, Any]]) -> str:
    sink = io.StringIO()
    w = csv.DictWriter(sink, fieldnames=list(FULL_COLUMNS), lineterminator="\n")
    w.writeheader()
    for r in full_rows(rows):
        w.writerow(r)
    return sink.getvalue()


def _same(a: Any, b: Any) -> bool:
    """Equal as the CSV would write them (0.2 and 0.20, 5 and 5.0, a tuple and a list)."""
    a, b = _plain(a), _plain(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return float(a) == float(b)
    return bool(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def _read_cell(raw: str, like: Any) -> Any:
    """A CSV cell back to a value shaped like the row's default."""
    if isinstance(like, str):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def apply_full(
    text: str, base: Any, rows: list[dict[str, Any]]
) -> tuple[Any, list[str], list[str]]:
    """The full CSV back to run parameters on top of `base` (the run it was exported
    from): (the new RunParams, the keys that changed, the errors with their line). A
    row is an edit when its tag says the user set it (user, measured) or its current
    value differs from the default; everything else is the default. Ids are checked
    against the run's inputs and units against theirs, and a row that fails either is
    refused with its line, never trusted. What the CSV does not carry (overrides, pins,
    anchors, the power house) stays the base run's."""
    from gisele.api.runner import RunParams
    from gisele.core.block3.model import Offer
    from gisele.core.block6.supply import SupplyConfig

    known = {r["key"]: r for r in rows}
    errors: list[str] = []
    assumptions: dict[str, Any] = {
        key: value
        for key, value in base.assumptions.items()
        if key not in RETIRED_INPUTS and (key not in known or not known[key].get("editable", True))
    }
    offer: dict[str, Any] = {}
    supply: dict[str, Any] = {}
    run: dict[str, Any] = {}
    # the export's first line is the wealth index's credit, skipped as written
    reader = csv.DictReader(io.StringIO(rwi_credit.without_comments(text)))
    missing = [c for c in ("id", "current") if c not in (reader.fieldnames or [])]
    if missing:
        return base, [], [f"the file has no {' or '.join(missing)} column"]
    for n, r in enumerate(reader, start=2):
        key = str(r.get("id") or "").strip()
        if not key or key.removeprefix("run.") in RETIRED_RUN_FIELDS or key in RETIRED_INPUTS:
            continue
        row = known.get(key)
        if row is None:
            errors.append(f"line {n}: no input {key!r} in this run")
            continue
        unit = str(r.get("unit") or "").strip()
        if unit and row.get("unit") and unit != str(row["unit"]):
            errors.append(f"line {n}: {key} is in {row['unit']}, the file says {unit}")
            continue
        value = _read_cell(str(r.get("current") or ""), row["default"])
        if key == f"block3.{CONNECTION_SHARE_KEY}":
            try:
                connection_share(value)
            except ValueError as exc:
                errors.append(f"line {n}: {exc}")
                continue
        tag = str(r.get("tag") or "").strip().lower()
        # an edit: tagged as one, or a value off the default the file itself carries (the
        # exporting run's: a default that follows another input, block 6's diesel price
        # after an edit of the country's, is that input's value there, not an edit)
        raw_default = r.get("default")
        baseline = (
            _read_cell(str(raw_default), row["default"])
            if raw_default not in (None, "")
            else row["default"]
        )
        if key == "offer.tag":  # whether the offer's tag was set says it, not its value
            edited = tag in EDIT_TAGS
        else:
            # Preserve an explicit blank edit, but do not invent one on CSV round-trip.
            blank_contract_default = (
                (key.startswith("ws07.") or key in USER_BLANKS)
                and tag == "user"
                and value is None
                and row["default"] is None
                and not row.get("edited")
            )
            edited = (tag in EDIT_TAGS and not blank_contract_default) or not _same(value, baseline)
        if not edited:
            continue
        if not row.get("editable", True):
            if not _same(value, row["value"]):
                errors.append(f"line {n}: {key} is not editable here ({row.get('reason')})")
            continue
        allowed = [c["value"] for c in row.get("choices") or []]
        if allowed and str(value) not in allowed:
            errors.append(
                f"line {n}: {key} is one of {', '.join(allowed)}, the file says {value!r}"
            )
            continue
        prefix, _, name = key.partition(".")
        if prefix == "offer":
            offer[name] = value
        elif prefix == "supply":
            supply[name] = value
        elif prefix == "run":
            run[name] = value
        else:
            assumptions[key] = {"value": value, "measured": True} if tag == "measured" else value
    changes: dict[str, Any] = {"assumptions": assumptions, **run}
    if offer:
        # the offer says which of its fields the user set (block 3 tags the rest default):
        # the rows tagged user or measured are those fields, the tariff always among them
        if "tariff_usd_per_kwh" not in offer:
            offer["tariff_usd_per_kwh"] = known["offer.tariff_usd_per_kwh"]["value"]
        base_offer = getattr(base, "offer", None)
        if base_offer is not None and "mode" in base_offer.model_fields_set:
            offer.setdefault("mode", base_offer.mode)
        changes["offer"] = Offer(**offer)
    else:
        changes["offer"] = None
    changes["supply"] = SupplyConfig(**{**SupplyConfig().model_dump(), **supply})
    for name in RUN_FIELDS:
        if name not in run:
            changes[name] = getattr(RunParams(), name)
    new = RunParams(**{**base.model_dump(mode="json"), **_dump(changes)})
    changed = changed_keys(base, new)
    return new, changed, errors


def _dump(changes: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in changes.items():
        out[k] = v.model_dump(mode="json") if isinstance(v, BaseModel) else _plain(v)
    return out


def changed_keys(a: Any, b: Any) -> list[str]:
    """The inputs that differ between two runs' parameters, as drawer keys."""
    out: list[str] = []
    ea, eb = dict(a.assumptions), dict(b.assumptions)
    for k in sorted(set(ea) | set(eb)):
        if json.dumps(_plain(ea.get(k)), sort_keys=True) != json.dumps(
            _plain(eb.get(k)), sort_keys=True
        ):
            out.append(k)
    oa = a.offer.model_dump(mode="json") if a.offer is not None else None
    ob = b.offer.model_dump(mode="json") if b.offer is not None else None
    if oa != ob:
        names = set((oa or {}).keys()) | set((ob or {}).keys())
        out += sorted(f"offer.{n}" for n in names if (oa or {}).get(n) != (ob or {}).get(n))
    sa, sb = a.supply.model_dump(mode="json"), b.supply.model_dump(mode="json")
    out += sorted(f"supply.{n}" for n in sa if sa[n] != sb.get(n))
    for name in RUN_FIELDS:
        if _plain(getattr(a, name)) != _plain(getattr(b, name)):
            out.append(f"run.{name}")
    return out


def recompute(changed: list[str], engine: str = "preview") -> list[str]:
    """The steps a run with these inputs changed computes again (the graph's word), on
    the run's supply engine."""
    from gisele.core import graph

    steps: set[str] = set()
    for k in changed:
        steps.update(graph.reruns(k, engine))
    order = [n.id for n in graph.nodes(bool({"block3_income", "block4_income"} & steps))]
    return sorted(steps, key=order.index)
