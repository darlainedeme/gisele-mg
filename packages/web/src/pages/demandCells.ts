// Demand's heat map, on The day and the year. It draws the cells the demand step's
// download makes (`/api/runs/{id}/download/block3`, `gisele.api.downloads.cells`): each square of
// the fixed lattice holds the totals of block 3's customer buildings in it, never a building. The
// few-buildings rule is applied here as the server will apply it: a square with fewer than 3
// customer buildings shows no figures, and if the squares so blanked hold fewer than 3 together,
// the smallest squares shown are blanked too, so no figure for fewer than 3 buildings can be had by
// subtracting the shown squares from a total. Once the server marks the squares itself
// (`few_buildings`) its marks are read as they are, and where it serves the layer on 500 m squares
// its `map_note` is said on the map.

import type { DemandSurface } from "./demandBreakdown";

/** Fewer customer buildings than this in a square and it shows no figures. */
export const FEW = 3;

/** One square of the download, as `downloads.cells` writes it. */
export type DemandCell = {
  cell: [number, number];
  // west, south, east, north
  bounds: [number, number, number, number];
  // block 3's customer buildings in it
  rows?: number;
  kwh_day?: number;
  peak_kw?: number;
  households?: number;
  connection_probability?: number;
  customer_class?: Record<string, number>;
  // the server's own mark, once it applies the rule
  few_buildings?: boolean;
};

/** A square as the map draws it: its figures only when it is not few. */
export type DrawnCell = {
  cell: [number, number];
  bounds: [number, number, number, number];
  few: boolean;
  // why it shows no figures: fewer than 3 customer buildings in it, or held back with
  // those so theirs can't be had by subtraction (the guard)
  why: "few" | "held" | null;
  rows: number | null;
  kwh_day: number | null;
  peak_kw: number | null;
  households: number | null;
  // each class's kWh a day, where the run stored the surface
  by_class?: [string, number][] | null;
};

export type DemandCells = {
  // the square's side
  cellM: number;
  cells: DrawnCell[];
  few: number;
  // the server's word on the squares, where it serves them on 500 m squares
  mapNote: string | null;
  // the design year the squares are scaled to, or null where the run gives none (a kWh a day that
  // matches no year is one a reader cannot place)
  designYear: number | null;
  // the run's stored surface, every class in it, and its basis; else the demand
  // step's download
  source?: "surface" | "download";
  basis?: string | null;
};

type Rec = Record<string, unknown>;

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** The squares of a bundle's buildings in the demand step's download, or null where the download
 * holds none (a run made before the downloads, or a bundle not in it). The release view gives the
 * buildings as their squares; until the release the download keeps one row per building and gives
 * the same squares beside them, `buildings_cells`, each showing its figures. */
export function cellsOf(download: unknown, bundle: string): { cellM: number; cells: DemandCell[]; mapNote: string | null; marked: boolean } | null {
  const body = download as Rec | null;
  const one = (body?.bundles as Rec | undefined)?.[bundle] as Rec | undefined;
  const listed = one?.buildings as Rec | undefined;
  const b = listed && !Array.isArray(listed) && Array.isArray(listed.cells) ? listed : (one?.buildings_cells as Rec | undefined);
  if (!b || !Array.isArray(b.cells)) return null;
  const cells = (b.cells as DemandCell[]).filter((c) => Array.isArray(c.bounds) && c.bounds.length === 4);
  const version = num(body?.download_version) ?? 0;
  return {
    cellM: num(b.cell_m) ?? 100,
    cells,
    mapNote: typeof b.map_note === "string" && b.map_note ? b.map_note : null,
    // the server applies the rule from the download's version 3 (`downloads.VERSION`)
    marked: version >= 3 || cells.some((c) => c.few_buildings !== undefined),
  };
}

/** Which squares show no figures: the server's marks where it gives them, else each square
 * of fewer than `FEW` customer buildings, then the smallest shown squares until the blanked
 * ones hold at least `FEW` together (the subtraction guard). */
export function blankFew(cells: readonly DemandCell[], marked: boolean): ("few" | "held" | null)[] {
  if (marked) return cells.map((c) => (c.few_buildings ? "few" : null));
  const rows = (c: DemandCell) => num(c.rows) ?? 0;
  const why: ("few" | "held" | null)[] = cells.map((c) => (rows(c) < FEW ? "few" : null));
  let held = cells.reduce((a, c, k) => a + (why[k] ? rows(c) : 0), 0);
  if (why.some(Boolean) && held < FEW) {
    const shown = cells
      .map((_, k) => k)
      .filter((k) => !why[k])
      .sort((a, b) => rows(cells[a]) - rows(cells[b]) || a - b);
    for (const k of shown) {
      if (held >= FEW) break;
      why[k] = "held";
      held += rows(cells[k]);
    }
  }
  return why;
}

/** The design year the squares are scaled to and its use, kWh a day: households at the P50
 * draw and the public buildings, as Baseline gives the design year. */
export type DesignDay = { year: number; kwhDay: number };

/** The squares the map draws, the few ones with no figures. Each square's kWh a day is its
 * customers' expected use at the household decision (block 3's per building), which matches no
 * year of the run; given the design year, every square is scaled by one factor so that all of
 * them, the few ones included, add up to that year's use a day, the shares between squares staying
 * the run's own. */
export function demandCells(download: unknown, bundle: string, design: DesignDay | null = null): DemandCells | null {
  const got = cellsOf(download, bundle);
  if (!got || got.cells.length === 0) return null;
  const raw = got.cells.reduce((a, c) => a + (num(c.kwh_day) ?? 0), 0);
  const factor = design && raw > 0 && design.kwhDay > 0 ? design.kwhDay / raw : null;
  const why = blankFew(got.cells, got.marked);
  const cells = got.cells.map((c, k): DrawnCell => {
    const blank = why[k] !== null;
    return {
      cell: c.cell,
      bounds: c.bounds,
      few: blank,
      why: why[k],
      rows: blank ? null : num(c.rows),
      kwh_day: blank ? null : factor !== null && num(c.kwh_day) !== null ? (num(c.kwh_day) as number) * factor : num(c.kwh_day),
      peak_kw: blank ? null : num(c.peak_kw),
      households: blank ? null : num(c.households),
    };
  });
  return { cellM: got.cellM, cells, few: why.filter(Boolean).length, mapNote: got.mapNote, designYear: factor !== null && design ? design.year : null };
}

/** Whether most squares show no figures: more than half of them few. */
export const mostlyFew = (d: DemandCells): boolean => d.few * 2 > d.cells.length;

/** The largest kWh a day of a square shown, the ramp's top. */
export const topKwh = (d: DemandCells): number => Math.max(0, ...d.cells.map((c) => c.kwh_day ?? 0));

/** The ramp's place of a square's kWh a day, 0 to 1, on a square-root scale so the many
 * quiet squares are told apart and the few busy ones still stand out. */
export function heatShare(kwh: number, top: number): number {
  if (!(top > 0) || !(kwh > 0)) return 0;
  return Math.min(1, Math.sqrt(kwh / top));
}

/** The hatch of a few square: four diagonal strokes across its bounds, as paths. */
export function hatch(b: readonly number[]): [number, number][][] {
  const [w, s, e, n] = b;
  const at = (u: number, v: number): [number, number] => [w + u * (e - w), s + v * (n - s)];
  return [0.4, 0.8, 1.2, 1.6].map((c) => (c <= 1 ? [at(c, 0), at(0, c)] : [at(1, c - 1), at(c - 1, 1)]));
}

// each class's name on the hover, as Demand's charts name it
const CLASS_WORDS: [string, string][] = [
  ["households", "households"],
  ["electric cooking", "electric cooking"],
  ["public", "public buildings"],
  ["businesses", "businesses"],
  ["household entrepreneurs", "household entrepreneurs"],
];

/** The squares from the run's stored surface (`GET /demand/surface`): each square's
 * kWh a day in the year, every class in it (productive use by its two parts). The few-buildings
 * rule as on the download's squares: the server's marks once it applies the rule (the release,
 * `rule`), else each square of fewer than `FEW` customers and the subtraction guard, here. Null
 * where the surface is not stored or empty. */
export function surfaceCells(surface: DemandSurface | { status: string } | null): DemandCells | null {
  if (!surface || surface.status !== "available") return null;
  const s = surface as Extract<DemandSurface, { status: "available" }>;
  if (!s.features?.length) return null;
  const bounds = (f: (typeof s.features)[number]): [number, number, number, number] => {
    const ring = f.geometry.coordinates[0];
    const xs = ring.map((c) => c[0]);
    const ys = ring.map((c) => c[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  };
  const marked = s.rule !== null && s.rule !== undefined;
  const why = blankFew(
    s.features.map((f) => ({ cell: f.properties.cell, bounds: bounds(f), rows: f.properties.customers, few_buildings: f.properties.few_buildings })),
    marked,
  );
  const cells = s.features.map((f, k): DrawnCell => {
    const p = f.properties;
    const blank = why[k] !== null || num(p.total_kwh) === null;
    const parts: Record<string, number> = { ...(p.by_class_kwh ?? {}), ...(p.productive_use_parts_kwh ?? {}) };
    return {
      cell: p.cell,
      bounds: bounds(f),
      few: blank,
      why: why[k] ?? (blank ? "few" : null),
      rows: blank ? null : num(p.customers),
      kwh_day: blank ? null : (num(p.total_kwh) as number) / 365,
      peak_kw: null,
      households: null,
      by_class: blank
        ? null
        : CLASS_WORDS.flatMap(([k, words]) => (num(parts[k]) && (parts[k] as number) > 0 ? [[words, (parts[k] as number) / 365] as [string, number]] : [])),
    };
  });
  return {
    cellM: s.cell_m,
    cells,
    few: cells.filter((c) => c.few).length,
    mapNote: null,
    designYear: s.year,
    source: "surface",
    basis: s.basis,
  };
}
