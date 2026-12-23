// The lens switch stays on the pages after Summary." Each answer card shows both views' figures,
// the support card as the one chart, and the alternatives on both views; the verdict says both.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { PageProps } from "../App";
import type { Study } from "../study";
import type { Lens } from "../types";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null }));
const { SummaryPage } = await import("./Summary");

const value = (v: number, unit: string) => ({ value: v, status: "computed", tag: "default", sources: [], unit, note: null });
// each view's blocks, as a run stores them per lens (`block9@planner`, `block9@investor`)
const lensBlocks = (o: { conn: number; grant: number; shortfall: number; cost: number; pv: number; rate: number; grid: number; mg: number; verdict: unknown; design?: number }) => ({
  affordability: { ...(o.verdict as object), at_affordable: { tariff_usd_kwh: 0.169, connections_year5: o.conn, grant_per_connection_usd: o.grant, subsidy_pv_per_connection_usd: o.shortfall } },
  block9: {
    status: "computed",
    tariffs: { cost_reflective: { tariff_usd_kwh: o.cost }, ...(o.design === undefined ? {} : { offered_usd_kwh: o.design }) },
    grid_comparison: {
      rates: { minigrid: o.rate, grid: o.grid },
      headline_distance: "current",
      distances: [{ key: "current", km: 146.3, grid_per_connection_usd: o.mg * 3 }],
      options: { minigrid: { per_connection_usd: o.mg }, shs: { per_household_usd: 400 } },
    },
  },
  block6: { status: "computed", design_year: 6, sizes: { pv_kwp: value(o.pv, "kWp"), battery_kwh_usable: value(o.pv, "kWh") } },
});
const fixedAt = (t: number) => ({ status: "fixed_point", fixed_point: { tariff_usd_kwh: t } });
const never = { status: "never_meet" };
const PLANNER = { conn: 1690, grant: 968, shortfall: 1018, cost: 0.741, pv: 582, rate: 0.06, grid: 0.06, mg: 1386, verdict: fixedAt(0.735) };
const INVESTOR = { conn: 1690, grant: 1349, shortfall: 1789, cost: 1.39, pv: 466, rate: 0.12064, grid: 0.08, mg: 1508, verdict: never };

function studyOf(views: Partial<Record<Lens, ReturnType<typeof lensBlocks>>>, lens: Lens = "planner"): Study {
  const lenses = Object.keys(views) as Lens[];
  const run = (b: object) => Object.fromEntries(Object.keys(b).map(k => [k, "r_c5"]));
  const view = (l: Lens) => ({ blocks: views[l]!, unswapped: views[l]!, swapped: false, blockRun: run(views[l]!) });
  return {
    runId: "r_c5", lens, lenses, blocks: views[lens]!, blockRun: run(views[lens]!), swapped: false,
    status: { run: { status: "done" }, blocks: [] },
    lensView: (l: Lens) => view(l),
  } as unknown as Study;
}
const render = (s: Study) => renderToStaticMarkup(<SummaryPage {...({ study: s, bundle: "central", setMap: vi.fn() } as unknown as PageProps)} />);
const plain = (html: string) => html.replace(/<[^>]+>/g, "");
const views = (html: string, id: string) =>
  [...(html.match(new RegExp(`data-testid="${id}">(.*?</div>)</div>`))?.[1] ?? "").matchAll(/<span class="summary-view">(.*?)<\/span>(.*?)(?=<\/div>)/g)]
    .map(m => `${plain(m[1])}: ${plain(m[2]).replace(/ D$/, "").trim()}`);

describe("Summary shows the planner and the investor side by side", () => {
  const both = studyOf({ planner: lensBlocks(PLANNER), investor: lensBlocks(INVESTOR) });

  it("shows each answer on both views, whatever the lens last chosen", () => {
    for (const lens of ["planner", "investor"] as Lens[]) {
      const html = render(studyOf({ planner: lensBlocks(PLANNER), investor: lensBlocks(INVESTOR) }, lens));
      expect(views(html, "summary-connections")).toEqual(["Planner: 1690", "Investor: 1690"]);
      expect(views(html, "summary-cost-tariff")).toEqual(["Planner: 0.741 USD/kWh", "Investor: 1.39 USD/kWh"]);
      expect(plain(html)).toContain("Planner and investor views · Selected demand case: central");
    }
  });

  it("draws the support per connection on both views as one chart, to one scale, each bar with its rate", () => {
    const html = render(both);
    const chart = html.match(/data-testid="summary-support-chart"[^>]*>(.*?)<\/div><\/div>/)?.[1] ?? "";
    // the grant per connection, the headline; the larger fills the track, the other to scale
    expect([...chart.matchAll(/<span style="width:([\d.]+)%">/g)].map(m => Math.round(Number(m[1]) * 10) / 10)).toEqual([71.8, 100]);
    expect([...chart.matchAll(/class="summary-view"[^>]*>(.*?)<\/span>/g)].map(m => plain(m[1]))).toEqual(["Planner, 6%", "Investor, 12.06%"]);
    expect(plain(chart)).toMatch(/968 USD D.*1349 USD D/);
    expect(html).toContain('title="the investor&#x27;s view, discounted at the developer&#x27;s cost of capital (WACC)"');
    expect(plain(html)).toContain("Grant per connection; the present value of the tariff shortfall on billed sales: USD 1018 (planner), 1789 (investor).");
  });

  it("says the system on each view, solar first, the year beside the view's name", () => {
    const html = render(both);
    expect(plain(html.match(/data-testid="summary-system-planner">(.*?)<\/p>/)?.[1] ?? "")).toBe("of solar, with a 582 kWh D battery.");
    expect(plain(html.match(/data-testid="summary-system-investor">(.*?)<\/p>/)?.[1] ?? "")).toBe("of solar, with a 466 kWh D battery.");
    // a preliminary run names the quick sizing beside each view
    expect(plain(html)).toContain("Investor, the quick sizing, for year 6466 kWp");
  });

  it("compares the alternatives on both views, each column headed by its view and rate", () => {
    const html = render(both);
    const head = html.match(/<div class="summary-card-head">(.*?)<\/div>/)?.[1] ?? "";
    expect([...head.matchAll(/<span aria-hidden="true"[^>]*>(.*?)<\/span>/g)].map(m => plain(m[1]))).toEqual(["Planner, 6%", "Investor, 12.06%"]);
    // the same heads for a screen reader, in the table's own head
    expect(html).toMatch(/<thead class="sr-only"><tr><th scope="col">Option<\/th><th scope="col">Planner, 6%<\/th><th scope="col">Investor, 12.06%<\/th><\/tr><\/thead>/);
    const row = (name: string) => [...(html.match(new RegExp(`<th scope="row">${name}.*?</tr>`))?.[0] ?? "").matchAll(/<td>(.*?)<\/td>/g)].map(m => plain(m[1]));
    expect(row("This study&#x27;s mini-grid")).toEqual(["1386 USD D", "1508 USD D"]);
    expect(row("Grid extension")).toEqual(["4158 USD D", "4524 USD D"]);
    // the rates in full on the basis's hover, the grid's own rate on the investor's view
    const basis = html.match(/data-testid="summary-alternatives-basis" title="([^"]*)"/)?.[1] ?? "";
    expect(basis).toContain("discounted on the planner view at 6% a year in real terms; on the investor view at 12.06% a year in real terms, and the grid at the utility&#x27;s 8%");
    expect(plain(html)).toContain("in present value at each view's rate, before what customers pay: not the support figure above.".replace("'", "&#x27;"));
  });

  it("says the verdict on both views in one line", () => {
    const verdict = (p: unknown, i: unknown) =>
      plain(render(studyOf({ planner: lensBlocks({ ...PLANNER, verdict: p }), investor: lensBlocks({ ...INVESTOR, verdict: i }) })).match(/data-testid="summary-verdict">(.*?)<\/h2>/)?.[1] ?? "");
    expect(verdict(fixedAt(0.592), fixedAt(1.291))).toBe("Where price and uptake meet: USD 0.592/kWh covers the cost with public money and USD 1.291 with private capital.");
    expect(verdict(fixedAt(0.735), never)).toBe("Where price and uptake meet: USD 0.735/kWh covers the cost with public money; with private capital, no price does.");
    expect(verdict(never, fixedAt(1.2))).toBe("Where price and uptake meet: no price covers the cost with public money; with private capital, USD 1.2/kWh does.");
    expect(verdict(never, { least_subsidy: { tariff_usd_kwh: 0.3 } })).toBe("Where price and uptake meet: no price covers the cost with public money or private capital.");
    // a view with no verdict yet: the other's alone, never read as "no price"
    expect(verdict(fixedAt(0.735), {})).toBe("Where price and uptake meet: USD 0.735/kWh covers the cost with public money.");
  });

  // Each cost-covering figure names its basis on screen, and neither moves.
  it("labels the verdict's figure and the card's with their two bases, an investor's none beside a price", () => {
    const html = render(studyOf({ planner: lensBlocks({ ...PLANNER, design: 0.735 }), investor: lensBlocks({ ...INVESTOR, design: 0.1687 }) }));
    // the verdict's label on its figure, set small inside the line
    expect(html).toContain('data-testid="summary-verdict"><span class="summary-basis">Where price and uptake meet:</span> USD 0.735/kWh covers');
    expect(plain(html.match(/data-testid="summary-verdict">(.*?)<\/h2>/)?.[1] ?? "")).toBe(
      "Where price and uptake meet: USD 0.735/kWh covers the cost with public money; with private capital, no price does.");
    // the card's label under its figures, and why the two can differ; the design's tariffs on its hover
    const basis = html.match(/data-testid="summary-cost-basis" title="([^"]*)">(.*?)<\/p>/);
    expect(plain(basis?.[2] ?? "")).toBe(
      "With demand held at the saved design. The line above lets uptake fall as the price rises. This is not a prediction of who would connect at that price.");
    expect(basis?.[1]).toBe("The saved design is sized for the households and use at USD 0.735/kWh on the planner view and USD 0.169/kWh on the investor view. This tariff covers its costs with that demand held.");
    // neither figure moves: the card's on both views, the verdict's on the planner's
    expect(views(html, "summary-cost-tariff")).toEqual(["Planner: 0.741 USD/kWh", "Investor: 1.39 USD/kWh"]);
    // one design tariff on both views is said once; a run that stores none has no hover
    const one = render(studyOf({ planner: lensBlocks({ ...PLANNER, design: 0.1039 }), investor: lensBlocks({ ...INVESTOR, design: 0.1039 }) }));
    expect(one).toContain('title="The saved design is sized for the households and use at USD 0.104/kWh. This tariff');
    expect(render(both)).toContain('<p data-testid="summary-cost-basis">With demand held at the saved design. The line above');
    // no verdict to compare with: no label and no "line above"
    const none = render(studyOf({ planner: lensBlocks({ ...PLANNER, verdict: {} }), investor: lensBlocks({ ...INVESTOR, verdict: {} }) }));
    expect(none).not.toContain("summary-basis");
    expect(plain(none)).toContain("A completed verdict is not available for this study.");
    expect(plain(none)).toContain("With demand held at the saved design. This is not a prediction");
  });

  it("shows the one view a run saved before both lenses holds, with no column heads", () => {
    const html = render(studyOf({ investor: lensBlocks(INVESTOR) }, "investor"));
    expect(views(html, "summary-connections")).toEqual(["Investor: 1690"]);
    expect(plain(html)).toContain("Investor view · Selected demand case");
    expect(html).not.toContain('class="summary-card-head"><h3 id="summary-alternatives">How do the alternatives compare?</h3><span');
    expect(html).not.toContain("<thead");
    expect(plain(html)).toContain("Where price and uptake meet: no price covers the cost with private capital.");
    // the single view's basis says its rate, as before
    expect(plain(html)).toContain("in present value at 12.06% a year, the grid at the utility's 8% (investor view)".replace("'", "&#x27;"));
  });

  it("downloads the study on the lens last chosen, and says which", () => {
    expect(plain(render(studyOf({ planner: lensBlocks(PLANNER), investor: lensBlocks(INVESTOR) }, "investor")))).toContain("Download the study (PDF, investor view)");
  });

  // C8: after a site change waiting for Run, the run's figures stay, greyed, under one line in the
  // guidance's place
  it("greys the figures under one line after a site change, and only after one", () => {
    const s = studyOf({ planner: lensBlocks(PLANNER), investor: lensBlocks(INVESTOR) });
    const stale = { ...s, pending: [{ id: "twin", label: "Your 4 edits to the twin", page: "community", keys: [] }] } as unknown as Study;
    const html = render(stale);
    expect(html).toContain('class="summary-page stale"');
    expect(plain(html)).toContain("The site has changed since this run: these figures are from before the change. Press Run at the top to update them.");
    expect(plain(html)).not.toContain("Read these estimates with the checks below");
    // the figures stay, the run's own
    expect(views(html, "summary-connections")).toEqual(["Planner: 1690", "Investor: 1690"]);
    // another kind of change waiting for Run is not a site change
    const other = { ...s, pending: [{ id: "offer", label: "The offer", page: "demand", keys: [] }] } as unknown as Study;
    expect(render(other)).not.toContain("summary-stale");
    expect(render(s)).not.toContain("summary-stale");
  });
});
