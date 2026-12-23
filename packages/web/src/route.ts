// The address of a page, its tab and its run: #/<page>/<tab>/<run>, as
// #/context/night-lights/r_.... The sub-pages of before v3 are tabs now, and their numbered addresses still open them:
// #/supply/2 is Supply's MicroGridsPy, #/context/2 Context's Growth (once "How this place has changed", now Growth,
// Night lights and People, whose old address opens Growth too), #/productive/1 to /3 productive use v2's three preview
// pages.

import { defaultTabOf, tabsOf, type MainPage } from "./pagedefs";

export type { MainPage } from "./pagedefs";

/** The sub-pages of before v3, by the names the pages still use to go to them. */
export type LegacyPage = "mgpy" | "history" | "productive1" | "productive2" | "productive3";

/** Where a page's `go` can send the reader: a page, or a sub-page of before v3. */
export type PageId = MainPage | LegacyPage;

export interface Route {
  page: MainPage;
  tab: string | null; // null: the page's default tab
  run: string | null;
  // the address named no page the app has (#/3d/...): the panel says so
  missing?: boolean;
}

export const PAGE_IDS: MainPage[] = [
  "home",
  "summary",
  "site",
  "context",
  "community",
  "demand",
  "productive",
  "resource",
  "supply",
  "network",
  "model3d",
  "costs",
  "business",
  "risks",
  "fieldplan",
  "report",
  "runmap",
  "portfolio",
  "options",
  "settings",
];

// the sub-pages of before v3: their page and tab, and their numbered addresses
const LEGACY: Record<LegacyPage, [MainPage, string]> = {
  // MicroGridsPy is not a sub-page: its old address opens Sizes, where its
  // sizes are among the parts
  mgpy: ["supply", "sizes"],
  history: ["context", "growth"],
  productive1: ["productive", "what-exists-today"],
  productive2: ["productive", "what-it-could-support"],
  productive3: ["productive", "business-cases"],
};
const NUMBERED: Record<string, LegacyPage> = {
  "supply/2": "mgpy",
  "context/2": "history",
  "productive/1": "productive1",
  "productive/2": "productive2",
  "productive/3": "productive3",
};

/** A page or sub-page as a page and a tab. */
export function target(p: PageId, tab: string | null = null): { page: MainPage; tab: string | null } {
  if (p in LEGACY) {
    const [page, t] = LEGACY[p as LegacyPage];
    return { page, tab: t };
  }
  return { page: p as MainPage, tab };
}

function isPage(x: string): x is MainPage {
  return (PAGE_IDS as string[]).includes(x);
}

// a tab's old address and the tab it became: "How this place has changed" split into Growth, Night
// lights and People, and an old link opens the first of them; Demand's Price and uptake split into
// Price and Uptake, an old link opening Price
const RENAMED: Record<string, string> = {
  "demand/price-and-uptake": "price",
  // the Finance sub-page became Bankability
  "business/finance": "bankability",
  "context/how-this-place-has-changed": "growth",
  // Wind, hydro, biomass became Wind, Water and Biomass
  "resource/wind-hydro-biomass": "wind",
  // Productive use takes the sub-pages: Found here is What exists today
  "productive/found-here": "what-exists-today",
  // the newer names: an old link opens the sub-page that took its place
  "context/rules-of-the-game": "policy-and-regulation",
  "community/how-each-was-classified": "buildings-by-type",
  "community/homesteads": "homesteads-and-households",
  "demand/household-record": "households-by-group",
  "demand/demand-source": "baseline",
  "demand/household-archetypes": "households-by-group",
  "resource/the-sun": "sun",
  "resource/the-power-house": "power-house-and-plots",
  "resource/candidate-plots": "power-house-and-plots",
  "home/shared-with-me": "studies",
  // Home's two paths: the recent runs are a list of Open a study
  "home/recent-runs": "studies",
  "supply/microgridspy": "sizes",
  "supply/reliability-and-rules": "service-continuity",
  // group C: Quotes went, and its address opens Costs' first sub-page; the 3D model is a mode of
  // the Results map
  "costs/quotes": "capital",
  "model3d/the-model": "3d-model",
};

// a sub-page that moved to another page, and the page and sub-page an old link to it opens: Who to
// interview is Field plan's Who to meet
const MOVED: Record<string, { page: MainPage; tab: string }> = {
  "productive/who-to-interview": { page: "fieldplan", tab: "who-to-meet" },
  // Costs' Where rates come from is Settings, Assumptions' second part
  "costs/where-rates-come-from": { page: "settings", tab: "assumptions" },
};

function hasTab(page: MainPage, slug: string): boolean {
  return tabsOf(page).some((t) => t.slug === slug);
}

export function parseHash(hash: string = window.location.hash): Route {
  const [, first, ...rest] = hash.split("/");
  const run = rest.find((x) => x.startsWith("r_")) ?? null;
  if (!first || first.startsWith("r_")) return { page: "home", tab: null, run };
  if (!isPage(first)) return { page: "home", tab: null, run, missing: true };
  const sub = rest[0];
  if (sub && /^\d+$/.test(sub)) {
    const legacy = NUMBERED[`${first}/${sub}`];
    return legacy ? { ...target(legacy), run } : { page: first, tab: null, run };
  }
  const moved = sub ? MOVED[`${first}/${sub}`] : undefined;
  if (moved) return { page: moved.page, tab: moved.tab === defaultTabOf(moved.page) ? null : moved.tab, run };
  const named = sub ? (RENAMED[`${first}/${sub}`] ?? sub) : sub;
  const tab = named && !named.startsWith("r_") && hasTab(first, named) ? named : null;
  return { page: first, tab: tab === defaultTabOf(first) ? null : tab, run };
}

/** The address of a page's tab of a run, the default tab named too. */
export function pageHash(page: MainPage, tab: string | null, run: string | null): string {
  return `#/${page}/${tab ?? defaultTabOf(page)}${run ? `/${run}` : ""}`;
}
