// The narrative block: at the top of every sub-page, what it shows (filled
// from the run), why it matters and what the reader can change, from the sentence file
// (content/narrative.csv). No language model: each {slot} is a figure the run holds, and a clause
// whose figure is missing is left out. Pure, so the block and its tests share it.

import raw from "./content/narrative.csv?raw";
import { parseCsv } from "./lexiconParse";
import { PAGE_DEFS, slugOf, type MainPage } from "./pagedefs";

/** One row of the sentence file. */
export interface NarrativeRow {
  page: string;
  sub: string;
  // "What this shows", with its {slots}
  shows: string;
  // "Why it matters", fixed
  why: string;
  // "What you can change", fixed, empty where nothing can be changed
  change: string;
}

export function parseNarrative(text: string): NarrativeRow[] {
  const [head, ...rows] = parseCsv(text);
  const at = (name: string) => head.indexOf(name);
  return rows.map((r) => ({
    page: r[at("page")],
    sub: r[at("sub_page")],
    shows: r[at("what_this_shows_model")],
    why: r[at("why_it_matters")],
    change: r[at("what_you_can_change")] ?? "",
  }));
}

export const NARRATIVE: NarrativeRow[] = parseNarrative(raw);

// the file's page names where the app's differ the 3D model and the map explorer are the Results
// map
const PAGE_NAMES: Record<string, MainPage> = { Home: "home", "Resources and site": "resource", "3D model": "model3d", "Map explorer": "model3d" };

// the file's tab names where the app's differ, by page: Wind, Water and Biomass are one tab, which
// reads the three in turn
const TAB_NAMES: Partial<Record<MainPage, Record<string, string>>> = {
  site: { "Built on the settlement atlas": "built-on-the-dre-atlas" },
  // the newer names: Rules of the game is Policy and regulation
  context: { "Rules of the game": "policy-and-regulation" },
  // How each was classified is Buildings by type's last part, so its row follows that tab's
  community: {
    "Households and homesteads": "homesteads-and-households",
    "How each was classified": "buildings-by-type",
    "Edit the map": "edit-the-twin",
  },
  // Reliability and rules joined Service continuity
  supply: { "A week, hour by hour": "one-week-hour-by-hour", "Reliability and rules": "service-continuity" },
  model3d: { "The model": "3d-model", "Map explorer": "map" },
  business: { "Cash over 20 years": "cash-20-years" },
  fieldplan: { "What to check": "what-to-check-in-order" },
};

/** The app's page a row names, if it has one. */
export function pageOf(row: NarrativeRow): MainPage | null {
  return PAGE_NAMES[row.page] ?? PAGE_DEFS.find((p) => p.title === row.page)?.id ?? null;
}

/** The app's tab a row names, as its address, if the page has one. */
export function tabOf(row: NarrativeRow): string | null {
  const page = pageOf(row);
  if (!page) return null;
  const named = TAB_NAMES[page]?.[row.sub];
  if (named) return named;
  const slug = slugOf(row.sub);
  return PAGE_DEFS.find((p) => p.id === page)?.tabs.some((t) => t.slug === slug) ? slug : null;
}

/** The rows of a tab, in the file's order (one a tab). */
export function rowsFor(page: MainPage, tab: string): NarrativeRow[] {
  return NARRATIVE.filter((r) => pageOf(r) === page && tabOf(r) === tab);
}

/** A run's figures by slot, each as the page prints it ("4,604", "55.7%"); a missing one is
 * null or absent. */
export type Values = Record<string, string | null | undefined>;

const SLOT = /\{([a-z0-9_]+)\}/g;

/** A template's slots. */
export function slotsOf(template: string): string[] {
  return [...template.matchAll(SLOT)].map((m) => m[1]);
}

/** A template filled from a run's figures. A clause (a sentence's part between semicolons)
 * whose figure is missing is left out, and a clause with no figure stays only beside one that
 * kept its figures ("{n_on} of the switches are on; the others keep the default design" goes
 * whole without n_on). A sentence with nothing left goes, and what stays reads as a sentence:
 * its first letter up, its full stop kept. */
// a count of one reads in the singular: "1 school", never "1 schools"
const SINGULAR: Record<string, string> = {
  schools: "school",
  "health facilities": "health facility",
  "other public buildings": "other public building",
  "public buildings": "public building",
  "other buildings": "other building",
  "feeders leave": "feeder leaves",
  squares: "square",
  buildings: "building",
  households: "household",
  facilities: "facility",
  businesses: "business",
  activities: "activity",
  "river reaches": "river reach",
};
const ONE = new RegExp(`(?<![\\d.,])\\b1 (${Object.keys(SINGULAR).join("|")})\\b`, "g");

/** A filled sentence with each count of one in the singular. */
export function singular(text: string): string {
  return text.replace(ONE, (_, noun: string) => `1 ${SINGULAR[noun]}`);
}

export function fill(template: string, values: Values): string {
  const has = (slot: string) => typeof values[slot] === "string";
  // a full stop between two digits (3.4%, 66,640.9) is a figure's, not a sentence's end, and so is
  // a page's before its number ("p. 30", "pp. 14 and 15", the citations' locators)
  const sentences = template.match(/(?:[^.!?]|(?<=\d)\.(?=\d)|(?<=\bpp?)\.(?=\s\d))+(?:[.!?]+|$)/g) ?? [];
  // a sentence with no figure (a caveat after a figure) stays only where a figure stayed, or
  // where the template has none at all
  const anySlot = sentences.some((x) => slotsOf(x).length > 0);
  const out: string[] = [];
  const free: number[] = [];
  for (const s of sentences) {
    const body = s.trim();
    if (!body) continue;
    const end = /[.!?]+$/.exec(body)?.[0] ?? "";
    const clauses = body.slice(0, body.length - end.length).split(/;\s+/);
    const slotted = clauses.filter((c) => slotsOf(c).length > 0);
    const keptSlotted = slotted.filter((c) => slotsOf(c).every(has));
    if (slotted.length && !keptSlotted.length) continue;
    const kept = clauses.filter((c) => slotsOf(c).every(has));
    if (!kept.length) continue;
    let text = singular(kept.join("; ").replace(SLOT, (_, slot: string) => values[slot] as string));
    text = text.charAt(0).toUpperCase() + text.slice(1);
    if (!slotted.length) free.push(out.length);
    out.push(`${text}${end || (kept.length < clauses.length ? "." : "")}`);
  }
  if (anySlot && free.length === out.length) return "";
  return out.join(" ");
}

/** A row's words, a slot counted as one (under 80). */
export function wordsOf(row: NarrativeRow): number {
  const count = (t: string) => t.replace(SLOT, "x").split(/\s+/).filter(Boolean).length;
  return count(row.shows) + count(row.why) + count(row.change);
}
