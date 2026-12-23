// Context's Flags as status cards: a flag's status, its evidence in plain words and what it means.
// Pure, so the page and its tests share it.

import { FLAG_MEANING } from "./content/flagWords";
import type { Flag } from "./types";

/** How a card reads its state: a reason to check, clear, or not known yet. */
export function flagStatus(state: string): { word: string; kind: "check" | "clear" | "unknown" } {
  if (state === "yes") return { word: "Yes", kind: "check" };
  if (state === "likely") return { word: "Likely", kind: "check" };
  if (state === "no") return { word: "No", kind: "clear" };
  return { word: "Not known yet", kind: "unknown" };
}

/** A flag's first line of evidence in plain words: no map ids, coordinates or spec references,
 * distances to one decimal, and a source by the lexicon's reader name or the words it uses
 * ("crowdsourced", "the open maps"), never a dataset's raw name. A share above 0 that rounds to
 * "0% of the site" on a flag that says yes reads "under 1% of the site". */
export function plainEvidence(evidence: string, state: string): string {
  let s = evidence
    .replace(/\s*\(osm:[^)]*\)/g, "")
    .replace(/\s+at -?\d+\.\d+, -?\d+\.\d+/g, "")
    .replace(/\s*\(spec [^)]*\)/g, "")
    .replace(/(\d+\.\d{2,}) km/g, (_, v: string) => `${Number(v).toFixed(1)} km`)
    .replace(/\(the headline distance\)/g, "(the distance shown at the top)")
    .replace(/\bOSM-mapped\b/g, "mapped (crowdsourced)")
    .replace(/\b(?:of|in|on) Overture or OSM\b/g, "on the open maps")
    // one bracket, not two ("(an estimate) (sensitivity)")
    .replace(/\bgridfinder predicted \(sensitivity\)/g, "predicted from night lights, an estimate used as a sensitivity")
    .replace(/\bgridfinder predicted MV line\b/g, "MV line predicted from night lights (an estimate)")
    .replace(/\bgridfinder predicted\b/g, "predicted from night lights (an estimate)")
    .replace(/\bDRE Atlas: the country's DRE Atlas release\b/g, "Settlement atlas (IFC and ESMAP): the country's release")
    .replace(/\bDRE Atlas\b/g, "Settlement atlas (IFC and ESMAP)")
    .replace(/\bin HREA (\d{4})\b/g, "in $1 (Estimated share of homes with light)");
  if (state === "yes") s = s.replace(/\b0% of the site\b/, "under 1% of the site");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** A card's hover: every line of its evidence in the same plain words as the card, with no map id,
 * coordinate or raw source name. */
export function plainHover(evidence: string[], state: string): string {
  return evidence.map((e) => plainEvidence(e, state)).join("\n");
}

/** What a flag in its state means for the site, where the content file says. */
export function flagMeaning(key: string, state: string): string | null {
  return FLAG_MEANING[key]?.[state] ?? null;
}

const RANK: Record<string, number> = { yes: 4, likely: 3, no: 2, undetermined: 1, not_yet_computed: 0 };

/** "Tuchila Forest Reserve (nature reserve): 0% of the site" read as its name, kind and share. */
const INSIDE = /^(.+?) \(([^)]+)\): (\d+(?:\.\d+)?)% of the site$/;

/** The flags as the cards show them: the protected-area screen and the share of the site inside a
 * protected area are one card, "Protected area". The card takes the stronger of the two states,
 * its first line says which area overlaps the site and how much of the site lies inside it, and
 * its hover keeps every line of both. Every other flag is kept as it is, in its order. */
export function cardFlags(flags: Flag[]): Flag[] {
  const screen = flags.find((f) => f.key === "protected_area");
  const inside = flags.find((f) => f.key === "inside_protected_area");
  if (!screen || !inside) return flags;
  const state = (RANK[inside.state] ?? 0) > (RANK[screen.state] ?? 0) ? inside.state : screen.state;
  const parts = (inside.evidence[0] ?? "").match(INSIDE);
  const share = parts ? Number(parts[3]) : null;
  const shareText = share === null ? null : share === 0 ? (state === "yes" ? "under 1%" : "none") : `${parts?.[3]}%`;
  const first =
    parts && shareText
      ? `${parts[1]} (${parts[2]}) overlaps the site: ${shareText} of the site lies inside it`
      : screen.evidence[0] ?? inside.evidence[0] ?? "";
  // the screen's own line for that area says the same as the first line, so it goes
  const said = parts ? `${parts[1]} overlaps the site` : null;
  const merged: Flag = {
    key: "protected_area",
    label: screen.label,
    state,
    tag: screen.tag ?? inside.tag,
    evidence: [first, ...screen.evidence.filter((e) => e !== said), ...inside.evidence].filter((e, i, all) => e && all.indexOf(e) === i),
  };
  return flags.filter((f) => f !== inside).map((f) => (f === screen ? merged : f));
}
