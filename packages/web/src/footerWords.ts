import { SPELLINGS } from "./lexicon";

// a dataset's name in a tab's title, as the footer says it: the lexicon's reader name without
// its credit in brackets ("Built on the DRE Atlas" reads "Built on the Settlement atlas"), so
// the footer adds no raw name to a tab (the reader suite's count may only fall)
const FOOTER_NAMES = SPELLINGS.filter((s) => s.row.kind === "dataset" && s.text.toLowerCase() !== s.row.reader.toLowerCase()).map((s) => ({
  re: new RegExp(`(?<![\\p{L}\\p{N}_-])${s.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "gu"),
  to: s.row.reader.replace(/\s*\([^)]*\)$/, ""),
}));

export function footerWords(title: string): string {
  return FOOTER_NAMES.reduce((t, n) => t.replace(n.re, n.to), title);
}
