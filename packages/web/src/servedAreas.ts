// Served today read per lit area: lit buildings within the route's gap of one another form one lit
// area, and each area takes one reading from its buildings' served evidence, so two neighbours
// never read differently on the map. This module is the pure part (the route's shape, the colours
// and the words), so it tests without a browser. An API without the route, or a run with no stored
// buildings, gives nothing, and the map keeps its per-building reading.

import { fmt } from "./components/Num";
import { OI, type RGB } from "./pages/legends";
import type { Tag } from "./types";

export type Reading = "evidence" | "partly" | "none";

export interface ServedAreaProps {
  area: number;
  lit_buildings: number;
  dark_buildings_inside: number;
  with_evidence: number;
  share: number;
  reading: Reading | string;
  strongest: string | null;
}

export interface ServedAreasResponse {
  status: "computed" | "unavailable" | string;
  note?: string;
  areas?: GeoJSON.FeatureCollection;
  summary?: {
    areas: number;
    lit_buildings: number;
    with_evidence: number;
    readings: Partial<Record<Reading, number>>;
  };
  parameters?: { lit_area_gap_m?: { value?: number | null; unit?: string | null; tag?: Tag | null } };
  code_version?: string;
}

/** The three readings in the legend's order, each with its colour and its name. Green is served
 * evidence and orange lit without it, as the per-building map draws them; purple sits between. */
export const READINGS: [Reading, RGB, string][] = [
  ["evidence", OI.green, "every lit building has served evidence"],
  ["partly", OI.purple, "some lit buildings have it"],
  ["none", OI.orange, "no lit building has it"],
];

export function readingColor(reading: unknown): RGB {
  return READINGS.find(([r]) => r === reading)?.[1] ?? OI.grey;
}

// the evidence's kind as Community's map names it, without the reach (the area's buildings may
// each have their own)
const STRONGEST: Record<string, string> = {
  osm_line: "a mapped distribution line",
  gridfinder_line: "a predicted line (an estimate)",
  dre_minigrid: "a mini-grid record in the settlement atlas",
};

const n = (k: number, one: string, many: string) => `${fmt(k, 0)} ${k === 1 ? one : many}`;

/** The routes' areas, or null where the run or the API has none to draw. */
export function drawnAreas(r: ServedAreasResponse | null | undefined): GeoJSON.FeatureCollection | null {
  if (r?.status !== "computed" || !r.areas?.features?.length) return null;
  return r.areas;
}

/** One area in the map's hover: its number, its reading and its counts. */
export function areaTip(p: Partial<ServedAreaProps>): string {
  const lit = Number(p.lit_buildings ?? 0);
  const k = Number(p.with_evidence ?? 0);
  const dark = Number(p.dark_buildings_inside ?? 0);
  const words =
    p.reading === "evidence"
      ? `served evidence for all ${n(lit, "lit building", "lit buildings")}`
      : p.reading === "partly"
        ? `served evidence for ${fmt(k, 0)} of ${n(lit, "lit building", "lit buildings")} (${fmt(Number(p.share ?? 0) * 100, 0)}%)`
        : `no served evidence for its ${n(lit, "lit building", "lit buildings")}`;
  const via = p.strongest && STRONGEST[p.strongest] ? `, the strongest ${STRONGEST[p.strongest]}` : "";
  const inside = dark ? `. ${n(dark, "dark building", "dark buildings")} inside it` : "";
  return `Lit area ${String(p.area ?? "")}: ${words}${via}${inside}`;
}

/** The card's line: how many lit areas the lit buildings form and how they read, in two halves
 * around the gap that makes an area, which the card shows with its tag (a placeholder, D). */
export function areasLine(
  r: ServedAreasResponse | null | undefined,
): { lead: string; gap: { value: number; tag: Tag | null } | null; rest: string } | null {
  if (!drawnAreas(r) || !r?.summary) return null;
  const s = r.summary;
  const g = r.parameters?.lit_area_gap_m;
  const taken = READINGS.filter(([key]) => (s.readings[key] ?? 0) > 0);
  let rest: string;
  if (taken.length === 1) {
    // every area reads the same: said once, for all of them
    const one = s.areas === 1;
    rest =
      taken[0][0] === "evidence"
        ? `, ${one ? "" : "all of them "}with served evidence for every lit building`
        : taken[0][0] === "partly"
          ? `, ${one ? "" : "each "}with served evidence for some of its lit buildings`
          : one
            ? ", with no served evidence"
            : ", none with served evidence";
  } else {
    const parts = taken.map(([key]) => {
      const c = fmt(s.readings[key] ?? 0, 0);
      return key === "evidence" ? `${c} with served evidence throughout` : key === "partly" ? `${c} partly` : `${c} with none`;
    });
    rest = `: ${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  }
  return {
    lead: `The ${n(s.lit_buildings, "lit building", "lit buildings")} form ${n(s.areas, "lit area", "lit areas")}`,
    gap: typeof g?.value === "number" ? { value: g.value, tag: g.tag ?? null } : null,
    rest: `${rest}.`,
  };
}

/** The line as plain text, the gap in metres. */
export function areasText(r: ServedAreasResponse | null | undefined): string | null {
  const l = areasLine(r);
  if (!l) return null;
  return `${l.lead}${l.gap ? ` (buildings within ${fmt(l.gap.value, 0)} m of one another)` : ""}${l.rest}`;
}
