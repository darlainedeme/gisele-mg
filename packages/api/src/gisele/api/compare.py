"""Compare two runs side by side.

Two stored runs, of the same site or of different sites: every headline from every block in
two columns with the difference and the block it comes from, for both lenses. The
assumption differences come first (the run settings and the Assumptions drawer's edits that
differ), then whether the two read the same data snapshot (the datasets and versions each
run's ledger recorded): a comparison asks for the same snapshot, so the page says when they
differ rather than hiding the comparison. Reads only what the runs stored; nothing
recomputes.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from gisele.core.block6.hydro_supply import PROVISIONAL

LENSES = ("planner", "investor")

ROWS: tuple[tuple[str, str, str, str, tuple[str, ...], bool], ...] = (
    ("Site", "Buildings", "count", "block2", ("summary", "buildings"), False),
    ("Site", "Households", "count", "block2", ("summary", "households"), False),
    ("Site", "Persons", "people", "block2", ("summary", "persons"), False),
    (
        "Demand",
        "Connected households, P50",
        "count",
        "block3",
        ("bundles", "central", "connected_households"),
        False,
    ),
    (
        "Demand",
        "Connection share, P50",
        "share",
        "block3",
        ("bundles", "central", "connection_share"),
        False,
    ),
    (
        "Demand",
        "kWh per connection a month",
        "kWh",
        "block3",
        ("bundles", "central", "kwh_per_connection_month"),
        False,
    ),
    ("Productive use", "Productive kWh a year", "kWh/yr", "block4", ("kwh_year",), False),
    ("Productive use", "Productive peak", "kW", "block4", ("peak_kw",), False),
    ("Productive use", "Productive loads", "count", "block4", ("loads", "#"), False),
    ("Supply", "Load served a year", "kWh/yr", "block6", ("energy_kwh", "served"), True),
    ("Supply", "PV", "kWp", "block6", ("sizes", "pv_kwp"), True),
    ("Supply", "Battery, usable", "kWh", "block6", ("sizes", "battery_kwh_usable"), True),
    ("Supply", "Genset", "kW", "block6", ("sizes", "genset_kw"), True),
    # The sources the capex prices, so the sizes and the capital cost agree; rows only where either
    # run sized them, provisional
    ("Supply", "Wind (provisional)", "kW", "block6", ("sizes", "wind_kw"), True),
    ("Supply", "Gasifier genset (provisional)", "kW", "block6", ("sizes", "gasifier_kw"), True),
    ("Supply", "Biogas genset (provisional)", "kW", "block6", ("sizes", "biogas_kw"), True),
    ("Supply", "Hydro (provisional)", "kW", "block6", ("sizes", "hydro_kw"), True),
    ("Supply", "Generation cost (LCOE)", "USD/kWh", "block6", ("lcoe_usd_kwh",), True),
    ("Network", "Cable, total", "m", "block7", ("lengths", "cable_total_m"), True),
    (
        "Network",
        "LV cable per service drop",
        "m",
        "block7",
        ("lengths", "per_service_drop_m"),
        True,
    ),
    ("Costs", "Capex, total", "USD", "block8", ("headlines", "capex_total"), True),
    ("Costs", "Cost per connection", "USD", "block8", ("headlines", "cost_per_connection"), True),
    ("Costs", "Network share of capex", "share", "block8", ("shares", "network"), True),
    (
        "Costs",
        "Levelised cost of service",
        "USD/kWh",
        "block8",
        ("headlines", "levelised_cost_of_service"),
        True,
    ),
    (
        "Business",
        "Cost-reflective tariff",
        "USD/kWh",
        "block9",
        ("tariffs", "cost_reflective"),
        True,
    ),
    ("Business", "Affordable tariff", "USD/kWh", "block9", ("tariffs", "affordable"), True),
    (
        "Business",
        "Capital gap per connection",
        "USD",
        "block9",
        ("portfolio_row", "capital_gap_per_connection_usd"),
        True,
    ),
    (
        "Verdict",
        "Headline tariff",
        "USD/kWh",
        "affordability",
        ("least_subsidy", "tariff_usd_kwh"),
        True,
    ),
    # the headline per connection: the grant, the tariff shortfall beside it, never called a grant,
    # a subsidy or a funding need; a run stored before the grant has none
    (
        "Verdict",
        "Grant per connection (PV)",
        "USD",
        "affordability",
        ("least_subsidy", "grant_per_connection_usd"),
        True,
    ),
    (
        "Verdict",
        "The present value of the tariff shortfall on billed sales, per connection",
        "USD",
        "affordability",
        ("least_subsidy", "subsidy_pv_per_connection_usd"),
        True,
    ),
    (
        "Verdict",
        "Share connecting, P50",
        "share",
        "affordability",
        ("least_subsidy", "connection_share_p50"),
        True,
    ),
)


# Rows written only where either run has the value, so a pair with none of these sources compares as
# before
OPTIONAL: frozenset[tuple[str, ...]] = frozenset(
    {("sizes", "wind_kw"), ("sizes", "gasifier_kw"), ("sizes", "biogas_kw"), ("sizes", "hydro_kw")}
)


# a key renamed since some runs were stored: the old path answers for those runs (block 7's LV cable
# per service drop was `per_connection_m` until block7/25)
RENAMED: dict[tuple[str, ...], tuple[str, ...]] = {
    ("lengths", "per_service_drop_m"): ("lengths", "per_connection_m"),
}


def _num(x: Any) -> Any:
    """A Value's value (its band's P50 when it has one), a number, or a label."""
    if isinstance(x, Mapping):
        band = x.get("band")
        if isinstance(band, Mapping) and band.get("p50") is not None:
            return band["p50"]
        for k in ("value", "p50", "usd_kwh", "tariff_usd_kwh"):
            if k in x:
                return _num(x[k])
        return None
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, (int, float, str)):
        return x
    return None


def pick(out: Mapping[str, Any] | None, path: tuple[str, ...]) -> Any:
    """The value at `path` in a block's output ("#" counts a list)."""
    o: Any = out or {}
    for k in path:
        if k == "#":
            return len(o) if isinstance(o, list) else None
        o = o.get(k) if isinstance(o, Mapping) else None
        if o is None:
            return None
    return _num(o)


def _built(*values: Any) -> bool:
    """Whether any of a row's values is a size above zero."""
    return any(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in values)


def pick_stored(out: Mapping[str, Any] | None, path: tuple[str, ...]) -> Any:
    """`pick`, with the path a renamed key had when a run stored it under the old name."""
    v = pick(out, path)
    old = RENAMED.get(path)
    return pick(out, old) if v is None and old is not None else v


def _flat(d: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(d, Mapping):
        out: dict[str, Any] = {}
        for k, v in d.items():
            out.update(_flat(v, f"{prefix}{k}." if prefix or k else ""))
        return out
    return {prefix.rstrip("."): d}


def assumption_differences(pa: Mapping[str, Any], pb: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The run settings and Assumptions edits that differ, key by key (the Assumptions
    drawer's edits flattened under `assumptions.`)."""
    fa, fb = _flat(pa), _flat(pb)
    rows = []

    def same(x: Any, y: Any) -> bool:
        return json.dumps(x, sort_keys=True, default=str) == json.dumps(
            y, sort_keys=True, default=str
        )

    for k in sorted(set(fa) | set(fb)):
        va, vb = fa.get(k), fb.get(k)
        if not same(va, vb):
            rows.append({"key": k, "a": va, "b": vb})
    return rows


def snapshot_differences(
    da: list[dict[str, Any]], db: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Datasets read at different versions, or read by one run only."""
    va: dict[str, set[str]] = {}
    vb: dict[str, set[str]] = {}
    for r in da:
        va.setdefault(str(r["dataset_id"]), set()).add(str(r["version"]))
    for r in db:
        vb.setdefault(str(r["dataset_id"]), set()).add(str(r["version"]))
    rows = []
    for ds in sorted(set(va) | set(vb)):
        a, b = sorted(va.get(ds, set())), sorted(vb.get(ds, set()))
        if a != b:
            rows.append({"dataset_id": ds, "a": a, "b": b})
    return rows


def solar_of(b5: Mapping[str, Any] | None) -> dict[str, Any]:
    """The solar year a run sized on, from its block 5: the record block 5 keeps, or for an older
    run its source and the version its yield names."""
    res = (b5 or {}).get("resource") or {}
    rec = res.get("solar_source")
    if rec:
        return {k: rec.get(k) for k in ("source", "label", "version", "dataset", "tag")}
    src = res.get("source")
    if not src:
        return {"source": None, "label": None, "version": None, "dataset": None, "tag": None}
    named = ((res.get("annual_kwh_per_kwp") or {}).get("sources") or [None])[0]
    version = str(named).split("@", 1)[1] if named and "@" in str(named) else None
    dataset = res.get("database") or None
    pvgis = src == "pvgis"
    return {
        "source": src,
        "label": (
            f"PVGIS {str(version).split('-')[0]}, {dataset}" if pvgis else f"NASA POWER, {dataset}"
        )
        if version
        else str(src),
        "version": version,
        "dataset": dataset,
        "tag": "measured" if pvgis else "proxy",
    }


def _diff(a: Any, b: Any) -> dict[str, Any]:
    if isinstance(a, bool) or isinstance(b, bool):
        return {"diff": None, "rel": None}
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        d = float(b) - float(a)
        rel = d / abs(float(a)) if float(a) != 0 else None
        return {"diff": round(d, 6), "rel": None if rel is None else round(rel, 4)}
    return {"diff": None, "rel": None}


def compare(
    run_a: Mapping[str, Any],
    run_b: Mapping[str, Any],
    read: Callable[[str, str], Mapping[str, Any] | None],
    datasets: Callable[[str], list[dict[str, Any]]],
) -> dict[str, Any]:
    """`run_a` and `run_b` are registry rows; `read(run_id, step)` a stored block output
    (None when the run has none); `datasets(run_id)` its ledger."""
    ida, idb = str(run_a["run_id"]), str(run_b["run_id"])
    cache: dict[tuple[str, str], Mapping[str, Any] | None] = {}

    def out(rid: str, step: str) -> Mapping[str, Any] | None:
        if (rid, step) not in cache:
            cache[(rid, step)] = read(rid, step)
        return cache[(rid, step)]

    rows: list[dict[str, Any]] = []
    for group, label, unit, block, path, by_lens in ROWS:
        for lens in LENSES if by_lens else (None,):
            step = f"{block}@{lens}" if lens else block
            a = pick_stored(out(ida, step), path)
            b = pick_stored(out(idb, step), path)
            if a is None and b is None and lens:
                # a run from before the lenses were branches stores the step unsuffixed
                a, b = pick_stored(out(ida, block), path), pick_stored(out(idb, block), path)
            if a is None and b is None and path in OPTIONAL:
                continue
            rows.append(
                {
                    "group": group,
                    "label": label,
                    "unit": unit,
                    "block": block,
                    "lens": lens,
                    "a": a,
                    "b": b,
                    **_diff(a, b),
                    # on every view with a hydro cost: the hydro row says its cost is provisional
                    # where either run built some
                    **(
                        {"note": PROVISIONAL}
                        if path == ("sizes", "hydro_kw") and _built(a, b)
                        else {}
                    ),
                }
            )
    flags = []
    for rid in (ida, idb):
        b1 = out(rid, "block1") or {}
        flags.append(
            sorted(
                str(f.get("key"))
                for f in b1.get("flags", [])
                if f.get("state") in ("yes", "likely")
            )
        )
    sun_a, sun_b = solar_of(out(ida, "block5")), solar_of(out(idb, "block5"))
    solar: dict[str, Any] = {
        "a": sun_a,
        "b": sun_b,
        "same": all(sun_a.get(k) == sun_b.get(k) for k in ("source", "version", "dataset")),
    }
    params_a = run_a.get("params") or {}
    params_b = run_b.get("params") or {}
    snap = snapshot_differences(datasets(ida), datasets(idb))

    def meta(r: Mapping[str, Any]) -> dict[str, Any]:
        keys = ("run_id", "site_id", "name", "iso3", "status", "created_at", "code_version")
        # the run's commit beside its code version
        return {**{k: r.get(k) for k in keys}, "code_sha": r.get("git_sha")}

    return {
        "a": meta(run_a),
        "b": meta(run_b),
        "same_site": run_a.get("site_id") == run_b.get("site_id"),
        "same_code": run_a.get("code_version") == run_b.get("code_version"),
        "assumption_differences": assumption_differences(params_a, params_b),
        "same_snapshot": not snap,
        "snapshot_differences": snap,
        # the solar year each run sized on, and whether they differ: a pair on different years is
        # flagged whatever else they share
        "solar": solar,
        "flags": {"a": flags[0], "b": flags[1]},
        "rows": rows,
    }
