// Site and resource, PV layout, on the map (the fitted plots, the fences, the tables and the
// connection lines in GISEle-L itself, not only the separate viewer). Everything is drawn from the
// PV job's stored result, the answer the tab already reads (`GET /api/runs/{id}/pv-siting`): each
// fitted plot's searched outline, its fitted layout (the fence, the panel tables, the power house
// and the access track) and its line to the centre of the load. Nothing is computed here.
//
// The 1st plot, built here, is drawn solid; the 2nd and 3rd, its fallbacks, dashed and fainter.
// A line follows its mapped route where the job routed it round water, and otherwise runs
// straight from the power house to the centre of the load, as the job priced it (pv-siting/6).

import { GeoJsonLayer, TextLayer } from "@deck.gl/layers";
import { PathStyleExtension } from "@deck.gl/extensions";
import type { Layer } from "@deck.gl/core";
import { fmt } from "./components/Num";
import { OI, VOLTAGE, hex, type RGB } from "./pages/legends";
import { RANKS, lineText, type PvCandidate, type PvSiting } from "./pvLayout";

type RGBA = [number, number, number, number];
type Swatch = [string, string, ("box" | "line" | "dash" | "dot")?];

// the layout's roles a reader is shown; the DC cables, trench, gate and walkways stay with the
// viewer, under the panels at this scale
const SHOWN = ["access_track", "enclosure", "pv_table", "power_house"] as const;

/** A fitted plot as the map draws it: its rank, outline, layout features and line. */
export interface PvDrawn {
  rank: number;
  candidate: PvCandidate;
  outline: GeoJSON.Feature | null;
  layout: GeoJSON.Feature[];
  line: GeoJSON.Feature | null;
  label: [number, number] | null;
}

const point = (g: unknown): [number, number] | null => {
  const p = g as GeoJSON.Point | undefined;
  return p?.type === "Point" && Array.isArray(p.coordinates) ? [Number(p.coordinates[0]), Number(p.coordinates[1])] : null;
};

/** The plots the map draws, in rank order; none before the result lands or where it holds none. */
export function pvDrawn(pv: PvSiting | null): PvDrawn[] {
  const plots = (pv?.candidates ?? []) as (PvCandidate & {
    polygon?: GeoJSON.Geometry;
    power_house?: GeoJSON.Geometry;
    layout?: GeoJSON.FeatureCollection;
  })[];
  return plots.map((c, rank) => {
    const k = c.cost?.connection as PvCandidate["cost"]["connection"] & {
      route_line?: GeoJSON.Geometry;
      target?: { kind: string; point?: GeoJSON.Geometry };
    };
    const house = point(c.power_house);
    const end = point(k?.target?.point);
    const props = { rank, voltage: k?.voltage?.startsWith("LV") ? "LV" : "MV" };
    const line: GeoJSON.Feature | null = k?.route_line
      ? { type: "Feature", geometry: k.route_line, properties: props }
      : house && end
        ? { type: "Feature", geometry: { type: "LineString", coordinates: [house, end] }, properties: props }
        : null;
    return {
      rank,
      candidate: c,
      outline: c.polygon ? { type: "Feature", geometry: c.polygon, properties: { rank } } : null,
      layout: (c.layout?.features ?? [])
        .filter((f) => (SHOWN as readonly string[]).includes(String(f.properties?.role)))
        .map((f) => ({ ...f, properties: { ...f.properties, rank } })),
      line,
      label: house,
    };
  });
}

const fc = (features: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features });
const rgba = (c: RGB, a: number): RGBA => [...c, a];
const built = (f: GeoJSON.Feature) => Number(f.properties?.rank) === 0;
const role = (f: GeoJSON.Feature) => String(f.properties?.role ?? "");
// the fallbacks' outlines and lines dashed (made when drawn, as the Results map makes its own)
const dashed = () => ({
  extensions: [new PathStyleExtension({ dash: true })],
  getDashArray: (f: GeoJSON.Feature) => (built(f) ? [0, 0] : [5, 3]),
  dashJustified: true,
});

/** Whether any plot carries something to draw (a result without geometry draws nothing). */
export function pvDrawable(drawn: PvDrawn[]): boolean {
  return drawn.some((d) => d.outline !== null || d.layout.length > 0 || d.line !== null);
}

/** The deck layers: the outlines under the layouts under the lines, the ranks on top; each
 * panel over its table from close zoom, where the panels are passed. */
export function pvLayoutLayers(drawn: PvDrawn[], panels: GeoJSON.Feature[] = [], panelsOn = false): Layer[] {
  if (!pvDrawable(drawn)) return [];
  const outlines = drawn.flatMap((d) => (d.outline ? [d.outline] : []));
  const layout = drawn.flatMap((d) => d.layout);
  const lines = drawn.flatMap((d) => (d.line ? [d.line] : []));
  const labels = drawn.flatMap((d) => (d.label ? [{ position: d.label, text: RANKS[d.rank]?.label ?? String(d.rank + 1), rank: d.rank }] : []));
  return [
    new GeoJsonLayer({
      id: "pv-plots",
      data: fc(outlines),
      filled: true,
      stroked: true,
      getFillColor: (f: GeoJSON.Feature) => rgba(OI.green, built(f) ? 50 : 20),
      getLineColor: (f: GeoJSON.Feature) => rgba(OI.green, built(f) ? 240 : 150),
      getLineWidth: (f: GeoJSON.Feature) => (built(f) ? 2.5 : 1.5),
      lineWidthUnits: "pixels",
      pickable: true,
      ...dashed(),
    }),
    new GeoJsonLayer({
      id: "pv-layout",
      data: fc(layout),
      filled: true,
      stroked: true,
      getFillColor: (f: GeoJSON.Feature) => {
        const a = built(f) ? 1 : 0.55;
        const r = role(f);
        if (r === "pv_table") return rgba(OI.orange, 235 * a);
        if (r === "power_house") return rgba(OI.ink, 235 * a);
        if (r === "access_track") return rgba(OI.sand, 200 * a);
        return [0, 0, 0, 0];
      },
      getLineColor: (f: GeoJSON.Feature) => (role(f) === "enclosure" ? rgba(OI.ink, built(f) ? 230 : 130) : [0, 0, 0, 0]),
      getLineWidth: (f: GeoJSON.Feature) => (role(f) === "enclosure" ? 1.5 : 0),
      lineWidthUnits: "pixels",
      pickable: true,
    }),
    ...pvPanelsLayer(panels, panelsOn),
    new GeoJsonLayer({
      id: "pv-lines",
      data: fc(lines),
      stroked: true,
      getLineColor: (f: GeoJSON.Feature) => rgba(VOLTAGE[String(f.properties?.voltage)] ?? OI.blue, built(f) ? 240 : 150),
      getLineWidth: (f: GeoJSON.Feature) => (built(f) ? 3 : 2),
      lineWidthUnits: "pixels",
      pickable: true,
      ...dashed(),
    }),
    new TextLayer({
      id: "pv-ranks",
      data: labels,
      getPosition: (d: { position: [number, number] }) => d.position,
      getText: (d: { text: string }) => d.text,
      getSize: 12,
      getColor: [255, 255, 255],
      background: true,
      getBackgroundColor: (d: { rank: number }) => rgba(OI.green, d.rank === 0 ? 245 : 170),
      backgroundPadding: [4, 2],
      getPixelOffset: [0, -16],
    }),
  ];
}

/** The key: each thing drawn, only where some plot holds it. */
export function pvLayoutLegend(drawn: PvDrawn[]): Swatch[] {
  if (!pvDrawable(drawn)) return [];
  const has = (r: string) => drawn.some((d) => d.layout.some((f) => role(f) === r));
  const lines = drawn.flatMap((d) => (d.line ? [String(d.line.properties?.voltage)] : []));
  return [
    ["the 1st plot, built here", hex(OI.green)],
    ...(drawn.length > 1 ? ([["the fallback plots", hex(OI.green), "dash"]] as Swatch[]) : []),
    ...(has("enclosure") ? ([["fence", hex(OI.ink), "line"]] as Swatch[]) : []),
    ...(has("pv_table") ? ([["panel tables", hex(OI.orange)]] as Swatch[]) : []),
    ...(has("power_house") ? ([["power house", hex(OI.ink)]] as Swatch[]) : []),
    ...(has("access_track") ? ([["access track", hex(OI.sand)]] as Swatch[]) : []),
    ...(lines.includes("LV") ? ([["LV line to the centre of the load", hex(VOLTAGE.LV), "line"]] as Swatch[]) : []),
    ...(lines.includes("MV") ? ([["MV line to the centre of the load", hex(VOLTAGE.MV), "line"]] as Swatch[]) : []),
  ];
}

/** A plot's panel tables as the job laid them out: how many, and the largest one's panels and
 * kWp (a table narrows only where the land is narrow). Null where the result names none. */
export function tablesOf(c: PvCandidate): { tables: number; panels: number; kwp: number } | null {
  const layout = (c as PvCandidate & { layout?: GeoJSON.FeatureCollection }).layout;
  const tables = (layout?.features ?? []).filter((f) => f.properties?.role === "pv_table");
  const sized = tables.filter((f) => Number(f.properties?.module_count) > 0 && Number(f.properties?.power_kwp) > 0);
  if (sized.length === 0) return null;
  const big = sized.reduce((a, b) => (Number(b.properties?.module_count) > Number(a.properties?.module_count) ? b : a));
  return { tables: tables.length, panels: Number(big.properties?.module_count), kwp: Number(big.properties?.power_kwp) };
}

/** Why a plot draws well over the system: the panels go in whole tables, so a system smaller than a
 * table draws a whole one. Its words in the plot's Panels cell, and the reason on hover; null
 * within table rounding or where the tables are not named. In the cell, not a line under the
 * table, so the tab keeps one screen with three long rows and the field check. */
export function wholeTables(c: PvCandidate | undefined): { cell: string; why: string } | null {
  if (!c || !(c.target_kwp > 0) || c.fitted_kwp <= 1.25 * c.target_kwp) return null;
  const t = tablesOf(c);
  if (!t) return null;
  return {
    cell: `${t.tables === 1 ? "one whole table" : `${fmt(t.tables, 0)} whole tables`} of ${fmt(t.panels, 0)}`,
    why:
      `Panels go in whole tables, none part-filled. ` +
      (t.tables === 1
        ? `This plot's one table holds ${fmt(t.panels, 0)} panels (${fmt(t.kwp, 1)} kWp), `
        : `This plot's ${fmt(t.tables, 0)} tables hold up to ${fmt(t.panels, 0)} panels (${fmt(t.kwp, 1)} kWp) each, `) +
      `so it draws ${fmt(c.fitted_kwp, 1)} kWp for a ${fmt(c.target_kwp, 1)} kWp system. ` +
      `The run sizes and costs its panels at ${fmt(c.target_kwp, 1)} kWp; the plot's fence and site works are priced for the tables drawn.`,
  };
}

// ---- each panel, at close zoom

/** The run's PV module as the layout used it (its `layout_provenance`): its short side along
 * the table's row, its long side up the slope, its rating and the gap between panels, and
 * whether the layout tags them placeholders (D). Null sides where the layout names none. */
export interface PvModule {
  width_m: number | null;
  length_m: number | null;
  kwp: number | null;
  gap_m: number;
  placeholder: boolean;
}

const obj = (x: unknown): Record<string, unknown> => (x && typeof x === "object" && !Array.isArray(x) ? (x as Record<string, unknown>) : {});
const pos = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) && x > 0 ? x : null);

export function moduleOf(c: PvCandidate): PvModule {
  const params = obj(obj((c as PvCandidate & { layout_provenance?: unknown }).layout_provenance).parameters);
  const p = (key: string) => obj(params[key]);
  const keys = ["module.width_m", "module.length_m", "module.power_kwp"];
  const gap = p("spacing.module_gap_m").value;
  return {
    width_m: pos(p("module.width_m").value),
    length_m: pos(p("module.length_m").value),
    kwp: pos(p("module.power_kwp").value),
    gap_m: typeof gap === "number" && Number.isFinite(gap) && gap >= 0 ? gap : 0,
    placeholder: keys.some((k) => p(k).tag === "D"),
  };
}

// metres per degree, on a table's few metres
const M_LAT = 110_574;
const M_LON = 111_320;
type XY = [number, number];

/** Where each panel starts and ends along one side of a table, as shares of that side: `n`
 * panels of `size` with `gap` between them, or `n` equal shares where the size is unknown. */
function shares(n: number, size: number | null, gap: number): [number, number][] {
  const total = size ? n * size + (n - 1) * gap : 0;
  return Array.from({ length: n }, (_, k) =>
    size ? [(k * (size + gap)) / total, (k * (size + gap) + size) / total] : [k / n, (k + 1) / n],
  );
}

/** A table's panels, cut from its stored outline: `columns` along its row and `portrait_rows`
 * up the slope, each the module's size with the run's gap between them. The tilt shortens the
 * table's depth and each panel's alike, so the shares hold on the ground. Nothing where the
 * table names no columns or rows, or is not a four-cornered box of its stored width. */
export function tablePanels(table: GeoJSON.Feature, m: PvModule): GeoJSON.Feature[] {
  const p = table.properties ?? {};
  const cols = Number(p.columns);
  const rows = Number(p.portrait_rows);
  if (!(Number.isInteger(cols) && Number.isInteger(rows) && cols > 0 && rows > 0 && cols * rows <= 2000)) return [];
  if (table.geometry?.type !== "Polygon") return [];
  const ring = table.geometry.coordinates[0] as XY[];
  if (!ring || ring.length !== 5) return [];
  const [o, b, c, d] = ring;
  const k = Math.cos((o[1] * Math.PI) / 180) * M_LON;
  const metres = (a: XY, z: XY) => Math.hypot((z[0] - a[0]) * k, (z[1] - a[1]) * M_LAT);
  // a box: its fourth corner where the other three put it
  if (metres(c, [b[0] + d[0] - o[0], b[1] + d[1] - o[1]]) > 0.05) return [];
  const ob = metres(o, b);
  const od = metres(o, d);
  // the row runs along the side nearer the stored width, or the longer side
  const width = pos(p.width_m);
  const alongB = width ? Math.abs(ob - width) <= Math.abs(od - width) : ob >= od;
  const [u, v] = alongB ? [b, d] : [d, b];
  const rowSide = alongB ? ob : od;
  if (width && Math.abs(rowSide - width) > 0.05 * width) return [];
  // along the row, the module's width where the panels fill the row as stored (within 2%)
  const fits = m.width_m !== null && Math.abs(cols * m.width_m + (cols - 1) * m.gap_m - rowSide) <= 0.02 * rowSide;
  const across = fits ? shares(cols, m.width_m, m.gap_m) : shares(cols, null, 0);
  // up the slope, the module's length: the tilt shortens the table and each panel alike
  const up = shares(rows, m.length_m, m.gap_m);
  const at = (s: number, t: number): XY => [o[0] + s * (u[0] - o[0]) + t * (v[0] - o[0]), o[1] + s * (u[1] - o[1]) + t * (v[1] - o[1])];
  const out: GeoJSON.Feature[] = [];
  up.forEach(([t0, t1], j) =>
    across.forEach(([s0, s1], i) =>
      out.push({
        type: "Feature",
        geometry: { type: "Polygon", coordinates: [[at(s0, t0), at(s1, t0), at(s1, t1), at(s0, t1), at(s0, t0)]] },
        properties: { role: "pv_panel", row: j + 1, column: i + 1 },
      }),
    ),
  );
  return out;
}

/** Every plot's panels, each naming its plot, its table (of the plot's tables) and the panel's
 * rating: the module's where the layout names it, else its table's power over its panels. */
export function pvPanels(drawn: PvDrawn[]): GeoJSON.Feature[] {
  return drawn.flatMap((d) => {
    const m = moduleOf(d.candidate);
    const tables = d.layout.filter((f) => role(f) === "pv_table");
    return tables.flatMap((t, i) => {
      const own = pos(t.properties?.power_kwp) && pos(t.properties?.module_count) ? Number(t.properties?.power_kwp) / Number(t.properties?.module_count) : null;
      return tablePanels(t, m).map((f) => ({
        ...f,
        properties: { ...f.properties, rank: d.rank, table: i + 1, tables: tables.length, kwp: m.kwp ?? own },
      }));
    });
  });
}

/** How wide a panel must be on screen before each is drawn: a few pixels. */
export const PANEL_PX = 4;

/** The zoom from which each panel is drawn: where its short side is `PANEL_PX` wide at the
 * plots' latitude (MapLibre's 512-pixel tiles). Null where no table can be cut. */
export function panelsZoom(drawn: PvDrawn[], panels: GeoJSON.Feature[] = pvPanels(drawn)): number | null {
  const first = panels[0];
  if (!first) return null;
  const ring = (first.geometry as GeoJSON.Polygon).coordinates[0] as XY[];
  const lat = ring[0][1];
  const k = Math.cos((lat * Math.PI) / 180) * M_LON;
  const side = (a: XY, z: XY) => Math.hypot((z[0] - a[0]) * k, (z[1] - a[1]) * M_LAT);
  const short = Math.min(side(ring[0], ring[1]), side(ring[0], ring[3]));
  if (!(short > 0)) return null;
  return Math.log2((40_075_016.686 * Math.cos((lat * Math.PI) / 180) * PANEL_PX) / (512 * short));
}

/** The panels' layer, over the tables and under the lines; drawn only from `panelsZoom`. */
export function pvPanelsLayer(panels: GeoJSON.Feature[], on: boolean): Layer[] {
  if (!panels.length) return [];
  return [
    new GeoJsonLayer({
      id: "pv-panels",
      data: fc(panels),
      visible: on,
      filled: true,
      stroked: true,
      getFillColor: (f: GeoJSON.Feature) => rgba(OI.orange, built(f) ? 255 : 150),
      getLineColor: [255, 255, 255, 230],
      getLineWidth: 1,
      lineWidthUnits: "pixels",
      pickable: true,
    }),
  ];
}

const ROLE_WORDS: Record<string, string> = {
  enclosure: "fence",
  pv_table: "panel table",
  power_house: "power house",
  access_track: "access track",
};

/** A feature's hover, by the deck layer that drew it. */
export function pvLayoutTip(drawn: PvDrawn[], layer: string, p: Record<string, unknown> | undefined): string | null {
  if (!layer.startsWith("pv-") || !p) return null;
  const d = drawn[Number(p.rank)];
  if (!d) return null;
  const c = d.candidate;
  const which = `${RANKS[d.rank]?.label ?? d.rank + 1} plot, ${(RANKS[d.rank]?.caption ?? "").toLowerCase()}`;
  if (layer === "pv-lines") return `${which}: ${lineText(c)}`;
  if (layer === "pv-panels") {
    const m = moduleOf(c);
    const size = m.width_m && m.length_m ? `${fmt(m.width_m * 1000, 0)} mm by ${fmt(m.length_m * 1000, 0)} mm` : null;
    const kwp = pos(p.kwp);
    const what = [size, kwp ? `${fmt(kwp * 1000, 0)} Wp` : null].filter(Boolean).join(", ");
    return (
      `${which}: a panel of table ${fmt(Number(p.table), 0)} of ${fmt(Number(p.tables), 0)}` +
      (what ? `, ${what}` : "") +
      (what && m.placeholder ? " (the run's module, a placeholder: D)" : "")
    );
  }
  if (layer === "pv-layout") {
    const r = String(p.role ?? "");
    if (r === "enclosure") return `${which}: fence of ${fmt(c.fence_length_m, 0)} m round ${fmt(c.fence_area_m2, 0)} m²`;
    if (r === "pv_table" && Number(p.module_count) > 0 && Number(p.power_kwp) > 0)
      return `${which}: panel table of ${fmt(Number(p.module_count), 0)} panels, ${fmt(Number(p.power_kwp), 1)} kWp`;
    return `${which}: ${ROLE_WORDS[r] ?? r.replace(/_/g, " ")}`;
  }
  return `${which}: ${fmt(c.fitted_kwp, 1)} kWp fitted for ${fmt(c.target_kwp, 1)}, USD ${fmt(c.cost.total_usd, 0)}`;
}

/** The map's view of the three plots, so the tab opens on them. */
export function pvBounds(drawn: PvDrawn[]): [number, number, number, number] | null {
  let b: [number, number, number, number] | null = null;
  const add = (x: number, y: number) => {
    b = b ? [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)] : [x, y, x, y];
  };
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") add(Number(c[0]), Number(c[1]));
    else if (Array.isArray(c)) c.forEach(walk);
  };
  for (const d of drawn) {
    for (const f of [d.outline, d.line]) if (f) walk((f.geometry as GeoJSON.Polygon).coordinates);
  }
  return b;
}
