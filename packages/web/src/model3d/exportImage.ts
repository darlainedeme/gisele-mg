// The Results map's Export: the view on screen as a fixed-size image to hand out, with the legend,
// the energy donut, the panel, the run id, the view, the date and every source's attribution. The
// homes show only as the demand step's 100 m squares, never a building coloured by customer.
// Nothing is computed here: every figure is the run's, as the 3D model tab shows it.

import { fmt, fmtGrouped } from "../components/Num";
import { hex } from "../pages/legends";
import { BUILDING, GROUND, LV, MV } from "./scene";

export const EXPORT_W = 1600;
export const EXPORT_H = 1000;
// the scene's share of the image; the panel takes the rest
const SCENE_W = 1100;
const PAD = 24;

/** One home square as the demand step's download serves it: its bounds and, unless it holds fewer
 * than 3 customer buildings, its households. */
export type HomeCell = { bounds: [number, number, number, number]; households: number | null; few: boolean };

/** The homes, three shades by how many each square holds against the fullest; a few square is
 * grey with no figure. */
export function homeCellColour(c: HomeCell, all: readonly HomeCell[]): [number, number, number, number] {
  if (c.few || c.households === null) return [200, 200, 196, 170];
  const top = Math.max(1, ...all.map((x) => (x.few ? 0 : (x.households ?? 0))));
  const t = c.households / top;
  // a sand ramp, so the blue LV feeders and the black MV line read on top of it
  return t > 2 / 3 ? HOME_DARK : t > 1 / 3 ? [205, 168, 104, 210] : [234, 214, 170, 200];
}

const HOME_DARK: [number, number, number, number] = [158, 116, 52, 220];

export type LegendRow = { label: string; colour: string; kind: "square" | "line" | "dot" };

/** The image's legend: what each colour on it is. */
export function exportLegend(cells: readonly HomeCell[]): LegendRow[] {
  const homes = cells.reduce((n, c) => n + (c.few ? 0 : (c.households ?? 0)), 0);
  return [
    { label: `homes, counted in 100 m squares${homes ? ` (${fmtGrouped(homes)} in squares with 3 or more)` : ""}; darker holds more`, colour: hex([HOME_DARK[0], HOME_DARK[1], HOME_DARK[2]]), kind: "square" },
    { label: "a square with fewer than 3 homes shows no count", colour: hex([200, 200, 196]), kind: "square" },
    { label: `on the ground: ${GROUND.public.label}`, colour: hex(GROUND.public.fill), kind: "square" },
    { label: `on the ground: ${GROUND.productive.label}`, colour: hex(GROUND.productive.fill), kind: "square" },
    { label: "a building that is no home, at its height", colour: hex(BUILDING), kind: "square" },
    { label: "LV feeders", colour: hex(LV), kind: "line" },
    { label: "MV line and the power house", colour: hex(MV), kind: "line" },
  ];
}

export type ExportSpec = {
  site: string;
  runId: string;
  view: string; // the lens and case, in words
  date: string; // YYYY-MM-DD, the day the image is made
  tariff: number | null;
  grant: number | null;
  grantLabel: string;
  sentence: string;
  donut: { year: number | null; total: number; slices: { name: string; kwh: number }[] } | null;
  legend: LegendRow[];
  attribution: string;
};

// a slice's kind, the part of its key before the slash, in the reader's words
const KIND_WORDS: Record<string, string> = { households: "homes", productive: "businesses", public: "public facilities" };

/** The donut's slices grouped by kind of user (the run stores one slice per activity), the
 * largest first, so the image's key stays short. */
export function groupSlices(slices: readonly { name: string; kwh: number }[]): { name: string; kwh: number }[] {
  const by = new Map<string, number>();
  for (const s of slices) {
    const kind = s.name.split("/")[0];
    by.set(kind, (by.get(kind) ?? 0) + s.kwh);
  }
  return [...by.entries()]
    .map(([k, kwh]) => ({ name: KIND_WORDS[k] ?? k.replaceAll("_", " "), kwh }))
    .filter((x) => x.kwh > 0)
    .sort((a, b) => b.kwh - a.kwh);
}

/** The file's name: the site, the run and the view, plain characters only. */
export function exportFileName(site: string, runId: string, lens: string): string {
  const slug = site.normalize("NFKD").replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "-").toLowerCase() || "site";
  return `${slug}-${runId}-${lens}-3d.png`;
}

/** The panel's header lines, before the verdict. */
export function headerLines(s: ExportSpec): string[] {
  return [`${s.view}`, `Run ${s.runId}`, `Made on ${s.date}`];
}

/** Words broken into lines no wider than `max`, by the given measure. */
export function wrapWords(text: string, max: number, measure: (t: string) => number): string[] {
  const out: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const next = line ? `${line} ${word}` : word;
    if (line && measure(next) > max) {
      out.push(line);
      line = word;
    } else line = next;
  }
  if (line) out.push(line);
  return out;
}

// the donut in the legend's own colours: homes, businesses and public facilities as on the
// ground, everything else in greys
const DONUT_COLOURS: Record<string, string> = {
  homes: hex([HOME_DARK[0], HOME_DARK[1], HOME_DARK[2]]),
  businesses: hex(GROUND.productive.fill),
  "public facilities": hex(GROUND.public.fill),
};
const GREYS = ["#7b736a", "#a8a29b", "#c9c4be"];
const donutColour = (name: string, i: number) => DONUT_COLOURS[name] ?? GREYS[i % GREYS.length];

/** The scene's part of the canvas worth keeping: left of the floating panel where it covers the
 * view's right side, else the whole canvas. Widths in the canvas's own pixels. */
export function sceneCrop(canvasW: number, canvasH: number, coveredFrom: number | null): [number, number, number, number] {
  const w = coveredFrom !== null && coveredFrom > canvasW * 0.4 && coveredFrom < canvasW ? coveredFrom : canvasW;
  return [0, 0, Math.round(w), canvasH];
}

/** The image: the scene on the left, fitted whole on white, and the panel on the right. */
export function composeExport(scene: HTMLCanvasElement | null, crop: [number, number, number, number], s: ExportSpec): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = EXPORT_W;
  c.height = EXPORT_H;
  const g = c.getContext("2d");
  if (!g) return c;
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, EXPORT_W, EXPORT_H);
  // the scene, contained in its box
  const box = { x: 0, y: 0, w: SCENE_W, h: EXPORT_H - 70 };
  if (scene && crop[2] > 0 && crop[3] > 0) {
    const k = Math.min(box.w / crop[2], box.h / crop[3]);
    const w = crop[2] * k;
    const h = crop[3] * k;
    g.drawImage(scene, crop[0], crop[1], crop[2], crop[3], box.x + (box.w - w) / 2, box.y + (box.h - h) / 2, w, h);
  }
  g.strokeStyle = "#d8d8d4";
  g.strokeRect(0.5, 0.5, SCENE_W - 1, box.h - 1);

  // the panel
  const x0 = SCENE_W + PAD;
  const width = EXPORT_W - x0 - PAD;
  let y = PAD + 6;
  const text = (t: string, size: number, weight = "400", colour = "#1c2430") => {
    g.font = `${weight} ${size}px "IBM Plex Sans", "Segoe UI", Arial, sans-serif`;
    g.fillStyle = colour;
    for (const line of wrapWords(t, width, (u) => g.measureText(u).width)) {
      y += size * 1.3;
      g.fillText(line, x0, y);
    }
  };
  text(s.site, 26, "650");
  for (const l of headerLines(s)) text(l, 14, "400", "#4a5260");
  y += 10;
  text("At the affordable tariff", 16, "650");
  text(`USD ${s.tariff === null ? "not stored" : fmt(s.tariff, 2)}/kWh`, 15);
  text(`${s.grantLabel}: ${s.grant === null ? "not stored" : `USD ${fmtGrouped(s.grant)}`}`, 15);
  if (s.sentence) text(s.sentence, 13, "400", "#4a5260");
  y += 12;
  // the donut
  if (s.donut && s.donut.total > 0) {
    text(`Design year ${s.donut.year ?? ""} energy, ${fmtGrouped(s.donut.total)} kWh`, 16, "650");
    y += 8;
    const r = 48;
    const cx = x0 + r + 4;
    const cy = y + r + 10;
    let a = -Math.PI / 2;
    s.donut.slices.forEach((sl, i) => {
      const da = (sl.kwh / s.donut!.total) * Math.PI * 2;
      g.beginPath();
      g.strokeStyle = donutColour(sl.name, i);
      g.lineWidth = 18;
      g.arc(cx, cy, r, a, a + da);
      g.stroke();
      a += da;
    });
    g.lineWidth = 1;
    let ly = cy - r + 4;
    s.donut.slices.forEach((sl, i) => {
      g.fillStyle = donutColour(sl.name, i);
      g.fillRect(cx + r + 24, ly - 9, 10, 10);
      g.fillStyle = "#1c2430";
      g.font = '400 13px "IBM Plex Sans", "Segoe UI", Arial, sans-serif';
      g.fillText(`${sl.name}: ${fmtGrouped(sl.kwh)} kWh, ${fmt((sl.kwh / s.donut!.total) * 100, 0)}%`, cx + r + 40, ly);
      ly += 18;
    });
    y = Math.max(cy + r + 12, ly);
  }
  y += 10;
  // the legend
  text("Legend", 16, "650");
  for (const row of s.legend) {
    const lines = wrapWords(row.label, width - 26, (u) => {
      g.font = '400 13px "IBM Plex Sans", "Segoe UI", Arial, sans-serif';
      return g.measureText(u).width;
    });
    y += 6;
    g.fillStyle = row.colour;
    if (row.kind === "line") g.fillRect(x0, y + 4, 16, 4);
    else {
      g.fillRect(x0, y - 2, 14, 14);
      g.strokeStyle = "#8a8a86";
      g.strokeRect(x0 + 0.5, y - 1.5, 13, 13);
    }
    g.fillStyle = "#1c2430";
    g.font = '400 13px "IBM Plex Sans", "Segoe UI", Arial, sans-serif';
    for (const l of lines) {
      y += 16;
      g.fillText(l, x0 + 24, y - 2);
    }
  }
  // the footer, under the scene: the sources and the rule on homes
  g.font = '400 12px "IBM Plex Sans", "Segoe UI", Arial, sans-serif';
  g.fillStyle = "#4a5260";
  let fy = EXPORT_H - 70 + 18;
  const foot = `${s.attribution}. Homes show only as counts in 100 m squares, never one by one.`;
  for (const l of wrapWords(foot, SCENE_W - 2 * PAD, (u) => g.measureText(u).width)) {
    g.fillText(l, PAD, fy);
    fy += 16;
  }
  return c;
}
