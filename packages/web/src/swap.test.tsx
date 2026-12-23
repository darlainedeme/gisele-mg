// One sizing per page: once MicroGridsPy's re-cost of the verdict's point lands, every number on
// the supply, costs and business pages comes from it. The test renders the pages from the
// example village's outputs with the preview's poisoned: every number replaced by a sentinel, every
// digit in its words too. MicroGridsPy's re-cost and its step's output (the banner's both values,
// by design) are real. After the swap no sentinel may appear; a control render without the swap
// shows it, so the test would see a leak.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({
  api: { verdictCsvUrl: (r: string) => `/api/runs/${r}/verdict.csv`, table: vi.fn() },
  apiHost: "test",
  apiUrl: (p: string) => p,
}));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
// the real map helpers, with the hook and the legends stubbed: Costs' asset map draws through
// `lines` and `points`, and a page that adds a helper needs no change here
vi.mock("./pages/maps", async (original) => ({
  ...(await original<typeof import("./pages/maps")>()),
  usePageMap: () => undefined,
  Legend: () => null,
  SITE_POINTS: {},
  kindPoints: () => [],
  designLayers: () => [],
  designLegend: () => [],
}));

import { ANNUAL, BusinessPage, SubsidyCurve } from "./pages/Business";
import { CostsPage } from "./pages/Costs";
import { SupplyPage } from "./pages/Supply";
import { WindSizing } from "./pages/windSizing";
import { SWAP } from "./fixtures/swap";
import { fmt } from "./components/Num";
import { projectRows } from "./lens";
import { COSTED_ANNUAL, swapBlocks, type Costed } from "./sizing";
import { PAGE_DEF, type MainPage } from "./pagedefs";
import type { PageProps } from "./App";
import type { RunStatus } from "./types";

type Rec = Record<string, unknown>;
const fx = (name: string) => SWAP[name] as Rec;

const SENTINEL = 13579000000;
const MARK = "13579";

type Keep = (path: string[]) => boolean;

function poison(x: unknown, keep: Keep, path: string[] = []): unknown {
  if (typeof x === "number") return keep(path) ? x : SENTINEL;
  if (typeof x === "string") return keep(path) ? x : x.replace(/\d+(\.\d+)?/g, String(SENTINEL));
  if (Array.isArray(x)) return x.map((v) => poison(v, keep, [...path, "[]"]));
  if (x && typeof x === "object") {
    return Object.fromEntries(Object.entries(x as Rec).map(([k, v]) => [k, poison(v, keep, [...path, k])]));
  }
  return x;
}

// the loop's own facts, which both sizings share: its outcome and words (with no cost
// figure since the source fix), the verdict's tariff and kind, the ceiling, the offer,
// the search's range and its parameters; every figure of its points and passes is the
// preview's and is poisoned
const LOOP_FACTS = [
  "site_id",
  "mode",
  "status",
  "reason",
  "message",
  "verdict",
  "statement",
  "rule",
  "notes",
  "ceiling_usd_kwh",
  "ceiling_basis",
  "parameters",
  "infeasible",
  "code_version",
  "verdict_supply.kind",
  "verdict_supply.tariff_usd_kwh",
  "verdict_supply.rule",
  "verdict_supply.on",
  "at_offer.tariff_usd_kwh",
  "at_affordable.tariff_usd_kwh",
  "fixed_point.tariff_usd_kwh",
  "least_gap.tariff_usd_kwh",
  "least_gap.searched_usd_kwh",
  "least_gap.interior",
  "least_gap.rule",
  "least_subsidy.tariff_usd_kwh",
  "least_subsidy.searched_usd_kwh",
  "least_subsidy.rule",
  "least_subsidy.bound_usd_kwh",
  "least_subsidy.bound_basis",
  "least_subsidy.unbounded.tariff_usd_kwh",
  "least_subsidy.unbounded.where",
  "least_subsidy.unbounded.end",
].map((k) => k.split("."));
const loopFact: Keep = (path) => LOOP_FACTS.some((ks) => ks.every((seg, i) => path[i] === seg));
const nothing: Keep = () => false;

const RUN = String(fx("run_id"));
const LENS = "planner";
const statusAll = fx("status") as unknown as RunStatus;
const status = { ...statusAll, blocks: projectRows(statusAll.blocks, LENS) };
const costed: Costed = fx("costed") as unknown as Costed;
const preview: Rec = {
  block3: fx("block3"),
  block6: poison(fx("block6"), nothing),
  block6_preview: poison(fx("block6_preview"), nothing),
  block8: poison(fx("block8"), nothing),
  block9: poison(fx("block9"), nothing),
  affordability: poison(fx("affordability"), loopFact),
  block6_mgpy: fx("block6_mgpy"),
};
const STEPS = ["block3", "block6", "block6_preview", "block8", "block9", "affordability", "block6_mgpy"];

// the same run with one valley in the search: its smallest subsidy at the offer, with a curve, the flags and the statement the loop writes; the preview's figures poisoned like the rest,
// MicroGridsPy's step naming the same kind
function asLeastSubsidy(aff: Rec): Rec {
  const lg = (aff.least_gap ?? aff.least_subsidy) as Rec;
  const t = Number(lg.tariff_usd_kwh);
  const row = (x: number, s: number, from: string) => ({
    tariff_usd_kwh: x,
    subsidy_pv_per_connection_usd: s,
    gap_usd_kwh: 1.2,
    cost_reflective_usd_kwh: x + 1.2,
    connection_share_p50: 0.5,
    connections_year5: 150,
    counted: true,
    from,
  });
  const facts = { stable: true, end: null, flat: false, near_usd_kwh: [t, 1.4], tie_share: 0.1 };
  const { least_gap: _gap, least_subsidy: _subsidy, ...rest } = aff;
  return {
    ...rest,
    verdict_supply: { ...(aff.verdict_supply as Rec), kind: "least_subsidy", rule: "the tariff with the smallest subsidy is the offer" },
    statement: { id: "least_subsidy", where: "offer", tariff_usd_kwh: t, second_usd_kwh: null, passes: null, ...facts },
    least_subsidy: {
      tariff_usd_kwh: t,
      subsidy_pv_per_connection_usd: 1500,
      gap_usd_kwh: lg.gap_usd_kwh,
      cost_reflective_usd_kwh: lg.cost_reflective_usd_kwh,
      subsidy_loop_usd: 1480,
      gap_loop_usd_kwh: lg.gap_loop_usd_kwh,
      searched_usd_kwh: [0.01, 1.5],
      second: null,
      minima: [{ tariff_usd_kwh: t, subsidy_pv_per_connection_usd: 1480, gap_usd_kwh: 1.2 }],
      curve: [row(0.01, 1900, "grid"), row(t, 1480, "offer"), row(1.4, 1560, "golden"), row(1.5, 2400, "grid")],
      rule: "the subsidy per connection",
      at: lg.at,
      scan: lg.scan,
      ...facts,
    },
  };
}
const mgpyLS = fx("block6_mgpy");
const previewLS: Rec = {
  ...preview,
  affordability: poison(asLeastSubsidy(fx("affordability")), loopFact),
  block6_mgpy: { ...mgpyLS, verdict: { ...(mgpyLS.verdict as Rec), kind: "least_subsidy" } },
};

// with the affordable tariff as the headline's bound and the whole range's smallest beside it: the
// second line's figures are the preview's, so they leave with it
function asBounded(aff: Rec): Rec {
  const ls = asLeastSubsidy(aff);
  const t = Number((ls.least_subsidy as Rec).tariff_usd_kwh);
  const unbounded = { where: "ceiling", tariff_usd_kwh: 1.5, end: "ceiling", flat: false, near_usd_kwh: [1.4, 1.5] };
  return {
    ...ls,
    statement: { ...(ls.statement as Rec), where: "offer", bound_usd_kwh: 1.3, unbounded },
    least_subsidy: {
      ...(ls.least_subsidy as Rec),
      bound_usd_kwh: 1.3,
      bound_basis: `at or below USD 1.300/kWh, the affordable tariff, above the offer at USD ${t}`,
      unbounded: { ...unbounded, subsidy_pv_per_connection_usd: 222.5, gap_usd_kwh: 0.3, connection_share_p50: 0.4 },
    },
  };
}
const previewBounded: Rec = { ...previewLS, affordability: poison(asBounded(fx("affordability")), loopFact) };

function study(swapped: boolean, outputs: Rec = preview, c: Costed = costed): PageProps["study"] {
  const blocks = swapBlocks(outputs, swapped ? c : null);
  return {
    site: null,
    runId: RUN,
    status,
    statusAll,
    blocks,
    blockRun: Object.fromEntries(STEPS.map((s) => [s, RUN])),
    layers: {},
    lens: LENS,
    lenses: ["planner", "investor"],
    swapped,
    // both lenses read as this one: the business model's two by three
    lensView: () => ({ blocks, unswapped: outputs, swapped }),
    costedName: `block6_mgpy@${LENS}`,
    nameOf: (step: string) => `${step}@${LENS}`,
    rerun: async () => undefined,
  } as unknown as PageProps["study"];
}

// the page each component draws: since interface v3 a page shows one tab at a time, so a
// page here is all its tabs, one after another
const PAGE_OF = new Map<unknown, MainPage>([
  [SupplyPage, "supply"],
  [CostsPage, "costs"],
  [BusinessPage, "business"],
]);

function page(Page: (p: PageProps) => unknown, swapped: boolean, outputs: Rec = preview, c: Costed = costed): string {
  // the year-by-year tables as the page's fetch leaves them: the preview's poisoned
  ANNUAL.set(`${RUN}/block9@${LENS}/annual`, poison(fx("annual"), nothing) as Record<string, (number | string | null)[]>);
  ANNUAL.set(`${RUN}/block6_mgpy@${LENS}/${COSTED_ANNUAL}`, fx("costed_annual") as Record<string, (number | string | null)[]>);
  const props = { study: study(swapped, outputs, c), config: {}, bundle: "central", go: () => undefined, setMap: () => undefined } as unknown as PageProps;
  const P = Page as unknown as (p: PageProps) => JSX.Element;
  return PAGE_DEF[PAGE_OF.get(Page)!].tabs
    .map((t) => renderToStaticMarkup(<P {...props} tab={t.slug} />))
    .join("")
    .replace(/,/g, "");
}

/** The page without the two by three's first column: the affordable tariff's figures, the quick
 * sizing's on a preview run since MicroGridsPy sizes only the verdict's point, the one exception
 * to one sizing per page, each marked data-col="affordable". */
function withoutAffordable(html: string): { rest: string; cells: string[] } {
  const cells: string[] = [];
  let rest = html;
  for (;;) {
    const at = rest.indexOf('data-col="affordable"');
    if (at < 0) return { rest, cells };
    const start = rest.lastIndexOf("<div", at);
    let depth = 0;
    let i = start;
    for (;;) {
      const open = rest.indexOf("<div", i + 1);
      const close = rest.indexOf("</div>", i + 1);
      if (open !== -1 && open < close) {
        depth += 1;
        i = open;
      } else {
        if (depth === 0) {
          cells.push(rest.slice(start, close + 6));
          rest = rest.slice(0, start) + rest.slice(close + 6);
          break;
        }
        depth -= 1;
        i = close;
      }
    }
  }
}

const PAGES: [string, (p: PageProps) => unknown][] = [
  ["supply", SupplyPage],
  ["costs", CostsPage],
  ["business", BusinessPage],
];

describe("after MicroGridsPy's swap every number on a page comes from one sizing", () => {
  it.each(PAGES)("the %s page shows no preview-only value", (_, Page) => {
    const { rest, cells } = withoutAffordable(page(Page, true));
    // Supply's one line that names the grant's own plant beside the page's, the quick sizing's on purpose
    const html = rest.replace(/<p class="note" data-testid="grant-plant"[\s\S]*?<\/p>/, "");
    const at = html.indexOf(MARK);
    expect(at, at < 0 ? "" : html.slice(Math.max(0, at - 300), at + 100)).toBe(-1);
    // and it shows MicroGridsPy's sizing, tagged so, no preview tag left
    expect(html).toContain('data-engine="MicroGridsPy"');
    expect(html).not.toContain('data-engine="preview"');
    // the business model's affordable column says it is the preview's
    if (Page === BusinessPage) {
      expect(cells.filter((c) => c.includes('class="cell"'))).toHaveLength(2);
      // a figure there is tagged with the preview's engine; the synthetic run has none yet
      for (const c of cells.filter((cell) => cell.includes('class="cell"'))) {
        expect(c.includes(">not yet<") || c.includes('data-engine="preview"')).toBe(true);
      }
    } else expect(cells).toEqual([]);
  });

  it.each(PAGES)("the %s page without the swap reads the (poisoned) preview", (_, Page) => {
    expect(page(Page, false)).toContain(MARK);
  });

  it("the page text re-renders from MicroGridsPy's fields", () => {
    const plain = (x: string) => x.replace(/,/g, "");
    const supply = page(SupplyPage, true);
    const pv = Number((costed.block6.sizes as Record<string, Rec>).pv_kwp.value);
    // Sizes' sources considered: the solar row's size, from the sizing in force
    expect(plain(supply)).toMatch(new RegExp(`data-source="solar"[\\s\\S]{0,300}?>${plain(fmt(pv, 1)).replace(".", "\\.")} kWp</span>`));
    const business = page(BusinessPage, true);
    const gap = Number(((costed.block9.gap as Rec).capital as Rec).per_connection_usd);
    expect(business).toMatch(new RegExp(`Capital gap per connection</div>[\\s\\S]{0,200}?>${plain(fmt(gap, 0))}</span>`));
    // The cost-covering tile reads the detailed sizing at the verdict's point.
    const cr = Number(((costed.block9.tariffs as Rec).cost_reflective as Rec).tariff_usd_kwh);
    expect(business).toMatch(new RegExp(`Cost-reflective at [^<]+</div>[\\s\\S]{0,200}?>${plain(fmt(cr, 3)).replace(".", "\\.")}</span>`));
  });
});

describe("the same with the least-subsidy search's verdict", () => {
  it("the business page shows no preview-only value after the swap, and no curve", () => {
    const html = withoutAffordable(page(BusinessPage, true, previewLS)).rest;
    const at = html.indexOf(MARK);
    expect(at, at < 0 ? "" : html.slice(Math.max(0, at - 300), at + 100)).toBe(-1);
    // the tile reads MicroGridsPy's grant at the verdict's point
    expect(html).toContain("Smallest grant per connection");
    // the curve is the preview's search: it leaves the page with the preview
    expect(html).not.toContain('data-testid="subsidy-curve"');
    // the flag is the loop's own fact, kept
    expect(html).toContain("within 10% from USD 1.286 to 1.400/kWh");
  });

  it("without the swap the page reads the (poisoned) preview, its curve included", () => {
    const html = page(BusinessPage, false, previewLS);
    expect(html).toContain(MARK);
    expect(html).toContain('data-testid="subsidy-curve"');
  });
});

describe("the subsidy curve", () => {
  const row = (t: number, sub: number, gap: number, from: string) => ({
    tariff_usd_kwh: t,
    grant_per_connection_usd: Math.round(sub * 0.9 * 100) / 100,
    subsidy_pv_per_connection_usd: sub,
    gap_usd_kwh: gap,
    connection_share_p50: 0.45,
    counted: true,
    from,
  });
  const ls = {
    tariff_usd_kwh: 1.42432,
    grant_per_connection_usd: 707.99,
    subsidy_pv_per_connection_usd: 786.66,
    gap_usd_kwh: 0.98987,
    grant_loop_usd: 696.47,
    subsidy_loop_usd: 773.85,
    searched_usd_kwh: [0.01, 1.5],
    end: null,
    flat: false,
    second: null,
    near_usd_kwh: [1.37755, 1.5],
    tie_share: 0.1,
    curve: [
      row(0.01, 1900, 1.8, "grid"),
      row(0.1039, 1808, 1.07, "offer"),
      row(0.7332, 1100, 1.0, "grid"),
      row(1.42432, 773.85, 0.9719, "golden"),
      row(1.5, 778, 0.985, "loop"),
    ],
  };

  it("marks the verdict at its full-year value and says the dots are on representative days", () => {
    const html = renderToStaticMarkup(<SubsidyCurve ls={ls} offered={0.1039} />);
    expect(html).toContain("USD 708, full year");
    expect(html).toContain("USD 0.990, full year");
    expect(html).toContain(
      "The dots are sized on representative days, like the loop&#x27;s passes; the purple point is the verdict sized again on the full year, the tile&#x27;s figure: USD 708 against USD 696 on representative days at USD 1.424/kWh.",
    );
    expect(html).toContain("One valley: tariffs from USD 1.378 to 1.500/kWh come within 10% of the smallest.");
    // the grant heads the curve
    expect(html).toContain("The grant against the tariff");
  });

  it("marks the affordable tariff and the smallest without it", () => {
    const bounded = {
      ...ls,
      bound_usd_kwh: 0.5,
      bound_basis: "at or below USD 0.500/kWh, the affordable tariff",
      unbounded: { tariff_usd_kwh: 1.5, grant_per_connection_usd: 700.2, subsidy_pv_per_connection_usd: 778, gap_usd_kwh: 0.985, where: "ceiling" },
    };
    const html = renderToStaticMarkup(<SubsidyCurve ls={bounded} offered={0.1039} />);
    expect(html).toContain("affordable 0.5");
    expect(html).toContain("USD 700 unbounded, full year");
    expect(html).toContain("The headline is the smallest grant at or below USD 0.500/kWh, the affordable tariff.");
    expect(html).toContain("Without that bound it is smallest at USD 1.500/kWh, the top of block 3&#x27;s curve, still falling.");
  });

  it("draws nothing from fewer than two points", () => {
    expect(renderToStaticMarkup(<SubsidyCurve ls={{ ...ls, curve: [] }} offered={0.1039} />)).toBe("");
  });
});

describe("the selected lens's grant leads the verdict", () => {
  const withAt = (at_affordable: Rec): Rec => ({ ...preview, affordability: { ...fx("affordability"), at_affordable } });
  it.each(["planner", "investor"] as const)("leads with the %s grant, then the tariff sentence", (lens) => {
    const saved = {
      planner: withAt({ tariff_usd_kwh: 0.12, connections_year5: 42, grant_per_connection_usd: 777.29, subsidy_pv_per_connection_usd: 817.68 }),
      investor: withAt({ tariff_usd_kwh: 0.12, connections_year5: 42, grant_per_connection_usd: 0, subsidy_pv_per_connection_usd: 126.43 }),
    };
    const view = study(false, saved[lens]);
    const html = renderToStaticMarkup(<BusinessPage
      study={{ ...view, lens, lensView: (l) => study(false, saved[l]).lensView(l) }}
      config={{} as PageProps["config"]} bundle="central" go={() => undefined} setMap={() => undefined} tab="the-verdict"
    />);
    expect(html).toContain(`data-testid="grant-headline">USD ${lens === "planner" ? "777" : "0"} grant per connection`);
    expect(html.indexOf('data-testid="grant-headline"')).toBeLessThan(html.indexOf('data-testid="verdict-tariff"'));
    expect(html).toContain(`on the ${lens} lens.`);
    expect(html).toContain(`USD ${lens === "planner" ? "818" : "126"} per connection is the present value of the tariff shortfall on billed sales`);
    expect(html).toContain(lens === "planner" ? "a grant of USD 777 per connection" : "so no grant is needed at the affordable tariff");
  });
  it("labels the stored shortfall separately for an older study", () => {
    const html = page(BusinessPage, false, withAt({ tariff_usd_kwh: 0.12, connections_year5: 42, subsidy_pv_per_connection_usd: 817.68 }));
    expect(html).toMatch(/data-testid="grant-headline"[^>]*>Grant per connection unavailable/);
    expect(html).toContain("USD 818 per connection is the present value of the tariff shortfall on billed sales at the affordable tariff.");
    expect(html).toContain("This study was saved before the grant was recorded.");
  });
});

describe("the bounded headline after the swap", () => {
  it("keeps the second line's place and flag, and none of its preview figures", () => {
    const html = withoutAffordable(page(BusinessPage, true, previewBounded)).rest;
    const at = html.indexOf(MARK);
    expect(at, at < 0 ? "" : html.slice(Math.max(0, at - 300), at + 100)).toBe(-1);
    expect(html).toContain("Without that bound it is smallest at USD 1.500/kWh the top of block 3&#x27;s curve and still falls there.");
    expect(html).not.toContain("without the affordability bound");
  });

  it("shows the second line's tile and figure on the preview", () => {
    const html = page(BusinessPage, false, previewBounded);
    // the preview's stored records predate the grant: the second line reads the shortfall
    expect(html).toContain("The present value of the tariff shortfall on billed sales without the affordability bound");
  });
});

// A finished wind-on run once MicroGridsPy's re-cost is swapped in. The swapped block 6 keeps block
// 6's wind record in its shape (the default case at the plot, the optimistic case labelled) and
// carries MicroGridsPy's fractional-mix diagnostic beside it, as `mgpy_bridge.as_block6` writes
// them; the page never prints "no wind" beside a wind tile
describe("wind on the swapped Supply page", () => {
  const record = {
    screen: "a fractional-class screen: each class's kW is continuous, not whole turbines",
    firm: "wind counts for none of the power floor",
    curtailment: "the hour's surplus is split between PV and wind",
    mgpy: "MicroGridsPy re-costs the default case's wind beside the preview as one source",
    default: {
      placement: "plot",
      kw: 61.5,
      available_kwh: 150000,
      used_kwh: 120000,
      curtailed_kwh: 30000,
      classes: [{ turbine_class: "20 kW", hub_m: 24, hub_mean_ms: 5.9, capacity_factor: 0.3, kw: 61.5, turbines_equivalent: 3.075 }],
    },
    optimistic: { label: "optimistic case", status: "none", note: "one case, the default" },
  };
  const mgpyWind = {
    carried: true,
    label: "a fractional-mix diagnostic with a rounded procurement allowance",
    classes: [{ turbine_class: "20 kW", rated_kw: 20, preview_kw: 61.5 }],
    mgpy_kw: 51.75,
    largest_class: "20 kW",
    rated_kw: 20,
    max_kw: 100,
    allowance: { status: "feasible", turbines: 3, kw: 60, extra_kw: 8.25, extra_npc_usd: 56679, share_of_npc: 0.0234, counted: false },
    note: "the rounded procurement allowance is shown beside the result and never added to the run's net present cost or block 8's costs",
  };
  const b6 = costed.block6 as Rec;
  const withWind = (wind: Rec, extra: Rec): Costed => ({
    ...costed,
    block6: {
      ...b6,
      sizes: {
        ...(b6.sizes as Rec),
        wind_kw: { ...((b6.sizes as Rec).pv_kwp as Rec), value: 51.75, unit: "kW", note: "MicroGridsPy's fractional mix" },
      },
      wind,
      ...extra,
    },
  });

  // the wind record is Sizes' Wind part since Supply's page pass: the page draws the tile and
  // the part's button, and the part draws the record of the block the page shows
  const windPart = (c: Costed) => renderToStaticMarkup(<WindSizing b={swapBlocks(preview, c).block6} />).replace(/,/g, "");

  it("shows the wind tile, the preview's record and MicroGridsPy's wind, with no contradiction", () => {
    const shown = page(SupplyPage, true, preview, withWind(record, { wind_mgpy: mgpyWind }));
    // the wind row of Sources considered; its part, the record in full, is with working notes on
    expect(shown).toMatch(/data-source="wind"[\s\S]{0,300}?>51\.8 kW<\/span>/);
    expect(shown).not.toContain('data-part="own-wind"');
    const html = windPart(withWind(record, { wind_mgpy: mgpyWind }));
    expect(html).not.toContain("No wind at the plot");
    expect(html).not.toContain("none on this run");
    expect(html).toContain("the default case (provisional): the preview&#x27;s sizing");
    expect(html).toContain("61.5 kW of wind at the plot");
    expect(html).toContain("MicroGridsPy sizes 51.8 kW of the mix");
    expect(html).toContain("Rounded procurement allowance not counted: 3 turbines of the 20 kW class");
    expect(html).toContain("one case the default");
  });

  it("contradicts itself on the old head's shape, the read-back stored under wind (the control)", () => {
    expect(page(SupplyPage, true, preview, withWind(mgpyWind, {}))).toMatch(/data-source="wind"[\s\S]{0,300}?>51\.8 kW<\/span>/);
    const html = windPart(withWind(mgpyWind, {}));
    expect(html).toContain("No wind at the plot");
    expect(html).toContain("none on this run");
  });
});
