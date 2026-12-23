// The planned boxes: what a page's tab says is coming. Nothing in a box is built, and no number in
// one is a result of the run. "Also planned here" is not typed here: it lists the page's Later
// entries of What's next, and `ALSO_ON` only says which tab it sits on.

import type { MainPage } from "../pagedefs";
import { PAGES, PLAN, type PlanItem } from "./roadmap";

export interface PlannedBox {
  id: string;
  page: MainPage;
  tabs: string[]; // the tabs it is drawn on; none: the page's What's next drawer lists it
  milestone: string;
  text: string;
}

export const PLANNED: PlannedBox[] = [
  { id: "Site.outline", page: "site", tabs: ["edit-the-outline"], milestone: "later", text: "Edit the outline after drawing it: move, resize, drag, add or delete a vertex, with the area and the building count live." },
  { id: "Context.flags", page: "context", tabs: ["flags"], milestone: "later", text: "Conflict events from a source that needs a key, how reliably homes are lit at night, and the facilities expected from the population beside the official lists." },
  { id: "ContextSeen.seen", page: "context", tabs: ["seen-and-said"], milestone: "later", text: "Articles on the places near the site, conflict news for the district, and a map of who holds a stake here and under which rules." },
  { id: "Community.twin", page: "community", tabs: ["edit-the-twin"], milestone: "later", text: "Click a roof to outline it, and read its material from imagery." },
  { id: "Demand.library", page: "demand", tabs: [], milestone: "later", text: "Household types from census and survey data, with an appliance list for each and load profiles generated from it." },
  { id: "Productive.montecarlo", page: "productive", tabs: ["business-cases", "range-of-outcomes"], milestone: "later", text: "Which businesses pay across combinations of uptake and fuel price." },
  { id: "Resource.p90", page: "resource", tabs: ["sun"], milestone: "later", text: "Solar P50, P90, P95 and P99 for one year and ten years from the satellite solar series, with its uncertainty." },
  { id: "Resource.layout", page: "resource", tabs: ["pv-layout"], milestone: "later", text: "The generator building and the battery container shown inside the power house, and shading from a surface model." },
  { id: "Supply.reliability", page: "supply", tabs: ["one-week-hour-by-hour", "service-continuity"], milestone: "later", text: "Country presets for the reliability a design is sized to, interruption indices from the hourly dispatch, and a check against the regulator's sizing rules." },
  { id: "SupplyStaged.staged", page: "supply", tabs: [], milestone: "later", text: "A plant built in stages: a first phase for the lower range of demand, and the expansion in the year consumption asks for it." },
  { id: "Network.meters", page: "network", tabs: [], milestone: "later", text: "The type of meter chosen per site or feeder, and the number of phases per feeder by its cost." },
  { id: "Model3D.model", page: "model3d", tabs: ["walk-the-line"], milestone: "later", text: "The drainage lines each feeder crosses, once a run stores the streams' courses." },
  { id: "ResultsMap.rasters", page: "model3d", tabs: ["map"], milestone: "later", text: "The satellite and open-data layers are here for a study whose run drew its map tiles; an older study gets them with its next run." },
  { id: "Model3D.export", page: "model3d", tabs: ["export"], milestone: "later", text: "A glTF export for a CAD or game engine comes later." },
  { id: "Costs.quotes", page: "costs", tabs: [], milestone: "later", text: "A line switched between imported and local, transport by tonnage along the route from the port, and a check of every line against published projects." },
  { id: "Business.finance", page: "business", tabs: ["bankability"], milestone: "later", text: "The headline as a range, sourced effects for each support instrument, exchange-rate risk and delays in price adjustments." },
  { id: "Risks.register", page: "risks", tabs: ["the-register"], milestone: "later", text: "Lightning and fire as hazards, conflict from a source that needs a key, and the time and cost of licences." },
  { id: "Risks.safeguards", page: "risks", tabs: ["environmental-and-social"], milestone: "later", text: "Country-specific environmental and social research with dated sources and links." },
  { id: "Risks.hazards", page: "risks", tabs: ["hazards-on-the-map"], milestone: "later", text: "Hazard comparisons for the local area, district, province and country, and a summary of hazards along the network." },
  { id: "Risks.mitigations", page: "risks", tabs: ["mitigations"], milestone: "later", text: "A ranked list of actions with an owner, a cost and the risk that remains after each." },
  { id: "Home.studies", page: "home", tabs: [], milestone: "later", text: "Sign-in only to save, edit or batch, and a list of the studies shared with you." },
  { id: "Home.colours", page: "home", tabs: ["studies"], milestone: "later", text: "Cards and points coloured by the verdict: pays for itself at a credible tariff, needs public money, or not a mini-grid site." },
  { id: "Supply.critical", page: "supply", tabs: ["critical-loads"], milestone: "later", text: "A health facility as a critical load with its own reliability target in the sizing itself, and an optional dedicated battery or generator (Wu, Wanume and Modi 2026)." },
  { id: "Supply.weekClasses", page: "supply", tabs: ["one-week-hour-by-hour"], milestone: "later", text: "The week's load in its parts on every run, also where the detailed sizing sizes the system at a tariff the business model searched for." },
  { id: "BusinessService.service", page: "business", tabs: ["who-gets-what"], milestone: "later", text: "Each household takes its least-cost service at equal tier: the LV network, a solar home system or the grid. The settlement verdict can then be mixed." },
  { id: "BusinessMoves.range", page: "business", tabs: ["what-moves-it"], milestone: "later", text: "The range beside every headline, the share of it each input explains, and the scenarios of grid arrival and of the ways operating mini-grids lose money." },
  { id: "Field.returns", page: "fieldplan", tabs: [], milestone: "later", text: "The re-run takes surveyed consumption, surveyed buildings and sections, and counts of households per homestead replace the calibration." },
  { id: "Report.interactive", page: "report", tabs: ["interactive-html"], milestone: "later", text: "The HTML report, one self-contained file today, gains maps that pan and zoom, a lens switch, a tariff slider and a day picker on the dispatch. The PDF stays the printable document." },
  { id: "Report.later", page: "report", tabs: ["methodology-document", "languages"], milestone: "later", text: "A methodology document that explains every number once, the report in Portuguese, French and Spanish, and a one-page summary per site for batches." },
  { id: "Portfolio.explorer", page: "portfolio", tabs: ["places-like-this-one"], milestone: "later", text: "The settlements most similar to this one, and those of them that already have a mini-grid." },
  { id: "Portfolio.launch", page: "portfolio", tabs: ["launch-a-batch"], milestone: "later", text: "Start a batch of studies from the page, from a list of places or a drawn region." },
  { id: "PortfolioProgramme.programme", page: "portfolio", tabs: [], milestone: "later", text: "Export the programme's schedule, and rank the sites by a programme's own parameters." },
  { id: "PortfolioClusters.clusters", page: "portfolio", tabs: ["clusters"], milestone: "later", text: "Would an MV backbone between neighbours work where each alone does not? A screening first, full routing only on the shortlisted clusters." },
  { id: "Options.presets", page: "options", tabs: ["presets"], milestone: "later", text: "Named sets of choices, saved and shared, to start a study from." },
  { id: "Settings.account", page: "settings", tabs: ["account-and-sharing"], milestone: "later", text: "Sign in to save, edit the twin and run batches; edit rights for a run shared by its link." },
  { id: "Settings.keys", page: "settings", tabs: [], milestone: "later", text: "Which optional sources have a key, and a key entered for each, kept in the browser and never on the server." },
  { id: "Settings.api", page: "settings", tabs: ["api-package-mcp"], milestone: "later", text: "The REST API is already what the page calls. Planned: a Python package with a few calls, exports for RAMP and MicroGridsPy, and an MCP server so an assistant can set up and read a run." },
];

/** The tab each page's "Also planned here" sits on. */
export const ALSO_ON: Partial<Record<MainPage, string>> = {
  site: "edit-the-outline",
  context: "flags",
  community: "edit-the-twin",
  demand: "households-by-group",
  productive: "business-cases",
  resource: "power-house-and-plots",
  supply: "one-week-hour-by-hour",
  network: "design",
  costs: "capital",
  business: "bankability",
  risks: "the-register",
  fieldplan: "what-to-check-in-order",
  report: "interactive-html",
  portfolio: "find-sites",
  runmap: "the-graph",
};

// the planned tabs whose box is their own What's next entry: the entry's text is the box
const PAGE_TITLE: Partial<Record<string, string>> = { home: "Home", demand: "Demand", model3d: "Model3D", settings: "Settings" };
export const FROM_ROADMAP: PlannedBox[] = [
  ...PLAN.map((x) => ["home", x] as const),
  ...Object.entries(PAGES).flatMap(([page, xs]) => xs.map((x) => [page, x] as const)),
]
  .filter((e): e is readonly [string, PlanItem & { tab: string }] => Boolean(e[1].tab) && e[1].status === "Later")
  .map(([page, x]) => ({
    id: `${PAGE_TITLE[page] ?? page}.${x.tab}`,
    page: page as MainPage,
    tabs: [x.tab],
    milestone: x.milestone,
    text: x.text,
  }));

/** The boxes a page's tab draws, then any What's next entry the tab draws as its box. */
export function plannedOn(page: MainPage, tab: string): PlannedBox[] {
  return [...PLANNED, ...FROM_ROADMAP].filter((b) => b.page === page && b.tabs.includes(tab));
}

/** The tabs whose content ends in a box of its own that scrolls: their pages draw the boxes above
 * it, since nothing may follow a box that scrolls. The shell draws the others' boxes. */
export const PLACED_BY_PAGE = new Set([
  "home/studies", "productive/business-cases", "productive/range-of-outcomes", "community/edit-the-twin",
  "risks/the-register", "risks/environmental-and-social", "risks/hazards-on-the-map", "risks/mitigations",
  "fieldplan/what-to-check-in-order", "runmap/the-graph", "context/flags", "context/seen-and-said",
  // the Results map's list of layers ends in its scroll box, so its line sits above the themes
  "model3d/map",
  // Bankability's parts end in their scroll boxes, so its line sits above the parts
  "business/bankability",
]);
