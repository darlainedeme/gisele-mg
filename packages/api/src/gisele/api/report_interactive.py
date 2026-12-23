"""The report's HTML for the screen: the printed page with a script and a screen stylesheet laid
over it, so the PDF, printed from the page itself, stays byte for byte what it was.

- (a) Each map drawn again so it pans and zooms, from the layers its figure carries (`report_maps`),
  with MapLibre GL laid into the page. The households show only in 100 m cells; a click on a cell, a
  building, a point or a feeder's line says what it holds, and each legend entry switches its layer.
  The printed image stays for print, and a button beside the caption shows it on screen.

- (b) Both lenses in one file, the download's (`report.both_lenses`): a switch above the
  contents shows one lens at a time, in print too, the sections the lenses draw alike
  given once.
- (c) A tariff slider under the affordability curve, stepping through the points the loop's
  search stored (`report.curve_spec`), each as the report words it with its tag: the tariff,
  the subsidy per connection, take-up and the connections it gives. Nothing is drawn between
  the points. On MicroGridsPy's re-cost, which sizes the verdict's point alone, it reads the
  preview's search and says so.
- (d) A day and week picker under the dispatch day, over the design year's 8,760 hours as
  block 6 stored them (`report.dispatch_spec`): any day or week, or the printed day, the
  cloudiest week, the week of the highest load and the week with the most unserved, drawn
  as the printed day is, with the window's energy in kWh and its tag. On MicroGridsPy's
  re-cost, which sizes typical days, it reads the preview's year and says so.
- Every year's map holds today's buildings: the twin's carry no year of their own.
- (h) A table of contents that stays beside the report, the section in view marked, and
  annexes that fold, closed at first.
- (f) Annex A as one table: a search box, columns that sort on a click, a filter by tag
  (M measured, P proxy, D default, U user, R reference) and a switch that marks every
  desk-based value (P, D, R) in the body that carries its tag.
- (g) A CSV button under every chart for the numbers it draws, carried on the figure
  (`report.Doc.figure`). Maps have none: a distributed file shows no single home.

The file stays self-contained: no font, no call to the API and no library from elsewhere (the
maps' one is inside the page), so it opens from an email attachment with no server. Printed
from the browser, the overlay hides itself.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

# the library the maps are drawn with, in the page itself (vendor/maplibre/README.md)
MAPLIBRE_VERSION = "4.7.1"
VENDOR = Path(__file__).parent / "vendor" / "maplibre"
# a figure that carries a map's layers (`report_maps.attr`)
HAS_MAP = " data-map='"

# the screen's own rules; print keeps the printed page's
STYLE = """
@media screen {
  body.irep { margin-left: 15rem; }
  nav.irep-toc { position: fixed; top: 0; left: 0; bottom: 0; width: 14rem; overflow-y: auto;
    box-sizing: border-box;
    padding: 1rem 0.75rem; border-right: 1px solid #ddd; background: #fafafa;
    font: 0.8rem/1.35 'DejaVu Sans', Arial, sans-serif; z-index: 10; }
  nav.irep-toc b { display: block; margin-bottom: 0.5rem; }
  nav.irep-toc a { display: block; padding: 0.2rem 0.3rem; color: #333; text-decoration: none;
    border-left: 3px solid transparent; }
  nav.irep-toc a.on { border-left-color: #0050a8; background: #eef3fa; font-weight: 600; }
  nav.irep-toc label { display: block; margin-top: 0.8rem; color: #444; }
  .irep-fold > h2 { cursor: pointer; }
  .irep-fold > h2::before { content: "\\25B8  "; color: #777; }
  .irep-fold.open > h2::before { content: "\\25BE  "; }
  .irep-fold:not(.open) > :not(h2) { display: none; }
  .irep-tools { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center;
    margin: 0.5rem 0; font-size: 0.85rem; }
  .irep-tools input[type=search] { min-width: 16rem; padding: 0.25rem 0.4rem; }
  table.irep-annex th { cursor: pointer; user-select: none; }
  table.irep-annex th.asc::after { content: " \\25B4"; }
  table.irep-annex th.desc::after { content: " \\25BE"; }
  body.irep-desk [data-tag="P"], body.irep-desk [data-tag="D"], body.irep-desk [data-tag="R"] {
    background: #fff3c4; outline: 1px solid #e0b400; }
  @media (max-width: 900px) {
    body.irep { margin-left: 0; }
    nav.irep-toc { position: static; width: auto; border-right: 0; border-bottom: 1px solid #ddd; }
  }
  button.irep-csv { margin-left: 0.5em; padding: 0 0.45em; font-size: 0.75em; cursor: pointer;
    border: 1px solid #9ab; border-radius: 3px; background: #f4f8fb; color: #1b4f72; }
}
@media print { nav.irep-toc, .irep-tools, button.irep-csv { display: none !important; } }
/* (c) the tariff slider */
@media screen {
  .irep-curve { margin: 0.4rem 0 0.8rem; padding: 0.5rem 0.7rem; border: 1px solid #d6dde4;
    border-radius: 4px; background: #f8fafc; font: 0.8rem/1.4 'DejaVu Sans', Arial, sans-serif; }
  .irep-curve label { display: flex; gap: 0.6rem; align-items: center; font-weight: 600; }
  .irep-curve input[type=range] { flex: 1; max-width: 26rem; }
  .irep-curve table { border-collapse: collapse; margin: 0.4rem 0 0; }
  .irep-curve th { text-align: left; font-weight: normal; color: #555;
    padding: 0.1rem 0.8rem 0.1rem 0; }
  .irep-curve td { padding: 0.1rem 0.3rem; font-variant-numeric: tabular-nums; }
  .irep-curve td.tag { color: #777; font-size: 0.72rem; }
  .irep-curve p { margin: 0.3rem 0 0; color: #555; font-size: 0.74rem; }
  .irep-curve .irep-above { color: #8a4b00; font-weight: 600; }
}
@media print { .irep-curve { display: none !important; } }
/* (d) the day and week picker */
@media screen {
  .irep-dispatch { margin: 0.4rem 0 0.8rem; padding: 0.5rem 0.7rem; border: 1px solid #d6dde4;
    border-radius: 4px; background: #f8fafc; font: 0.8rem/1.4 'DejaVu Sans', Arial, sans-serif; }
  .irep-dispatch .irep-row { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center;
    margin: 0 0 0.3rem; }
  .irep-dispatch input[type=range] { flex: 1; min-width: 12rem; max-width: 26rem; }
  .irep-dispatch button { font: inherit; padding: 0.05rem 0.45rem; border: 1px solid #9ab;
    border-radius: 3px; background: #fff; color: #1b4f72; cursor: pointer; }
  .irep-dispatch svg { display: block; width: 100%; max-width: 40rem; height: auto; }
  .irep-dispatch table { border-collapse: collapse; margin: 0.3rem 0 0; width: auto; }
  .irep-dispatch th { text-align: left; font-weight: normal; color: #555;
    padding: 0.1rem 0.8rem 0.1rem 0; }
  .irep-dispatch td { padding: 0.1rem 0.3rem; text-align: right;
    font-variant-numeric: tabular-nums; }
  .irep-dispatch p { margin: 0.3rem 0 0; color: #555; font-size: 0.74rem; }
  .irep-dispatch .irep-key { display: inline-block; width: 0.8rem; height: 0.6rem;
    margin: 0 0.25rem 0 0.6rem; vertical-align: middle; }
}
@media print { .irep-dispatch { display: none !important; } }
/* (e) the year slider */
@media screen {
  .irep-years { margin: 0.4rem 0 0.8rem; padding: 0.5rem 0.7rem; border: 1px solid #d6dde4;
    border-radius: 4px; background: #f8fafc; font: 0.8rem/1.4 'DejaVu Sans', Arial, sans-serif; }
  .irep-years label { display: flex; gap: 0.6rem; align-items: center; font-weight: 600; }
  .irep-years input[type=range] { flex: 1; max-width: 26rem; }
  .irep-years .irep-modes { display: flex; gap: 1rem; margin: 0.3rem 0 0; }
  .irep-years .irep-modes label { font-weight: normal; gap: 0.25rem; }
  .irep-years .irep-yearbody { display: flex; flex-wrap: wrap; gap: 0.8rem; align-items: flex-start;
    margin: 0.4rem 0 0; }
  .irep-years svg { display: block; width: 18rem; max-width: 100%; height: auto;
    background: #fff; border: 1px solid #e3e7eb; }
  .irep-years table { border-collapse: collapse; width: auto; }
  .irep-years th { text-align: left; font-weight: normal; color: #555;
    padding: 0.1rem 0.8rem 0.1rem 0; }
  .irep-years td { padding: 0.1rem 0.3rem; text-align: right; font-variant-numeric: tabular-nums; }
  .irep-years p { margin: 0.3rem 0 0; color: #555; font-size: 0.74rem; }
  .irep-years .irep-key { display: inline-block; width: 0.8rem; height: 0.6rem;
    margin: 0 0.25rem 0 0.6rem; vertical-align: middle; }
}
@media print { .irep-years { display: none !important; } }
/* (b) one lens at a time, on screen and in print */
body.irep-lens-planner [data-lens="investor"], body.irep-lens-investor [data-lens="planner"] {
  display: none !important; }
@media screen {
  nav.irep-toc .irep-lenses { margin: 0 0 0.8rem; padding-bottom: 0.6rem;
    border-bottom: 1px solid #ddd; }
  nav.irep-toc .irep-lenses label { display: inline; margin: 0 0.6rem 0 0; }
  nav.irep-toc .irep-lenses p { margin: 0.3rem 0 0; color: #666; font-size: 0.72rem; }
}
"""

SCRIPT = r"""
(function () {
  function all(root, sel) { return Array.prototype.slice.call(root.querySelectorAll(sel)); }
  document.body.classList.add("irep");
  var sections = all(document, "section");
  var nav = document.createElement("nav");
  nav.className = "irep-toc";
  nav.setAttribute("aria-label", "contents");
  nav.innerHTML = "<b>Contents</b>";
  var links = [];
  sections.forEach(function (s, i) {
    var h = s.querySelector("h2");
    if (!h) return;
    if (!s.id) s.id = "irep-s" + i;
    var a = document.createElement("a");
    a.href = "#" + s.id;
    a.textContent = h.textContent;
    var side = s.closest(".irep-lens");
    if (side) a.setAttribute("data-lens", side.getAttribute("data-lens"));
    a.addEventListener("click", function () { s.classList.add("open"); });
    nav.appendChild(a);
    links.push([s, a]);
    if (s.classList.contains("annex")) {
      s.classList.add("irep-fold");
      h.setAttribute("role", "button");
      h.setAttribute("tabindex", "0");
      var flip = function () { s.classList.toggle("open"); };
      h.addEventListener("click", flip);
      h.addEventListener("keydown", function (e) {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        flip();
      });
    }
  });
  var desk = document.createElement("label");
  desk.innerHTML = "<input type='checkbox' data-irep='desk'> Mark desk-based values (P, D, R)";
  desk.querySelector("input").addEventListener("change", function (e) {
    document.body.classList.toggle("irep-desk", e.target.checked);
  });
  nav.appendChild(desk);
  // (b) both lenses in one file: a switch above the contents, the asked lens first
  var lenses = (document.body.getAttribute("data-lenses") || "").split(" ").filter(Boolean);
  if (lenses.length > 1) {
    var pick = document.createElement("div");
    pick.className = "irep-lenses";
    pick.innerHTML = "<b>Lens</b>" + lenses.map(function (l, i) {
      return "<label><input type='radio' name='irep-lens' value='" + l + "'"
        + (i === 0 ? " checked": "") + "> " + l + "</label>";
    }).join("") + "<p>The sections that differ by lens change with it; the others read the "
      + "same on both.</p>";
    // each lens reads its own order: every part carries its place in both, and the
    // contents follow the parts
    var parts = Array.prototype.slice.call(document.body.children).filter(function (e) {
      return e.hasAttribute("data-order-" + lenses[0]);
    });
    var end = document.createComment("irep-parts");
    if (parts.length) document.body.insertBefore(end, parts[parts.length - 1].nextSibling);
    var place = function (l) {
      if (!parts.length) return;
      var key = "data-order-" + l;
      parts.slice().sort(function (p, q) {
        return Number(p.getAttribute(key)) - Number(q.getAttribute(key));
      }).forEach(function (p) { document.body.insertBefore(p, end); });
      links.slice().sort(function (x, y) {
        return x[0].compareDocumentPosition(y[0]) & Node.DOCUMENT_POSITION_FOLLOWING ? -1: 1;
      }).forEach(function (x) { nav.insertBefore(x[1], desk); });
    };
    var lens = function (l) {
      lenses.forEach(function (x) { document.body.classList.toggle("irep-lens-" + x, x === l); });
      place(l);
    };
    all(pick, "input").forEach(function (r) {
      r.addEventListener("change", function () { lens(r.value); });
    });
    lens(lenses[0]);
    nav.insertBefore(pick, nav.firstChild);
  }
  document.body.insertBefore(nav, document.body.firstChild);
  if ("IntersectionObserver" in window) {
    var seen = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        links.forEach(function (p) { p[1].classList.toggle("on", p[0] === en.target); });
      });
    }, { rootMargin: "0px 0px -70% 0px" });
    links.forEach(function (p) { seen.observe(p[0]); });
  }

  // (g) the numbers behind each chart, as CSV; a blob made here, so nothing is fetched
  var run = document.body.getAttribute("data-run") || "report";
  all(document, "figure[data-csv]").forEach(function (f, i) {
    var cap = f.querySelector("figcaption");
    var b = cap && cap.querySelector("b");
    var n = b ? b.textContent.replace(/[^0-9]/g, ""): String(i + 1);
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "irep-csv";
    btn.textContent = "CSV";
    btn.setAttribute("aria-label", "the numbers behind figure " + n + ", as CSV");
    btn.addEventListener("click", function () {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([f.getAttribute("data-csv")], { type: "text/csv" }));
      a.download = run + "-figure-" + n + ".csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    });
    (cap || f).appendChild(btn);
  });

  // (c) the tariff slider: the curve's stored points, one step each, nothing between them
  all(document, "[data-curve]").forEach(irepCurve);

  // (d) the day and week picker: the design year's stored hours, drawn as the printed day
  all(document, "[data-dispatch]").forEach(irepDispatch);

  // (e) the year slider: the history's stored years, the buildings in cells
  all(document, "[data-years]").forEach(irepYears);

  // Annex A as one table: the groups become a column, then search, sort and the tag filter;
  // a page with both lenses may hold one a lens
  sections.forEach(function (s) {
    var h = s.querySelector("h2");
    if (h && /^Annex A\./.test(h.textContent)) irepAnnexTable(s);
  });
})();

function irepCurve(host) {
  var spec;
  try { spec = JSON.parse(host.getAttribute("data-curve")); } catch (e) { return; }
  var pts = spec.points || [];
  if (!pts.length) return;
  var box = document.createElement("div");
  box.className = "irep-curve";
  box.setAttribute("data-irep", "curve");
  var lab = document.createElement("label");
  lab.textContent = "Tariff ";
  var range = document.createElement("input");
  range.type = "range";
  range.min = "0";
  range.max = String(pts.length - 1);
  range.step = "1";
  range.value = String(spec.start || 0);
  range.setAttribute("aria-label", "the tariff, one stored point of the search a step");
  lab.appendChild(range);
  box.appendChild(lab);
  var rows = [["tariff", "Tariff"], ["grant", "Grant per connection, present value"],
    ["shortfall", "The present value of the tariff shortfall on billed sales, per connection"],
    ["share", "Take-up (P50 share of households)"], ["connections", "Connections in year 5"]];
  var tbl = document.createElement("table");
  var cells = {};
  rows.forEach(function (r) {
    var tr = document.createElement("tr");
    var th = document.createElement("th");
    th.textContent = r[1];
    var td = document.createElement("td");
    td.setAttribute("data-irep-curve", r[0]);
    td.setAttribute("data-tag", spec.tags[r[0]]);
    var tag = document.createElement("td");
    tag.className = "tag";
    tag.textContent = spec.tags[r[0]];
    tr.appendChild(th);
    tr.appendChild(td);
    tr.appendChild(tag);
    tbl.appendChild(tr);
    cells[r[0]] = td;
  });
  box.appendChild(tbl);
  var where = document.createElement("p");
  where.setAttribute("data-irep-curve", "where");
  box.appendChild(where);
  var about = document.createElement("p");
  about.textContent = "The " + pts.length + " points the affordability loop stored under the "
    + spec.lens + " lens, one a step; nothing is drawn between them. D: a default or a point "
    + "of the search; P: a proxy, block 3's draws."
    + (spec.note ? " " + spec.note: "");
  box.appendChild(about);
  function show() {
    var k = parseInt(range.value, 10);
    var p = pts[k];
    rows.forEach(function (r) { cells[r[0]].textContent = p[r[0]]; });
    range.setAttribute("aria-valuetext", p.tariff);
    where.textContent = "Point " + (k + 1) + " of " + pts.length
      + (k === (spec.start || 0) ? ", the report's point": "")
      + (spec.bound ? (p.above ? "; above the affordable ceiling, ": "; at or below the "
        + "affordable ceiling, ") + spec.bound: "") + ".";
    where.className = p.above ? "irep-above": "";
  }
  range.addEventListener("input", show);
  show();
  host.parentNode.insertBefore(box, host.nextSibling);
}

function irepDispatch(host) {
  var spec;
  try { spec = JSON.parse(host.getAttribute("data-dispatch")); } catch (e) { return; }
  var S = spec.series || {};
  var hours = (S.load || []).length;
  var days = Math.floor(hours / 24);
  if (days < 1) return;
  var zero = [];
  for (var z = 0; z < hours; z++) zero.push(0);
  function ser(k) { return S[k] || zero; }
  // block 6's PV used holds what charges the battery too: drawn as the PV that reaches the
  // load and the PV that goes to the battery, which add up to it
  var pvload = [];
  for (var u = 0; u < hours; u++) pvload.push(Math.max(ser("pv")[u] - ser("charge")[u], 0));
  S.pvload = pvload;
  var C = { pvload: "#e69f00", discharge: "#1b4f72", genset: "#a63603", charge: "#9ecae1",
    unserved: "#bdbdbd", load: "#2a2420", soc: "#009e73" };
  var box = document.createElement("div");
  box.className = "irep-dispatch";
  box.setAttribute("data-irep", "dispatch");
  var row1 = document.createElement("div");
  row1.className = "irep-row";
  var mode = "day";
  function radio(val, text) {
    var lab = document.createElement("label");
    var r = document.createElement("input");
    r.type = "radio";
    r.name = "irep-dispatch-" + Math.random().toString(36).slice(2);
    r.value = val;
    r.setAttribute("data-irep-mode", val);
    lab.appendChild(r);
    lab.appendChild(document.createTextNode(" " + text));
    return lab;
  }
  var dayR = radio("day", "Day"), weekR = radio("week", "Week");
  weekR.querySelector("input").name = dayR.querySelector("input").name;
  dayR.querySelector("input").checked = true;
  row1.appendChild(dayR);
  row1.appendChild(weekR);
  var prev = document.createElement("button");
  prev.type = "button";
  prev.textContent = "\u2190";
  prev.setAttribute("aria-label", "the window before");
  var range = document.createElement("input");
  range.type = "range";
  range.min = "0";
  range.step = "1";
  range.setAttribute("aria-label", "the first day of the window, in the design year");
  var next = document.createElement("button");
  next.type = "button";
  next.textContent = "\u2192";
  next.setAttribute("aria-label", "the window after");
  row1.appendChild(prev);
  row1.appendChild(range);
  row1.appendChild(next);
  box.appendChild(row1);
  var row2 = document.createElement("div");
  row2.className = "irep-row";
  row2.appendChild(document.createTextNode("Go to:"));
  (spec.presets || []).forEach(function (p) {
    var b = document.createElement("button");
    b.type = "button";
    b.textContent = p.label;
    b.setAttribute("data-irep-preset", p.label);
    b.addEventListener("click", function () { set(p.mode, p.day); });
    row2.appendChild(b);
  });
  box.appendChild(row2);
  var title = document.createElement("p");
  title.setAttribute("data-irep-dispatch", "window");
  box.appendChild(title);
  // the chart's element parsed from markup, so its namespace comes with it
  var W = 640, H = 230, L = 46, R = 40, T = 10, B = 26;
  var wrap = document.createElement("div");
  wrap.innerHTML = "<svg viewBox='0 0 " + W + " " + H + "' role='img'></svg>";
  var svg = wrap.firstChild;
  box.appendChild(svg);
  var keys = document.createElement("p");
  var always = { pvload: 1, discharge: 1, load: 1 };
  [["pvload", "PV to the load"], ["charge", "PV to the battery"],
    ["discharge", "battery discharge"],
    ["genset", "generator"], ["unserved", "unserved"], ["load", "load"],
    ["soc", "battery state of charge (right axis)"]]
    .forEach(function (k) {
      if (!always[k[0]] && !S[k[0]]) return;
      var sw = document.createElement("span");
      sw.className = "irep-key";
      sw.style.background = C[k[0]];
      keys.appendChild(sw);
      keys.appendChild(document.createTextNode(k[1]));
    });
  box.appendChild(keys);
  var tbl = document.createElement("table");
  var rows = [["load", "Load"], ["pv", "PV used"], ["charge", "of which to the battery"],
    ["discharge", "Battery discharge"], ["genset", "Generator"], ["spilled", "PV spilled"],
    ["unserved", "Unserved"]];
  var cells = {};
  rows.forEach(function (r) {
    var tr = document.createElement("tr");
    var th = document.createElement("th");
    th.textContent = r[1] + ", kWh in the window";
    var td = document.createElement("td");
    td.setAttribute("data-irep-dispatch", r[0]);
    td.setAttribute("data-tag", spec.tag || "D");
    var tag = document.createElement("td");
    tag.textContent = spec.tag || "D";
    tag.style.color = "#777";
    tr.appendChild(th);
    tr.appendChild(td);
    tr.appendChild(tag);
    tbl.appendChild(tr);
    cells[r[0]] = td;
  });
  box.appendChild(tbl);
  var about = document.createElement("p");
  about.textContent = "The design year's " + hours.toLocaleString("en-US") + " hours as block 6 "
    + "stored them, to the watt; nothing is sized or computed again. D: block 6's dispatch."
    + (spec.note ? " " + spec.note: "");
  box.appendChild(about);
  function el(name, attrs) {
    var e = document.createElementNS(svg.namespaceURI, name);
    for (var a in attrs) e.setAttribute(a, attrs[a]);
    return e;
  }
  function txt(px, py, anchor, fill, text) {
    var t = el("text", { x: px, y: py, "text-anchor": anchor, "font-size": "9", fill: fill });
    t.textContent = text;
    svg.appendChild(t);
  }
  function kwh(a, b, k) {
    var s = 0, v = ser(k);
    for (var i = a; i < b; i++) s += v[i];
    return Math.round(s / 1000).toLocaleString("en-US");
  }
  function draw(a, b) {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var n = b - a, top = 0;
    var stack = [];
    for (var i = a; i < b; i++) {
      var t = (ser("pv")[i] + ser("discharge")[i] + ser("genset")[i] + ser("unserved")[i]) / 1000;
      stack.push(t);
      top = Math.max(top, t, ser("load")[i] / 1000);
    }
    top = top > 0 ? top * 1.08: 1;
    function x(i) { return L + (W - L - R) * (n > 1 ? i / (n - 1): 0); }
    function y(v) { return T + (H - T - B) * (1 - v / top); }
    function pt(j, v) { return x(j).toFixed(1) + "," + y(v).toFixed(1); }
    var base = [];
    for (var j = 0; j < n; j++) base.push(0);
    function band(k, scale) {
      var v = ser(k), up = [], d = "";
      for (var j2 = 0; j2 < n; j2++) up.push(base[j2] + v[a + j2] / 1000 * (scale || 1));
      for (var j3 = 0; j3 < n; j3++) d += (j3 ? "L": "M") + pt(j3, up[j3]);
      for (var j4 = n - 1; j4 >= 0; j4--) d += "L" + pt(j4, base[j4]);
      svg.appendChild(el("path", { d: d + "Z", fill: C[k], "data-irep-band": k }));
      base = up;
    }
    ["pvload", "charge", "discharge", "genset", "unserved"].forEach(function (k) {
      if (S[k]) band(k);
    });
    var dl = "", vl = ser("load");
    for (var m = 0; m < n; m++) dl += (m ? "L": "M") + pt(m, vl[a + m] / 1000);
    svg.appendChild(el("path", { d: dl, fill: "none", stroke: C.load, "stroke-width": "1.4",
      "data-irep-band": "load" }));
    if (S.soc) {
      var ds = "";
      for (var q = 0; q < n; q++) {
        var sy = T + (H - T - B) * (1 - S.soc[a + q] / 1000);
        ds += (q ? "L": "M") + x(q).toFixed(1) + "," + sy.toFixed(1);
      }
      svg.appendChild(el("path", { d: ds, fill: "none", stroke: C.soc, "stroke-width": "1.2",
        "stroke-dasharray": "4 2", "data-irep-band": "soc" }));
    }
    svg.appendChild(el("line", { x1: L, x2: W - R, y1: y(0), y2: y(0), stroke: "#999" }));
    var e10 = Math.pow(10, Math.floor(Math.log(top / 4) / Math.LN10));
    var f = top / 4 / e10;
    var stepv = (f <= 1 ? 1: f <= 2 ? 2: f <= 5 ? 5: 10) * e10;
    for (var v = 0; v <= top; v += stepv) {
      txt(L - 4, y(v) + 3, "end", stepv >= 1 ? Math.round(v).toString(): v.toFixed(1));
    }
    txt(10, T + 8, "start", "kW");
    if (S.soc) {
      [0, 50, 100].forEach(function (p) {
        txt(W - R + 4, T + (H - T - B) * (1 - p / 100) + 3, "start", C.soc, p + "%");
      });
    }
    var step = n <= 24 ? 6: 24;
    for (var h = 0; h < n; h += step) {
      var tick = n <= 24 ? h + ":00": "day " + (Math.floor((a + h) / 24) + 1);
      txt(x(h), H - 8, "middle", tick);
    }
    rows.forEach(function (r) { cells[r[0]].textContent = kwh(a, b, r[0]); });
  }
  function set(m, day) {
    mode = m;
    dayR.querySelector("input").checked = m === "day";
    weekR.querySelector("input").checked = m === "week";
    var span = m === "day" ? 1: 7;
    var last = Math.max(days - span, 0);
    range.max = String(last);
    day = Math.max(0, Math.min(last, day | 0));
    range.value = String(day);
    var a = day * 24, b = Math.min((day + span) * 24, hours);
    title.textContent = "Design year" + (spec.year ? " " + spec.year: "") + ", "
      + (m === "day" ? "day " + (day + 1): "days " + (day + 1) + " to " + (day + span))
      + " of " + days + " (hours " + a + " to " + (b - 1) + ").";
    svg.setAttribute("aria-label", title.textContent);
    draw(a, b);
  }
  function at() { return +range.value; }
  function span() { return mode === "day" ? 1: 7; }
  dayR.querySelector("input").addEventListener("change", function () { set("day", at()); });
  weekR.querySelector("input").addEventListener("change", function () { set("week", at()); });
  range.addEventListener("input", function () { set(mode, at()); });
  prev.addEventListener("click", function () { set(mode, at() - span()); });
  next.addEventListener("click", function () { set(mode, at() + span()); });
  var first = (spec.presets || [])[0];
  set(first ? first.mode: "day", first ? first.day: 0);
  host.parentNode.insertBefore(box, host.nextSibling);
}

function irepYears(host) {
  var spec;
  try { spec = JSON.parse(host.getAttribute("data-years")); } catch (e) { return; }
  var S = spec.series || {};
  var box = document.createElement("div");
  box.className = "irep-years";
  box.setAttribute("data-irep", "years");
  var lab = document.createElement("label");
  lab.textContent = "Year ";
  var range = document.createElement("input");
  range.type = "range";
  range.min = String(spec.first);
  range.max = String(spec.last);
  range.step = "1";
  range.value = String(spec.start);
  range.setAttribute("aria-label", "the year the map and the figures show");
  var shown = document.createElement("b");
  shown.setAttribute("data-irep-years", "year");
  lab.appendChild(range);
  lab.appendChild(shown);
  box.appendChild(lab);
  // what the cells show: lit by the year (HREA), or seen by it (Open Buildings), as on the app
  var mode = "lit";
  var modes = document.createElement("div");
  modes.className = "irep-modes";
  modes.setAttribute("role", "radiogroup");
  modes.setAttribute("aria-label", "what the cells show");
  if (spec.seen_years && S.seen) {
    [["lit", "lit (HREA)"], ["seen", "seen (Open Buildings)"]].forEach(function (m) {
      var l = document.createElement("label");
      var r = document.createElement("input");
      r.type = "radio";
      r.name = "irep-years-mode";
      r.value = m[0];
      r.checked = m[0] === mode;
      r.setAttribute("data-irep-mode", m[0]);
      r.addEventListener("change", function () { mode = m[0]; show(); });
      l.appendChild(r);
      l.appendChild(document.createTextNode(" " + m[1]));
      modes.appendChild(l);
    });
    box.appendChild(modes);
  }
  var body = document.createElement("div");
  body.className = "irep-yearbody";
  box.appendChild(body);
  // the cells' map, drawn from markup so its namespace comes with it
  var W = 300, H = 240, P = 8;
  var wrap = document.createElement("div");
  wrap.innerHTML = "<svg viewBox='0 0 " + W + " " + H + "' role='img'></svg>";
  var svg = wrap.firstChild;
  var cells = spec.cells || [];
  var g = spec.grid;
  if (g && cells.length) body.appendChild(svg);
  var xs = [], ys = [];
  (spec.outline || []).forEach(function (r) {
    r.forEach(function (p) { xs.push(p[0]); ys.push(p[1]); });
  });
  if (g) cells.forEach(function (c) {
    xs.push(g[0] + c[0] * g[2], g[0] + (c[0] + 1) * g[2]);
    ys.push(g[1] + c[1] * g[3], g[1] + (c[1] + 1) * g[3]);
  });
  var minx = Math.min.apply(null, xs), maxx = Math.max.apply(null, xs);
  var miny = Math.min.apply(null, ys), maxy = Math.max.apply(null, ys);
  var k = Math.cos(((miny + maxy) / 2) * Math.PI / 180);
  var sc = Math.min((W - 2 * P) / Math.max((maxx - minx) * k, 1e-9),
    (H - 2 * P) / Math.max(maxy - miny, 1e-9));
  function px(x) { return P + (x - minx) * k * sc; }
  function py(y) { return H - P - (y - miny) * sc; }
  function el(name, attrs) {
    var e = document.createElementNS(svg.namespaceURI, name);
    for (var a in attrs) e.setAttribute(a, attrs[a]);
    return e;
  }
  var rects = cells.map(function (c) {
    var r = el("rect", { x: px(g[0] + c[0] * g[2]).toFixed(1),
      y: py(g[1] + (c[1] + 1) * g[3]).toFixed(1), width: (g[2] * k * sc).toFixed(1),
      height: (g[3] * sc).toFixed(1), stroke: "#fff", "stroke-width": "0.4",
      "data-irep-cell": c[0] + "," + c[1] });
    svg.appendChild(r);
    return r;
  });
  (spec.outline || []).forEach(function (ring) {
    var d = "";
    ring.forEach(function (p, i) {
      d += (i ? "L": "M") + px(p[0]).toFixed(1) + "," + py(p[1]).toFixed(1);
    });
    svg.appendChild(el("path", { d: d + "Z", fill: "none", stroke: "#2a2420",
      "stroke-width": "1" }));
  });
  var tbl = document.createElement("table");
  var order = ["lit", "seen", "li", "bm", "ob", "ghsl", "pop", "demand"];
  var cellsOut = {};
  order.forEach(function (key) {
    if (!S[key]) return;
    var tr = document.createElement("tr");
    var th = document.createElement("th");
    th.textContent = spec.labels[key];
    var td = document.createElement("td");
    td.setAttribute("data-irep-years", key);
    td.setAttribute("data-tag", spec.tags[key]);
    var tag = document.createElement("td");
    tag.textContent = spec.tags[key];
    tag.style.color = "#777";
    tr.appendChild(th);
    tr.appendChild(td);
    tr.appendChild(tag);
    tbl.appendChild(tr);
    cellsOut[key] = td;
  });
  body.appendChild(tbl);
  var keyp = document.createElement("p");
  if (g && cells.length) box.appendChild(keyp);
  var where = document.createElement("p");
  where.setAttribute("data-irep-years", "where");
  box.appendChild(where);
  var about = document.createElement("p");
  box.appendChild(about);
  var gone = "#ffffff";
  var ends = { lit: [217, 217, 217, 230, 159, 0], seen: [217, 217, 217, 0, 114, 178] };
  function mix(t) {
    // grey (none) to orange (all lit) or blue (all seen)
    var e = ends[mode];
    var rgb = [0, 1, 2].map(function (i) { return Math.round(e[i] + (e[i + 3] - e[i]) * t); });
    return "rgb(" + rgb.join(",") + ")";
  }
  function keys() {
    keyp.textContent = "";
    var lit = mode === "lit";
    [[mix(0), lit ? "no building lit": "none seen"], [mix(0.5), "some"],
      [mix(1), lit ? "all lit": "all seen"],
      [gone, lit ? "no HREA reading": "no Open Buildings reading"]].forEach(function (k2) {
      var sw = document.createElement("span");
      sw.className = "irep-key";
      sw.style.background = k2[0];
      sw.style.border = "1px solid #bbb";
      keyp.appendChild(sw);
      keyp.appendChild(document.createTextNode(k2[1]));
    });
    about.textContent = "The buildings in " + (g ? "cells 100 m across": "cells")
      + ", never one building, each cell coloured by the share of its buildings "
      + (lit ? "HREA reads as lit by the year. "
: "Open Buildings sees by the year (presence " + Number(spec.seen_threshold).toFixed(2)
          + " or more at the centroid). " + spec.seen_note + " ")
      + spec.note + " Values as the run stored them; P: a proxy, D: a default.";
  }
  function fmt(n) { return Math.round(n).toLocaleString("en-US"); }
  function show() {
    var y = +range.value;
    shown.textContent = String(y);
    keys();
    var ly = spec.lit_last != null ? Math.min(y, spec.lit_last): y;
    var sy = spec.seen_years ? Math.min(y, spec.seen_years[1]): y;
    var before = spec.seen_years && y < spec.seen_years[0];
    cells.forEach(function (c, i) {
      var lit = 0, seen = 0;
      c[3].forEach(function (p) { if (p[0] <= ly) lit += p[1]; });
      (c[5] || []).forEach(function (p) { if (p[0] <= sy) seen += p[1]; });
      var known = c[2] - c[4];
      var fill = mode === "lit"
        ? (known > 0 || lit > 0 ? mix(c[2] ? lit / c[2]: 0): gone)
: (before ? gone: mix(c[2] ? seen / c[2]: 0));
      rects[i].setAttribute("fill", fill);
      rects[i].setAttribute("data-irep-lit", lit + "/" + c[2]);
      rects[i].setAttribute("data-irep-seen", (before ? 0: seen) + "/" + c[2]);
    });
    var v;
    var none = "not in the series";
    function at(key) { return S[key] ? S[key][String(y)]: undefined; }
    if (cellsOut.lit) {
      v = at("lit");
      cellsOut.lit.textContent = v ? fmt(v[0]) + " of " + fmt(v[1]) + " read": "not in the series";
    }
    if (cellsOut.seen) {
      v = at("seen");
      cellsOut.seen.textContent = v ? fmt(v[0]) + " of " + fmt(v[1]): none;
    }
    ["li", "bm"].forEach(function (key) {
      if (!cellsOut[key]) return;
      v = at(key);
      cellsOut[key].textContent = v == null ? "not in the series": v.toFixed(2);
    });
    if (cellsOut.ob) { v = at("ob"); cellsOut.ob.textContent = v == null ? none: fmt(v); }
    if (cellsOut.ghsl) {
      v = at("ghsl");
      cellsOut.ghsl.textContent = v == null ? none: v[0].toFixed(1) + (v[1] ? ", projected": "");
    }
    if (cellsOut.pop) {
      v = at("pop");
      cellsOut.pop.textContent = v == null ? none: fmt(v[0]) + (v[1] ? ", projected": "");
    }
    if (cellsOut.demand) {
      v = at("demand");
      cellsOut.demand.textContent = v == null ? "not in the series": fmt(v);
    }
    if (mode === "lit") {
      where.textContent = spec.lit_last != null && y > spec.lit_last
        ? "HREA reads to " + spec.lit_last + ": the map shows " + spec.lit_last
          + "'s lit buildings."
: "";
    } else {
      where.textContent = before
        ? "Open Buildings reads from " + spec.seen_years[0] + "."
: y > spec.seen_years[1] ? "Open Buildings reads to " + spec.seen_years[1]
          + ": the map shows the buildings it sees by " + spec.seen_years[1] + ".": "";
    }
    svg.setAttribute("aria-label", "the buildings " + mode + " by " + y + ", in cells");
  }
  range.addEventListener("input", show);
  show();
  host.parentNode.insertBefore(box, host.nextSibling);
}

function irepAnnexTable(annexA) {
  function all(root, sel) { return Array.prototype.slice.call(root.querySelectorAll(sel)); }
  var tables = all(annexA, "table");
  if (!tables.length) return;
  var rows = [];
  tables.forEach(function (t) {
    var cap = t.querySelector("caption");
    var group = cap ? cap.textContent: "";
    group = group.replace(/^Table \d+\.\s*Assumptions:\s*/, "").replace(/\.$/, "");
    all(t, "tbody tr").forEach(function (tr) {
      var cells = all(tr, "td").map(function (td) { return td.textContent; });
      rows.push({ cells: [group].concat(cells) });
    });
  });
  var head = ["page", "assumption", "value", "tag", "source or basis"];
  var tbl = document.createElement("table");
  tbl.className = "annex tiny irep-annex";
  tbl.innerHTML = "<thead><tr>"
    + head.map(function (x) { return "<th>" + x + "</th>"; }).join("")
    + "</tr></thead><tbody></tbody>";
  var body = tbl.querySelector("tbody");
  rows.forEach(function (r) {
    var tr = document.createElement("tr");
    tr.setAttribute("data-tag", r.cells[3]);
    r.cells.forEach(function (c) {
      var td = document.createElement("td");
      td.textContent = c;
      tr.appendChild(td);
    });
    r.tr = tr;
    body.appendChild(tr);
  });
  var tools = document.createElement("div");
  tools.className = "irep-tools";
  tools.innerHTML = "<input type='search' placeholder='Search the assumptions'"
    + " aria-label='search the assumptions'>"
    + ["M", "P", "D", "U", "R"].map(function (t) {
      return "<label><input type='checkbox' data-tag-filter='" + t + "' checked> " + t + "</label>";
    }).join("")
    + "<span class='irep-count'></span>";
  var search = tools.querySelector("input[type=search]");
  var count = tools.querySelector(".irep-count");
  var boxes = all(tools, "[data-tag-filter]");
  function apply() {
    var q = search.value.trim().toLowerCase();
    var on = {};
    boxes.forEach(function (b) { on[b.getAttribute("data-tag-filter")] = b.checked; });
    var shown = 0;
    rows.forEach(function (r) {
      var ok = on[r.cells[3]] !== false && (!q || r.cells.join(" ").toLowerCase().indexOf(q) >= 0);
      r.tr.style.display = ok ? "": "none";
      if (ok) shown++;
    });
    count.textContent = shown + " of " + rows.length + " shown";
  }
  search.addEventListener("input", apply);
  boxes.forEach(function (b) { b.addEventListener("change", apply); });
  var dir = {};
  var ths = all(tbl, "th");
  ths.forEach(function (th, i) {
    th.addEventListener("click", function () {
      dir[i] = dir[i] === "asc" ? "desc": "asc";
      ths.forEach(function (x) { x.classList.remove("asc", "desc"); });
      th.classList.add(dir[i]);
      var k = dir[i] === "asc" ? 1: -1;
      rows.sort(function (a, b) {
        var x = a.cells[i], y = b.cells[i];
        var nx = parseFloat(x.replace(/,/g, "")), ny = parseFloat(y.replace(/,/g, ""));
        if (!isNaN(nx) && !isNaN(ny)) return (nx - ny) * k;
        return x.localeCompare(y) * k;
      });
      rows.forEach(function (r) { body.appendChild(r.tr); });
    });
  });
  tables[0].parentNode.insertBefore(tools, tables[0]);
  tables[0].parentNode.insertBefore(tbl, tables[0]);
  tables.forEach(function (t) {
    t.style.display = "none";
    t.setAttribute("data-irep", "printed");
  });
  apply();
}
"""

# (a) the maps: drawn once a map's figure comes near the screen, in the printed map's
# colours and words; the printed image stays for print and behind the caption's button
MAP_STYLE = """
@media screen {
  figure.irep-live > img, figure.irep-live > svg { display: none; }
  figure:not(.irep-live) > .irep-mapwrap { display: none; }
  .irep-map { width: 100%; height: 26rem; border: 1px solid #ddd; background: #fbfaf7; }
  ul.irep-legend { list-style: none; margin: 0.35rem 0 0; padding: 0; display: flex;
    flex-wrap: wrap; gap: 0.2rem 0.9rem; font: 0.72rem/1.3 'DejaVu Sans', Arial, sans-serif; }
  ul.irep-legend label { cursor: pointer; }
  ul.irep-legend input { margin: 0 0.3em 0 0; vertical-align: -0.1em; }
  .irep-sw { display: inline-block; width: 1.3em; height: 0.8em; margin-right: 0.3em;
    vertical-align: -0.05em; border-radius: 2px; }
  .irep-sw-line { height: 0; border-radius: 0; }
  .irep-sw-point { width: 0.8em; border-radius: 50%; border: 1px solid #2a2420; }
  p.irep-mapnote { font-size: 0.72rem; color: #555; margin: 0.25rem 0 0; }
  button.irep-maptoggle { margin-left: 0.5em; padding: 0 0.45em; font-size: 0.75em;
    cursor: pointer; border: 1px solid #9ab; border-radius: 3px; background: #f4f8fb;
    color: #1b4f72; }
  .maplibregl-popup-content { font: 0.78rem/1.35 'DejaVu Sans', Arial, sans-serif; }
}
@media print {
  .irep-mapwrap, button.irep-maptoggle { display: none !important; }
  figure.irep-live > img, figure.irep-live > svg { display: block !important; }
}
"""

MAP_SCRIPT = r"""
(function () {
  var figs = Array.prototype.slice.call(document.querySelectorAll("figure[data-map]"));
  if (!figs.length || !window.maplibregl) return;
  var INK = "#2a2420";
  // a cell's square on its grid, as the printed map's `cell_grid` lays it
  function square(g, i, j) {
    var x0 = g[0] + i * g[2], y0 = g[1] + j * g[3];
    var x1 = g[0] + (i + 1) * g[2], y1 = g[1] + (j + 1) * g[3];
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]];
  }
  function features(l) {
    return l.data.map(function (d, k) {
      var g = l.kind === "fill" ? { type: "Polygon", coordinates: d }
        : l.kind === "line" ? { type: "LineString", coordinates: d }
        : l.kind === "point" ? { type: "Point", coordinates: d }
        : { type: "Polygon", coordinates: square(l.grid, d[0], d[1]) };
      return {
        type: "Feature",
        geometry: g,
        properties: { tip: l.tips ? l.tips[k] : "", color: l.colors ? l.colors[k] : l.color }
      };
    });
  }
  function style(spec) {
    var st = {
      version: 8,
      sources: {},
      layers: [{ id: "paper", type: "background", paint: { "background-color": "#fbfaf7" } }]
    };
    spec.layers.forEach(function (l, n) {
      var id = "l" + n, c = ["get", "color"];
      var fc = { type: "FeatureCollection", features: features(l) };
      st.sources[id] = { type: "geojson", data: fc };
      if (l.kind === "fill" || l.kind === "cells") {
        st.layers.push({ id: id, type: "fill", source: id, paint: {
          "fill-color": c, "fill-outline-color": c,
          "fill-opacity": l.opacity || (l.kind === "cells" ? 0.85 : 0.95) } });
      } else if (l.kind === "line") {
        var paint = { "line-color": c, "line-width": l.width || 1.2 };
        if (l.dash) paint["line-dasharray"] = [3, 2];
        st.layers.push({ id: id, type: "line", source: id, paint: paint });
      } else {
        st.layers.push({ id: id, type: "circle", source: id, paint: {
          "circle-radius": 5, "circle-color": c,
          "circle-stroke-color": INK, "circle-stroke-width": 0.8 } });
      }
    });
    return st;
  }
  // the legend, each entry a switch for its layer
  function legend(spec, f) {
    var ul = document.createElement("ul");
    ul.className = "irep-legend";
    spec.layers.forEach(function (l, n) {
      if (l.legend === false) return;
      var li = document.createElement("li");
      var lab = document.createElement("label");
      var box = document.createElement("input");
      box.type = "checkbox";
      box.checked = true;
      box.setAttribute("data-irep-layer", "l" + n);
      box.setAttribute("aria-label", "show " + l.label);
      box.addEventListener("change", function () {
        var vis = box.checked ? "visible" : "none";
        if (f.irepMap) f.irepMap.setLayoutProperty("l" + n, "visibility", vis);
      });
      var sw = document.createElement("span");
      sw.className = "irep-sw irep-sw-" + (l.kind === "cells" ? "fill" : l.kind);
      if (l.ramp) {
        sw.style.background = "linear-gradient(90deg, " + l.ramp[0] + ", " + l.ramp[1] + ")";
      } else if (l.kind === "line") {
        sw.style.borderTop = (l.dash ? "2px dashed " : "3px solid ") + l.color;
      } else {
        sw.style.background = l.color;
      }
      lab.appendChild(box);
      lab.appendChild(sw);
      lab.appendChild(document.createTextNode(l.label));
      li.appendChild(lab);
      ul.appendChild(li);
    });
    return ul;
  }
  function draw(f, spec, box) {
    var map;
    try {
      map = new maplibregl.Map({
        container: box, style: style(spec), bounds: spec.bounds,
        fitBoundsOptions: { padding: 8 }, attributionControl: false,
        dragRotate: false, pitchWithRotate: false, maxZoom: 19
      });
    } catch (e) {
      return false;
    }
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    var who = document.createElement("span");
    who.textContent = spec.attribution;
    map.addControl(new maplibregl.AttributionControl({
      compact: false, customAttribution: who.innerHTML }), "bottom-right");
    var tipped = [];
    spec.layers.forEach(function (l, n) { if (l.tips) tipped.push("l" + n); });
    // one answer a click: the topmost feature that has words, within a few pixels so a
    // line or a point is easy to hit
    function near(p) { return [[p.x - 4, p.y - 4], [p.x + 4, p.y + 4]]; }
    // the layers switched on, read at the click, not from the last frame drawn
    function shown() {
      return tipped.filter(function (id) {
        return map.getLayoutProperty(id, "visibility") !== "none";
      });
    }
    map.on("click", function (e) {
      var hit = map.queryRenderedFeatures(near(e.point), { layers: shown() })[0];
      if (!hit || !hit.properties.tip) return;
      new maplibregl.Popup({ maxWidth: "18rem" }).setLngLat(e.lngLat)
        .setText(hit.properties.tip).addTo(map);
    });
    map.on("mousemove", function (e) {
      var on = map.queryRenderedFeatures(near(e.point), { layers: shown() }).length > 0;
      map.getCanvas().style.cursor = on ? "pointer" : "";
    });
    map.on("load", function () { f.setAttribute("data-irep-map", "ready"); });
    f.irepMap = map;
    return true;
  }
  figs.forEach(function (f) {
    var spec;
    try { spec = JSON.parse(f.getAttribute("data-map")); } catch (e) { return; }
    var wrap = document.createElement("div");
    wrap.className = "irep-mapwrap";
    var box = document.createElement("div");
    box.className = "irep-map";
    box.setAttribute("role", "region");
    box.setAttribute("aria-label", "a map that pans and zooms");
    wrap.appendChild(box);
    wrap.appendChild(legend(spec, f));
    if (spec.note) {
      var p = document.createElement("p");
      p.className = "irep-mapnote";
      p.textContent = spec.note;
      wrap.appendChild(p);
    }
    f.insertBefore(wrap, f.firstChild);
    f.classList.add("irep-live");
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "irep-maptoggle";
    btn.textContent = "Printed map";
    btn.addEventListener("click", function () {
      var live = f.classList.toggle("irep-live");
      btn.textContent = live ? "Printed map" : "Pan and zoom";
      if (live && f.irepMap) f.irepMap.resize();
    });
    (f.querySelector("figcaption") || f).appendChild(btn);
    var started = false;
    function start() {
      if (started) return;
      started = true;
      if (!draw(f, spec, box)) {
        // no WebGL here: the printed map stays, as it was
        f.classList.remove("irep-live");
        wrap.remove();
        btn.remove();
      }
    }
    if (!("IntersectionObserver" in window)) return start();
    var near = new IntersectionObserver(function (entries) {
      if (!entries.some(function (en) { return en.isIntersecting; })) return;
      near.disconnect();
      start();
    }, { rootMargin: "400px 0px" });
    near.observe(f);
  });
})();
"""


@lru_cache(maxsize=1)
def maplibre() -> tuple[str, str]:
    """The library's stylesheet and script, laid into the page; the script without its
    source-map comment, so nothing in the file points outside it."""
    css = (VENDOR / "maplibre-gl.css").read_text("utf-8")
    js = (VENDOR / "maplibre-gl.js").read_text("utf-8")
    js = "\n".join(x for x in js.split("\n") if not x.startswith("//# sourceMappingURL="))
    return css, js


MARK = "<!-- interactive report, items f, g and h -->"


def interactive(page: str) -> str:
    """The printed page with the screen's overlay: the style in the head, the script before
    the end of the body, and for a page with a map the maps' library and script after it.
    The page's own markup is untouched, so `page` is still what the PDF prints, and a page
    already carrying the overlay is returned as it is."""
    if MARK in page:
        return page
    style = f"<style media='screen,print'>{STYLE}</style>"
    script = f"{MARK}<script>{SCRIPT}</script>"
    if HAS_MAP in page:
        # (a) only a page with a map carries the library
        css, js = maplibre()
        style += f"<style media='screen,print'>{css}{MAP_STYLE}</style>"
        script += f"<script>{js}</script><script>{MAP_SCRIPT}</script>"
    head_end = page.find("</head>")
    out = page[:head_end] + style + page[head_end:] if head_end >= 0 else style + page
    body_end = out.rfind("</body>")
    return out[:body_end] + script + out[body_end:] if body_end >= 0 else out + script


def printed(served: str) -> str | None:
    """The page a served preview was laid over (`interactive`'s inverse), so a PDF can print the
    report its preview already assembled: the overlay's style and script taken out where
    `interactive` put them, and the result given only when laying the overlay over it again gives
    back `served` exactly. Any other page, a page without the overlay or a page laid over twice,
    gives None."""
    if MARK not in served:
        return None
    css, js = maplibre()
    base_style = f"<style media='screen,print'>{STYLE}</style>"
    base_script = f"{MARK}<script>{SCRIPT}</script>"
    for with_map in (True, False):
        style = base_style + (
            f"<style media='screen,print'>{css}{MAP_STYLE}</style>" if with_map else ""
        )
        script = base_script + (
            f"<script>{js}</script><script>{MAP_SCRIPT}</script>" if with_map else ""
        )
        i = served.find(style)
        if i < 0:
            continue
        page = served[:i] + served[i + len(style) :]
        j = page.rfind(script)
        if j < 0:
            continue
        page = page[:j] + page[j + len(script) :]
        if MARK not in page and interactive(page) == served:
            return page
    return None
