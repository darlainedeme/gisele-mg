import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { costOfCapitalSentence, lensGapSentence, type LensGap, type LensGapPart } from "./answers";
import { SensitivityChart } from "./pages/businessContent";
import type { LensRow } from "./pages/BusinessGrid";

vi.mock("./api", () => ({ apiUrl: (p: string) => p, api: {} }));

const row = (lens: "planner" | "investor", tariff: number, rate: number, grant: number) =>
  ({ lens, point: { kind: "fixed_point", tariff, subsidy: null }, rate, affordable: { tariff: 0.1255, connections: 320, subsidy: grant } }) as unknown as LensRow;

describe("The lenses' difference on Business", () => {
  it("says how the lenses differ, from each lens's stored figures, naming no share", () => {
    expect(costOfCapitalSentence([row("planner", 0.6132, 0.06, 905.27), row("investor", 1.24118, 0.121, 1048.66)])).toBe(
      "The two lenses differ in the cost of capital, in taxes and in the operator's costs: the cost-covering tariff is USD 0.61 a kWh on the planner lens and USD 1.24 on the investor's, and the grant per connection USD 905 against 1,049.",
    );
    // a lens with no cost-covering tariff, or one lens only: no sentence
    const noPoint = { ...row("investor", 1.3, 0.121, 900), point: { kind: "least_subsidy", tariff: 0.9, subsidy: 10 } } as unknown as LensRow;
    expect(costOfCapitalSentence([row("planner", 0.56, 0.06, 800), noPoint])).toBeNull();
    expect(costOfCapitalSentence([row("planner", 0.56, 0.06, 800)])).toBeNull();
  });
  it("reads the financing rows as not applicable on the planner lens, never as zero bars", () => {
    const rows = [
      { parameter: "capex", range: "P10 to P90", swing_npv_usd: 152340 },
      { parameter: "wacc", range: "-3 to +3 points", swing_npv_usd: 0 },
      { parameter: "cost_of_debt", range: "-2 to +2 points", swing_npv_usd: 0 },
      { parameter: "inflation_differential", range: "0 to 4%", swing_npv_usd: 0 },
      { parameter: "tax_rate", range: "-10 to +10 points", swing_npv_usd: 0 },
    ];
    const planner = renderToStaticMarkup(<SensitivityChart rows={rows} lens="planner" />);
    expect(planner).toContain("Not applicable: the planner uses the public discount rate");
    expect(planner).not.toMatch(/Cost of debt[^<]*: -2 to \+2 points/);
    const investor = renderToStaticMarkup(<SensitivityChart rows={rows} lens="investor" />);
    expect(investor).not.toContain("Not applicable");
  });
});

const part = (id: string, label: string, share: number): LensGapPart => ({ id, label, share, against: share < 0, minor: Math.abs(share) < 0.05 });
const LABELS = {
  rate: "the cost of capital",
  tax: "corporate tax",
  vat_duty: "VAT and duty, which a public project does not pay",
  operating: "the operator's staff",
};
const gapOf = (over: Partial<LensGap> = {}): LensGap => ({
  status: "computed",
  factors: [
    { id: "rate", label: LABELS.rate, differs: true },
    { id: "tax", label: LABELS.tax, differs: true },
    { id: "vat_duty", label: LABELS.vat_duty, differs: true },
    { id: "operating", label: LABELS.operating, differs: true },
    { id: "collection", label: "how customers pay", differs: false },
  ],
  cost_covering_usd_kwh: {
    status: "computed", gap: 0.62798, explained: true, ends_match: true,
    parts: [part("rate", LABELS.rate, 0.49), part("tax", LABELS.tax, 0.22), part("vat_duty", LABELS.vat_duty, 0.21), part("operating", LABELS.operating, 0.08)],
    largest: ["rate", "tax", "vat_duty", "operating"], against: [],
  },
  grant_per_connection_usd: {
    status: "computed", gap: 143.39, explained: true, ends_match: true,
    parts: [part("vat_duty", LABELS.vat_duty, 1.12), part("rate", LABELS.rate, -0.61), part("operating", LABELS.operating, 0.5), part("tax", LABELS.tax, 0.03)],
    largest: ["vat_duty", "operating"], against: ["rate"],
  },
  ...over,
});
const rowsOf = () => [row("planner", 0.6132, 0.06, 905.27), row("investor", 1.24118, 0.121, 1048.66)];

describe("Each difference's share on Business", () => {
  it("names each difference's share of the tariff's gap and what makes the investor's grant higher", () => {
    const s = lensGapSentence(rowsOf(), gapOf())!;
    expect(s.text).toBe(
      "The two lenses differ in the cost of capital, in taxes and in the operator's costs. " +
        "The tariff that covers the costs is USD 0.61 a kWh on the planner lens and USD 1.24 on the investor's; about 49% of that gap is the cost of capital, 22% corporate tax, 21% VAT and duty, which a public project does not pay, and 8% the operator's staff. " +
        "The grant per connection is USD 905 against 1,049: VAT and duty, and the operator's staff make the investor's higher, while the lower discount rate alone would raise the planner's.",
    );
    // tax's 3% of the grant's gap is named in the hover only
    expect(s.hover).toContain("Under 5%, named here only: corporate tax, 3% of the grant's gap.");
    expect(s.text).not.toMatch(/\u2014/);
  });
  it("rounds each share, and says plainly where a difference adds nothing", () => {
    // tax adds nothing to the grant's gap
    const g = gapOf();
    g.grant_per_connection_usd = { ...g.grant_per_connection_usd!, parts: [part("vat_duty", LABELS.vat_duty, 1.1163), part("rate", LABELS.rate, -0.6138), part("operating", LABELS.operating, 0.4975), part("tax", LABELS.tax, 0)] };
    g.cost_covering_usd_kwh = { ...g.cost_covering_usd_kwh!, parts: [part("rate", LABELS.rate, 0.4893), part("tax", LABELS.tax, 0.2228), part("vat_duty", LABELS.vat_duty, 0.2091), part("operating", LABELS.operating, 0.0788)] };
    const s = lensGapSentence(rowsOf(), g)!;
    expect(s.text).toContain("about 49% of that gap is the cost of capital, 22% corporate tax, 21% VAT and duty, which a public project does not pay, and 8% the operator's staff.");
    expect(s.text).toContain("VAT and duty, and the operator's staff make the investor's higher, while the lower discount rate alone would raise the planner's.");
    expect(s.hover).toContain("Under 5%, named here only: corporate tax, which adds nothing to the grant's gap.");
  });
  it("keeps the neutral sentence where the run has no split, it does not add up, or its ends miss the stored figures", () => {
    const neutral = costOfCapitalSentence(rowsOf());
    expect(lensGapSentence(rowsOf(), null)).toEqual({ text: neutral, hover: null });
    expect(lensGapSentence(rowsOf(), { status: "not_comparable" })).toEqual({ text: neutral, hover: null });
    const g = gapOf();
    expect(lensGapSentence(rowsOf(), { ...g, grant_per_connection_usd: { ...g.grant_per_connection_usd!, explained: false } })!.text).toBe(neutral);
    expect(lensGapSentence(rowsOf(), { ...g, cost_covering_usd_kwh: { ...g.cost_covering_usd_kwh!, ends_match: false } })!.text).toBe(neutral);
    expect(lensGapSentence([row("planner", 0.56, 0.06, 800)], g)).toBeNull();
  });
  it("names how customers pay among the differences where the lenses differ in it", () => {
    const g = gapOf();
    g.factors = g.factors!.map((f) => (f.id === "collection" ? { ...f, differs: true } : f));
    expect(lensGapSentence(rowsOf(), g)!.text).toMatch(/^The two lenses differ in the cost of capital, in taxes, in the operator's costs and in how customers pay\. /);
  });
});
