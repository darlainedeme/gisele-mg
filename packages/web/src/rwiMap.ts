// The national map of the relative wealth index: what the route `/api/ranks/{iso3}/rwi-map` sends,
// and the drawing's arithmetic, kept apart from the canvas so the tests can read it.

export interface RwiMapResponse {
  status: "computed" | "unavailable";
  iso3: string;
  reference_version?: string;
  count?: number;
  left_out?: number;
  // poorest first, so a drawing in order puts the few wealthiest on top
  lon?: number[];
  lat?: number[];
  rwi?: number[];
  range?: { min: number; max: number } | null;
  source?: string;
  note?: string;
  // the index's credit as the server holds it, with its two links
  credit: string;
  credit_links: { data: string; licence: string };
}

// the run's 2.4 km wealth layer keys its ramp the same way (run_tiles.py): the index's usual
// range, -1.5 (poorer) to 1.5 (wealthier), on viridis, so the two maps read alike
export const RWI_SPAN: [number, number] = [-1.5, 1.5];
const VIRIDIS = ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"];

function rgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** The ramp's five colours at their index, for a key. */
export const RWI_STOPS = VIRIDIS.map((colour, i) => ({ value: RWI_SPAN[0] + ((RWI_SPAN[1] - RWI_SPAN[0]) * i) / (VIRIDIS.length - 1), colour }));

/** The ramp's colour for an index as a hex, for the map's cells. */
export function rwiHex(v: number): string {
  const c = rwiColour(v).match(/\d+/g)!.map(Number);
  return `#${c.map((x) => x.toString(16).padStart(2, "0")).join("")}`;
}

/** The ramp's colour for an index, clamped to the span. */
export function rwiColour(v: number): string {
  const [lo, hi] = RWI_SPAN;
  const t = Math.min(1, Math.max(0, (v - lo) / (hi - lo))) * (VIRIDIS.length - 1);
  const i = Math.min(VIRIDIS.length - 2, Math.floor(t));
  const f = t - i;
  const a = rgb(VIRIDIS[i]);
  const b = rgb(VIRIDIS[i + 1]);
  const c = a.map((x, k) => Math.round(x + (b[k] - x) * f));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

/** The ramp as a CSS gradient, for the key. */
export const RWI_GRADIENT = `linear-gradient(to right, ${VIRIDIS.join(", ")})`;

export interface Frame {
  width: number;
  height: number;
  x: (lon: number) => number;
  y: (lat: number) => number;
}

/** An equirectangular frame round the points, a degree of longitude shortened by the cosine
 * of the middle latitude, fitted inside `maxW` by `maxH` with `pad` pixels on each side. */
export function frameOf(lon: number[], lat: number[], maxW: number, maxH: number, pad = 6): Frame | null {
  if (!lon.length) return null;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let i = 0; i < lon.length; i++) {
    x0 = Math.min(x0, lon[i]); x1 = Math.max(x1, lon[i]);
    y0 = Math.min(y0, lat[i]); y1 = Math.max(y1, lat[i]);
  }
  const k = Math.cos((((y0 + y1) / 2) * Math.PI) / 180);
  const spanX = Math.max((x1 - x0) * k, 1e-6);
  const spanY = Math.max(y1 - y0, 1e-6);
  const scale = Math.min((maxW - 2 * pad) / spanX, (maxH - 2 * pad) / spanY);
  const width = Math.round(spanX * scale + 2 * pad);
  const height = Math.round(spanY * scale + 2 * pad);
  return { width, height, x: (v) => pad + (v - x0) * k * scale, y: (v) => pad + (y1 - v) * scale };
}

/** The map's title: what it shows, by the country's name and the settlements counted. */
export function rwiMapTitle(count: number, country: string | null): string {
  return `Relative wealth across ${country ?? "the country"}: ${count.toLocaleString("en-GB")} atlas settlements, poorer in purple, wealthier in yellow`;
}
