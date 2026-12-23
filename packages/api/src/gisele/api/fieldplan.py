"""Block 11 on the API side: the field plan from a run's stored outputs, its forms as XLSForm
workbooks, and the return path's parameters for the re-run.

Like the report, the plan is assembled on request from what the run stored, never a step
of the run: it depends on the user's days, team and dropped items, and costs well under a
second. `gisele.core.block11` does the ordering; this module only reads.
"""

from __future__ import annotations

import io
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from gisele.core.block11 import forms as fm
from gisele.core.block11 import plan as fp
from gisele.core.block11 import returns as rt

Reader = Callable[[str], dict[str, Any] | None]


def _num(o: Any, *path: str) -> float | None:
    cur = o
    for k in path:
        if not isinstance(cur, Mapping):
            return None
        cur = cur.get(k)
    if isinstance(cur, Mapping):
        cur = cur.get("value")
    try:
        return None if cur is None else float(cur)
    except (TypeError, ValueError):
        return None


def _lines(layer: Mapping[str, Any] | None) -> list[list[tuple[float, float]]]:
    out: list[list[tuple[float, float]]] = []
    for f in (layer or {}).get("features") or []:
        g = f.get("geometry") or {}
        if g.get("type") == "LineString":
            out.append([(float(x), float(y)) for x, y, *_ in g["coordinates"]])
        elif g.get("type") == "MultiLineString":
            out += [[(float(x), float(y)) for x, y, *_ in part] for part in g["coordinates"]]
    return out


def buildings_table(parquet: bytes | None) -> list[dict[str, Any]]:
    if not parquet:
        return []
    import pyarrow.parquet as pq

    cols = ["id", "class", "subtype", "lon", "lat", "section", "households", "served", "class_rule"]
    t = pq.read_table(io.BytesIO(parquet))
    cols = [c for c in cols if c in t.column_names]
    rows: list[dict[str, Any]] = t.select(cols).to_pylist()
    return rows


def sample_pool(buildings: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The buildings the plan samples and lays its cells over: the twin's homes, shops and public
    buildings that have a position. The return path uses the same pool, so a cell's homes are the
    plan's."""
    return [
        b
        for b in buildings
        if b.get("class") in ("residential", "commercial", "public") and b.get("lon") is not None
    ]


def run_cells(
    run: Mapping[str, Any], buildings: Sequence[Mapping[str, Any]]
) -> dict[str, list[str]]:
    """The run's cells of homes as the plan draws them: cell id -> its homes, the sampled ones
    first, in the order a cell's household answers are applied."""
    params = run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    edits = dict(params.get("assumptions") or {})
    return fp.field_cells(sample_pool(buildings), edits).homes_by_cell()


def _phase_check(b7: Mapping[str, Any]) -> dict[str, Any] | None:
    """Where block 7 ran the unbalance check, the planned phase
    allocation goes into the plan as a construction requirement, with the expected end-of-feeder
    voltage under round-robin and careless allocation."""
    u = (b7.get("electrical") or {}).get("unbalance") or {}
    rows = u.get("by_feeder_horizon") or []
    if not rows:
        return None

    def low(key: str) -> str:
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        return f"{min(vals):.3f} pu" if vals else "not computed"

    return {
        "id": "phase-allocation",
        "item": "Planned phase allocation of single-phase meters (construction requirement)",
        "why": "the network is sized as balanced; at the design horizon the feeder ends reach "
        f"{low('round_robin_lowest_phase_pu')} with planned round-robin allocation and "
        f"{low('careless_median_pu')} (median) to {low('careless_worst_pu')} (worst) with "
        "careless allocation, against "
        f"{low('balanced_v_min_pu')} balanced; placeholder zero-sequence data",
        "field_check": "Agree with the installer that single-phase meters are connected A, B, C in "
        "turn along each feeder from the power house, and that each meter's phase is recorded at "
        "connection.",
        "sets": "block7.unbalance_check: construction requirement in the bill of quantities",
    }


def _motor_checks(b7: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each machine whose start is flagged, with what starts it or why nothing does, and the rule it
    is picked by."""
    ms = (b7.get("electrical") or {}).get("motor_starting") or {}
    out = []
    for i, r in enumerate(ms.get("rows") or []):
        fix = r.get("machine_fix")
        if not fix:
            continue
        ask = (
            "Read the motor's nameplate and ask how often it starts. Agree the change with its "
            "owner before it is connected"
        )
        if (r.get("fix") or {}).get("option") == "c":
            ask += ", and confirm that its pole carries all three phases"
        elif not fix["in_costs"]:
            ask += ": a smaller machine, or none"
        out.append(
            {
                "id": f"motor-start-{i}",
                "item": fix["title"],
                "why": fix["text"],
                "field_check": ask + ".",
                "sets": "block 7's motor-start check: "
                + str((ms.get("costed") or {}).get("rule") or "")
                + "; the prices are list prices of the equipment",
            }
        )
    return out


def inputs(
    run: Mapping[str, Any],
    read: Reader,
    buildings: Sequence[Mapping[str, Any]],
    layer: Callable[[str, str], dict[str, Any] | None],
    lens: str,
    days: int | None = None,
    team: int | None = None,
    meeting: bool = True,
    dropped: Sequence[str] = (),
    budget_cap: float | None = None,
    per_diem: float | None = None,
    risks: Sequence[Mapping[str, Any]] | None = None,
    context_checks: Sequence[Mapping[str, Any]] = (),
) -> fp.FieldPlanInputs:
    """The plan's inputs from the run's stored outputs under a lens."""

    def br(step: str) -> dict[str, Any] | None:
        return read(f"{step}@{lens}") or read(step)

    b2 = read("block2") or {}
    b3 = read("block3") or {}
    b4 = read("block4") or {}
    b5 = read("block5") or {}
    b7 = br("block7") or {}
    phase = _phase_check(b7)
    if phase:  # The planned phase allocation, a construction requirement
        context_checks = [*context_checks, phase]
    motors = _motor_checks(b7)
    if motors:
        context_checks = [*context_checks, *motors]
    b8 = br("block8") or {}
    b9 = br("block9") or {}
    params = run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)

    by_sec: dict[int, int] = {}
    loc = {str(b["id"]): b for b in buildings}
    for b in buildings:
        if b.get("class") == "residential" and not b.get("served"):
            s = int(b.get("section") or 0)
            by_sec[s] = by_sec.get(s, 0) + int(b.get("households") or 0)
    if not by_sec:
        hh = _num(b2, "summary", "households")
        if hh:
            by_sec[0] = int(hh)

    central: dict[str, Any] = ((b3.get("bundles") or {}).get("central")) or next(
        iter((b3.get("bundles") or {}).values()), {}
    )
    share = (central.get("connection_share") or {}).get("band") or None
    conn = _num(central, "connected_households") or 0.0
    loads = list(b4.get("loads") or [])
    connections = conn + len(loads)
    res_kwh = conn * (_num(central, "kwh_per_connection_month") or 0.0) * 12
    biz_kwh = _num(b4, "kwh_year") or 0.0
    prod_share = biz_kwh / (biz_kwh + res_kwh) if biz_kwh + res_kwh > 0 else 0.0

    capex_total = sum(float(_num(ln, "amount_usd") or 0) for ln in b8.get("capex_lines") or [])
    network = sum(
        float(_num(ln, "amount_usd") or 0)
        for ln in b8.get("capex_lines") or []
        if ln.get("group") in ("network", "connections")
    )
    cost_lines: list[dict[str, Any]] = []
    for ln in b8.get("capex_lines") or []:
        uc = ln.get("unit_cost") or {}
        cost_lines.append(
            {
                "line": ln.get("line"),
                "group": ln.get("group"),
                "item": ln.get("item"),
                "unit": ln.get("unit"),
                "unit_cost": uc.get("value"),
                "unit_cost_unit": uc.get("unit"),
                "tag": uc.get("tag"),
                "amount_usd": _num(ln, "amount_usd"),
                "capex": True,
                "note": uc.get("note"),
            }
        )
    for ln in b8.get("opex_lines") or []:
        uc = ln.get("unit_cost") or {}
        by_year = ln.get("by_year") or []
        cost_lines.append(
            {
                "line": ln.get("line"),
                "item": ln.get("item"),
                "unit": uc.get("unit"),
                "unit_cost": uc.get("value"),
                "unit_cost_unit": uc.get("unit"),
                "tag": uc.get("tag"),
                "amount_usd": float(by_year[0]) if by_year else None,
                "capex": False,
                "note": "year 1 operating cost; " + str(uc.get("note") or ""),
            }
        )

    plots: list[dict[str, Any]] = []
    chosen = b5.get("chosen") or {}
    if chosen.get("lon") is not None:
        plots.append(
            {"lon": chosen["lon"], "lat": chosen["lat"], "land": chosen.get("land_status")}
        )
    for c in (b5.get("candidates") or [])[:3]:
        if c.get("lon") is None or (c.get("lon"), c.get("lat")) == (
            chosen.get("lon"),
            chosen.get("lat"),
        ):
            continue
        plots.append({"lon": c["lon"], "lat": c["lat"], "land": c.get("land_status")})

    unreachable = []
    for u in b7.get("unreachable") or []:
        hit = loc.get(str(u.get("building_id")))
        if hit is not None:
            unreachable.append({"id": hit["id"], "lon": hit["lon"], "lat": hit["lat"]})

    businesses = [
        {
            "id": str(ld.get("building_id") or ld.get("id")),
            "type": ld.get("type_name") or ld.get("type_id"),
            "type_id": ld.get("type_id"),
            "lon": ld.get("lon"),
            "lat": ld.get("lat"),
            "status": ld.get("status"),
        }
        for ld in loads
    ]
    cands = b4.get("candidates")
    cand_list: list[dict[str, Any]] = cands if isinstance(cands, list) else []
    cand_note = None
    if isinstance(cands, Mapping) and cands.get("status") != "computed":
        cand_note = str(cands.get("note") or "not computed")

    pool = sample_pool(buildings)
    edits = dict(params.get("assumptions") or {})
    if days is not None:
        edits["block11.days"] = days
    if team is not None:
        edits["block11.team"] = team
    if per_diem is not None:
        edits["block11.per_diem_usd"] = per_diem

    tornado = list(b9.get("tornado") or [])
    return fp.FieldPlanInputs(
        site_id=str(run.get("site_id")),
        households_by_section=by_sec,
        connections=connections,
        tornado=tornado,
        share_band=share,
        offer=offer_of(b3),
        businesses=businesses,
        candidates=cand_list,
        candidates_note=cand_note,
        plots=plots,
        plot_fit=b5.get("fit"),
        backbone=_lines(layer(f"block7@{lens}", "backbone") or layer("block7", "backbone")),
        unreachable=unreachable,
        existing_lines=_lines(layer("block2", "existing_lines")),
        buildings=pool,
        cost_lines=cost_lines,
        network_capex_share=network / capex_total if capex_total > 0 else 0.0,
        productive_kwh_share=prod_share,
        risks=risks,
        context_checks=(
            [
                *context_checks,
                {
                    "id": "productive-population",
                    "item": "Count productive businesses",
                    "why": "the population share is a proxy, not a survey",
                    "field_check": "Count businesses found and household entrepreneurs separately. "
                    "Check each proposed activity and placement, keep or drop it. "
                    "The same rate is used at every settlement size because no study "
                    "gives a share by size.",
                    "sets": "block4.productive_users_per_100_households",
                },
            ]
            if (b4.get("parameters", {}).get("population_productive", {}).get("value") is True)
            else context_checks
        ),
        country=str(((b9.get("currency") or {}).get("country")) or "") or None,
        meeting=meeting,
        budget_cap_usd=budget_cap,
        dropped=tuple(dropped),
        assumptions=edits,
    )


def swing_bases(
    plan: fp.FieldPlan, inp: fp.FieldPlanInputs, engine: str, lens: str
) -> dict[str, Any]:
    """Describe the financial measure behind each displayed swing, using the rank's inputs."""
    by_parameter = {str(row.get("parameter")): row for row in inp.tornado}
    gap_fields = ("capital_gap_low_usd", "capital_gap_high_usd")
    npv_fields = ("npv_low_usd", "npv_high_usd")

    def basis(parameter: str, item: str | None) -> dict[str, Any]:
        row = by_parameter[parameter]
        lo, hi = gap_fields
        gap = abs(float(row.get(hi) or 0) - float(row.get(lo) or 0))
        lo, hi = npv_fields
        npv = abs(float(row.get(hi) or 0) - float(row.get(lo) or 0))
        per_conn = npv / inp.connections if inp.connections > 0 else 0.0
        gap_wins = gap >= per_conn and all(row.get(f) is not None for f in gap_fields)
        npv_wins = (
            per_conn >= gap
            and inp.connections > 0
            and all(row.get(f) is not None for f in npv_fields)
        )
        measures: list[dict[str, Any]] = []
        if gap_wins:
            measures.append(
                {
                    "outcome": "capital gap",
                    "source": [f"block9.tornado.{f}" for f in gap_fields],
                    "denominator": {
                        "basis": "each sensitivity case's connections in year five "
                        "or its last modeled year if shorter",
                        "value": None,
                        "unit": "connections",
                        "source": "block9.cashflow.gap_split",
                    },
                    "time_basis": "the capital grant as spent across the modeled horizon, "
                    "in undiscounted real USD",
                }
            )
        if npv_wins:
            measures.append(
                {
                    "outcome": "net present value",
                    "source": [f"block9.tornado.{f}" for f in npv_fields],
                    "denominator": {
                        "basis": "the central or first recorded demand bundle's connected "
                        "households plus recorded productive loads",
                        "value": inp.connections,
                        "unit": "connections",
                        "source": ["block3.bundles.*.connected_households", "block4.loads"],
                    },
                    "time_basis": "discounted over the modeled horizon under the selected lens",
                }
            )
        multiplier = None
        if item == "network_walk":
            multiplier = {
                "value": inp.network_capex_share,
                "unit": "share",
                "source": "block8.capex_lines, network and connections share of all CAPEX",
            }
        elif item == "business_survey":
            multiplier = {
                "value": inp.productive_kwh_share,
                "unit": "share",
                "source": "block4.kwh_year and block3 residential annualized demand",
            }
        return {
            "status": "identified" if measures else "endpoints unavailable",
            "unit": "USD/connection",
            "measures": measures,
            "multiplier": multiplier,
        }

    return {
        "engine": engine,
        "lens": lens,
        "items": {
            item.id: basis(item.parameter, item.id)
            for item in plan.items
            if item.swing_usd is not None
            and item.parameter is not None
            and item.parameter in by_parameter
        },
        "desk_only": {row["parameter"]: basis(row["parameter"], None) for row in plan.desk_only},
    }


def return_cells(
    cells: set[str], uploads: Sequence[Mapping[str, Any]], read: Callable[[str], bytes | None]
) -> dict[str, Any]:
    """Count valid, already accepted household answers by the existing cell IDs."""
    counts: Counter[str] = Counter()
    unread = outside = 0
    for upload in uploads:
        if upload.get("kind") != "household_survey":
            continue
        data = read(str(upload["id"]))
        if data is None:
            unread += 1
            continue
        try:
            checked = rt.validate("household_survey", data.decode())
        except UnicodeDecodeError:
            unread += 1
            continue
        if not checked.ok or checked.rows != upload["rows"]:
            unread += 1
            continue
        for row in checked.records:
            cid = str(row["cell_id"])
            if cid in cells:
                counts[cid] += 1
            else:
                outside += 1
    return {
        "cells": [
            {"cell_id": cell, "accepted_count": count} for cell, count in sorted(counts.items())
        ],
        "status": "partial" if unread else "available" if cells else "no_cells",
        "unread_uploads": unread,
        "rows_outside_run_cells": outside,
        "fields": {
            "cell_id": {"source": "block11 household sampling grid", "unit": "100 m cell ID"},
            "accepted_count": {
                "source": "ugc.uploads accepted household_survey rows",
                "unit": "responses",
            },
            "unread_uploads": {
                "source": "ugc.uploads accepted household_survey files",
                "unit": "files",
            },
            "rows_outside_run_cells": {
                "source": "ugc.uploads and this run's cell IDs",
                "unit": "responses",
            },
        },
    }


def offer_of(b3: Mapping[str, Any]) -> dict[str, Any]:
    o = b3.get("offer") or {}
    return {
        "connection_fee_usd": _num(o, "connection_fee_usd"),
        "effective_price_usd": _num(o, "effective_price_usd"),
        "tariff_usd_kwh": _num(o, "tariff_usd_per_kwh") or _num(o, "tariff_usd_kwh"),
        "instalment_months": _num(o, "instalment_months"),
    }


# ------------------------------------------------------------------ forms


FORMS = ("household", "business", "key_informant", "prices")


def form_rows(
    name: str,
    plan: fp.FieldPlan,
    offer: Mapping[str, Any],
    types: Sequence[tuple[str, str]],
    lang: str,
) -> dict[str, list[dict[str, Any]]]:
    if name == "household":
        return fm.household(offer, [s.section for s in plan.samples], lang)
    if name == "business":
        return fm.business(types, offer.get("tariff_usd_kwh"), lang)
    if name == "key_informant":
        return fm.key_informant([i.model_dump() for i in plan.informants], lang)
    if name == "prices":
        lines = [p.model_dump() for p in plan.prices] + [
            {"line_id": k, "item": item, "unit": unit} for k, item, unit in fp.EXTRA_PRICES
        ]
        return fm.price_sheet(lines, lang)
    raise KeyError(name)


def xlsx(sheets: Mapping[str, Sequence[Mapping[str, Any]]]) -> bytes:
    """An XLSForm workbook: one sheet per key, the union of the rows' keys as the header."""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        head: list[str] = []
        for r in rows:
            for k in r:
                if k not in head:
                    head.append(k)
        ws.append(head)
        for r in rows:
            ws.append([r.get(k, "") for k in head])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def check_xlsform(data: bytes) -> list[str]:
    """pyxform's conversion of the workbook to XForm XML: its warnings, or its error as
    the only item, "error: ...". ODK Validate (Java) is not run."""
    from pyxform.xls2xform import convert

    warnings: list[str] = []
    try:
        convert(xlsform=io.BytesIO(data), warnings=warnings, validate=False, file_type=".xlsx")
    except Exception as e:  # pyxform raises its own error types
        return [f"error: {e}"]
    return warnings


# ------------------------------------------------------------------ the return path


def rerun_params(
    params: Mapping[str, Any],
    uploads: Sequence[tuple[str, rt.Validation]],
    quotes: Callable[[str], dict[str, Any]],
    cells: Mapping[str, Sequence[str]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """The run's params with the field values in the override slots. Each upload is (kind, its
    validation with the records); `quotes` turns a price file's text into catalogue edits (block 8's
    own parser); `cells` gives each cell's homes in the order its household answers go to them.
    Returns the params and what was applied."""
    out = json.loads(json.dumps(dict(params)))
    applied: list[str] = []
    for kind, v in uploads:
        if kind == "household_survey":
            ans, left_out = rt.household_answers(v.records, cells)
            out["households_surveyed"] = {**dict(out.get("households_surveyed") or {}), **ans}
            applied.append(
                f"household survey: {len(ans)} homes into block 3"
                + (
                    f" ({left_out} answers left out: their cell had no home left)"
                    if left_out
                    else ""
                )
            )
        elif kind == "business_survey":
            rows = [
                {
                    k: r.get(k)
                    for k in (
                        "name",
                        "type_id",
                        "kw",
                        "kwh_day",
                        "hours_per_day",
                        "building_id",
                        "lon",
                        "lat",
                    )
                }
                for r in v.records
            ]
            out["survey"] = [*list(out.get("survey") or []), *rows]
            applied.append(f"business survey: {len(rows)} businesses into block 4")
        elif kind == "price_quotes":
            edits = quotes(_csv_of(v.records))
            out["assumptions"] = {**dict(out.get("assumptions") or {}), **edits}
            applied.append(f"prices: {len(edits)} quotes into block 8")
        else:
            applied.append(f"{kind}: stored, not read by a block yet")
    return out, applied


def _csv_of(records: Sequence[Mapping[str, Any]]) -> str:
    cols = [c.name for c in rt.SCHEMAS["price_quotes"].columns]
    lines = [",".join(cols)]
    for r in records:
        lines.append(",".join("" if r.get(c) is None else str(r.get(c)) for c in cols))
    return "\n".join(lines) + "\n"
