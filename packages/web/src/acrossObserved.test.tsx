import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({
  api: {
    acrossScheduleUrl: (lens: string, batches: string[] = []) =>
      `/api/across/schedule.csv?lens=${lens}${batches.length ? `&batches=${batches.join(",")}` : ""}`,
  },
  apiHost: "test",
  apiUrl: (p: string) => p,
}));

import { COVERAGE_READS, POOLED, batchesOf, observedText } from "./across";
import { AcrossView } from "./pages/PortfolioAcross";
import type { AcrossCountry, AcrossLensFigures, AcrossStep, AcrossView as View } from "./types";

const step = (iso3: string, batch_id: string, n: number, subsidy: number, connections: number, from: number, cum: number, site_id: string | null, repeat_of: number | null = null): AcrossStep => ({
  iso3, batch_id, n, name: `synthetic ${batch_id.slice(-1).toUpperCase()}${n}`, run_id: `r_${batch_id}_${n}`,
  site_id, repeat_of, subsidy, connections, stored: connections, need: subsidy * connections,
  from, to: from + connections, cum_need: cum + subsidy * connections,
});

const figures = (lens: "planner" | "investor", connections: number, need: number, observations: number): AcrossLensFigures => ({
  lens, sites: observations, p10: null, p50: null, p90: null, clear: null, not: null, judged: null, share: null,
  connections, paid_usd: need, surplus_usd: 0, surplus_sites: 0, need_signed_usd: need, observations, repeats: 0, unidentified: 0,
});

const country = (iso3: string, batch_id: string, curve: AcrossStep[]): AcrossCountry => {
  const connections = curve.reduce((a, s) => a + s.connections, 0);
  const need = curve.reduce((a, s) => a + s.need, 0);
  return {
    iso3, name: iso3 === "MOZ" ? "Mozambique" : "Uganda", batch_id, sites: curve.length, done: curve.length, failed: 0, deliberate_failures: 0,
    threshold: { key: "block13.clear_threshold_usd_per_connection", value: null, unit: "USD per connection", tag: "default", basis: "synthetic", label: "no threshold on record" },
    lenses: { planner: figures("planner", connections, need, curve.length), investor: figures("investor", connections, need, curve.length) },
    flips: { pair: ["planner", "investor"], sites: curve.length, rank_correlation: null, rank_correlation_method: "Spearman, ties at their mean rank", clear: null, lost: null, gained: null, lost_sites: [], gained_sites: [] },
    coverage: { inputs: [], lacks: [], line: `${iso3 === "MOZ" ? "Mozambique" : "Uganda"}: every Mozambique-only input on record` },
    curve,
  };
};

// A at USD 100 (10 connections) and 300 (5), B at 200 (20) and A's first site read again at 120
const A = [step("MOZ", "b_test_a", 1, 100, 10, 0, 0, "s_one"), step("MOZ", "b_test_a", 2, 300, 5, 10, 1000, "s_two")];
const B = [step("MOZ", "b_test_b", 1, 120, 10, 0, 0, "s_one"), step("MOZ", "b_test_b", 2, 200, 20, 10, 1200, "s_three")];
const pool = [
  step("MOZ", "b_test_a", 1, 100, 10, 0, 0, "s_one"),
  step("MOZ", "b_test_b", 1, 120, 10, 10, 1000, "s_one", 1),
  step("MOZ", "b_test_b", 2, 200, 20, 20, 2200, "s_three"),
  step("MOZ", "b_test_a", 2, 300, 5, 40, 6200, "s_two"),
];
const view: View = {
  version: 1, lens: "planner", key: "subsidy_at_affordable_usd@planner",
  key_label: "subsidy per connection at the site's affordable tariff, present value",
  pair: ["planner", "investor"],
  countries: [country("MOZ", "b_test_a", A), country("MOZ", "b_test_b", B)],
  pooled: { label: "pooled: the countries' sites in one order, each ranked within its own country", curve: pool, connections: 45, paid_usd: 7700, surplus_usd: 0, surplus_sites: 0, need_signed_usd: 7700, observations: 4, repeats: 1, unidentified: 0 },
  need_rule: { rule: "signed", beside: "beside", tag: "default", basis: "a programme rule" },
  references: [],
  scenarios_note: "synthetic",
};
const unescape = (s: string) => s.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, '"');
const html = (pick: string) => unescape(renderToStaticMarkup(<AcrossView view={view} pick={pick} scheduleUrl={`/api/across/schedule.csv?lens=planner&batches=${batchesOf(view).join(",")}`} />));

describe("the download names the batches the page shows", () => {
  it("lists the shown batches in the page's order", () => {
    expect(batchesOf(view)).toEqual(["b_test_a", "b_test_b"]);
    expect(batchesOf({ ...view, countries: [...view.countries, { ...view.countries[0], batch_id: null }] })).toEqual(["b_test_a", "b_test_b"]);
  });

  it("pins the pooled schedule's link to them", () => {
    expect(html(POOLED)).toContain('<a href="/api/across/schedule.csv?lens=planner&batches=b_test_a,b_test_b" download="" data-testid="across-schedule">');
  });

  it("builds the pinned URL with the lens and the ids", async () => {
    vi.stubGlobal("window", { location: { origin: "http://gisele.test", href: "http://gisele.test/" } });
    const real = await vi.importActual<typeof import("./api")>("./api");
    const url = new URL(real.api.acrossScheduleUrl("investor", ["b_20261101000001_uga", "b_20261101000002_nga"]));
    expect(url.pathname).toBe("/api/across/schedule.csv");
    expect(url.searchParams.get("lens")).toBe("investor");
    expect(url.searchParams.get("batches")).toBe("b_20261101000001_uga,b_20261101000002_nga");
    expect(new URL(real.api.acrossScheduleUrl("planner")).search).toBe("?lens=planner");
    vi.unstubAllGlobals();
  });
});

describe("a site read twice is a scenario observation", () => {
  it("says what the pooled totals count, under them", () => {
    const markup = html(POOLED);
    const line = /data-testid="across-observed">(.*?)<\/p>/.exec(markup)![1];
    expect(line).toBe("4 site observations: 1 repeats a site already on the curve (the same area read again, a paler bar). The totals count scenario observations, not unique settlements or customers.");
    expect(markup.indexOf('data-testid="across-observed"')).toBeGreaterThan(markup.indexOf('data-testid="across-totals"'));
  });

  it("draws the repeat paler and names it in its title", () => {
    const svg = /<svg[^>]*data-testid="across-curve"[^>]*>(.*?)<\/svg>/.exec(html(POOLED))![1];
    const bars = [...svg.matchAll(/<rect [^>]*style="([^"]*)"[^>]*><title>(.*?)<\/title>/g)];
    expect(bars).toHaveLength(4);
    expect(bars.map((b) => b[1].includes("fill-opacity:0.4"))).toEqual([false, true, false, false]);
    expect(bars[1][2]).toContain(", a repeat of the site at rank 1: a scenario observation");
    expect(bars.filter((b) => b[2].includes("repeat"))).toHaveLength(1);
  });

  it("reads each site once where no area repeats", () => {
    const line = /data-testid="across-observed">(.*?)<\/p>/.exec(html("b_test_a"))![1];
    expect(line).toBe("2 sites, each once by its area's identity.");
  });

  it("says when a site's identity is missing, and says nothing for an older answer", () => {
    expect(observedText({ observations: 3, repeats: 0, unidentified: 3 })).toBe(
      "3 site observations: 3 carry no site identity, so a repeat among them can't be ruled out. The totals count scenario observations, not unique settlements or customers.",
    );
    expect(observedText({ observations: 1, repeats: 0, unidentified: 0 })).toBe("1 site, each once by its area's identity.");
    expect(observedText({ observations: 0, repeats: 0, unidentified: 0 })).toBe("No sites on this curve.");
    expect(observedText({})).toBeNull();
  });

  it("names a repeat inside a country's own batch in its sites cell", () => {
    const twice = { ...view.countries[0], lenses: { ...view.countries[0].lenses, planner: { ...view.countries[0].lenses.planner, repeats: 1 } } };
    const markup = unescape(renderToStaticMarkup(<AcrossView view={{ ...view, countries: [twice, view.countries[1]] }} pick={POOLED} scheduleUrl="" />));
    expect(markup).toContain("2 done of 2, 0 failed, 1 repeated");
    expect(html(POOLED)).not.toContain("repeated");
  });
});

describe("the coverage lines", () => {
  it("say they read today's catalogue, inside the countries' block", () => {
    const markup = html(POOLED);
    expect(markup).toContain(`<p class="note" data-testid="across-coverage-reads">${COVERAGE_READS}</p>`);
    expect(markup.indexOf('data-testid="across-coverage-reads"')).toBeGreaterThan(markup.indexOf('data-testid="across-coverage"'));
    expect(markup.indexOf('data-testid="across-coverage-reads"')).toBeLessThan(markup.indexOf('data-testid="across-pick"'));
    expect(COVERAGE_READS).toBe("Coverage reads today's catalogue, not the inputs an older stored batch used. A household size counted as on record can be the country table's default (D), not a measured size.");
  });
});
