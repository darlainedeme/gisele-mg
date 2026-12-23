import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
const { FRAMING, GridCorridorPanel, SHARES_LINE, STUDY_PAIR_LABEL, TRUNK_LABEL, atGridLine, corridorBounds, corridorTip, computed } = await import("./gridCorridor");
type Answer = Parameters<typeof GridCorridorPanel>[0]["answer"];

const plain = (html: string) => html.replace(/<[^>]+>/g, "").replace(/&#x27;/g, "'").replace(/&amp;/g, "&");
const ANSWER = {
  status: "computed",
  lens: "planner",
  route: { key: "current", route_km: 88.6, keys: ["current", "gridfinder"], priced_by_block9: "current" },
  band: { km: 2, choices: [1, 2, 5], rule: "a 2 km buffer around the route", inside: "a community is in the band when the centre of its members' hull is" },
  geometry: {
    line: { type: "LineString", coordinates: [[36.85, -14.32], [37.5, -14.79]] },
    band: { type: "Polygon", coordinates: [[[36.83, -14.31], [37.52, -14.81], [36.8, -14.4], [36.83, -14.31]]] },
  },
  study: [{ id: "s", name: "Marlow", lon: 36.85, lat: -14.32, population: 5010 }],
  at_grid: { count: 2, population: 82043, rule: "already at the grid", communities: [{ id: "g", name: "Eastfield", lon: 34.9, lat: -23.2, population: 71821 }] },
  communities: [{ id: "c", name: "Eastfield", lon: 37.1, lat: -14.5, population: 1830, connections: 362, demand_kwh_day: 121.4, mv_km: 41.2, lit: false }],
  totals: {
    communities: 1, population: 1830, area_km2: 0.61, density_per_km2: 3000, people_per_km: 21, connections: 362, demand_kwh_day: 121.4,
    demand_estimated_communities: 1, lit_share: 0.12, served_share: 0.05, communities_with_night_light: 1, mv_km: { median: 41.2, min: 41.2, max: 41.2 },
  },
  cost: { per_km_usd: 31594.17, route_km: 88.6, line_usd: 2799283, per_person_usd: 1530, per_community_usd: 2799283 },
  shared: { study_share: 0.131, study_connections: 235, per_connection_usd: 1470, block9_grid_per_connection_usd: 18155.48, block9_minigrid_per_connection_usd: 1592.66, label: "trunk line only; no spurs, transformers or low-voltage network" },
  facilities: { health: 3, schools: 9, productive_places: 17 },
  estimates: "Where the Atlas gives a member no demand: its people / 4.4 people a household x 0.34 kWh a day a household (D)",
} as unknown as Answer;

const render = (over: Partial<Parameters<typeof GridCorridorPanel>[0]> = {}) =>
  renderToStaticMarkup(
    <GridCorridorPanel
      answer={ANSWER}
      error={null}
      loading={false}
      retry={() => undefined}
      band={2}
      setBand={() => undefined}
      route={null}
      setRoute={() => undefined}
      routeName={(k) => (k === "current" ? "Mapped connection point" : "MV line, predicted (an estimate)")}
      tariff="at the tariff where price and uptake meet"
      onShow={() => undefined}
      {...over}
    />,
  );

describe("the Grid corridor's panel", () => {
  it("shows every figure with its tag, the framing, and the default band as an assumption", () => {
    const html = render();
    const text = plain(html);
    for (const line of [...Object.values(FRAMING), SHARES_LINE]) expect(text).toContain(line);
    expect(text).toContain("1 community, 1,830 people: 3,000 a km² over 0.6 km², 21 a km of line");
    expect(text).toContain("121 kWh a day, 362 connections; 1 community estimated");
    expect(text).toContain("USD 2,799,283 at USD 31,594 a km: USD 1,530 a person");
    // the trunk share alone, never set against the mini-grid's
    expect(text).toContain(`USD 1,470 per study connection, its 13% share of the corridor's demand (${TRUNK_LABEL})`);
    expect(TRUNK_LABEL).toBe("trunk line only; no spurs, transformers or low-voltage network; not a whole grid cost, so not to be set against the mini-grid's");
    // on the route block 9 prices, the study's own pair with its label
    expect(text).toContain(`grid USD 18,155, mini-grid USD 1,593, for 235 connections at the tariff where price and uptake meet; ${STUDY_PAIR_LABEL}`);
    // the shares from HREA, served by a mapped line
    expect(text).toContain("1 community; 12% of buildings in lit areas, 5% served by a mapped line");
    expect(html).toContain('Source: HREA 2020 for the shares; the settlement atlas&#x27;s night-light flag for the communities"');
    // those already at the grid, apart and not counted
    expect(text).toContain("median 41.2 km, 41.2 to 41.2 km; 2 communities already at the grid, apart (82,043 people)");
    // an estimated energy figure is tagged assumed, the atlas's own proxy
    expect(html).toMatch(/data-testid="corridor-energy">.*?<i class="tag default"/);
    expect(html).toMatch(/data-testid="corridor-communities">.*?<i class="tag proxy"/);
    expect(html).toContain('aria-pressed="true">2 km (assumption)</button>');
    // the route the business model prices is named so in the picker
    expect(text).toContain("mapped connection point (priced)");
    // no block's code name reaches a reader
    expect(text).not.toMatch(/\bblock\s?\d|grid_route|per_km_with_om/);
  });

  it("shows the study's grid and mini-grid pair only on the route block 9 prices", () => {
    const other = { ...(ANSWER as object), route: { key: "gridfinder", route_km: 22.7, keys: ["current", "gridfinder"], priced_by_block9: "current" } } as Answer;
    const html = render({ answer: other, route: "gridfinder" });
    expect(html).not.toContain('data-testid="corridor-study"');
    expect(plain(html)).not.toMatch(/mini-grid USD/);
    expect(plain(html)).not.toContain(STUDY_PAIR_LABEL);
    // on the predicted line's route, at the grid means a mapped or predicted line
    expect(html).toContain("already at the grid with a mapped or predicted MV line within the band&#x27;s width");
    expect(plain(render())).toContain(STUDY_PAIR_LABEL);
  });

  it("prices the line on block 9's length with both lengths shown, or else sets the two lengths side by side, never both", () => {
    const withPriced = { ...(ANSWER as object), cost: { ...(ANSWER as { cost: object }).cost, priced_km: 104.2 } } as Answer;
    const priced = plain(render({ answer: withPriced, pricedKm: () => 99 }));
    expect(priced).toContain("USD 2,799,283 at USD 31,594 a km, over 104.2 km priced (88.6 km along the roads, off-road stretches weighted): USD 1,530 a person");
    expect(priced).not.toContain("Summary prices");
    const fallback = plain(render({ pricedKm: (k) => (k === "current" ? 104.2 : null) }));
    expect(fallback).toContain("USD 2,799,283 at USD 31,594 a km; line length: road route, 88.6 km; Summary prices 104.2 km: USD 1,530 a person");
    expect(fallback).not.toContain("km priced (");
    expect(plain(render())).toContain("USD 2,799,283 at USD 31,594 a km: USD 1,530 a person");
  });

  it("says plainly when the run stores no route, the country has no communities yet, the read failed or is on its way", () => {
    expect(plain(render({ answer: { status: "no_route", message: "this run stores no grid extension route" } }))).toContain(
      "This run stores no MV route to the grid, so there is no corridor to screen.");
    expect(plain(render({ answer: { status: "unavailable", message: "no Find sites community table is built for KEN" } }))).toContain(
      "The communities this screen counts are built for Mozambique so far, so this country's corridor cannot be screened yet.");
    expect(plain(render({ answer: null, error: "HTTP 500" }))).toContain("The corridor could not be read. Try again");
    expect(plain(render({ answer: null, loading: true }))).toContain("Reading the corridor around the MV route");
    // The framing stays in every state
    expect(plain(render({ answer: null, loading: true }))).toContain(FRAMING.screen);
  });

  it("draws the band's bounds and names a community on hover, the study's own apart", () => {
    const a = computed(ANSWER);
    expect(corridorBounds(a)).toEqual([36.8, -14.81, 37.52, -14.31]);
    // the same array for the same answer, so the map is not set again on every render
    expect(corridorBounds(a)).toBe(corridorBounds(a));
    expect(atGridLine("current")).toBe("a mapped MV line within the band's width");
    const tip = (id: string, object: unknown) => corridorTip({ layer: { id }, object } as never);
    expect(tip("corridor-communities", ANSWER && (ANSWER as { communities: unknown[] }).communities[0])).toBe(
      "Eastfield · 1,830 people · 362 connections · 121 kWh a day · 41.2 km to the nearest MV line");
    expect(tip("corridor-at-grid", { name: "Eastfield" })).toBe("Eastfield: already at the grid, a mapped MV line within the band's width; not counted");
    expect(corridorTip({ layer: { id: "corridor-at-grid" }, object: { name: "Eastfield" } } as never, "gridfinder")).toBe(
      "Eastfield: already at the grid, a mapped or predicted MV line within the band's width; not counted");
    expect(tip("corridor-study", { name: "Marlow" })).toBe("Marlow: the study's own community, not counted in the corridor");
    expect(tip("grid-route", {})).toBeNull();
  });
});
