// What's next, page by page: what each page does today and what is planned for it. The
// components read everything from here and write none of it themselves. Every entry is two
// sentences, what it is, then what it changes for the reader.
//
// Status: Done, in this version; Next, planned for the first release; Later, after it.

export type Status = "Now" | "Next" | "Later" | "Done";

export interface PlanItem {
  text: string; // two sentences, one line
  status: Status;
  milestone: string; // the version it belongs to
  // a planned tab whose box is this entry, by its slug (content/planned.ts)
  tab?: string;
}

/** The day this list last changed. */
export const UPDATED = "2026-12-22";

// the whole plan in order, for Home
export const PLAN: PlanItem[] = [
  { text: "A study from any polygon, in fourteen steps. It goes from the buildings and roads to the plant, the network, the tariff and the report.", status: "Done", milestone: "demo build" },
  { text: "Price and uptake are solved together. The study says at which price the system pays for itself, or how much support it needs.", status: "Done", milestone: "demo build" },
  { text: "Solar, battery and generator, with wind, biomass and small hydro where they pay. Each one is sized with the others, not added on top.", status: "Done", milestone: "demo build" },
  { text: "A public address for the prepared map layers. A new copy of the tool can then study a real place without any key.", status: "Next", milestone: "first release" },
  { text: "A review of the default values, country by country. Placeholders are replaced by sourced values, and each keeps its tag.", status: "Next", milestone: "first release" },
  { text: "A first tagged release with a DOI. A study can then be cited together with the version that made it.", status: "Next", milestone: "first release" },
  { text: "Buildings classified from imagery with an AI model. Shops, schools and roof types would no longer depend on what is mapped.", status: "Later", milestone: "later" },
  { text: "A draft of the report's text written by an AI model from the run's own numbers. Every sentence stays editable and marked as a draft.", status: "Later", milestone: "later" },
  { text: "Compare, on Home: two or more studies side by side. The verdict, the sizes, the costs and the price sit in one table.", status: "Later", milestone: "later", tab: "compare" },
];

export const PAGES: Record<string, PlanItem[]> = {
  summary: [
    { text: "The verdict in one page, for a planner and for an investor. It opens with what the place needs and what it costs.", status: "Done", milestone: "demo build" },
    { text: "A range around the headline, not only a point. The reader sees how sure the answer is.", status: "Later", milestone: "later" },
  ],
  site: [
    { text: "Draw, upload or search for any polygon. The size and the number of buildings show before anything runs.", status: "Done", milestone: "demo build" },
    { text: "Edit an outline after drawing it, vertex by vertex. The area and the building count follow live.", status: "Later", milestone: "later" },
  ],
  context: [
    { text: "Distance to the grid, population, wealth, land cover, hazards and the country's rules. Each figure names its source and year.", status: "Done", milestone: "demo build" },
    { text: "How reliably homes are lit at night, from satellite series. It shows whether a nearby grid can be counted on.", status: "Later", milestone: "later" },
  ],
  community: [
    { text: "Every building with a class, a household count and its roads. You can correct a building and run again.", status: "Done", milestone: "demo build" },
    { text: "Click a roof on the image to outline it. Missing buildings are then quicker to add.", status: "Later", milestone: "later" },
  ],
  demand: [
    { text: "Who connects, at which service level, hour by hour over the project's life. The result is a range over repeated draws.", status: "Done", milestone: "demo build" },
    { text: "Household types from census and survey data. They replace the placeholder shares used today.", status: "Later", milestone: "later" },
    { text: "Public facility loads from metered evidence. Schools and clinics get measured loads in place of placeholders.", status: "Later", milestone: "later" },
    { text: "Each building by its service tier on the map. The map's counts then match the card's.", status: "Later", milestone: "later", tab: "who-connects" },
  ],
  productive: [
    { text: "Businesses found in the data and those the place could support. Each has its own load and business case.", status: "Done", milestone: "demo build" },
    { text: "Business cases across uptake and fuel prices. It shows which businesses pay in most combinations.", status: "Later", milestone: "later" },
  ],
  resource: [
    { text: "Solar yield, wind, biomass and small hydro for the place, with candidate plots for the plant. Each reading says how it was made.", status: "Done", milestone: "demo build" },
    { text: "Solar yields from P50 to P99 for one year and for ten. Lenders ask for the lower ones.", status: "Later", milestone: "later" },
  ],
  supply: [
    { text: "The plant sized with MicroGridsPy after a fast model has settled the price. The hour-by-hour dispatch is shown for a week and a year.", status: "Done", milestone: "demo build" },
    { text: "A plant built in stages as demand grows. The page would show what waiting is worth.", status: "Later", milestone: "later" },
  ],
  network: [
    { text: "Feeders along the roads, with conductors, poles and transformers. An AC power flow checks voltage and loading.", status: "Done", milestone: "demo build" },
    { text: "The type of meter chosen per feeder. House meters, split meters and pole cabinets have different costs and losses.", status: "Later", milestone: "later" },
  ],
  model3d: [
    { text: "The whole design on one map, in 2D and 3D. Walk the line shows each pole with the image under it.", status: "Done", milestone: "demo build" },
    { text: "The drainage lines each feeder crosses. A field team then sees where a line meets water before walking it.", status: "Later", milestone: "later", tab: "walk-the-line" },
  ],
  costs: [
    { text: "Capital, running and replacement costs, line by line. Any price can be replaced by a quote.", status: "Done", milestone: "demo build" },
    { text: "A check of every line against published projects. A price far from the others would be flagged.", status: "Later", milestone: "later" },
  ],
  business: [
    { text: "The cost-reflective and the affordable tariff, uptake, support per connection and cash flow. A lender's view adds debt cover.", status: "Done", milestone: "demo build" },
    { text: "Each household served by its cheapest option at the same service. Grid, mini-grid and solar home system are compared home by home.", status: "Later", milestone: "later" },
  ],
  report: [
    { text: "The study as a web page and a PDF, with its sources and assumptions. Every figure is drawn from the stored run.", status: "Done", milestone: "demo build" },
    { text: "The report in other languages. Portuguese comes first.", status: "Later", milestone: "later" },
  ],
  risks: [
    { text: "Flood, cyclone, security and regulation screened for the site. Each flag says what would settle it.", status: "Done", milestone: "demo build" },
    { text: "Actions ranked by what they cost and what risk they leave. Each has someone responsible for it.", status: "Later", milestone: "later" },
  ],
  fieldplan: [
    { text: "What a visit has to measure, ask and price, in order of what moves the answer most. Forms open in KoboToolbox and ODK.", status: "Done", milestone: "demo build" },
    { text: "A sample of homes to visit, chosen by what is least known. The visit then takes fewer days for the same answer.", status: "Later", milestone: "later" },
  ],
  runmap: [
    { text: "The steps of a run and what each one reads. It shows what a change runs again before you make it.", status: "Done", milestone: "demo build" },
    { text: "The time each step took, beside its last runs. A slow step is then easy to find.", status: "Later", milestone: "later" },
  ],
  options: [
    { text: "The study's switches in one place, each with its default and its source. A change runs again only the steps it touches.", status: "Done", milestone: "demo build" },
    { text: "Presets: a saved set of switches for a purpose, such as developer screening or a lender's check. A team picks one and runs again.", status: "Later", milestone: "later", tab: "presets" },
  ],
  portfolio: [
    { text: "Many sites ranked by verdict, cost and support. The list downloads as a table.", status: "Done", milestone: "demo build" },
    { text: "Launch a batch from this page. The number of sites and the time it takes show before it starts.", status: "Later", milestone: "later", tab: "launch-a-batch" },
  ],
  settings: [
    { text: "Every default with its value, unit, tag and basis. You can edit each one and keep a note of why.", status: "Done", milestone: "demo build" },
    { text: "A text a developer can accept to share anonymised meter data after commissioning. The data would refit the demand model for everyone.", status: "Later", milestone: "later", tab: "data-sharing-agreement" },
  ],
};

const ALIASES: Record<string, string> = { mgpy: "supply", history: "context" };

/** A page's items, Home's the whole plan; an id with none gives an empty list. */
export function planFor(page: string): PlanItem[] {
  if (page === "home") return PLAN;
  return PAGES[ALIASES[page] ?? page] ?? [];
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "June", "July", "Aug", "Sept", "Oct", "Nov", "Dec"];

/** "29 Sept 2026", as the reports write dates. */
export function updatedText(iso: string = UPDATED): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}
