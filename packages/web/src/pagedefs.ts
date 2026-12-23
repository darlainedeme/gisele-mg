// The pages of interface v3: the rail's order and numbers, each page's title and the one question
// it answers, and its tabs, each live or planned. "What's next" is added as the last tab of every
// page by the shell, never listed here.
//
// The wide pages leave the map out, but for the tabs named in `mapTabs`.

import type { BlockName } from "./study";
import { defaultWidth, type PanelWidth } from "./frame";

/** A page or tab live today, or planned (a dashed ring). The boards' amber "being built" is live in
 * the app: a tab has no dot when live, and build status is not shown in the rail, whose dots are
 * the run's progress. */
export type Dot = "live" | "planned";

export type MainPage =
  | "home"
  | "summary"
  | "site"
  | "context"
  | "community"
  | "demand"
  | "productive"
  | "resource"
  | "supply"
  | "network"
  | "model3d"
  | "costs"
  | "business"
  | "risks"
  | "fieldplan"
  | "report"
  | "portfolio"
  | "runmap"
  | "options"
  | "settings";

export interface TabDef {
  slug: string;
  title: string;
  dot: Dot;
  // a planned tab with no live section under it: it shows its dashed box and nothing else
  boxOnly?: boolean;
  // shown only with working notes on: a step's stored output field by field
  notesOnly?: boolean;
}

export interface PageDef {
  id: MainPage;
  n: number | null; // its number in the rail, the 14 steps only
  title: string;
  rail?: string; // its name in the rail, where shorter than its title
  question: string;
  block: BlockName | null; // the run's step that fills it, for the run state
  dot: Dot;
  // false: in the rail with its dot, not yet a page (its tab says when)
  open: boolean;
  // no map: the panel takes the width (Costs, Business model, Run map, Settings),
  // but for the tabs named in `mapTabs`
  wide?: boolean;
  mapTabs?: string[];
  tabs: TabDef[];
  defaultTab: string;
}

export const WHATS_NEXT: TabDef = { slug: "whats-next", title: "What’s next", dot: "live" };

/** A tab's address: its title in lower case, words joined by hyphens ("What to check, in
 * order" is what-to-check-in-order). */
export function slugOf(title: string): string {
  return title
    .toLowerCase()
    .replace(/[’']/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

function tab(title: string, dot: Dot = "live"): TabDef {
  return { slug: slugOf(title), title, dot };
}

/** A tab the boards draw as planned with nothing live under it: its box only. */
function planned(title: string): TabDef {
  return { slug: slugOf(title), title, dot: "planned", boxOnly: true };
}

function page(
  id: MainPage,
  n: number | null,
  title: string,
  question: string,
  block: BlockName | null,
  tabs: TabDef[],
  extra: Partial<Pick<PageDef, "dot" | "open" | "defaultTab" | "rail" | "wide" | "mapTabs">> = {},
): PageDef {
  return { id, n, title, question, block, dot: "live", open: true, tabs, defaultTab: tabs[0].slug, ...extra };
}

// a step's outputs in full, field by field (rule zero), on a tab of their own, the last before
// What's next: a fold that holds a whole output pushes the panel past one screen when opened, so it
// moves off the page's other tabs. Context keeps its outputs on All indicators.
export const IN_FULL = tab("In full");
// A step's output in full is off the reader's pages and stays with working notes on, since no other
// place in the app shows it field by field. Site and resource, Supply and Costs followed once the
// flip merged, so every page's In full is a working note.
const IN_FULL_NOTES: TabDef = { ...IN_FULL, notesOnly: true };

export const PRODUCTIVE_V2_TABS = [tab("What exists today"), tab("What kind of place this is"), tab("What it could support"), tab("Business cases")];

export const PAGE_DEFS: PageDef[] = [
  page(
    "home",
    null,
    "Studies",
    "Pick up a saved run, or start a new study from any polygon.",
    null,
    // Find sites on Home (the national analytics as a Home section): Portfolio's Find sites, the
    // same section, opened from the first page. Recent runs is a list of Studies' Open a study path
    //, its old address opens Studies
    [tab("Studies"), tab("Find sites"), planned("Compare")],
    { rail: "Home" },
  ),
  page("summary", null, "Summary", "What does the study conclude, and what still needs checking?", null, [tab("The study at a glance")], { wide: true }),
  page("site", 1, "Site", "Where exactly is the community?", null, [
    tab("Pick the site"),
    tab("Site card"),
    // the card's long list, below its tiles until now, on a sub-page of its own
    tab("Site details"),
    // the settlement atlas by its plain name, the slug kept so its links open it
    { ...tab("Built on the DRE Atlas"), title: "Built on the settlement atlas" },
    planned("Edit the outline"),
    // What runs next and In full are gone from Site: the run state in the top bar shows each step
    // landing, and Site details holds the card's full list
  ]),
  page("context", 2, "Context", "Should anyone build a mini-grid here at all?", "block1", [
    // the country and the province before the community
    tab("Country and region"),
    // the country's rules, every one, after its snapshot; named Policy and regulation
    tab("Policy and regulation"),
    tab("Flags"),
    tab("The grid"),
    tab("Served today"),
    // the elevation model and its hillshade, a sub-page of its own: what it will hold
    // until the run's terrain tiles land
    tab("Terrain"),
    tab("Land cover"),
    // B1: Land cover's tree cover lost and crops nearby, so each fits about one screen with no box
    // scrolling inside it
    tab("Trees and crops"),
    // "How this place has changed" in three: growth, night lights, people
    tab("Growth"),
    tab("Night lights"),
    tab("People"),
    { slug: "age-and-sex", title: "Age pyramid", dot: "live" },
    // wealth on a sub-page of its own (Context: Wealth), its map and ranks to come; it held the
    // planned "How it compares"
    tab("Wealth"),
    tab("Seen and said"),
    tab("Around the site"),
    // B1: Around the site's water, projects, economic activity and displacement
    tab("Activity nearby"),
  ]),
  page("community", 3, "Community", "What is here, building by building?", "block2", [
    // How each was classified is Buildings by type's last part
    tab("Buildings by type"),
    tab("Homesteads and households"),
    tab("Public facilities"),
    tab("Survey sections"),
    tab("Edit the twin"),
    IN_FULL_NOTES,
  ]),
  page(
    "demand",
    4,
    "Demand",
    "Who connects, at what price, and how much will they use?",
    "block3",
    [
      tab("Baseline"),
      // price and uptake come before who connects, and the years have their own tab; Price and
      // Uptake are two tabs so each fits one screen
      tab("Price"),
      tab("Uptake"),
      tab("Who connects"),
      tab("The day and the year"),
      tab("Growth over the years"),
      // Households by group takes the household record's place and the planned archetypes'
      tab("Households by group"),
      // what each group runs, appliance by appliance, beside its day: the groups' table above has
      // no room for fifteen appliances and a chart
      tab("What each group runs"),
      tab("Public and critical loads"),
      tab("Electric cooking"),
      IN_FULL_NOTES,
    ],
  ),
  page(
    "productive",
    5,
    "Productive use",
    "What could this place earn from power, and on what terms?",
    "block4",
    [...PRODUCTIVE_V2_TABS, tab("Uptake and load"), tab("Range of outcomes"), IN_FULL_NOTES],
    { defaultTab: "what-exists-today" },
  ),
  page(
    "resource",
    6,
    "Site and resource",
    "Where does the power house go, and how much sun does it get?",
    "block5",
    [
      // the resources first, then the power house (Site and resource): Sun, Wind, Water, Biomass,
      // the power house with its candidate plots, PV layout
      tab("Sun"),
      tab("Wind"),
      tab("Water"),
      tab("Biomass"),
      // B1: each splits so it fits about one screen
      tab("Residues by season"),
      tab("Power house and plots"),
      tab("Cells left out"),
      tab("PV layout"),
      IN_FULL_NOTES,
    ],
    // it opens on its first sub-page, the sun, never on the power house
    { defaultTab: "sun" },
  ),
  page(
    "supply",
    7,
    "Supply",
    "What generates the power, how big, and at what cost?",
    "block6",
    [
      // MicroGridsPy is not a sub-page, its parts are on the sub-pages they belong to;
      // Reliability and rules joined Service continuity
      tab("Sizes"),
      tab("One week, hour by hour"),
      tab("Month by month"),
      tab("Service continuity"),
      // live since Supply's second pass: the supply's critical record, and the detailed sizing's
      // expansion steps
      tab("Critical loads"),
      tab("Phase 1 and expansion"),
      IN_FULL_NOTES,
    ],
    // Supply opens on its sizes
    { defaultTab: "sizes" },
  ),
  page("network", 8, "Network", "How do the wires reach every customer, and do they hold?", "block7", [
    tab("Design"),
    tab("Feeders"),
    tab("Checks"),
    tab("Bill of quantities"),
    tab("LV or MV"),
    // last
    tab("Meters, poles and phases"),
    IN_FULL_NOTES,
  ]),
  page(
    "model3d",
    10,
    "Results map",
    "What will it look like on the ground?",
    "block7",
    // Map is live (the Results map's first sub-page, every layer of the study read-only), and the
    // page opens on it, its first (every page opens on its first sub-page); Export is live, and
    // Walk the line
    [tab("Map"), tab("3D model"), tab("Walk the line"), tab("Export")],
  ),
  page(
    "costs",
    9,
    "Costs",
    "What does it cost to build and to run, and how sure are we?",
    "block8",
    [
      tab("Capital"),
      tab("Against benchmarks"),
      tab("Running costs"),
      tab("Replacements and taxes"),
      // Where rates come from is on Settings, Assumptions, and Quotes went
      IN_FULL_NOTES,
    ],
    { wide: true, mapTabs: ["capital", "against-benchmarks", "running-costs", "replacements-and-taxes"] },
  ),
  page(
    "business",
    11,
    "Business model",
    "What tariff pays for it, who can afford it, and what closes the gap?",
    "block9",
    [
      // the cash over 20 years right after the verdict
      tab("The verdict"),
      tab("Cash, 20 years"),
      tab("Who gets what", "planned"),
      tab("Tariff and uptake"),
      // B1: the affordability loop and the reference prices, so each fits about one screen
      tab("Affordability"),
      tab("Closing the gap"),
      tab("Ways to run it"),
      // the Finance sub-page became Bankability: A to H, with block 9's stored financing record as
      // its last part
      tab("Bankability"),
      tab("What moves it", "planned"),
      IN_FULL_NOTES,
    ],
    { wide: true, mapTabs: ["who-gets-what"] },
  ),
  page("risks", 12, "Risks", "What could stop or damage the project that the numbers do not show?", null, [
    tab("The register"),
    tab("Environmental and social"),
    tab("Hazards on the map"),
    tab("Mitigations"),
  ]),
  page(
    "fieldplan",
    13,
    "Field plan",
    "What has to be checked on the ground, and how do the answers come back?",
    null,
    [
      tab("What to check, in order"),
      tab("Household sample"),
      tab("Who to meet"),
      tab("Schedule and budget"),
      tab("Forms"),
      // live: the returns are uploaded and the run re-run on them
      tab("Field returns"),
    ],
  ),
  page("report", 14, "Report", "What does the pre-feasibility study of this site say?", null, [
    // the order: what is built first, then what is to come
    tab("Preview"),
    tab("PDF"),
    planned("Interactive HTML"),
    planned("Methodology document"),
    planned("Languages"),
  ]),
  page("portfolio", null, "Portfolio", "Which sites need how much, and how do two runs compare?", null, [
    tab("Sites on one basis"),
    planned("Launch a batch"),
    tab("Programme"),
    // Each country's newest batch and the pooled pipeline check.
    tab("Across countries"),
    // Find sites: the boards' Explorer slot, live
    tab("Find sites"),
    planned("Clusters"),
    planned("Places like this one"),
    tab("Compare two runs"),
  ]),
  page(
    "runmap",
    null,
    "Run map",
    "What does each step read, and what does a change re-run?",
    null,
    [tab("The graph"), tab("What a change re-runs"), tab("Timings")],
    { wide: true },
  ),
  page(
    "options",
    null,
    "Study options",
    "What is this study allowed to do?",
    null,
    [tab("What the study may do"), planned("Presets"), tab("What each switch re-runs")],
    { wide: true },
  ),
  page(
    "settings",
    null,
    "Assumptions and settings",
    "Every number the run used, and who may change what.",
    null,
    [
      tab("Assumptions"),
      // planned, with the optional keys' list under it, which Home carried
      tab("Keys and sources", "planned"),
      planned("Account and sharing"),
      planned("Data-sharing agreement"),
      planned("API, package, MCP"),
      tab("Data and licences"),
    ],
    { rail: "Settings", wide: true },
  ),
];

/** Productive use opens on Found here whatever the viewer's preview switch says: block 4 stores
 * what it found and the candidates with the run, while v2's business cases are computed on demand
 * behind the switch and not stored. */
export function defaultTabOf(page: MainPage, _previewOn: boolean = false): string {
  return PAGE_DEF[page].defaultTab;
}

export const PAGE_DEF: Record<MainPage, PageDef> = Object.fromEntries(PAGE_DEFS.map((p) => [p.id, p])) as Record<
  MainPage,
  PageDef
>;

/** The 14 steps of the rail in their numbers' order, then the pages after the second line
 * (Portfolio, Run map, Study options, Settings). */
export const STEPS = PAGE_DEFS.filter((p) => p.n !== null).sort((a, b) => (a.n ?? 0) - (b.n ?? 0));

/** The rail's five groups, each under its heading. The pages keep their
 * addresses, which name the page and not its number, so every link still opens the same page. */
export const RAIL_GROUPS: { title: string; pages: MainPage[] }[] = [
  { title: "The place", pages: ["site", "context", "community", "demand", "productive", "resource"] },
  { title: "The system", pages: ["supply", "network"] },
  { title: "The money", pages: ["costs", "model3d"] },
  { title: "Making it happen", pages: ["business", "risks", "fieldplan", "report"] },
];
export const AFTER_STEPS: MainPage[] = ["portfolio", "runmap", "options", "settings"];

/** Whether a page's tab draws the map (all but the wide pages' tabs). */
export function hasMap(id: MainPage, tab: string): boolean {
  const p = PAGE_DEF[id];
  return !p.wide || (p.mapTabs ?? []).includes(tab);
}

/** A page's tabs, every one an address can name. */
export function tabsOf(id: MainPage): TabDef[] {
  return PAGE_DEF[id].tabs;
}

/** A page's tabs as the header shows them: with working notes off, the reader's default, a tab that
 * holds only a planned box or a step's output in full is left out, and the drawer lists what is
 * planned instead. */
export function shownTabsOf(id: MainPage, notes: boolean): TabDef[] {
  return notes ? tabsOf(id) : tabsOf(id).filter((t) => !t.boxOnly && !t.notesOnly);
}

/** The order a reader walks a study in: every tab the header shows, page after page in the rail's
 * order, so Next and Previous lead through the whole study and say where the reader is in it. */
export function sequence(notes: boolean): { page: MainPage; slug: string; title: string }[] {
  return (["summary", ...RAIL_GROUPS.flatMap((g) => g.pages)] as MainPage[]).flatMap((p) =>
    shownTabsOf(p, notes).map((t) => ({ page: p, slug: t.slug, title: t.title })),
  );
}

// Each sub-page's default width: Wide where a sub-page leads with a chart or a table that needs the
// room, Full where it has no map. A sub-page not named opens Narrow beside the map, or Full on a
// page with no map, as before.
const TAB_WIDTH: Record<string, PanelWidth> = {
  "report/preview": "full",
  "report/pdf": "full",
};

/** The width a sub-page's panel opens at. */
export function defaultWidthOf(page: MainPage, tab: string): PanelWidth {
  return TAB_WIDTH[`${page}/${tab}`] ?? defaultWidth(hasMap(page, tab));
}
