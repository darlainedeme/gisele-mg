"""The continuation run (`gisele.api.pv_siting.continuation_params`) takes the PV job's 1st plot
through blocks 5 to 8 by parameters those blocks already read: the power house as a placed point
(`root_point`), `block5.m2_per_kwp` from the fitted fence and `catalogue.civil_works` as the
catalogue's civil works plus the plot's site works. The blocks word a placed point and an edit as
the user's ("moved by the user", "entered by the user as a what-if"). Their code and versions stay
as they are, so a run with the switch off keeps every key and byte.

The tool made those moves, not the user, so what a reader is shown reads the
continuation's mark (`pv_siting.from_run`) instead: the pages, through
packages/web/src/pvMark.ts (the same rules, tested on the same strings), and the API's
descriptive text, the Assumptions drawer and its CSV (`rows`) and the report (`reader`).
The stored outputs keep the blocks' own words and tags; a run without the mark is served
exactly as before.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from gisele.core.pv_siting import FROM_RUN, PLOT

# what a reader is shown on a continuation
PLACED = "placed on the PV plot"
WORKS = "site works of the PV plot"
CATALOGUE = "the catalogue's civil works"
FENCED = "fitted fence of the PV plot"
SQUARE = "from a square of the plot's area"
# the tool's values, computed from mapped open data at placeholder rates: a proxy, not the
# user's what-if (U)
TAG = "proxy"
RESOLVED = "the PV siting"

# the blocks' own words for a placed point (`gisele.core.block5.pick.POINT_NOTE` and
# `gisele.api.runner.plot_access`), each with the continuation's; tests hold them to the
# blocks' strings
MOVED = "moved by the user"
POINT_NOTE = (
    "a point the user placed, not one of the plot finder's plots: block 5's land checks "
    "are for its plots, so the field plan checks this one"
)
PV_POINT_NOTE = (
    "the PV siting's 1st plot, not one of the plot finder's plots: block 5's land "
    "checks are for its plots, so the field plan checks this one"
)
UNPRICED = (
    "the power house is not on one of block 5's plots (placed by the user, or the load "
    "centre): its access is not priced"
)
PV_UNPRICED = (
    "the power house is on the PV plot, not one of block 5's plots: its track is in "
    "the plot's site works, on the civil works line"
)
# why block 7 weighs no other plot (`gisele.api.network_run.other_plots`)
NOT_WEIGHED = "the user placed the power house"
PV_NOT_WEIGHED = "the PV siting placed the power house on its 1st plot"
# the continuation's two edits as the core words them (`gisele.core.params.resolve`,
# `gisele.core.costs.apply_edits`, and block 8's "a user edit; " before a line's note) a
# continuation from before the civil works were priced wrote "its site works"; since it the note
# gives the catalogue's civil works and the plot's works it adds
WHAT_IF = re.compile(
    r"(?:a user edit; )?entered by the user as a what-if \(the PV siting's plot "
    r"([A-Za-z0-9]+) \(run ([A-Za-z0-9_]+)\): (its site works|fitted fence over kWp|"
    r"the catalogue's civil works USD ([0-9.]+) plus its site works USD ([0-9.]+))\)"
)
HOW_PLACED = "placed_by_user"
HOW_PV = "placed_on_pv_plot"


def mark(assumptions: Mapping[str, Any] | None) -> tuple[str, str] | None:
    """The run whose PV plots a continuation takes, and the plot, or None for any other run."""
    a = assumptions or {}
    if FROM_RUN not in a:
        return None
    return str(a[FROM_RUN]), str(a.get(PLOT) or "")


def _what_if(m: re.Match[str]) -> str:
    plot, run, what = m.group(1), m.group(2), m.group(3)
    if what == "its site works":
        return f"{WORKS}, plot {plot} of run {run}"
    if m.group(4) is not None:
        catalogue, works = float(m.group(4)), float(m.group(5))
        return (
            f"{CATALOGUE} (USD {catalogue:,.0f}) plus the {WORKS} (USD {works:,.0f}), "
            f"plot {plot} of run {run}"
        )
    return f"{FENCED} over its kWp, plot {plot} of run {run}"


def text(s: str) -> str:
    """One string in the PV siting's words (on a continuation only)."""
    if s == MOVED:
        return PLACED
    if s == NOT_WEIGHED:
        return PV_NOT_WEIGHED
    s = s.replace(POINT_NOTE, PV_POINT_NOTE).replace(UNPRICED, PV_UNPRICED)
    return WHAT_IF.sub(_what_if, s)


def _walk(o: Any) -> Any:
    if isinstance(o, str):
        return text(o)
    if isinstance(o, list):
        return [_walk(v) for v in o]
    if not isinstance(o, dict):
        return o
    out = {k: _walk(v) for k, v in o.items()}
    changed = any(isinstance(v, str) and out[k] != v for k, v in o.items())
    if changed and out.get("tag") == "user":
        out["tag"] = TAG
    if changed and out.get("resolved_from") == "user edit":
        out["resolved_from"] = RESOLVED
    if out.get("how") == HOW_PLACED:
        out["how"] = HOW_PV
    line = out.get("line")
    if line == "civil_works" and (out.get("unit_cost") or {}).get("tag") == TAG:
        amount = out.get("amount_usd")
        if isinstance(amount, dict) and amount.get("tag") == "user":
            out["amount_usd"] = {**amount, "tag": TAG}
    if line == "fencing" and isinstance(out.get("item"), str) and SQUARE not in out["item"]:
        out["item"] = f"{out['item']}, {SQUARE}"
    return out


def output(out: Any, assumptions: Mapping[str, Any] | None) -> Any:
    """A step's output (or layer) as a reader is shown it: a continuation's in the PV
    siting's words, a copy; any other run's the very object given."""
    return out if mark(assumptions) is None else _walk(out)


def rows(
    table: Sequence[dict[str, Any]], assumptions: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    """The Assumptions drawer's rows (and its CSV's): on a continuation the two edits the
    PV job made read as its, tagged proxy, not as the user's what-ifs."""
    if mark(assumptions) is None:
        return list(table)
    out = []
    for r in table:
        note = r.get("note")
        if isinstance(note, str) and WHAT_IF.search(note):
            r = {**r, "note": text(note), "tag": TAG if r.get("tag") == "user" else r.get("tag")}
        out.append(r)
    return out


def reader(
    read: Callable[[str], dict[str, Any] | None], assumptions: Mapping[str, Any] | None
) -> Callable[[str], dict[str, Any] | None]:
    """The report's reader of step outputs: on a continuation each output in the PV
    siting's words; any other run's reader, the very function given."""
    if mark(assumptions) is None:
        return read

    def reading(name: str) -> dict[str, Any] | None:
        got = read(name)
        return None if got is None else output(got, assumptions)

    return reading
