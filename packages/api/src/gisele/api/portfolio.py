"""Block 13's portfolio table: one row per site of a batch, from what its runs stored. Nothing
recomputes.

A site's row joins three things: the batch's plan (the Atlas settlement and the slot it
filled), the batch's log (when it started, the runs it took, how
long, why it failed) and the run's figures, the verdict's under each lens as the report
reads them (MicroGridsPy's once done) with blocks 2, 3 and 9's headlines beside them.

Every site on one basis: the verdict's subsidy is at the verdict's tariff, a fixed point at USD 0.6
to 1.5/kWh at some sites and the affordable tariff at others, so sites cannot be ranked on it. Each
lens's point at the site's own affordable tariff is in its affordability step (sized on the full
year by block 6's quick sizing), at every site, and the row carries it beside the verdict's figures,
with the fixed point's tariff where the loop found one. The table, its bars, the threshold and the
reference lines all read the subsidy per connection at the affordable tariff.

Clearing: a site clears only against a threshold, its subsidy per connection at or below it (the
RBF rule, read on the subsidy per connection in present value, since an RBF and the DARES
lines are subsidies per connection), at the site's affordable tariff. The threshold is an
assumption, the country table's RBF per connection by default, which Mozambique does not have on
record; then the column reads "no threshold on record" and never marks a site as clearing. The two
DARES lines (Nigeria, USD 350 and 600 per connection) are references, tagged R, for reading the
table only.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from typing import Any

from gisele.api import rwi_credit
from gisele.api import step_versions as sv
from gisele.api.affordability import per_connection
from gisele.core import batch as cb
from gisele.core.block6 import wind_supply as ws
from gisele.core.block9 import spv
from gisele.core.block9.model import ARRIVAL_RULES

LENSES = ("planner", "investor")
VERSION = 7
TABLE_FILE = "portfolio.json"
# a site's last word in the batch's log: nothing more will change its row
FINAL = ("done", "failed")
NO_BUILDINGS = "no buildings in the polygon"
COMPARED = "grant_at_affordable_usd"
SHORTFALL = "subsidy_at_affordable_usd"
# a lens whose run was computed before the grant headline: its row is read on the shortfall
BEFORE = "before_grant"

# a lens's figures at the site's affordable tariff, and the fixed point's tariff where
# the loop found one, from its affordability step; then the rule the affordable tariff
# came from, a word, not a number: "consumption" (the 5% rule on the median household's
# consumption) or "take_up" (the 90% take-up rule, where the site has no consumption read)
AFFORDABLE_COLUMNS = (
    "affordable_tariff_usd_kwh",
    COMPARED,
    SHORTFALL,
    BEFORE,
    "capital_gap_at_affordable_usd",
    "cost_per_connection_at_affordable_usd",
    "connections_at_affordable",
    "fixed_point_tariff_usd_kwh",
    "affordable_basis",
)

# the verdict's figures a row carries, by their key in the verdict view
VERDICT_KEYS = (
    "gap_per_connection_usd",
    "grant_per_connection_usd",
    "subsidy_pv_per_connection_usd",
    "cost_reflective_usd_kwh",
    "capex_usd",
    "cost_per_connection_usd",
    "lcoe_usd_kwh",
    "pv_kwp",
    "battery_kwh",
    "genset_kw",
    "npc_usd",
)

# the CSV's columns, in order: the site, the run, then each lens's figures
SITE_COLUMNS = (
    "n",
    "dre_id",
    "name",
    "province",
    "district",
    "atlas_buildings",
    "atlas_grid_km",
    "atlas_planned_km",
    "planned_grid_km",
    "planned_grid_line",
    "lon",
    "lat",
    "deliberate_failure",
    "status",
    "failed_at",
    "reason",
    "site_id",
    "run_id",
    "runs",
    "continued",
    "wall_s",
    "run_s",
    # the run's commit (the registry's git_sha) and, for each step the row's figures come from, the
    # version of the step that computed it and its output's format version where it differs
    # (`step_versions.compact`)
    "code_sha",
    "step_versions",
    "buildings",
    "households",
    "connected_p50",
    "connection_share_p50",
    "inside_protected_area",
    "protected_share",
)
LENS_COLUMNS = (
    "outcome",
    "kind",
    "tariff_usd_kwh",
    *VERDICT_KEYS,
    "engine",
    *AFFORDABLE_COLUMNS,
    "winner",
    "grid_distance_km",
    "grid_reading",
    "gridfinder_distance_km",
    "gridfinder_reading",
    "gridfinder_closer",
    "grid_per_connection_usd",
    "minigrid_per_connection_usd",
    "shs_per_household_usd",
    "shs_below_minigrid",
    "clears",
    "vs_references",
)


@lru_cache(maxsize=1)
def _country_rows() -> dict[str, dict[str, str]]:
    from importlib.resources import files

    text = files("gisele.data").joinpath("tables/country_table_v0.csv").read_text("utf-8")
    return {r["iso3"]: r for r in csv.DictReader(io.StringIO(text))}


def threshold_default(iso3: str | None) -> dict[str, Any]:
    """The clearing threshold's default for a country: the country table's RBF per
    connection, or none on record, with the basis the table gives."""
    row = _country_rows().get(iso3 or "", {})
    raw = (row.get("rbf_usd_per_connection") or "").strip()
    p = cb.PARAMS["clear_threshold_usd_per_connection"]
    try:
        value: float | None = float(raw) if raw else None
    except ValueError:
        value = None
    note = (row.get("rbf_note") or "").strip()
    return {
        "key": "block13.clear_threshold_usd_per_connection",
        "value": value,
        "unit": p.unit,
        "tag": p.tag.value,
        "basis": p.basis + (f"; {iso3}: {note}" if note else ""),
        "label": cb.NO_THRESHOLD if value is None else f"USD {value:,.0f} per connection",
    }


def references() -> list[dict[str, Any]]:
    """The reference lines, tagged R: shown, never applied."""
    return [
        {
            "key": f"block13.{k}",
            "value": p.value,
            "unit": p.unit,
            "tag": p.tag.value,
            "basis": p.basis,
        }
        for k, p in cb.REFERENCES.items()
    ]


def _num(x: Any) -> float | None:
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, Mapping):
        for k in ("value", "p50"):
            if k in x:
                return _num(x[k])
    return None


def _at(o: Any, *path: str) -> Any:
    for k in path:
        o = o.get(k) if isinstance(o, Mapping) else None
    return o


def lens_figures(view: Mapping[str, Any] | None, lens: str) -> dict[str, Any]:
    """One lens's figures from the verdict view (`gisele.api.verdict.view`)."""
    lv = _at(view, "lenses", lens) or {}
    out: dict[str, Any] = dict.fromkeys(LENS_COLUMNS)
    if not lv:
        return out
    outcome = lv.get("outcome") or {}
    out["outcome"] = outcome.get("status")
    out["kind"] = outcome.get("kind")
    out["tariff_usd_kwh"] = _num(outcome.get("tariff_usd_kwh"))
    figs = {f.get("key"): f for f in lv.get("figures") or [] if isinstance(f, Mapping)}
    for k in VERDICT_KEYS:
        out[k] = _num((figs.get(k) or {}).get("value"))
    out["engine"] = lv.get("engine")
    return out


def at_affordable(aff: Mapping[str, Any] | None) -> dict[str, Any]:
    """A lens's figures at the site's affordable tariff, and its fixed point's tariff
    where the loop found one, from the affordability step's stored output, with the rule
    the affordable tariff came from (`at_affordable.basis`, None where the step has none)."""
    out: dict[str, Any] = dict.fromkeys(AFFORDABLE_COLUMNS)
    if not aff:
        return out
    a = aff.get("at_affordable") or {}
    out["affordable_tariff_usd_kwh"] = _num(a.get("tariff_usd_kwh"))
    # the grant per connection and the tariff shortfall beside it, through the one reader every API
    # page uses; a run computed before the grant has the shortfall alone
    pc = per_connection(a)
    out[COMPARED] = pc["grant"]
    out[SHORTFALL] = pc["shortfall"]
    out[BEFORE] = pc["before_grant"] if a else None
    out["capital_gap_at_affordable_usd"] = _num(_at(a, "gap", "capital", "per_connection_usd"))
    out["cost_per_connection_at_affordable_usd"] = _num(_at(a, "costs", "cost_per_connection_usd"))
    out["connections_at_affordable"] = _num(a.get("connections_year5"))
    out["fixed_point_tariff_usd_kwh"] = _num(_at(aff, "fixed_point", "tariff_usd_kwh"))
    basis = a.get("basis")
    out["affordable_basis"] = basis if isinstance(basis, str) and basis else None
    return out


def row_figure(r: Mapping[str, Any], lens: str) -> float | None:
    """The figure a row is ranked, cleared, charted and summed on under `lens`: the grant per
    connection at the site's affordable tariff; on a run computed before the grant headline, which
    stored the shortfall alone, that shortfall, which the row's `before_grant` flag labels."""
    if r.get(f"{BEFORE}@{lens}") or f"{COMPARED}@{lens}" not in r:
        # a run computed before the grant, or a row of a table built before its column
        return _num(r.get(f"{SHORTFALL}@{lens}"))
    return _num(r.get(f"{COMPARED}@{lens}"))


def run_seconds(blocks: Sequence[Mapping[str, Any]]) -> float | None:
    """A run's own time: its first step's start to its last step's finish."""
    from datetime import datetime

    def t(x: Any) -> datetime | None:
        if not x:
            return None
        try:
            return datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        except ValueError:
            return None

    starts = [s for s in (t(b.get("started_at")) for b in blocks) if s is not None]
    ends = [e for e in (t(b.get("finished_at")) for b in blocks) if e is not None]
    if not starts or not ends:
        return None
    return round((max(ends) - min(starts)).total_seconds(), 1)


def row(
    site: Mapping[str, Any],
    log: Mapping[str, Any] | None,
    view: Mapping[str, Any] | None,
    read: Callable[[str], Mapping[str, Any] | None],
    threshold: float | None,
    planned: tuple[float | None, str] | None = None,
    code_sha: str | None = None,
    indexes: sv.Indexes | None = None,
    steps: Sequence[str] = (),
) -> dict[str, Any]:
    """A site's row. `site` is its entry in the batch's plan, `log` its entry in the batch's log,
    `view` the verdict view of the run its chain ended in (None when the run did not finish),
    `read(step)` that run's stored output of a step, `planned` the nearest dated plan line from the
    site's edge and its description (`gisele.core.grid_planned.nearest`), or None where the site has
    no outline. `code_sha` is that run's commit; `indexes` reads its steps' indexes, for the
    versions of the steps the row read and of `steps`, the ones the view was read from."""
    log = log or {}
    seen = list(steps)
    read = sv.noting(read, seen)
    out: dict[str, Any] = dict.fromkeys(SITE_COLUMNS)
    out.update(
        {
            "n": site.get("n"),
            "dre_id": site.get("dre_id"),
            "name": site.get("name"),
            "province": site.get("province"),
            "district": site.get("district"),
            "atlas_buildings": site.get("buildings"),
            "atlas_grid_km": site.get("grid_km"),
            "lon": site.get("lon")
            if site.get("lon") is not None
            else (site.get("point") or [None, None])[0],
            "lat": site.get("lat")
            if site.get("lat") is not None
            else (site.get("point") or [None, None])[1],
            "deliberate_failure": bool(site.get("deliberate_failure")),
            "status": log.get("status") or "not started",
            "failed_at": log.get("failed_at"),
            "reason": log.get("reason"),
            "site_id": log.get("site_id"),
            "run_id": log.get("run_id"),
            "runs": list(log.get("runs") or []),
            "continued": log.get("continued"),
            "wall_s": log.get("wall_s"),
            "run_s": log.get("run_s"),
            "code_sha": code_sha,
        }
    )
    # the grid's plans beside block 1: the Atlas's own distance to planned lines,
    # where its release has the column, and the nearest line of the tool's dated plans
    b1 = read("block1")
    atlas = next(
        (i for i in _at(b1, "indicators") or [] if _at(i, "key") == "dre.planned_lines_km"),
        None,
    )
    out["atlas_planned_km"] = _num(_at(atlas, "value"))
    if planned is not None:
        out["planned_grid_km"], out["planned_grid_line"] = planned
    b2 = read("block2") if view is not None else None
    b3 = read("block3") if view is not None else None
    out.update(protected_of(read("block1") if view is not None else None))
    out["buildings"] = _num(_at(b2, "summary", "buildings"))
    out["households"] = _num(_at(b2, "summary", "households"))
    if out["status"] == "done" and out["buildings"] == 0:
        # a polygon with no buildings runs to the end with nobody to serve; the table logs
        # it as a failure at block 2 (the batch script does the same)
        out.update(status="failed", failed_at="block2", reason=NO_BUILDINGS)
    out["connected_p50"] = _num(_at(b3, "bundles", "central", "connected_households"))
    out["connection_share_p50"] = _num(_at(b3, "bundles", "central", "connection_share"))
    for lens in LENSES:
        f = lens_figures(view, lens)
        b9 = (read(f"block9@{lens}") or read("block9")) if view is not None else None
        aff = (read(f"affordability@{lens}") or read("affordability")) if view is not None else None
        f.update(at_affordable(aff))
        pr = _at(b9, "portfolio_row") or {}
        for key in (
            "grid_distance_km",
            "grid_reading",
            "gridfinder_distance_km",
            "gridfinder_reading",
            "gridfinder_closer",
        ):
            f[key] = pr.get(key)
        f["winner"] = pr.get("winner")
        f["grid_per_connection_usd"] = _num(pr.get("grid_per_connection_usd"))
        f["minigrid_per_connection_usd"] = _num(pr.get("minigrid_per_connection_usd"))
        f["shs_per_household_usd"] = _num(pr.get("shs_per_household_usd"))
        if "shs_eligibility" in pr:
            f["shs_eligibility"] = pr["shs_eligibility"]
        # each grid-arrival rule's value against no compensation, with block 9's price_arrival_rules
        # switch on
        for rule, value in (pr.get("arrival_rules") or {}).items():
            f[f"arrival_{rule}_value_usd"] = _num(value)
        # The default case's wind and the optimistic case beside it, labelled, only with the wind
        # switch on: the verdict's preview carries wind_kw only then, so block 6 is read (and enters
        # the row's step versions) only then
        preview = _at(aff, "verdict_supply", "preview") or {}
        if "wind_kw" in preview:
            b6 = read(f"block6@{lens}") or read("block6")
            # block6/32: the optimistic case is sized by the wind check after the pages, so
            # the check is read (and enters the row's step versions) only when block 6 left
            # it there
            chk = (
                read(f"block6_wind_check@{lens}") or read("block6_wind_check")
                if ws.sides_after_pages((b6 or {}).get("wind"))
                else None
            )
            f.update(wind_columns(b6, preview, chk))
        # The biomass gensets, only with the biomass switch on (the preview carries gasifier_kw only
        # then), so a switch-off row keeps its bytes
        if "gasifier_kw" in preview:
            f.update(biomass_columns(read(f"block6@{lens}") or read("block6"), preview))
        # a flag, never the winner: the kits' present cost per household under the mini-grid's net
        # present cost per connection, block 9's comparison of the two, at a lower service level
        shs, mg = f["shs_per_household_usd"], f["minigrid_per_connection_usd"]
        f["shs_below_minigrid"] = None if shs is None or mg is None else shs < mg
        # the quantity the threshold and the DARES lines are in: the subsidy per connection in
        # present value, at the site's affordable tariff, the grant, the shortfall on a run computed
        # before it (`row_figure`)
        sub = f.get(SHORTFALL) if f.get(BEFORE) else f.get(COMPARED)
        f["clears"] = cb.clears(sub, threshold) if view is not None else None
        f["vs_references"] = cb.against_references(sub)
        for k, v in f.items():
            out[f"{k}@{lens}"] = v
    out["step_versions"] = sv.of_steps(seen, indexes)
    return out


# block 1's protected-area flag (within 1 km) words an area that overlaps the site so; a run
# stored before the inside flag (block1/16) is read from it, without the share
OVERLAPS = " overlaps the site"


# the lens the portfolio SPV reads: the private models'
SPV_LENS = "investor"


def spv_paths(read: Callable[[str], Mapping[str, Any] | None]) -> dict[str, Any] | None:
    """A site's cash paths for the portfolio SPV: block 9's record under the investor lens when its
    run took the portfolio structure, else None."""
    b9 = read(f"block9@{SPV_LENS}") or read("block9")
    rec = _at(b9, "toggles", "finance_structure")
    if isinstance(rec, Mapping) and rec.get("status") == "paths" and rec.get("paths_usd"):
        return dict(rec)
    return None


def spv_of(
    paths: Sequence[tuple[str, Mapping[str, Any]]], overhead_usd_year: float | None = None
) -> dict[str, Any] | None:
    """The batch's portfolio SPV on the sites that stored their paths, `spv.pool`'s record, or None
    when no site did: a batch that left the finance structure alone has no SPV, and its table no key
    for one."""
    if not paths:
        return None
    return spv.pool([spv.SitePaths.of(site, rec) for site, rec in paths], overhead_usd_year)


def protected_of(b1: Mapping[str, Any] | None) -> dict[str, Any]:
    """The site inside a protected area: each area's name, and the largest share of the site in one,
    from block 1; empty when no part of the site is in one, None when block 1 did not say."""
    if not b1:
        return {"inside_protected_area": None, "protected_share": None}
    areas = b1.get("protected_inside")
    if isinstance(areas, list):
        names = [str(a.get("name") or "unnamed protected area") for a in areas]
        shares = [float(a["share"]) for a in areas if a.get("share") is not None]
        return {
            "inside_protected_area": "; ".join(names),
            "protected_share": max(shares) if shares else None,
        }
    flag = next((f for f in b1.get("flags") or [] if f.get("key") == "protected_area"), None)
    if flag is None or flag.get("state") not in ("yes", "no"):
        return {"inside_protected_area": None, "protected_share": None}
    names = [
        str(e)[: -len(OVERLAPS)] for e in flag.get("evidence") or [] if str(e).endswith(OVERLAPS)
    ]
    return {"inside_protected_area": "; ".join(names), "protected_share": None}


# the optimistic wind columns' words on a row whose wind check has not reported (block6/32)
OPTIMISTIC_PENDING = "not evaluated yet: the wind check after the pages has not reported"

WIND_COLUMNS = (
    "wind_kw",
    "wind_optimistic_passes",
    "wind_optimistic_hub_mean_ms",
    "wind_optimistic_chosen",
    "wind_optimistic_pv_kwp",
    "wind_optimistic_wind_kw",
    "wind_optimistic_lcoe_usd_kwh",
)


def wind_columns(
    b6: Mapping[str, Any] | None,
    preview: Mapping[str, Any] | None = None,
    check: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The batch table's wind columns from block 6's wind record: the default case's kW, and the
    optimistic case's, labelled so by their names: whether a class passes the entry rule on the
    windiest cell, its best class's hub mean there, the branch chosen with the tie line counted, the
    PV and wind sizes and the generation cost. None of them with the switch off, so the table keeps
    its columns. With the verdict's `preview`, the default case's kW is the verdict's point's, where
    the row's PV comes from.

    Since block6/32 block 6 leaves the optimistic case to its wind check after the pages: the
    columns read the check's record (`check`), the same numbers block 6 wrote before. Until the
    check reports, the chosen branch says so in words and the other optimistic columns stay empty,
    so no column is blank without its reason."""
    rec = (b6 or {}).get("wind")
    if not isinstance(rec, Mapping):
        return {}
    opt = rec.get("optimistic") or {}
    if ws.left_to_check(opt):
        opt = ((check or {}).get("sides") or {}).get("optimistic") or {
            "status": ws.AFTER_PAGES,
            "note": OPTIMISTIC_PENDING,
        }
    pending = ws.left_to_check(opt)
    computed = opt.get("status") == "computed"
    sizes = opt.get("sizes") or {}
    hubs = [h for c in opt.get("classes") or [] if (h := _num(c.get("hub_mean_ms"))) is not None]
    return {
        "wind_kw": _num((preview or {}).get("wind_kw"))
        if preview is not None and "wind_kw" in preview
        else _num((rec.get("default") or {}).get("kw")),
        "wind_optimistic_passes": None if pending else computed,
        "wind_optimistic_hub_mean_ms": max(hubs) if hubs else None,
        "wind_optimistic_chosen": opt.get("chosen")
        if computed
        else (OPTIMISTIC_PENDING if pending else None),
        "wind_optimistic_pv_kwp": _num(sizes.get("pv_kwp")) if computed else None,
        "wind_optimistic_wind_kw": _num(sizes.get("wind_kw")) if computed else None,
        "wind_optimistic_lcoe_usd_kwh": _num(opt.get("lcoe_usd_kwh")) if computed else None,
    }


BIOMASS_COLUMNS = (
    "gasifier_kw",
    "biogas_kw",
    "biomass_kwh",
    "biomass_budget_used_share",
    # Each route's label and the store bought, provisional
    "gasifier_label",
    "biogas_label",
    "biomass_store_m2",
)


def biomass_columns(
    b6: Mapping[str, Any] | None, preview: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The batch table's biomass columns from block 6's biomass record: each genset's kW, their year
    of net electricity, and the share of the fuels' budget it burns (on an annual fuel budget, no
    season). None of them with the switch off."""
    rec = (b6 or {}).get("biomass")
    if not isinstance(rec, Mapping):
        return {}
    gensets = {g.get("pool"): g for g in rec.get("gensets") or [] if isinstance(g, Mapping)}
    done = [g for g in gensets.values() if g.get("status") == "computed"]
    budget = sum(_num(g.get("budget_kwh")) or 0.0 for g in done)
    used = sum(_num(g.get("used_kwh")) or 0.0 for g in done)

    def kw(pool: str) -> float | None:
        g = gensets.get(pool) or {}
        return _num(g.get("kw")) if g.get("status") == "computed" else None

    # Each genset's kW at the verdict's point, where the row's PV comes from
    at_verdict = {
        k: _num(v) for k, v in (preview or {}).items() if k in ("gasifier_kw", "biogas_kw")
    }
    out: dict[str, Any] = {
        "gasifier_kw": at_verdict["gasifier_kw"] if "gasifier_kw" in at_verdict else kw("residues"),
        "biogas_kw": at_verdict["biogas_kw"] if "biogas_kw" in at_verdict else kw("dung"),
        "biomass_kwh": used if done else None,
        "biomass_budget_used_share": used / budget if budget > 0 else None,
    }
    units = rec.get("units")
    if isinstance(units, Mapping):
        # Each route's label (provisional) and the gasifier's store, only with whole units, so a run
        # without keeps its columns
        labels = units.get("labels") or {}
        for pool, col in (("residues", "gasifier_label"), ("dung", "biogas_label")):
            out[col] = (labels.get(pool) or {}).get("label")
        store = units.get("store_bought") or {}
        out["biomass_store_m2"] = _num(store.get("area_m2")) if store else None
    return out


def columns() -> list[str]:
    return [*SITE_COLUMNS, *(f"{k}@{lens}" for lens in LENSES for k in LENS_COLUMNS)]


# Every export that carries a source still in validation says so, source by source, in words for a
# reader outside the project. The batch carries no hydro columns.
def provisional_line(sources: Sequence[str]) -> str:
    """The CSV header's and the zip's About line for the provisional sources the rows carry."""
    return (
        f"provisional: the {' and '.join(sources)} sizes are screening results until each "
        "source passes its validation"
    )


# the two points a biomass row reads: the kW come from the verdict's pass, as the row's PV does, the
# energy and the budget's share from the run's own sizing, so the header says which is which
BIOMASS_POINTS = (
    "the gasifier and biogas gensets' kW are sized at the tariff the site's result is read at, "
    "as the PV's kWp is; the biomass energy and the share of the fuel budget it uses come from "
    "the run's own sizing at the offered tariff, so they can differ from the kW beside them"
)


def provisional_sources(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The sources the rows carry that are still provisional, in a fixed order."""
    keys = {k.split("@")[0] for r in rows for k in r}
    out = []
    if keys & set(WIND_COLUMNS):
        out.append("wind")
    if keys & set(BIOMASS_COLUMNS):
        out.append("biomass")
    return out


def table_columns(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The table's columns for these rows: the fixed ones, then those only some runs carry
    (SHS eligibility, the grid-arrival rules, wind, biomass), as the CSV and the zip's
    workbook both print them."""
    cols = columns()
    cols += [
        f"shs_eligibility@{lens}"
        for lens in LENSES
        if any(f"shs_eligibility@{lens}" in r for r in rows)
    ]
    cols += [
        c
        for lens in LENSES
        for rule in ARRIVAL_RULES
        if any((c := f"arrival_{rule}_value_usd@{lens}") in r for r in rows)
    ]
    cols += [
        c for lens in LENSES for k in WIND_COLUMNS if any((c := f"{k}@{lens}") in r for r in rows)
    ]
    cols += [
        c
        for lens in LENSES
        for k in BIOMASS_COLUMNS
        if any((c := f"{k}@{lens}") in r for r in rows)
    ]
    return cols


def to_csv(rows: Sequence[Mapping[str, Any]], threshold: Mapping[str, Any]) -> str:
    """The table as CSV, with the threshold and the references in a header comment, and the
    provisional sources named when the rows carry any."""
    buf = io.StringIO()
    buf.write(f"# clearing threshold: {threshold.get('label')} ({threshold.get('basis')})\n")
    for ref in references():
        buf.write(f"# reference (R): USD {ref['value']:,.0f} per connection, {ref['basis']}\n")
    sources = provisional_sources(rows)
    if sources:
        buf.write(f"# {provisional_line(sources)}\n")
    if "biomass" in sources:
        buf.write(f"# {BIOMASS_POINTS}\n")
    # the wealth index's credit, for the sites whose households read it
    buf.write(f"# {rwi_credit.WHERE}\n")
    w = csv.writer(buf)
    cols = table_columns(rows)
    w.writerow(cols)
    for r in rows:
        cells: list[Any] = []
        for c in cols:
            v = r.get(c)
            cells.append(";".join(v) if isinstance(v, list) else "" if v is None else v)
        w.writerow(cells)
    return buf.getvalue()


def sites_from_runs(runs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """A batch's sites when it has no stored plan: one per site, in the order its runs
    began, the run it continued in counted with it."""
    seen: dict[str, dict[str, Any]] = {}
    for r in runs:
        sid = str(r.get("site_id"))
        if sid in seen:
            continue
        seen[sid] = {
            "n": len(seen) + 1,
            "site_id": sid,
            "name": r.get("name"),
            "province": r.get("admin1"),
            "district": r.get("admin2"),
            "lon": r.get("centroid_lon"),
            "lat": r.get("centroid_lat"),
        }
    return list(seen.values())


def entry_from_runs(
    site: Mapping[str, Any], runs: Sequence[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """A site's log entry read from the registry when the batch's log has none: its
    runs in order, the last one's status."""
    sid = site.get("site_id")
    mine = [r for r in runs if sid is not None and str(r.get("site_id")) == str(sid)]
    if not mine:
        return None
    last = mine[-1]
    return {
        "site_id": sid,
        "run_id": last.get("run_id"),
        "runs": [str(r.get("run_id")) for r in mine],
        "status": last.get("status"),
    }


def step_times(sites: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Each step's time across a batch's sites (for the building cap, the full set's cost and the
    second line's delay). `sites` holds, per site, its `n`, its `buildings` and the step rows of
    every run in its chain (`blocks`, each with `block` and `duration_ms`). A step a continuation
    runs again counts once per run, its times added, since the worker spent both. Returns per step
    the median and the maximum in seconds over the sites that ran it, with the site of the maximum,
    and the slowest site by its runs' own time."""
    import statistics

    per: dict[str, list[tuple[float, Any]]] = {}
    totals: list[tuple[float, Mapping[str, Any]]] = []
    for site in sites:
        own: dict[str, float] = {}
        for b in site.get("blocks") or []:
            ms = b.get("duration_ms")
            if ms is None:
                continue
            own[str(b["block"])] = own.get(str(b["block"]), 0.0) + float(ms) / 1000.0
        for step, sec in own.items():
            per.setdefault(step, []).append((sec, site.get("n")))
        if site.get("run_s") is not None:
            totals.append((float(site["run_s"]), site))
    steps = []
    for step, xs in per.items():
        top = max(xs, key=lambda x: x[0])
        steps.append(
            {
                "step": step,
                "sites": len(xs),
                "median_s": round(statistics.median(x[0] for x in xs), 1),
                "max_s": round(top[0], 1),
                "max_site": top[1],
            }
        )
    steps.sort(key=lambda r: -float(r["max_s"]))
    slowest = max(totals, key=lambda x: x[0])[1] if totals else None
    return {
        "steps": steps,
        "slowest": None
        if slowest is None
        else {
            "n": slowest.get("n"),
            "name": slowest.get("name"),
            "buildings": slowest.get("buildings"),
            "run_s": slowest.get("run_s"),
            "wall_s": slowest.get("wall_s"),
        },
    }
