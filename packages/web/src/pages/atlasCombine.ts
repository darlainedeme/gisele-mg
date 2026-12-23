// Site, Pick the site: several nearby settlement atlas entries combined into one study.

import type { StudyArea } from "../api";
import { fmt, fmtGrouped } from "../components/Num";

// `dre.MAX_PICKS` on the server: the most entries one study area takes
export const MAX_PICKS = 20;

export interface AtlasPick {
  id: string;
  name: string;
}

/** The picks with this entry added, or taken out when it is already picked; never more than
 * the server takes. */
export function togglePick(picks: readonly AtlasPick[], pick: AtlasPick): AtlasPick[] {
  if (picks.some((p) => p.id === pick.id)) return picks.filter((p) => p.id !== pick.id);
  if (picks.length >= MAX_PICKS) return [...picks];
  return [...picks, pick];
}

/** An atlas entry from the map's features or a search hit: its id and its name. */
export function pickOf(id: unknown, name: unknown): AtlasPick | null {
  if (typeof id !== "string" || !id) return null;
  return { id, name: (typeof name === "string" && name.trim()) || `Settlement ${id}` };
}

/** The server's reason for refusing a study area, in its own words: a gap Block 7 cannot join,
 * an area over the limit, a settlement too far from the first, or block 0's refusal. */
export function refusalWords(e: unknown): string {
  // an ApiError carries the server's detail; read it by shape, so this module loads without the
  // API client
  if (e && typeof e === "object" && "detail" in e) {
    const d = (e as { detail: unknown }).detail;
    if (typeof d === "string" && d.trim()) return d.trim();
    if (d && typeof d === "object" && typeof (d as { refused?: unknown }).refused === "string") {
      return String((d as { refused: string }).refused);
    }
  }
  return e instanceof Error ? e.message : String(e);
}

/** One line on what the combined study area holds, from the server's answer. */
export function areaLine(a: StudyArea): string {
  const n = a.settlements.length;
  const parts = [
    `${n} ${n === 1 ? "settlement" : "settlements"}`,
    a.buildings === null ? null : `${fmtGrouped(a.buildings)} buildings`,
    `${fmt(a.area_km2, 2)} km²`,
  ].filter(Boolean);
  const gap = a.largest_gap_m > 0 ? `; the largest gap between its parts is ${fmtGrouped(a.largest_gap_m)} m` : "";
  return `${parts.join(", ")}${gap}.`;
}

/** Each pick's distance from the first, as the server measured it (straight line, from the
 * first pick's atlas point). */
export function distanceWords(a: StudyArea, id: string): string | null {
  const s = a.settlements.find((x) => x.dre_id === id);
  if (!s || id === a.anchor_id) return null;
  return `${fmt(s.distance_km, 1)} km from ${a.settlements[0]?.name ?? "the first"}`;
}
