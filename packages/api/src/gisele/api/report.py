"""Report v2 (block 12): a pre-feasibility study, not a dump of the outputs.

Twelve sections and three annexes. Every figure and table is numbered with a one-line
caption. The body carries no per-number sources or tags: tables show quantity and value
only, and all sourcing sits in Annex A (the assumptions register, with tags and sources)
and Annex B (sources and dataset versions). Full provenance stays in the stored run and
in the page's info buttons. Everything is drawn from the stored run and the tool's own layers: nothing
is recomputed. A section whose block has no data says "not computed in this run" in a
box, never an empty table. The same HTML is the page, the download and the PDF
(WeasyPrint).
"""

from __future__ import annotations

import csv
import html
import io
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely

from gisele.api import (
    report_annexes,
    report_appliances,
    report_evidence_maps,
    report_finance,
    report_scenarios,
    report_template,
    report_v8,
    report_v8_rows,
    rwi_credit,
)
from gisele.api import report_figs as figs
from gisele.api import report_maps as maps
from gisele.api import step_versions as sv
from gisele.api.affordability import BEFORE_GRANT, SHORTFALL_LABEL, per_connection
from gisele.api.compare import solar_of
from gisele.api.registry import site_name
from gisele.core.bankability import minimum_cover_words
from gisele.core.block4.productive import LEVER2_NOTE, LEVER2_SCENARIO
from gisele.core.block6.hydro_supply import PROVISIONAL as HYDRO_PROVISIONAL
from gisele.core.lattice import CELL_M, cell_grid
from gisele.core.lattice import Grid as Grid  # re-exported: the report's tests read it here
from gisele.core.lattice import lattice_line as lattice_line

REPORT_VERSION = "report/20"
# block 8's access track: its row in the headline cost table, and the note block 8 writes when the
# track is not priced
ACCESS_ROW = "Access track from the nearest mapped road"
UNPRICED_TRACK = "access track not priced: "

Reader = Callable[[str], dict[str, Any] | None]
FileReader = Callable[[str, str], bytes | None]
LayerReader = Callable[[str, str], dict[str, Any] | None]

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

# human labels for the codes a run stores (no raw enum anywhere in the report)
LABELS = {
    "planner": "planner (public lens)",
    "investor": "investor (private lens)",
    "public": "public utility",
    "community": "community cooperative",
    "private_local": "private, local operator",
    "private_portfolio": "private, portfolio developer",
    "draw": "drawn on the map",
    "upload": "uploaded file",
    "search": "searched place outline",
    "point_radius": "circle around a point",
    "point_cluster": "settlement around a point",
    "dre_atlas": "DRE Atlas settlement",
    "cost_reflective": "cost-reflective",
    "fixed_offer": "fixed offer",
    "not_viable": "not viable without subsidy",
    "needs_operating_subsidy": "needs an operating subsidy",
    "viable": "viable",
    "mini-grid": "mini-grid",
    "grid": "grid extension",
    "shs": "solar home systems",
    "measured": "M",
    "proxy": "P",
    "default": "D",
    "user": "U",
    "reference": "R",
    "rural": "rural",
    "generation_storage": "Generation and storage",
    "site": "Power house and site",
    "network": "Distribution network",
    "connections": "Connections",
    "soft": "Soft costs",
    "taxes": "Taxes and duties",
    "residential_public_kw": "households and public facilities",
    "productive_kw": "productive users",
    "existing_untyped": "existing, type not identified",
    "not_assessed": "not assessed",
    "field": "field check",
    "review": "review (a referral, not a severity)",
    "existing_typed": "existing, type identified",
}
TAG_LETTER = {"measured": "M", "proxy": "P", "default": "D", "user": "U", "reference": "R"}
# the run's supply engine as Annex C names it
ENGINES = {
    "preview": "preview LP",
    "mgpy": "MicroGridsPy",
    "preview_only": "preview LP, MicroGridsPy off (a batch run)",
}
SMOD = {
    30: "urban centre",
    23: "dense urban cluster",
    22: "semi-dense urban cluster",
    21: "suburban or peri-urban",
    13: "rural cluster",
    12: "low-density rural",
    11: "very low-density rural",
    10: "water",
}
# the Study options board's view rows: lines the report draws from what every run already computes,
# never a figure of the run. The regulated tariff line is on unless a request asks it off, the P10
# to P90 band off.
VIEWS = ("range", "regulator", "local")
DEFAULT_VIEWS = frozenset({"regulator"})


def views_of(arg: str | None) -> frozenset[str]:
    """The view rows a request names ("range,regulator", "" for none); the defaults when
    it names none."""
    if arg is None:
        return DEFAULT_VIEWS
    return frozenset(v for v in (x.strip() for x in arg.split(",")) if v in VIEWS)


def human(v: Any) -> str:
    if v is None:
        return "not set"
    if isinstance(v, bool):
        return "yes" if v else "no"
    s = str(v)
    if s in LABELS:
        return LABELS[s]
    return s.replace("_", " ")


def esc(s: Any) -> str:
    return html.escape(str(s))


def num(o: Any, *path: str) -> float | None:
    cur = o
    for k in path:
        if not isinstance(cur, Mapping):
            return None
        cur = cur.get(k)
    if isinstance(cur, Mapping):
        cur = cur.get("value")
    if isinstance(cur, bool) or not isinstance(cur, int | float):
        return None
    return float(cur) if math.isfinite(float(cur)) else None


def tag_of(o: Any, *path: str) -> str:
    cur = o
    for k in path:
        cur = cur.get(k) if isinstance(cur, Mapping) else None
    t = cur.get("tag") if isinstance(cur, Mapping) else None
    return TAG_LETTER.get(str(t), "D")


def usd(x: float | None, digits: int = 0) -> str:
    if x is None:
        return "n/a"
    return f"USD {x:,.{digits}f}"


def tariff(x: float | None) -> str:
    return "n/a" if x is None else f"{x:,.2f} USD/kWh"


def not_converged(h: dict[str, Any]) -> str:
    """The flag beside a cost-reflective tariff whose solve ran out of passes. The residual can be
    far below a thousandth, so it keeps two significant digits."""
    if h.get("cost_reflective_converged") is not False:
        return ""
    r = h.get("cost_reflective_residual")
    return f" (not converged, residual {'unknown' if r is None else f'{r:.2g} USD/kWh'})"


def n0(x: float | None, unit: str = "") -> str:
    if x is None:
        return "n/a"
    s = f"{x:,.0f}" if abs(x) >= 100 or float(x).is_integer() else f"{x:,.1f}"
    return f"{s} {unit}".strip()


def count(x: float | None) -> str:
    """A count of whole things, connections or households, rounded half up as the app shows it: a
    P50 over an even number of draws can end in .5, which Python's formatting would round half to
    even (184.5 to 184, where the app shows 185)."""
    return "n/a" if x is None else f"{math.floor(x + 0.5):,}"


def pct(x: float | None, digits: int = 0) -> str:
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def everyone_line(b3: Mapping[str, Any]) -> str | None:
    """While "Everyone connects from year N" is on, its notice and who would choose to connect at
    the offer beside it (reported, never enforced), as Demand and Supply show them; None while it is
    off."""
    bundles = b3.get("bundles") or {}
    central: Any = bundles.get("central") or next(iter(bundles.values()), {})
    e = central.get("everyone_connects") if isinstance(central, Mapping) else None
    c = central.get("connection_override") if isinstance(central, Mapping) else None
    if not e and not c:
        return None
    prefix = (
        f"{c['notice']} The chosen share is {pct(num(c, 'share'))}"
        + (f" until year {int(e['from_year'])}. " if e else ". ")
        + (
            f"Left to choose at this offer, {pct(num(c, 'would_connect_share'))} would connect. "
            if not e
            else ""
        )
        if c
        else ""
    )
    return prefix + (
        (
            f"{e['notice']} Left to choose at this offer, {count(num(e, 'would_connect'))} "
            f"households would connect ({pct(num(e, 'would_connect_share'))}); the system is "
            f"sized for every household from year {int(e['from_year'])}."
        )
        if e
        else ""
    )


# ------------------------------------------------------------------ the document


# a chart's numbers (columns, rows); Doc's own `figs` counter hides the module name inside it
FigureData = figs.Table


@dataclass
class Doc:
    figs: int = 0
    tabs: int = 0
    # (label, caption, source) of every figure and table: Annex B lists them, the HTML
    # page shows each behind an info button, the printed body never does
    sources: list[tuple[str, str, str]] = field(default_factory=list)

    def info(self, source: str) -> str:
        return f"<button class='info' type='button' title='{esc(source)}' aria-label='source: {esc(source)}'>i</button>"

    def figure(
        self,
        body: str | tuple[str, FigureData | None],
        caption: str,
        source: str,
        wide: bool = False,
        map_spec: Mapping[str, Any] | None = None,
        curve_spec: Mapping[str, Any] | None = None,
        dispatch_spec: Mapping[str, Any] | None = None,
        years_spec: Mapping[str, Any] | None = None,
    ) -> str:
        """`body` is the drawing, or the drawing and its numbers as `figs.plot` gives them: the
        numbers ride on the figure as CSV for the screen's download button, and print never sees
        them (`render_pdf`). A map carries `map_spec`, what the screen draws again to pan and zoom
        (item a, `report_maps`), which print never sees either. The affordability curve carries
        `curve_spec`, the stored points the screen's tariff slider steps through (item c,
        `curve_attr`), and the dispatch day carries `dispatch_spec`, the design year's 8,760 hours
        the screen's picker draws, and the first figure of the site's history `years_spec`,
        what the screen's year slider steps through."""
        body, data = body if isinstance(body, tuple) else (body, None)
        self.figs += 1
        self.sources.append((f"Figure {self.figs}", caption, source))
        cls = "fig wide" if wide else "fig"
        csv_attr = f" data-csv='{esc(to_csv(data))}'" if data is not None and data[1] else ""
        csv_attr += maps.attr(map_spec) + curve_attr(curve_spec) + dispatch_attr(dispatch_spec)
        csv_attr += json_attr("years", years_spec)
        return (
            f"<figure class='{cls}'{csv_attr}>{body}<figcaption><b>Figure {self.figs}.</b> "
            f"{esc(caption)}{self.info(source)}</figcaption></figure>"
        )

    def table(
        self,
        columns: Sequence[str],
        rows: Sequence[Sequence[Any]],
        caption: str,
        source: str,
        cls: str = "",
        num_cols: Sequence[int] = (),
        tags: Sequence[str] = (),
    ) -> str:
        """`tags`, one per row, mark each row with its value's tag for the screen's switch
        (report_interactive); print shows them nowhere. A table that passes none and whose source
        names one tag, "(D)" say, carries that tag on every row (the body tables carry their values'
        tags, so the switch marks every desk-based number)."""
        one = source_tag(source)
        if not tags and one:
            tags = [one] * len(rows)
        self.tabs += 1
        if not cls.startswith("annex"):
            self.sources.append((f"Table {self.tabs}", caption, source))
        head = "".join(f"<th>{esc(c)}</th>" for c in columns)
        body = "".join(
            (f"<tr data-tag='{tags[k]}'>" if k < len(tags) else "<tr>")
            + "".join(
                f"<td class='{'n' if i in num_cols else ''}'>{esc(c) if not str(c).startswith('<') else c}</td>"
                for i, c in enumerate(r)
            )
            + "</tr>"
            for k, r in enumerate(rows)
        )
        return (
            f"<table class='{cls}'><caption><b>Table {self.tabs}.</b> {esc(caption)}"
            f"{'' if cls.startswith('annex') else self.info(source)}</caption>"
            f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        )


_GROUP = re.compile(r"\(([^()]*)\)")
_TAG_IN = re.compile(r"(?:^|[;,]\s*)(M|P|D|U|R)(?=\s*(?::|;|,|$))")


def source_tag(source: str) -> str | None:
    """The one tag a table's source names, as "(D)" or "(D: trigger rules)", or None where
    it names none, or more than one ("(P: found; D: type loads)"): then each row's tag
    must be given."""
    found = {t for g in _GROUP.findall(source) for t in _TAG_IN.findall(g.strip())}
    return next(iter(found)) if len(found) == 1 else None


def to_csv(table: FigureData) -> str:
    """A table as CSV: whole numbers as they are, others to ten significant digits, a
    negative zero as zero and a missing number as an empty cell."""

    def cell(v: Any) -> Any:
        if isinstance(v, bool) or not isinstance(v, float | np.floating):
            return v
        return f"{float(v) + 0.0:.10g}" if math.isfinite(v) else ""

    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(table[0])
    w.writerows([cell(v) for v in row] for row in table[1])
    return out.getvalue()


def short(v: Any, n: int) -> str:
    """A value or source cut to one line of the annex (the full text is in the run)."""
    if isinstance(v, float):
        t = f"{v:,.4g}"
    elif isinstance(v, list | dict):
        t = json.dumps(v, separators=(", ", ": "))
    else:
        t = str(v)
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def missing(what: str, attrs: str = "") -> str:
    """`attrs` is screen-only data riding on the note, which print and the zip's copy drop
    (`TAG_ATTR`, `MAP_ATTR`)."""
    return f"<div class='missing'{attrs}>Not computed in this run: {esc(what)}.</div>"


def para(text: str) -> str:
    return f"<p>{esc(text)}</p>"


@dataclass
class Section:
    id: str
    title: str
    question: str
    body: list[str] = field(default_factory=list)
    lead: str = ""
    page_break: bool = True
    scope: str = ""
    # v8's pages a section's body starts, by the body's index, where a mark inside the body
    # would change bytes a test holds (the grid section's, `test_shs_eligibility`)
    starts: dict[int, str] = field(default_factory=dict)

    def html(self) -> str:
        cls = "section" + (" pb" if self.page_break else "")
        lead = f"<p class='lead'>{esc(self.lead)}</p>" if self.lead else ""
        scope = f"<p class='scope'>{esc(self.scope)}</p>" if self.scope else ""
        return (
            f"<section id='{self.id}' class='{cls}'><div class='eyebrow'>GISEle-L / Study evidence</div><h2>{esc(self.title)}</h2>"
            f"<p class='q'>{esc(self.question)}</p>{lead}{scope}{''.join(self.body)}</section>"
        )


# ------------------------------------------------------------------ run data


@dataclass
class RunData:
    run: Mapping[str, Any]
    site: Mapping[str, Any]  # the registry row: site_card, geom
    read: Reader
    file: FileReader
    layer: LayerReader
    lens: str
    border: Any = None
    grid: Sequence[tuple[Any, str]] = ()  # (geometry, "hv" | "mv" | "mv_model")
    water: Sequence[Any] = ()
    district_roads: Sequence[Any] = ()
    verdict: Mapping[str, Any] = field(default_factory=dict)
    hist: Mapping[str, Any] | None = None
    datasets: Sequence[Mapping[str, Any]] = ()
    assumptions: Sequence[Mapping[str, Any]] = ()
    fieldplan: Mapping[str, Any] | None = None
    risks: Mapping[str, Any] | None = None
    generated: str = ""
    cache: dict[str, Any] = field(default_factory=dict)
    # the one engine every section reads: MicroGridsPy's re-cost of the verdict's point once it is
    # in for the lens, else the preview (gisele.api.engine); found from the run when not given
    engine: str = ""
    # a copy to hand out, the portfolio zip's: households only as aggregate cells, facilities and
    # businesses by building, no individual home on a map
    distributed: bool = False
    # the Study options board's view rows the reader has on
    views: frozenset[str] = DEFAULT_VIEWS
    # Keeps a map the report drew from the run's stored layers beside the run (step, name, bytes),
    # so a later report reads it and nothing is drawn twice; None keeps nothing
    keep: Callable[[str, str, bytes], None] | None = field(default=None, repr=False)
    # v8's P01: the country's atlas settlements with their index, as `rwi_map.national` reads them
    national_rwi: Callable[[], Mapping[str, Any] | None] | None = field(default=None, repr=False)
    # A run's stored file read straight from the store (step, name), for the maps' bands and kept
    # images, which stay out of the report's read cache; None reads through `file`
    raw: FileReader | None = field(default=None, repr=False)
    # each stored step's `output_sha256` as the registry records it, so a kept map names the outputs
    # it was drawn from; empty where none are known
    digests: Mapping[str, str] = field(default_factory=dict, repr=False)
    # the run's outputs as stored, before the engine's swap: on MicroGridsPy's re-cost the preview's
    # search across tariffs, which the screen's tariff slider reads, and the loop's figures at the
    # affordable tariff, the report's headline
    stored_read: Reader | None = field(default=None, repr=False)
    # and its files as stored: on MicroGridsPy's re-cost the preview's 8,760-hour dispatch, which
    # the screen's day and week picker reads
    stored_file: FileReader | None = field(default=None, repr=False)
    # each stored step's index beside its output (`step_versions.read_indexes`), read for Annex C's
    # table of versions; None without a store
    indexes: sv.Indexes | None = field(default=None, repr=False)
    # the stored steps the report read, an output, a file or a layer of each, as it reads
    steps_read: set[str] = field(default_factory=set, repr=False)
    # the productive use v2 datasets cut for the site's country in productive use v2's own
    # catalogue, read at report time (`v2_country`); Annex B's ranking table lists them
    v2_country: Sequence[str] = ()
    # the site's settlement placed in its district, province and country, `/ranks`'s first part as
    # the report reads it: the reading guide's comparisons; None unread
    ranks: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        from gisele.api import engine as eng

        self._record()
        params = self.run.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        engine = self.engine if self.engine in ("mgpy", "preview") else None
        if engine is None:
            engine = eng.engine_of(self.read, self.lens, params)
        self.engine = engine
        if self.stored_read is None:
            self.stored_read = self.read
        if self.stored_file is None:
            self.stored_file = self.file
        self.read, self.file = eng.reader(
            self.read, self.file, "mgpy" if engine == "mgpy" else "preview", params
        )
        from gisele.api import pv_labels

        self.read = pv_labels.reader(self.read, params.get("assumptions"))

    def _record(self) -> None:
        """The readers as given, each noting the stored step it read (`steps_read`), so
        Annex C names every step the report drew on, under the name it is stored by."""
        seen = self.steps_read

        def outputs(read: Reader) -> Reader:
            def reading(name: str) -> dict[str, Any] | None:
                out = read(name)
                if out is not None:
                    seen.add(name)
                return out

            return reading

        def files(read: FileReader) -> FileReader:
            def reading(step: str, name: str) -> bytes | None:
                out = read(step, name)
                if out is not None:
                    seen.add(step)
                return out

            return reading

        def layers(read: LayerReader) -> LayerReader:
            def reading(step: str, name: str) -> dict[str, Any] | None:
                out = read(step, name)
                if out is not None:
                    seen.add(step)
                return out

            return reading

        self.read, self.file, self.layer = outputs(self.read), files(self.file), layers(self.layer)
        if self.stored_read is not None:
            self.stored_read = outputs(self.stored_read)
        if self.stored_file is not None:
            self.stored_file = files(self.stored_file)

    @property
    def sizing(self) -> str:
        """The engine as the report names it."""
        from gisele.api.engine import ENGINE_WORDS

        return ENGINE_WORDS["mgpy" if self.engine == "mgpy" else "preview"]

    def br(self, step: str) -> dict[str, Any] | None:
        return self.read(f"{step}@{self.lens}") or self.read(step)

    def polygon(self) -> Any:
        g = self.site.get("geom")
        if isinstance(g, str):
            g = json.loads(g)
        return shapely.geometry.shape(g or {"type": "Point", "coordinates": [0.0, 0.0]})

    def buildings(self) -> list[dict[str, Any]]:
        if "buildings" not in self.cache:
            raw = self.file("block2", "buildings.parquet")
            rows: list[dict[str, Any]] = []
            if raw:
                import pyarrow.parquet as pq

                t = pq.read_table(io.BytesIO(raw))
                cols = [
                    c
                    for c in (
                        "id",
                        "class",
                        "subtype",
                        "households",
                        "served",
                        "geometry",
                        "homestead_role",
                        "homestead",
                        "meter",
                        "institution",
                        "institution_role",
                        "institution_kind",
                    )
                    if c in t.column_names
                ]
                for r in t.select(cols).to_pylist():
                    r["geom"] = (
                        shapely.from_wkb(r.pop("geometry"))
                        if r.get("geometry") is not None
                        else None
                    )
                    rows.append(r)
            self.cache["buildings"] = rows
        out: list[dict[str, Any]] = self.cache["buildings"]
        return out

    def footprints(self) -> list[Any]:
        """The footprints a map draws behind its own layer: every building, none in a distributed
        copy."""
        if self.distributed:
            return []
        return [b["geom"] for b in self.buildings() if b.get("geom") is not None]

    def focus(self) -> tuple[float, float, float, float] | None:
        """Where the buildings are, when they fill much less than the polygon (a served
        area of scattered pieces): the detailed maps zoom there, the overview does not.

        A distributed copy frames the buildings' 100 m lattice cells, never their footprints: a
        frame from the footprints' bounds keeps their midpoint, so with one home its centre could be
        read back from the map."""
        gs = [b["geom"] for b in self.buildings() if b.get("geom") is not None]
        gs = [g for g in gs if not g.is_empty]
        if not gs:
            return None
        if self.distributed:
            grid = cell_grid([(g.centroid.x, g.centroid.y) for g in gs])
            assert grid is not None
            (gx, gy, dx, dy), cells = grid
            i = [c[0] for c in cells]
            j = [c[1] for c in cells]
            x0, y0 = gx + min(i) * dx, gy + min(j) * dy
            x1, y1 = gx + (max(i) + 1) * dx, gy + (max(j) + 1) * dy
        else:
            x0, y0, x1, y1 = shapely.total_bounds(np.asarray(gs, dtype=object))
        px0, py0, px1, py1 = self.polygon().bounds
        if (x1 - x0) * (y1 - y0) >= 0.25 * (px1 - px0) * (py1 - py0):
            return None
        return (float(x0), float(y0), float(x1), float(y1))

    def geo_layer(self, step: str, name: str) -> list[tuple[Any, dict[str, Any]]]:
        fc = self.layer(step, name) or {}
        out = []
        for f in fc.get("features") or []:
            g = f.get("geometry")
            if g:
                out.append((shapely.geometry.shape(g), dict(f.get("properties") or {})))
        return out

    def roads(self) -> list[Any]:
        return [g for g, _ in self.geo_layer("block2", "roads")]

    def network(self) -> list[tuple[Any, dict[str, Any]]]:
        return self.geo_layer(f"block7@{self.lens}", "backbone") or self.geo_layer(
            "block7", "backbone"
        )

    def power_house(self) -> tuple[float, float] | None:
        ph = self.geo_layer(f"block7@{self.lens}", "power_house") or self.geo_layer(
            "block7", "power_house"
        )
        if ph:
            p = ph[0][0]
            return (p.x, p.y)
        b5 = self.read("block5") or {}
        c = b5.get("chosen") or {}
        return (float(c["lon"]), float(c["lat"])) if c.get("lon") is not None else None

    def parquet(self, step: str, name: str) -> Any:
        raw = self.file(step, name)
        if not raw:
            return None
        import pyarrow.parquet as pq

        return pq.read_table(io.BytesIO(raw))


def attribution(extra: str = "") -> str:
    base = "Buildings, roads, water: Overture Maps (ODbL, © OpenStreetMap contributors)"
    return base + (f"; {extra}" if extra else "")


# ------------------------------------------------------------------ the numbers every section shares


def loop_point(aff: Mapping[str, Any]) -> dict[str, Any]:
    """The loop's point the report's numbers stand on, as the verdict's: the smallest subsidy where
    price and uptake never meet, or where they meet, the fixed point, which searches no smallest
    subsidy. `kind` is None when the loop has neither."""
    ls = aff.get("least_subsidy") or {}
    fp = aff.get("fixed_point") or {}
    if not ls and aff.get("status") == "fixed_point" and fp:
        return {
            "kind": "fixed_point",
            "tariff": num(fp, "tariff_usd_kwh"),
            # the grant per connection and the tariff shortfall beside it
            **per_connection(fp),
            "share": num(fp, "connection_share_p50"),
            "connections": num(fp, "connections_year5"),
            "cost_reflective": num(fp, "cost_reflective_usd_kwh"),
            "cost_reflective_converged": fp.get("cost_reflective_converged"),
            "cost_reflective_residual": num(fp, "cost_reflective_residual_usd_kwh"),
        }
    return {
        "kind": "least_subsidy" if ls else None,
        "tariff": num(ls, "tariff_usd_kwh"),
        **per_connection(ls),
        "share": num(ls, "connection_share_p50"),
        "connections": num(ls, "at", "connections_year5"),
        "cost_reflective": num(ls, "cost_reflective_usd_kwh"),
        "cost_reflective_converged": ls.get("cost_reflective_converged"),
        "cost_reflective_residual": num(ls, "cost_reflective_residual_usd_kwh"),
    }


def affordable_point(d: RunData, lens: str | None = None) -> dict[str, Any]:
    """The loop's figures at the affordable tariff, the headline: the grant per connection a tariff
    households can afford needs, the tariff shortfall beside it. Read before MicroGridsPy's swap, so
    on its sizing they are the preview's. Nones for a run that stored no such point."""
    read = d.stored_read or d.read
    lens = lens or d.lens
    aff = read(f"affordability@{lens}") or read("affordability") or {}
    a = aff.get("at_affordable") or {}
    return {
        "tariff": num(a, "tariff_usd_kwh"),
        **per_connection(a),
        "connections": num(a, "connections_year5"),
    }


def demand_for_run(d: RunData) -> Mapping[str, Any]:
    bundles = (d.read("block3") or {}).get("bundles") or {}
    chosen = report_scenarios.selected(d.run.get("params"))
    if chosen:
        return dict(bundles.get(chosen) or {})
    return dict(bundles.get("central") or next(iter(bundles.values()), {}))


def payment_at(aff: Mapping[str, Any]) -> dict[str, Any] | None:
    """The monthly payment per connected household at the loop's point: the fixed point's, or the
    smallest subsidy's point; None for a run stored before it."""
    ls = aff.get("least_subsidy") or {}
    fp = aff.get("fixed_point") or {}
    src = fp if not ls and aff.get("status") == "fixed_point" and fp else (ls.get("at") or {})
    p = src.get("household_payment")
    return p if isinstance(p, dict) else None


def payment_row(lens: str, p: Mapping[str, Any]) -> tuple[str, ...]:
    """A lens's payment row: the median and P10 to P90 a month, the upfront payment on its
    own line, and the share of the site's consumption at matched quantiles."""
    m = p.get("usd_month") or {}
    up = p.get("upfront") or {}
    sh = p.get("share_of_consumption") or {}
    shares = sh.get("shares") or {}
    share = (
        f"{pct(shares.get('p50'), 1)} ({pct(shares.get('p20'), 1)} to {pct(shares.get('p80'), 1)})"
        if sh.get("available") and shares
        else "not available"
    )
    return (
        human(lens),
        tariff(num(p, "tariff_usd_kwh")),
        f"{usd(num(m, 'p50'), 2)} ({usd(num(m, 'p10'), 2)} to {usd(num(m, 'p90'), 2)})",
        usd(num(up, "upfront_usd")),
        share,
    )


def headline(d: RunData) -> dict[str, Any]:
    if "headline" in d.cache:
        out: dict[str, Any] = d.cache["headline"]
        return out
    aff = d.br("affordability") or {}
    rng = d.br("affordability_range")
    if aff and rng is not None:
        from gisele.api.affordability import with_range

        aff = with_range(aff, rng, "done")
    ls = aff.get("least_subsidy") or {}
    unb = ls.get("unbounded") or {}
    point = loop_point(aff)
    b6 = d.br("block6") or {}
    b8 = d.br("block8") or {}
    b9 = d.br("block9") or {}
    sizes = b6.get("sizes") or {}
    at_aff = affordable_point(d)
    second = per_connection(unb)
    # a study stored before the grant headline shows the tariff shortfall alone
    before = bool(at_aff["before_grant"] or point["before_grant"])
    h = {
        "kind": point["kind"],
        "tariff": point["tariff"],
        "grant": point["grant"],
        "shortfall": point["shortfall"],
        "subsidy": headline_value(point, before),
        # the headline, at the tariff households can afford; the loop's point beside it
        "affordable_tariff": at_aff["tariff"],
        "affordable_grant": at_aff["grant"],
        "affordable_shortfall": at_aff["shortfall"],
        "affordable_subsidy": headline_value(at_aff, before),
        "affordable_connections": at_aff["connections"],
        "before_grant": before,
        "share": point["share"],
        "connections": point["connections"],
        "second_tariff": num(unb, "tariff_usd_kwh"),
        "second_grant": second["grant"],
        "second_shortfall": second["shortfall"],
        "second_subsidy": headline_value(second, before),
        "second_connections": num(unb, "at", "connections_year5"),
        "bound": num(ls, "bound_usd_kwh") or num(b9, "tariffs", "affordable", "tariff_usd_kwh"),
        "cost_reflective": point["cost_reflective"],
        # a solve that ran out of passes keeps its last tariff, flagged beside it
        "cost_reflective_residual": point["cost_reflective_residual"],
        "cost_reflective_converged": point["cost_reflective_converged"],
        "ceiling": num(aff, "ceiling_usd_kwh"),
        "pv_kwp": num(sizes, "pv_kwp"),
        "battery_kwh": num(sizes, "battery_kwh_usable"),
        "genset_kw": num(sizes, "genset_kw"),
        "capex": num(b8, "headlines", "capex_total"),
        "per_connection": num(b8, "headlines", "cost_per_connection"),
        "lcos": num(b8, "headlines", "levelised_cost_of_service"),
        "lcoe_gen": num(b6, "lcoe_usd_kwh"),
        "curve": list(ls.get("curve") or []),
        "statement": aff.get("statement") or {},
        "verdict_text": (
            ((d.verdict.get("lenses") or {}).get(d.lens) or {}).get("outcome") or {}
        ).get("text"),
    }
    if h["connections"] is None:
        central = demand_for_run(d)
        h["connections"] = num(central, "connected_households")
    d.cache["headline"] = h
    return h


def headline_value(pc: Mapping[str, Any], before: bool) -> float | None:
    """The figure that heads a point: the grant per connection, or, for a study stored before the
    grant headline, the tariff shortfall, which then stands under its own label."""
    return pc.get("shortfall") if before else pc.get("grant")


# the headline figure's name in the report's words: the grant, or for a study stored before it the
# shortfall under its label
def figure_name(before: bool) -> str:
    return SHORTFALL_LABEL.removeprefix("the ") if before else "grant"


def grant_words(grant: float | None, shortfall: float | None, before: bool) -> str:
    """The figure per connection at a point, as a clause: the grant, the whole public money that
    brings the lens's NPV to zero, with the present value of the tariff shortfall on billed sales
    beside it; for a study stored before the grant, the shortfall alone, under its label."""
    # a shortfall below zero is a surplus, said as one (customers pay more than it costs)
    surplus = shortfall is not None and round(shortfall) < 0
    beside = (
        ""
        if shortfall is None
        else f" ({SHORTFALL_LABEL}: none, a surplus of {usd(-shortfall)} per connection)"
        if surplus
        else f" ({SHORTFALL_LABEL}: {usd(shortfall)} per connection)"
    )
    if before:
        if shortfall is None:
            return ""
        if surplus:
            return (
                f", with a surplus: customers would pay about {usd(-shortfall)} per connection "
                f"more than it costs, in present value ({SHORTFALL_LABEL} below zero)"
            )
        return f", with {SHORTFALL_LABEL} of {usd(shortfall)} per connection"
    if grant is None:
        return (
            f", where even a grant of all the capex leaves the net present value below zero{beside}"
        )
    if round(grant) <= 0:
        return f", with no grant needed{beside}"
    return f", with a grant of about {usd(grant)} per connection in present value{beside}"


def curve_points(h: Mapping[str, Any]) -> dict[str, tuple[float, float]]:
    pts: dict[str, tuple[float, float]] = {}
    at, sub = h.get("affordable_tariff"), h.get("affordable_subsidy")
    if at is not None and sub is not None:
        # the headline at the affordable tariff, and the smallest subsidy where the loop found it at
        # another tariff
        pts["headline"] = (float(at), float(sub))
        t, s = h.get("tariff"), h.get("subsidy")
        if t is not None and s is not None and round(float(t), 4) != round(float(at), 4):
            pts["smallest grant" if not h.get("before_grant") else "smallest"] = (
                float(t),
                float(s),
            )
    elif h.get("tariff") is not None and h.get("subsidy") is not None:
        pts["headline"] = (float(h["tariff"]), float(h["subsidy"]))
    second = (h.get("second_tariff"), h.get("second_subsidy"))
    if None not in second and second != (h.get("tariff"), h.get("subsidy")):
        pts["second line"] = (float(h["second_tariff"]), float(h["second_subsidy"]))
    return pts


# each number the tariff slider shows, with its tag: the tariff is a point of the loop's search, the
# subsidy rests on the costs and rates, take-up and the connections on block 3's draws
CURVE_TAGS = {"tariff": "D", "grant": "D", "shortfall": "D", "share": "P", "connections": "P"}
CURVE_NOTE_MGPY = (
    "MicroGridsPy sizes the verdict's point alone, so this curve is the preview's search "
    "across tariffs (block 6's LP), not MicroGridsPy's."
)


def tariff3(x: float) -> str:
    """A tariff on the slider: three decimals, so the search's close points stay apart."""
    return f"{x:,.3f} USD/kWh"


def preview_curve(d: RunData) -> list[dict[str, Any]]:
    """The preview's search across tariffs under the report's lens, as stored: the loop's
    curve with the second line's merged in, as `headline` reads it on the preview."""
    from gisele.api.affordability import with_range

    raw = d.stored_read or d.read
    aff = raw(f"affordability@{d.lens}") or raw("affordability") or {}
    rng = raw(f"affordability_range@{d.lens}") or raw("affordability_range")
    if aff and rng is not None:
        aff = with_range(aff, rng, "done")
    return list((aff.get("least_subsidy") or {}).get("curve") or [])


def curve_spec(d: RunData) -> dict[str, Any] | None:
    """The stored points the screen's tariff slider steps through, each as the report words its
    numbers, with no point between them: the tariff, the subsidy per connection, take-up (P50) and
    the connections in year 5. It starts at the report's point, the affordable tariff its numbers
    stand on, and marks the points above the affordable ceiling. On MicroGridsPy's re-cost, which
    sizes that point alone, it reads the preview's search and says so. None when the run stored no
    curve."""
    h = headline(d)
    curve, note = list(h["curve"]), ""
    if not curve and d.engine == "mgpy":
        curve, note = preview_curve(d), CURVE_NOTE_MGPY
    pts = sorted(
        (
            c
            for c in curve
            if c.get("tariff_usd_kwh") is not None
            and (
                c.get("grant_per_connection_usd") is not None
                or c.get("subsidy_pv_per_connection_usd") is not None
            )
        ),
        key=lambda c: float(c["tariff_usd_kwh"]),
    )
    if not pts:
        return None
    bound = h["bound"]
    at = h["tariff"]
    start = 0
    if at is not None:
        start = min(range(len(pts)), key=lambda k: abs(float(pts[k]["tariff_usd_kwh"]) - at))
    rows = []
    for c in pts:
        t = float(c["tariff_usd_kwh"])
        conn = num(c, "connections_year5")
        pc = per_connection(c)
        rows.append(
            {
                "tariff": tariff3(t),
                # the grant per connection, the tariff shortfall beside it; a study stored before
                # the grant has none
                "grant": "not computed (before the grant headline)"
                if pc["before_grant"]
                else usd(pc["grant"]),
                "shortfall": usd(pc["shortfall"]),
                "share": pct(num(c, "connection_share_p50"), 1),
                "connections": n0(conn) if conn is not None else "not stored",
                "above": bound is not None and t > bound + 1e-9,
            }
        )
    out: dict[str, Any] = {
        "points": rows,
        "start": start,
        "bound": tariff3(bound) if bound is not None else None,
        "tags": CURVE_TAGS,
        "lens": human(d.lens),
    }
    if note:
        out["note"] = note
    return out


def json_attr(name: str, spec: Mapping[str, Any] | None) -> str:
    """A figure's screen-only attribute: the JSON in single quotes, escaped for them and for
    markup, as a map's (`report_maps.attr`). `TAG_ATTR` takes it off before print."""
    if not spec:
        return ""
    text = json.dumps(spec, separators=(",", ":"), ensure_ascii=False)
    text = text.replace("&", "&amp;").replace("'", "&#x27;").replace("<", "&lt;")
    return f" data-{name}='{text.replace('>', '&gt;')}'"


def curve_attr(spec: Mapping[str, Any] | None) -> str:
    return json_attr("curve", spec)


def dispatch_attr(spec: Mapping[str, Any] | None) -> str:
    return json_attr("dispatch", spec)


DISPATCH_NOTE_MGPY = (
    "MicroGridsPy sizes typical days, so these hours are the preview's design year (block "
    "6's LP), not MicroGridsPy's; the printed day above is MicroGridsPy's."
)
# the parquet's columns the picker draws, as the series it names them: whole watts, the state
# of charge in thousandths of the usable capacity (`dispatch_spec`)
DISPATCH_COLUMNS = {
    "load": "load_kw",
    "pv": "pv_used_kw",
    "discharge": "battery_discharge_kw",
    "charge": "battery_charge_kw",
    "genset": "genset_kw",
    "spilled": "pv_curtailed_kw",
    "unserved": "unserved_kw",
}


def _week_starts(x: np.ndarray, best: str) -> int:
    """The day a 7-day window of `x` starts on, whole days only, with the least (`min`) or
    the most (`max`) total; the first such day on a tie."""
    days = len(x) // 24
    if days < 7:
        return 0
    per_day = x[: days * 24].reshape(days, 24).sum(axis=1)
    weeks = np.convolve(per_day, np.ones(7), mode="valid")
    return int(np.argmin(weeks) if best == "min" else np.argmax(weeks))


def dispatch_spec(d: RunData, printed_day: int | None = None) -> dict[str, Any] | None:
    """The design year's 8,760 hours of the preview's dispatch as stored (`dispatch_8760.parquet`),
    for the screen's day and week picker: each series in whole watts, the state of charge in
    thousandths of the usable battery, and the windows a reader starts from (the printed day, the
    cloudiest week, the week of the highest load and, where any load goes unserved, the week with
    the most). On MicroGridsPy's re-cost, which sizes typical days, it reads the preview's year and
    says so. None when the run stored no 8,760-hour dispatch (a run sized on typical days)."""
    rd = d.stored_file or d.file
    raw = rd(f"block6@{d.lens}", "dispatch_8760.parquet") or rd("block6", "dispatch_8760.parquet")
    if not raw:
        return None
    import pyarrow.parquet as pq

    t = pq.read_table(io.BytesIO(raw))
    names = set(t.column_names)
    if "load_kw" not in names:
        return None

    def col(name: str) -> np.ndarray:
        if name not in names:
            return np.zeros(t.num_rows)
        return np.asarray(t.column(name).to_numpy(zero_copy_only=False), dtype=float)

    series = {k: col(c) for k, c in DISPATCH_COLUMNS.items()}
    stored_b6 = (d.stored_read or d.read)(f"block6@{d.lens}") or (d.stored_read or d.read)("block6")
    cap = num((stored_b6 or {}).get("sizes") or {}, "battery_kwh_usable")
    soc = col("battery_soc_kwh")
    out: dict[str, Any] = {
        "series": {
            k: [round(float(v) * 1000) for v in a]
            for k, a in series.items()
            if k == "load" or a.any()
        },
        "year": int(num(stored_b6 or {}, "design_year") or 0),
        "tag": "D",
    }
    if cap and soc.any():
        out["series"]["soc"] = [round(1000 * float(v) / cap) for v in soc]
    pv_avail = col("pv_available_kw")
    presets = []
    if printed_day is not None:
        presets.append({"label": "the printed day", "mode": "day", "day": int(printed_day)})
    if pv_avail.any():
        presets.append(
            {"label": "the cloudiest week", "mode": "week", "day": _week_starts(pv_avail, "min")}
        )
    presets.append(
        {
            "label": "the week of the highest load",
            "mode": "week",
            "day": _week_starts(series["load"], "max"),
        }
    )
    if series["unserved"].any():
        presets.append(
            {
                "label": "the week with the most unserved",
                "mode": "week",
                "day": _week_starts(series["unserved"], "max"),
            }
        )
    out["presets"] = presets
    if d.engine == "mgpy":
        out["note"] = DISPATCH_NOTE_MGPY
    return out


def annual_energy(d: RunData, t: Any = None) -> list[tuple[int, float]]:
    """The energy blocks 3 and 4 serve each calendar year to 2035, P50 with the run's growth bundle,
    kWh: the demand growth figure's and the year slider's. Read once a document; `t` is block 4's
    load when the caller has it."""
    if "annual_energy" in d.cache:
        return list(d.cache["annual_energy"])
    if t is None:
        t = d.parquet("block4", "load_8760.parquet")
    annual: list[tuple[int, float]] = []
    if t is not None and t.num_rows:
        import pyarrow.compute as pc

        run_year = int((d.site.get("site_card") or {}).get("run_year") or 2026)
        for y in sorted(set(t.column("year").to_pylist())):
            su = t.filter(pc.equal(t["year"], y))
            annual.append(
                (
                    run_year + int(y) - 1,
                    float(
                        np.asarray(su.column("residential_public_kw").to_numpy()).sum()
                        + np.asarray(su.column("productive_kw").to_numpy()).sum()
                    ),
                )
            )
        annual = [a for a in annual if a[0] <= 2035]
    d.cache["annual_energy"] = annual
    return list(annual)


# each series the year slider reads, as the report names its source, with its tag
YEARS_SERIES = {
    "lit": ("Buildings lit by night-time light (HREA)", "P"),
    "seen": ("Twin buildings Open Buildings sees", "P"),
    "li": ("Night lights, mean DN (Li et al. harmonised)", "P"),
    "bm": ("Night lights, mean DN (Black Marble on the Li scale)", "P"),
    "ob": ("Buildings in the polygon (Open Buildings temporal)", "P"),
    "ghsl": ("Built-up area, ha (GHSL)", "P"),
    "pop": ("Population (WorldPop; projected after 2025)", "P"),
    "demand": ("Energy served, kWh a year (blocks 3 and 4, P50)", "D"),
}
YEARS_NOTE = (
    "The cells hold today's buildings in every year: the twin's carry no year of their own."
)
SEEN_NOTE = (
    "Open Buildings says by which year it sees each one at its centroid, not when it was built: "
    "one it never sees is newer than its imagery, or missed."
)


def years_spec(d: RunData) -> dict[str, Any] | None:
    """The buildings are today's in every year: the twin's footprints carry no year of their own.
    None when the run has no history."""
    h = d.hist
    if not h:
        return None
    bl = h.get("buildings_lit") or {}
    fl = bl.get("first_lit") or {}
    lon, lat, yr = fl.get("lon") or [], fl.get("lat") or [], fl.get("year") or []
    # Open Buildings' first year at each of the same buildings, when the run read it
    fp = h.get("footprints") or {}
    seen = fp.get("first_seen") or []
    seen_years = [int(y) for y in fp.get("years") or []] if len(seen) == len(lon) else []
    if not seen_years:
        seen = [None] * len(lon)
    grid = cell_grid(list(zip(lon, lat, strict=False)))
    cells: list[list[Any]] = []
    if grid is not None:
        found = grid[1]
        for (i, j), ks in found.items():
            years: dict[int, int] = {}
            seen_by: dict[int, int] = {}
            dark = 0
            for k in ks:
                if yr[k] is None:
                    dark += 1
                else:
                    years[int(yr[k])] = years.get(int(yr[k]), 0) + 1
                if seen[k] is not None:
                    seen_by[int(seen[k])] = seen_by.get(int(seen[k]), 0) + 1
            cells.append(
                [
                    i,
                    j,
                    len(ks),
                    [[y, c] for y, c in sorted(years.items())],
                    dark,
                    [[y, c] for y, c in sorted(seen_by.items())],
                ]
            )
    series: dict[str, dict[int, Any]] = {k: {} for k in YEARS_SERIES}
    for r in bl.get("series") or []:
        if r.get("lit") is not None:
            series["lit"][int(r["year"])] = [int(r["lit"]), int(r.get("sampled") or 0)]
    for y in seen_years:
        series["seen"][y] = [sum(1 for v in seen if v is not None and v <= y), len(seen)]
    n = h.get("night_lights") or {}
    for key, rows in (("li", n.get("li")), ("bm", n.get("black_marble_as_dn"))):
        for r in rows or []:
            if r.get("mean_dn") is not None:
                series[key][int(r["year"])] = round(float(r["mean_dn"]), 3)
    g = h.get("growth") or {}
    for r in g.get("open_buildings") or []:
        if r.get("buildings") is not None:
            series["ob"][int(r["year"])] = int(r["buildings"])
    for r in g.get("ghsl") or []:
        if r.get("built_ha") is not None:
            series["ghsl"][int(r["year"])] = [
                round(float(r["built_ha"]), 2),
                bool(r.get("projected")),
            ]
    pop = h.get("population") or {}
    for r in pop.get("worldpop") or []:
        if r.get("people") is not None and r["year"] <= 2025:
            series["pop"][int(r["year"])] = [round(float(r["people"])), False]
    for r in (pop.get("projection") or {}).get("central") or []:
        if r.get("people") is not None and r["year"] > 2025:
            series["pop"][int(r["year"])] = [round(float(r["people"])), True]
    for y, kwh in annual_energy(d):
        series["demand"][int(y)] = round(kwh)
    known = sorted({y for v in series.values() for y in v} | {y for c in cells for y, _ in c[3]})
    if not known:
        return None
    run_year = int((d.site.get("site_card") or {}).get("run_year") or 2026)
    lit_years = sorted(series["lit"])
    site = d.polygon()
    rings = [
        [[round(x, 6), round(y, 6)] for x, y in poly.simplify(1e-5).exterior.coords]
        for poly in getattr(site, "geoms", [site])
        if hasattr(poly, "exterior")
    ]
    return {
        "first": known[0],
        "last": known[-1],
        "start": min(max(known[0], run_year), known[-1]),
        "lit_last": lit_years[-1] if lit_years else None,
        "seen_years": [seen_years[0], seen_years[-1]] if seen_years else None,
        "seen_threshold": fp.get("threshold") if seen_years else None,
        "seen_note": SEEN_NOTE if seen_years else None,
        "grid": list(grid[0]) if grid is not None else None,
        "cells": cells,
        "outline": rings,
        "series": {k: {str(y): v for y, v in sorted(s.items())} for k, s in series.items() if s},
        "labels": {k: v[0] for k, v in YEARS_SERIES.items()},
        "tags": {k: v[1] for k, v in YEARS_SERIES.items()},
        "note": YEARS_NOTE,
    }


def sizing_words(d: RunData) -> str:
    """Which sizing every figure of the report is from, said on the cover, under the executive
    summary's question, in Annex C and at the foot of every printed page (one engine per document,
    and a report on the preview says so)."""
    if d.engine == "mgpy":
        return "MicroGridsPy's sizing of the verdict's point, in every section"
    return "preview: block 6's LP, in every section (MicroGridsPy's re-cost is not in this run)"


# the affordable tariff's pass is the preview's on every run: MicroGridsPy sizes the loop's own
# point alone
AT_CEILING_SIZING = "preview, at the ceiling"


def point_sizing(d: RunData, kind: str | None) -> str:
    """Which model sized the loop's own point, and which point it is, for the key box's rows read
    from the loop's output (each row names its sizing, as the summary does)."""
    engine = "MicroGridsPy" if d.engine == "mgpy" else "preview"
    where = {
        "fixed_point": "where price and uptake meet",
        "least_subsidy": "at the least subsidy",
    }.get(str(kind), "at the offer")
    return f"{engine}, {where}"


def design_sizing(d: RunData, kind: str | None) -> str:
    """Which model sized the design rows (blocks 6 and 8: PV, battery, generator, capital,
    cost per connection, levelised cost). On MicroGridsPy's re-cost they are the loop's
    point; on the preview, and on a run whose loop itself ran on MicroGridsPy, they are the
    lens's blocks as stored, which run at the offer, before the loop (gisele.api.engine)."""
    params = d.run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    if d.engine == "mgpy" and params.get("supply_engine") != "mgpy":
        return point_sizing(d, kind)
    return ("MicroGridsPy" if d.engine == "mgpy" else "preview") + ", at the offer"


def no_network(d: RunData, lens: str | None = None) -> str | None:
    """The label and Block 7's reason where this lens's loop answers it (affordability/25): Block 7
    designed no network, so the run has no grant, tariff or shortfall, and block 9's own tables
    price a mini-grid without one. None otherwise."""
    on = lens or d.lens
    aff = d.read(f"affordability@{on}") or (d.read("affordability") if on == d.lens else None)
    aff = aff or {}
    inf = aff.get("infeasible") or {}
    if aff.get("status") != "infeasible" or not inf.get("label"):
        return None
    why = str(inf.get("reason") or "").strip()
    return f"{inf['label']}: {why}" if why else str(inf["label"])


def label_note(text: str) -> str:
    """The label as the report's note in place of a figure: its sentence, capitalised."""
    return f"<div class='missing'>{esc(text[:1].upper() + text[1:])}.</div>"


def subsidy_figure(doc: Doc, d: RunData) -> str:
    h = headline(d)
    nn = no_network(d)
    if nn:
        return label_note(nn)
    if not h["curve"] and d.engine == "mgpy":
        # the curve is the preview's search across tariffs; MicroGridsPy sizes the verdict's point
        # alone, so a report on its sizing has no curve to draw. In its place, which plant the grant
        # is costed on
        return (
            f"<div class='plant-note'{curve_attr(curve_spec(d))}>"
            f"{para(report_finance.grant_plant_note(d))}</div>"
        )
    if not h["curve"] and h["kind"] == "fixed_point":
        return missing(
            f"the grant against the tariff (price and uptake meet at {tariff(h['tariff'])}, "
            "so the loop searches no range of tariffs for the smallest grant)"
        )
    if not h["curve"]:
        return missing("the affordability search (the grant against the tariff)")
    # the grant per connection on each stored point; a study stored before the grant draws the
    # tariff shortfall, under its label
    before = bool(h["before_grant"])
    passes = [
        {
            "tariff": c.get("tariff_usd_kwh"),
            "subsidy": headline_value(per_connection(c), before),
            "share": c.get("connection_share_p50"),
        }
        for c in h["curve"]
        if headline_value(per_connection(c), before) is not None
    ]
    name = figure_name(before)
    body = figs.plot(
        figs.subsidy_curve, passes, h["bound"], curve_points(h), h["bound"], figure=name
    )
    caption = (
        f"The {name} per connection against the tariff, with take-up and the affordable ceiling."
        if not before
        else "The present value of the tariff shortfall on billed sales per connection against "
        f"the tariff, with take-up and the affordable ceiling. {BEFORE_GRANT}"
    )
    return doc.figure(
        body,
        caption,
        f"affordability loop, {human(d.lens)} (P: block 3's take-up; D: costs and rates)",
        curve_spec=curve_spec(d),
    )


# ------------------------------------------------------------------ sections


def cover(d: RunData) -> str:
    card = d.site.get("site_card") or {}
    name = site_name(d.site) or d.run.get("name") or "Site name not stored"
    where = ", ".join(
        str((card.get(key) or {}).get("value"))
        for key in ("district", "province", "country")
        if (card.get(key) or {}).get("value")
    )
    chosen = report_scenarios.selected(d.run.get("params"))
    scope = (
        f"Report scenario: {chosen.title() if chosen else 'not recorded'} | "
        f"{human(d.lens)} first | Built on {d.generated} from run {d.run.get('run_id')}"
    )
    lenses = []
    other = "investor" if d.lens == "planner" else "planner"
    for lens in (d.lens, other):
        point = affordable_point(d, lens)
        # Older runs can store a tariff without its assessment. Do not present that
        # partial record as an affordable-tariff result.
        recorded = (d.stored_read or d.read)(f"affordability@{lens}")
        if (point["grant"] is None and point["shortfall"] is None) or (
            lens != d.lens and not recorded
        ):
            point = dict.fromkeys(point)
        lenses.append({"lens": lens, **point, "no_network": no_network(d, lens)})
    # a placed irrigation case's pumps, on their own line
    points = ((d.read("block4") or {}).get("irrigation_points") or {}).get("label")
    return report_template.cover(
        str(name),
        where,
        scope,
        lenses,
        report_template.scenario_table(d.read("block3") or {}, chosen),
        f"{points}, not counted as connections" if points else None,
    )


def band_row(b9: Mapping[str, Any]) -> tuple[str, str, str]:
    """The key box's row for the verdict as a range (Study options): P10 and P90 of the capital gap
    per connection from block 9's Monte Carlo, the P50 beside them; the headline stays the point it
    is."""
    band = (b9.get("distributions") or {}).get("capital_gap_per_connection_usd") or {}
    draws = num(b9, "parameters", "draws", "value")
    label = "Capital gap per connection, P10 to P90" + (
        f" ({draws:.0f} Monte Carlo draws)" if draws else " (Monte Carlo)"
    )
    p10, p50, p90 = (num(band, k) for k in ("p10", "p50", "p90"))
    # beside the band, the draws no grant closes, which the band leaves out
    out = (b9.get("gap") or {}).get("band_not_reachable") or {}
    k, of = num(out, "draws"), num(out, "of")
    beside = f"in {k:.0f} of {of:.0f} draws no grant closes the account" if k and of else ""
    if p10 is None or p50 is None or p90 is None:
        return label, "no band in this run" + (f": {beside}" if beside else ""), "D"
    text = f"{usd(p10)} to {usd(p90)}, P50 {usd(p50)}"
    held = num(out, "band_holds")
    if beside and held is not None:
        text += f"; {beside}, and the band holds the other {held:.0f}"
    return label, text, "D"


def regulator_words(iso3: Any) -> str:
    """The comparator's label: a generic
    regulated tariff, never a regulator's approval (ARENE's in Mozambique)."""
    whose = "an ARENE approval" if iso3 == "MOZ" else "a regulator's approval"
    return (
        f"a regulated tariff on the grants-excluded asset base, a generic comparator, not {whose}"
    )


def regulator_line(b9: Mapping[str, Any], iso3: Any) -> str | None:
    """Block 9's regulated tariff with its rule and the gap at it, or None
    when the run has none."""
    reg = (b9.get("tariffs") or {}).get("regulator") or {}
    t = num(reg, "tariff_usd_kwh")
    if t is None:
        return None
    text = f"Regulated tariff line: {tariff(t)}, {regulator_words(iso3)}"
    text += f" ({reg['rule']})." if reg.get("rule") else "."
    at = num(b9, "gap", "at_regulated", "capital", "per_connection_usd")
    if at is not None:
        text += f" At it the capital gap is {usd(at)} per connection."
    return text


def household_line(offer: Mapping[str, Any]) -> str | None:
    """What a household pays at connection and each month with instalments, the sentence
    the Demand page shows (packages/web/src/instalments.ts), or None without them."""
    months = num(offer, "instalment_months", "value") or 0
    monthly = num(offer, "monthly_payment_usd", "value")
    upfront = num(offer, "upfront_usd", "value")
    share = num(offer, "upfront_share", "value")
    if not months or monthly is None or upfront is None or share is None:
        return None
    return (
        f"With {months:.0f} instalments the household pays USD {upfront:,.2f} at connection, "
        f"{share * 100:.0f}% of the fee and its wiring, then USD {monthly:,.2f} a month for "
        f"{months:.0f} months."
    )


def figure_rows(
    h: Mapping[str, Any], at_aff: bool, ceiling_by: str, point_by: str
) -> list[tuple[str, str, str, str]]:
    """The key box's rows per connection: the grant, the headline, and the present value of the
    tariff shortfall on billed sales beside it; a study stored before the grant has the shortfall's
    row alone."""
    where = " at the affordable tariff" if at_aff else ""
    by = ceiling_by if at_aff else point_by
    grant = h["affordable_grant"] if at_aff else h["grant"]
    short = h["affordable_shortfall"] if at_aff else h["shortfall"]
    rows = []
    if not h["before_grant"]:
        rows.append((f"Grant per connection{where} (present value)", usd(grant), "D", by))
    label = SHORTFALL_LABEL[0].upper() + SHORTFALL_LABEL[1:]
    rows.append((f"{label}, per connection{where}", usd(short), "D", by))
    return rows


def executive(doc: Doc, d: RunData) -> Section:
    h = headline(d)
    s = Section("summary", "1. Executive summary", "What does this study conclude?")
    name = site_name(d.site) or "the site"
    sentences = []
    before = bool(h["before_grant"])
    at_aff = h["affordable_tariff"] is not None and (
        h["affordable_grant"] is not None or h["affordable_shortfall"] is not None
    )
    if at_aff:
        # the headline is the grant at the tariff households can afford, the tariff shortfall beside
        # it; the cost-covering tariff is beside them, never the headline
        sentences.append(
            f"At the affordable tariff of {tariff(h['affordable_tariff'])}, a solar mini-grid at {name} "
            f"would serve about {count(h['affordable_connections'])} connections"
            f"{grant_words(h['affordable_grant'], h['affordable_shortfall'], before)}."
        )
        if d.engine == "mgpy":
            sentences.append(
                "The figures at the affordable tariff are the preview's sizing: MicroGridsPy "
                "sizes the loop's own point alone."
            )
    if at_aff and h["kind"] == "fixed_point" and h["tariff"] is not None:
        sentences.append(
            f"Price and uptake meet at {tariff(h['tariff'])}, the tariff that covers the cost: about "
            f"{count(h['connections'])} connections there"
            f"{grant_words(h['grant'], h['shortfall'], before)}."
        )
    elif at_aff and h["tariff"] is not None and h["subsidy"] is not None:
        if round(float(h["tariff"]), 4) != round(float(h["affordable_tariff"]), 4):
            sentences.append(
                f"The smallest {figure_name(before)} among affordable tariffs is about "
                f"{usd(h['subsidy'])} per connection, at {tariff(h['tariff'])}."
            )
    elif h["kind"] == "fixed_point" and h["tariff"] is not None:
        # where price and uptake meet, the loop's verdict, with the public subsidy its full-year
        # pass leaves, or the surplus
        sentences.append(
            f"Price and uptake meet at {tariff(h['tariff'])}: a solar mini-grid at {name} would serve about "
            f"{count(h['connections'])} connections there"
            f"{grant_words(h['grant'], h['shortfall'], before)}."
        )
    elif h["tariff"] is not None and h["subsidy"] is not None:
        sentences.append(
            f"A solar mini-grid at {name} would serve about {count(h['connections'])} connections at {tariff(h['tariff'])}"
            f"{grant_words(h['grant'], h['shortfall'], before)}."
        )
    if h["cost_reflective"] is not None:
        within = h["bound"] is not None and h["cost_reflective"] <= h["bound"]
        sentences.append(
            f"Recovering every cost from customers would take {tariff(h['cost_reflective'])}, "
            + ("within" if within else "above")
            + " what households here can pay"
            + (
                f" (the affordable ceiling is {tariff(h['bound'])})."
                if h["bound"] is not None
                else "."
            )
        )
    if (
        h["second_tariff"] is not None
        and h["second_subsidy"] is not None
        and h["second_tariff"] != h["tariff"]
    ):
        sentences.append(
            f"Without the affordability bound the least {figure_name(before)} would be {usd(h['second_subsidy'])} per connection at {tariff(h['second_tariff'])}."
        )
    if before and sentences:
        # a study stored before the grant headline: the shortfall stands alone
        sentences.append(BEFORE_GRANT)
    if not sentences:
        sentences.append(
            h.get("verdict_text") or "The affordability loop did not reach a verdict in this run."
        )
    if d.verdict.get("minigrid_sentence"):
        sentences.append(str(d.verdict["minigrid_sentence"]))
    s.body.append(f"<p class='engine'>Sizing: {esc(sizing_words(d))}.</p>")
    s.body.append(
        "<div class='verdict'>" + "".join(f"<p>{esc(x)}</p>" for x in sentences) + "</div>"
    )
    # which model sized each row: the ceiling's figures are the preview's; the design rows are
    # blocks 6 and 8 as the report reads them; the loop's rows its point
    ceiling_by = AT_CEILING_SIZING
    point_by = point_sizing(d, h["kind"])
    design_by = design_sizing(d, h["kind"])
    rows = [
        (
            (
                "Connections at the affordable tariff (year 5)",
                count(h["affordable_connections"]),
                "P",
                ceiling_by,
            )
            if at_aff
            else ("Connections (year 5)", count(h["connections"]), "P", point_by)
        ),
        ("PV array", n0(h["pv_kwp"], "kWp"), "D", design_by),
        ("Battery (usable)", n0(h["battery_kwh"], "kWh"), "D", design_by),
        ("Generator", n0(h["genset_kw"], "kW") if h["genset_kw"] else "none", "D", design_by),
        ("Capital cost", usd(h["capex"]), "D", design_by),
        ("Cost per connection", usd(h["per_connection"]), "D", design_by),
        ("Levelised cost of service (all costs)", tariff(h["lcos"]), "D", design_by),
        *figure_rows(h, at_aff, ceiling_by, point_by),
        ("Affordable tariff (ceiling)", tariff(h["bound"]), "P", "not sized"),
    ]
    if at_aff and h["kind"] == "fixed_point":
        rows.append(
            (
                "Where price and uptake meet (covers the cost)",
                f"{tariff(h['tariff'])}, {SHORTFALL_LABEL if before else 'grant'} {usd(h['subsidy'])}",
                "D",
                point_by,
            )
        )
    rows.append(
        (
            "Cost-reflective tariff",
            tariff(h["cost_reflective"]) + not_converged(h),
            "D",
            point_by,
        )
    )
    if "range" in d.views:
        rows.append((*band_row(d.br("block9") or {}), design_by))
    box = (
        "<table class='keybox'>"
        # each row's tag, for the screen's switch that marks desk-based values
        + "".join(
            f"<tr data-tag='{t}'><th>{esc(a)}</th><td class='n'>{esc(b)}</td>"
            f"<td class='by'>{esc(by)}</td></tr>"
            for a, b, t, by in rows
        )
        + "</table>"
    )
    site = d.polygon()
    net = [g for g, _ in d.network()]
    ph = d.power_house()
    seen = seen_of(d)
    cells_shown = (
        [g for g, _ in home_cells([(h[0], h[1]) for h in seen.homes])] if d.distributed else []
    )
    s.body.append(
        "<div class='two'><div class='cell box'>"
        + box
        + "</div><div class='cell'>"
        + doc.figure(
            figs.site_map(
                {
                    "site": site,
                    "buildings": d.footprints(),
                    # a distributed copy shows the households only by 100 m cell
                    "home_cells": cells_shown,
                    "roads": d.roads(),
                    "water": d.water,
                    "network": net,
                    "power_house": ph,
                    "attribution": attribution("network: this run"),
                }
            ),
            (
                "The study polygon, its households by 100 m cell and the designed network."
                if cells_shown
                else "The study polygon and the designed network."
            )
            if d.distributed
            else "The study polygon, its buildings and the designed network.",
            "Overture buildings and roads (P); block 7's network (D)",
            map_spec=maps.spec(
                figs.pad_bounds(site.bounds),
                [
                    *base_layers(site, d.roads(), d.water),
                    cell_layer(
                        seen,
                        f"households, in {CELL_M:.0f} m cells",
                        lambda ks: (
                            "#7a7a7a",
                            homes_words(len(ks), sum(seen.homes[k][2] for k in ks)),
                        ),
                    ),
                    *facility_layers(seen),
                    maps.line("designed network", figs.C_ORANGE, net, width=1.6),
                    maps.points("power house", figs.C_RED, [ph] if ph else [], ["Power house (D)"]),
                ],
                attribution("network: this run"),
                CELLS_NOTE,
            ),
        )
        + "</div></div>"
    )
    s.body.append(subsidy_figure(doc, d))
    return s


def grid_evidence(d: RunData, basis: str = "edge") -> str:
    """Keep the two stored layers separate, including missing evidence."""
    b1 = d.read("block1") or {}
    ind = {r.get("key"): r.get("value") for r in b1.get("indicators") or []}
    rows = []
    for label, key in (
        ("OpenStreetMap connection point (MV line or substation)", "grid.mapped"),
        ("Predicted MV line (gridfinder, estimate)", "grid.mv_model"),
    ):
        v = ind.get(f"{key}.{basis}_km") or {}
        km = num(v) if v.get("status") == "computed" else None
        shown = f"{km:,.1f} km" if km is not None and math.isfinite(km) else "not assessed"
        rows.append(f"{label}: {shown}")
    origin = "centre" if basis == "centroid" else "edge"
    return f"Grid distances from the site {origin}. " + "; ".join(rows) + "."


def grid_distance_label(row: Mapping[str, Any]) -> str:
    key = row.get("key")
    if key in ("current", "as_of"):
        suffix = f", {row.get('label', 'as of study year')}" if key == "as_of" else ""
        return "OpenStreetMap connection point (MV line or substation)" + suffix
    if key == "gridfinder":
        return "Predicted MV line (gridfinder, estimate)"
    if key == "hv_corridor":
        return "OpenStreetMap HV corridor"
    return f"{row.get('label', 'Grid distance')} ({row.get('source') or 'layer not recorded'})"


def context(doc: Doc, d: RunData) -> Section:
    s = Section("context", "2. Site and context", "Where is it, and how has it changed?")
    card = d.site.get("site_card") or {}
    smod = (card.get("settlement_class") or {}).get("value")
    klass = SMOD.get(int(smod), human(smod)) if isinstance(smod, int | float) else human(smod)
    s.lead = (
        f"The polygon covers {num(card, 'area_km2') or 0:.2f} km² and reads as {klass} in GHSL's settlement model. "
        + grid_evidence(d)
    )
    site = d.polygon()
    c = site.centroid
    grid_layers = [
        maps.line(label, color, [g for g, k in d.grid if k == kind], width=w)
        for kind, color, w, label in (
            ("hv", figs.C_RED, 2.0, "HV line"),
            ("mv", figs.C_DARK, 1.6, "MV line (mapped)"),
            ("mv_model", figs.C_LIGHT, 1.4, "MV line (gridfinder model)"),
        )
    ]
    s.body.append(
        doc.figure(
            figs.location_map(
                {
                    "site": site,
                    "grid": d.grid,
                    "roads": d.district_roads,
                    "water": d.water,
                    "attribution": attribution("grid lines: OSM and gridfinder (CC BY 4.0)"),
                }
            ),
            "The polygon in its district, with the mapped grid.",
            "grid lines: OpenStreetMap (P) and gridfinder (P); roads and water: Overture (P)",
            map_spec=maps.spec(
                # the printed map's frame (`figs.location_map`)
                (c.x - 0.18, c.y - 0.135, c.x + 0.18, c.y + 0.135),
                [
                    *base_layers(None, d.district_roads, d.water),
                    *grid_layers,
                    maps.fill(
                        "study polygon",
                        figs.C_ORANGE,
                        [site],
                        ["The study polygon"],
                        opacity=0.8,
                        z=2.5,
                    ),
                ],
                attribution("grid lines: OSM and gridfinder (CC BY 4.0)"),
            ),
        )
    )
    h = d.hist
    if not h:
        s.body.append(missing("the time series (night lights and population)"))
        return s
    # the year slider rides on the history's first figure
    ys = years_spec(d)
    n = h.get("night_lights") or {}
    li = [(r["year"], r.get("mean_dn")) for r in n.get("li") or [] if r.get("mean_dn") is not None]
    bm = [
        (r["year"], r.get("mean_dn"))
        for r in n.get("black_marble_as_dn") or []
        if r.get("mean_dn") is not None
    ]
    if li or bm:
        # v8's C23, on Annex 1's context page
        s.body.append(report_v8.mark("context-annex"))
        s.body.append(
            doc.figure(
                figs.plot(
                    figs.year_series,
                    [
                        (
                            "Li et al. harmonised, mean DN",
                            [y for y, _ in li],
                            [v for _, v in li],
                            figs.C_DARK,
                            "-",
                        ),
                        (
                            "Black Marble on the Li scale",
                            [y for y, _ in bm],
                            [v for _, v in bm],
                            figs.C_ORANGE,
                            "--",
                        ),
                    ],
                    "mean night-light DN",
                    n.get("first_lit_year"),
                ),
                "Night lights over the polygon since 1992, with the first year it reads as lit.",
                "Li et al. 2020 v10 (P), NASA Black Marble VNP46A4 (P)",
                years_spec=ys,
            )
        )
    pop = h.get("population") or {}
    wp = [(r["year"], r["people"]) for r in pop.get("worldpop") or [] if r["year"] <= 2025]
    proj = [(r["year"], r["people"]) for r in (pop.get("projection") or {}).get("central") or []]
    gh = [(r["year"], r["people"]) for r in pop.get("ghsl") or []]
    if wp or proj:
        # v8's C04, on the people page
        s.body.append(report_v8.mark("people"))
        s.body.append(
            doc.figure(
                figs.plot(
                    figs.year_series,
                    [
                        ("WorldPop", [y for y, _ in wp], [v for _, v in wp], figs.C_DARK, "-"),
                        (
                            "projected to 2035",
                            [y for y, _ in proj],
                            [v for _, v in proj],
                            figs.C_ORANGE,
                            "--",
                        ),
                        (
                            "GHSL modelled",
                            [y for y, _ in gh],
                            [v for _, v in gh],
                            figs.C_GREEN,
                            ":",
                        ),
                    ],
                    "people",
                ),
                "Population of the polygon, with the projection to 2035.",
                "WorldPop R2025A (P), GHSL R2023A (P), WDI and UN WPP growth rates (P)",
                years_spec=None if (li or bm) else ys,
            )
        )
    return s


# A distributed copy shows households only as aggregate cells, the facilities and businesses by
# building, on the fixed lattice `gisele.core.lattice` lays (moved there so block 11's field cells
# are the same squares)
FACILITY_KINDS = (figs.INSTITUTION, figs.INSTITUTION_PART, figs.PRODUCTIVE)


def home_cells(
    homes: Sequence[tuple[Any, float]], size_m: float = CELL_M
) -> list[tuple[Any, float]]:
    """The households' buildings as squares of `size_m` on the fixed lattice `cell_grid` lays, each
    at the mean chance of connecting of the homes whose centre falls in it."""
    pts = [(g.centroid.x, g.centroid.y, p) for g, p in homes if g is not None and not g.is_empty]
    grid = cell_grid([(x, y) for x, y, _ in pts], size_m)
    if grid is None:
        return []
    (x0, y0, dx, dy), cells = grid
    return [
        (
            shapely.box(x0 + i * dx, y0 + j * dy, x0 + (i + 1) * dx, y0 + (j + 1) * dy),
            sum(float(pts[k][2]) for k in ks) / len(ks),
        )
        for (i, j), ks in cells.items()
    ]


# ------------------------------------------------------------------ the screen's maps
# Each printed map carries what it draws, for the screen to draw again so it pans and zooms
# (`report_maps`). Whatever the copy, the screen's map shows the households
# (each ends at a building, a home's among them); the printed image is untouched.

CELLS_NOTE = (
    "The households are drawn in 100 m cells, never as single homes. Click a cell, a "
    "building, a line or a point for what it holds; each legend entry switches its layer."
)


@dataclass(frozen=True)
class Seen:
    """What a screen's map shows of the buildings: each household customer's building as (footprint,
    chance of connecting, households, id), drawn only in its cell, and the facilities and businesses
    as (entry, footprint, what it is, id)."""

    homes: list[tuple[Any, float, int, str]]
    facilities: list[tuple[str, Any, str, str]]


def facility_words(b: Mapping[str, Any], kind: str) -> str:
    """A facility's or business's building in the app's words: a school, a shop."""
    if kind == figs.INSTITUTION_PART:
        return "another building of an institution"
    k = customer_kind(b)
    return CUSTOMER_WORDS.get(k, (k.replace("_", " "), ""))[0]


def seen_of(d: RunData) -> Seen:
    """The buildings as every screen's map shows them, on the buildings map's classification
    (`kind_of`), read once a report."""
    if "seen" not in d.cache:
        blds = d.buildings()
        cust = customers_of(d.read("block3") or {}, d.read("block4") or {})
        meter_of = meters_of(blds)
        homes: list[tuple[Any, float, int, str]] = []
        facilities: list[tuple[str, Any, str, str]] = []
        for b in blds:
            g = b.get("geom")
            if g is None or g.is_empty:
                continue
            kind = kind_of(b, meter_of, cust)
            bid = str(b.get("id"))
            if kind == figs.HOUSEHOLD:
                homes.append((g, cust.chance[bid], cust.households[bid], bid))
            elif kind in FACILITY_KINDS:
                facilities.append((kind, g, facility_words(b, kind), bid))
        d.cache["seen"] = Seen(homes, facilities)
    out: Seen = d.cache["seen"]
    return out


def cell_layer(
    seen: Seen,
    label: str,
    paint: Callable[[list[int]], tuple[str, str]],
    ramp: tuple[str, str] | None = None,
    color: str = "#7a7a7a",
) -> dict[str, Any] | None:
    """The households' cells on the printed map's grid, each with the colour and the words
    `paint` gives the homes in it (their indexes in `seen.homes`)."""
    grid = cell_grid([(g.centroid.x, g.centroid.y) for g, *_ in seen.homes])
    if grid is None:
        return None
    box, cells = grid
    ij, colors, tips = [], [], []
    for (i, j), ks in cells.items():
        c, t = paint(ks)
        ij.append((i, j))
        colors.append(c)
        tips.append(t)
    return maps.cells(label, box, ij, colors, tips, ramp=ramp, color=color)


def base_layers(site: Any, roads: Sequence[Any], water: Sequence[Any]) -> list[Any]:
    """The water, roads and study polygon under every map, as `figs.base_map` draws them."""
    w = [g for g in water if g is not None]
    return [
        maps.fill(
            "water",
            figs.WATER,
            [g for g in w if g.geom_type in ("Polygon", "MultiPolygon")],
            legend=False,
            z=0,
        ),
        maps.line("water", figs.WATER, [g for g in w if "Line" in g.geom_type], legend=False, z=0),
        maps.line("roads", figs.ROAD, list(roads), width=0.8, z=0),
        maps.line("study polygon", figs.INK, [site] if site is not None else [], dash=True),
    ]


def points_frame(
    site: Any, pts: Sequence[tuple[float, float, str]]
) -> tuple[float, float, float, float]:
    """The printed points map's frame (`figs.points_map`): the polygon and every point."""
    xs = [p[0] for p in pts] + [site.bounds[0], site.bounds[2]]
    ys = [p[1] for p in pts] + [site.bounds[1], site.bounds[3]]
    return figs.pad_bounds((min(xs), min(ys), max(xs), max(ys)))


def facility_layers(seen: Seen, entry: Callable[[str, str], str] | None = None) -> list[Any]:
    """The facilities and businesses by building, in their entries' colours; `entry` gives
    a building's entry from its own and its id when the map has its own (the network's)."""
    styles = {**figs.CUSTOMER_STYLE, **figs.OTHER_STYLE, **figs.REACH_STYLE}
    by: dict[str, tuple[list[Any], list[str]]] = {}
    for kind, g, what, bid in seen.facilities:
        label = entry(kind, bid) if entry else kind
        geoms, tips = by.setdefault(label, ([], []))
        geoms.append(g)
        # on a map with its own entries (the network's), the words say which this is in
        tips.append(f"{what[:1].upper()}{what[1:]} (P)" + (f": {label} (D)" if entry else ""))
    return [
        maps.fill(label, styles.get(label, ("#969696",))[0], geoms, tips)
        for label, (geoms, tips) in by.items()
    ]


def feeder_words(fid: Any, rows: Mapping[int, Mapping[str, Any]], conductor: str) -> str:
    """A line's feeder in block 7's words: its length, customers, peak, drop and losses."""
    if fid is None:
        return f"LV {conductor} mm² (D)"
    row = rows.get(int(fid)) or {}
    parts = [f"Feeder {int(fid) + 1}, this span LV {conductor} mm² (D)"]
    if row:
        drop = num(row, "voltage_drop_horizon")
        loss = num(row, "losses_peak_kw")
        parts.append(
            f"{n0(num(row, 'length_m'), 'm')} of line, "
            f"{n0(num(row, 'customers'), 'customers')}, "
            f"peak {num(row, 'coincident_peak_kw') or 0:,.1f} kW"
            + (f", voltage drop {drop:.1%} at the design horizon" if drop is not None else "")
            + (f", losses {loss:,.2f} kW at the P50 peak" if loss is not None else "")
            + " (D)"
        )
    return ": ".join(parts)


def homes_words(n: int, hh: int) -> str:
    return f"{many(n, 'building')}, {many(hh, 'household')} (P)"


def meters_of(blds: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The building that holds each homestead's meter, by homestead."""
    return {
        str(b["homestead"]): str(b.get("id")) for b in blds if b.get("homestead") and b.get("meter")
    }


def other_kind(b: Mapping[str, Any], meter_of: Mapping[str, str]) -> str:
    """What a building that is no household customer is, in the Demand map's words (`otherKind` in
    the web's homesteads.tsx)."""
    bid = str(b.get("id"))
    if b.get("served"):
        return figs.SERVED
    h = str(b.get("homestead") or "")
    if h and meter_of.get(h) != bid:
        return figs.MEMBER if h in meter_of else figs.DROPPED
    # an institution's seed is its customer; one that is no customer is what its class says
    if str(b.get("institution") or "") and b.get("institution_role") != "seed":
        return figs.INSTITUTION_PART
    return figs.NO_HOUSEHOLD if b.get("class") == "residential" else figs.NOT_HOME


def reach_kind(
    b: Mapping[str, Any],
    meter_of: Mapping[str, str],
    drops: set[str],
    beyond: set[str],
    households: set[str],
) -> str | None:
    """A building's place in the design in the Network map's words, a homestead's buildings
    sharing its household's status (`reachKind` in homesteads.tsx); None for a building that
    is no customer at all."""
    bid = str(b.get("id"))
    if bid in drops:
        return figs.CONNECTED
    if bid in beyond:
        return figs.BEYOND
    if bid in households:
        return figs.NOT_TAKING_UP
    h = str(b.get("homestead") or "")
    m = meter_of.get(h) if h else None
    if not m or m == bid or b.get("served"):
        return None
    if m in drops:
        return figs.MEMBER_CONNECTED
    if m in beyond:
        return figs.BEYOND
    return figs.NOT_TAKING_UP if m in households else None


@dataclass(frozen=True)
class Customers:
    """Block 3's customers on the central bundle, as the report reads it, and the buildings
    block 4's loads sit on (`customersOf` in homesteads.tsx)."""

    households: dict[str, int]  # the household customers' buildings, with their households
    chance: dict[str, float]  # and each one's chance of connecting
    institutions: set[str]  # the public customers
    productive: set[str]  # the buildings block 4's loads sit on


def customers_of(b3: Mapping[str, Any], b4: Mapping[str, Any]) -> Customers:
    bundles: Mapping[str, Any] = b3.get("bundles") or {}
    bundle: Mapping[str, Any] = bundles.get("central") or next(iter(bundles.values()), {})
    rows = bundle.get("buildings") or []
    res = [r for r in rows if r.get("customer_class") == "residential"]
    return Customers(
        households={str(r.get("id")): int(r.get("households") or 0) for r in res},
        chance={str(r.get("id")): float(r.get("connection_probability") or 0.0) for r in res},
        institutions={
            str(r.get("id"))
            for r in rows
            if str(r.get("customer_class") or "").startswith("public")
        },
        productive={
            str(ld.get("building_id")) for ld in b4.get("loads") or [] if ld.get("building_id")
        },
    )


def kind_of(b: Mapping[str, Any], meter_of: Mapping[str, str], c: Customers) -> str:
    """What a building is, one classification for the report's buildings map and the app's Demand
    map (`kindOf` in homesteads.tsx): a household customer first (a home with a business stays one),
    then an institution, then a productive user that holds no household, then what a building that
    is no customer is."""
    bid = str(b.get("id"))
    if bid in c.households:
        return figs.HOUSEHOLD
    if bid in c.institutions:
        return figs.INSTITUTION
    if bid in c.productive:
        return figs.PRODUCTIVE
    return other_kind(b, meter_of)


# a connected customer that holds no household, by its kind (`CUSTOMER_WORDS` in the web's
# homesteads.tsx): an institution's kind (a school), else its subtype (a shop)
CUSTOMER_WORDS: dict[str, tuple[str, str]] = {
    "school": ("school", "schools"),
    "health": ("health facility", "health facilities"),
    "religious": ("place of worship", "places of worship"),
    "admin": ("office", "offices"),
    "market": ("market", "markets"),
    "shop": ("shop", "shops"),
    "workshop": ("workshop", "workshops"),
    "entertainment": ("venue", "venues"),
    "mill": ("mill", "mills"),
    "industrial": ("industrial building", "industrial buildings"),
    "fuel": ("filling station", "filling stations"),
    "warehouse": ("warehouse", "warehouses"),
}


def customer_kind(b: Mapping[str, Any]) -> str:
    return str(b.get("institution_kind") or b.get("subtype") or "other")


def customer_words(kind: str, n: int) -> str:
    one, more = CUSTOMER_WORDS.get(kind, (kind, f"{kind}s"))
    return f"{n:,} {one if n == 1 else more}"


def many(n: int, word: str) -> str:
    """ "1 building", "952 buildings"."""
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def drawn_at(tariff: float | None, lens: str | None) -> str:
    """A map's caption names the tariff and the lens it is drawn at, in the app's words (its "Drawn
    at" chip): the offer's, on one lens or both."""
    if tariff is None:
        return ""
    on = f", on the {lens}'s lens" if lens else ", on both lenses"
    return f", drawn at the offer tariff, USD {tariff:.3f}/kWh{on}"


def class_text(classes: Mapping[str, int]) -> str:
    """ "3 commercial, 2 ancillary": the classes of the buildings that are not a home."""
    return ", ".join(
        f"{v:,} {k}" for k, v in sorted(classes.items(), key=lambda kv: (-kv[1], kv[0]))
    )


def offer_lines_of(doc: Doc, b3: Mapping[str, Any]) -> list[str]:
    """The community section's lines from block 3 alone, with or without a twin: the household's
    payments with instalments, and who connects by wealth fifth with the wealth link on (Study
    options)."""
    out: list[str] = []
    paid = household_line(b3.get("offer") or {})
    if paid:
        out.append(para(paid))
    wc = b3.get("who_connects") or {}
    rho = num(wc, "rho") or 0.0
    if rho > 0 and wc.get("fifths"):
        # who connects by wealth fifth (Study options), beside the rho 0 pairing on the same draws
        # kept for comparison
        out.append(
            doc.table(
                ["wealth fifth", f"connecting, wealth link {rho:.2f}", "connecting, no link"],
                [
                    (human(f), pct(a), pct(b))
                    for f, a, b in zip(
                        wc["fifths"],
                        wc.get("share_connected") or [],
                        wc.get("share_connected_rho_0") or [],
                        strict=False,
                    )
                ],
                "Who connects by wealth fifth at the offer, paired on the same draws.",
                f"block 3, {wc.get('basis') or 'wealth-linked draw'} (D)",
                num_cols=(1, 2),
            )
        )
    return out


def community(doc: Doc, d: RunData) -> Section:
    s = Section("community", "3. Community and demand", "Who lives here, and what will they use?")
    b2 = d.read("block2") or {}
    b3 = d.read("block3") or {}
    b4 = d.read("block4") or {}
    if everyone := everyone_line(b3):
        s.body.append(para(everyone))
    offer_lines = offer_lines_of(doc, b3)
    from gisele.api import households as hr

    raw_households = d.file("block3", hr.FILE)
    if raw_households:
        bundles = b3.get("bundles") or {}
        bundle = report_scenarios.selected(d.run.get("params")) or (
            "central" if "central" in bundles else next(iter(bundles), "central")
        )
        cells = hr.aggregates(raw_households, bundle)
        if cells:
            offer_lines.append(
                doc.table(
                    ["Type", "Year", "Connected share total", "kWh/month", "USD/month"],
                    [
                        (
                            c["type"],
                            str(c["year"]),
                            f"{c['connected']:,.2f}",
                            f"{c['demand_kwh_month']:,.2f}",
                            f"{c['bill_usd_month']:,.2f}",
                        )
                        for c in cells
                    ],
                    "Synthetic household totals by service type and adoption year, at block 3's offer. Individual connection years are not drawn; counts follow the stored fractional adoption ramp. Energy bills exclude connection payments. The residential-energy P50 draw, not the separate P50 bands.",
                    "block 3, stored household record (D); aggregate cells only",
                    num_cols=(1, 2, 3, 4),
                )
            )
    blds = d.buildings()
    if not blds:
        s.body.append(missing("the digital twin (block 2)"))
        s.body.append(report_v8.mark("wealth"))
        s.body += offer_lines
        return s
    # one classification for this map and the app's Demand map, every building in one entry
    cust = customers_of(b3, b4)
    meter_of = meters_of(blds)
    groups: dict[str, list[Any]] = {k: [] for k in (*figs.CUSTOMER_STYLE, *figs.OTHER_STYLE)}
    counts = dict.fromkeys((figs.HOUSEHOLD, *groups), 0)
    homes: list[tuple[Any, float]] = []
    households = 0
    classes: dict[str, int] = {}
    for b in blds:
        kind = kind_of(b, meter_of, cust)
        counts[kind] += 1
        bid = str(b.get("id"))
        if kind == figs.HOUSEHOLD:
            households += cust.households[bid]
            homes.append((b.get("geom"), cust.chance[bid]))
            continue
        if b.get("geom") is not None:
            groups[kind].append(b["geom"])
        if kind == figs.NOT_HOME:
            classes[str(b.get("class"))] = classes.get(str(b.get("class")), 0) + 1
    if d.distributed:
        # The households as cells, the facilities and businesses by building, every other building
        # (a homestead's, a dropped or served home, no customer) left off; the counts in the legend
        # stay the whole twin's
        homes = home_cells(homes)
        groups = {k: v if k in FACILITY_KINDS else [] for k, v in groups.items()}
    notes = {k: f"{v:,}" for k, v in counts.items()}
    notes[figs.HOUSEHOLD] = (
        f"{many(counts[figs.HOUSEHOLD], 'building')}, {many(households, 'household')}"
    )
    if classes:
        notes[figs.NOT_HOME] = class_text(classes)
    hh = num(b2, "summary", "households")
    others = len(blds) - counts[figs.HOUSEHOLD] - counts[figs.INSTITUTION] - counts[figs.PRODUCTIVE]
    s.lead = (
        f"The twin holds {len(blds):,} buildings and {n0(hh)} households. "
        f"{counts[figs.HOUSEHOLD]:,} of the buildings hold a household customer, "
        f"{counts[figs.INSTITUTION]:,} {'is an institution' if counts[figs.INSTITUTION] == 1 else 'are institutions'} "
        f"and {counts[figs.PRODUCTIVE]:,} "
        f"{'is a productive user that holds' if counts[figs.PRODUCTIVE] == 1 else 'are productive users that hold'} "
        f"no household. The other {others:,} are no customer of their own."
    )
    seen = seen_of(d)

    def by_chance(ks: list[int]) -> tuple[str, str]:
        # the mean as `home_cells` takes it, so a cell's colour is the printed one's
        p = sum(float(seen.homes[k][1]) for k in ks) / len(ks)
        hh = sum(seen.homes[k][2] for k in ks)
        return figs.ramp(p), f"{homes_words(len(ks), hh)}; mean chance of connecting {p:.2f} (D)"

    site = d.polygon()
    s.body.append(
        doc.figure(
            figs.buildings_map(
                {
                    "site": site,
                    "focus": d.focus(),
                    "households": homes,
                    "groups": groups,
                    "notes": notes,
                    "roads": d.roads(),
                    "water": d.water,
                    "attribution": attribution("classes and customers: this run"),
                }
            ),
            (
                f"The households in {CELL_M:.0f} m cells by their mean chance of connecting, "
                "the institutions and productive users by building"
                if d.distributed
                else "Buildings by what they are, the households by their chance of connecting"
            )
            + drawn_at(num(b3, "offer", "tariff_usd_per_kwh"), None)
            + ".",
            "Overture buildings (P); block 2's classes and homesteads (P); blocks 3 and 4's "
            "customers, central bundle (D)",
            map_spec=maps.spec(
                figs.pad_bounds(d.focus() or site.bounds),
                [
                    *base_layers(site, d.roads(), d.water),
                    cell_layer(
                        seen,
                        f"{figs.HOUSEHOLD}, in {CELL_M:.0f} m cells",
                        by_chance,
                        ramp=(figs.ramp(0), figs.ramp(1)),
                    ),
                    *facility_layers(seen),
                ],
                attribution("classes and customers: this run"),
                CELLS_NOTE,
            ),
        )
    )
    # what households pay at the offer, and who connects: v8's wealth page
    s.body.append(report_v8.mark("wealth"))
    s.body += offer_lines
    # the average day by class and the growth to 2035, v8's C28 and C29, on Annex 2
    s.body.append(report_v8.mark("demand-annex"))
    t = d.parquet("block4", "load_8760.parquet")
    b6 = d.br("block6") or {}
    year = int(num(b6, "design_year") or 5)
    if t is not None and t.num_rows:
        import pyarrow.compute as pc

        years = sorted(set(t.column("year").to_pylist()))
        yr = year if year in years else years[min(4, len(years) - 1)]
        sub = t.filter(pc.equal(t["year"], yr))
        res = np.asarray(sub.column("residential_public_kw").to_numpy(), dtype=float)
        prod = np.asarray(sub.column("productive_kw").to_numpy(), dtype=float)

        def day(a: Any) -> list[float]:
            return [float(v) for v in a[: (len(a) // 24) * 24].reshape(-1, 24).mean(axis=0)]

        s.body.append(
            doc.figure(
                figs.plot(
                    figs.stacked_day,
                    [
                        ("households and public facilities", day(res)),
                        ("productive users", day(prod)),
                    ],
                ),
                f"Average day of load in design year {yr}, stacked by customer class.",
                "blocks 3 and 4, P50 (D: archetype profiles; P: take-up)",
            )
        )
        tot = res + prod
        edges = np.cumsum([0] + [md * 24 for md in MONTH_DAYS])
        monthly = [float(tot[edges[i] : edges[i + 1]].sum()) for i in range(12)]
        s.body.append(
            doc.figure(
                figs.plot(figs.monthly_bars, monthly, "kWh"),
                f"Energy served by month, design year {yr}.",
                "blocks 3 and 4, P50 (D)",
            )
        )
        annual = annual_energy(d, t)
        if annual:
            s.body.append(
                doc.figure(
                    figs.plot(
                        figs.year_series,
                        [
                            (
                                "annual energy",
                                [a[0] for a in annual],
                                [a[1] for a in annual],
                                figs.C_DARK,
                                "-",
                            )
                        ],
                        "kWh a year",
                    ),
                    "Demand growth to 2035.",
                    "blocks 3 and 4, P50 with the run's growth bundle (D)",
                )
            )
    else:
        s.body.append(missing("the hourly load (blocks 3 and 4)"))
    s.body.append(report_v8.mark("demand"))
    central = demand_for_run(d)
    rows = [
        ("Households in the polygon", n0(hh), tag_of(b2, "summary", "households")),
        ("Connected households (P50, year 5)", count(num(central, "connected_households")), "P"),
        ("Connection share (P50)", pct(num(central, "connection_share")), "P"),
        (
            "Consumption per connection",
            n0(num(central, "kwh_per_connection_month"), "kWh a month"),
            "D",
        ),
        (
            "Public facilities",
            n0(num(central, "public_facilities") or counts[figs.INSTITUTION]),
            "P",
        ),
    ]
    s.body.append(
        doc.table(
            ["quantity", "value"],
            [r[:2] for r in rows],
            "Demand at a glance.",
            "blocks 2 and 3",
            num_cols=(1,),
            tags=[r[2] for r in rows],
        )
    )
    # each class's daily energy, by appliance and end use, on v8's appliances page; the income
    # feedback after it is take-up at the offer, on wealth
    s.body.append(report_v8.mark("appliances"))
    s.body.extend(report_appliances.demand(doc, d))
    s.body.append(report_v8.mark("wealth"))
    feedback = b3.get("income_feedback")
    if feedback:
        residual = feedback["residual_share"]
        # one decimal: a residual of 1.2% beside the flag must not read as 1%
        shown = "undefined (no baseline connections)" if residual is None else pct(residual, 1)
        s.body.append(
            doc.table(
                [
                    "bundle",
                    "year",
                    "connections pass 1",
                    "connections pass 2",
                    "change",
                    "take-up pass 1",
                    "take-up pass 2",
                    "change",
                    "residual",
                ],
                [
                    [
                        r["bundle"],
                        str(r["year"]),
                        count(r["connections_pass1"]),
                        count(r["connections_pass2"]),
                        count(r["connections_delta"]),
                        pct(r["take_up_pass1"]),
                        pct(r["take_up_pass2"]),
                        pct(r["take_up_delta"]),
                        pct(r["residual_share"], 1),
                    ]
                    for r in feedback["by_year"]
                ],
                f"Income feedback: pass 1 beside pass 2. Design year {feedback['design_year']}: "
                f"residual {shown}. First project year uses baseline cash.",
                "D placeholder: no sourced share",
                num_cols=(1, 2, 3, 4, 5, 6, 7, 8),
                tags=["D"] * len(feedback["by_year"]),  # the model's two passes
            )
        )
        if feedback["one_pass_unsettled"]:
            s.body.append("<p>one pass does not settle it</p>")
    return s


# a productive load the study placed rather than found (productive use v2, the population plan)
PLACED = "candidate_v2"
# a productive load found on the map with a known type, whose premises are its own building
FOUND_TYPED = "existing"


def business_cells(groups: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[tuple[Any, str, int]]:
    """Businesses as their 100 m squares on one fixed lattice for every kind, so the kinds' squares
    line up: each square, the kind it is drawn as, and how many of that kind fall in it."""
    pts = [(float(ld["lon"]), float(ld["lat"]), kind) for kind, lds in groups.items() for ld in lds]
    grid = cell_grid([(x, y) for x, y, _ in pts])
    if grid is None:
        return []
    (x0, y0, dx, dy), squares = grid
    out: list[tuple[Any, str, int]] = []
    for (i, j), ks in squares.items():
        box = shapely.box(x0 + i * dx, y0 + j * dy, x0 + (i + 1) * dx, y0 + (j + 1) * dy)
        for kind in groups:
            n = sum(1 for k in ks if pts[k][2] == kind)
            if n:
                out.append((box, kind, n))
    return out


def cell_count(n: int) -> str:
    """A cell's count as a distributed copy may say it: 3 or more as the number, fewer as "fewer
    than 3"."""
    from gisele.api.household_types import K_MIN

    return f"{n:,}" if n >= K_MIN else f"fewer than {K_MIN}"


def productive(doc: Doc, d: RunData) -> Section:
    s = Section(
        "productive", "4. Productive use", "Which businesses could use the power, and how much?"
    )
    b4 = d.read("block4") or {}
    loads = b4.get("loads") or []
    if not loads:
        s.body.append(missing("productive users (block 4 found none)"))
    else:
        located = [ld for ld in loads if ld.get("lon") is not None]
        # the businesses the study places (productive use v2 and the population plan's plan) apart from the ones
        # found on the map, as Productive use draws them: a placed business is a proposal to check
        found = [ld for ld in located if ld.get("status") != PLACED]
        proposed = [ld for ld in located if ld.get("status") == PLACED]
        # in a distributed copy a business the study places, or one found without a type
        # whose premises are uncertain, is drawn as its 100 m cell; a found business of a known type
        # keeps its point
        as_cell = (
            (lambda ld: ld.get("status") != FOUND_TYPED) if d.distributed else (lambda ld: False)
        )
        pts = [(float(ld["lon"]), float(ld["lat"]), "existing") for ld in found if not as_cell(ld)]
        pts += [
            (float(ld["lon"]), float(ld["lat"]), "placed") for ld in proposed if not as_cell(ld)
        ]
        cells = business_cells(
            {
                "existing": [ld for ld in found if as_cell(ld)],
                "placed": [ld for ld in proposed if as_cell(ld)],
            }
        )
        site = d.polygon()

        def tip(ld: Mapping[str, Any]) -> str:
            return (
                f"{ld.get('type_name') or human(ld.get('type_id'))} (P): "
                f"{n0(num(ld, 'rated_kw'), 'kW')} rated, "
                f"{n0(num(ld, 'daily_kwh_year1'), 'kWh a day')} in year 1 (D)"
            )

        point_layers = []
        shown_found = [ld for ld in found if not as_cell(ld)]
        shown_placed = [ld for ld in proposed if not as_cell(ld)]
        if shown_found or not (proposed or cells):
            point_layers.append(
                maps.points(
                    f"existing productive user ({len(shown_found)})",
                    figs.C_ORANGE,
                    [(float(ld["lon"]), float(ld["lat"])) for ld in shown_found],
                    [tip(ld) for ld in shown_found],
                )
            )
        if shown_placed:
            point_layers.append(
                maps.points(
                    f"business the study places ({len(shown_placed)})",
                    figs.C_GREEN,
                    [(float(ld["lon"]), float(ld["lat"])) for ld in shown_placed],
                    [
                        f"{tip(ld)}; placed by the study, to check in the field"
                        for ld in shown_placed
                    ],
                )
            )
        for kind, label, colour in (
            ("existing", "productive users found, type not known", figs.C_ORANGE),
            ("placed", "businesses the study places", figs.C_GREEN),
        ):
            squares = [(g, n) for g, k, n in cells if k == kind]
            if squares:
                point_layers.append(
                    maps.fill(
                        f"{label}, by 100 m cell ({len(squares)})",
                        colour,
                        [g for g, _ in squares],
                        [f"{cell_count(n)} {label} in this 100 m cell" for _, n in squares],
                    )
                )
        s.body.append(
            doc.figure(
                figs.points_map(
                    {
                        "site": site,
                        "points": pts,
                        "cells": [(g, k) for g, k, _ in cells],
                        # the screen's words for each kind's cells, so print and screen agree
                        "cell_labels": {
                            "existing": "productive users found, type not known",
                            "placed": "businesses the study places",
                        },
                        "roads": d.roads(),
                        "water": d.water,
                        "buildings": d.footprints(),
                        "attribution": attribution("activities: this run"),
                    },
                    {
                        "existing": ("existing productive user", figs.C_ORANGE, "o"),
                        "placed": ("business the study places", figs.C_GREEN, "^"),
                    },
                ),
                (
                    "Productive users found in the polygon, and the businesses the study places."
                    if proposed
                    else "Productive users found in the polygon."
                )
                + (
                    " In this copy, a business the study places, or one found without a known "
                    "type, is shown as its 100 m cell; a found business of a known type keeps "
                    "its point."
                    if cells
                    else ""
                ),
                "Overture places and block 2's classes (P); block 4's types (D)",
                map_spec=maps.spec(
                    points_frame(
                        site,
                        pts + [(g.centroid.x, g.centroid.y, k) for g, k, _ in cells],
                    ),
                    [*base_layers(site, d.roads(), d.water), *point_layers],
                    attribution("activities: this run"),
                ),
            )
        )
        # one row per activity: the count, the rated power and the energy summed
        agg: dict[str, list[float]] = {}
        placed: dict[str, bool] = {}
        for ld in loads:
            name = str(ld.get("type_name") or human(ld.get("type_id")))
            a = agg.setdefault(name, [0.0, 0.0, 0.0])
            a[0] += 1
            a[1] += num(ld, "rated_kw") or 0.0
            a[2] += num(ld, "daily_kwh_year1") or 0.0
            placed[name] = placed.get(name, True) and ld.get("lon") is not None
        ordered = sorted(agg.items(), key=lambda kv: -kv[1][2])
        rows = [(name, count(a[0]), n0(a[1], "kW"), n0(a[2], "kWh a day")) for name, a in ordered]
        s.body.append(
            doc.table(
                ["activity", "users", "rated power", "energy, year 1"],
                rows,
                "Productive users in the run, by activity.",
                "block 4 (P: found; D: type loads)",
                num_cols=(1, 2, 3),
                # the row's count: P where every user of the activity was found on the map, D where
                # block 4's rules placed some
                tags=["P" if placed[name] else "D" for name, _ in ordered],
            )
        )
        prof = b4.get("daily_profile_kw") or {}
        p1 = prof.get("year1_productive")
        if p1:
            s.body.append(
                doc.figure(
                    figs.plot(figs.stacked_day, [("productive users", p1)]),
                    "Average day of productive load, year 1.",
                    "block 4, type load shapes (D)",
                )
            )
        line = lever2_line(b4)
        if line:
            s.body.append(para(line))
    years = [(num(row, "year"), num(row, "users", "p50")) for row in b4.get("by_year") or []]
    known = [(year, users) for year, users in years if year is not None and users is not None]
    if known:
        s.body.append(
            doc.figure(
                figs.plot(
                    figs.year_series,
                    [
                        (
                            "productive users",
                            [r[0] for r in known],
                            [r[1] for r in known],
                            figs.C_DARK,
                            "-",
                        )
                    ],
                    "Productive users (P50)",
                ),
                "How productive users change by year at the saved offer.",
                "Stored productive-use projection (D: uptake and growth assumptions); "
                "the median of each year's draws, not the low, central and high scenarios.",
            )
        )
    else:
        s.body.append(
            report_template.placeholder(
                "Yearly productive users: not stored for this run.",
                "The run has no stored year-by-year user counts to draw a trend.",
            )
        )
    # v8's business-cases page
    s.body.append(report_v8.mark("business-cases"))
    s.body += business_cases(doc, d)
    # each machine's margin at this edition's tariff, drawn (v8's C08)
    s.body += report_finance.machine_margins(doc, d)
    # and the other lens's business cases, margins, services and bills (v8, both lenses)
    s.body += report_finance.other_lens_business_cases(doc, d)
    return s


def lever2_line(b4: Mapping[str, Any]) -> str | None:
    """Lever 2's share in words, where the household-entrepreneur switch is on or the user entered a
    share: the user's share with the note that it is theirs, the named default, or the preset share
    a run stored before the decision carries. None where the switch is off and the share is the
    default."""
    params = b4.get("parameters") or {}
    share = params.get(f"{b4.get('scenario') or 'central'}.lever2_share") or {}
    v = share.get("value")
    if not isinstance(v, int | float):
        return None
    tag = str(share.get("tag") or "default")
    start = f"{float(v) * 100:g}% of connected households start a small business by year 5"
    if tag != "default":
        return f"Household entrepreneurs: {start}, entered by the user (U). {LEVER2_NOTE}"
    if (params.get("household_entrepreneurs") or {}).get("value") is not True:
        return None
    if float(v) == 0.0:
        return f"Household entrepreneurs: {LEVER2_SCENARIO}."
    return (
        f"Household entrepreneurs: {start}, the growth bundle's preset share this run was "
        "stored with, before the presets were withdrawn."
    )


def in_run_words(ir: Mapping[str, Any] | None) -> str:
    """How a stored case's activity is in the run: found on the ground, sized in as a
    strong candidate, or a candidate the run does not size."""
    found = int((ir or {}).get("found") or 0)
    cand = int((ir or {}).get("candidate") or 0)
    words = [f"{found} found" if found else "", "sized in" if cand else ""]
    return ", ".join(w for w in words if w) or "not in the run"


def payback_words(c: Mapping[str, Any]) -> str:
    """A venture's simple payback, the headline per activity, flagged
    where it runs past the machine's catalogue life."""
    fin = c.get("finance")
    if isinstance(fin, Mapping) and fin.get("status") == "pre-finance case":
        return "withheld: the case is its pre-finance use"
    cap = c.get("capability") or {}
    if cap.get("status") == "not computable":  # the spec's T13: named, never a guessed zero
        missing = ", ".join(str(m).replace("_usd", "").replace("_", " ") for m in cap["missing"])
        return f"not computable ({missing} missing)" if missing else "not computable"
    pb = num(c, "payback_months")
    if pb is None:
        return "does not pay back"
    text = f"{pb:,.0f} months"
    life = num(c, "lifetime_years")
    if c.get("beyond_life") and life is not None:
        text += f", longer than its {life:g}-year life"
    comp = c.get("comparability")
    if isinstance(comp, Mapping) and comp.get("status") == "reference throughput":
        text += f" (reference throughput, from year {comp.get('from_year')})"
    return text


def discount_label(cases: list[Mapping[str, Any]]) -> str:
    """The discounted payback's label, the same for every case of a document."""
    for c in cases:
        dp = c.get("discounted_payback")
        if isinstance(dp, Mapping) and dp.get("label"):
            return f"{dp['label']}."
    return ""


def discounted_words(c: Mapping[str, Any]) -> str:
    """A venture's discounted payback, beside the simple payback headline."""
    dp = c.get("discounted_payback")
    if not isinstance(dp, Mapping):
        return "n/a"
    if dp.get("status") == "pays back":
        return f"year {dp['year']}" + (", falls back later" if dp.get("later_deficit") else "")
    if dp.get("status") == "not computable":
        missing = ", ".join(str(m).replace("_usd", "").replace("_", " ") for m in dp["missing"])
        return f"not computable ({missing} missing)"
    return f"not within its {dp['horizon_years']}-year life, {usd(dp['remaining_usd'])} short"


def business_cases(doc: Doc, d: RunData) -> list[str]:
    """Each activity's business case as the run stored it, at the tariff the document's block 9
    bills a productive kWh at, and each activity's bill for the design year. A run without stored
    cases says why."""
    from gisele.api import productive_cases as pc

    # computed once a document, so C08's bars read this table's result
    shown = report_finance.productive_document(d)
    if shown is None:
        return [
            "<div class='missing'>This run stores no business cases: productive use v2 was not "
            "on, or the run was computed before the cases were stored with it. A run now stores "
            "each activity's case and its bill.</div>"
        ]
    t = float(shown["tariff_usd_kwh"])
    ratio = float(shown["productive_tariff_ratio"])
    point = headline(d).get("tariff")
    whose = (
        "the verdict's tariff"
        if point is not None and abs(point * ratio - t) < 5e-5
        else "the offer's tariff"
    )
    at = (
        f"at {tariff(t)}, the tariff block 9 bills a productive kWh at ({whose} times the "
        f"productive tariff ratio {ratio:g}), on {d.sizing}"
    )
    cases = shown["business_cases"]
    out: list[str] = []

    def kind(c: Mapping[str, Any]) -> str:
        return str((c.get("parts") or {}).get("kind") or "not computed")

    ventures = [c for c in cases if kind(c) == "venture"]
    if ventures:
        out.append(
            doc.table(
                [
                    "activity",
                    "in the run",
                    "investment",
                    "revenue a year",
                    "electricity a year",
                    "margin a year",
                    "simple payback",
                    "discounted payback",
                ],
                [
                    (
                        str(c.get("name")),
                        in_run_words(c.get("in_run")),
                        usd(num(c, "capex_usd")),
                        usd(num(c, "revenue_usd")),
                        usd(num(c, "electricity_usd")),
                        usd(num(c, "margin_usd")),
                        payback_words(c),
                        discounted_words(c),
                    )
                    for c in ventures
                ],
                f"Business case per activity {at}. A potential, never a forecast. Simple "
                "payback is the headline. The discounted payback is over the machine's "
                "catalogue life, at year end, "
                + (
                    f"at {pct(shown['lens_rate'], 1)} real, "
                    if shown.get("lens_rate") is not None
                    else "with no rate (not computable), "
                )
                + discount_label(cases),
                "productive use v2's catalogue and block 4's features, stored with the run (D)",
                num_cols=(2, 3, 4, 5),
            )
        )
    others = [c for c in cases if kind(c) in ("service", "dryer", "anchor")]
    if others:

        def bill(c: Mapping[str, Any]) -> float | None:
            if kind(c) == "anchor":
                r = num(c, "revenue_usd")
                return None if r is None else r / 12.0
            return num(c, "bill_usd_month")

        def fuel(c: Mapping[str, Any]) -> str:
            f = c.get("fuel_spend_usd_month")
            return f"{usd(f[0])} to {usd(f[1])}" if isinstance(f, list | tuple) else "n/a"

        out.append(
            doc.table(
                ["activity", "in the run", "energy a month", "bill a month", "generator spend"],
                [
                    (
                        str(c.get("name")),
                        in_run_words(c.get("in_run")),
                        n0((num(c, "kwh_year") or 0.0) / 12.0, "kWh"),
                        usd(bill(c), 2),
                        fuel(c),
                    )
                    for c in others
                ],
                f"Services, the dryer and anchors {at}: their use, their bill and the generator "
                "spend a service would replace, never a profit (PRODUSE found none on average).",
                "productive use v2's catalogue, stored with the run (D)",
                num_cols=(2, 3),
            )
        )
    b = shown["bills"]
    if b["rows"]:
        rate = shown["payment_rate"]

        def collected(v: float | None) -> str:
            return usd(v) if v is not None else "n/a"

        rows = [
            (
                str(r["name"]),
                human(r["kind"]),
                count(r["units"]) if r["units"] is not None else "",
                n0(r["kwh"], "kWh"),
                usd(r["usd_month"]),
                usd(r["usd_year"]),
                collected(r.get("collected_usd_year")),
            )
            for r in b["rows"]
        ]
        rows.append(
            (
                "Total",
                "",
                "",
                n0(b["kwh"], "kWh"),
                usd(b["usd_year"] / 12.0),
                usd(b["usd_year"]),
                collected(b.get("collected_usd_year")),
            )
        )
        unallocated = (
            f" The row '{pc.UNALLOCATED_NAME}' is productive energy in block 4's load that no "
            "activity row carries."
            if any(r["kind"] == "unallocated" for r in b["rows"])
            else ""
        )
        mismatch = (
            " The activity rows hold more energy than block 4's load that year: they are "
            "shown as stored and do not reconcile."
            if b.get("mismatch")
            else ""
        )
        residual = b.get("residual_kwh")
        if b.get("reconciliation") == "reconciled within the display threshold" and residual:
            mismatch += (
                f" The total is block 9's billed energy; the activity rows differ from it by "
                f"{residual:+.2f} kWh, below the 0.5 kWh display threshold."
            )
        out.append(
            doc.table(
                [
                    "activity",
                    "how",
                    "users",
                    "energy billed a year",
                    "bill a month",
                    "bill a year",
                    "collected a year",
                ],
                rows,
                f"Each activity's bill in year {b['year']} at {tariff(t)}: the productive energy "
                "block 9 bills that year, block 4's by activity less the customers the connection "
                "cost cap leaves out and the energy not served."
                + unallocated
                + mismatch
                + (
                    f" Block 9 collects {pct(rate)} of the gross bill, its payment rate, once."
                    if rate is not None
                    else ""
                )
                + f" {b['basis_note']}",
                "block 4's kWh by activity and load, block 6's unserved share, block 9's tariff "
                "and payment rate (D)",
                num_cols=(2, 3, 4, 5, 6),
            )
        )
    return out


BIOMASS_GENSET = {"residues": "gasifier genset", "dung": "biogas genset"}
# The other sources block 6 sizes, each provisional until the verdict after its validation
OTHER_SOURCES = (
    ("wind_kw", "Wind (provisional)"),
    ("gasifier_kw", "Gasifier genset (provisional)"),
    ("biogas_kw", "Biogas genset (provisional)"),
    ("hydro_kw", "Hydro (provisional)"),
)


def npc_label(sizes: Mapping[str, Any]) -> str:
    """The NPC row's label names what it prices: PV, battery and generator, then each other source
    the run sized. A run without them keeps the label it had."""
    parts = ["PV", "battery", "generator"]
    parts += [
        name
        for key, name in (
            ("wind_kw", "wind"),
            ("gasifier_kw", "gasifier genset"),
            ("biogas_kw", "biogas genset"),
            ("hydro_kw", "hydro"),
        )
        if num(sizes, key) is not None
    ]
    return (
        f"Net present cost of the generation system ({', '.join(parts)}, fuel and O&M; "
        "network and connections excluded)"
    )


def biomass_units_line(u: dict[str, Any]) -> str:
    """The run's whole biomass units in one provisional line, each route bought or its label, and
    the store the chosen gasifier buys (block 8 bills it)."""
    labels = u.get("labels") or {}
    parts = []
    for pool, kw in (u.get("chosen") or {}).items():
        name = BIOMASS_GENSET.get(str(pool), str(pool))
        if isinstance(kw, (int, float)) and kw > 0:
            parts.append(f"one {kw:g} kWe {name}")
        else:
            text = str((labels.get(pool) or {}).get("text") or "none built")
            parts.append(f"no {name} ({text})")
    line = "Biomass in whole commercial unit sizes, provisional: " + ("; ".join(parts) or "none")
    store = u.get("store_bought") or {}
    if store:
        line += (
            f". The gasifier genset's seasonal store is {int(store.get('area_m2') or 0):,} m2 "
            f"of open-sided roofed shed at USD {float(store.get('usd_m2') or 0):g} a m2, "
            "bought once and billed with the costs"
        )
    lp = str((u.get("store_basis") or {}).get("lp") or "")
    return line + (f". As built, {lp}." if lp else ".")


def supply(doc: Doc, d: RunData) -> Section:
    s = Section("supply", "5. Resource and supply", "What system serves the demand?")
    b5 = d.read("block5") or {}
    b6 = d.br("block6") or {}
    if everyone := everyone_line(d.read("block3") or {}):
        s.body.append(para(everyone))
    res = d.parquet("block5", "resource_8760.parquet")
    # the solar year the run sized on, with its tag: M for PVGIS, P for NASA POWER's year by the
    # Study options switch
    sun = solar_of(b5)
    letter = TAG_LETTER.get(str(sun.get("tag")), "P")
    src_text = str(sun.get("label") or "PVGIS")
    if sun.get("source"):
        # the body names the year, its tag rides with the figure's source in Annex B and the
        # info button, as every other figure's does
        said = (
            f"The supply is sized on {src_text}'s typical solar year."
            if sun["source"] == "pvgis"
            else f"The supply is sized on {src_text}'s year: PVGIS gave no year for this "
            "point and the study's options allowed NASA POWER's in its place."
        )
        s.body.append(para(said))
    if res is not None and "typical" in res.column_names:
        typ = np.asarray(res.column("typical").to_numpy(), dtype=float)
        edges = np.cumsum([0] + [md * 24 for md in MONTH_DAYS])
        monthly = [float(typ[edges[i] : edges[i + 1]].sum()) for i in range(12)]
        unit = "kWh per kWp" if max(monthly) < 1000 else "Wh per Wp"
        s.body.append(
            doc.figure(
                figs.plot(figs.monthly_bars, monthly, unit, figs.C_ORANGE),
                "PV output of 1 kWp by month, typical year.",
                f"{src_text} ({letter})",
            )
        )
    else:
        s.body.append(missing("the solar resource (block 5)"))
    if not b6 or b6.get("status") not in (None, "computed"):
        s.body.append(missing("the supply sizing (block 6)"))
        return s
    sizes = b6.get("sizes") or {}
    npc = b6.get("npc") or {}
    rows = [
        ("PV array", n0(num(sizes, "pv_kwp"), "kWp"), "D"),
        ("PV inverter", n0(num(sizes, "pv_inverter_kw"), "kW"), "D"),
        ("Battery, usable", n0(num(sizes, "battery_kwh_usable"), "kWh"), "D"),
        ("Battery inverter", n0(num(sizes, "battery_inverter_kw"), "kW"), "D"),
        (
            "Generator",
            n0(num(sizes, "genset_kw"), "kW") if num(sizes, "genset_kw") else "none",
            "D",
        ),
        # The sources the capital cost prices, so the sizes and the capex agree; only where the run
        # sized them
        *(
            (label, n0(num(sizes, key), "kW") if num(sizes, key) else "none built", "D")
            for key, label in OTHER_SOURCES
            if num(sizes, key) is not None
        ),
        ("Diesel share of energy", pct(num(b6, "shares", "diesel"), 1), "D"),
        # each unserved share with its dispatch: the sizing's, and the minimum-load replay the
        # reliability cap is checked on, where one ran
        ("Unserved share, the sizing's dispatch", pct(num(b6, "shares", "unserved"), 2), "D"),
        *(
            (("Unserved share, minimum-load replay", pct(replay, 2), "D"),)
            if (replay := num(b6, "shares", "unserved_replay")) is not None
            else ()
        ),
        ("Generation cost (levelised)", tariff(num(b6, "lcoe_usd_kwh")), "D"),
        (npc_label(sizes), usd(num(npc, "total")), "D"),
    ]
    # the sizing's service figures (its diesel and unserved shares) start v8's service page; the
    # plants page sets the two plants' sizes out side by side (T12 and C13)
    s.body.append(report_v8.mark("service"))
    s.body.append(
        doc.table(
            ["component", "size"],
            [r[:2] for r in rows],
            f"Supply sizing, design year {int(num(b6, 'design_year') or 0)}.",
            f"block 6, {d.sizing} (D: costs and efficiencies)",
            num_cols=(1,),
        )
    )
    if (num(sizes, "hydro_kw") or 0.0) > 0:
        # on every view with a hydro cost: the table lists hydro beside the generation cost and the
        # NPC, its cost provisional. At 0 kW the run builds none and prints no hydro cost, so no
        # line
        s.body.append(para(HYDRO_PROVISIONAL))
    units = (b6.get("biomass") or {}).get("units")
    if isinstance(units, dict):
        # Biomass bought in whole units, with the Biomass reading switch on
        s.body.append(para(biomass_units_line(units)))
    # v8's C14 and C15, on the dispatch page
    s.body.append(report_v8.mark("dispatch"))
    fw = b6.get("first_week") or {}
    if fw.get("load"):
        # the week's most typical day: the day whose load is closest to the week's mean day
        load = np.asarray(fw["load"], dtype=float)
        days = len(load) // 24
        mean_day = load[: days * 24].reshape(days, 24).mean(axis=0)
        best = int(
            np.argmin([np.abs(load[i * 24 : (i + 1) * 24] - mean_day).sum() for i in range(days)])
        )
        sl = slice(best * 24, (best + 1) * 24)
        day = {
            k: list(np.asarray(fw[k], dtype=float)[sl])
            for k in ("load", "pv_used", "battery_net", "genset", "soc")
        }
        mx = max(np.asarray(fw["soc"], dtype=float).max(), 1e-9)
        if mx > 1.5:  # stored in kWh: as a share of the usable capacity
            cap = num(sizes, "battery_kwh_usable") or mx
            day["soc"] = [v / cap for v in day["soc"]]
        s.body.append(
            doc.figure(
                figs.plot(figs.dispatch_day, day),
                "A typical day of dispatch in the first week of the design year.",
                "block 6, hourly dispatch (D)",
                dispatch_spec=dispatch_spec(d, best),
            )
        )
    e = b6.get("energy_kwh") or {}
    # each part keeps its colour when another is zero and drops out
    parts = [
        ("PV used", num(e, "pv_used"), figs.C_ORANGE),
        ("battery discharge", num(e, "battery_discharge"), figs.C_DARK),
        ("generator", num(e, "genset"), figs.C_RED),
        ("PV spilled", num(e, "pv_curtailed"), figs.C_GREY),
        ("network losses", num(e, "network_losses"), figs.C_LIGHT),
        ("unserved", num(e, "unserved"), figs.C_GREEN),
    ]
    shown = [(a, float(b), c) for a, b, c in parts if b]
    if shown:
        s.body.append(
            doc.figure(
                figs.plot(
                    figs.hbars,
                    [(a, b) for a, b, _ in shown],
                    "kWh a year",
                    [c for _, _, c in shown],
                ),
                "Annual energy balance of the supply.",
                "block 6 (D)",
            )
        )
    return s


def network(doc: Doc, d: RunData) -> Section:
    s = Section("network", "6. Network", "How are the customers connected?")
    b7 = d.br("block7") or {}
    net = d.network()
    if not net:
        s.body.append(missing("the distribution network (block 7)"))
        return s
    by: dict[str, list[Any]] = {}
    for g, p in net:
        by.setdefault(str(p.get("conductor") or "LV"), []).append(g)
    drops = d.geo_layer(f"block7@{d.lens}", "drops") or d.geo_layer("block7", "drops")
    ids = {str(p.get("id")) for _, p in drops}
    # each building connected or why not, in the Network map's words: what block 7 leaves out
    # (beyond reach, over the cost cap), the households that don't take up at the offer, and a
    # homestead's other buildings with their household
    beyond = {
        str(p.get("id"))
        for name in ("unreachable", "not_connected")
        for _, p in (d.geo_layer(f"block7@{d.lens}", name) or d.geo_layer("block7", name))
    }
    b3 = d.read("block3") or {}
    households = customers_of(b3, d.read("block4") or {}).households
    blds = d.buildings()
    meter_of = meters_of(blds)
    groups: dict[str, list[Any]] = {}
    # every building counted once, in the entry that paints it, the households in each beside them
    # (connected, not taking up and beyond add up to the buildings map's households), the connected
    # customers that hold no household by their kind, and the buildings block 7 itself leaves out
    counts: dict[str, int] = {}
    classes: dict[str, int] = {}
    not_taking_up = beyond_households = left_out = 0
    connected_buildings = connected_households = 0
    connected_others: dict[str, int] = {}
    entry_of: dict[str, str] = {}  # each building's entry, for the screen's map
    for b in blds:
        kind = reach_kind(b, meter_of, ids, beyond, set(households))
        label = kind if kind is not None else other_kind(b, meter_of)
        if b.get("geom") is not None:
            groups.setdefault(label, []).append(b["geom"])
        counts[label] = counts.get(label, 0) + 1
        bid = str(b.get("id"))
        entry_of[bid] = label
        hh = households.get(bid)
        if label == figs.CONNECTED:
            if hh is not None:
                connected_buildings += 1
                connected_households += hh
            else:
                ck = customer_kind(b)
                connected_others[ck] = connected_others.get(ck, 0) + 1
        elif label == figs.NOT_TAKING_UP:
            not_taking_up += hh or 0
        elif label == figs.BEYOND:
            beyond_households += hh or 0
            left_out += bid in beyond
        if label == figs.NOT_HOME:
            classes[str(b.get("class"))] = classes.get(str(b.get("class")), 0) + 1
    # each entry's note in the app's words (`ReachEntries` and `OtherEntries`)
    notes = {
        k: many(v, "building") if k in figs.REACH_STYLE else f"{v:,}" for k, v in counts.items()
    }
    for entry in figs.REACH_STYLE:
        notes.setdefault(entry, many(0, "building"))
    parts = (
        [
            many(connected_households, "household")
            if connected_buildings == connected_households
            else f"{many(connected_buildings, 'building')} with "
            f"{many(connected_households, 'household')}"
        ]
        if connected_buildings
        else []
    )
    parts += [
        customer_words(k, v)
        for k, v in sorted(connected_others.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    if parts:
        notes[figs.CONNECTED] += ": " + ", ".join(parts)
    notes[figs.NOT_TAKING_UP] += f", {many(not_taking_up, 'household')}"
    if beyond_households:
        notes[figs.BEYOND] += f", {many(beyond_households, 'household')}"
    if left_out != counts.get(figs.BEYOND, 0):
        notes[figs.BEYOND] += f", {left_out:,} left out by block 7"
    if classes:
        notes[figs.NOT_HOME] = class_text(classes)
    tariff = num(b3, "offer", "tariff_usd_per_kwh")
    seen = seen_of(d)

    def by_reach(ks: list[int]) -> tuple[str, str]:
        hh = {figs.CONNECTED: 0, figs.NOT_TAKING_UP: 0, figs.BEYOND: 0}
        for k in ks:
            e = entry_of.get(seen.homes[k][3])
            if e in hh:
                hh[e] += seen.homes[k][2]
        total = sum(hh.values())
        share = hh[figs.CONNECTED] / total if total else 0.0
        return figs.ramp(share), (
            f"{homes_words(len(ks), total)}: {hh[figs.CONNECTED]:,} connected, "
            f"{hh[figs.NOT_TAKING_UP]:,} not connecting at the offer, "
            f"{hh[figs.BEYOND]:,} beyond reach or over the connection cost cap (D)"
        )

    site = d.polygon()
    ph = d.power_house()
    # a click on a line names its feeder, with block 7's own row for it
    rows = b7.get("feeders") or []
    fids = [r.get("feeder") for r in rows]
    # an MV and LV design numbers its feeders within each cluster, so a number names one
    # feeder only when no two rows share it
    feeder_row = (
        {int(f): r for f, r in zip(fids, rows, strict=True)} if len(set(fids)) == len(fids) else {}
    )
    lines_of: dict[str, tuple[list[Any], list[str]]] = {}
    for g, p in net:
        cond = str(p.get("conductor") or "LV")
        geoms, tips = lines_of.setdefault(cond, ([], []))
        geoms.append(g)
        tips.append(feeder_words(p.get("feeder"), feeder_row, cond))
    lv = [
        maps.line(
            f"LV {cond} mm²",
            figs.LV_LINE,
            geoms,
            tips,
            width=round(0.8 + 0.025 * figs._mm2(cond), 2) if figs._mm2(cond) else 1.4,
        )
        for cond, (geoms, tips) in sorted(lines_of.items(), key=lambda kv: figs._mm2(kv[0]))
    ]
    s.body.append(
        doc.figure(
            figs.network_map(
                {
                    "site": d.polygon(),
                    "focus": d.focus(),
                    "lines_by_type": by,
                    # a service drop ends at its building, a home's among them
                    "drops": [] if d.distributed else [g for g, _ in drops],
                    "buildings": {} if d.distributed else groups,
                    "counts": counts,
                    "notes": notes,
                    "power_house": d.power_house(),
                    "roads": d.roads(),
                    "attribution": attribution("network: this run"),
                    "no_buildings": d.distributed,
                }
            ),
            (
                "The distribution network by conductor and the generation site"
                if d.distributed
                else "The distribution network by conductor, the generation site and the "
                "buildings it connects, with why each other building is not connected"
            )
            + drawn_at(tariff, d.lens)
            + ".",
            "block 7's routed design (D: conductor catalogue; P: roads)",
            map_spec=maps.spec(
                figs.pad_bounds(d.focus() or site.bounds),
                [
                    *base_layers(site, d.roads(), ()),
                    cell_layer(
                        seen,
                        f"households, in {CELL_M:.0f} m cells, by the share connected",
                        by_reach,
                        ramp=(figs.ramp(0), figs.ramp(1)),
                    ),
                    *facility_layers(seen, lambda _kind, bid: entry_of.get(bid, _kind)),
                    *lv,
                    maps.points(
                        "the power house", figs.INK, [ph] if ph else [], ["The power house (D)"]
                    ),
                ],
                attribution("network: this run"),
                CELLS_NOTE,
            ),
        )
    )
    # each conductor's length as block 7 stores it, the Network page's bill to the metre: never a
    # length measured from a drawn line (v8's rule too)
    rows = cable_rows(b7)
    s.body.append(
        doc.table(
            ["quantity", "length or count"],
            rows,
            "Line lengths by type.",
            "block 7 (D)",
            num_cols=(1,),
        )
    )
    el = b7.get("electrical") or {}
    vmin = num(el, "v_min_pu")
    s.body.append(report_v8.mark("checks"))
    checks = network_checks(el)
    if checks:
        s.body.extend(para(t) for t in checks)
    else:
        s.body.append(
            "<div class='slot'><b>Engineering checks.</b> "
            + (f"The lowest voltage in the design is {vmin:.3f} pu. " if vmin is not None else "")
            + "The full voltage-drop and loading checks by feeder are being built; they will appear here.</div>"
        )
    return s


def cable_name(name: str) -> str:
    """A conductor's name as the Network page writes it (`cableName`)."""
    name = re.sub(r"^ABC\s+", "Aerial bundled cable ", name)
    name = re.sub(r"(\d+)x(\d+)$", r"\1 × \2 mm²", name)
    return re.sub(r"^ACSR\s+", "Aluminium conductor, steel reinforced ", name)


def cable_rows(b7: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The network's lengths as block 7 stores them, in the Network page's words and
    precision: each conductor's LV and MV cable, the LV total per circuit, and the service
    drops the bill counts."""

    def metres(v: Any) -> str:
        x = num(v) if isinstance(v, Mapping) else (float(v) if isinstance(v, int | float) else None)
        return "n/a" if x is None else f"{x:,.1f} m"

    rows = [
        (f"LV cable: {cable_name(str(k))}", metres(v)) for k, v in (b7.get("cable_m") or {}).items()
    ]
    rows += [
        (f"MV cable: {cable_name(str(k))}", metres(v))
        for k, v in (b7.get("mv_cable_m") or {}).items()
    ]
    total = num(b7, "lengths", "cable_total_m")
    if total is not None:
        rows.append(("Total LV cable, per circuit", n0(total, "m")))
    drops = num(b7, "bill", "service_drops")
    if drops is not None:
        rows.append(("Service drops", count(drops)))
    return rows


def network_checks(el: Mapping[str, Any]) -> list[str]:
    """Block 7's network checks in two sentences: every feeder against the country's supply
    tolerance, and each motor start that is flagged; none on a run from before the checks."""
    out: list[str] = []
    vc = el.get("voltage_check") or {}
    if vc.get("country_tolerance") is not None:
        over = vc.get("feeders_over_country_limit") or []
        out.append(
            f"Every feeder is checked at the design-horizon load against the country's "
            f"{float(vc['country_tolerance']):.0%} supply tolerance ({vc.get('country_basis')}): "
            + (
                f"{len(over)} over it."
                if over
                else f"all {vc.get('feeders_checked')} within it, the design being sized to "
                f"{float(vc.get('design_drop_limit') or 0):.0%}."
            )
        )
    ms = el.get("motor_starting") or {}
    flags = [str(r["flag"]) for r in ms.get("rows") or [] if r.get("flag")]
    if flags:
        out.append(
            (
                "Motor starts flagged (the costs include each fix on the network): "
                if ms.get("costed")
                else "Motor starts flagged (the fixes are proposals the costs do not include): "
            )
            + "; ".join(flags)
            + "."
        )
    elif ms.get("rows"):
        n = len(ms["rows"])
        out.append(f"{n} motor load{'s' if n != 1 else ''} checked at start; none flagged.")
    return out


def costs(doc: Doc, d: RunData) -> Section:
    s = Section("costs", "7. Costs", "What does it cost to build and run?")
    b8 = d.br("block8") or {}
    lines = b8.get("capex_lines") or []
    if not lines:
        s.body.append(missing("the costs (block 8)"))
        return s
    groups: dict[str, float] = {}
    for ln in lines:
        groups[human(ln.get("group"))] = groups.get(human(ln.get("group")), 0.0) + float(
            num(ln, "amount_usd") or 0
        )
    parts = sorted(groups.items(), key=lambda kv: -kv[1])
    s.body.append(
        doc.figure(
            figs.plot(figs.stacked_bar, parts, "USD"),
            "Capital cost by component.",
            "block 8, cost catalogue (D: global placeholders unless quoted)",
        )
    )
    h = headline(d)
    rows = [
        ("Capital cost, total", usd(h["capex"])),
        ("Cost per connection", usd(h["per_connection"])),
        (
            "Operating cost per customer, a month",
            usd(num(b8, "headlines", "opex_per_customer_month"), 2),
        ),
        ("Levelised cost of service (all costs)", tariff(h["lcos"])),
        ("Generation cost (supply only)", tariff(h["lcoe_gen"])),
    ]
    # the track from the nearest mapped road to the plot, when block 8 says either way
    track = next((ln for ln in lines if ln.get("line") == "access_track"), None)
    unpriced = next(
        (str(n) for n in b8.get("notes") or [] if str(n).startswith(UNPRICED_TRACK)), None
    )
    if track is not None:
        km = float(track.get("quantity") or 0.0)
        rows.append((ACCESS_ROW, f"{usd(num(track, 'amount_usd'))} ({km:,.2f} km)"))
    elif unpriced is not None:
        rows.append((ACCESS_ROW, "not priced: " + unpriced[len(UNPRICED_TRACK) :]))
    s.body.append(
        doc.table(
            ["quantity", "value"], rows, "Headline costs.", "blocks 6 and 8 (D)", num_cols=(1,)
        )
    )
    items = [
        ("ESMAP best-in-class, 2018", 0.55),
        ("ESMAP best-in-class, 2021", 0.38),
        ("ESMAP best-in-class, 2025", 0.30),
    ]
    colors = [figs.C_GREY] * len(items)
    caption = "The site's levelised cost against ESMAP's mini-grid cost trajectory."
    if h["lcos"] is not None:
        items.insert(0, ("this site", h["lcos"]))
        colors.insert(0, figs.C_DARK)
    else:
        caption += " This site: not computed."
    s.body.append(
        doc.figure(
            figs.plot(
                figs.hbars,
                items,
                "levelised cost, USD/kWh",
                colors,
            ),
            caption,
            "block 8 (D); ESMAP (2022), Mini Grids for Half a Billion People, p. xxvi (PDF p. 28) (R)",
        )
    )
    # the other lens's capital cost by component, as v8 sets both lenses in each edition
    s.body += report_finance.other_lens_costs(doc, d)
    return s


def ratio(x: float | None, none: str = "n/a") -> str:
    return none if x is None else f"{x:,.2f}"


def years_text(ys: Sequence[int]) -> str:
    if not ys:
        return "none"
    w = [str(y) for y in ys]
    return w[0] if len(w) == 1 else f"{', '.join(w[:-1])} and {w[-1]}"


def investor_rows(b9: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The investor's debt and equity from block 9's headline metrics: what every run computes,
    shown, no number moved. A run with no debt reads so."""
    m = (b9.get("metrics") or {}).get("headline") or {}
    if not m:
        return []
    covenant = num(b9, "parameters", "dscr_covenant", "value")
    serviced = m.get("dscr_min") is not None
    no_debt = "no year services debt"
    return [
        ("Project return, real", pct(m.get("project_irr_real"), 1)),
        ("Equity return, real", pct(m.get("equity_irr_real"), 1)),
        ("Lowest debt cover (DSCR)", ratio(m.get("dscr_min"), no_debt)),
        ("Average debt cover", ratio(m.get("dscr_avg"), no_debt)),
        (
            f"Years below {minimum_cover_words(covenant)}"
            if covenant is not None
            else "Years below the minimum cover",
            years_text(m.get("covenant_breach_years") or []) if serviced else no_debt,
        ),
        ("Loan life cover (LLCR)", ratio(m.get("llcr"), "no loan drawn")),
    ]


def local_rate(b9: Mapping[str, Any]) -> tuple[str, float] | None:
    """The country's currency and block 9's year-0 rate, the local view's."""
    cur = b9.get("currency") or {}
    code, fx0 = cur.get("currency"), cur.get("fx0")
    if not code or not isinstance(fx0, (int, float)) or fx0 <= 0:
        return None
    return str(code), float(fx0)


def local_money(x: float | None, code: str, fx0: float) -> str:
    """An amount in the local view: the country's currency first, the USD beside."""
    return "n/a" if x is None else f"{code} {x * fx0:,.0f} (USD {x:,.0f})"


def local_tariff(x: float | None, code: str, fx0: float) -> str:
    return "n/a" if x is None else f"{code} {x * fx0:,.2f} a kWh ({x:,.2f} USD/kWh)"


def business(doc: Doc, d: RunData) -> Section:
    s = Section("business", "8. Tariff and business model", "Who pays, and how much?")
    s.body.append(subsidy_figure(doc, d))
    rows = []
    loop_rows = []
    # a lens stored before the grant headline shows the tariff shortfall alone
    before_any = False
    for lens in ("planner", "investor"):
        aff = d.read(f"affordability@{lens}") or {}
        rng = d.read(f"affordability_range@{lens}")
        if aff and rng is not None:
            from gisele.api.affordability import with_range

            aff = with_range(aff, rng, "done")
        point = loop_point(aff)
        at_aff = affordable_point(d, lens)
        b8 = d.read(f"block8@{lens}") or {}
        b9 = d.read(f"block9@{lens}") or {}
        if not aff and not b9:
            continue
        capex = usd(num(b8, "headlines", "capex_total"))
        rate = pct(num(b9, "metrics", "headline", "lens_rate"), 1)
        lens_before = bool(at_aff["before_grant"] or point["before_grant"])
        before_any = before_any or lens_before
        meet = headline_value(point, lens_before)
        rows.append(
            (
                human(lens),
                tariff(at_aff["tariff"]),
                "n/a" if lens_before else usd(at_aff["grant"]),
                usd(at_aff["shortfall"]),
                count(at_aff["connections"]),
                (
                    f"{tariff(point['tariff'])}, {SHORTFALL_LABEL if lens_before else 'grant'} "
                    f"{usd(meet)}"
                    if point["kind"] == "fixed_point"
                    else "never meet"
                    if point["kind"] == "least_subsidy"
                    else "n/a"
                ),
                capex,
                rate,
            )
        )
        loop_rows.append(
            (
                human(lens),
                tariff(point["tariff"]),
                "n/a" if lens_before else usd(point["grant"]),
                usd(point["shortfall"]),
                count(point["connections"]),
                capex,
                rate,
            )
        )
    shortfall_head = f"{SHORTFALL_LABEL}, per connection"
    note = f" {BEFORE_GRANT}" if before_any else ""
    if rows and any(r[2] != "n/a" or r[3] != "n/a" for r in rows):
        # the grant at the tariff households can afford leads, the tariff shortfall and the
        # cost-covering tariff beside it
        s.body.append(
            doc.table(
                [
                    "lens",
                    "affordable tariff",
                    "grant per connection there",
                    shortfall_head,
                    "connections there",
                    "where price and uptake meet",
                    "capital cost",
                    "discount rate",
                ],
                rows,
                "Planner and investor side by side: the grant at the tariff households can "
                "afford, the headline, the present value of the tariff shortfall on billed sales "
                "beside it, and where price and uptake meet, the tariff that covers the cost."
                f"{note}",
                "affordability loop and blocks 8 and 9 under each lens (D)",
                num_cols=(1, 2, 3, 4, 6, 7),
            )
        )
    elif loop_rows:
        # a run stored before the loop kept its affordable point reads as it did
        s.body.append(
            doc.table(
                [
                    "lens",
                    "tariff",
                    "grant per connection",
                    shortfall_head,
                    "connections",
                    "capital cost",
                    "discount rate",
                ],
                loop_rows,
                f"Planner and investor side by side.{note}",
                "affordability loop and blocks 8 and 9 under each lens (D)",
                num_cols=(1, 2, 3, 4, 5, 6),
            )
        )
    in_local = local_rate(d.br("block9") or {})
    if "local" in d.views and in_local is not None:
        code, fx0 = in_local
        local_rows = []
        for lens in ("planner", "investor"):
            at_aff = affordable_point(d, lens)
            b8 = d.read(f"block8@{lens}") or {}
            if not at_aff or at_aff.get("tariff") is None:
                continue
            lens_before = bool(at_aff["before_grant"])
            local_rows.append(
                (
                    human(lens),
                    local_tariff(at_aff["tariff"], code, fx0),
                    "n/a" if lens_before else local_money(at_aff["grant"], code, fx0),
                    local_money(at_aff["shortfall"], code, fx0),
                    local_money(num(b8, "headlines", "capex_total"), code, fx0),
                )
            )
        if local_rows:
            s.body.append(
                doc.table(
                    [
                        "lens",
                        "affordable tariff",
                        "grant per connection there",
                        f"{SHORTFALL_LABEL}, per connection",
                        "capital cost",
                    ],
                    local_rows,
                    f"The same in {code}, at block 9's year-0 rate of {fx0:,.2f} {code} per USD, "
                    "the USD beside each amount.",
                    "blocks 8 and 9, the country table's exchange rate (D)",
                    num_cols=(1, 2, 3, 4),
                )
            )
    pay = []
    for lens in ("planner", "investor"):
        p = payment_at(d.read(f"affordability@{lens}") or {})
        if p:
            pay.append(payment_row(lens, p))
    if pay:
        # the consumption's levels are the national survey's, read at the site's households' wealth
        # ranks; only the ranks and the household size are the site's
        cons = ((d.br("block3") or {}).get("wealth") or {}).get("consumption") or {}
        survey = f" ({cons['distribution']})" if cons.get("distribution") else ""
        s.body.append(
            doc.table(
                [
                    "lens",
                    "tariff",
                    "monthly payment, P50 (P10 to P90)",
                    "upfront, its own line",
                    "share of consumption, P50 (P20 to P80)",
                ],
                pay,
                "The monthly payment per connected household beside the cost per kWh: the "
                "tariff's bill of each connected household's monthly kWh in the year it "
                "connects, the connection fee and wiring apart. The share is against the "
                "site's household consumption at matched quantiles, not the same household. "
                "That consumption is not measured at the site: its households are placed by "
                "the relative wealth index on the national consumption distribution"
                f"{survey}, so their ranks and household size are the site's and the levels "
                "the country's. 5% and 10% are the normative thresholds of the Off-Grid Solar "
                "Market Trends Report 2026, p.34 (R). The share of households above each line "
                "is not available: no household-level pairing.",
                "affordability loop at its point under each lens, block 3's households and "
                "consumption (D); lines ESMAP, GOGLA and Dalberg 2026 (R)",
                num_cols=(1, 2, 3, 4),
                # each row is the loop's payment and share (D); the lines (R) are the caption's
                tags=["D"] * len(pay),
            )
        )
    if "regulator" in d.views:
        # no network: the regulated tariff's gap is priced without one (the label is above)
        line = None if no_network(d) else regulator_line(d.br("block9") or {}, d.site.get("iso3"))
        if line:
            s.body.append(f"<p class='regulator'>{esc(line)}</p>")
    t = d.parquet(f"block9@{d.lens}", "annual.parquet") or d.parquet("block9", "annual.parquet")
    if t is not None and t.num_rows:
        years = t.column("year").to_pylist()

        def get(c: str) -> Any:
            if c in t.column_names:
                return np.asarray(t.column(c).to_numpy(), dtype=float)
            return np.zeros(len(years))

        rows_cf = {
            "revenue": get("revenue_real_usd"),
            "operating cost": -get("opex_real_usd") - get("collection_real_usd"),
            "capital cost": -get("capex_real_usd"),
            "replacements": -get("replacement_real_usd"),
            "grants and support": get("grants_real_usd") + get("public_support_real_usd"),
        }
        proj = get("project_real_usd")
        s.body.append(
            doc.figure(
                figs.plot(figs.cashflow, years, rows_cf, list(np.cumsum(proj))),
                "Cash flow over the project life, real USD.",
                f"block 9, {human(d.lens)} (D)",
            )
        )
    else:
        s.body.append(missing("the cash flow (block 9)"))
    nn_investor = no_network(d, "investor")
    inv = [] if nn_investor else investor_rows(d.read("block9@investor") or {})
    if nn_investor:
        s.body.append(label_note(f"the investor's debt and equity: {nn_investor}"))
    if inv:
        s.body.append(
            doc.table(
                ["investor lens", "value"],
                inv,
                "The investor's debt and equity: the project and equity returns, the debt cover "
                "in each year that services debt (its lowest and its average, and the years "
                "below the minimum cover), and the loan life cover, the cash available for debt "
                "service over the loan's life at the debt rate over the loan.",
                "block 9, investor lens (D)",
                num_cols=(1,),
            )
        )
    b9 = d.br("block9") or {}
    # no network: each operating model's gap and tariff are priced without one
    om = [] if no_network(d) else b9.get("operating_models") or []
    if om:
        rows_om: list[tuple[str, ...]] = [
            (
                human(m.get("model")),
                usd(num(m, "capital_gap_per_connection_usd")),
                tariff(num(m, "cost_reflective_usd_kwh")),
                human(m.get("status")),
            )
            for m in om
        ]
        s.body.append(
            doc.table(
                [
                    "operating model",
                    "capital gap per connection",
                    "cost-reflective tariff",
                    "result",
                ],
                rows_om,
                "Operating models compared.",
                "block 9 (D)",
                num_cols=(1, 2),
            )
        )
    return s


def grid_offgrid(doc: Doc, d: RunData) -> Section:
    s = Section("grid", "9. Grid or off-grid", "Would extending the grid be cheaper?")
    b9 = d.br("block9") or {}
    g = b9.get("grid_comparison") or {}
    s.body.append(f"<p>{esc(grid_evidence(d, 'edge'))}</p>")
    nn = no_network(d)
    if nn:
        # the mini-grid's side would be priced without its network
        s.body.append(label_note(f"the grid comparison: {nn}"))
        return s
    if not g.get("chart"):
        s.body.append(missing("the grid comparison"))
        return s
    chart = dict(g["chart"])
    markers = chart.get("markers") or []
    distances = g.get("distances") or []
    chart["markers"] = [
        {
            **m,
            "label": grid_distance_label(
                next(
                    (
                        r
                        for r in distances
                        if r.get("key") == m.get("key") and r.get("label") == m.get("label")
                    ),
                    m,
                )
            ),
        }
        for m in markers
    ]
    chart.pop("site_km", None)
    s.lead = str(g.get("verdict") or "")
    for row in distances:
        if row.get("label"):
            s.lead = s.lead.replace(str(row["label"]), grid_distance_label(row))
    flag = g.get("predicted_flag") or {}
    if flag.get("text"):
        s.lead += " " + str(flag["text"])
    layers = g.get("layers") or []
    if layers:

        def km(value: Any) -> str:
            return (
                f"{value:,.1f} km"
                if isinstance(value, int | float) and math.isfinite(value)
                else "not assessed"
            )

        def route_band(layer: Mapping[str, Any]) -> str:
            band = layer.get("breakeven_band_route_km")
            return f"{band[0]:.1f} to {band[1]:.1f} km of route" if band else "not assessed"

        s.body.append(
            doc.table(
                [
                    "Grid layer",
                    "Distance from site edge",
                    "Priced route",
                    "Break-even band",
                    "Reading",
                ],
                [
                    (
                        f"{r['name']} ({r['status']})",
                        km(r.get("km")),
                        km(r.get("priced_km")),
                        route_band(r),
                        str(r.get("reading") or "not assessed"),
                    )
                    for r in layers
                ],
                "Each layer read on its own priced route.",
                "block 9 (P: distances; D: costs)",
                # each row leads with its layer's distance, a proxy
                tags=["P"] * len(layers),
            )
        )
    if distances:
        s.body.append(
            doc.table(
                ["Grid layer (from site edge)", "Distance"],
                [
                    (
                        grid_distance_label(r),
                        f"{r['km']:,.1f} km"
                        if isinstance(r.get("km"), int | float) and math.isfinite(r["km"])
                        else "not assessed",
                    )
                    for r in distances
                ],
                "Separate grid evidence, as stored in the run.",
                "block 9 (P)",
            )
        )
    # the options' costs, side by side: v8's alternatives page
    s.starts[len(s.body)] = "alternatives"
    s.body.append(
        doc.figure(
            figs.plot(figs.grid_vs_offgrid, chart),
            "Cost per connection of the grid and of the mini-grid against the distance to the grid.",
            "block 9's grid comparison (D: line and transformer costs; P: distances)",
        )
    )

    def cell(label: str, v: Any) -> str:
        if v is None:
            return ""
        if "per kWh" in label:
            return tariff(float(v))
        if label.lower().startswith("hours"):
            return n0(float(v), "h")
        return usd(float(v))

    rows = [
        (
            str(r.get("row")),
            *(
                "no kit established"
                if k == "shs_usd"
                and (g.get("options") or {}).get("shs", {}).get("status") == "not established"
                else cell(str(r.get("row")), r.get(k))
                for k in ("grid_usd", "minigrid_usd", "shs_usd")
            ),
        )
        for r in g.get("table") or []
    ]
    if rows:
        s.body.append(
            doc.table(
                ["", "grid extension", "mini-grid", "solar home systems"],
                rows,
                "Present cost of each option. Solar home kits require established product "
                "facts and passing tests for the exact reference service."
                if "shs_eligibility" in g
                else "Present cost of each option. The solar home system kit is a proxy: the one "
                "whose label in Wp of PV is nearest the household's service level in W of "
                "load, not one checked to serve it.",
                "block 9 (D)",
                num_cols=(1, 2, 3),
            )
        )
    if "shs_eligibility" in g:
        s.body.append(
            doc.table(
                [
                    "Reference service",
                    "50 Wp kit",
                    "100 Wp kit",
                    "200 Wp kit",
                    "Present cost per household",
                ],
                [
                    (
                        f"{r['service_w']:g} W, {r['kwh_month']:g} kWh/month",
                        *(c["status"] for c in r["kits"]),
                        usd(r["per_household_usd"])
                        if r.get("per_household_usd") is not None
                        else "no kit established",
                    )
                    for r in g["shs_eligibility"]
                ],
                "Solar home kit eligibility by reference service and catalogue product revision.",
                "the kit catalogue and the product service tests",
                num_cols=(4,),
                # the reference services and the catalogue's kits and costs
                tags=["D"] * len(g["shs_eligibility"]),
            )
        )
    # the other lens's copies, as v8 sets both lenses in each edition
    s.body += report_finance.other_lens_alternatives(doc, d)
    return s


def risks(doc: Doc, d: RunData) -> Section:
    s = Section("risks", "10. Risks and environmental and social screen", "What could go wrong?")
    reg = d.risks
    if not reg:
        s.body.append(missing("the risk register (block 10)"))
        return s
    rows = reg.get("rows") or []
    scr = reg.get("screen") or {}
    fw = scr.get("frameworks") or {}
    counts: dict[str, int] = {}
    for r in rows:
        counts[str(r.get("level"))] = counts.get(str(r.get("level")), 0) + 1
    s.lead = (
        f"The desk review finds {counts.get('high', 0)} high and {counts.get('medium', 0)} medium "
        "risks; land tenure and community acceptance can only be settled in the field. "
        + str(scr.get("disclaimer") or "")
    )
    names = {"ifc": "IFC", "wb": "World Bank", "afdb": "AfDB", "national": "national EIA law"}
    screen = [
        (
            str((fw.get(k) or {}).get("framework") or names[k]),
            str((fw.get(k) or {}).get("category") or "n/a"),
        )
        for k in ("ifc", "wb", "afdb", "national")
        if fw.get(k)
    ]
    # the screen and the full register sit in Annex 7 (v8's T38 to T40); the risks page says where,
    # so a reader of Risks finds them
    s.body.append(
        para(
            "The environmental and social screen and the mitigation lines are in Annex 7, "
            "with the complete risk register after them."
        )
    )
    if screen:
        s.body.append(report_v8.mark("risk-annex"))
        s.body.append(
            doc.table(
                ["framework", "indicative category"],
                screen,
                "The environmental and social screen.",
                "block 10's screen (D: trigger rules)",
            )
        )
    nn = no_network(d)
    if nn:
        # the tariff-cap check reads a cost-reflective tariff priced without a network
        rows = [
            {**r, "level": "not_assessed", "evidence": nn[:1].upper() + nn[1:] + "."}
            if r.get("id") == "tariff_cap"
            else r
            for r in rows
        ]
    order = {"high": 0, "medium": 1, "field": 2, "review": 3, "low": 4, "not_assessed": 5}
    ranked = sorted(rows, key=lambda r: order.get(str(r.get("level")), 9))
    body = [
        (
            str(r.get("item")),
            human(r.get("level")),
            str(r.get("evidence") or "")
            + (" " + grid_evidence(d) if r.get("id") == "grid_arrival" else ""),
            str(r.get("field_check") or ""),
        )
        for r in ranked
    ]
    s.body.append(report_v8.mark("risk-register-1"))
    s.body.append(
        doc.table(
            ["risk", "level", "evidence", "field check"],
            body,
            "The risk register, by level.",
            "block 10 (P: hazard layers; D: thresholds)",
            cls="small",
            # each row's tag is that of the number behind its level, D where a level rests on a
            # threshold alone
            tags=[TAG_LETTER.get(str(r.get("value_tag")), "D") for r in ranked],
        )
    )
    lines = reg.get("block8_lines") or []
    if lines:
        s.body.append(report_v8.mark("risk-annex"))
        s.body.append(
            doc.table(
                ["mitigation", "quantity", "cost"],
                [
                    (
                        str(ln.get("item")),
                        f"{n0(num(ln, 'quantity'))} {ln.get('unit') or ''}".strip(),
                        usd(num(ln, "usd")),
                    )
                    for ln in lines
                ],
                "Mitigation lines proposed for the costs, not yet applied to them.",
                "block 10's proposed block 8 lines (D)",
                num_cols=(1, 2),
            )
        )
    return s


PAGE_OF = {
    "block1": "context",
    "block2": "community",
    "block3": "demand",
    "block4": "productive use",
    "block5": "site and resource",
    "block6": "supply",
    "block7": "network",
    "block8": "costs",
    "block9": "business model",
    "block10": "risks",
    "block11": "field plan",
}


def returns_to(v: Any) -> str:
    """Where a returned field file lands, in page names rather than block codes."""
    import re

    t = re.sub(r"\.<[^>]+>", "", str(v or ""))
    t = re.sub(
        r"block ?(\d+)('s)?",
        lambda m: (
            f"the {PAGE_OF.get('block' + m.group(1), 'block ' + m.group(1))} page"
            + ("'s" if m.group(2) else "")
        ),
        t,
    )
    return t.replace("_", " ")


def days_and_team(plan: Mapping[str, Any]) -> str:
    """The days and the team the field plan was built with, from its own stored parameters; where
    the study never set them, it says so."""
    p = plan.get("parameters") or {}
    days, team = num(p, "days", "value"), num(p, "team", "value")
    if days is None or team is None:
        return "at the days and team the plan does not record"
    words = f"{days:.0f} days and a team of {team:.0f}"
    unset = all(
        str((p.get(k) or {}).get("tag") or "default") == "default" for k in ("days", "team")
    )
    return f"at the default of {words}, not yet set for this study" if unset else f"at {words}"


def field_plan(doc: Doc, d: RunData) -> Section:
    s = Section("fieldplan", "11. Field plan", "What do we not know yet, and how do we find out?")
    plan = d.fieldplan
    if not plan:
        s.body.append(missing("the field plan"))
        return s
    kinds = {
        "plot": ("power-house plot", figs.C_GREEN, "s"),
        "route": ("route corner or junction", figs.C_DARK, "o"),
        "unreachable": ("unreachable building", figs.C_RED, "^"),
        "business": ("business", figs.C_ORANGE, "D"),
        "building": ("building sample", figs.C_LIGHT, "o"),
        "existing_line": ("existing line", figs.C_GREY, "v"),
        # A 100 m cell of homes to visit, at its centre on the lattice, never a home
        "cell": ("cell of homes to visit (100 m)", figs.C_LIGHT, "s"),
    }
    pts = [
        (float(p["lon"]), float(p["lat"]), str(p["kind"]))
        for p in plan.get("points") or []
        # a building sample or an unreachable building can be a home
        if not (d.distributed and p.get("kind") in ("building", "unreachable"))
    ]
    # the screen's map leaves them off whatever the copy
    shown = [
        p
        for p in plan.get("points") or []
        if p.get("kind") in kinds and p.get("kind") not in ("building", "unreachable")
    ]
    site = d.polygon()
    on_screen = maps.spec(
        points_frame(site, pts),
        [
            *base_layers(site, d.roads(), d.water),
            *(
                maps.points(
                    f"{label} ({sum(1 for p in shown if p['kind'] == kind)})",
                    color,
                    [(float(p["lon"]), float(p["lat"])) for p in shown if p["kind"] == kind],
                    [f"{p.get('label') or label} (D)" for p in shown if p["kind"] == kind],
                )
                for kind, (label, color, _) in kinds.items()
            ),
        ],
        attribution("points: this run"),
        "The building samples and the unreachable buildings, which can be homes, are left "
        "off this map; they are in the field plan's own list.",
    )
    if pts:
        s.body.append(
            doc.figure(
                figs.points_map(
                    {
                        "site": d.polygon(),
                        "points": pts,
                        "roads": d.roads(),
                        "water": d.water,
                        "buildings": d.footprints(),
                        "attribution": attribution("points: this run"),
                    },
                    kinds,
                ),
                "Points to visit in the field, without the building samples and the "
                "unreachable buildings, which can be homes."
                if d.distributed
                else "Points to visit in the field.",
                "block 11, from blocks 4, 5 and 7 (D)",
                map_spec=on_screen,
            )
        )
    budget = plan.get("budget") or {}
    s.lead = (
        f"{plan.get('sample_total', 0)} household interviews across {len(plan.get('samples') or [])} sections, "
        f"{days_and_team(plan)}, for USD {float(budget.get('low_usd') or 0):,.0f} to {float(budget.get('high_usd') or 0):,.0f}."
    )
    rows = [
        (
            count(num(i, "rank")),
            str(i.get("title") or ""),
            human(i.get("kind")),
            n0(i.get("swing_usd")) if i.get("swing_usd") is not None else "",
            returns_to(i.get("returns_to")),
        )
        for i in plan.get("items") or []
    ]
    # the checklist, v8's T41, on Annex 8
    s.body.append(report_v8.mark("field-annex"))
    s.body.append(
        doc.table(
            ["#", "check", "kind", "swing, USD per connection", "returns to"],
            rows,
            "The checklist, prerequisites first, then by what each check moves.",
            "block 11 (D: thresholds; the swing from block 9's tornado)",
            cls="small",
            num_cols=(3,),
        )
    )
    return s


# ------------------------------------------------------------------ annexes


UNIT_WORDS = {
    "usd": "USD",
    "kwh": "kWh",
    "kw": "kW",
    "kwp": "kWp",
    "mv": "MV",
    "lv": "LV",
    "hv": "HV",
    "pv": "PV",
    "om": "O&M",
    "pct": "%",
    "hrea": "HREA",
    "shs": "SHS",
    "lcoe": "LCOE",
    "npc": "NPC",
    "wacc": "WACC",
    "fx": "FX",
    "abc": "ABC",
    "dem": "DEM",
}


def assumption_label(r: Mapping[str, Any]) -> str:
    """A readable name for an assumption row: its subject and its key in words."""
    words = [UNIT_WORDS.get(w, w) for w in str(r.get("name") or r.get("key") or "").split("_") if w]
    name = " ".join(words)
    subject = str(r.get("subject") or "").strip()
    return f"{subject}: {name}" if subject and subject.lower() not in name.lower() else name


def source_text(r: Mapping[str, Any]) -> str:
    src = str(r.get("source") or "")
    note = str(r.get("note") or r.get("basis") or "")
    if src.lower() in ("", "default"):
        return "Not yet sourced" + (f"; basis: {note}" if note else "")
    return f"{src}; {note}" if note and note not in src else (src or "Not yet sourced")


def annex_assumptions(doc: Doc, d: RunData) -> str:
    rows = [
        r
        for r in d.assumptions
        if r.get("key") not in ("block9.shs_eligibility", "block9.price_arrival_rules")
        or r.get("value") is not False
    ]
    if not rows:
        return (
            "<section id='annex_a' class='annex landscape'><h2>Annex A. Assumptions register</h2>"
            + missing("the assumptions register")
            + "</section>"
        )
    by: dict[str, list[Mapping[str, Any]]] = {}
    for r in rows:
        by.setdefault(
            str(r.get("page_title") or r.get("section") or r.get("block") or "other"), []
        ).append(r)
    parts = [
        "<section id='annex_a' class='annex landscape'><h2>Annex A. Assumptions register</h2><p class='q'>Every input the run used, grouped by page, with its value, tag (M measured, P proxy, D default, U user, R reference) and source. The full text of each source is in the run and behind the info buttons of the app.</p>"
    ]
    for grp, rs in by.items():
        body = [
            (
                assumption_label(r),
                short(r.get("value") if r.get("value") is not None else r.get("default"), 48)
                + (f" {r.get('unit')}" if r.get("unit") else ""),
                TAG_LETTER.get(str(r.get("tag")), str(r.get("tag") or "")),
                short(source_text(r), 120),
            )
            for r in rs
        ]
        parts.append(
            doc.table(
                ["assumption", "value", "tag", "source or basis"],
                body,
                f"Assumptions: {grp}.",
                "the run's assumptions register",
                cls="annex tiny",
            )
        )
    parts.append("</section>")
    return "".join(parts)


# a "dataset@version" token, alone or inside the catalogue's prose
V2_ID = re.compile(r"(?<![\w-])([a-z0-9][a-z0-9-]*)@([A-Za-z0-9][\w.+-]*)")


def v2_datasets(d: RunData) -> list[tuple[str, str, str, str]]:
    """The datasets productive use v2 read for the run's business cases, as (dataset, version,
    licence, attribution): named at report time from the business cases stored with the run (block
    4's `business_cases.json`), the licence and attribution from `gisele.data.sources`. Productive
    use v2 reads its own catalogue, so these never enter the run's dataset ledger; read here, no run
    key moves and a run stored before this is named too. A run without stored cases names none.

    - Each input line's `source`: a "dataset@version", several joined by ", ", or the
      catalogue's prose with one inside it ("... (pip-quantiles@v1, ..."): every
      "dataset@version" token in it counts. A part without a version counts when it is a
      dataset in `SOURCES` (`ccg-economic-activity` arrives that way), its version not
      recorded with the case; any other part (a run output, a cited value) is not a dataset.
    - FEWS NET's calendar sets the monthly factors of every harvest-linked case
      (`business.seasonality`) and its source reaches only the case's `season_note`, so it is named
      when a stored case carries monthly factors, at the calendar table's version."""
    from gisele.api import productive_cases as pc
    from gisele.data import adapters
    from gisele.data.sources import SOURCES

    payload = pc.stored(d.file("block4", pc.CASES_FILE))
    if not payload:
        return []
    calendar = adapters.PRODUCTIVE_V2_CALENDAR
    versions: dict[str, set[str]] = {}
    for case in payload.get("cases") or []:
        for line in case.get("inputs") or []:
            text = str(line.get("source") or "")
            for m in V2_ID.finditer(text):
                versions.setdefault(m.group(1), set()).add(m.group(2).rstrip("."))
            for part in text.split(","):
                if part.strip() in SOURCES:
                    versions.setdefault(part.strip(), set())
        if case.get("monthly_factor"):
            versions.setdefault(calendar.id, set()).add(calendar.version)
    rows = []
    for dataset in sorted(versions):
        src = SOURCES.get(dataset)
        for version in sorted(versions[dataset]) or ["not recorded with the case"]:
            rows.append(
                (
                    dataset,
                    version,
                    src.licence if src is not None else "not in the sources list",
                    src.attribution if src is not None else "",
                )
            )
    return rows


def v2_country(ctx: Any, iso3: str | None) -> list[str]:
    """The productive use v2 datasets cut for `iso3` in productive use v2's own catalogue
    (`portfolio_zip.V2_DATASETS`, in that order): an entry for that country, not a table
    every country shares. FEWS NET's calendar is one such table, Mozambique's alone, and is
    named only where a stored case carries its monthly factors (`v2_datasets`)."""
    from gisele.api import productive_v2 as pv
    from gisele.api.portfolio_zip import V2_DATASETS

    if not iso3:
        return []
    cat = pv.v2_catalogue(ctx)
    out = []
    for dataset in V2_DATASETS:
        entry = cat.current(dataset, iso3)
        if entry is not None and entry.iso3 == iso3:
            out.append(dataset)
    return out


def v2_ranking(d: RunData) -> list[tuple[str, str, str]]:
    """The datasets productive use v2 ranks its ventures from, as (dataset, licence, attribution):
    the site features decide which ventures get a case at all, so these are used even where no case
    prints them. Only for a run that stored cases; those cut for the site's country
    (`RunData.v2_country`), less those the cases already name (`v2_datasets`). Read at report time:
    no key moves, and a run stored before this is covered too. It claims only that the ranking draws
    on them where the country has them, never that a case read one."""
    from gisele.data.sources import SOURCES

    if not _has_cases(d):
        return []
    named = {row[0] for row in v2_datasets(d)}
    rows = []
    for dataset in getattr(d, "v2_country", ()) or ():
        if dataset in named:
            continue
        src = SOURCES.get(dataset)
        rows.append(
            (
                dataset,
                src.licence if src is not None else "not in the sources list",
                src.attribution if src is not None else "",
            )
        )
    return rows


def _has_cases(d: RunData) -> bool:
    from gisele.api import productive_cases as pc

    payload = pc.stored(d.file("block4", pc.CASES_FILE))
    return bool(payload and payload.get("cases"))


def annex_sources(doc: Doc, d: RunData) -> str:
    rows = [
        (
            str(x.get("dataset_id")),
            str(x.get("version")),
            human(x.get("mode")),
            str(x.get("licence") or ""),
            str(x.get("retrieved_at") or "")[:10],
        )
        for x in d.datasets
    ]
    body = (
        doc.table(
            ["dataset", "version", "access", "licence", "retrieved"],
            rows,
            "Datasets the run read.",
            "the run's dataset ledger",
            cls="annex small",
        )
        if rows
        else missing("the dataset ledger")
    )
    v2 = v2_datasets(d)
    v2_body = (
        doc.table(
            ["dataset", "version", "licence", "attribution"],
            v2,
            "Datasets productive use v2 read for the business cases, with their licences and "
            "attributions. Productive use v2 reads its own catalogue, so the ledger above may "
            "not list them. A MapSPAM tonnage is shared under CC BY-SA 4.0 wherever it is shown.",
            "the business cases stored with the run (block 4)",
            cls="annex small",
        )
        if v2
        else ""
    )
    ranking = v2_ranking(d)
    ranking_body = (
        doc.table(
            ["dataset", "licence", "attribution"],
            ranking,
            "Productive use v2 ranks its ventures from these datasets, where the country has "
            "them, with their licences and attributions. The ranking decides which ventures get "
            "a business case; a dataset here is not one any case above read.",
            "productive use v2's catalogue for the site's country, read with this report",
            cls="annex small",
        )
        if ranking
        else ""
    )
    what = [(label, caption, source) for label, caption, source in doc.sources]
    drawn = (
        doc.table(
            ["", "shows", "drawn from (M measured, P proxy, D default, U user, R reference)"],
            what,
            "What each figure and table in the body is drawn from.",
            "",
            cls="annex small",
        )
        if what
        else ""
    )
    return f"<section id='annex_b' class='annex pb'><h2>Annex B. Sources and dataset versions</h2>{body}{v2_body}{ranking_body}{drawn}{rwi_note(d)}</section>"


def rwi_note(d: RunData) -> str:
    """The wealth index's credit, where the run's households read the index or the report draws a
    map or table from it: in Annex B and once at the report's end. Empty otherwise."""
    # a stand-in without the run's reader (an annex drawn alone) reads as no index; a map or table
    # the report drew from the index carries the credit too, whatever block 3 read
    # (`report_layer_maps.credits_index`)
    from gisele.api.report_layer_maps import RWI_DRAWN

    br = getattr(d, "br", None)
    households = callable(br) and rwi_credit.reads_index(br("block3"))
    # a stand-in without a cache (an annex drawn alone) has drawn nothing from the index
    if not households and not (getattr(d, "cache", None) or {}).get(RWI_DRAWN):
        return ""
    return f"<p class='annex small' data-credit='rwi'>{rwi_credit.html()}</p>"


def annex_meta(doc: Doc, d: RunData) -> str:
    params = d.run.get("params") or {}
    if isinstance(params, str):
        params = json.loads(params)
    rows = [
        ("Run", d.run.get("run_id")),
        ("Site", d.run.get("site_id")),
        ("Code version", d.run.get("code_version")),
        ("Commit", str(d.run.get("git_sha") or "")[:12]),
        ("Seed", params.get("seed", d.run.get("seed"))),
        ("Draws", params.get("draws")),
        ("Lens shown first", human(d.lens)),
        ("Tariff mode", human(params.get("mode"))),
        ("Supply engine", ENGINES.get(str(params.get("supply_engine", "preview")), "preview LP")),
        ("Sizing in this report", sizing_words(d)),
        ("Entry", human((d.site.get("site_card") or {}).get("entry_mode"))),
        ("Report", REPORT_VERSION),
        ("Generated", d.generated),
    ]
    meta = doc.table(
        ["", ""],
        [(a, str(b)) for a, b in rows],
        "The run behind this report.",
        "the run registry",
        cls="annex",
    )
    return (
        f"<section id='annex_c' class='annex'><h2>Annex C. Run metadata</h2>{meta}"
        f"{report_v8.mark('step-versions')}{versions_table(doc, d)}</section>"
    )


def versions_table(doc: Doc, d: RunData) -> str:
    """Annex C's table of versions: each stored step the report read, with the version of the step
    that computed its output, the one its cache key carries, and the format version the output
    prints in its own `code_version`, both from the step's index beside its output. A run computed
    before the index named them says so; a run whose index was written in afterwards says where
    from."""
    names = sv.order(d.steps_read)
    if not names:
        return ""
    got = d.indexes(names) if d.indexes is not None else {}
    rows: list[tuple[str, str, str]] = []
    notes: list[str] = []
    for name in names:
        index = got.get(name)
        if index is not None and sv.recorded(index):
            fmt = index.get(sv.FORMAT)
            rows.append((name, str(index[sv.STEP]), str(fmt) if fmt else "none printed"))
            mark = index.get(sv.RECORDED)
            if isinstance(mark, str) and mark and mark not in notes:
                notes.append(mark)
        else:
            rows.append((name, "not recorded", "not recorded"))
            if sv.NOT_RECORDED not in notes:
                notes.insert(0, sv.NOT_RECORDED)
    table = doc.table(
        ["step", "computed by step version", "output format version"],
        rows,
        "The steps this report reads: the version of the step that computed each output "
        "(the version its cache key carries) and the format version the output prints.",
        "each step's index beside its stored output",
        cls="annex small",
    )
    note = f"<p class='note'>Versions {esc('; '.join(notes))}.</p>" if notes else ""
    return table + note


# ------------------------------------------------------------------ assembly


RANK_LEVELS = {
    "admin3": "In its locality",
    "district": "In its district",
    "province": "In its province",
    "country": "In the country",
}


def comparisons(doc: Doc, d: RunData) -> str:
    """District, province and country: the site's settlement placed among the country's Atlas
    settlements, the stored lookup `/ranks` reads, never inferred from the site's own figures.
    Without a placing, one plain sentence says why."""
    r = d.ranks or {}
    head = "<h3>Where this place sits</h3>"
    status = r.get("status")
    if status == "no_settlement":
        return head + para(
            "This site holds no settlement of the settlement atlas, so it is not placed "
            "among its district's, province's and country's settlements."
        )
    if status != "computed" or not r.get("indicators"):
        return head + para(
            "No reference set of settlements is built for this country yet, so the site is "
            "not placed among its district, province and country."
            if status == "unavailable"
            else "The placings among the district's, province's and country's settlements "
            "could not be read for this report."
        )
    levels: list[str] = []
    for ind in r["indicators"].values():
        for lv in ind.get("levels") or []:
            if lv.get("level") not in levels:
                levels.append(str(lv.get("level")))
    rows = []
    for ind in r["indicators"].values():
        by = {str(lv.get("level")): lv for lv in ind.get("levels") or []}
        value = ind.get("value")
        unit = ind.get("unit") or ""
        shown = "no value" if value is None else f"{human(value)} {unit}".strip()
        rows.append(
            (
                str(ind.get("label") or ""),
                shown,
                *(str((by.get(lv) or {}).get("words") or "") for lv in levels),
            )
        )
    name = (r.get("settlement") or {}).get("name") or "the settlement this site holds"
    sources = sorted({str(i.get("source")) for i in r["indicators"].values() if i.get("source")})
    return head + doc.table(
        ["", "value", *(RANK_LEVELS.get(lv, human(lv)) for lv in levels)],
        rows,
        f"{name} among the settlements of its district, province and country.",
        "; ".join(sources) + " (P)",
        num_cols=(1,),
        tags=["P"] * len(rows),
    )


def lead_point(h: Mapping[str, Any]) -> tuple[str, Any, Any, Any]:
    """The point the two lead sections read, gated as the executive summary gates it: the affordable
    tariff where the run reached one, else the loop's own point, else none. (where, tariff,
    connections, money); every figure is one the summary may show."""
    at_aff = h["affordable_tariff"] is not None and (
        h["affordable_grant"] is not None or h["affordable_shortfall"] is not None
    )
    if at_aff:
        return (
            "at the affordable tariff",
            h["affordable_tariff"],
            h["affordable_connections"],
            h["affordable_subsidy"],
        )
    if h["tariff"] is not None and h["subsidy"] is not None:
        return ("at the loop's tariff", h["tariff"], h["connections"], h["subsidy"])
    return ("", None, None, None)


# v8's decision page: its title states v8's finding only where the lens's stored figures hold it,
# else the decision in neutral words
DECISION_TITLE = {
    "planner": (
        "Affordable access needs capital and operating support.",
        "Affordable access and the public support it takes.",
    ),
    "investor": (
        "A capital grant alone does not make this site investable.",
        "What would make this site investable.",
    ),
}


def needs_operating_support(d: RunData, lens: str) -> bool:
    """Whether the lens's block 9 finds the affordable tariff needs operating support beside
    the capital grant (`gap.at_affordable.status`), as stored."""
    b9 = d.read(f"block9@{lens}") or (d.read("block9") if lens == d.lens else None) or {}
    at = (b9.get("gap") or {}).get("at_affordable") or {}
    return at.get("status") == "needs_operating_subsidy"


def decision_title(d: RunData) -> str:
    lens = d.lens if d.lens in DECISION_TITLE else "planner"
    claim, neutral = DECISION_TITLE[lens]
    if lens == "planner":
        b9 = d.read("block9@planner") or d.read("block9") or {}
        cap = num((b9.get("gap") or {}).get("at_affordable") or {}, "capital", "gap_usd")
        held = needs_operating_support(d, "planner") and (cap or 0) > 0
    else:
        held = needs_operating_support(d, "investor")
    return claim if held else neutral


def decision_table(doc: Doc, d: RunData) -> str:
    """T01: the two decisions, each on its own financial basis: each lens's affordable tariff,
    its grant per connection, the tariff shortfall beside it (a different quantity, never
    renamed a grant), its year-5 connections, and the tariff where price and uptake meet, a
    separate design basis, in the bottom row."""
    read = d.stored_read or d.read
    lenses = ("planner", "investor")
    cols = []
    for lens in lenses:
        point = affordable_point(d, lens)
        recorded = read(f"affordability@{lens}")
        # the cover's rule: a tariff stored without its assessment is not an affordable-tariff
        # result, and the other lens's point only where it is recorded
        if (point["grant"] is None and point["shortfall"] is None) or (
            lens != d.lens and not recorded
        ):
            point = dict.fromkeys(point)
        fixed = num(recorded or {}, "fixed_point", "tariff_usd_kwh")
        cols.append((point, fixed))
    if all(p["tariff"] is None and f is None for p, f in cols):
        return ""

    def cell(v: float | None, show: Callable[[float | None], str]) -> str:
        return show(v) if v is not None else "not stored for this lens"

    rows = [
        ("Affordable tariff", *(cell(p["tariff"], tariff) for p, _ in cols)),
        ("Grant per connection, present value", *(cell(p["grant"], usd) for p, _ in cols)),
        (
            SHORTFALL_LABEL[:1].upper() + SHORTFALL_LABEL[1:],
            *(cell(p["shortfall"], usd) for p, _ in cols),
        ),
        ("Connections in year 5", *(cell(p["connections"], count) for p, _ in cols)),
        (
            "Where price and uptake meet (a separate design basis)",
            *(cell(f, tariff) for _, f in cols),
        ),
    ]
    return doc.table(
        ["", "planner", "investor"],
        rows,
        "The two decisions, on their own financial bases.",
        "the affordability loop and block 9, each lens's own (P)",
        num_cols=(1, 2),
    ) + para(
        "The grant and the tariff shortfall are different quantities; the bottom row is a "
        "separate design basis."
    )


# the section each builder writes, and the v8 page its body starts on; a section's marks
# (report_v8.mark) move its later content to later pages
SECTION_PAGES: tuple[tuple[str, str], ...] = (
    ("summary", "decision"),
    ("context", "place"),
    ("grid", "grid-geography"),
    ("community", "twin"),
    ("productive", "productive"),
    ("supply", "sun"),
    ("network", "network"),
    ("costs", "costs"),
    ("business", "finance"),
    ("risks", "risks"),
    ("fieldplan", "field"),
)

# each section by its id, for the pages v8 cuts it into (report_v8)
BUILDERS: dict[str, Callable[[Doc, RunData], Section]] = {}


def section_of(doc: Doc, d: RunData, sid: str) -> Section:
    """One section, built, with its map evidence; a section never fails the report."""
    fn = BUILDERS[sid]
    try:
        sec = fn(doc, d)
    except Exception as exc:
        hole(f"section {sid}", exc)
        sec = Section(sid, fn.__name__.replace("_", " ").title(), "")
        sec.body.append(missing(f"this section ({type(exc).__name__})"))
    try:
        sec.body.extend(on_pages(report_evidence_maps.slots(doc, d, sec.id)))
        if sid == "community":
            # The concentration pair, drawn for the demand page
            sec.body.extend(on_pages(report_evidence_maps.slots(doc, d, "annex-2")))
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        hole(f"section {sid}'s map evidence", exc)
        sec.body.append(missing("this section's additional map evidence"))
    return sec


# The map slots (`report_evidence_maps`), each on its v8 page by its register ID
# (`report_layer_maps.V8`): land cover and the routes (M05, M04) on land, the population (M06)
# on people, where people and demand concentrate (M08) on demand, the services (M09) on
# facilities, wind, water, biomass and the power house (M12 to M15) on theirs, the risk map
# (M18) on risks, the regional destinations (M20) on Annex 5, the wealth maps (M07, P01) on
# wealth, the rank histograms and reference sets (T26) on Annex 1, the solar map (P04) on
# sun, tree cover (P08) on risks and the sample sections (P13) on field
SLOT_PAGES: dict[str, str] = {
    "landcover": "land",
    "access-map": "land",
    "people": "people",
    "population-concentration": "demand",
    "electricity-concentration": "demand",
    "regional-access": "access-annex",
    "public-geography": "facilities",
    "wind-map": "wind",
    "hydro-map": "water",
    "biomass-map": "biomass",
    "powerhouse-map": "powerhouse",
    "risk-map": "risks",
    "wealth-cells": "wealth",
    "national-wealth": "wealth",
    "wealth-histograms": "wealth-annex",
    "wealth-table": "wealth-annex",
    "solar-map": "sun",
    "trees-map": "risks",
    "sections-map": "field",
}
SLOT_ID = re.compile(r"<section class='report-map-section' id='([^']+)'")


def on_pages(slots: list[str]) -> list[str]:
    """Each map slot marked for its v8 page (`SLOT_PAGES`), so a section's maps, drawn after
    its body, still land where v8 reads them."""
    out = []
    for slot in slots:
        m = SLOT_ID.match(slot)
        page = SLOT_PAGES.get(m[1]) if m else None
        out.append(report_v8.mark(page) + slot if page else slot)
    return out


def hole(what: str, exc: BaseException) -> None:
    """A part the report lost: noted, so the build that lost it is not kept for the deploy."""
    from gisele.api import report_cache

    report_cache.note_hole(f"{what}: {type(exc).__name__}")


def guarded(what: str, draw: Callable[[], str]) -> str:
    """One drawing that a stored value it does not expect can fail: the report keeps going,
    says what it lost, and is not kept."""
    try:
        return draw()
    except Exception as exc:
        hole(what, exc)
        return missing(f"{what} ({type(exc).__name__})")


def build(d: RunData) -> tuple[dict[str, Any], str]:
    model, parts = build_parts(d)
    return model, page_of(d, parts)


def page_of(d: RunData, parts: Sequence[str]) -> str:
    """The one page the PDF prints from: the head, then the parts in order."""
    title = f"GISEle-L pre-feasibility: {site_name(d.site) or d.run.get('site_id')}"
    # the foot of every printed page names the sizing beside the run
    foot = "MicroGridsPy sizing" if d.engine == "mgpy" else "preview sizing"
    # the wealth index's credit once at the end, and a stored note's older wording of its terms
    # replaced wherever the page quotes it
    page = report_template.reader_document(
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{esc(title)}</title><meta name='viewport' content='width=device-width, initial-scale=1'><style>{CSS}{report_template.STYLE}</style></head><body data-run='{esc(d.run.get('run_id'))}' data-sizing='{foot}'>{''.join(parts)}{rwi_note(d)}{report_template.SCRIPT}</body></html>"
    )
    return rwi_credit.credited(page)


def both_lenses(first: RunData, second: RunData) -> str:
    """Both lenses in one page, the copy a reader switches between: the first lens's page, each part
    the other lens draws the same given once and each part it draws differently given for both, in a
    block marked with its lens. The second lens's sections take their lens on their ids, so no id is
    twice on the page. The screen shows one lens at a time (`report_interactive`); print never sees
    this page."""
    _, a = build_parts(first)
    _, b = build_parts(second)
    page = page_of(first, merge_lenses((first.lens, second.lens), a, b))
    return page.replace("<body ", f"<body data-lenses='{first.lens} {second.lens}' ", 1)


# what two drawings of the same chart differ by: the time matplotlib writes into each SVG and the
# random ids of its clip paths and markers (m, p) and of an embedded image (image), so a kept page
# compares equal to a fresh build and a chart alike on both lenses is given once
SVG_NOISE = re.compile(r"<dc:date>[^<]*</dc:date>|(?<=[\"#])(?:[mp]|image)[0-9a-f]{10}(?=[\")])")


PART_ID = re.compile(r"\bid='([\w-]+)'")


def part_id(part: str) -> str:
    """A part's own id: the first on its root, the section it is."""
    m = PART_ID.search(part)
    return m[1] if m else ""


def merge_lenses(lenses: tuple[str, str], a: Sequence[str], b: Sequence[str]) -> list[str]:
    """The two lenses' parts as one page's, paired by section id, since each edition reads its own
    order: a part alike on both once, a part that differs twice, each in a block marked with its
    lens, the second's section ids taking its lens. Each part carries its place in both editions
    (`data-order-<lens>`), and the screen puts the parts in the lens's order when the reader
    switches (`report_interactive`). The page is in the first lens's order."""
    first, second = lenses
    ids_a = [part_id(p) for p in a]
    ids_b = [part_id(p) for p in b]
    # each part is one page or one section: its id is never empty or twice in an edition
    for ids in (ids_a, ids_b):
        if len(set(ids)) != len(ids) or "" in ids:
            raise ValueError(f"parts without a unique id: {ids}")
    by_b = dict(zip(ids_b, b, strict=True))
    changed = {
        sid
        for pid, pa in zip(ids_a, a, strict=True)
        if pid in by_b and SVG_NOISE.sub("", pa) != SVG_NOISE.sub("", by_b[pid])
        for sid in PART_ID.findall(by_b[pid])
    } | {sid for pid in ids_b if pid not in ids_a for sid in PART_ID.findall(by_b[pid])}

    def at(pid: str) -> str:
        oa = ids_a.index(pid) if pid in ids_a else len(ids_a) + ids_b.index(pid)
        ob = ids_b.index(pid) if pid in ids_b else len(ids_b) + ids_a.index(pid)
        return f" data-order-{first}='{oa}' data-order-{second}='{ob}'"

    def theirs(pb: str) -> str:
        pb = PART_ID.sub(lambda m: f"id='{m[1]}-{second}'", pb)
        return re.sub(
            r"href='#([\w-]+)'",
            lambda m: f"href='#{m[1]}-{second}'" if m[1] in changed else m[0],
            pb,
        )

    def part(pid: str, blocks: str) -> str:
        # a part's lens blocks in one element that carries its place, so each block keeps its own
        # plain tag
        return f"<div class='irep-part'{at(pid)}>{blocks}</div>"

    out: list[str] = []
    for pid, pa in zip(ids_a, a, strict=True):
        pb = by_b.get(pid)
        if pb is None:
            out.append(part(pid, f"<div class='irep-lens' data-lens='{first}'>{pa}</div>"))
            continue
        # A shared reading guide needs its own links when the destinations differ.
        linked = any(f"href='#{sid}'" in pb for sid in changed)
        if SVG_NOISE.sub("", pa) == SVG_NOISE.sub("", pb) and not linked:
            root = re.match(r"<\w+", pa)
            out.append(f"{root[0]}{at(pid)}{pa[root.end() :]}" if root else pa)
            continue
        out.append(
            part(
                pid,
                f"<div class='irep-lens' data-lens='{first}'>{pa}</div>"
                f"<div class='irep-lens' data-lens='{second}'>{theirs(pb)}</div>",
            )
        )
    for pid, pb in zip(ids_b, b, strict=True):
        if pid not in ids_a:
            out.append(part(pid, f"<div class='irep-lens' data-lens='{second}'>{theirs(pb)}</div>"))
    return out


# a section's first v8 page keeps the section's own id, so the contents, the screen's links,
# the specs and the pieces built on today's ids still find it; every page names its v8 key
KEPT_IDS: dict[str, str] = {
    "decision": "summary",
    "place": "context",
    "grid-geography": "grid",
    "twin": "community",
    "sun": "supply",
    "finance": "business",
    "field": "fieldplan",
    "passport": "annex_c",
    "sources-annex": "annex_b",
}


# a page whose v8 key is also a map slot's id takes another, so every id on the page is unique
# (the population map is `people`)
OWN_IDS: dict[str, str] = {"people": "population"}


def page_id(key: str) -> str:
    return KEPT_IDS.get(key) or OWN_IDS.get(key, key)


def page_html(key: str, section: str, title: str, annex: bool, n: int, body: list[str]) -> str:
    """One v8 page: its id, its v8 key, its section above, its title (numbered on a main
    page), its content."""
    cls = "annex pb" if annex else "section pb"
    head = esc(title) if annex else f"{n}. {esc(title)}"
    return (
        f"<section id='{page_id(key)}' data-page='{key}' class='{cls}'>"
        f"<div class='eyebrow'>{esc(section)}</div><h2>{head}</h2>{''.join(body)}</section>"
    )


def inner(section_html: str) -> str:
    """A built section's content, without its own wrapper and heading."""
    body = re.sub(
        r"^<section[^>]*>(?:<div class='eyebrow'>[^<]*</div>)?<h2>.*?</h2>",
        "",
        section_html,
        count=1,
        flags=re.S,
    )
    return body[: -len("</section>")] if body.endswith("</section>") else body


def build_parts(d: RunData) -> tuple[dict[str, Any], list[str]]:
    """The model and the page's parts in order: the cover, then v8's pages in the edition's order,
    each built from the sections' content cut at their marks, figures and tables numbered in that
    order."""
    doc = Doc()
    BUILDERS.update(
        {
            "summary": executive,
            "context": context,
            "community": community,
            "productive": productive,
            "supply": supply,
            "network": network,
            "costs": costs,
            # section 8 with Bankability's A to H after it
            "business": report_finance.finance,
            "grid": grid_offgrid,
            "risks": risks,
            "fieldplan": field_plan,
        }
    )
    chosen = report_scenarios.selected(d.run.get("params"))
    h = headline(d)
    pages: dict[str, list[str]] = {}
    for sid, first in SECTION_PAGES:
        sec = section_of(doc, d, sid)
        if sid == "summary":
            sec.body.insert(0, guarded("the two decisions", lambda: decision_table(doc, d)))
        elif sid == "context":
            # the district, province and country comparisons, from the stored ranks
            # after the section's maps, so back on its first page
            sec.body.append(
                report_v8.mark("place") + guarded("the comparisons", lambda: comparisons(doc, d))
            )
        elif sid == "supply":
            # the single-line ratings, as the design stores them
            sec.body.append(
                report_v8.mark("service")
                + guarded(
                    "the electrical system at a glance",
                    lambda: report_annexes.system_at_a_glance(doc, d),
                )
            )
        if sid in ("context", "risks", "fieldplan"):
            basis = "Tariff: not applicable to this section"
        elif sid in ("community", "productive", "network"):
            offer = num(d.read("block3") or {}, "offer", "tariff_usd_per_kwh")
            basis = (
                f"Offer tariff: {offer:.4f} USD/kWh"
                if offer is not None
                else "Offer tariff: not stored for this run"
            )
        else:
            basis = (
                f"Design tariff: {h['tariff']:.4f} USD/kWh"
                if h["tariff"] is not None
                else "Design tariff: not stored for this run"
            )
        scope = (
            f"<p class='scope'>Run: {esc(d.run.get('run_id'))} | {esc(human(d.lens))} | "
            f"Report scenario: {esc(chosen.title() if chosen else 'not recorded')} | "
            f"{esc(basis)}</p>"
        )
        # the section's own lead stays at the head of its first page (v8's title replaces
        # its question)
        lead = f"<p class='lead'>{esc(sec.lead)}</p>" if sec.lead else ""
        body = [
            report_v8.mark(sec.starts[i]) + x if i in sec.starts else x
            for i, x in enumerate(sec.body)
        ]
        for key, part in report_v8.split([lead, scope, *body], first, report_v8.KEYS).items():
            pages.setdefault(key, []).extend(part)
    # the annexes that hold today's content, in v8's annex pages
    for key, body in report_annexes.v8_annexes(doc, d).items():
        pages.setdefault(key, []).extend(body)
    # v8's rows drawn from what the run stores, each after its page's own content
    for key, body in report_v8_rows.rows(doc, d).items():
        pages.setdefault(key, []).extend(body)

    # Its reserved rows (P02, P09) give way to v8's parked slots below, so all ten read in one form,
    # each with what its page shows instead
    def own(part: str) -> bool:
        return part.startswith("<div class='missing' data-slot=") or part in {
            report_template.placeholder(*report_appliances.P02),
            report_template.placeholder(*report_appliances.P09),
        }

    for key, draw, at_head in (
        ("appliances", report_appliances.appliances, False),
        ("facilities", report_appliances.facilities, False),
        ("demand-annex", report_appliances.demand_annex, True),
        ("appliance-annex", report_appliances.appliance_annex, False),
    ):
        drawn = [x for x in draw(doc, d) if not own(x)]
        page = pages.setdefault(key, [])
        if at_head:
            page[0:0] = drawn
        else:
            page.extend(drawn)
    for key, body in report_v8.split(
        [inner(annex_meta(doc, d).replace("<h2>Annex C. Run metadata</h2>", "<h2>x</h2>", 1))],
        "passport",
    ).items():
        pages.setdefault(key, []).extend(body)
    pages.setdefault("passport", []).insert(
        0, guarded("the choices that set this answer", lambda: report_annexes.choices(doc, d))
    )
    pages.setdefault("sources-annex", []).extend(
        [
            inner(
                annex_sources(doc, d).replace(
                    "<h2>Annex B. Sources and dataset versions</h2>", "<h2>x</h2>", 1
                )
            )
        ]
    )
    titles = {key: title for key, _, title, _ in report_v8.order(d.lens)}
    titles.update(report_v8.NEUTRAL_TITLES)
    titles["decision"] = decision_title(d)
    # the parked rows, each a labelled slot on its page, drawn once (a section that draws its own
    # slot marks it `data-slot`)
    for key in report_v8.PARKED:
        slot = report_v8.parked(key)
        if f"data-slot='{report_v8.PARKED[key][0]}'" not in "".join(pages.get(key) or []):
            pages.setdefault(key, []).append(slot)
    out: list[str] = []
    listed: list[dict[str, str]] = []
    n = 0
    for key, section, _, annex in report_v8.order(d.lens):
        body = [x for x in pages.get(key) or [] if x]
        if not body:
            continue  # a page with no content yet: left out until its piece lands
        if not annex:
            n += 1
        out.append(page_html(key, section, titles[key], annex, n, body))
        listed.append(
            {"id": page_id(key), "title": titles[key] if annex else f"{n}. {titles[key]}"}
        )
    parts = report_v8.renumber([cover(d), report_template.contents(listed, human(d.lens)), *out])
    model = {
        "meta": {
            "run_id": d.run.get("run_id"),
            "site_name": site_name(d.site) or d.run.get("name") or d.run.get("site_id"),
            "lens": d.lens,
            "generated": d.generated,
            "report_version": REPORT_VERSION,
            "scenario": report_scenarios.selected(d.run.get("params")),
            "figures": doc.figs,
            "tables": doc.tabs,
        },
        "sections": [{"id": x["id"], "title": x["title"], "question": ""} for x in listed],
        "headline": {k: v for k, v in headline(d).items() if k not in ("curve", "statement")},
    }
    return model, parts


# the rows' tags and the figures' data, which only the screen reads (report_interactive)
TAG_ATTR = re.compile(
    r" data-tag='\w'| data-csv='[^']*'| data-map='[^']*'| data-curve='[^']*'| data-dispatch='[^']*'"
    r"| data-years='[^']*'"
)
# what only the screen's overlay draws (a map's layers, the tariff slider's points), which a
# copy without the overlay (the portfolio zip's) drops
MAP_ATTR = re.compile(
    r" data-map='[^']*'| data-curve='[^']*'| data-dispatch='[^']*'| data-years='[^']*'"
)


def render_pdf(page: str) -> bytes:
    """The PDF, printed from the page without its rows' tags, so print gets the page it printed
    before the screen's switch."""
    from weasyprint import HTML

    printable = page.replace(report_template.SCRIPT, "")
    out: bytes = HTML(string=TAG_ATTR.sub("", printable)).write_pdf()
    return out


def warm_printer() -> None:
    """A process's first print loads WeasyPrint's modules, its default styles and the report's
    fonts, about 7 s on top of the print itself: a one-line page in the report's own styles, printed
    once as a container starts, so its first reader's PDF does not pay it."""
    render_pdf(
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<style>{CSS}{report_template.STYLE}</style></head>"
        "<body data-run='warm' data-sizing='warm'><h1>GISEle-L</h1><p>GISEle-L</p></body></html>"
    )


CSS = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm;
  @bottom-left { content: "GISEle-L pre-feasibility · " string(runid) " · " string(sizing); font: 7pt 'DejaVu Sans'; color: #777; }
  @bottom-right { content: counter(page) " / " counter(pages); font: 7pt 'DejaVu Sans'; color: #777; } }
@page landscape { size: A4 landscape; margin: 12mm; }
@page cover { margin: 20mm; @bottom-left { content: none; } @bottom-right { content: none; } }
body { font-family: 'DejaVu Sans', sans-serif; font-size: 9pt; color: #2a2420; line-height: 1.4; string-set: runid attr(data-run), sizing attr(data-sizing); }
h1 { font-size: 26pt; margin: 6mm 0 1mm; }
h2 { font-size: 15pt; margin: 0 0 1mm; color: #1b4f72; border-bottom: 1.5px solid #1b4f72; padding-bottom: 1mm; }
p.q { color: #6b6b6b; font-style: italic; margin: 0 0 3mm; }
p.lead { font-size: 10pt; }
.section.pb, .annex.pb { break-before: page; }
.cover { page: cover; }
.cover .brand { font-size: 10pt; color: #1b4f72; letter-spacing: 0.08em; text-transform: uppercase; }
.cover .where { font-size: 12pt; color: #555; margin: 0 0 6mm; }
.cover .inset svg { width: 70mm; height: auto; }
.cover table.meta { margin-top: 6mm; font-size: 9pt; }
.cover table.meta th { text-align: left; color: #6b6b6b; padding-right: 6mm; font-weight: normal; }
p.engine { font-size: 8.5pt; color: #1b4f72; margin: 0 0 2mm; }
.disclaimer { margin-top: 10mm; font-size: 8pt; color: #555; border-top: 1px solid #ccc; padding-top: 3mm; }
.verdict { background: #eef3f7; border-left: 4px solid #1b4f72; padding: 3mm 4mm; margin-bottom: 4mm; font-size: 10.5pt; }
.verdict p { margin: 0 0 1.5mm; }
.two { display: table; width: 100%; table-layout: fixed; border-spacing: 0; }
.two > .cell { display: table-cell; vertical-align: top; }
.two > .cell.box { width: 44%; padding-right: 5mm; }
.two figure { margin: 0; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 1mm; }
caption { caption-side: top; text-align: left; font-size: 8pt; padding-bottom: 1mm; }
th, td { border-bottom: 0.5px solid #d8d8d8; padding: 1.2mm 1.5mm; vertical-align: top; text-align: left; }
thead th { background: #f3f1ec; font-weight: 600; font-size: 8pt; }
td.n { text-align: right; white-space: nowrap; }
table.keybox th { font-weight: normal; font-size: 8pt; }
table.keybox td.n { font-weight: 600; }
table.keybox td.by { font-size: 7pt; color: #6b6b6b; padding-left: 2mm; }
table.small { font-size: 7.5pt; }
table.tiny { font-size: 6pt; line-height: 1.2; }
table.tiny td, table.tiny th { padding: 0.3mm 1mm; }
table.tiny td:nth-child(1) { width: 26%; }
table.tiny td:nth-child(2) { width: 22%; }
table.tiny td:nth-child(3) { width: 3%; text-align: center; }
figure { margin: 3mm 0; break-inside: avoid; }
figure svg { width: 100%; height: auto; }
figure img { display: block; margin: 0 auto; width: auto; height: auto; max-width: 100%; max-height: 125mm; }
figcaption { font-size: 8pt; margin-top: 1mm; }
.missing { border: 1px dashed #b0b0b0; background: #fafafa; color: #555; padding: 2.5mm 3mm; margin: 3mm 0; font-size: 8.5pt; }
.slot { border-left: 3px solid #e69f00; background: #fdf7ec; padding: 2mm 3mm; margin: 3mm 0; font-size: 8.5pt; }
button.info { font: italic 600 7pt Georgia, serif; width: 3.6mm; height: 3.6mm; border-radius: 50%; border: 0.6px solid #1b4f72; color: #1b4f72; background: #fff; padding: 0; margin-left: 1.5mm; cursor: help; vertical-align: 0.3mm; }
@media print { button.info { display: none; } }
.annex.landscape { page: landscape; break-before: page; }
"""
