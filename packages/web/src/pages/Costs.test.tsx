import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./costMap", () => ({ useCostMap: () => null }));
vi.mock("./sizing", () => ({ pageEngine: () => null, useSizing: () => ({}) }));
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { CostsPage, CostTable } from "./Costs";
import { CostBenchmark, benchmarkData, benchmarkGroups, benchmarkDifference, benchmarkScale, capitalBreakdown, capitalItems } from "./costCharts";
import { toCsv } from "../charts/frame";
import { narrativeValues } from "../narrativeValues";
import { narrativeText } from "../components/Narrative";
import type { PageProps } from "../App";
import type { Study } from "../study";
import type { Rec } from "./common";
import { SWAP } from "../fixtures/swap";

const block8 = SWAP.block8 as any;
const costed = SWAP.costed as any;
const studyOf = (b: Rec) => ({ blocks: { block8: b }, layers: {}, pending: [], stage: vi.fn(), unstage: vi.fn() }) as unknown as Study;
const page = (tab: string, b: Rec = block8) =>
  renderToStaticMarkup(<CostsPage {...({ study: studyOf(b), setMap: vi.fn(), go: vi.fn(), tab } as unknown as PageProps)} />);
const value = (value: number | null, status = "computed") => ({
  status,
  value,
  unit: "USD/connection",
  tag: "default",
  sources: ["cost-catalogue"],
  note: "Equipment rates",
});

describe("Costs presentation from stored outputs", () => {
  it("compares against reported benchmarks, without fabricating local ranks or range midpoints", () => {
    expect(benchmarkDifference(value(120), 100)).toBeCloseTo(20);
    expect(benchmarkDifference(value(80), 100)).toBeCloseTo(-20);
    expect(benchmarkDifference(value(100), 100)).toBe(0);
    for (const reference of [null, 0, -1, Number.NaN, { value: 100, status: "unavailable" }]) expect(benchmarkDifference(value(120), reference)).toBeNull();
    expect(benchmarkDifference(value(100, "unavailable"), 120)).toBeNull();
    const rows = [{ name: "Published mean", value: 100, source: "Study, 2024" }, { name: "Range only", low: 80, high: 140 }];
    const data = benchmarkData("Capital", "USD/connection", value(120), rows);
    expect(data.rows[1][6]).toBeCloseTo(20);
    expect(data.rows[2][6]).toBeNull();
    const html = renderToStaticMarkup(<CostBenchmark title="Capital" unit="USD/connection" own={value(120)} rows={rows} />);
    expect(html).toContain("20% above this reference");
    expect(html).not.toMatch(/percentile|ranked|NaN|Infinity/);
  });
  it("keeps unavailable groups out of the treemap without inventing zero costs", () => {
    expect(
      capitalItems({ network: value(12), soft: value(null), taxes: value(0), site: value(99, "unavailable") }).map((i) => i.value),
    ).toEqual([12, 0]);
    const html = page("capital", { capex: { by_group: { network: value(12), soft: value(null) } } });
    expect(html).toContain("The capital breakdown is not available");
    expect(html).not.toContain('aria-label="Capital by group"');
  });

  it("keeps published means and bounds intact and never substitutes a range midpoint", () => {
    const rows = [
      { name: "Range only", low: 2, high: 8, value: null, source: "Published study" },
      { name: "Mean and range", low: 1, high: 9, value: 4, source: "Another study" },
    ];
    const data = benchmarkData("Capital", "USD/connection", value(null), rows);
    expect(data.rows.map((r) => r.slice(1, 4))).toEqual([
      [null, null, null],
      [null, 2, 8],
      [4, 1, 9],
    ]);
    expect(toCsv(data)).toContain("Range only,,2,8,Published study,");
    const html = renderToStaticMarkup(<CostBenchmark title="Capital" unit="USD/connection" own={value(null)} rows={rows} />);
    expect(html.match(/data-value=""/g)).toHaveLength(1);
    expect(html.match(/data-range=""/g)).toHaveLength(2);
    expect(html).toContain("Not available");
    expect(html).not.toMatch(/NaN|Infinity/);
    expect(benchmarkData("Capital", "USD/connection", value(99, "unavailable"), []).rows[0][1]).toBeNull();
  });

  it("separates metrics and units so costs per kWp and per connection never share a scale", () => {
    expect(benchmarkGroups(block8.benchmarks).map((g) => [g.headline, g.unit, g.rows.length])).toEqual([
      ["cost_per_connection", "USD/connection", 3],
      ["capex_per_kwp", "USD/kWp", 1],
      ["opex_per_customer_month", "USD/connection/month", 2],
    ]);
  });

  it("uses one capital chart, with separate reported groupings and complete labels", () => {
    const groups = { connections: value(22), soft: value(27), taxes: value(6), generation_storage: value(45) };
    const shares = { connections: value(0.4), generation_storage: value(0.6) };
    const before = JSON.stringify({ groups, shares });
    expect(capitalBreakdown(groups, shares, false).items.map((i) => i.value)).toEqual([22, 27, 6, 45]);
    expect(capitalBreakdown(groups, shares, true).items.map((i) => i.value)).toEqual([40, 60]);
    expect(capitalBreakdown(groups, { connections: value(null) }, true).complete).toBe(false);
    const html = page("capital", { capex: { by_group: groups }, shares });
    expect(html.match(/data-testid="chart"/g)).toHaveLength(1);
    expect(html).toContain("With overheads and taxes spread");
    expect(html).toContain("Development and installation: 27%");
    expect(html).toContain("design and engineering");
    expect(html).toContain("community engagement and contingency");
    expect(html).not.toContain("Development and installa…");
    expect(JSON.stringify({ groups, shares })).toBe(before);
  });

  it("bounds every benchmark and range with a labelled axis endpoint", () => {
    const rows = [{ name: "Reference", value: 1500, low: 1200, high: 1800 }];
    const data = benchmarkData("Capital", "USD/connection", value(1948), rows);
    expect(benchmarkScale(data)).toEqual({ max: 2000, marks: [0, 500, 1000, 1500, 2000] });
    const html = renderToStaticMarkup(<CostBenchmark title="Capital" unit="USD/connection" own={value(1948)} rows={rows} />);
    expect(html).toContain("Scale from 0 to 2000 USD/connection");
    expect(html).toContain('class="cost-reference-label">This site</div>');
    for (const v of [0, 0.17, 19.48, 1948, 19480]) {
      const scale = benchmarkScale(benchmarkData("Cost", "USD", value(v), []));
      expect(scale.max).toBeGreaterThanOrEqual(v);
      expect(scale.marks.at(-1)).toBe(scale.max);
    }
  });

  it("preserves the exact capital and running-cost CSV values before and after detailed sizing", () => {
    for (const b of [block8, costed.block8]) {
      const before = JSON.stringify(b);
      const capital = page("capital", b);
      const csvs = [...capital.matchAll(/href="data:text\/csv;charset=utf-8,([^"]+)"/g)].map((m) => decodeURIComponent(m[1]));
      for (const g of Object.values(b.capex.by_group as Record<string, { value: number }>)) expect(csvs[0]).toContain(String(g.value));
      const operating = page("running-costs", b);
      const csv = decodeURIComponent(/href="data:text\/csv;charset=utf-8,([^"]+)"/.exec(operating)![1]);
      b.opex_by_year.forEach((amount: number, year: number) => expect(csv).toContain(`${year},${amount}\n`));
      expect(JSON.stringify(b)).toBe(before);
    }
  });

  it("shows every replacement and tax without a fold, and keeps methods with the rate table", () => {
    const html = page("replacements-and-taxes");
    expect(html).not.toContain("<details");
    for (const r of block8.replacements) expect(html).toContain(r.component);
    expect(html).toContain("Value-added tax (VAT)");
    expect(html).not.toContain("How this is calculated");
    const rates = renderToStaticMarkup(<CostTable study={studyOf(block8)} go={vi.fn()} />);
    expect(rates).toContain("Costing methods and tax references");
    expect(rates).toContain("Law 22/2022");
    expect(rates).toContain("Source: Equipment cost table");
    // each unit cost's tag follows its unit, with a space, on the unit's own line
    const cells = [...rates.matchAll(/<div class="note">([^<]+)(?:<!-- -->)?( ?)<i class="tag/g)];
    expect(cells.length).toBeGreaterThan(0);
    for (const [, unit, space] of cells) expect(`${unit}${space}`).toMatch(/\S\s$/);
    expect(page("replacements-and-taxes", { replacements: [] })).toContain("No replacements are scheduled");
    expect(page("replacements-and-taxes", {})).toContain("replacement schedule is not available");
  });

  it("explains all four tabs from each run and labels the unprovided ranks as planned", () => {
    for (const b of [block8, costed.block8]) {
      for (const tab of ["capital", "against-benchmarks", "running-costs", "replacements-and-taxes"]) {
        const text = narrativeText("costs", tab, narrativeValues(studyOf(b), "costs", tab, "central"), null)!;
        expect(text.shows.length).toBeGreaterThan(30);
        expect(text.change.length).toBeGreaterThan(0);
        expect(text.shows).not.toMatch(/undefined|NaN|\{|ranked|percentile/);
      }
    }
    const html = page("against-benchmarks");
    expect(html).toContain('data-box="Costs.ranks"');
    expect(html).toContain("No local rank is shown");
    const empty = narrativeText(
      "costs",
      "against-benchmarks",
      narrativeValues(studyOf({}), "costs", "against-benchmarks", "central"),
      null,
    )!;
    expect(empty.shows).toBe("");
  });
});
