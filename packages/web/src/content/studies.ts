// What the studies behind a tab found. The citations are the lexicon's rows (kind citation), named
// by key, never typed here. Price and uptake is two tabs, Price and Uptake, so each fits one
// screen: its opener goes on the first, Price.

// the lexicon's rows come from the caller (the page passes LEXICON), so the browser tests can
// read this file without the app's raw CSV import
import type { LexiconRow } from "../lexiconParse";
import type { MainPage } from "../pagedefs";

export type Finding = {
  page: MainPage;
  tab: string;
  // plain sentences, no paper or author name
  text: string;
  // the lexicon's citation keys
  cites: string[];
  // who checked the words against the sources
};

export const FINDINGS: Finding[] = [
  {
    page: "demand",
    tab: "price",
    text: "In a rural Kenyan grid experiment, far fewer households signed up when the upfront price of connecting was higher. Here, by default, the price sets who connects and which service level each household can afford, not how much a connected household uses; the Uptake tab shows who connects at it.",
    cites: ["LMW20"],
  },
  {
    page: "demand",
    tab: "who-connects",
    text: "In a rural mini-grid study, about half of the households counted before launch were connected by the end of the first year at sites where operators waited for requests before extending power lines. At sites that installed lines and prepared household connections in advance, more than four in five were connected in under a year. The first-year and later figures here are estimates for the study area.",
    cites: ["CBL23"],
  },
];

/** A citation as the lexicon gives it: its name, then its title and where to find it. */
export type Citation = { key: string; name: string; title: string };

/** The lexicon's citation row for a key, or null where it has none. */
export function citation(key: string, rows: LexiconRow[]): Citation | null {
  const row = rows.find((r) => r.kind === "citation" && r.internal.includes(key));
  return row ? { key, name: row.reader, title: row.hover } : null;
}

/** What the studies behind a tab found, or null for a tab with none. */
export function findingFor(page: MainPage, tab: string): Finding | null {
  return FINDINGS.find((f) => f.page === page && f.tab === tab) ?? null;
}
