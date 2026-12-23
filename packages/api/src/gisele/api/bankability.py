"""The Bankability sub-page's answer, read only on a stored run: it writes
nothing, runs no step and moves no step's key.

Each column is a stored financial basis run through `gisele.core.bankability`:

- **cost-covering**, beside it: `cost_covering_finance.json`, the design the affordability step
  stores where price and uptake meet (`affordability/27`), on runs that store it; otherwise the
  column says why it is empty.

A self-check rebuilds the grant per connection from the affordable basis and compares it with the
stored headline: the page shows the check, so a basis that does not match the headline never passes
silently.

`lens_gap` splits the gap between the planner's and the investor's grant per connection and
cost-covering tariff into its four factors, on both lenses' stored designs; its two ends give back
each lens's stored figures.
"""

from __future__ import annotations

import copy
import functools
import json
from collections.abc import Callable, Mapping
from typing import Any

from gisele.api import report_cache as kept

# the file the affordability step writes where price and uptake meet, under its own name
from gisele.api.affordability import COST_COVERING_FILE
from gisele.core import bankability as bk
from gisele.core.block9 import cashflow as cf
from gisele.core.block9.rate_scenarios import BASIS_FILE, read_basis

LENS = "investor"
# the editable terms a reader may change on the page (view only: nothing is stored)
QUERY: dict[str, str] = {
    "dscr": "dscr_sizing",
    "tenor_years": "tenor_years",
    "rate_real": "debt_rate_real",
    "currency": "debt_currency",
    "gearing_cap": "gearing_cap",
}
# a rebuilt grant within a cent of the stored one matches (both are rounded to cents)
MATCH_USD = 0.011

Reader = Callable[[str, str, str], bytes | None]  # (step, lens, file) -> bytes or None


def _json(read: Reader, step: str, lens: str) -> dict[str, Any] | None:
    raw = read(step, lens, "output.json")
    if raw is None:
        return None
    try:
        out = json.loads(raw)
    except ValueError:  # a stored file that does not read: never kept
        kept.note_hole(f"{step}/{lens}: output.json does not read")
        return None
    return out if isinstance(out, dict) else None


def _grant(point: Any) -> float | None:
    p = point if isinstance(point, dict) else {}
    g = p.get("grant_per_connection_usd")
    return float(g) if isinstance(g, int | float) and not isinstance(g, bool) else None


def capex_groups(b8: Mapping[str, Any] | None) -> dict[str, float]:
    """Block 8's capex by group (its stored output at the offer), label -> USD, used as shares
    of each column's own initial capex."""
    groups = ((b8 or {}).get("capex") or {}).get("by_group") or {}
    out: dict[str, float] = {}
    for key, v in groups.items():
        if isinstance(v, dict) and isinstance(v.get("value"), int | float):
            out[str(v.get("note") or key)] = float(v["value"])
    return out


def overrides_of(query: Mapping[str, Any]) -> dict[str, Any]:
    """The page's editable terms as the parameters' overrides (tagged as a what-if), each
    checked against its bounds (`bk.TERM_BOUNDS`: a DSCR of 1.0 to 10, a tenor of 1 to 40
    whole years, a real rate of -50% to 100%, a gearing cap of 0 to 1, all finite). A term
    out of bounds, or not a number, raises ValueError with the rule in words (the route's
    422)."""
    out: dict[str, Any] = {}
    for q, name in QUERY.items():
        raw = query.get(q)
        if raw is None or raw == "":
            continue
        if name == "debt_currency":
            if raw not in bk.CURRENCIES:
                raise ValueError(f"currency must be hard or local, not {raw!r}")
            out[f"{bk.PREFIX}.{name}"] = raw
        else:
            out[f"{bk.PREFIX}.{name}"] = bk.check_term(name, raw)
    return out


def country_panel(iso3: str | None, row: Mapping[str, Any]) -> dict[str, Any]:
    """H's rules: the cited rules written for the country, else the country table's own
    framework, tariff basis and grid-arrival rule."""
    rules = bk.COUNTRY_RULES.get(iso3 or "")
    if rules is None:
        rules = [
            {"topic": topic, "rule": str(row[key]), "source": "country table"}
            for topic, key in (
                ("Framework", "framework"),
                ("Tariff", "tariff_basis"),
                ("Grid arrival", "grid_arrival_rule"),
            )
            if row.get(key)
        ]
    return {
        "iso3": iso3,
        "country": row.get("country"),
        "rules": rules,
        "not_assessed": list(bk.NOT_ASSESSED),
    }


def _stored_ends(out: Mapping[str, Any] | None) -> dict[str, Any]:
    """A lens's stored figures at the affordable tariff, which `lens_gap`'s ends give back."""
    point = (out or {}).get("at_affordable") or {}
    tariff = point.get("cost_reflective_usd_kwh")
    return {
        "grant_per_connection_usd": _grant(point),
        "cost_covering_usd_kwh": float(tariff) if isinstance(tariff, int | float) else None,
    }


def lens_gap(
    read: Reader,
    investor_basis: bytes,
    aff: Mapping[str, Any],
    planner: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """The gap between the lenses split into its four factors, on both lenses' stored designs at the
    affordable tariff."""
    basis = read("affordability", "planner", BASIS_FILE)
    if planner is None or basis is None:
        return {
            "status": "unavailable",
            "message": "This run stored no planner design at the affordable tariff, so the "
            "two lenses cannot be compared here.",
        }
    stored = {"investor": _stored_ends(aff), "planner": _stored_ends(planner)}
    return _lens_gap(investor_basis, basis, json.dumps(stored, sort_keys=True))


@functools.lru_cache(maxsize=32)
def _lens_gap(investor: bytes, planner: bytes, stored: str) -> dict[str, Any]:
    """`bk.lens_gap` on two stored designs, kept for the process: it takes about a second and no
    editable term moves it, so a what-if on the same run reads it again rather than computing it
    again. Callers get a copy."""
    return bk.lens_gap(read_basis(investor), read_basis(planner), json.loads(stored))


def answer(
    read: Reader,
    iso3: str | None,
    country: Mapping[str, Any],
    query: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Every section at the affordable tariff and, where stored, the cost-covering one."""
    p = bk.params(overrides_of(query or {}))
    row = {**country, "iso3": iso3}
    base: dict[str, Any] = {
        "code_version": bk.CODE_VERSION,
        "lens": LENS,
        "assumptions": {k: v.as_value().model_dump(mode="json") for k, v in p.items()},
        "benchmarks": bk.BENCHMARKS,
        "gaps": [{"missing": a, "used": b} for a, b in bk.GAPS],
        "country": country_panel(iso3, country),
        "notes": list(bk.NOTES),
    }
    aff = _json(read, "affordability", LENS)
    planner = _json(read, "affordability", "planner")
    basis = read("affordability", LENS, BASIS_FILE)
    if aff is None or basis is None:
        return {
            **base,
            "status": "unavailable",
            "message": "This run stored no design at the affordable tariff, so there is "
            "nothing to read. Run the study again to fill this page.",
        }
    stored = aff.get("at_affordable") or {}
    headline = {
        "tariff_usd_kwh": stored.get("tariff_usd_kwh"),
        "grant_per_connection_usd": _grant(stored),
        "planner_grant_per_connection_usd": _grant((planner or {}).get("at_affordable")),
        "planner_tariff_usd_kwh": ((planner or {}).get("at_affordable") or {}).get(
            "tariff_usd_kwh"
        ),
        "planner_label": "the public-economics figure: the grant that brings the value to "
        "zero at the country's social discount rate",
    }
    groups = capex_groups(_json(read, "block8", LENS))
    tariff, demand, case = read_basis(basis)
    rebuilt = cf.gap_split(tariff, demand, case).grant_per_connection_usd
    want = _grant(stored)
    check = {
        "rebuilt_grant_per_connection_usd": bk.rounded(rebuilt),
        "stored_grant_per_connection_usd": want,
        "matches": (rebuilt is None and want is None)
        or (rebuilt is not None and want is not None and abs(rebuilt - want) <= MATCH_USD),
        "stored_before_grant": "grant_per_connection_usd" not in stored,
        "rule": "the grant per connection rebuilt from the stored design at the affordable "
        "tariff, against the stored headline",
    }
    try:
        affordable = bk.column(tariff, demand, case, p, row, groups)
    except ValueError as exc:  # a local loan where the country has no local lending rate
        return {**base, "status": "refused", "message": str(exc), "headline": headline}
    columns: dict[str, Any] = {"affordable": {"status": "computed", **affordable}}
    cc = read("affordability", LENS, COST_COVERING_FILE)
    fixed = aff.get("fixed_point") or {}
    if cc is not None:
        t2, d2, c2 = read_basis(cc)
        columns["cost_covering"] = {"status": "computed", **bk.column(t2, d2, c2, p, row, groups)}
    elif aff.get("status") == "fixed_point":
        columns["cost_covering"] = {
            "status": "not_stored",
            "tariff_usd_kwh": fixed.get("tariff_usd_kwh"),
            "message": "Price and uptake meet here, but this run did not store the design "
            "there. Run the study again to fill this column.",
        }
    else:
        columns["cost_covering"] = {
            "status": "never_meet",
            "message": "Price and uptake never meet: no tariff both covers the cost and keeps "
            "the customers it needs.",
        }
    return {
        **base,
        "status": "computed",
        "headline": headline,
        "check": check,
        "columns": columns,
        "lens_gap": copy.deepcopy(lens_gap(read, basis, aff, planner)),
    }
