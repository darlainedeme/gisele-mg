// The Results map's Walk the line: each feeder followed pole by pole from the power house along its
// longest branch, with the ground height under each pole and the slope of each span. Every figure
// is read from what the run serves: the poles' places and the feeders' lines are the stored layers,
// and the ground height is the 30 m terrain image the 3D view draws (Copernicus GLO-30, a surface
// model). No height or slope becomes a check, a pass or a warning: the page shows the profile and
// nothing more.

export type LonLat = [number, number];

/** One pole as the 3D model serves it: its place and its kind. */
export type Pole = { lon: number; lat: number; kind: string };

/** A feeder's line segments, as block 7's backbone stores them, by feeder number. */
export type FeederLines = Map<number, LonLat[][]>;

export type HeightGrid = { width: number; height: number; bounds: [number, number, number, number]; z: Float32Array };

/** One pole on a feeder's walk, with the distance along the line from the feeder's start. */
export type WalkPole = { n: number; lon: number; lat: number; kind: string; along_m: number; ground_m: number | null };

/** One span between two poles in walking order: its length, its rise and its slope. */
export type Span = { from: number; to: number; length_m: number; rise_m: number | null; slope_pct: number | null };

export type Walk = { feeder: number; poles: WalkPole[]; spans: Span[]; length_m: number; branches: number; path: LonLat[] };

const R = 6371008.8;
const rad = (d: number) => (d * Math.PI) / 180;

/** The distance in metres between two places (haversine). */
export function metres(a: LonLat, b: LonLat): number {
  const dLat = rad(b[1] - a[1]);
  const dLon = rad(b[0] - a[0]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** The feeders' lines from the backbone layer, by its `feeder` property. */
export function feederLines(fc: GeoJSON.FeatureCollection | undefined): FeederLines {
  const out: FeederLines = new Map();
  for (const f of fc?.features ?? []) {
    const n = Number((f.properties ?? {}).feeder);
    if (!Number.isFinite(n)) continue;
    const g = f.geometry;
    const parts = g?.type === "LineString" ? [g.coordinates] : g?.type === "MultiLineString" ? g.coordinates : [];
    for (const p of parts) {
      const line = (p as number[][]).map((c) => [c[0], c[1]] as LonLat);
      if (line.length >= 2) out.set(n, [...(out.get(n) ?? []), line]);
    }
  }
  return out;
}

/** The nearest point on a segment to a place, in a local flat frame, and its distance. */
function nearestOnSegment(p: LonLat, a: LonLat, b: LonLat): { t: number; d: number } {
  const k = Math.cos(rad(p[1]));
  const ax = a[0] * k, ay = a[1], bx = b[0] * k, by = b[1], px = p[0] * k, py = p[1];
  const dx = bx - ax, dy = by - ay;
  const len2 = dx * dx + dy * dy;
  const t = len2 > 0 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
  const qx = ax + t * dx, qy = ay + t * dy;
  return { t, d: Math.hypot(px - qx, py - qy) * rad(1) * R };
}

const key = (c: LonLat) => `${c[0].toFixed(7)},${c[1].toFixed(7)}`;

type Graph = { nodes: Map<string, LonLat>; edges: Map<string, { to: string; m: number }[]> };

function graphOf(lines: LonLat[][]): Graph {
  const nodes = new Map<string, LonLat>();
  const edges = new Map<string, { to: string; m: number }[]>();
  const link = (a: LonLat, b: LonLat) => {
    const ka = key(a), kb = key(b);
    if (ka === kb) return;
    nodes.set(ka, a);
    nodes.set(kb, b);
    const m = metres(a, b);
    edges.set(ka, [...(edges.get(ka) ?? []), { to: kb, m }]);
    edges.set(kb, [...(edges.get(kb) ?? []), { to: ka, m }]);
  };
  for (const line of lines) for (let i = 1; i < line.length; i++) link(line[i - 1], line[i]);
  return { nodes, edges };
}

/** Distances along the network from one node to every other, and each node's previous one. */
function along(g: Graph, start: string): { dist: Map<string, number>; prev: Map<string, string> } {
  const dist = new Map<string, number>([[start, 0]]);
  const prev = new Map<string, string>();
  const todo = new Set<string>([start]);
  while (todo.size) {
    let u = "";
    let best = Infinity;
    for (const k of todo) if ((dist.get(k) ?? Infinity) < best) { best = dist.get(k) as number; u = k; }
    todo.delete(u);
    for (const e of g.edges.get(u) ?? []) {
      const d = best + e.m;
      if (d < (dist.get(e.to) ?? Infinity)) {
        dist.set(e.to, d);
        prev.set(e.to, u);
        todo.add(e.to);
      }
    }
  }
  return { dist, prev };
}

/** The ground height at a place, read from the terrain image's grid (nearest cell); null outside
 * it. */
export function groundAt(grid: HeightGrid | null, p: LonLat): number | null {
  if (!grid) return null;
  const [w, s, e, n] = grid.bounds;
  if (p[0] < w || p[0] > e || p[1] < s || p[1] > n) return null;
  const col = Math.min(grid.width - 1, Math.floor(((p[0] - w) / (e - w)) * grid.width));
  const row = Math.min(grid.height - 1, Math.floor(((n - p[1]) / (n - s)) * grid.height));
  const z = grid.z[row * grid.width + col];
  return Number.isFinite(z) ? z : null;
}

/** A Terrarium pixel's height in metres (R*256 + G + B/256 - 32768), the server's encoding. */
export const terrarium = (r: number, g: number, b: number): number => r * 256 + g + b / 256 - 32768;

/** Each feeder walked from its start, the end nearest the power house, along its longest branch:
 * the poles on that branch in order (a pole counts on the feeder whose line passes within
 * `snap_m` of it: the poles are drawn on the lines, so a pole on a branch near a junction stays off the walk), the ground under each, and each span's length, rise and slope. The other
 * branches are counted, not walked. */
export function walks(lines: FeederLines, poles: readonly Pole[], source: LonLat | null, grid: HeightGrid | null, snap_m = 3, same_m = 0.5): Walk[] {
  const out: Walk[] = [];
  for (const [feeder, segs] of [...lines.entries()].sort((a, b) => a[0] - b[0])) {
    const g = graphOf(segs);
    if (!g.nodes.size) continue;
    // the feeder starts at its node nearest the power house (else its first node)
    const nodeKeys = [...g.nodes.keys()];
    const start = source ? nodeKeys.reduce((a, b) => (metres(g.nodes.get(a)!, source) <= metres(g.nodes.get(b)!, source) ? a : b)) : nodeKeys[0];
    const { dist, prev } = along(g, start);
    // the longest branch: from the start to the node farthest along the line
    let far = start;
    for (const [k, d] of dist) if (d > (dist.get(far) ?? 0)) far = k;
    const path: string[] = [];
    for (let k: string | undefined = far; k !== undefined; k = prev.get(k)) path.push(k);
    path.reverse();
    // the poles that stand on that branch, at their distance along it
    const placed: WalkPole[] = [];
    for (const p of poles) {
      let best: { along: number; d: number } | null = null;
      for (let i = 1; i < path.length; i++) {
        const a = g.nodes.get(path[i - 1])!, b = g.nodes.get(path[i])!;
        const { t, d } = nearestOnSegment([p.lon, p.lat], a, b);
        if (d <= snap_m && (!best || d < best.d)) best = { along: (dist.get(path[i - 1]) ?? 0) + t * metres(a, b), d };
      }
      if (best) placed.push({ n: 0, lon: p.lon, lat: p.lat, kind: p.kind, along_m: best.along, ground_m: groundAt(grid, [p.lon, p.lat]) });
    }
    placed.sort((a, b) => a.along_m - b.along_m);
    // one pole per place: where the feeders share their first span out of the power house, the pole
    // layer holds one pole per feeder at the same spot, so a pole within `same_m` of the one kept
    // before it is the same pole
    const kept: WalkPole[] = [];
    for (const p of placed) {
      const last = kept[kept.length - 1];
      if (last && metres([last.lon, last.lat], [p.lon, p.lat]) <= same_m) continue;
      kept.push(p);
    }
    placed.length = 0;
    placed.push(...kept);
    placed.forEach((p, i) => (p.n = i + 1));
    const spans: Span[] = [];
    for (let i = 1; i < placed.length; i++) {
      const a = placed[i - 1], b = placed[i];
      const length_m = b.along_m - a.along_m;
      const rise = a.ground_m !== null && b.ground_m !== null ? b.ground_m - a.ground_m : null;
      spans.push({ from: a.n, to: b.n, length_m, rise_m: rise, slope_pct: rise !== null && length_m > 0 ? (rise / length_m) * 100 : null });
    }
    // a branch leaves the walked line wherever a node on it has a third edge
    const onPath = new Set(path);
    let branches = 0;
    for (const k of path) branches += (g.edges.get(k) ?? []).filter((e) => !onPath.has(e.to)).length;
    out.push({ feeder, poles: placed, spans, length_m: dist.get(far) ?? 0, branches, path: path.map((k) => g.nodes.get(k)!) });
  }
  return out.filter((w) => w.poles.length >= 2);
}

/** A walk's summary line, in words: its length, its poles, the ground's range and the steepest
 * span, figures only, never a judgement. */
export function walkWords(w: Walk): string {
  const heights = w.poles.map((p) => p.ground_m).filter((z): z is number => z !== null);
  const steep = w.spans.filter((s) => s.slope_pct !== null).sort((a, b) => Math.abs(b.slope_pct as number) - Math.abs(a.slope_pct as number))[0];
  const km = (w.length_m / 1000).toFixed(w.length_m < 10000 ? 2 : 1);
  const range = heights.length ? `; the ground under them runs from ${Math.round(Math.min(...heights))} m to ${Math.round(Math.max(...heights))} m` : "";
  const span = steep ? `; the steepest span, poles ${steep.from} to ${steep.to}, is ${Math.abs(steep.slope_pct as number).toFixed(1)}% over ${Math.round(steep.length_m)} m` : "";
  const branches = w.branches ? `, and ${w.branches} ${w.branches === 1 ? "branch leaves" : "branches leave"} it` : "";
  return `Its longest branch runs ${km} km with ${w.poles.length} poles${range}${span}${branches}.`;
}

/** The terrain image's pixels as heights, read once: the same image the 3D view draws. */
export async function heightGrid(url: string, headers: Record<string, string>, bounds: [number, number, number, number]): Promise<HeightGrid> {
  const res = await fetch(url, { headers });
  if (!res.ok) throw new Error(`the terrain image did not load (${res.status})`);
  const bmp = await createImageBitmap(await res.blob());
  const c = document.createElement("canvas");
  c.width = bmp.width;
  c.height = bmp.height;
  const g = c.getContext("2d", { willReadFrequently: true });
  if (!g) throw new Error("the browser could not read the terrain image");
  g.drawImage(bmp, 0, 0);
  const px = g.getImageData(0, 0, bmp.width, bmp.height).data;
  const z = new Float32Array(bmp.width * bmp.height);
  for (let i = 0; i < z.length; i++) z[i] = terrarium(px[4 * i], px[4 * i + 1], px[4 * i + 2]);
  return { width: bmp.width, height: bmp.height, bounds, z };
}
