"""Read the evidence for default-tagged values without changing their stored output."""

from __future__ import annotations

import csv
import re
from collections.abc import Iterator, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from gisele.api.assumptions import param_tables
from gisele.data.sources import SOURCES

AUDIT = "docs/methods/README.md"
REVIEW = "docs/methods/README.md"
CATALOGUE_REFERENCE = "docs/methods/README.md"
NOT_SOURCED = "not yet sourced"

# A past or edited value under the same key gets this citation only when it is the value the review
# assessed.
REVIEWED: dict[str, float | str | dict[str, float]] = {
    "country.currency": "MZN",
    "country.diesel_usd_l": 1.82,
    "block5.hydro_efficiency": 0.6,
    "block5.wind_rated_ms": 11,
    "block6.battery_c_rate": 0.5,
    "block6.genset_min_load": 0.3,
    "block6.wind_tie_lv_v": 400,
    "block6.wind_tie_mv_kv": 11,
    "block6.wind_tie_pole_m": 40,
    "mgpy.generator_min_output": 0.3,
    "block7.motor_start_pf": 0.35,
    "block7.power_factor_productive": 0.8,
    "block7.transformer_uk": 0.04,
    "catalogue.grid_line_om": 0.02,
    "catalogue.life_inverter": 10,
    "catalogue.life_poles": 25,
    "catalogue.life_pv": 25,
    "catalogue.om_network": 0.02,
    "catalogue.om_pv": 0.01,
    "block5.wind_cut_in_ms": 3,
    "block5.wind_cut_out_ms": 25,
    "block5.wind_hub_5kw_m": 18,
    "block5.wind_hub_20kw_m": 24,
    "block5.wind_hub_50kw_m": 36,
    "block5.wind_losses_pct": 10,
    "block5.gasifier_kg_per_kwh": 1.3,
    "block5.residue_recoverable_share": 0.25,
    "block5.water_line_clearance_m": 15,
    "block5.hydro_retained_head": 0.9,
    "block5.hydro_share_looser": 0.33,
    "block5.m2_per_kwp": 8,
    "block3.residential_kwh_month": {"ESA": 6.0, "WCA": 8.1},
    "block4.amda_commercial_kwh_month": {"ESA": 13.1, "WCA": 39.8},
    "block8.typical_connections": 209,
    # and the network keys whose sources opened once their hosts were allowed: ABB's softstarter
    # handbook, Uganda's NES study, and ARENE's and EDM's rules for Mozambique
    "block7.motor_start_multiplier": 6,
    "block7.soft_starter_multiplier": 3,
    "block7.drop_target_m": 40,
    "block7.lv_kv": 0.4,
    "block7.lv_voltage_tolerance": 0.1,
    "block7.mv_kv": 33,
}

# A rating whose source does not hold the figure stays "not yet sourced". Since added: CBN's 2-year
# moratorium and CrossBoundary 2020's 10-year tenor, p. 40.
REVIEW_FINANCE = "docs/methods/README.md"
REVIEWED_FINANCE: dict[str, float | str] = {
    "block9.affordability_package_kwh_year": 365.0,
    "block9.debt_grace_years": 2,
    "block9.debt_tenor_years": 10,
    "block9.dscr_covenant": 1.3,
    "finance.debt_share": 0.6,
    "finance.social_rate_real": 0.06,
}

OWNERS = {
    "block1": "block1",
    "block2": "block2",
    "block3": "block3",
    "block3_income": "block3",
    "block4": "block4",
    "block4_income": "block4",
    "block5": "block5",
    "block6": "block6",
    "block6_preview": "block6",
    "block6_mgpy": "mgpy",
    "block7": "block7",
    "block7_connect": "block7",
    "block7_route": "block7",
    "block8": "block8",
    "block9": "block9",
    "affordability": "loop",
}

# The producer reads these from a different namespace than the one displaying them.
SHARED = {
    ("block2", "hrea_threshold"): "block1.hrea_threshold",
    ("block6", "safety_margin"): "block3.safety_margin",
}


@lru_cache(maxsize=1)
def _keys() -> frozenset[str]:
    return frozenset(
        f"{prefix}.{name}"
        for prefix, (defaults, _) in param_tables({}, "private_local").items()
        for name in defaults
    )


@lru_cache(maxsize=1)
def _audit() -> dict[tuple[str, str], dict[str, str]]:
    # The same decision rows as packages/web/src/content/sourceAudit.csv are packaged
    # with the API, so the deployed reader does not depend on frontend source files.
    with Path(__file__).with_name("default_source_audit.csv").open(encoding="utf-8") as f:
        return {(r["key"], r["country"]): r for r in csv.DictReader(f)}


def _recorded(sources: Sequence[str]) -> list[dict[str, Any]]:
    refs = []
    for ref in sources:
        dataset, _, edition = ref.partition("@")
        held = SOURCES.get(dataset)
        # Internal tables may point to a placeholder or to a different citation per row.
        if held is None or held.needs_key or dataset in {"cost-catalogue", "country-table"}:
            continue
        year = re.fullmatch(r"(\d{4})(?:-\d{2}-\d{2})?", edition)
        refs.append(
            {
                "name": held.title,
                "url": held.homepage,
                "year": int(year[1]) if year else None,
                "edition": edition or None,
                "citation": ref,
            }
        )
    return refs


def _field(
    path: Sequence[str],
    key: str | None,
    value: Mapping[str, Any],
    country: str,
    catalogue_citation: str | None = None,
) -> dict[str, Any]:
    sources = [s for s in (value.get("sources") or []) if isinstance(s, str)]
    refs = _recorded(sources)
    basis = value.get("note")
    tag = value.get("tag")
    reference = {"label": refs[0]["citation"], "url": refs[0]["url"]} if refs else None
    status = "sourced" if refs else NOT_SOURCED
    if not refs and catalogue_citation:
        refs = [{"name": catalogue_citation, "year": None, "url": None}]
        reference = {"label": catalogue_citation, "url": CATALOGUE_REFERENCE}
        status = "sourced"
    if key is not None and tag == "default":
        audit = _audit()
        row = audit.get((key, country)) or audit.get((key, "all"))
        if row is not None:
            refs, reference, status = [], None, NOT_SOURCED
            result = row["audit"]
            if result == "model_choice":
                status = "model choice"
                refs = [{"name": "GISEle-L model choice", "year": 2026, "url": AUDIT}]
                reference = {"label": key, "url": AUDIT}
            elif (
                result in ("sourced", "proxy")
                and row.get("source")
                and not isinstance(value.get("value"), bool)
                and value.get("value")
                == (REVIEWED.get(key) if key in REVIEWED else REVIEWED_FINANCE.get(key))
            ):
                status = result
                citation = row["source"]
                year = re.search(r"\b(?:19|20)\d{2}\b", citation)
                refs = [{"name": citation, "year": int(year[0]) if year else None, "url": None}]
                reference = {
                    "label": citation,
                    "url": REVIEW if key in REVIEWED else REVIEW_FINANCE,
                }
    return {
        "path": list(path),
        "key": key,
        "unit": value.get("unit"),
        "tag": tag,
        "sources": sources,
        "source": refs[0] if refs else None,
        "reference": reference,
        "references": refs,
        "source_status": status,
        "basis": basis,
    }


def _bindings(step: str, body: Mapping[str, Any]) -> dict[tuple[str, ...], str]:
    owner = OWNERS.get(step)
    if owner is None:
        return {}
    known = _keys()
    paths: dict[tuple[str, ...], str] = {}
    for name, value in (body.get("parameters") or {}).items():
        if not isinstance(value, Mapping) or "tag" not in value:
            continue
        key = SHARED.get((owner, name), f"{owner}.{name}")
        if owner in ("block6", "block8") and name.startswith("ws05."):
            key = name
        if key in known:
            paths["parameters", name] = key
    if owner == "block3":
        offer = body.get("offer") or {}
        for name in ("tariff_usd_per_kwh", "connection_fee_usd", "wiring_usd", "instalment_months"):
            value = offer.get(name)
            if isinstance(value, Mapping) and "tag" in value:
                paths["offer", name] = f"offer.{name}"
    if owner == "block6":
        diesel = (body.get("fuel") or {}).get("diesel_usd_l") or {}
        if any(str(s).startswith("country-table@") for s in diesel.get("sources") or []):
            paths["fuel", "diesel_usd_l"] = "country.diesel_usd_l"
    if owner == "block8":
        catalogued = {line["id"] for line in body.get("catalogue") or []}
        for i, line in enumerate(body.get("capex_lines") or []):
            cost = line.get("unit_cost") or {}
            if line.get("line") in catalogued and cost.get("sources") == ["cost-catalogue"]:
                paths["capex_lines", str(i), "unit_cost"] = f"catalogue.{line['line']}"
    return paths


def _tagged(
    node: Any, path: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], Mapping[str, Any]]]:
    if isinstance(node, Mapping):
        if "tag" in node and "value" in node:
            yield path, node
        for name, child in node.items():
            if isinstance(child, Mapping | list):
                yield from _tagged(child, (*path, str(name)))
    elif isinstance(node, list):
        for i, child in enumerate(node):
            if isinstance(child, Mapping | list):
                yield from _tagged(child, (*path, str(i)))


def fields(step: str, body: Mapping[str, Any], country: str = "") -> list[dict[str, Any]]:
    paths = _bindings(step, body)
    citations = (
        {
            f"catalogue.{row['id']}": row["source"]
            for row in (body.get("catalogue") or [])
            if row.get("status") == "sourced" and row.get("id") and row.get("source")
        }
        if step == "block8"
        else {}
    )
    return [
        _field(path, paths.get(path), value, country, citations.get(paths.get(path, "")))
        for path, value in _tagged(body)
        if value["tag"] == "default" or path in paths
    ]


def assumption_evidence(row: Mapping[str, Any], country: str) -> dict[str, Any]:
    """Evidence beside a default row in the existing Assumptions JSON response. The row's own
    `source` is left as it was, so the drawer shows nothing new: the evidence sits beside it until
    the drawer reads `source_status` in its own PR."""
    if row.get("tag") != "default":
        return dict(row)
    sources = [s.strip() for s in str(row.get("source") or "").split(";") if s.strip()]
    evidence = _field((), str(row["key"]), {**row, "sources": sources}, country)
    known = evidence["source"]
    return {
        **row,
        "reference": evidence["reference"],
        "source_evidence": known,
        "source_status": evidence["source_status"],
    }
