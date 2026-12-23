"""Production presentation of the report, using only the run's own data."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from gisele.api import report_scenarios as scenarios
from gisele.api.affordability import SHORTFALL_LABEL

STYLE = (Path(__file__).parent / "templates" / "report.css").read_text()
CASES_NOTE = (
    "Demand estimates at the saved offer, shown together. Low, central and high are named "
    "scenarios, not uncertainty bounds or three fully sized designs."
)

# Only the v7 production document uses this enhancement; the existing offline map and
# chart controls keep their data and CSV binding. The PDF uses the same HTML and hides it.
SCRIPT = r"""
<script>
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.irep-fold').forEach(function (section) {
    section.classList.remove('irep-fold');
    var heading = section.querySelector('h2');
    if (heading) {
      var plain = heading.cloneNode(true);
      plain.removeAttribute('role'); plain.removeAttribute('tabindex');
      heading.replaceWith(plain);
    }
  });
  document.querySelectorAll('.irep-legend').forEach(function (legend) {
    var key = document.createElement('details'); key.className = 'report-map-key';
    var title = document.createElement('summary'); title.textContent = 'Map key and layers';
    key.appendChild(title); legend.before(key); key.appendChild(legend);
  });
  // A chart's own CSV is its only value source, including quoted labels and newlines.
  function parseCSV(csv) {
    var rows = [], row = [], field = '', quoted = false;
    for (var i = 0; i < csv.length; i++) {
      var c = csv[i];
      if (c === '"') {
        if (quoted && csv[i + 1] === '"') { field += '"'; i++; }
        else quoted = !quoted;
      } else if (!quoted && (c === ',' || c === '\n')) {
        row.push(field.replace(/\r$/, '')); field = '';
        if (c === '\n') { rows.push(row); row = []; }
      } else field += c;
    }
    if (field || row.length) { row.push(field); rows.push(row); }
    return rows;
  }
  document.querySelectorAll('figure[data-csv]').forEach(function (figure) {
    var rows = parseCSV(figure.getAttribute('data-csv') || '');
    if (rows.length < 2) return;
    var headers = rows.shift();
    var box = document.createElement('div'); box.className = 'report-chart-values';
    var label = document.createElement('label'); label.textContent = 'Chart values ';
    var pick = document.createElement('select'); pick.setAttribute('aria-label', 'Chart record');
    rows.forEach(function (row, index) {
      var option = document.createElement('option'); option.value = index;
      option.textContent = row[0] || String(index + 1); pick.appendChild(option);
    });
    var value = document.createElement('output'); value.setAttribute('aria-live', 'polite');
    function show() {
      var row = rows[Number(pick.value)];
      value.textContent = row.map(function (v, i) { return headers[i] + ': ' + v; }).join(' · ');
    }
    pick.addEventListener('change', show); show(); label.appendChild(pick);
    box.appendChild(label); box.appendChild(value); figure.appendChild(box);
    figure.setAttribute('tabindex', '0');
    figure.setAttribute('aria-label', 'Chart. Focus or hover to inspect its stored values.');
  });
});
</script>
"""


def reader_words(text: str) -> str:
    """The text with each step named by its page."""
    pages = (
        "Site",
        "Context",
        "Community",
        "Demand",
        "Productive use",
        "Site and resource",
        "Supply",
        "Network",
        "Costs",
        "Business model",
        "Risks",
        "Field plan",
        "Report",
    )

    def step(m: re.Match[str]) -> str:
        # a step is named with its article ("the tariff the Business model step bills"),
        # unless a determiner already stands before it; one opening a sentence is capitalised
        name = pages[int(m[2])] + " step"
        if m[1]:
            return m[1] + name
        return ("The " if m[0][0] == "B" else "the ") + name

    text = re.sub(
        r"\b((?:the|a|an|this|that|each|every|its|their|whose)\s+)?block (1[0-2]|[0-9])\b",
        step,
        text,
        flags=re.IGNORECASE,
    )
    return text.replace("D default", "D assumed").replace("R reference", "R reported")


def reader_document(page: str) -> str:
    """Apply the reader rule to visible prose and help text, never numeric data or CSS/JS."""

    def prose(value: Any, key: str = "") -> Any:
        if isinstance(value, str):
            return (
                reader_words(value)
                if key
                in ("label", "title", "tips", "note", "caption", "attribution", "lens", "basis")
                else value
            )
        if isinstance(value, list):
            return [prose(v, key) for v in value]
        if isinstance(value, dict):
            return {k: prose(v, k) for k, v in value.items()}
        return value

    class Reader(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=False)
            self.parts: list[str] = []
            self.code = 0

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            self.code += tag in ("script", "style")
            raw = self.get_starttag_text() or ""
            for key, value in attrs:
                if (
                    key
                    in (
                        "title",
                        "aria-label",
                        "alt",
                        "data-csv",
                        "data-map",
                        "data-curve",
                        "data-dispatch",
                        "data-years",
                    )
                    and value
                ):
                    cleaned = reader_words(value)
                    if key in ("data-map", "data-curve", "data-dispatch", "data-years"):
                        parsed = json.loads(value)
                        clean_data = prose(parsed)
                        cleaned = (
                            json.dumps(clean_data, separators=(",", ":"))
                            if clean_data != parsed
                            else value
                        )
                    if cleaned != value:
                        # Map attributes escape only their delimiter, while prose uses
                        # html.escape. Match the attribute itself, not one encoding.
                        def replace_attribute(
                            _: re.Match[str], k: str = key, c: str = cleaned
                        ) -> str:
                            return f"{k}='{html.escape(c, quote=True)}'"

                        raw = re.sub(
                            rf"(?<![\w-]){re.escape(key)}\s*=\s*(['\"])[\s\S]*?\1",
                            replace_attribute,
                            raw,
                            count=1,
                        )
            self.parts.append(raw)

        def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            self.parts.append(self.get_starttag_text() or "")

        def handle_endtag(self, tag: str) -> None:
            self.parts.append(f"</{tag}>")
            self.code -= tag in ("script", "style")

        def handle_data(self, data: str) -> None:
            self.parts.append(data if self.code else reader_words(data))

        def handle_decl(self, decl: str) -> None:
            self.parts.append(f"<!{decl}>")

        def handle_entityref(self, name: str) -> None:
            self.parts.append(f"&{name};")

        def handle_charref(self, name: str) -> None:
            self.parts.append(f"&#{name};")

        def handle_comment(self, data: str) -> None:
            self.parts.append(f"<!--{data}-->")

    reader = Reader()
    reader.feed(page)
    return "".join(reader.parts)


def placeholder(title: str, text: str) -> str:
    return f"<div class='missing'><b>{html.escape(title)}</b> {html.escape(text)}</div>"


def later_cases(stored: Sequence[str], missing: Sequence[str]) -> str:
    """The cases the run does not store, in one plain sentence: they come in a later
    version, and supply, network and affordability are sized on the report scenario."""
    one = len(stored) == 1
    gone = len(missing) == 1
    return (
        f"This run stores the {' and '.join(stored)} demand {'case' if one else 'cases'}; "
        f"the {' and '.join(missing)} {'case comes' if gone else 'cases come'} in a later "
        "version of the tool. Supply, network and affordability are sized on the report "
        "scenario."
    )


def scenario_table(block: Mapping[str, Any], selected: str | None) -> str:
    """Demand at the offer for the cases the run stores: a case it does not store is
    left out, never shown as missing, and one sentence says which."""
    cases = [c for c in scenarios.demand(block) if any(c["values"].values())]
    if not cases:
        return ""
    head = (
        "<tr><th scope='col'>Demand at the offer</th>"
        + "".join(
            f"<th scope='col'>{c['name'].title()}"
            + ("<small>Report scenario</small>" if c["name"] == selected else "")
            + "</th>"
            for c in cases
        )
        + "</tr>"
    )
    rows = []
    for key, label, unit in scenarios.METRICS:
        cells = []
        for case in cases:
            value = case["values"][key]
            if value is None:
                cells.append("<td>not stored</td>")
                continue
            n = value["value"]
            shown = f"{100 * n:.1f}%" if unit == "share" else f"{n:,.0f}"
            tag = {
                "measured": "M",
                "proxy": "P",
                "default": "D",
                "user": "U",
                "reference": "R",
            }.get(value.get("tag"), "")
            source = "; ".join(str(s) for s in value.get("sources") or [])
            if not source or source.lower() == "default":
                source = "Not yet sourced" if tag == "D" else "No source stored"
            evidence = f" [{tag}]" if tag else ""
            tag_attr = f" data-tag='{tag}'" if tag else ""
            cells.append(f"<td{tag_attr} title='{html.escape(source)}'>{shown}{evidence}</td>")
        suffix = " (kWh/month)" if unit == "kWh/month" else ""
        rows.append(f"<tr><th scope='row'>{label}{suffix}</th>{''.join(cells)}</tr>")
    names = [c["name"] for c in cases]
    if len(cases) == len(scenarios.CASES):
        title, note = "Low, central and high", CASES_NOTE
    else:
        title = "Demand at the offer"
        note = later_cases(names, [c for c in scenarios.CASES if c not in names])
    return (
        f"<h3>{title}</h3>"
        f"<p class='source'>{html.escape(note)}</p>"
        f"<table class='scenario-table'><thead>{head}</thead><tbody>{''.join(rows)}</tbody></table>"
    )


def cover(
    name: str,
    where: str,
    scope: str,
    lenses: Sequence[Mapping[str, Any]],
    comparison: str,
    points: str | None = None,
) -> str:
    """The cover. `points`: the irrigation points' own line, beside the
    connections they are not counted in; None where the run has none."""
    cards = []
    extra = f"<br>{html.escape(points)}" if points else ""
    for row in lenses:
        if row.get("no_network"):
            # Block 7 designed no network on this lens: no grant, tariff or connections
            text = str(row["no_network"])
            cards.append(
                f"<div class='lens {row['lens']}'><small>{row['lens'].upper()} / "
                "AFFORDABLE TARIFF</small>"
                f"<strong>Not computed</strong><p>{html.escape(text[:1].upper() + text[1:])}."
                "</p></div>"
            )
            continue
        # the headline is the grant per connection, the tariff shortfall
        # beside it; a study stored before the grant shows the shortfall alone, under its label
        grant, shortfall = row.get("grant"), row.get("shortfall")
        before = bool(row.get("before_grant"))
        if before:
            value, meaning = shortfall, SHORTFALL_LABEL[0].upper() + SHORTFALL_LABEL[1:]
        else:
            value, meaning = grant, "Grant"
        if value is None:
            # a grant no amount reaches, beside a shortfall the run did store
            money = "Not reachable" if not before and shortfall is not None else "Not stored"
        else:
            money = f"USD {abs(value):,.0f}"
        if value is not None and value < 0:
            meaning = "Surplus"
        beside = (
            f"<p>Beside it, {SHORTFALL_LABEL}: USD {abs(shortfall):,.0f} per connection.</p>"
            if not before and shortfall is not None
            else ""
        )
        tariff = "Not stored" if row["tariff"] is None else f"{row['tariff']:.4f} USD/kWh"
        connections = (
            "Not stored" if row["connections"] is None else f"{int(row['connections'] + 0.5):,}"
        )
        cards.append(
            f"<div class='lens {row['lens']}'><small>{row['lens'].upper()} / "
            "AFFORDABLE TARIFF</small>"
            f"<strong>{money}</strong><p>{meaning} per connection in present value.</p>{beside}"
            f"<p>{tariff}<br>{connections} connections in year 5.{extra}</p></div>"
        )
    return (
        "<section class='cover page' id='cover'>"
        "<div class='eyebrow'>GISEle-L / Single-site pre-feasibility study"
        "<span>Saved results</span></div>"
        f"<h1>{html.escape(name)}</h1><p class='lead'>{html.escape(where)}</p>"
        f"<p class='scope'>{html.escape(scope)}</p>"
        "<div class='verdict'><span class='pill'>A COMMUNITY, TWO DECISIONS</span>"
        "<h2>Compare the public-service case and the investment case.</h2></div>"
        f"<div class='lens-pair'>{''.join(cards)}</div>"
        "<p class='source'>Saved affordability results at each lens's affordable tariff, "
        "using quick sizing. The detailed design's sizing is identified in each section. "
        "Evidence lineage is recorded in Annex 9.</p>"
        + comparison
        + "<p class='disclaimer'>A desk study from open data. Confirm demand, land and "
        "financing before committing funds. "
        "The choices that set this answer, the sources and the dataset versions are in "
        "Annex 9. "
        "The field plan lists what to check on the ground.</p></section>"
    )


def contents(sections: Sequence[Mapping[str, str]], lens: str) -> str:
    links = "".join(
        f"<li><a href='#{s['id']}'>{html.escape(s['title'])}</a></li>" for s in sections
    )
    return (
        "<section class='page pb reading-guide' id='reading-guide'>"
        "<div class='eyebrow'>Reading guide</div>"
        f"<p class='scope'>Report lens: {html.escape(lens)}</p>"
        "<h2>Follow the evidence</h2><p class='lead'>Read the finding first, then its map, "
        "quantities and sources. "
        "Every section belongs to the same saved run. Missing evidence stays visible.</p>"
        f"<ol class='contents-list'>{links}</ol>"
        "</section>"
    )
