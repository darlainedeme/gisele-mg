// What block 9 already computes, shown. The local view puts Business's money tiles in the country's
// currency at the year-0 rate with the USD beside, the bundles' gaps sit under The currency, the
// investor sees the average debt cover, the years below the covenant, the loan life cover and the
// equity return, and the cost table names each line imported or local. No number of the run moves;
// the view is this browser's.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({
  api: { verdictCsvUrl: (r: string) => `/api/runs/${r}/verdict.csv`, table: vi.fn() },
  apiHost: "test",
  apiUrl: (p: string) => p,
}));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./pages/maps", () => ({
  usePageMap: () => undefined,
  Legend: () => null,
  SITE_POINTS: {},
  kindPoints: () => [],
  designLayers: () => [],
  designLegend: () => [],
}));

import { BusinessPage, DebtCurrency } from "./pages/Business";
import { BOUGHT, CostTable } from "./pages/Costs";
import { breachLine, localRate, localTile } from "./viewLines";
import { resetViews, setView } from "./views";
import { projectRows } from "./lens";
import { SWAP } from "./fixtures/swap";
import { swapBlocks, type Costed } from "./sizing";
import type { PageProps } from "./App";
import type { RunStatus } from "./types";

type Rec = Record<string, unknown>;
const fx = (name: string) => SWAP[name] as Rec;

const RUN = String(fx("run_id"));
const statusAll = fx("status") as unknown as RunStatus;
const costed = fx("costed") as unknown as Costed;
const outputs: Rec = Object.fromEntries(
  ["block3", "block6", "block6_preview", "block8", "block9", "affordability", "block6_mgpy"].map((s) => [s, fx(s)]),
);

function props(lens: "planner" | "investor", b9: Rec | null = null): PageProps {
  const blocks = swapBlocks(b9 ? { ...outputs, block9: b9 } : outputs, b9 ? null : costed);
  const study = {
    site: null,
    runId: RUN,
    status: { ...statusAll, blocks: projectRows(statusAll.blocks, lens) },
    statusAll,
    blocks,
    blockRun: Object.fromEntries(Object.keys(outputs).map((s) => [s, RUN])),
    layers: {},
    lens,
    lenses: ["planner", "investor"],
    swapped: b9 === null,
    lensView: () => ({ blocks, unswapped: outputs, swapped: b9 === null }),
    costedName: `block6_mgpy@${lens}`,
    nameOf: (step: string) => `${step}@${lens}`,
    rerun: async () => undefined,
  };
  return { study, config: {}, bundle: "central", go: () => undefined, setMap: () => undefined } as unknown as PageProps;
}

const render = (Page: (p: PageProps) => unknown, p: PageProps, tab: string) => {
  const P = Page as unknown as (p: PageProps) => JSX.Element;
  return renderToStaticMarkup(<P {...p} tab={tab} />);
};

const memory = new Map<string, string>();
beforeEach(() =>
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (k: string) => memory.get(k) ?? null,
      setItem: (k: string, v: string) => void memory.set(k, v),
      removeItem: (k: string) => void memory.delete(k),
    },
    configurable: true,
  }),
);
afterEach(() => resetViews());

const b9 = (costed as unknown as Rec).block9 as Rec;

describe("the local view's helpers", () => {
  it("convert at the year-0 rate and keep the USD beside", () => {
    const rate = localRate(b9);
    expect(rate).toEqual({ code: "MZN", fx0: 63.82 });
    const m = localTile(3208.75, "USD", 0, rate);
    expect(m.value).toBe(3208.75 * 63.82);
    expect(m.unit).toBe("MZN");
    expect(m.usdLine).toBe("USD 3209 at 63.82 MZN per USD, year 0");
    expect(localTile(0.1255, "USD/kWh", 3, rate)).toMatchObject({ unit: "MZN/kWh", digits: 2 });
    // off, or a run without a rate: the tile as it was
    expect(localTile(3208.75, "USD", 0, null)).toEqual({ value: 3208.75, unit: "USD", digits: 0, usdLine: null });
    expect(localRate({})).toBeNull();
  });

  it("name the years below the minimum cover, 1.3x", () => {
    const at = (years: number[], value = 1.3) => ({
      parameters: { dscr_covenant: { value } },
      metrics: { headline: { covenant_breach_years: years } },
    });
    // AfDB's appraisal forecast, never a lender's covenant
    const words = "1.3x, the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public mini-grid loan discloses its covenant)";
    expect(breachLine(at([]))).toBe(`no year below ${words}`);
    expect(breachLine(at([4]))).toBe(`below ${words}, in year 4`);
    expect(breachLine(at([3, 4, 7]))).toBe(`below ${words}, in years 3, 4 and 7`);
    // another minimum is the run's own check, with no source claimed
    expect(breachLine(at([2], 1.5))).toBe("below 1.5x, the minimum cover this run checks the loan against, in year 2");
    expect(breachLine(at([2], 1.5))).not.toContain("AfDB");
    expect(breachLine({})).toBeNull();
  });
});

describe("Business", () => {
  it("shows the capital gap in meticais with the USD beside only with the local view on", () => {
    const off = render(BusinessPage, props("planner"), "closing-the-gap");
    expect(off).not.toContain("MZN per USD, year 0");
    setView("local", true);
    const on = render(BusinessPage, props("planner"), "closing-the-gap");
    // the detailed sizing's gap, USD 319.44 a connection, and the same at the year-0 rate
    expect(on).toContain("USD 319 at 63.82 MZN per USD, year 0");
    expect(on).toContain(">MZN<");
    expect(on).toContain("20,387");
  });

  it("lists the currency bundles' gaps, the low and high marked as defaults", () => {
    const html = render(BusinessPage, props("planner"), "cash-20-years");
    const table = html.slice(html.indexOf('data-testid="currency-bundles"'));
    expect(table).toContain("documented stress choices");
    expect(table).toContain("not sourced bounds");
    for (const k of ["central", "low", "high"]) expect(table).toContain(`<td>${k} `);
  });

  it("gives the investor the average and loan life cover and the equity return", () => {
    const inv: Rec = {
      ...b9,
      metrics: {
        ...(b9.metrics as Rec),
        headline: {
          ...((b9.metrics as Rec).headline as Rec),
          dscr_min: 1.12,
          dscr_avg: 1.61,
          covenant_breach_years: [3, 4],
          llcr: 1.85,
          equity_irr_real: 0.1121,
        },
      },
    };
    const html = render(BusinessPage, props("investor", inv), "cash-20-years");
    expect(html).toContain("Average debt cover");
    expect(html).toContain("below 1.3x, the minimum in AfDB&#x27;s appraisal of Nigeria&#x27;s programme (a forecast; no public mini-grid loan discloses its covenant), in years 3 and 4");
    expect(html).not.toMatch(/1\.3 covenant|covenant of 1\.3/);
    expect(html).toContain("Loan life cover");
    expect(html).toContain("1.85");
    expect(html).toContain("Equity return, real");
    expect(html).toContain("11%");
  });
});

// Where rates come from is on Settings, Assumptions: the cost table is its own
// component there
const costTable = (p: PageProps) => renderToStaticMarkup(<CostTable study={p.study} go={p.go} />);

describe("Costs", () => {
  it("names every capital line imported, local or not applicable", () => {
    const html = costTable(props("planner"));
    const lines = ((costed as unknown as Rec).block8 as Rec).capex_lines as Rec[];
    const cells = html.match(/data-testid="bought">([^<]*)</g) ?? [];
    expect(cells.length).toBe(lines.length);
    expect(cells.map((c) => c.split(">")[1].replace("<", ""))).toEqual(lines.map((l) => BOUGHT[String(l.bought)]));
    expect(html).toContain("<th>Bought</th>");
  });

  it("tags a line the user flipped imported or local with U", () => {
    const c = structuredClone(costed) as unknown as Rec;
    const lines = (c.block8 as Rec).capex_lines as Rec[];
    lines[0].bought_tag = "user";
    const blocks = swapBlocks(outputs, c as unknown as Costed);
    const p = props("planner");
    const study = {
      ...(p.study as unknown as Rec),
      blocks,
      lensView: () => ({ blocks, unswapped: outputs, swapped: true }),
    };
    const html = costTable({ ...p, study } as unknown as PageProps);
    const cells = html.match(/data-testid="bought">[\s\S]*?<\/td>/g) ?? [];
    expect(cells.length).toBe(lines.length);
    expect(cells.filter((x) => x.includes('class="tag user"')).length).toBe(1);
    expect(cells[0]).toContain('class="tag user"');
  });
});

describe("the debt's currency on Closing the gap", () => {
  it("shows nothing at hard, and what was asked, used and why otherwise", () => {
    expect(renderToStaticMarkup(<DebtCurrency rec={undefined} />)).toBe("");
    const refused = renderToStaticMarkup(
      <DebtCurrency rec={{ asked: "local", used: "hard", rate_real: 0.08, hard_rate_real: 0.08, note: "local-currency debt refused: the country table has no local lending rate for MOZ; the debt stays in hard currency" }} />,
    );
    expect(refused).toContain("local currency, at the local lending rate");
    expect(refused).toContain("hard currency (USD)");
    expect(refused).toContain("refused");
    expect(refused).toContain('class="tag user"');
    const hedged = renderToStaticMarkup(
      <DebtCurrency rec={{ asked: "hard_hedged", used: "hard_hedged", rate_real: 0.13, hard_rate_real: 0.08, hedge_cost_points: 0.05, legacy_hedge_toggle: "ignored: the debt currency switch sets the debt's currency and rate", note: "" }} />,
    );
    expect(hedged).toContain("13.00%");
    expect(hedged).toContain("5.00%");
    expect(hedged).toContain("ignored");
  });
});

