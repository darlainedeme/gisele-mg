// The site card's rows on the Site page, in order: each label with block 0's value and its digits.

import type { SiteCard, Value } from "../types";

export type CardRow = [label: string, value: Value<unknown>, digits?: number];

// how the outline was made, in a reader's words, never its code name ("dre_atlas"): the site
// card and the saved runs on Home both say it
export const ENTRY_MODE: Record<string, string> = {
  draw: "drawn on the map",
  upload: "uploaded",
  search: "found by its name",
  point_radius: "a circle around a point",
  point_cluster: "the buildings around a point",
  dre_atlas: "from the settlement atlas",
};

// the site card's row notes as the server writes them, in a reader's words: the datasets by what
// they are, no ids, no spec numbers
const NOTE_WORDS: [RegExp, string][] = [
  [/\b(?:GHSL SMOD code \d+, epoch |class \d+ on the settlement type map, )(\d{4})\b/g, "from the $1 settlement type map"],
  [/\bGHSL SMOD code \d+\b/g, "from the settlement type map"],
  [/;?\s*Overture division [0-9a-f-]{8,}/g, ""],
  [/\broad buffer default\b/g, "the default road buffer"],
  [/\bas block 2 takes them\b/g, "as the buildings step takes them"],
];

export function plainSiteNote(note: string): string {
  return NOTE_WORDS.reduce((t, [re, to]) => t.replace(re, to), note);
}

export function cardRows(s: SiteCard): CardRow[] {
  return [
    ["Country", s.country],
    ["Province", s.province],
    ["District", s.district],
    ["Settlement type", s.settlement_class],
    ["Stratum", s.stratum],
    ["Area", s.area_km2, 2],
    ...(s.buildings ? ([["Buildings, counted before the run", s.buildings, 0]] as CardRow[]) : []),
    ["Road buffer", s.buffer_m],
    ["As-of year", s.as_of_year, 0],
  ];
}
