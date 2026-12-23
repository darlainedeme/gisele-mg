"""The report's finance section.

Today's section 8, its tariff tables, payments, cash-flow figure and debt and equity table,
moved in whole and in its order (`report.business`), then the Business model's Bankability
answer, every section, as the page reads it.

The answer is `gisele.api.bankability.answer` on the run's stored files with no what-if: the
route's default answer, the one the page opens on, so every figure here equals the page's
(`tests/api/test_report_finance.py` holds them equal). It reads the investor lens, as the page
does; the planner's edition says so and gives the planner's grant beside it. The section draws
the page's two charts from the same answer, C by year and F's month-by-month cash gap, and
shows both columns, the affordable tariff's and, where price and uptake meet, the
cost-covering tariff's, where the page shows one at a time.

What it leaves to the page and the methods record: the editable loan terms (a what-if is a reader's
own) and Bankability's own assumptions table (the assumptions register leaves the report), named in
one line with their placeholders.

Nothing is written, no step runs and no stored figure moves. The answer costs about 1 to 2 s
of a report's first build (two columns and the gap between the lenses); a kept report pays it
once a deploy.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gisele.api.report import Doc, RunData, Section

TITLE = "8. Finance"
QUESTION = "Who pays, how much, and can it be financed?"
HEADING = "Bankability: the run as an investor and a lender read it"
# the two columns, the affordable tariff's first, in the page's words
COLUMNS = (("affordable", "the affordable tariff"), ("cost_covering", "the cost-covering tariff"))
STRESS_WORDS = {
    "demand": "Demand",
    "tariff": "Tariff",
    "om": "O&M",
    "collection": "Collection",
    "devaluation": "Devaluation",
    "catch_up": "Devaluation, tariff catches up",
}
SOURCES_OF = {"grant": "Grant", "debt": "Debt", "equity": "Equity"}
METHODS = "docs/methods/11-business-model.md"
# where the answer cannot be computed from the run's files, which the route reads too
NOT_COMPUTED = "Bankability's A to H could not be computed from this run's stored files."
PLANTS_MARK = "data-part='plants'"
PLANTS_HEADING = "The two plants: the grant's quick plant beside the detailed plant"
PLANTS_NOT_SET_OUT = "The two plants could not be set out from this run's stored files."
# the route's reason where price and uptake meet but the design there is not stored, in the
# report's words: the page's says "fill this column"
NOT_STORED = (
    "price and uptake meet here, but this run did not store the design there; a new run of "
    "the study stores it."
)
# the route's own reason, in the report's words: the page's says "fill this page"
UNAVAILABLE = (
    "This run stored no design at the affordable tariff, so A to H have nothing to read here; "
    "a new run of the study stores it."
)
NA = "n/a"


# ------------------------------------------------------------------ the answer


def answer_of(d: RunData) -> dict[str, Any] | None:
    """The Bankability route's default answer for this run, from its files as stored (the
    route reads the store, not the engine's swap), kept on the run's data for the build."""
    if "bankability" in d.cache:
        kept: dict[str, Any] | None = d.cache["bankability"]
        return kept
    from gisele.api import bankability as bank
    from gisele.core import graph
    from gisele.data.adapters import COUNTRY_TABLE

    stored = d.stored_file or d.file

    def read(step: str, lens: str, name: str) -> bytes | None:
        # the route's own order (`_block_names`): the lens's branch first, then the plain name
        names = [graph.branch_name(step, lens), step] if graph.varies_on_lens(step) else [step]
        for n in names:
            raw = stored(n, name)
            if raw is not None:
                return raw
        return None

    iso3 = d.site.get("iso3")
    row, _ = COUNTRY_TABLE.row(None, str(iso3)) if iso3 else (None, None)
    try:
        out: dict[str, Any] | None = bank.answer(read, iso3, row or {}, {})
    except (ValueError, KeyError, TypeError) as exc:  # the section says so, and is never kept
        from gisele.api import report_cache

        report_cache.note_hole(f"bankability: {type(exc).__name__}")
        out = None
    d.cache["bankability"] = out
    return out


# ------------------------------------------------------------------ words and figures


def _rec(x: Any) -> Mapping[str, Any]:
    return x if isinstance(x, Mapping) else {}


def _list(x: Any) -> list[Mapping[str, Any]]:
    return [v for v in x if isinstance(v, Mapping)] if isinstance(x, list) else []


def _num(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, int | float):
        return None
    v = float(x)
    return v if v == v and abs(v) != float("inf") else None


def _fmt(x: Any, digits: int = 0) -> str:
    v = _num(x)
    return NA if v is None else f"{v:,.{digits}f}"


def _pct(x: Any, digits: int = 1) -> str:
    v = _num(x)
    return NA if v is None else f"{v * 100:,.{digits}f}%"


def _usd(x: Any, digits: int = 0) -> str:
    v = _num(x)
    return NA if v is None else f"USD {v:,.{digits}f}"


def _str(x: Any) -> str | None:
    return x if isinstance(x, str) and x else None


def _sentence(x: Any) -> str:
    """A route's note as a sentence: its first letter up, and a full stop at its end."""
    t = _str(x)
    if t is None:
        return ""
    t = t[0].upper() + t[1:]
    return t if t.endswith((".", "!", "?")) else f"{t}."


def _gap(x: Any) -> float:
    """A yearly figure for a chart: the number, or NaN where the year has none, so the line
    breaks there and every later year keeps its place."""
    v = _num(x)
    return float("nan") if v is None else v


def _nth(x: Any, i: int) -> Mapping[str, Any]:
    """The i-th mapping of a list, or an empty one where the list is shorter."""
    xs = _list(x)
    return xs[i] if i < len(xs) else {}


def irr_words(irr: Any) -> tuple[str, str | None, str]:
    """An IRR in the route's words, as the page gives it (`irrWords`): one rate where there is
    one, the warning and every rate found where the flows change sign more than once, and the
    route's own words where none brings the value to zero."""
    r = _rec(irr)
    status = _str(r.get("status")) or "none"
    label = _str(r.get("label"))
    both = f"{_pct(r.get('real'))} real, {_pct(r.get('nominal_usd'))} nominal in USD"
    if status == "unique":
        return both, None, status
    if status == "one_found":
        return both, label, status
    if status == "not_unique":
        roots = " and ".join(_pct(x) for x in (r.get("roots_real") or []))
        return label or "IRR not unique", f"rates found: {roots} real" if roots else None, status
    return label or "no IRR", None, status


def irr_line(irr: Any) -> str:
    figure, note, status = irr_words(irr)
    if status in ("unique", "one_found"):
        return f"{figure} ({note})" if note else figure
    return f"{figure}; {note}" if note else figure


def benchmark_value(b: Mapping[str, Any]) -> str:
    """A benchmark's figure in words, as the page gives it (`benchmarkValue`)."""
    unit = _str(b.get("unit")) or ""
    ratio = unit == "ratio"
    share = bool(re.search(r"per year|share|rate|margin|ratio of|of capex", unit, re.I)) and not (
        re.search(r"USD", unit, re.I)
    )

    def one(x: Any) -> str | None:
        v = _num(x)
        if v is None:
            return None
        if ratio:
            return f"{v:,.2f}x"
        return _pct(v) if share and abs(v) <= 3 else _fmt(v, 2 if v < 10 else 0)

    lo, hi, v = one(b.get("low")), one(b.get("high")), one(b.get("value"))
    fig = f"{lo} to {hi}" if lo is not None and hi is not None else v or lo or hi or NA
    return fig if share or ratio else f"{fig} {unit}".strip()


def answer_sentence(col: Mapping[str, Any]) -> str | None:
    """The column's first line, the investor's case before support and what support it needs
    (the page's `bankAnswer`)."""
    a = _rec(col.get("a_returns"))
    figure, _, status = irr_words(a.get("irr"))
    npv = _num(a.get("npv_wacc_usd"))
    b = _str(_rec(col.get("b_support")).get("summary"))
    if npv is None and not b:
        return None
    value = f"the NPV at the WACC is {_usd(npv) if npv is not None else 'not known'}"
    if status in ("unique", "one_found"):
        first = f"Before any support, the project IRR is {figure}, and {value}."
    elif status == "not_unique":
        head = figure.split(":")[0].replace("IRR not unique", "IRR is not unique", 1)
        first = f"Before any support, the project's {head}, and {value}."
    else:
        first = (
            f"Before any support, no rate brings the project's value to zero (no IRR), and {value}."
        )
    return f"{first} {b}" if b else first


def hurdle_cell(r: Mapping[str, Any]) -> str:
    """B's row as the page reads it: the grant per connection and its share of capex, or why
    no capital grant reaches the hurdle and the operating support it needs."""
    if not r:
        return ""
    if r.get("reaches") is True or r.get("status") == "computed":
        return (
            f"{_usd(r.get('grant_per_connection_usd'))} a connection, "
            f"{_pct(r.get('capital_grant_share'), 0)} of capex"
        )
    op = _num(r.get("operating_support_usd_kwh"))
    why = (
        "no capital grant reaches it"
        if r.get("status") == "operating_not_covered"
        else "not reachable"
    )
    return f"{why}, and USD {op:,.2f}/kWh a year" if op is not None else why


# ------------------------------------------------------------------ the section


def finance(doc: Doc, d: RunData) -> Section:
    """Finance: section 8 as it was, then Bankability's A to H."""
    from gisele.api import report as rp

    s = rp.business(doc, d)
    s.title = TITLE
    s.question = QUESTION
    # the other lens's cash flow and operating models (v8's C20 and T20, both lenses)
    s.body.extend(other_lens_cash(doc, d))
    # neither the two plants nor A to H take section 8 with them; the two plants, where a run sets
    # them out, on v8's plants page (placed by the page order)
    from gisele.api import report_v8

    two = _guarded(doc, d, plants, "plants", PLANTS_HEADING, PLANTS_NOT_SET_OUT)
    if two:
        s.body.append(report_v8.mark("plants"))
        s.body.extend(two)
    s.body.extend(_guarded(doc, d, bankability, "bankability", HEADING, NOT_COMPUTED))
    return s


# ------------------------------------------------------------------ the two plants

PLANT_LENSES = (("planner", "public"), ("investor", "private"))
# the business model's tariff by the loop's kind of point, as the pages name it
POINT_TARIFF = {
    "fixed_point": "the cost-covering tariff",
    "least_subsidy": "the least-subsidy tariff",
    "least_gap": "the least-gap tariff",
    "at_offer": "the offered tariff",
}
QUICK_NOTE = (
    "The grant is costed on the quick plant sized at the affordable tariff. MicroGridsPy's "
    "detailed sizing has not yet been run at that tariff."
)
SAME_TARIFF = 1e-6
PRODUCTIVE_DOCUMENT = "productive_document"
PLANTS_POINTER = " The two plants are set out in the finance section."
# why a report on MicroGridsPy's sizing draws no curve, where it can say nothing of the plants
CURVE_REASON = (
    "MicroGridsPy sizes the verdict's point alone, and the search across tariffs is the "
    "preview's, so the grant is not drawn against the tariff on this sizing."
)


def _value(x: Any) -> float | None:
    """A stored size: a bare number, or a value with its tag."""
    return _num(x.get("value")) if isinstance(x, Mapping) else _num(x)


def plant_columns(d: RunData) -> list[dict[str, Any]]:
    """The four plants: each lens's quick plant at the affordable tariff, the one the grant is
    costed on, then each lens's detailed plant, the one Supply shows, at the business model's point
    and on that lens's own engine (MicroGridsPy's re-cost where it is in, else the preview), read
    through the same swap the pages read."""
    from gisele.api import engine as eng

    params = d.run.get("params") or {}
    if isinstance(params, str):
        import json

        params = json.loads(params)
    stored = d.stored_read or d.read
    stored_file = d.stored_file or d.file
    quick: list[dict[str, Any]] = []
    detailed: list[dict[str, Any]] = []
    for lens, who in PLANT_LENSES:
        aff = stored(f"affordability@{lens}") or {}
        q = _rec(aff.get("at_affordable"))
        if q.get("tariff_usd_kwh") is not None:
            sup = _rec(q.get("supply"))
            quick.append(
                {
                    "lens": lens,
                    "head": f"Quick plant, {who} (the grant's)",
                    "tariff": _num(q.get("tariff_usd_kwh")),
                    "at": "the affordable tariff",
                    "sizing": "the preview's quick sizing, for everyone who connects there",
                    "connections": _num(q.get("connections_year5")),
                    "pv": _num(sup.get("pv_kwp")),
                    "battery": _num(sup.get("battery_kwh")),
                    "genset": _num(sup.get("genset_kw")),
                    "grant": _num(q.get("grant_per_connection_usd")),
                }
            )
        engine = eng.engine_of(stored, lens, params)
        rd, _ = eng.reader(stored, stored_file, engine, params)
        swapped = rd(f"affordability@{lens}") or {}
        vs = _rec(swapped.get("verdict_supply"))
        kind = str(vs.get("kind") or swapped.get("status") or "")
        point = _rec(swapped.get(kind))
        at = _rec(point.get("at")) or point
        tariff = _num(vs.get("tariff_usd_kwh"))
        if tariff is None:
            tariff = _num(point.get("tariff_usd_kwh"))
        sizes = _rec((rd(f"block6@{lens}") or {}).get("sizes"))
        connections = _num(at.get("connections_year5"))
        if connections is None and q and tariff is not None:
            # the least-subsidy point at the affordable bound is the affordable point's tariff,
            # and its connections are the affordable point's
            qt = _num(q.get("tariff_usd_kwh"))
            if qt is not None and abs(qt - tariff) < SAME_TARIFF:
                connections = _num(q.get("connections_year5"))
        if tariff is None and not sizes:
            continue
        detailed.append(
            {
                "lens": lens,
                "head": f"Detailed plant, {who} (Supply's)",
                "tariff": tariff,
                "at": POINT_TARIFF.get(kind, "the business model's tariff"),
                "sizing": "MicroGridsPy's detailed sizing"
                if engine == "mgpy"
                else "the preview's sizing of the verdict's point (a first estimate)",
                "connections": connections,
                "pv": _value(sizes.get("pv_kwp")),
                "battery": _value(sizes.get("battery_kwh_usable"))
                if sizes.get("battery_kwh_usable") is not None
                else _value(sizes.get("battery_kwh")),
                "genset": _value(sizes.get("genset_kw")),
                "grant": _num(point.get("grant_per_connection_usd"))
                if point.get("grant_per_connection_usd") is not None
                else _num(at.get("grant_per_connection_usd")),
                "engine": engine,
            }
        )
    # a plant the run did not size, or sized at no stored point, has no column: a column of
    # blanks would read as missing evidence, never as a plant
    return [c for c in quick + detailed if c["tariff"] is not None and c["pv"] is not None]


def _count(x: Any) -> str:
    """A count as the pages give it: whole and grouped, and an expected count (a median draw's
    714.5) as "about 715"."""
    v = _num(x)
    if v is None:
        return NA
    return f"{v:,.0f}" if float(v).is_integer() else f"about {math.floor(v + 0.5):,}"


def grant_plant_note(d: RunData) -> str:
    """The note in place of the grant's curve on MicroGridsPy's sizing: which plant the grant is
    costed on. It runs in the summary and in section 8, outside their guards, so a failure here
    leaves a hole and says only why there is no curve, never taking either section with it."""
    from gisele.api import report_cache

    try:
        return _plant_note(d)
    except Exception as exc:
        report_cache.note_hole(f"the grant's plant note: {type(exc).__name__}")
        return CURVE_REASON


def _plant_note(d: RunData) -> str:
    """Where MicroGridsPy's point is the affordable tariff itself (price and uptake never
    meet, so the least-subsidy point is the affordable bound), it says that the detailed
    sizing was run there, with both grants. Where the lens holds no quick plant, it claims
    none; the pointer to the plants comes only where the finance section draws one."""
    found = plant_columns(d)
    cols = {(c["lens"], c["head"].split(",")[0]): c for c in found}
    q = cols.get((d.lens, "Quick plant"))
    det = cols.get((d.lens, "Detailed plant"))
    pointer = PLANTS_POINTER if found else ""
    if q is None:
        return CURVE_REASON + pointer
    if (
        det is not None
        and det.get("engine") == "mgpy"
        and q["tariff"] is not None
        and det["tariff"] is not None
        and abs(q["tariff"] - det["tariff"]) < SAME_TARIFF
    ):
        return (
            "The grant is costed on the quick plant sized at the affordable tariff: "
            f"{_usd(q['grant'], 2)} a connection. Here MicroGridsPy's detailed sizing was also "
            "run at that tariff, since price and uptake never meet and the least-subsidy point "
            f"is the affordable tariff: {_usd(det['grant'], 2)} a connection on its plant"
            "." + pointer
        )
    return QUICK_NOTE + pointer


def plants(doc: Doc, d: RunData) -> list[str]:
    """v8's plants page (T12 and C13): the quick plants the grant is costed on beside the detailed
    plants Supply shows, each with its own tariff, engine and denominator, and their sizes drawn
    side by side."""
    from gisele.api import report as rp

    cols = plant_columns(d)
    if not cols:
        return []
    rows = [
        ["Tariff, USD/kWh", *(_fmt(c["tariff"], 4) for c in cols)],
        ["Read at", *(c["at"] for c in cols)],
        ["Sizing", *(c["sizing"] for c in cols)],
        ["Connections in year 5, the denominator", *(_count(c["connections"]) for c in cols)],
        ["Solar PV, kWp", *(_fmt(c["pv"]) for c in cols)],
        ["Battery, kWh usable", *(_fmt(c["battery"]) for c in cols)],
        [
            "Generator, kW",
            *(
                NA
                if c["genset"] is None
                else ("none" if c["genset"] <= 0 else _fmt(c["genset"], 1))
                for c in cols
            ),
        ],
        ["Grant per connection there, USD", *(_fmt(c["grant"], 2) for c in cols)],
    ]
    head = f"<h3>{rp.esc(PLANTS_HEADING)}</h3>"
    table = doc.table(
        ["", *(c["head"] for c in cols)],
        rows,
        "The plants the run sized: the quick plants the grant per "
        "connection is costed on, at the affordable tariff for everyone who connects there, "
        "beside the detailed plants the Supply page shows, at the business model's point and "
        "on each lens's own engine. Each plant keeps its own tariff, sizing and connections.",
        "the affordability step's stored points, block 6 and MicroGridsPy's re-cost, each lens (D)",
        cls="small",
        num_cols=(),
    )
    return [f"<div {PLANTS_MARK}>{head}{table}{plants_figure(doc, cols)}</div>"]


def plants_figure(doc: Doc, cols: Sequence[Mapping[str, Any]]) -> str:
    """C13: the four plants' sizes side by side, solar, battery and generator."""
    import matplotlib.pyplot as plt
    import numpy as np

    from gisele.api import report_figs as figs

    parts = (
        ("solar PV, kWp", "pv", "#e69f00"),
        ("battery, kWh usable", "battery", "#009e73"),
        ("generator, kW", "genset", "#a63603"),
    )
    labels = [c["head"].replace(" (the grant's)", "").replace(" (Supply's)", "") for c in cols]
    x = np.arange(len(cols))
    w = 0.26
    fig, ax = plt.subplots(figsize=(6.4, 2.6))
    for i, (label, key, color) in enumerate(parts):
        vals = [_num(c.get(key)) or 0.0 for c in cols]
        ax.bar(x + (i - 1) * w, vals, w, color=color, label=label)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7)
    ax.set_ylabel("kWp, kWh or kW")
    ax.yaxis.set_major_formatter(figs.thousands)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=3, fontsize=7)
    data: tuple[list[str], list[list[Any]]] = (
        [
            "plant",
            "tariff_usd_kwh",
            "connections_year5",
            "pv_kwp",
            "battery_kwh_usable",
            "genset_kw",
        ],
        [
            [c["head"], c["tariff"], c["connections"], c["pv"], c["battery"], c["genset"]]
            for c in cols
        ],
    )
    return doc.figure(
        (figs.svg(fig), data),
        "The plants' sizes side by side: each lens's quick plant at the affordable tariff, "
        "which the grant is costed on, and its detailed plant at the business model's point. "
        "The batteries and the customer bases differ as well as the solar: each plant serves "
        "its own connections, which the table gives.",
        "the affordability step's stored points, block 6 and MicroGridsPy's re-cost, each lens (D)",
    )


def _guarded(
    doc: Doc,
    d: RunData,
    draw: Callable[[Doc, RunData], list[str]],
    name: str,
    heading: str,
    sentence: str,
) -> list[str]:
    """A part of the finance section drawn so a failure never takes section 8 with it: the figure
    and table counts rewound to what was printed, its heading and one plain sentence in its place,
    and a hole noted so the report is never kept."""
    from gisele.api import report as rp
    from gisele.api import report_cache

    figs, tabs, sources = doc.figs, doc.tabs, len(doc.sources)
    try:
        return draw(doc, d)
    except Exception as exc:
        doc.figs, doc.tabs = figs, tabs
        del doc.sources[sources:]
        report_cache.note_hole(f"{name}: {type(exc).__name__}")
        return [f"<h3>{rp.esc(heading)}</h3>", rp.para(sentence)]


def bankability(doc: Doc, d: RunData) -> list[str]:
    from gisele.api import report as rp
    from gisele.api import report_v8

    # v8's pages (the page order places the pieces): A to H open the bankability page; the gap and
    # the funding, the stresses, the country's rules and the cash by year go to their own pages, and
    # what the answer rests on back to bankability
    mark = report_v8.mark
    out = [mark("bankability"), f"<h3>{rp.esc(HEADING)}</h3>"]
    ans = answer_of(d)
    if ans is None:
        out.append(rp.para(NOT_COMPUTED))
        return out
    if ans.get("status") == "unavailable":
        out.append(rp.para(UNAVAILABLE))
        return out
    if ans.get("status") != "computed":
        out.append(
            rp.para(
                _str(ans.get("message"))
                or "Bankability has nothing to read on this run, so A to H are left out."
            )
        )
        return out
    cols = _rec(ans.get("columns"))
    shown = [
        (key, words, _rec(cols.get(key)))
        for key, words in COLUMNS
        if _rec(cols.get(key)).get("status") == "computed"
    ]
    head = _rec(ans.get("headline"))
    out.append(rp.para(lens_line(d, shown, cols, head)))
    for _, words, col in shown:
        line = answer_sentence(col)
        if line:
            out.append(f"<p class='answer'><b>At {rp.esc(words)}:</b> {rp.esc(line)}</p>")
    check = _rec(ans.get("check"))
    if check:
        out.append(rp.para(check_line(check)))
    out.append(a_to_e(doc, shown, head))
    out.extend(receipts_figure(doc, shown))
    for line in terms_lines(shown, ans):
        out.append(rp.para(line))
    out.append(mark("funding"))
    out.extend(lens_gap(doc, ans))
    out.extend(sources_and_uses(doc, shown))
    out.append(mark("stress"))
    out.extend(stresses(doc, shown, ans))
    out.append(mark("policy"))
    out.extend(country(doc, shown, ans))
    out.append(mark("cash"))
    out.extend(by_year(doc, shown))
    out.append(mark("bankability"))
    out.extend(what_it_rests_on(doc, shown, ans))
    return out


# ------------------------------------------------------------------ v8's charts (C21)


def _hbars(
    labels: Sequence[str], values: Sequence[float], xlabel: str, colors: Sequence[str]
) -> str:
    """Horizontal bars, one a label, with its value written at its end."""
    import matplotlib.pyplot as plt

    from gisele.api import report_figs as figs

    fig, ax = plt.subplots(figsize=(6.4, 0.45 * len(labels) + 0.9))
    y = list(range(len(labels)))[::-1]
    ax.barh(y, values, color=colors, height=0.6)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=7.5)
    ax.axvline(0, color="#6b6b6b", lw=0.6)
    ax.set_xlabel(xlabel)
    ax.xaxis.set_major_formatter(figs.thousands)
    span = max((abs(v) for v in values), default=1.0) or 1.0
    for yi, v in zip(y, values, strict=False):
        ax.text(
            v + (0.01 * span if v >= 0 else -0.01 * span),
            yi,
            f"{v:,.2f}" if span < 100 else f"{v:,.0f}",
            va="center",
            ha="left" if v >= 0 else "right",
            fontsize=7,
        )
    lo = min(0.0, min(values, default=0.0))
    hi = max(0.0, max(values, default=0.0))
    pad = 0.18 * (hi - lo or 1.0)
    ax.set_xlim(lo - (pad if lo < 0 else 0), hi + pad)
    return figs.svg(fig)


def receipts_figure(doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]]) -> list[str]:
    """v8's C18: at the affordable tariff, what a connection pays a month against what covers
    the running costs alone and what covers every cost, from Bankability's C (the page's
    figures, ARPU levelised over the life)."""
    from gisele.api import report_figs as figs

    col = next((c for key, _, c in shown if key == "affordable"), None)
    if col is None:
        return []
    op = _rec(col.get("c_operating"))
    rows = [
        ("customer receipts (ARPU)", _num(op.get("arpu_levelised_usd_month")), figs.C_DARK),
        ("covers the running costs", _num(op.get("running_only_arpu_usd_month")), figs.C_ORANGE),
        ("covers every cost (break-even)", _num(op.get("break_even_arpu_usd_month")), figs.C_RED),
    ]
    rows = [r for r in rows if r[1] is not None]
    if len(rows) < 2:
        return []
    body = _hbars(
        [r[0] for r in rows],
        [float(r[1] or 0.0) for r in rows],
        "USD a connection a month",
        [r[2] for r in rows],
    )
    data: tuple[list[str], list[list[Any]]] = (
        ["what", "usd_per_connection_month"],
        [[r[0], r[1]] for r in rows],
    )
    return [
        doc.figure(
            (body, data),
            "C at the affordable tariff: what a connection pays a month (ARPU, levelised over the "
            "life) against what would cover the running costs alone and every cost. The "
            "affordable investor plant, the figures Bankability's C gives.",
            "the Bankability answer, investor lens, at the affordable tariff (D)",
        )
    ]


def stress_figure(doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]]) -> list[str]:
    """v8's C21: at the affordable tariff, each stress's change in the NPV at the WACC, each
    tested on its own on the stored design, the figures G's table gives."""
    from gisele.api import report_figs as figs

    col = next((c for key, _, c in shown if key == "affordable"), None)
    if col is None:
        return []
    rows = []
    for g in _list(col.get("g_stresses")):
        v = _num(g.get("npv_change_usd"))
        if v is None:
            continue
        change = _num(g.get("change")) or 0.0
        what = STRESS_WORDS.get(str(g.get("stress")), _str(g.get("label")) or "")
        rows.append((f"{what} {'+' if change > 0 else ''}{_pct(change, 0)}", v))
    if not rows:
        return []
    colors = [figs.C_RED if v < 0 else figs.C_GREEN for _, v in rows]
    body = _hbars(
        [r[0] for r in rows], [r[1] for r in rows], "change in the NPV at the WACC, USD", colors
    )
    data: tuple[list[str], list[list[Any]]] = (
        ["stress", "npv_change_usd"],
        [[a, b] for a, b in rows],
    )
    return [
        doc.figure(
            (body, data),
            "G at the affordable tariff: each stress's change in the project's value at the WACC, "
            "each tested on its own on the stored design with no re-dispatch.",
            "the Bankability answer, investor lens, at the affordable tariff (D)",
        )
    ]


def productive_document(d: RunData) -> dict[str, Any] | None:
    """The run's business cases at the tariff the document's block 9 bills a productive kWh at
    (`productive_cases.document`), computed once a document: the business-case table and C08 read
    the same result, so the bars cannot drift from the table. None where the run stores no cases."""
    from gisele.api import productive_cases as pc

    if PRODUCTIVE_DOCUMENT not in d.cache:
        payload = pc.stored(d.file("block4", pc.CASES_FILE))
        d.cache[PRODUCTIVE_DOCUMENT] = (
            None
            if payload is None
            else pc.document(
                payload,
                d.br("block9"),
                d.br("block6"),
                d.read("block7_connect"),
                d.file("block4", "load_8760.parquet"),
            )
        )
    shown: dict[str, Any] | None = d.cache[PRODUCTIVE_DOCUMENT]
    return shown


def machine_margins(doc: Doc, d: RunData) -> list[str]:
    """v8's C08: each machine case's margin a year at the tariff the edition's block 9 bills a
    productive kWh at, the figures the business-case table gives (`report.business_cases`),
    so a margin that turns negative under this tariff shows as such."""
    from gisele.api import report as rp
    from gisele.api import report_figs as figs

    shown = productive_document(d)
    if shown is None:
        return []
    ventures = [
        c
        for c in shown.get("business_cases") or []
        if str((c.get("parts") or {}).get("kind") or "") == "venture"
        and rp.num(c, "margin_usd") is not None
    ]
    if not ventures:
        return []
    labels = [str(c.get("name")) for c in ventures]
    values = [float(rp.num(c, "margin_usd") or 0.0) for c in ventures]
    colors = [figs.C_RED if v < 0 else figs.C_DARK for v in values]
    body = _hbars(labels, values, "margin a year, USD", colors)
    t = _num(shown.get("tariff_usd_kwh"))
    data: tuple[list[str], list[list[Any]]] = (
        ["activity", "margin_usd_year"],
        [[a, b] for a, b in zip(labels, values, strict=False)],
    )
    return [
        doc.figure(
            (body, data),
            "Each machine case's margin a year at "
            + (f"USD {t:,.4f}/kWh" if t is not None else "the edition's tariff")
            + ", the tariff the edition's block 9 bills a productive kWh at: a potential, never a "
            "profit forecast. A margin below zero does not pay at this tariff.",
            "productive use v2's catalogue and block 4's features, stored with the run (D)",
        )
    ]


def _tariff_words(col: Mapping[str, Any]) -> str:
    t = _num(col.get("tariff_usd_kwh"))
    return f", USD {t:,.3f}/kWh" if t is not None else ""


def lens_line(
    d: RunData,
    shown: Sequence[tuple[str, str, Mapping[str, Any]]],
    cols: Mapping[str, Any],
    head: Mapping[str, Any],
) -> str:
    at = " and ".join(f"{words}{_tariff_words(col)}" for _, words, col in shown)
    line = (
        "Read on the investor's lens, the figures an owner and its lenders would see, as the "
        f"Business model's Bankability page gives them: at {at}. Every figure is computed from "
        "the run's stored design at that tariff, read only."
    )
    cc = _rec(cols.get("cost_covering"))
    if cc.get("status") != "computed" and _str(cc.get("message")):
        why = NOT_STORED if cc.get("status") == "not_stored" else cc["message"]
        line += f" The cost-covering tariff: {why}"
    if d.lens == "planner":
        planner = _num(head.get("planner_grant_per_connection_usd"))
        line += (
            " The planner's grant, the public-economics figure, is "
            f"{_usd(planner) + ' a connection' if planner is not None else 'none at this tariff'}."
        )
    return line


def check_line(check: Mapping[str, Any]) -> str:
    if check.get("stored_before_grant"):
        return (
            "The stored design predates the grant headline, so there is no stored grant "
            "to check the rebuilt one against."
        )
    verdict = "they match" if check.get("matches") else "they do not match"
    return (
        "The check: the grant per connection rebuilt from the stored design at the affordable "
        f"tariff is {_usd(check.get('rebuilt_grant_per_connection_usd'), 2)}, against the stored "
        f"{_usd(check.get('stored_grant_per_connection_usd'), 2)}; {verdict}."
    )


def a_to_e(
    doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]], head: Mapping[str, Any]
) -> str:
    """A to E side by side, one column per tariff, in the page's words and roundings."""
    rows: list[list[str]] = []

    def row(label: str, get: Callable[[Mapping[str, Any]], str]) -> None:
        rows.append([label, *(get(col) for _, _, col in shown)])

    a = [_rec(col.get("a_returns")) for _, _, col in shown]
    row("A. Project IRR before support", lambda c: irr_line(_rec(c.get("a_returns")).get("irr")))
    wacc = next((_num(x.get("wacc_real")) for x in a if _num(x.get("wacc_real")) is not None), None)
    row(
        f"A. NPV at the WACC ({_pct(wacc)} real)",
        lambda c: _usd(_rec(c.get("a_returns")).get("npv_wacc_usd")),
    )
    hurdles = (
        [_num(h.get("hurdle_nominal")) for h in _list(a[0].get("npv_at_hurdles"))] if a else []
    )

    def npv_at(i: int) -> Callable[[Mapping[str, Any]], str]:
        return lambda c: _usd(
            _nth(_rec(c.get("a_returns")).get("npv_at_hurdles"), i).get("npv_usd")
        )

    for i, h in enumerate(hurdles):
        row(f"A. NPV at {_pct(h, 0)} nominal", npv_at(i))
    row(
        "A. Payback",
        lambda c: (
            f"year {_fmt(_rec(c.get('a_returns')).get('payback_year'))}"
            if _num(_rec(c.get("a_returns")).get("payback_year")) is not None
            else "not within the life"
        ),
    )
    b_rows = [_list(_rec(col.get("b_support")).get("rows")) for _, _, col in shown]

    def support_at(i: int) -> Callable[[Mapping[str, Any]], str]:
        return lambda c: hurdle_cell(_nth(_rec(c.get("b_support")).get("rows"), i)) or NA

    for i, r in enumerate(b_rows[0] if b_rows else []):
        row(f"B. Support to {_pct(r.get('hurdle_nominal'), 0)} nominal", support_at(i))

    def at_wacc(c: Mapping[str, Any]) -> str:
        w = _rec(_rec(c.get("b_support")).get("at_wacc"))
        if _num(w.get("grant_per_connection_usd")) is None:
            return NA
        return (
            f"{_usd(w.get('grant_per_connection_usd'))} a connection, "
            f"{_pct(w.get('capital_grant_share'), 0)} of capex"
        )

    row(f"B. The investor's grant at the WACC ({_pct(wacc)} real)", at_wacc)
    planner = _num(head.get("planner_grant_per_connection_usd"))
    rows.append(
        [
            "B. The planner's grant, the public-economics figure",
            _usd(planner) if planner is not None else "none at this tariff",
            *([""] * (len(shown) - 1)),
        ]
    )

    def recovery(c: Mapping[str, Any]) -> str:
        v = _num(_rec(c.get("c_operating")).get("recovery_year5"))
        return NA if v is None else f"{v:,.2f}, {'above' if v >= 1 else 'below'} 1.0"

    row("C. Operating cost recovery, year 5", recovery)

    def margin(c: Mapping[str, Any]) -> str:
        op = _rec(c.get("c_operating"))
        years = len(op.get("recovery_by_year") or []) or 20
        return (
            f"{_pct(op.get('margin_year5'), 0)}; costs covered in "
            f"{_fmt(op.get('years_covered'))} of {years} years"
        )

    row("C. Operating margin, year 5", margin)

    def arpu(c: Mapping[str, Any]) -> str:
        op = _rec(c.get("c_operating"))
        return (
            f"USD {_fmt(op.get('arpu_levelised_usd_month'), 2)} a month, against USD "
            f"{_fmt(op.get('break_even_arpu_usd_month'), 2)} to break even (USD "
            f"{_fmt(op.get('running_only_arpu_usd_month'), 2)} for the running costs alone)"
        )

    row("C. ARPU", arpu)

    def unit(c: Mapping[str, Any]) -> str:
        u = _rec(_rec(c.get("c_operating")).get("unit_economics"))
        return (
            f"capex {_usd(u.get('capex_per_connection_usd'))} and running costs "
            f"{_usd(u.get('running_cost_per_connection_year5_usd'))} a year per connection; "
            f"revenue USD {_fmt(u.get('revenue_per_kwh_usd'), 3)}/kWh"
        )

    row("C. Per connection", unit)

    def debt(c: Mapping[str, Any]) -> str:
        dd = _rec(c.get("d_debt"))
        return (
            f"{_usd(dd.get('debt_usd'))}, {_pct(dd.get('share_of_capex'), 0)} of capex, "
            f"limited by {_str(dd.get('limited_by')) or NA}"
        )

    row("D. Debt it can carry", debt)

    def cover(c: Mapping[str, Any]) -> str:
        cv = _rec(_rec(c.get("d_debt")).get("cover"))
        if cv.get("drawn") is not True:
            return "no loan drawn"
        repaid = _num(cv.get("repaid_year"))
        return (
            f"DSCR lowest {_fmt(cv.get('dscr_min'), 2)}, average {_fmt(cv.get('dscr_avg'), 2)}; "
            f"LLCR {_fmt(cv.get('llcr'), 2)}"
            + (f"; repaid in year {_fmt(repaid)}" if repaid is not None else "")
        )

    row("D. Cover", cover)

    def equity(c: Mapping[str, Any]) -> str:
        eq = _rec(_rec(c.get("e_equity")).get("equity_irr"))
        if _num(eq.get("real")) is not None:
            return f"{_pct(eq.get('real'))} real, {_pct(eq.get('nominal_usd'))} nominal in USD"
        return _str(eq.get("reason")) or NA

    row("E. Equity IRR, with grant and debt", equity)
    row(
        "E. Project IRR with the grant",
        lambda c: irr_line(_rec(c.get("e_equity")).get("project_irr")),
    )

    def funded(c: Mapping[str, Any]) -> str:
        e = _rec(c.get("e_equity"))
        eq = max(0.0, _num(e.get("equity_year0_usd")) or 0.0)
        return (
            f"grant {_usd(e.get('grant_per_connection_usd'))} a connection; debt "
            f"{_usd(e.get('debt_usd'))}; equity {_usd(eq)}"
        )

    row("E. The funded structure", funded)
    header = ["", *(f"At {words}{_tariff_words(col)}" for _, words, col in shown)]
    return doc.table(
        header,
        rows,
        "Bankability's A to E: the returns before support (A), the support each hurdle needs "
        "(B), whether the revenue covers the running costs (C), the debt the site's own cash "
        "could carry (D) and the equity's return with the grant and that debt (E). The hurdles "
        "are 11% (CrossBoundary 2020), 15% (Kanani, ERRA 2022) and 20% nominal.",
        "the Bankability answer, investor lens, from the stored designs (D; hurdles P)",
    )


def terms_lines(
    shown: Sequence[tuple[str, str, Mapping[str, Any]]], ans: Mapping[str, Any]
) -> list[str]:
    """D's loan terms, its note and the structure's notes, once (they are the same in both
    columns), and the first of A's notes on what a grant does to the return."""
    if not shown:
        return []
    col = shown[0][2]
    dd = _rec(col.get("d_debt"))
    t = _rec(dd.get("terms"))
    lines = [
        f"D's loan: a {_fmt(t.get('dscr'), 1)}x DSCR over {_fmt(t.get('tenor_years'))} years, "
        f"{_pct(t.get('rate_real'))} real ({_pct(t.get('rate_nominal'))} nominal), "
        f"{'local currency' if t.get('currency') == 'local' else 'hard currency'}, gearing "
        f"capped at {_pct(t.get('gearing_cap'), 0)}. {_sentence(dd.get('terms_note'))}".strip()
    ]
    s = _rec(col.get("structure"))
    for key in ("d", "e_f", "g_h"):
        if _str(s.get(key)):
            lines.append(_sentence(s[key]))
    timing = _str(_rec(col.get("e_equity")).get("grant_timing"))
    if timing:
        lines.append(timing[0].upper() + timing[1:] + ".")
    why = next(
        (n for n in ans.get("notes") or [] if str(n).lower().startswith("after a grant")), None
    )
    if why:
        lines.append(_sentence(why))
    tax = _str(col.get("tax_note"))
    if tax:
        lines.append(_sentence(tax))
    return lines


def lens_gap(doc: Doc, ans: Mapping[str, Any]) -> list[str]:
    """Why the investor's grant differs from the planner's: the gap split into its factors."""
    from gisele.api import report as rp

    lg = _rec(ans.get("lens_gap"))
    g = _rec(lg.get("grant_per_connection_usd"))
    parts = _list(g.get("parts"))
    if lg.get("status") != "computed" or g.get("status") != "computed" or not parts:
        msg = _str(lg.get("message"))
        return [rp.para(f"The gap between the lenses: {msg}")] if msg else []
    rows = [
        [
            _str(p.get("label")) or _str(p.get("id")) or "",
            _usd(p.get("shapley"), 2),
            _usd(p.get("one_at_a_time"), 2),
        ]
        for p in parts
    ]
    other = _num(g.get("other"))
    if other is not None and abs(other) >= 0.005:
        rows.append(["what the factors do not explain", _usd(other, 2), ""])
    factors = [
        f"{_str(f.get('label'))}: {_str(f.get('detail'))}"
        for f in _list(lg.get("factors"))
        if f.get("differs") and _str(f.get("label")) and _str(f.get("detail"))
    ]
    out = [
        doc.table(
            ["factor", "share of the gap, over every order", "one at a time"],
            rows,
            "Why the investor's grant per connection differs from the planner's: "
            f"{_usd(g.get('investor'), 2)} against {_usd(g.get('planner'), 2)}, a gap of "
            f"{_usd(g.get('gap'), 2)}, split into its factors over every order of them (the "
            "Shapley split, which sums to the gap) and one at a time.",
            "the Bankability answer's gap between the lenses, both lenses' stored designs (D)",
            num_cols=(1, 2),
        )
    ]
    if factors:
        out.append(rp.para("How the lenses differ on this run: " + "; ".join(factors) + "."))
    return out


def sources_and_uses(doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]]) -> list[str]:
    """F: who pre-finances the build, in one line and a month-by-month chart for each
    column, and the build's uses and sources side by side."""
    from gisele.api import report as rp

    out: list[str] = []
    fs = [(words, col, _rec(col.get("f_sources_uses"))) for _, words, col in shown]
    fs = [x for x in fs if x[2].get("status") == "computed"]
    if not fs:
        return out
    for words, _col, f in fs:
        gap = _rec(f.get("cash_gap"))
        lag = _num(gap.get("approval_lag_months"))
        out.append(
            f"<p class='answer'><b>F, at {rp.esc(words)}:</b> "
            + rp.esc(
                "The developer pre-finances the build: the funding need peaks at "
                f"{_usd(gap.get('peak_funding_need_usd'))}, bridged at a cost of "
                f"{_usd(gap.get('bridge_cost_usd'))}, {_usd(gap.get('grant_delay_cost_usd'))} of "
                f"it from waiting for the grant, paid in month {_fmt(gap.get('grant_paid_month'))}"
                + (f" after a {_fmt(lag)}-month approval" if lag else "")
                + "."
            )
            + "</p>"
        )
        months = _list(gap.get("months"))
        if months:
            out.append(cash_gap_figure(doc, words, months, gap))
    names: list[str] = []
    for _, _, f in fs:
        for u in _list(f.get("uses")):
            n = _str(u.get("use")) or ""
            if n not in names:
                names.append(n)
    rows: list[list[str]] = []
    for n in names:
        rows.append(
            [
                n,
                *(
                    _fmt(
                        next(
                            (u.get("usd") for u in _list(f.get("uses")) if u.get("use") == n), None
                        )
                    )
                    for _, _, f in fs
                ),
            ]
        )
    rows.append(["Total", *(_fmt(f.get("uses_total_usd")) for _, _, f in fs)])
    if any(_num(f.get("later_capex_usd")) for _, _, f in fs):
        rows.append(
            ["Later capex, not in the build", *(_fmt(f.get("later_capex_usd")) for _, _, f in fs)]
        )
    for key, label in SOURCES_OF.items():

        def source(f: Mapping[str, Any], key: str = key) -> str:
            s = next((x for x in _list(f.get("sources")) if x.get("source") == key), None)
            return NA if s is None else f"{_fmt(s.get('usd'))} ({_pct(s.get('share'), 0)})"

        rows.append([f"Source: {label.lower()}", *(source(f) for _, _, f in fs)])
    rule = next((_str(_rec(f.get("cash_gap")).get("rule")) for _, _, f in fs), None)
    out.append(
        doc.table(
            ["uses and sources, USD", *(f"At {words}" for words, _, _ in fs)],
            rows,
            "F. Sources and uses of the build: what the build spends, by group, and how the "
            "grant, the debt and the equity pay it, with each source's share. "
            + (f"The cash gap's rule: {rule}." if rule else ""),
            "the Bankability answer, investor lens (D)",
            num_cols=tuple(range(1, len(fs) + 1)),
        )
    )
    return out


def cash_gap_figure(
    doc: Doc, words: str, months: Sequence[Mapping[str, Any]], gap: Mapping[str, Any]
) -> str:
    """F's chart, as the page draws it: the funding need, the bridge drawn and the grant
    received, month by month."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    from gisele.api import report_figs as figs

    x = [int(_num(m.get("month")) or 0) for m in months]
    series = (
        ("funding need", "need_usd", figs.C_RED, "-"),
        ("bridge drawn", "bridge_usd", figs.C_DARK, "--"),
        ("grant received", "receipts_usd", figs.C_GREEN, "-"),
    )
    fig, ax = plt.subplots(figsize=(6.4, 2.4))
    for label, key, color, style in series:
        ax.plot(
            x, [_num(m.get(key)) or 0.0 for m in months], color=color, ls=style, lw=1.5, label=label
        )
    ax.axhline(0, color="#6b6b6b", lw=0.6)
    ax.set_xlabel("month from the start of the build")
    ax.set_ylabel("USD")
    ax.yaxis.set_major_formatter(figs.thousands)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(loc="upper left", fontsize=7)
    data: tuple[list[str], list[list[Any]]] = (
        ["month", "funding need, USD", "bridge drawn, USD", "grant received, USD"],
        [
            [m.get("month"), m.get("need_usd"), m.get("bridge_usd"), m.get("receipts_usd")]
            for m in months
        ],
    )
    return doc.figure(
        (figs.svg(fig), data),
        f"F, at {words}: the cash gap, month by month, what the developer must fund until the "
        f"grant is paid (month {_fmt(gap.get('grant_paid_month'))}).",
        "the Bankability answer, investor lens (D)",
    )


def stresses(
    doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]], ans: Mapping[str, Any]
) -> list[str]:
    """G: what breaks it, each stress on its own: v8's C21 for the affordable column, then one
    table per column."""
    out: list[str] = stress_figure(doc, shown)
    published = _rec(_rec(ans.get("benchmarks")).get("stress_deltas"))
    for _, words, col in shown:
        rows_in = _list(col.get("g_stresses"))
        if not rows_in:
            continue
        rows: list[list[str]] = []
        for g in rows_in:
            change = _num(g.get("change")) or 0.0
            what = STRESS_WORDS.get(str(g.get("stress")), _str(g.get("label")) or "")
            figure, _, status = irr_words(g.get("project_irr"))
            eq = _rec(g.get("equity_irr"))
            rows.append(
                [
                    f"{what} {'+' if change > 0 else ''}{_pct(change, 0)}",
                    _pct(_rec(g.get("project_irr")).get("real"))
                    if status in ("unique", "one_found")
                    else figure,
                    _fmt(g.get("project_irr_points"), 1),
                    _fmt(g.get("published_points"), 1),
                    _fmt(g.get("npv_change_usd")),
                    _fmt(g.get("dscr_min"), 2)
                    if _num(g.get("dscr_min")) is not None
                    else "no loan",
                    _pct(eq.get("real"))
                    if _num(eq.get("real")) is not None
                    else "no equity at risk",
                ]
            )
        note = _str(col.get("g_note"))
        out.append(
            doc.table(
                [
                    "stress",
                    "project IRR, real",
                    "change, points",
                    "published, points",
                    "NPV at the WACC, change (USD)",
                    "lowest DSCR",
                    "equity IRR, real",
                ],
                rows,
                f"G, at {words}: what breaks it, each stress on its own, on the stored design "
                "with no re-dispatch. The published points are CrossBoundary's ±25% case on "
                "another portfolio: a guide, not like for like." + (f" {note}" if note else ""),
                f"the Bankability answer, investor lens (D); published points "
                f"{_str(published.get('source')) or 'CrossBoundary 2020'} (P)",
                cls="small",
                num_cols=(2, 3, 4, 5),
            )
        )
    return out


def country(
    doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]], ans: Mapping[str, Any]
) -> list[str]:
    """H: the country's rules, and the cover the grid's arrival compensation gives the loan."""
    from gisele.api import report as rp

    out: list[str] = []
    c = _rec(ans.get("country"))
    name = _str(c.get("country"))
    lines = []
    for _, words, col in shown:
        h = _rec(col.get("h_arrival_cover"))
        line = (
            "Cover of the arrival compensation over the loan: lowest "
            f"{_fmt(h.get('min_cover_sales'), 1)} on sales, "
            f"{_fmt(h.get('min_cover_ebitda'), 1)} on EBITDA."
            if h.get("status") == "computed"
            else "No loan to cover, so the arrival compensation's cover does not apply."
        )
        if _str(h.get("small_loan_note")):
            line += f" {h['small_loan_note']}."
        if h.get("applies") is False:
            line += " The compensation rule is Mozambique's; this site is elsewhere."
        lines.append(f"At {words}: {line}")
    out.append(
        rp.para(
            f"H. The rules of the country{', ' + name if name else ''}: how the tariff is set and "
            "reviewed, and what the grid's arrival pays. " + " ".join(lines)
        )
    )
    rules = _list(c.get("rules"))
    if rules:
        out.append(
            doc.table(
                ["topic", "rule", "source"],
                [
                    [
                        _str(r.get("topic")) or "",
                        _str(r.get("rule")) or "",
                        _str(r.get("source")) or "",
                    ]
                    for r in rules
                ],
                "H. The country's rules for a mini-grid's tariff, its review and the grid's "
                "arrival, each with its source.",
                "the Bankability answer's country rules (R)",
                cls="small",
            )
        )
    for _, words, col in shown:
        h = _rec(col.get("h_arrival_cover"))
        years = _list(h.get("years"))
        if h.get("status") != "computed" or not years:
            continue
        out.append(
            doc.table(
                ["year", "book value (USD)", "loan (USD)", "cover, sales", "cover, EBITDA"],
                [
                    [
                        _fmt(y.get("year")),
                        _fmt(y.get("book_value_usd")),
                        _fmt(y.get("debt_usd")),
                        _fmt(y.get("cover_sales"), 2),
                        _fmt(y.get("cover_ebitda"), 2),
                    ]
                    for y in years
                ],
                f"H, at {words}: the arrival compensation's cover of the loan's balance, by year. "
                + (_str(h.get("rule")) or ""),
                "the Bankability answer, investor lens (D)",
                cls="small",
                num_cols=(0, 1, 2, 3, 4),
            )
        )
    first = next((_rec(col.get("h_arrival_cover")) for _, _, col in shown), {})
    art = _rec(first.get("article"))
    notes = [
        _str(first.get("reading")),
        _str(first.get("loan_basis")),
        _str(first.get("book_value_owner")),
        _str(art.get("citation")),
    ]
    for n in notes:
        if n:
            out.append(f"<p class='note'>{rp.esc(n[0].upper() + n[1:])}.</p>")
    not_assessed = [str(x) for x in c.get("not_assessed") or []]
    if not_assessed:
        out.append(rp.para("What Bankability does not assess: " + ", ".join(not_assessed) + "."))
    return out


def by_year(doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]]) -> list[str]:
    """C by year, the page's chart and table: the operating cost recovery and margin of each
    column, its ARPU, and where a loan is drawn its DSCR and debt to EBITDA."""
    from gisele.api import report_figs as figs

    cols = [
        (words, _rec(col.get("c_operating")), _rec(_rec(col.get("d_debt")).get("cover")))
        for _, words, col in shown
    ]
    cols = [
        x
        for x in cols
        if isinstance(x[1].get("recovery_by_year"), list) and x[1]["recovery_by_year"]
    ]
    if not cols:
        return []
    colors = ((figs.C_DARK, figs.C_ORANGE), (figs.C_GREEN, figs.C_RED))
    series = []
    for (words, c, _), (c1, c2) in zip(cols, colors, strict=False):
        # a year with no figure stays a gap in its place, as the page keeps it
        rec5 = [_gap(v) for v in c["recovery_by_year"]]
        margin = [_gap(v) for v in c.get("margin_by_year") or []]
        series.append((f"recovery, {words}", list(range(1, len(rec5) + 1)), rec5, c1, "-"))
        series.append((f"margin, {words}", list(range(1, len(margin) + 1)), margin, c2, "--"))
    figure = doc.figure(
        years_chart(series),
        "C by year: operating cost recovery (1.0 covers the running costs) and the operating "
        "margin, at each tariff.",
        "the Bankability answer, investor lens (D)",
    )
    head = ["year"]
    for words, _, cover in cols:
        head += [f"recovery, {words}", f"margin, {words}", f"ARPU (USD a month), {words}"]
        if cover.get("drawn") is True:
            head += [f"DSCR, {words}", f"debt/EBITDA, {words}"]
    n = max(len(c["recovery_by_year"]) for _, c, _ in cols)
    rows: list[list[str]] = []
    for i in range(n):
        r = [str(i + 1)]
        for _, c, cover in cols:
            rec5 = c.get("recovery_by_year") or []
            margin = c.get("margin_by_year") or []
            arpu = c.get("arpu_by_year") or []
            r += [
                _fmt(rec5[i], 2) if i < len(rec5) else NA,
                _pct(margin[i], 0) if i < len(margin) else NA,
                _fmt(arpu[i], 2) if i < len(arpu) else NA,
            ]
            if cover.get("drawn") is True:
                dscr = cover.get("dscr_by_year") or []
                de = cover.get("debt_to_ebitda_by_year") or []
                r += [
                    _fmt(dscr[i + 1], 2)
                    if i + 1 < len(dscr) and _num(dscr[i + 1]) is not None
                    else NA,
                    _fmt(de[i + 1], 2) if i + 1 < len(de) and _num(de[i + 1]) is not None else NA,
                ]
        rows.append(r)
    table = doc.table(
        head,
        rows,
        "C and D by year, at each tariff: the operating cost recovery, the operating margin and "
        "the ARPU, and where a loan is drawn, its DSCR and debt to EBITDA.",
        "the Bankability answer, investor lens (D)",
        cls="small",
        num_cols=tuple(range(0, len(head))),
    )
    return [figure, table]


def years_chart(
    series: Sequence[tuple[str, Sequence[int], Sequence[float], str, str]],
) -> tuple[str, tuple[list[str], list[list[Any]]]]:
    """C by year as the page draws it, the legend under the plot so it hides no line, and the
    numbers for the screen's CSV."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    from gisele.api import report_figs as figs

    fig, ax = plt.subplots(figsize=(6.4, 2.6))
    for label, years, vals, color, style in series:
        ax.plot(years, vals, color=color, ls=style, lw=1.6, label=label)
    ax.axhline(1.0, color="#9a9a9a", lw=0.8, ls=":")
    ax.axhline(0.0, color="#6b6b6b", lw=0.6)
    ax.set_xlabel("project year")
    ax.set_ylabel("ratio")
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=2, fontsize=7)
    rows = [
        [label, y, v if v == v else None]  # a gap is an empty cell, never "nan"
        for label, years, vals, _, _ in series
        for y, v in zip(years, vals, strict=False)
    ]
    return figs.svg(fig), (["series", "year", "ratio"], rows)


def what_it_rests_on(
    doc: Doc, shown: Sequence[tuple[str, str, Mapping[str, Any]]], ans: Mapping[str, Any]
) -> list[str]:
    """What the figures rest on: the placeholders, what no public source gives, the rates and the
    benchmarks, each with its source. Bankability's own assumptions table stays on the page and in
    the methods record (the register leaves the report)."""
    from gisele.api import report as rp

    out: list[str] = []
    assumptions = _rec(ans.get("assumptions"))
    placeholders = [
        k.replace("_", " ") for k, v in assumptions.items() if _rec(v).get("tag") == "default"
    ]
    line = (
        "Bankability's assumptions, each with its value, tag and source, are on the Business "
        f"model's Bankability page and in the methods record ({METHODS})."
    )
    if placeholders:
        line += f" Its placeholders (D), defaults with no source yet: {', '.join(placeholders)}."
    out.append(rp.para(line))
    gaps = _list(ans.get("gaps"))
    if gaps:
        out.append(
            doc.table(
                ["not sourced", "used instead"],
                [[_str(g.get("missing")) or "", _str(g.get("used")) or ""] for g in gaps],
                "What no public source gives, and what Bankability uses in its place.",
                "the Bankability answer (D)",
                cls="small",
            )
        )
    rates = _list(shown[0][2].get("rates")) if shown else []
    if rates:
        out.append(
            doc.table(
                ["rate", "value", "currency", "real equivalent", "source"],
                [
                    [
                        _str(r.get("rate")) or "",
                        _pct(r.get("value")),
                        _str(r.get("currency")) or "",
                        _pct(r.get("real_equivalent"))
                        if _num(r.get("real_equivalent")) is not None
                        else _pct(r.get("value")),
                        _str(r.get("source")) or "",
                    ]
                    for r in rates
                ],
                "The rates beside the figures: the loan's, the run's cost of capital, and the "
                "country's lending rates for comparison.",
                "the Bankability answer's rates (D; R)",
                cls="small",
                num_cols=(1, 3),
            )
        )
    benches = [_rec(b) for b in _rec(ans.get("benchmarks")).values() if _str(_rec(b).get("label"))]
    if benches:
        out.append(
            doc.table(
                ["benchmark", "value", "source"],
                [
                    [_str(b.get("label")) or "", benchmark_value(b), _str(b.get("source")) or ""]
                    for b in benches
                ],
                "The benchmarks each figure is read against, each with its source.",
                "the Bankability answer's benchmarks (R)",
                cls="small",
                num_cols=(1,),
            )
        )
    carbon = _rec(shown[0][2].get("carbon")) if shown else {}
    if _str(carbon.get("note")):
        out.append(
            rp.para(
                "Carbon credits, optional and in no figure here: about "
                f"{_usd(carbon.get('usd_per_connection_year'), 2)} per connection a year; "
                f"{carbon['note']}."
            )
        )
    notes = [
        str(n) for n in ans.get("notes") or [] if not str(n).lower().startswith("after a grant")
    ]
    if notes:
        out.append("<ul class='note'>" + "".join(f"<li>{rp.esc(n)}</li>" for n in notes) + "</ul>")
    return out


# ------------------------------------------------------------------ the other lens's copies (v8)

# v8 puts both lenses' copies of C01, T03, C17, C20, T20, T06, C08, T30 and T31 in each edition:
# the edition's own lens's, as the sections draw it, then the other lens's, drawn by the same
# section code on that lens's stored outputs and engine, its labels numbered in this document
OTHER_LENS_WORDS = {
    "planner": "The planner's view (public lens)",
    "investor": "The investor's view (private lens)",
}
OTHER_OF = "other_lens_of"
NOT_DRAWN = (
    "The {lens}'s view is not drawn here: that lens has no re-cost on this report's engine, "
    "and one report keeps to one engine."
)
# the caption words that find each copy's parts in its section, by copy: a test holds that each
# still finds a part on a full run, so a reworded caption fails loudly
OTHER_LENS_KEEP: dict[str, tuple[str, ...]] = {
    "grid comparison": (
        "Cost per connection of the grid and of the mini-grid",
        "Present cost of each option",
    ),
    "costs": ("Capital cost by component.",),
    "cash flow": ("Cash flow over the project life", "Operating models compared."),
    "business cases": (
        "Business case per activity",
        "Each machine case",
        "Services, the dryer and anchors",
        "bill in year",
    ),
}
_LABEL = re.compile(r"<b>(Figure|Table) (\d+)\.</b> ")


def _other(d: RunData) -> str | None:
    """The other lens of an edition, or None: a lens with no other, or a copy itself."""
    if d.lens not in ("planner", "investor") or OTHER_OF in d.cache:
        return None
    return "investor" if d.lens == "planner" else "planner"


def _left_out(d: RunData, other: str) -> bool:
    """One engine a report: on MicroGridsPy's sizing, a lens without its own re-cost is left out,
    never read from the preview, as the side-by-side leaves it out."""
    import json

    from gisele.api import engine as eng

    params = d.run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    return d.engine == "mgpy" and eng.engine_of(d.stored_read or d.read, other, params) != "mgpy"


def other_lens_left_out(d: RunData) -> str | None:
    """The one line printed in a copy's place where one engine a report leaves the other lens out.
    Not a hole: the report is still kept."""
    other = _other(d)
    if other is None or not _left_out(d, other):
        return None
    return NOT_DRAWN.format(lens=other)


def other_lens_data(d: RunData) -> RunData | None:
    """The same run under the other lens, on this edition's engine (`_left_out` says where
    that lens is left out instead). Every other input of the document is as it is."""
    from gisele.api import report as rp

    other = _other(d)
    if other is None or _left_out(d, other):
        return None
    stored = d.stored_read or d.read
    o = rp.RunData(
        run=d.run,
        site=d.site,
        read=stored,
        file=d.stored_file or d.file,
        engine=d.engine,
        layer=d.layer,
        lens=other,
        border=d.border,
        grid=d.grid,
        water=d.water,
        district_roads=d.district_roads,
        verdict=d.verdict,
        hist=d.hist,
        datasets=d.datasets,
        assumptions=d.assumptions,
        generated=d.generated,
        distributed=d.distributed,
        views=d.views,
        indexes=d.indexes,
        v2_country=d.v2_country,
    )
    # the copy is drawn once: its own sections never draw the edition's lens back
    o.cache[OTHER_OF] = d.lens
    return o


def _borrow(doc: Doc, scratch: Doc, parts: Sequence[str], words: str) -> list[str]:
    """Parts drawn on a scratch document, numbered in this one: each figure's and table's
    label takes this document's next number, its caption opens with the lens, and its
    source joins Annex B's list under the new label."""
    from gisele.api import report as rp

    out = []
    for part in parts:

        def renumber(m: re.Match[str]) -> str:
            kind, n = m.group(1), int(m.group(2))
            if kind == "Figure":
                doc.figs += 1
                new = doc.figs
            else:
                doc.tabs += 1
                new = doc.tabs
            src = next((x for x in scratch.sources if x[0] == f"{kind} {n}"), None)
            if src is not None:
                doc.sources.append((f"{kind} {new}", f"{words}: {src[1]}", src[2]))
            return f"<b>{kind} {new}.</b> {rp.esc(words)}: "

        out.append(_LABEL.sub(renumber, part))
    return out


def _other_lens(
    doc: Doc,
    d: RunData,
    draw: Callable[[Doc, RunData], list[str]],
    keep: Sequence[str],
    name: str | None = None,
) -> list[str]:
    """The other lens's copies of the parts whose text holds one of `keep`, drawn by the same
    code the section uses. A failure leaves them out and notes a hole, never failing the
    section that holds the edition's own copies."""
    from gisele.api import report as rp
    from gisele.api import report_cache

    scratch = rp.Doc()
    try:
        # the lens, its engine and the left-out line inside the guard too: a failure in any of them
        # costs only the copies, never the section
        o = other_lens_data(d)
        if o is None:
            # left out under one engine a report: said in one line in the copy's place, never
            # silently
            line = other_lens_left_out(d)
            other = _other(d)
            if line is None or other is None:
                return []
            return [f"<h4>{rp.esc(OTHER_LENS_WORDS[other])}</h4>", rp.para(line)]
        body = draw(scratch, o)
    except Exception as exc:
        report_cache.note_hole(f"other lens's {name or draw.__name__}: {type(exc).__name__}")
        return []
    parts = [p for p in body if any(k in p for k in keep)]
    if not parts:
        return []
    words = OTHER_LENS_WORDS[o.lens]
    return [f"<h4>{rp.esc(words)}</h4>", *_borrow(doc, scratch, parts, words)]


def other_lens_alternatives(doc: Doc, d: RunData) -> list[str]:
    """C01 and T03 under the other lens: the grid against the mini-grid by distance, and the
    present cost of each option, on that lens's block 9."""
    from gisele.api import report as rp

    def draw(scratch: Doc, o: RunData) -> list[str]:
        return rp.grid_offgrid(scratch, o).body

    return _other_lens(doc, d, draw, OTHER_LENS_KEEP["grid comparison"], "grid comparison")


def other_lens_costs(doc: Doc, d: RunData) -> list[str]:
    """C17 under the other lens: the capital cost by component, on that lens's block 8."""
    from gisele.api import report as rp

    def draw(scratch: Doc, o: RunData) -> list[str]:
        return rp.costs(scratch, o).body

    return _other_lens(doc, d, draw, OTHER_LENS_KEEP["costs"], "costs")


def other_lens_cash(doc: Doc, d: RunData) -> list[str]:
    """C20 and T20 under the other lens: the cash flow over the project life and the operating
    models, on that lens's block 9."""
    from gisele.api import report as rp

    def draw(scratch: Doc, o: RunData) -> list[str]:
        return rp.business(scratch, o).body

    return _other_lens(doc, d, draw, OTHER_LENS_KEEP["cash flow"], "cash flow")


def other_lens_business_cases(doc: Doc, d: RunData) -> list[str]:
    """T06, C08, T30 and T31 under the other lens: the business cases, each machine's margin,
    the services and each activity's bill, at the tariff that lens's block 9 bills at."""
    from gisele.api import report as rp

    def draw(scratch: Doc, o: RunData) -> list[str]:
        return rp.business_cases(scratch, o) + machine_margins(scratch, o)

    return _other_lens(doc, d, draw, OTHER_LENS_KEEP["business cases"], "business cases")
