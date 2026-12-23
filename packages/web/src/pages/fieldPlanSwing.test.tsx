// Field plan, why each check ranks where it does: which financial measure each swing is, over what,
// and the share it is multiplied by.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { ofRun } from "../fixtures/example";
import synthetic from "../fixtures/fieldPlanSwingSynthetic.json";
import { CheckLists, basisDetail, basisWords, checksData } from "./fieldPlanContent";
import type { FieldPlan, SwingBasis } from "../types";

// a plan from before the swings named their measures
const before: FieldPlan = { ...ofRun<FieldPlan>("/fieldplan?days=5&team=4&meeting=true&lens=planner"), swing_bases: undefined };
const bases = synthetic.planner.swing_bases as unknown as NonNullable<FieldPlan["swing_bases"]>;
const plan: FieldPlan = { ...before, swing_bases: bases };
const of = (id: string) => bases.items[id] as SwingBasis;

describe("why each check ranks where it does", () => {
  it("names the measure each swing is, and the share it is multiplied by", () => {
    expect(basisWords(of("household_survey"), "household_survey", 650.08)).toBe("its swing is the capital gap per connection across the input's range");
    expect(basisWords(of("staff_rates"), "staff_rates", 293.33)).toBe("its swing is the net present value per connection across the input's range");
    expect(basisWords(of("network_walk"), "network_walk", 224)).toBe(
      "its swing is the capital gap per connection across the input's range, times the network and connections' share of the capital cost (37%)",
    );
    expect(basisWords(of("business_survey"), "business_survey", 77.07)).toBe(
      "its swing is the net present value per connection across the input's range, times productive use's share of the year's demand (64%)",
    );
  });

  it("gives how each measure is counted on hover, in the route's own words", () => {
    expect(basisDetail(of("staff_rates"))).toBe(
      "The net present value per connection: discounted over the modeled horizon under the selected lens, over 194 connections (the central or first recorded demand bundle's connected households plus recorded productive loads).",
    );
    expect(basisDetail(of("household_survey"))).toBe(
      "The capital gap per connection: the capital grant as spent across the modeled horizon, in undiscounted real USD, over each sensitivity case's connections in year five or its last modeled year if shorter.",
    );
  });

  it("says nothing for a swing not tested or not supplied, names a tie, and says when the measure is unknown", () => {
    const tie = bases.desk_only.wacc as SwingBasis;
    expect(basisWords(tie, null, 0)).toBeNull();
    expect(basisWords(of("household_survey"), "household_survey", null)).toBeNull();
    expect(basisWords(undefined, "household_survey", 650.08)).toBeNull();
    expect(basisWords(tie, null, 5)).toBe("its swing is the capital gap per connection, and equally the net present value per connection, across the input's range");
    expect(basisWords({ status: "endpoints unavailable", unit: "USD/connection", measures: [], multiplier: null }, "prices", 10)).toBe(
      "its measure is not identified: the study did not record both ends of the input's range",
    );
  });

  it("puts the line under each ranked check, its counting on hover, and no code on the list", () => {
    const html = renderToStaticMarkup(<CheckLists plan={plan} />);
    const swings = (v: number | null) => v !== null && v !== 0;
    const ranked = [...plan.items.filter((i) => swings(i.swing_usd) && bases.items[i.id]), ...plan.desk_only.filter((d) => swings(d.swing_usd) && bases.desk_only[d.parameter])];
    expect(ranked.length).toBeGreaterThan(0);
    expect(html.match(/data-testid="swing-basis"/g)).toHaveLength(ranked.length);
    expect(html).toContain("Why it ranks here: its swing is the capital gap per connection across the input&#x27;s range, times the network and connections&#x27; share of the capital cost (37%).");
    expect(html).toContain("each check names its measure, and how it is counted is on hover");
    // the new lines and their hovers carry no stored field's code (the range basis is the plan's own)
    const lines = html.match(/<p class="muted" data-testid="swing-basis"[^>]*>[^<]*<\/p>/g) ?? [];
    expect(lines).toHaveLength(ranked.length);
    for (const line of lines) expect(line).not.toMatch(/block\s*\d|tornado|gap_split|capex_lines|bundles\.\*/);
  });

  it("keeps a plan from before the measures as it was", () => {
    const html = renderToStaticMarkup(<CheckLists plan={before} />);
    expect(html).not.toContain('data-testid="swing-basis"');
    expect(html).toContain("comparable measures are still pending");
  });

  it("adds each check's measure and multiplier to the download, after the columns it had", () => {
    const data = checksData(plan);
    expect(data.header.slice(-2)).toEqual(["Swing measure", "Swing multiplier"]);
    const walk = data.rows.find((r) => r[0] === "Field" && r[2] === data.rows.find((x) => x[1] === plan.items.find((i) => i.id === "network_walk")?.rank && x[0] === "Field")?.[2])!;
    expect(walk.slice(-2)).toEqual(["capital gap", 0.366977673]);
    expect(checksData(before).rows.every((r) => r.at(-2) === "" && r.at(-1) === null)).toBe(true);
  });
});
