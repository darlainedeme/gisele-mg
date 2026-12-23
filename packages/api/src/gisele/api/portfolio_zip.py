"""The portfolio report as one zip: one comparison report that ranks the batch's sites, a
spreadsheet of the portfolio table, and each of the top N sites' own report in HTML and PDF, the
same pages the Report tab serves.

Everything is read from what the batch's runs stored, through block 13's portfolio table
(`portfolio.py`) and each run's report; nothing recomputes. The ranking reads the table's compared
figure, the subsidy per connection in present value at each site's own affordable tariff (every site
on one basis), lowest first, under the lens asked for. Sites without that figure follow the ranked
ones; failed sites are listed apart.

Twenty sites' reports take minutes to print, so the zip is built as a job (a thread in the local
profile) and kept in the private bucket under the batch, keyed by what it was built from; the
Portfolio page asks for it, shows the job's progress and then downloads it. A second ask for the
same key answers the kept zip.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import json
import re
import unicodedata
import zipfile
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from gisele.api import portfolio as pf
from gisele.api import step_versions as sv

VERSION = 13
# the datasets productive use v2 reads through its own catalogue, never the run's ledger
V2_DATASETS = (
    "mapspam-2020",
    "glw4",
    "ggcmi-crop-calendar",
    "productive-calendar",
    "afts-ports",
    "productive-cells",
    "ccg-economic-activity",
    "productive-fishing-rank",
)
TOP_DEFAULT = 20
TOP_MAX = 50
# a job's status left at "building" for longer than this is taken as lost (its container
# went away), and the next ask starts it again
STALE_S = 20 * 60
COMPARISON = "comparison.html"
WORKBOOK = "portfolio.xlsx"
CSV = "portfolio.csv"
README = "README.txt"
CSS = (
    "body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:24px;"
    "color:#1b1f24;background:#fff}h1{font-size:22px;margin:0 0 4px}"
    "h2{font-size:16px;margin:24px 0 8px}p{max-width:72em;line-height:1.45}"
    ".note{color:#57606a;font-size:13px}table{border-collapse:collapse;font-size:12.5px}"
    "th,td{border-bottom:1px solid #d0d7de;padding:4px 8px;text-align:left;vertical-align:top}"
    "th{background:#f6f8fa;position:sticky;top:0}td:nth-child(n+5){text-align:right}"
    ".wrap{overflow-x:auto}"
)

# the ranking table's columns: (key, label, digits); a lens key is read at the ranked lens
SITE_FIELDS = (
    ("name", "Settlement", None),
    ("province", "Province", None),
    ("district", "District", None),
    ("buildings", "Buildings", 0),
    ("households", "Households", 0),
    ("connected_p50", "Connections (median)", 0),
)
LENS_FIELDS = (
    (pf.COMPARED, "Grant per connection at the affordable tariff, USD (PV)", 0),
    (
        pf.SHORTFALL,
        "The present value of the tariff shortfall on billed sales, per connection, USD",
        0,
    ),
    (pf.BEFORE, "Computed before the grant headline", None),
    ("affordable_tariff_usd_kwh", "Affordable tariff, USD/kWh", 3),
    ("cost_per_connection_at_affordable_usd", "Cost per connection, USD", 0),
    ("capital_gap_at_affordable_usd", "Capital gap per connection, USD", 0),
    ("connections_at_affordable", "Connections at that tariff", 0),
    ("capex_usd", "Capex, USD", 0),
    ("lcoe_usd_kwh", "Supply LCOE, USD/kWh", 3),
    ("pv_kwp", "PV, kWp", 1),
    ("battery_kwh", "Battery, kWh", 1),
    ("genset_kw", "Generator, kW", 2),
    ("winner", "Cheapest option", None),
    ("engine", "Sizing", None),
    ("clears", "Clears the threshold", None),
    ("vs_references", "Against DARES", None),
)
# The sources the capex prices, beside the PV, battery and generator, only where a row has them,
# provisional
SOURCE_FIELDS = (
    ("wind_kw", "Wind, kW (provisional)", 1),
    ("gasifier_kw", "Gasifier genset, kW (provisional)", 1),
    ("biogas_kw", "Biogas genset, kW (provisional)", 1),
)


def _num(x: Any) -> float | None:
    try:
        return None if x is None or x == "" else float(x)
    except (TypeError, ValueError):
        return None


def clamp_top(top: int | None) -> int:
    return max(1, min(TOP_MAX, TOP_DEFAULT if top is None else int(top)))


def ranked(rows: Sequence[Mapping[str, Any]], lens: str) -> list[dict[str, Any]]:
    """The done sites, lowest grant per connection first under `lens` (a site computed before the
    grant on its shortfall, `pf.row_figure`), ties by name; the done sites without the figure after
    them, unranked. Failed sites are not in it."""
    done = [dict(r) for r in rows if r.get("status") == "done"]
    have = [r for r in done if pf.row_figure(r, lens) is not None]
    rest = [r for r in done if pf.row_figure(r, lens) is None]
    have.sort(key=lambda r: (pf.row_figure(r, lens), str(r.get("name") or "")))
    rest.sort(key=lambda r: str(r.get("name") or ""))
    for i, r in enumerate(have, start=1):
        r["rank"] = i
    for r in rest:
        r["rank"] = None
    return have + rest


def failed(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows if r.get("status") != "done"]


def key(
    table: Mapping[str, Any],
    lens: str,
    top: int,
    threshold: float | None,
    names: Mapping[str, str] | None = None,
) -> str:
    """What a zip was built from: the zip's format, the code, the table's state, the lens,
    N, the user's threshold, and the names the registry holds now for the sites the zip
    takes (`names`, run id to name, from `Registry.batch_names`). A rename moves no run and
    no stamp, so without the names a kept zip would keep the old name on the report's cover.
    sha256, cut to 16 hex characters for the path. The server's view (`release.mode`) is
    in it too: a zip built in the granular view draws single homes, so the release view
    never serves it."""
    from gisele.api import release
    from gisele.core.version import CODE_VERSION

    # the top N as `build` takes them: the threshold clears sites but never reorders them
    taken = [
        str(r["run_id"])
        for r in ranked(table.get("rows") or [], lens)
        if r.get("rank") is not None and r.get("run_id")
    ][: clamp_top(top)]
    held = {run_id: names[run_id] for run_id in taken if names and run_id in names}
    basis = json.dumps(
        {
            "zip": VERSION,
            "code": CODE_VERSION,
            "table": pf.VERSION,
            "batch": table.get("batch_id"),
            "stamp": table.get("log_updated_at"),
            "lens": lens,
            "top": top,
            "threshold": threshold,
            "names": held,
            "view": release.mode(),
        },
        sort_keys=True,
    )
    return hashlib.sha256(basis.encode()).hexdigest()[:16]


def slug(name: Any) -> str:
    """A site's name as a folder name: accents dropped from their letters (São João to
    sao-joao), anything else that isn't a letter or digit made a hyphen."""
    plain = unicodedata.normalize("NFKD", str(name or "site"))
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    s = re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-").lower()
    return s[:40] or "site"


def site_folder(r: Mapping[str, Any]) -> str:
    """A ranked site's folder in the zip: its rank, then its name."""
    return f"sites/{int(r['rank']):02d}-{slug(r.get('name'))}"


def _cell(v: Any, digits: int | None) -> str:
    if v is None or v == "":
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if digits is not None and _num(v) is not None:
        return f"{_num(v):,.{digits}f}"
    return str(v)


def with_names(table: Mapping[str, Any], names: Mapping[str, str] | None) -> dict[str, Any]:
    """The table with each site's name as the registry holds it now (`names`, run id to name, from
    `Registry.batch_names`), so the comparison, the spreadsheet, the CSV and the site folders read
    the name the report's cover reads (11). The batch's kept table holds the plan's names, and a
    rename moves no run, so the table is never built again for one. A site the registry holds no
    name for keeps the table's."""
    if not names:
        return dict(table)
    rows = [
        {**r, "name": names[str(r.get("run_id"))]} if str(r.get("run_id")) in names else r
        for r in table.get("rows") or []
    ]
    return {**table, "rows": rows}


def with_threshold(
    table: Mapping[str, Any], threshold: float | None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The rows and the threshold, the user's in place of the country's when given, as the
    page's CSV reads them."""
    from gisele.core import batch as cb

    rows = [dict(r) for r in table.get("rows") or []]
    th = dict(table.get("threshold") or {})
    if threshold is None:
        return rows, th
    th = {
        **th,
        "value": threshold,
        "tag": "user",
        "label": f"USD {threshold:,.0f} per connection (user)",
    }
    for r in rows:
        if r.get("status") == "done":
            for lens in pf.LENSES:
                r[f"clears@{lens}"] = cb.clears(pf.row_figure(r, lens), threshold)
    return rows, th


def comparison_html(
    table: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    threshold: Mapping[str, Any],
    lens: str,
    top: int,
    generated: str,
    reports: Mapping[str, str],
) -> str:
    """The comparison report: one self-contained page that ranks the sites under `lens`,
    the other lens's compared figure beside it, the threshold and the reference lines, the
    top N linked to their own reports in the zip, and the failed sites apart."""
    other = next(x for x in pf.LENSES if x != lens)
    order = ranked(rows, lens)
    e = html.escape
    head = "".join(f"<th>{e(lab)}</th>" for _, lab, _ in SITE_FIELDS) + "".join(
        f"<th>{e(lab)}</th>" for _, lab, _ in LENS_FIELDS
    )
    body = []
    for r in order:
        rank = r.get("rank")
        cells = []
        for k, _, d in SITE_FIELDS:
            v = _cell(r.get(k), d)
            if k == "name" and rank is not None and r.get("run_id") in reports:
                v = f'<a href="{e(reports[str(r["run_id"])])}">{e(v)}</a>'
            else:
                v = e(v)
            cells.append(f"<td>{v}</td>")
        cells += [f"<td>{e(_cell(r.get(f'{k}@{lens}'), d))}</td>" for k, _, d in LENS_FIELDS]
        body.append(
            f"<tr><td>{'–' if rank is None else rank}</td>{''.join(cells)}"
            f"<td>{e(_cell(pf.row_figure(r, other), 0))}</td></tr>"
        )
    fails = failed(rows)
    fail_rows = "".join(
        "<tr>"
        + "".join(
            f"<td>{e(_cell(r.get(c), None))}</td>"
            for c in ("name", "status", "failed_at", "reason")
        )
        + "</tr>"
        for r in fails
    )
    refs = "; ".join(
        f"USD {float(x['value']):,.0f} per connection ({e(str(x.get('basis') or ''))})"
        for x in table.get("references") or []
    )
    n_ranked = sum(1 for r in order if r.get("rank") is not None)
    batch = e(str(table.get("batch_id")))
    fail_table = (
        "<table><thead><tr><th>Settlement</th><th>Status</th><th>Failed at</th>"
        f"<th>Reason</th></tr></thead><tbody>{fail_rows}</tbody></table>"
        if fails
        else '<p class="note">None.</p>'
    )
    parts = [
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Portfolio comparison, {batch}</title>",
        f"<style>{CSS}</style></head><body>",
        f"<h1>Portfolio comparison: {n_ranked} sites ranked, {lens} lens</h1>",
        f'<p class="note">Batch {batch}. Generated {e(generated)}. Built from the batch\'s '
        "stored runs; nothing is recomputed.</p>",
        "<p>Every site on one basis: the subsidy per connection in present value over the "
        "project's life at each site's own affordable tariff, lowest first. "
        f"The other lens's figure is in the last column. The top {top} ranked sites' own "
        "reports are in this zip, linked from their names. Sites without the figure follow "
        "the ranked ones; failed sites are listed apart.</p>",
        f"<p>Clearing threshold: {e(str(threshold.get('label') or ''))} "
        f"[{e(str(threshold.get('tag') or ''))}]. "
        f"Basis: {e(str(threshold.get('basis') or ''))}</p>",
        f'<p class="note">Reference lines, for reading only [R]: {refs or "none"}.</p>',
        "<h2>Ranking</h2>",
        f'<div class="wrap"><table><thead><tr><th>Rank</th>{head}',
        f"<th>Subsidy per connection, {other} lens, USD (PV)</th></tr></thead>",
        f"<tbody>{''.join(body)}</tbody></table></div>",
        "<h2>Sites without a result</h2>",
        fail_table,
        '<p class="note">Figures from the runs carry their own provenance in each site\'s '
        "report. The threshold is an assumption; the DARES lines are references from another "
        "country.</p>",
        "</body></html>\n",
    ]
    return "\n".join(parts)


def workbook(
    rows: Sequence[Mapping[str, Any]],
    threshold: Mapping[str, Any],
    lens: str,
    about: Sequence[tuple[str, Any]],
) -> bytes:
    """The spreadsheet: the ranking under `lens`, every column of the portfolio table, and
    what the zip was built from."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Ranking"
    lens_fields = [
        *LENS_FIELDS,
        *(f for f in SOURCE_FIELDS if any(r.get(f"{f[0]}@{lens}") is not None for r in rows)),
    ]
    header = ["Rank", *(lab for _, lab, _ in SITE_FIELDS), *(lab for _, lab, _ in lens_fields)]
    ws.append(header)
    for r in ranked(rows, lens):
        ws.append(
            [
                r.get("rank"),
                *(_xl(r.get(k)) for k, _, _ in SITE_FIELDS),
                *(_xl(r.get(f"{k}@{lens}")) for k, _, _ in lens_fields),
            ]
        )
    ws.freeze_panes = "C2"
    for i, h in enumerate(header, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(36, len(h) * 0.9))
    full = wb.create_sheet("All columns")
    # the table's columns as the CSV prints them, the ones only some runs carry included
    cols = pf.table_columns(rows)
    full.append(cols)
    for row in rows:
        full.append([_xl(row.get(c)) for c in cols])
    full.freeze_panes = "D2"
    info = wb.create_sheet("About")
    src = pf.provisional_sources(rows)
    for k, v in (
        *about,
        ("Clearing threshold", threshold.get("label")),
        ("Threshold basis", threshold.get("basis")),
        *((("Provisional", pf.provisional_line(src)),) if src else ()),
        *((("Biomass columns", pf.BIOMASS_POINTS),) if "biomass" in src else ()),
    ):
        info.append([k, _xl(v)])
    info.column_dimensions["A"].width = 28
    info.column_dimensions["B"].width = 100
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _xl(v: Any) -> Any:
    if isinstance(v, list):
        return ";".join(str(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, default=str)
    return v


def readme(about: Sequence[tuple[str, Any]], included: Sequence[Mapping[str, Any]]) -> str:
    lines = ["GISEle-L portfolio report", ""]
    lines += [f"{k}: {v}" for k, v in about]
    lines += [
        "",
        f"{COMPARISON}: the comparison report, every site ranked, the top N linked.",
        f"{WORKBOOK}: the ranking, every column of the portfolio table, and this list.",
        f"{CSV}: the portfolio table as the Portfolio page's CSV writes it.",
        "sites/NN-name/report.html and report.pdf: each top-N site's own report, the page",
        "the Report tab serves for its run.",
        "",
        "Sites included:",
    ]
    for s in included:
        note = "" if s.get("ok") else f" (report not built: {s.get('error')})"
        lines.append(f"  {s['folder']}  run {s['run_id']}{note}")
    lines += [
        "",
        "Code: EUPL-1.2. Published data artefacts: CC BY 4.0. Third-party datasets keep their",
        "own licences; each site's report lists them with their versions.",
        "",
        *v2_sources_text(),
        "",
    ]
    return "\n".join(lines)


def v2_sources_text() -> list[str]:
    """The README's lines on productive use v2's datasets: each with its licence and attribution.
    They are read through productive use v2's own catalogue, so a site's dataset ledger never lists
    them; its report's Annex 9 (Sources and dataset versions) names the ones its business cases
    read, with their versions."""
    from gisele.data.sources import SOURCES

    out = [
        "Productive use v2 reads these datasets through its own catalogue, so a run's dataset",
        "ledger does not list them; each site's report names in Annex 9, Sources and dataset",
        "versions, the ones its business cases read.",
        "A MapSPAM tonnage is shared under CC BY-SA 4.0 and no column of the portfolio table",
        "carries one.",
    ]
    for d in V2_DATASETS:
        src = SOURCES[d]
        out += [
            f"  {d}: {src.title}",
            f"    licence: {src.licence}",
            f"    attribution: {src.attribution}",
        ]
    return out


Fetch = Callable[[str, str], tuple[bytes, bytes]]
Progress = Callable[[int, int], None]


def build(
    table: Mapping[str, Any],
    lens: str,
    top: int | None,
    threshold: float | None,
    fetch: Fetch,
    progress: Progress | None = None,
    now: dt.datetime | None = None,
    workers: int = 4,
) -> tuple[bytes, dict[str, Any]]:
    """The zip and a summary of what is in it. `fetch(run_id, lens)` answers a run's report
    as HTML and PDF bytes; a site whose report fails is listed in the README with the reason
    and the zip is built without it."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from gisele.core.version import CODE_VERSION, git_sha

    if lens not in pf.LENSES:
        raise ValueError(f"unknown lens {lens!r}")
    n = clamp_top(top)
    rows, th = with_threshold(table, threshold)
    order = ranked(rows, lens)
    chosen = [r for r in order if r.get("rank") is not None and r.get("run_id")][:n]
    generated = (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%d %H:%M UTC")
    count = [0]
    lock = threading.Lock()

    def one(r: Mapping[str, Any]) -> dict[str, Any]:
        folder = site_folder(r)
        try:
            page, pdf = fetch(str(r["run_id"]), lens)
            out: dict[str, Any] = {
                "folder": folder,
                "run_id": r["run_id"],
                "ok": True,
                "html": page,
                "pdf": pdf,
            }
        except Exception as exc:  # one site's report never sinks the zip
            out = {"folder": folder, "run_id": r["run_id"], "ok": False, "error": str(exc)[:200]}
        with lock:
            count[0] += 1
            if progress is not None:
                progress(count[0], len(chosen))
        return out

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        sites = list(pool.map(one, chosen))
    reports = {str(s["run_id"]): f"{s['folder']}/report.html" for s in sites if s["ok"]}
    n_ranked = sum(1 for r in order if r.get("rank") is not None)
    about = [
        ("Batch", table.get("batch_id")),
        ("Lens", lens),
        ("Top N", n),
        (
            "Ranked on",
            "subsidy per connection in present value at each site's affordable tariff, "
            "lowest first",
        ),
        (
            "Sites",
            f"{len(rows)} in the batch, {n_ranked} ranked, {len(failed(rows))} without a result",
        ),
        ("Generated", generated),
        ("Code", f"{CODE_VERSION} ({git_sha() or 'unknown'})"),
        ("Zip format", VERSION),
        ("Versions", sv.COLUMNS_LINE),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(COMPARISON, comparison_html(table, rows, th, lens, n, generated, reports))
        z.writestr(WORKBOOK, workbook(rows, th, lens, about))
        z.writestr(CSV, pf.to_csv(rows, th))
        for s in sites:
            if s["ok"]:
                z.writestr(f"{s['folder']}/report.html", s["html"])
                z.writestr(f"{s['folder']}/report.pdf", s["pdf"])
        z.writestr(README, readme(about, sites))
    summary = {
        "sites": len(chosen),
        "built": sum(1 for s in sites if s["ok"]),
        "failed": [{"run_id": s["run_id"], "error": s["error"]} for s in sites if not s["ok"]],
        "bytes": buf.tell(),
    }
    return buf.getvalue(), summary


# the job's side: where a zip and its status live, and the run from start to kept zip


def zip_path(batch_id: str, k: str) -> str:
    from gisele.data import layout

    return layout.batch_file(batch_id, "reports", f"{k}.zip")


def status_path(batch_id: str, k: str) -> str:
    from gisele.data import layout

    return layout.batch_file(batch_id, "reports", f"{k}.json")


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def read_status(store: Any, batch_id: str, k: str) -> dict[str, Any] | None:
    try:
        doc: dict[str, Any] = json.loads(store.get_bytes(status_path(batch_id, k)))
    except Exception:
        return None
    return doc


def write_status(store: Any, batch_id: str, k: str, doc: Mapping[str, Any]) -> None:
    body = json.dumps({**doc, "key": k, "updated_at": _now()}, default=str).encode()
    store.put_bytes(status_path(batch_id, k), body, "application/json")


def stale(doc: Mapping[str, Any], now: dt.datetime | None = None) -> bool:
    """A "building" status nobody has written for STALE_S: its job is gone."""
    if doc.get("status") not in ("queued", "building"):
        return False
    try:
        at = dt.datetime.fromisoformat(str(doc.get("updated_at")))
    except ValueError:
        return True
    return ((now or dt.datetime.now(dt.UTC)) - at).total_seconds() > STALE_S


def run(
    store: Any,
    table: Mapping[str, Any],
    lens: str,
    top: int | None,
    threshold: float | None,
    fetch: Fetch,
    k: str | None = None,
) -> dict[str, Any]:
    """Build the zip, writing the status as each site's report lands, and keep it. `k` is
    the key the ask answered with, kept even if the table moved on since."""
    batch_id = str(table.get("batch_id"))
    n = clamp_top(top)
    k = k or key(table, lens, n, threshold)
    base = {"batch_id": batch_id, "lens": lens, "top": n, "threshold": threshold}
    write_status(store, batch_id, k, {**base, "status": "building", "done": 0, "of": None})
    try:
        data, summary = build(
            table,
            lens,
            n,
            threshold,
            fetch,
            progress=lambda d, t: write_status(
                store, batch_id, k, {**base, "status": "building", "done": d, "of": t}
            ),
        )
        store.put_bytes(zip_path(batch_id, k), data, "application/zip")
    except Exception as exc:
        doc = {**base, "status": "failed", "error": str(exc)[:300]}
        write_status(store, batch_id, k, doc)
        return {**doc, "key": k}
    doc = {**base, "status": "done", **summary, "done": summary["sites"], "of": summary["sites"]}
    write_status(store, batch_id, k, doc)
    return {**doc, "key": k}
