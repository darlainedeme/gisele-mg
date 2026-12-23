import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null }));

import { SummaryPage } from "./Summary";
import { comparisonBasis, finite, sensitivityDrivers, summaryBlocks, summaryGrid, summarySizing, topRisks } from "./summaryData";
import { evidenceKey, rememberSummaryEvidence, summaryEvidence } from "../summaryEvidence";
import { PAGE_DEF, sequence } from "../pagedefs";
import { pageHash, parseHash } from "../route";
import { pageTariff } from "../drawnAt";
import type { PageProps } from "../App";
import type { Study } from "../study";
import type { FieldItem, FieldPlan, RiskRegister, RiskRow } from "../types";

const value = (value: number | null, status = "computed") => ({ value, status, tag: "default", sources: [], unit: "kWp", note: null });
const affordable = { status: "fixed_point", fixed_point: { tariff_usd_kwh: 0.5 }, at_affordable: { tariff_usd_kwh: 0.12, connections_year5: 42, subsidy_pv_per_connection_usd: 900 } };
function studyOf(lens = "planner", runId = "r_summary"): Study {
  const blocks = {
    affordability: affordable,
    block9: { status: "computed", tariffs: { cost_reflective: { tariff_usd_kwh: 0.55 } },
      grid_comparison: { headline_distance: "current", distances: [
        { key: "gridfinder", km: 2, grid_per_connection_usd: 20 },
        { key: "current", km: 10, grid_per_connection_usd: 5000 },
      ], options: { minigrid: { per_connection_usd: 2000 }, shs: { per_household_usd: 300 } } },
      tornado: [{ parameter: "tariff", swing_npv_usd: 2 }, { parameter: "capex", swing_npv_usd: 10 }],
    },
    block6: { status: "computed", sizes: { pv_kwp: value(30), battery_kwh_usable: { ...value(60), unit: "kWh" }, genset_kw: value(0) } },
  };
  return {
    runId, lens, lenses: ["planner", "investor"], blocks, swapped: false,
    blockRun: Object.fromEntries(Object.keys(blocks).map(k => [k, runId])),
    status: { run: { status: "done" }, blocks: [{ block: "block9", status: "done", output_sha256: "one", finished_at: "today" }] },
    lensView: () => ({ blocks, unswapped: blocks, swapped: false, blockRun: Object.fromEntries(Object.keys(blocks).map(k => [k, runId])) }),
  } as unknown as Study;
}
const render = (study = studyOf()) => renderToStaticMarkup(<SummaryPage {...({ study, bundle: "central", setMap: vi.fn() } as unknown as PageProps)} />);
const risk = (id: string, level: RiskRow["level"]): RiskRow => ({ id, item: id, level, evidence: "Survey evidence", value_tag: "proxy" } as RiskRow);

describe("Summary uses the existing study without changing its answers", () => {
  it("shows four linked answers; a study from before the grant shows the shortfall under its label", () => {
    const html = render();
    expect(html.match(/<article[ >]/g)).toHaveLength(4);
    for (const t of ["42", "900", "0.55", "30", "60", "5000"]) expect(html).toContain(t);
    expect(html).toContain("The present value of the tariff shortfall on billed sales, per year-5 connection.");
    expect(html).toContain("· Computed before the grant headline; a new run gives the grant per connection.");
    expect(html).not.toContain("Grant per connection is not available yet");
    expect(html).toContain("saved field-plan rankings");
    expect(html).not.toContain("Most sensitive to capital cost");
    expect(html).not.toContain("<details");
    expect(html).toContain('href="#/demand/who-connects/r_summary"');
    expect(html).toContain('href="#/supply/sizes/r_summary"');
    expect(pageTariff(studyOf(), "summary")).toMatchObject({ kind: "several" });
  });

  it("asks three questions in plain English, and names the system", () => {
    const heads = [...render().matchAll(/<h3>([^<]+)<\/h3>/g)].map((m) => m[1]).slice(0, 4);
    expect(heads).toEqual([
      "How many households connect at an affordable price?",
      "What support is needed if households pay what they can afford?",
      "What tariff would cover all costs?",
      "What system supplies the power?",
    ]);
  });

  it("heads with the grant per connection, the tariff shortfall beside it", () => {
    const s = studyOf();
    const aff = { ...affordable, at_affordable: { ...affordable.at_affordable, grant_per_connection_usd: 777.29, subsidy_pv_per_connection_usd: 817.68 } };
    s.blocks.affordability = aff as never;
    (s as unknown as { lensView: () => unknown }).lensView = () => ({ blocks: s.blocks, unswapped: s.blocks, swapped: false, blockRun: s.blockRun });
    const html = render(s);
    expect(html).toContain("777");
    // the shortfall on each view, in the order of the chart's bars
    expect(html).toContain("Grant per connection; the present value of the tariff shortfall on billed sales: USD 818 (planner), 818 (investor).");
    expect(html).not.toContain("computed before the grant headline");
    expect(html).not.toMatch(/subsidy index/i);
  });

  it("says the verdict on both views and never treats a missing verdict as never meeting", () => {
    // the planner's and the investor's verdict whatever the lens last chosen labelled with its
    // basis, where price and uptake meet
    for (const lens of ["planner", "investor"]) expect(render(studyOf(lens))).toContain('<span class="summary-basis">Where price and uptake meet:</span> USD 0.5/kWh covers the cost with public money and USD 0.5 with private capital.');
    const s = studyOf();
    s.blocks.affordability = undefined;
    expect(render(s)).toContain("A completed verdict is not available");
    expect(render(s)).not.toContain("do not meet");
  });

  it("never uses another run's retained numbers during a rerun", () => {
    const s = studyOf();
    s.runId = "r_next";
    expect(summaryBlocks(s)).toMatchObject({ affordable: undefined, verdict: undefined, business: undefined, supply: undefined });
    const html = render(s);
    expect(html).not.toContain("5000");
    expect(html).not.toContain("900 <small>");
    expect(html).toContain("Not available");
  });

  it("says what each alternative's figure is: the lens, the rate, the unit, and that it is not the support figure", () => {
    const rates = (minigrid: number, grid: number, lens: string) => ({ grid_comparison: { rates: { minigrid, grid, lens } } });
    const planner = comparisonBasis(rates(0.06, 0.06, "planner"), "planner");
    // the line the card shows, short enough for Summary's one screen at 1440
    expect(planner.text).toBe("Whole cost to build and run each option per connection in year 5, in present value at 6% a year (planner view), before what customers pay: not the support figure above.");
    // the hover says it in full
    expect(planner.hover).toContain("On the planner view, each figure is the whole cost of building and running that option");
    expect(planner.hover).toContain("in present value, discounted at 6% a year in real terms, before anything customers pay.");
    expect(planner.hover).toContain("It is not the support figure above, which is what is left to cover after what households pay.");
    expect(planner.hover).toContain("The solar home system is per household, not per connection.");
    const investor = comparisonBasis(rates(0.12064, 0.08, "investor"), "investor");
    expect(investor.text).toContain("in present value at 12.06% a year, the grid at the utility's 8% (investor view)");
    expect(investor.hover).toContain("at 12.06% a year in real terms for the mini-grid and the solar home system, and at the utility's 8% for the grid");
    // a run without stored rates says what the figure is, and names no rate it does not hold
    const none = comparisonBasis({}, "planner");
    expect(none.text).not.toMatch(/%/);
    expect(none.hover).not.toContain("discounted");
    const html = render();
    expect(html).toContain("This study&#x27;s mini-grid");
    expect(html).toContain("Mapped grid, 10 km from site");
    expect(html).toContain("Per household; proxy kit, service unconfirmed");
    expect(html).toContain("2000");
  });

  it("selects the named grid layer, with no fallback to an unrelated first row", () => {
    const s = studyOf();
    expect(summaryGrid(s.blocks.block9)?.grid_per_connection_usd).toBe(5000);
    expect(summaryGrid({ grid_comparison: { headline_distance: "missing", distances: [{ key: "current" }] } })).toBeNull();
  });

  it("rejects unavailable and non-finite values, retains zero and uses only completed sizing", () => {
    expect(finite(value(99, "unavailable"))).toBeNull();
    expect(finite(Infinity)).toBeNull();
    expect(finite(NaN)).toBeNull();
    expect(finite(0)).toBe(0);
    expect(summarySizing({ status: "failed", sizes: { pv_kwp: value(30) } })).toEqual([]);
    expect(summarySizing(studyOf().blocks.block6).map(s => s.value)).toEqual([30, 60]);
  });

  it("separates referrals and unknown risk from assessed severity, with stable ties", () => {
    const rows = [risk("review", "review"), risk("medium1", "medium"), risk("low", "low"), risk("high", "high"), risk("field", "field"), risk("unknown", "not_assessed"), risk("medium2", "medium")];
    expect(topRisks(rows).map(r => r.id)).toEqual(["high", "medium1", "medium2"]);
    expect(rows[0].id).toBe("review");
  });

  it("reuses a viewed register only for the same run, lens and result revision", () => {
    const s = studyOf("planner", "r_evidence");
    const risks = { rows: [risk("Currency exposure", "medium"), risk("Land tenure", "field")] } as RiskRegister;
    rememberSummaryEvidence(evidenceKey(s), { risks });
    expect(summaryEvidence(s).risks).toBe(risks);
    expect(render(s)).toContain("Currency exposure");
    expect(render(s)).toContain("1 other items need field checks");
    expect(summaryEvidence({ ...s, lens: "investor" })).toEqual({});
    // Loading the already-finished detailed result does not change its identity.
    expect(summaryEvidence({ ...s, swapped: true }).risks).toBe(risks);
    expect(summaryEvidence(studyOf("planner", "r_other"))).toEqual({});
    s.status!.blocks[0].output_sha256 = "two";
    expect(summaryEvidence(s)).toEqual({});
    s.status!.run.status = "running";
    expect(evidenceKey(s)).toBeNull();
  });

  it("preserves the field plan's rank, excludes prerequisites and dropped checks, and never recalculates scores", () => {
    const item = (parameter: string, rank: number, extra = {}) => ({ parameter, rank, score: 10, prerequisite: false, dropped: false, ...extra } as FieldItem);
    const items = [item("capex", 3), item("tariff", 2), item("demand", 1, { prerequisite: true }),
      item("connections", 4, { dropped: true }), item("capex", 5), item("opex", 6, { score: null }), item("wacc", 7)];
    expect(sensitivityDrivers(items)).toEqual(["tariff", "capex", "wacc"]);
    const s = studyOf("planner", "r_ranked");
    rememberSummaryEvidence(evidenceKey(s), { fieldPlan: { items } as FieldPlan });
    expect(render(s)).toContain("the tariff, capital cost, cost of capital");
    expect(render(s)).toContain("existing order of checks");
    expect(summaryEvidence({ ...s, lens: "investor" }).fieldPlan).toBeUndefined();
  });

  it("shows honest placeholders on direct entry and an empty state without a study", () => {
    const html = render(studyOf("planner", "r_fresh"));
    expect(html).toContain("No risk ranking is available on this visit");
    expect(html).toContain("lower and upper complete system cases");
    expect(html).not.toMatch(/NaN|Infinity/);
    const empty = render({ ...studyOf(), runId: null });
    expect(empty).toContain("Choose a study");
    expect(empty).not.toContain("summary-download");
  });

  it("sits above Site as one full-width screen with a stable address", () => {
    expect(PAGE_DEF.summary.n).toBeNull();
    expect(PAGE_DEF.summary.wide).toBe(true);
    expect(sequence(false).slice(0, 2).map(t => t.page)).toEqual(["summary", "site"]);
    expect(parseHash(pageHash("summary", null, "r_1"))).toMatchObject({ page: "summary", run: "r_1" });
  });
});
