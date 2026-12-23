"""One sizing per document.

Once MicroGridsPy's re-cost of the verdict's point is in a run, the app's pages read its blocks 6, 8
and 9 and the loop's point on its sizing in place of the preview's. The report, the risk register
and the field plan read the run on the server, so this module is their twin of that swap: a document
picks its engine once, from the lens it is drawn under, and every section reads that engine and
never a figure of the other.

- "mgpy": the run's MicroGridsPy re-cost is in for the lens, so blocks 6, 8 and 9 are its
  files (`verdict_block*.json`, the annual cash flow beside them) and the loop's output
  keeps its own facts with MicroGridsPy's point; the preview's other points, its passes
  and its search across tariffs (the curve, the second line's figures) are the preview's
  alone, so the document does not have them. A lens whose re-cost is missing reads as
  not computed, never as the preview. A run whose loop ran on MicroGridsPy
  (`supply_engine` "mgpy") is MicroGridsPy's already and reads as stored.
- "preview": no re-cost (MicroGridsPy pending, failed or off for a batch run): every
  section reads the preview, and the document says so.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, Literal

from gisele.api.mgpy_run import RESULT_FILE, VERDICT_ANNUAL, VERDICT_FILES

Reader = Callable[[str], dict[str, Any] | None]
FileReader = Callable[[str, str], bytes | None]
Engine = Literal["mgpy", "preview"]

# the steps the re-cost replaces, and the loop's output it re-points
SWAPPED = tuple(VERDICT_FILES)
LOOP = "affordability"
# the second line's step: its figures are the preview's search above the bound
RANGE = "affordability_range"

# what each engine is called where a document names it
ENGINE_WORDS: dict[Engine, str] = {
    "mgpy": "MicroGridsPy's sizing of the verdict's point",
    "preview": "the preview LP",
}


def split(name: str) -> tuple[str, str | None]:
    """A stored name's step and lens: "block9@planner" is ("block9", "planner")."""
    step, _, lens = name.partition("@")
    return step, lens or None


def mgpy_step(lens: str | None) -> str:
    return f"block6_mgpy@{lens}" if lens else "block6_mgpy"


def _at(o: Any, *path: str) -> Any:
    for k in path:
        o = o.get(k) if isinstance(o, Mapping) else None
    return o


def _num(o: Any, *path: str) -> float | None:
    x = _at(o, *path)
    if isinstance(x, bool) or not isinstance(x, int | float):
        return None
    return float(x)


def costed_ready(mg: Mapping[str, Any] | None) -> bool:
    """Whether MicroGridsPy's step holds the re-cost of the verdict's point, the twin of
    `costedReady` in sizing.ts."""
    v = _at(mg, "verdict")
    files = (v.get("files") if isinstance(v, Mapping) else None) or []
    return (
        _at(mg, "status") == "computed"
        and _at(v, "status") == "computed"
        and all(f in files for f in VERDICT_FILES.values())
    )


def with_flows(b6: dict[str, Any], mg: Mapping[str, Any] | None) -> dict[str, Any]:
    """Block 6 on MicroGridsPy with its final year's flows (`energy_flows`), for an output stored
    before block 6's shape carried them: the same final year, read from MicroGridsPy's result (`mg`,
    its step's output or the file beside block 6), so a stored run's energy balance needs no new
    run."""
    from gisele.core.block6.mgpy_bridge import energy_flows

    e = b6.get("energy_kwh")
    fy = _at(mg, "final_year")
    if not isinstance(e, Mapping) or "pv_used" in e or not isinstance(fy, Mapping):
        return b6
    loss = _num(b6, "network_losses", "annual_kwh", "value") or 0.0
    return {**b6, "energy_kwh": {**e, **energy_flows(fy, loss)}}


def swap_affordability(aff: Mapping[str, Any], mg: Mapping[str, Any]) -> dict[str, Any]:
    """The loop's output as a document on MicroGridsPy reads it, the twin of
    `swapAffordability` in sizing.ts: the loop's own facts (its outcome, the verdict's
    tariff and kind, the ceiling, its parameters and words with no cost figure) and
    MicroGridsPy's point where the preview's was."""
    verdict = _at(mg, "verdict") or {}
    point = verdict.get("mgpy")
    vs = aff.get("verdict_supply") or {}
    kind = str(verdict.get("kind") or vs.get("kind") or "")
    on = str(verdict.get("on") or vs.get("on") or "")
    t = _num(verdict, "tariff_usd_kwh")
    if t is None:
        t = _num(vs, "tariff_usd_kwh")
    cr = _num(point, "cost_reflective_usd_kwh")
    gap = cr - t if cr is not None and t is not None else None
    lg = aff.get("least_gap")
    ls = aff.get("least_subsidy")
    least_gap: dict[str, Any] | None = (
        {
            "tariff_usd_kwh": t,
            "cost_reflective_usd_kwh": cr,
            "gap_usd_kwh": gap,
            "interior": lg.get("interior"),
            "searched_usd_kwh": lg.get("searched_usd_kwh"),
            "rule": lg.get("rule"),
            "at": point,
            "scan": [],
        }
        if kind == "least_gap" and isinstance(lg, Mapping)
        else None
    )
    least_subsidy: dict[str, Any] | None = None
    if kind == "least_subsidy" and isinstance(ls, Mapping):
        unb = ls.get("unbounded")
        least_subsidy = {
            "tariff_usd_kwh": t,
            # the grant per connection, the tariff shortfall beside it
            "grant_per_connection_usd": _num(point, "grant_per_connection_usd"),
            "subsidy_pv_per_connection_usd": _num(point, "subsidy_pv_per_connection_usd"),
            "cost_reflective_usd_kwh": cr,
            "gap_usd_kwh": gap,
            "searched_usd_kwh": ls.get("searched_usd_kwh"),
            "rule": ls.get("rule"),
            # the affordable tariff the headline stays at or below: a fact of the loop
            "bound_usd_kwh": ls.get("bound_usd_kwh"),
            "bound_basis": ls.get("bound_basis"),
            "range": ls.get("range"),
            "range_message": ls.get("range_message"),
            # where the whole range's smallest sits, without its figures (the preview's)
            "unbounded": (
                {k: unb.get(k) for k in ("tariff_usd_kwh", "where", "end")}
                if isinstance(unb, Mapping)
                else None
            ),
            "at": point,
            "curve": [],
            "minima": [],
            "scan": [],
        }
    return {
        "site_id": aff.get("site_id"),
        "mode": aff.get("mode"),
        "status": aff.get("status"),
        "reason": aff.get("reason"),
        "message": aff.get("message"),
        "infeasible": aff.get("infeasible"),
        "rule": aff.get("rule"),
        "verdict": aff.get("verdict"),
        "statement": aff.get("statement"),
        "parameters": aff.get("parameters"),
        "ceiling_usd_kwh": aff.get("ceiling_usd_kwh"),
        "ceiling_basis": aff.get("ceiling_basis"),
        "notes": aff.get("notes"),
        "offer_usd_kwh": _num(aff, "at_offer", "tariff_usd_kwh"),
        "verdict_supply": {"kind": kind, "tariff_usd_kwh": t, "rule": vs.get("rule"), "on": on},
        "at_offer": point if on == "run" else None,
        "fixed_point": point if kind == "fixed_point" else None,
        "least_gap": least_gap,
        "least_subsidy": least_subsidy,
        "at_affordable": None,
        "passes": [],
        "pass_count": len(aff.get("passes") or []),
        "bracket": None,
        "mgpy_outcome": verdict.get("outcome"),
        "engine": "MicroGridsPy",
    }


def engine_of(read: Reader, lens: str | None, params: Mapping[str, Any] | None) -> Engine:
    """The engine a document drawn under `lens` reads: MicroGridsPy once its re-cost of the
    verdict's point is in for that lens (or when the loop itself ran on it), else the
    preview."""
    if (params or {}).get("supply_engine") == "mgpy":
        return "mgpy"
    mg = (read(mgpy_step(lens)) if lens else None) or read(mgpy_step(None))
    return "mgpy" if costed_ready(mg) else "preview"


def reader(
    read: Reader,
    file: FileReader,
    engine: Engine,
    params: Mapping[str, Any] | None = None,
) -> tuple[Reader, FileReader]:
    """The run's outputs as a document on `engine` reads them. On the preview, or on a run
    whose loop ran on MicroGridsPy, they are the stored ones (block 6's with its final
    year's flows, `with_flows`). Otherwise blocks 6, 8 and 9 and the loop's output are
    MicroGridsPy's re-cost under each lens, the second line's step reads as absent (its
    figures are the preview's search) and a lens without a re-cost reads as not computed."""
    from gisele.api.affordability import with_range
    from gisele.core.block3.income import enabled

    if enabled((params or {}).get("assumptions") or {}):
        base_read, base_file = read, file

        def income_step(name: str) -> str:
            return {"block3": "block3_income", "block4": "block4_income"}.get(name, name)

        def income_read(name: str) -> dict[str, Any] | None:
            return base_read(income_step(name))

        def income_file(step: str, name: str) -> bytes | None:
            return base_file(income_step(step), name)

        read, file = income_read, income_file

    if engine == "preview":
        return read, file
    if (params or {}).get("supply_engine") == "mgpy":
        # the loop ran on MicroGridsPy: block 6 is its output, its result in a file beside it

        def stored_read(name: str) -> dict[str, Any] | None:
            out = read(name)
            if out is None or split(name)[0] != "block6":
                return out
            raw = file(name, RESULT_FILE)
            return with_flows(out, json.loads(raw) if raw else None)

        return stored_read, file
    # per lens: MicroGridsPy's stored step and its output, when its re-cost is in
    seen: dict[str, tuple[str, dict[str, Any]] | None] = {}

    def found(lens: str | None) -> tuple[str, dict[str, Any]] | None:
        key = lens or ""
        if key not in seen:
            seen[key] = None
            for step in ([mgpy_step(lens)] if lens else []) + [mgpy_step(None)]:
                mg = read(step)
                if mg is not None:
                    seen[key] = (step, mg) if costed_ready(mg) else None
                    break
        return seen[key]

    def mg_of(lens: str | None) -> dict[str, Any] | None:
        hit = found(lens)
        return hit[1] if hit else None

    def costed(lens: str | None, name: str) -> bytes | None:
        hit = found(lens)
        return file(hit[0], name) if hit else None

    def swapped_read(name: str) -> dict[str, Any] | None:
        step, lens = split(name)
        if step == RANGE:
            return None
        if step == LOOP:
            raw = read(name)
            mg = mg_of(lens)
            if raw is None or mg is None:
                return None
            # the second line merged first, as the app merges it before the swap, so its
            # facts (where the whole range's smallest sits) carry over and its figures don't
            rng = read(f"{RANGE}@{lens}" if lens else RANGE)
            return swap_affordability(with_range(raw, rng, "done") if rng else raw, mg)
        if step in SWAPPED:
            raw_b = costed(lens, VERDICT_FILES[step])
            if raw_b is None:
                return None
            out: dict[str, Any] = json.loads(raw_b)
            return with_flows(out, mg_of(lens)) if step == "block6" else out
        return read(name)

    def swapped_file(step_name: str, name: str) -> bytes | None:
        step, lens = split(step_name)
        if step in SWAPPED:
            # the annual cash flow is the one file of the three the re-cost writes again
            if (step, name) == ("block9", "annual.parquet"):
                return costed(lens, VERDICT_ANNUAL)
            return None
        return file(step_name, name)

    return swapped_read, swapped_file
