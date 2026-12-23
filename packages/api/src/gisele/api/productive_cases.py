"""Each activity's business case as the run stored it, at the tariff the user is billed, and each
activity's bill.

Block 4 stores the cases in parts that don't move with the tariff (`productive_wiring`,
`business_cases.json`); this module prices them, deterministically, with the arithmetic they
were built with (`gisele.core.block4.v2.business.priced`). Nothing here runs a block.

The tariff is the one the document's block 9 bills a productive kWh at: the verdict's tariff
times `block9.productive_tariff_ratio` once MicroGridsPy's re-cost of the verdict is in, the
offer's before (the preview's block 9 bills at the offer). The bills by activity are block 4's
kWh by activity for a year, less what block 9 leaves out (the connection cost cap's kept
share and the unserved energy), at that tariff: they add up to the productive kWh block 9
bills that year, at its productive tariff.

Three things are added to the bills, all read here, none stored: the amount collected (block 9's
payment rate applied once to the gross bill), a labelled row for productive energy block 4's load
carries that no activity row does, and the bill's basis (a flat energy rate, which is all block 9
charges a productive kWh; a fixed charge is per account, `account_bills`). Each case also says what
it can show (`capability`): a margin only for a venture with its sales and capital, the inputs that
are placeholders, and what is missing.

It reads "not computable" where the rate or the life is missing.
"""

from __future__ import annotations

import io
import json
from collections.abc import Mapping, Sequence
from typing import Any

from gisele.api.productive_wiring import CASES_FILE

__all__ = [
    "CASES_FILE",
    "UNALLOCATED_NAME",
    "account_bills",
    "billed_tariff",
    "bills",
    "capability",
    "cases_at",
    "discounted",
    "document",
    "lens_rate",
    "reference_lines",
    "stored",
]


UNALLOCATED_NAME = "Not allocated to an activity"
# the least kWh a year the unallocated row shows: a display threshold that hides float
# rounding between block 4's hourly load and its kWh by activity (relative error about 1e-6
# on the synthetic site), D, a placeholder with no source
UNALLOCATED_MIN_KWH = 0.5
# input qualities that make a case depend on a placeholder (the catalogue's ASSUMPTION, the
# engine's own defaults, a D tag)
PLACEHOLDER_QUALITIES = frozenset({"ASSUMPTION", "D", "default"})
BASIS_NOTE = (
    "A flat energy rate, as block 9 bills a productive kWh: no fixed charge, no time of use "
    "and no tax rows. A fixed charge would be billed per account, not on an activity's total."
)


def _num(o: Any, *path: str) -> float | None:
    for k in path:
        if not isinstance(o, Mapping):
            return None
        o = o.get(k)
    if isinstance(o, Mapping):  # a value with its tag
        o = o.get("value")
    if isinstance(o, bool) or not isinstance(o, int | float):
        return None
    return float(o)


def stored(raw: bytes | None) -> dict[str, Any] | None:
    """The cases file a run stored, or None for a run without one (v2 off, "found_only" or
    "none", or a run computed before 6.1)."""
    if not raw:
        return None
    out: dict[str, Any] = json.loads(raw)
    return out


def billed_tariff(b9: Mapping[str, Any] | None) -> float | None:
    """The tariff the document's block 9 bills a productive kWh at."""
    return _num(b9, "offer", "tariff_productive_usd_kwh")


def reference_lines(tariff: float) -> dict[str, float]:
    """The preview's reference lines beside a case (AMDA's commercial average, a day tariff
    at a quarter of the billed one, diesel parity for a mill), at the billed tariff."""
    from gisele.api.productive_v2 import tariff_lines

    return tariff_lines({"planner": tariff}, tariff, 1.0)[2]


def capability(case: Mapping[str, Any]) -> dict[str, Any]:
    """What a stored case can show. Only a venture with its revenue and its
    capital has a margin and a payback; a service, the dryer, an anchor and a public case have
    no sales ledger, so they get a use and a bill, never a profit. A missing part is named,
    never read as zero. `placeholders` are the inputs whose quality says they are D."""
    parts = case.get("parts")
    placeholders = sorted(
        {
            str(i.get("name"))
            for i in case.get("inputs") or []
            if isinstance(i, Mapping) and str(i.get("quality")) in PLACEHOLDER_QUALITIES
        }
    )
    if not isinstance(parts, Mapping):
        status, missing = "not computable", ["parts"]
    elif parts.get("kind") != "venture":
        status, missing = "no sales ledger", []
    else:
        missing = [k for k in ("revenue_usd", "capex_usd") if parts.get(k) is None]
        status = "not computable" if missing else "full"
    return {
        "status": status,
        "margin": status == "full",
        "missing": missing,
        "placeholders": placeholders,
    }


def lens_rate(b9: Mapping[str, Any] | None) -> tuple[float | None, str | None]:
    """The run's real rate on the document's lens, as block 9 stored it, and the lens; None where
    block 9 did not land."""
    rate = _num(b9, "metrics", "headline", "lens_rate")
    coc = (b9 or {}).get("cost_of_capital") or {}
    lens = coc.get("lens") if isinstance(coc, Mapping) else None
    return rate, (str(lens) if lens else None)


def discounted(
    case: Mapping[str, Any], tariff: float, rate: float | None, lens: str | None
) -> dict[str, Any] | None:
    """A venture's discounted payback at `tariff`, or None for a case that has no margin to pay back
    with (a service, the dryer, an anchor, a public case). The annual cash is the case's partial
    operating margin from its unrounded parts; no replacement is documented in the catalogue, so
    none is counted."""
    from gisele.core.block4.payback import RATE_LABEL, discounted_payback

    parts = case.get("parts")
    if not isinstance(parts, Mapping) or parts.get("kind") != "venture":
        return None
    rev = parts.get("revenue_usd")
    margin = (
        None
        if rev is None
        else float(rev)
        - float(parts.get("kwh_year") or 0.0) * tariff
        - float(parts.get("labour_usd") or 0.0)
        - float(parts.get("maintenance_usd") or 0.0)
    )
    life = _num(case, "lifetime_years")
    out = discounted_payback(parts.get("capex_usd"), margin, rate, life)
    out["label"] = RATE_LABEL.format(lens=lens or "lens") + (
        "; a partial payback of the machine's capital from its operating margin, with no "
        "working capital, taxes or finance"
    )
    out["lens"] = lens
    return out


def cases_at(
    payload: Mapping[str, Any],
    tariff: float,
    rate: float | None = None,
    lens: str | None = None,
) -> list[dict[str, Any]]:
    """Every stored case priced at `tariff`, the payback at the reference lines beside it, each with
    how it is in the run, what it can show and, for a venture, its discounted payback at the run's
    lens `rate`. A case that can show no margin shows none, whatever its stored figures say."""
    from gisele.core.block4.v2.business import priced

    lines = reference_lines(tariff)
    out = []
    for c in payload.get("cases") or []:
        p = priced(c, tariff, lines).model_dump(mode="json")
        p["in_run"] = c.get("in_run") or {"found": 0, "candidate": 0}
        if c.get("comparability"):
            p["comparability"] = c["comparability"]
        cap = capability(c)
        if not cap["margin"]:  # parts absent too: a legacy case's old figures never show
            p.update(margin_usd=None, payback_months=None, payback_at_tariffs={})
            p.update(beyond_life=None, breakeven_tariff_usd_kwh=None)
            p.update(tariff_for_12_months_usd_kwh=None)
        if c.get("finance"):  # finance on: the pre-finance case's figures are withheld
            p["finance"] = c["finance"]
            p.update(electricity_usd=None, opex_usd=None, margin_usd=None, payback_months=None)
            p.update(payback_at_tariffs={}, bill_usd_month=None, beyond_life=None)
            p.update(breakeven_tariff_usd_kwh=None, tariff_for_12_months_usd_kwh=None)
            p.update(breakeven_per_day=None, for_12_months_per_day=None, switches=None)
        p["capability"] = cap
        # a pre-finance case has no discounted payback either
        p["discounted_payback"] = None if c.get("finance") else discounted(c, tariff, rate, lens)
        out.append(p)
    return out


def account_bills(kwh: Sequence[float], energy_usd_kwh: float, fixed_usd: float) -> float:
    """The bills of a group of accounts for one period: each account's energy
    at the rate plus its own fixed charge, summed. Billing the group's total as one account
    would drop all fixed charges but one."""
    return sum(k * energy_usd_kwh + fixed_usd for k in kwh)


def bills(
    payload: Mapping[str, Any],
    year: int,
    tariff: float,
    kept: float = 1.0,
    served: float = 1.0,
    collection: float | None = None,
    load_kwh: float | None = None,
) -> dict[str, Any]:
    """Each activity's kWh and bill in `year` at `tariff`: block 4's kWh by activity times the
    connection cost cap's kept share of productive load and the share of energy served, as
    block 9 counts them. None of the rows when the run stored no kWh for that year.

    `collection` is block 9's payment rate for a productive bill, applied once: the gross bill
    and the collected amount are separate figures. `load_kwh` is block 4's productive kWh that
    year before the cap and the unserved share; what it holds beyond the activity rows is a
    labelled unallocated row, so the rows add up to all the productive energy block 9 bills,
    and rows holding more than it are flagged as a mismatch."""
    by_year: Mapping[str, Any] = payload.get("kwh_by_activity") or {}
    years = sorted(int(y) for y in by_year)
    if not years:
        return {
            "year": None,
            "rows": [],
            "kwh": 0.0,
            "usd_year": 0.0,
            "gross_usd_year": 0.0,
            "collection": collection,
            "collected_usd_year": None if collection is None else 0.0,
            "billed_kwh": None,
            "unallocated_kwh": None,
            "residual_kwh": None,
            "reconciliation": "not checked",
            "mismatch": False,
            "basis": "flat",
            "basis_note": BASIS_NOTE,
        }
    y = min(max(year, years[0]), years[-1])
    factor = kept * served

    def row(r: Mapping[str, Any], kwh: float) -> dict[str, Any]:
        gross = kwh * tariff
        return {
            "name": r.get("name"),
            "key": r.get("key"),
            "kind": r.get("kind"),
            "units": r.get("units"),
            "kwh": kwh,
            "usd_month": gross / 12.0,
            "usd_year": gross,
            "collected_usd_year": None if collection is None else gross * collection,
        }

    rows = [row(r, float(r.get("kwh") or 0.0) * factor) for r in by_year.get(str(y)) or []]
    rows.sort(key=lambda r: -r["kwh"])
    raw = sum(float(r.get("kwh") or 0.0) for r in by_year.get(str(y)) or [])
    unallocated = None if load_kwh is None else (load_kwh - raw) * factor
    if unallocated is not None and unallocated > UNALLOCATED_MIN_KWH:
        rows.append(
            row(
                {"name": UNALLOCATED_NAME, "key": "unallocated", "kind": "unallocated"},
                unallocated,
            )
        )
    # with block 4's load, the totals are the productive energy block 9 bills, all of it: a residual
    # below the display threshold gets no row but stays in the totals, with the reconciliation's
    # status saying so
    billed = None if load_kwh is None else load_kwh * factor
    kwh = sum(r["kwh"] for r in rows) if billed is None else billed
    gross = kwh * tariff
    if unallocated is None:
        status = "not checked"
    elif unallocated < -UNALLOCATED_MIN_KWH:
        status = "mismatch"
    elif unallocated > UNALLOCATED_MIN_KWH:
        status = "unallocated row"
    else:
        status = "reconciled within the display threshold"
    return {
        "year": y,
        "tariff_usd_kwh": tariff,
        "factor": factor,
        "rows": rows,
        "kwh": kwh,
        "usd_year": gross,
        "gross_usd_year": gross,
        "collection": collection,
        "collected_usd_year": None if collection is None else gross * collection,
        "billed_kwh": billed,
        "unallocated_kwh": unallocated,
        "residual_kwh": None if billed is None else billed - sum(r["kwh"] for r in rows),
        "reconciliation": status,
        "mismatch": status == "mismatch",
        "basis": "flat",
        "basis_note": BASIS_NOTE,
    }


def load_kwh(load: bytes | None, year: int) -> float | None:
    """Block 4's productive kWh in `year`, from its hourly load table, or None without one."""
    if not load:
        return None
    import pyarrow.parquet as pq

    t = pq.read_table(io.BytesIO(load), columns=["year", "productive_kw"])
    years = t.column("year").to_numpy()
    kw = t.column("productive_kw").to_numpy()
    if not (years == year).any():
        return None
    return float(kw[years == year].sum())


def document(
    payload: Mapping[str, Any],
    b9: Mapping[str, Any] | None,
    b6: Mapping[str, Any] | None,
    cap: Mapping[str, Any] | None,
    load: bytes | None = None,
) -> dict[str, Any]:
    """What a page or the report shows of the stored cases, from the document's block 9 and
    block 6 (one engine, one lens) and the connection cost cap: the billed tariff, the
    reference lines, every case at it and each activity's bill for block 6's design year.
    `load` is block 4's hourly load table, for the unallocated row; productive bills are
    collected at block 9's household payment rate, the one `block9.model` gives them."""
    t = billed_tariff(b9)
    if t is None:  # a run whose block 9 did not land: the tariff the run priced them at
        t = float(payload.get("tariff_usd_kwh") or 0.0)
    kept = (
        _num(cap, "kept_share", "productive_load")
        if (cap or {}).get("status") == "computed"
        else None
    )
    served = 1.0 - (_num(b6, "shares", "unserved") or 0.0)
    year = int(_num(b6, "design_year") or 5)
    lens_rate_, lens = lens_rate(b9)  # the run's discount rate on the lens
    pay_rate = _num(b9, "offer", "payment_rate_households")  # block 9's collection rate
    b = bills(payload, year, t, 1.0 if kept is None else kept, served, pay_rate)
    if b["year"] is not None and load:
        b = bills(
            payload,
            year,
            t,
            1.0 if kept is None else kept,
            served,
            pay_rate,
            load_kwh(load, b["year"]),
        )
    return {
        "stored": True,
        "tariff_usd_kwh": t,
        "productive_tariff_ratio": float(payload.get("productive_tariff_ratio") or 1.0),
        "reference_tariffs": reference_lines(t),
        "business_cases": cases_at(payload, t, lens_rate_, lens),
        "lens_rate": lens_rate_,
        "bills": b,
        "payment_rate": pay_rate,
    }
