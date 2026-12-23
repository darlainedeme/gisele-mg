"""The verdict's figures as the report and the CSV export read them: MicroGridsPy's once its sizing
of the loop's final point is done, the preview's until then, each with the engine it came from and
the note the verdict page carries ("preview sizing, MicroGridsPy pending" when the export comes
first)."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable
from typing import Any

from gisele.api import step_versions as sv
from gisele.core import graph

MGPY = "MicroGridsPy"
PREVIEW = "preview"
PENDING = "preview sizing, MicroGridsPy pending"
FAILED = "preview sizing, MicroGridsPy failed"
OLD = "preview sizing (a run saved before the preview-first design)"
# a batch run left on block 6's quick sizing (after the cost probe)
OFF = "preview sizing, MicroGridsPy off for this batch run"

# the loop's point the verdict stands on, by the kind MicroGridsPy sized
POINT_OF = {
    "fixed_point": ("fixed_point",),
    "least_subsidy": ("least_subsidy", "at"),
    "least_gap": ("least_gap", "at"),
    "offer": ("at_offer",),
}


def preview_first(params: dict[str, Any]) -> bool:
    """Whether the run shows the preview first (every run since the design; a run saved
    before it opens unchanged)."""
    return "supply_engine" in params


def run_engine(params: dict[str, Any]) -> str:
    """The run's supply engine: MicroGridsPy when the loop was re-run on it, the preview otherwise
    (a batch run's too)."""
    return "mgpy" if params.get("supply_engine") == "mgpy" else "preview"


def _row(blocks: list[dict[str, Any]], step: str, lens: str | None) -> dict[str, Any] | None:
    names = [graph.branch_name(step, lens), step] if lens else [step]
    for name in names:
        for b in blocks:
            if b.get("block") == name:
                return b
    return None


def _at(o: Any, path: tuple[str, ...]) -> Any:
    for k in path:
        o = o.get(k) if isinstance(o, dict) else None
    return o


def sizing(
    params: dict[str, Any],
    row: dict[str, Any] | None,
    mg: dict[str, Any] | None,
) -> dict[str, Any]:
    """MicroGridsPy's state on a lens and the engine the verdict's figures come from:
    waiting (for the loop's final point), running, done or failed, with its times and a
    failure's reason; the note the verdict page carries."""
    base = {
        "started_at": (row or {}).get("started_at"),
        "finished_at": (row or {}).get("finished_at"),
        "duration_ms": (row or {}).get("duration_ms"),
    }
    if not preview_first(params):
        return {**base, "status": "absent", "engine": PREVIEW, "note": OLD, "reason": None}
    if run_engine(params) == "mgpy":
        return {**base, "status": "engine", "engine": MGPY, "note": MGPY, "reason": None}
    if params.get("supply_engine") == "preview_only":
        return {**base, "status": "off", "engine": PREVIEW, "note": OFF, "reason": None}
    status = (row or {}).get("status")
    if status in (None, "pending"):
        return {**base, "status": "waiting", "engine": PREVIEW, "note": PENDING, "reason": None}
    if status == "running":
        return {**base, "status": "running", "engine": PREVIEW, "note": PENDING, "reason": None}
    if status == "failed":
        why = str((row or {}).get("error") or "the step failed")
        return {
            **base,
            "status": "failed",
            "engine": PREVIEW,
            "note": f"{FAILED}: {why}",
            "reason": why,
        }
    if mg is None:
        return {**base, "status": "running", "engine": PREVIEW, "note": PENDING, "reason": None}
    if mg.get("status") == "not_run":
        why = str(mg.get("message") or "MicroGridsPy did not run")
        return {
            **base,
            "status": "not_run",
            "engine": PREVIEW,
            "note": f"preview sizing: {why}",
            "reason": why,
        }
    verdict = mg.get("verdict") or {}
    if mg.get("status") != "computed" or verdict.get("status") != "computed":
        why = str(
            mg.get("message")
            if mg.get("status") != "computed"
            else verdict.get("message") or "the verdict's point was not costed"
        )
        return {
            **base,
            "status": "failed",
            "engine": PREVIEW,
            "note": f"{FAILED}: {why}",
            "reason": why,
        }
    return {**base, "status": "done", "engine": MGPY, "note": MGPY, "reason": None}


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) < 2 else f"{', '.join(xs[:-1])} and {xs[-1]}"


def power_check(mg: dict[str, Any] | None) -> dict[str, Any] | None:
    """MicroGridsPy's plant against block 6's power floor in words, beside the verdict's figures (a
    failure shown on the Supply page and in the verdict, not only in the data; the web's
    `powerCheckOf` says the same sentence). MicroGridsPy 2.1 has no inverter-charger variable, so
    the floor is checked on its sizing, not imposed, unless a hydro scheme is held. None when the
    floor was not checked."""
    pf = (mg or {}).get("power_floor")
    if not isinstance(pf, dict) or pf.get("status") not in ("pass", "fail"):
        return None
    steps = [s for s in pf.get("steps") or [] if isinstance(s, dict)]
    imposed = bool(pf.get("imposed"))

    def n(s: dict[str, Any], k: str) -> float:
        v = s.get(k)
        return float(v) if isinstance(v, (int, float)) else 0.0

    if pf["status"] == "pass":
        top = max((n(s, "floor_kw") for s in steps), default=0.0)
        head = "Power check passed"
        body = (
            "MicroGridsPy's plant carries the power floor at every expansion step, "
            f"up to {top:,.1f} kW."
        )
        return {
            "key": "power_floor",
            "status": "pass",
            "imposed": imposed,
            "shortfall_kw": 0.0,
            "steps": [],
            "head": head,
            "text": f"{head}: {body}",
        }
    short = [s for s in steps if s.get("meets") is not True]
    worst = max(short, key=lambda s: n(s, "shortfall_kw"), default={})
    years = _and([f"{s.get('from_year')} to {s.get('to_year')}" for s in short])
    shortfall = float(pf.get("shortfall_kw") or n(worst, "shortfall_kw"))
    held = (
        "The floor was imposed on this sizing and is still not met."
        if imposed
        else "The quick sizing holds this floor; MicroGridsPy's sizing is only checked against "
        "it, so in those years this plant may not carry its night-time peak."
    )
    head = "Power check failed"
    body = (
        f"MicroGridsPy's plant falls {shortfall:,.1f} kW short of the power floor in years "
        f"{years}. Its battery inverter and generators carry {n(worst, 'firm_kw'):,.1f} kW "
        f"against a floor of {n(worst, 'floor_kw'):,.1f} kW, the largest night-time load of year "
        f"{worst.get('floor_year', '–')}. {held}"
    )
    return {
        "key": "power_floor",
        "status": "fail",
        "imposed": imposed,
        "shortfall_kw": shortfall,
        "steps": [int(s["step"]) for s in short if isinstance(s.get("step"), int)],
        "head": head,
        "text": f"{head}: {body}",
    }


def lens_view(
    params: dict[str, Any],
    aff: dict[str, Any] | None,
    row: dict[str, Any] | None,
    mg: dict[str, Any] | None,
) -> dict[str, Any]:
    """One lens's verdict: the loop's outcome, the point it stands on and its figures,
    MicroGridsPy's when done, with the banner's test and statement."""
    from gisele.api.affordability import statement_text
    from gisele.api.mgpy_run import BANNER_SHARE, compare

    state = sizing(params, row, mg)
    # MicroGridsPy's power check, where its plant is the verdict's
    check = power_check(mg) if state["status"] in ("done", "engine") else None
    out: dict[str, Any] = {
        "sizing": state,
        "note": state["note"],
        "engine": state["engine"],
        "checks": [check] if check else [],
    }
    if aff is None:
        return {**out, "outcome": None, "figures": [], "banner": False}
    supply = aff.get("verdict_supply") or {}
    kind = str(supply.get("kind") or "")
    point = _at(aff, POINT_OF.get(kind, ())) if kind in POINT_OF else None
    outcome = {
        "status": aff.get("status"),
        "reason": aff.get("reason"),
        "verdict": aff.get("verdict"),
        "message": aff.get("message"),
        "kind": kind or None,
        "tariff_usd_kwh": supply.get("tariff_usd_kwh"),
        "rule": supply.get("rule"),
        # the second line's state: pending while the whole range is searched, then done, none or
        # failed
        "second_line": (aff.get("least_subsidy") or {}).get("range"),
    }
    verdict = (mg or {}).get("verdict") or {}
    if state["status"] == "done":
        rows = verdict.get("rows") or []
        figures = [{**r, "value": r.get("mgpy"), "engine": MGPY} for r in rows]
        outcome["mgpy"] = verdict.get("outcome")
        # the loop's sentence with MicroGridsPy's figures at the point
        outcome["text"] = statement_text(aff.get("statement"), verdict.get("mgpy"))
        return {
            **out,
            "outcome": outcome,
            "figures": figures,
            "banner": bool(verdict.get("banner")),
            "banner_share": verdict.get("banner_share", BANNER_SHARE),
            "statement": verdict.get("statement"),
            "rerun": verdict.get("rerun"),
        }
    outcome["text"] = statement_text(
        aff.get("statement"),
        point if isinstance(point, dict) else None,
        (aff.get("least_subsidy") or {}).get("unbounded"),
    )
    rows = compare(point or {}, {}) if isinstance(point, dict) else []
    engine = state["engine"]
    figures = [
        {
            **r,
            "value": r.get("preview"),
            "engine": engine,
            # on the MicroGridsPy engine the loop's own point is MicroGridsPy's
            "preview": r.get("preview") if engine == PREVIEW else None,
            "mgpy": r.get("preview") if engine == MGPY else None,
            "change": None,
            "over_banner_share": False,
        }
        for r in rows
    ]
    return {**out, "outcome": outcome, "figures": figures, "banner": False}


def _stored(
    read: Callable[[str], dict[str, Any] | None], row: dict[str, Any] | None
) -> dict[str, Any] | None:
    """A step's stored output by its registry row, when the step is done or cached."""
    if not row or row.get("status") not in ("done", "cached"):
        return None
    return read(str(row["block"]))


def view(
    run: dict[str, Any],
    blocks: list[dict[str, Any]],
    read: Callable[[str], dict[str, Any] | None],
    lenses: list[str],
    branched: bool,
    indexes: sv.Indexes | None = None,
) -> dict[str, Any]:
    """The run's verdict under each lens it holds. `read` gives a stored step's output by its stored
    name, None when it is not there. `code_sha` is the run's commit, and each lens's `step_versions`
    the versions of the steps its figures were read from, through `indexes`; None without that
    reader."""
    from gisele.api.affordability import with_range

    params = run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    out: dict[str, Any] = {}
    for lens in lenses:
        on = lens if branched else None
        aff_row = _row(blocks, "affordability", on)
        mg_row = _row(blocks, "block6_mgpy", on)
        rg_row = _row(blocks, "affordability_range", on)
        seen: list[str] = []
        found = sv.noting(read, seen)
        aff = _stored(found, aff_row)
        if aff is not None:
            # the second line from its own step, after the verdict
            rg = _stored(found, rg_row)
            aff = with_range(aff, rg, None if rg_row is None else str(rg_row.get("status")))
        mg = _stored(found, mg_row)
        out[lens] = {
            **lens_view(params, aff, mg_row, mg),
            "step_versions": sv.of_steps(seen, indexes),
        }
    return {
        "run_id": run.get("run_id"),
        "code_sha": run.get("git_sha"),
        "lenses": out,
        # a batch run's loop re-run on MicroGridsPy: the run it came from and both outcomes, and the
        # run a run continues in (a move or that re-run)
        "loop_rerun": params.get("loop_rerun"),
        "continued_in": run.get("moved_to"),
    }


HEADER = [
    "lens",
    "key",
    "quantity",
    "value",
    "unit",
    "engine",
    "preview",
    "micro_grids_py",
    "change",
    "sizing",
    # the run's commit and the versions of the steps the lens's figures come from
    "code_sha",
    "step_versions",
]


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def to_csv(v: dict[str, Any]) -> str:
    """The verdict as CSV, a row per figure and lens, the outcome first; every row says
    which sizing it is ("preview sizing, MicroGridsPy pending" before MicroGridsPy is done)."""
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(HEADER)
    sha = v.get("code_sha") or ""
    for lens, lv in (v.get("lenses") or {}).items():
        note = lv.get("note")
        o = lv.get("outcome") or {}
        mo = o.get("mgpy") or {}
        versions = lv.get("step_versions") or ""

        def put(cells: list[Any], versions: str = versions) -> None:
            # every row ends with the run's commit and its lens's step versions
            out.writerow([*cells, sha, versions])

        put(
            [
                lens,
                "outcome",
                "The loop's outcome",
                o.get("status"),
                "",
                lv.get("engine"),
                mo.get("preview", ""),
                mo.get("mgpy", ""),
                "flips" if mo.get("flips") else "",
                note,
            ]
        )
        if o.get("text"):
            # the loop's result in words, its figures the sizing's this row names
            put(
                [
                    lens,
                    "statement",
                    "The loop's result",
                    o["text"],
                    "",
                    lv.get("engine"),
                    "",
                    "",
                    "",
                    note,
                ]
            )
        put(
            [
                lens,
                "tariff_usd_kwh",
                f"Tariff at the verdict ({o.get('kind') or 'none'})",
                _cell(o.get("tariff_usd_kwh")),
                "USD/kWh",
                "",
                "",
                "",
                "",
                note,
            ]
        )
        for c in lv.get("checks") or []:
            # MicroGridsPy's power check in words, and its shortfall
            put(
                [
                    lens,
                    "power_check",
                    "Power check on the sizing",
                    c.get("text"),
                    "",
                    lv.get("engine"),
                    "",
                    "",
                    "",
                    note,
                ]
            )
            put(
                [
                    lens,
                    "power_check_shortfall_kw",
                    "Shortfall against the power floor",
                    _cell(c.get("shortfall_kw")),
                    "kW",
                    lv.get("engine"),
                    "",
                    "",
                    "",
                    note,
                ]
            )
        for f in lv.get("figures") or []:
            put(
                [
                    lens,
                    f.get("key"),
                    f.get("quantity"),
                    _cell(f.get("value")),
                    f.get("unit"),
                    f.get("engine"),
                    _cell(f.get("preview")),
                    _cell(f.get("mgpy")),
                    _cell(f.get("change")),
                    note,
                ]
            )
    return buf.getvalue()
