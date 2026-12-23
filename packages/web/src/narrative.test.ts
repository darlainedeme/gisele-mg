import { describe, expect, it } from "vitest";
import { NARRATIVE, fill, pageOf, rowsFor, slotsOf, tabOf, wordsOf } from "./narrative";
import { PAGE_DEFS } from "./pagedefs";

const SECOND_PASS = new Set(["Context", "Demand", "Productive use", "Network", "Resources and site", "Supply", "Business model", "Risks"]);
describe("the sentence file", () => {
  it("reads every row, each under its cap", () => {
    expect(NARRATIVE).toHaveLength(114);
    for (const r of NARRATIVE) {
      expect(r.why, `${r.page}/${r.sub}`).not.toBe("");
      const cap = SECOND_PASS.has(r.page) ? 130 : 80;
      expect(wordsOf(r), `${r.page}/${r.sub}`).toBeLessThan(cap);
      expect(`${r.shows} ${r.why} ${r.change}`).not.toMatch(/—/);
    }
  });

  it("finds each row's page and tab, by its name or its page's name", () => {
    const row = (page: string, sub: string) => NARRATIVE.find((r) => r.page === page && r.sub === sub)!;
    expect([pageOf(row("Home", "Studies")), tabOf(row("Home", "Studies"))]).toEqual(["home", "studies"]);
    expect(tabOf(row("Site", "Built on the settlement atlas"))).toBe("built-on-the-dre-atlas");
    expect(tabOf(row("Supply", "A week, hour by hour"))).toBe("one-week-hour-by-hour");
    for (const [tab, sub] of [["wind", "Wind"], ["biomass", "Biomass"]]) expect(rowsFor("resource", tab).map((r) => r.sub)).toEqual([sub]);
    // Water's second wording, for when the reach's own figures are not held, comes first
    expect(rowsFor("resource", "water").map((r) => r.sub)).toEqual(["Water", "Water"]);
    // one row for the power house and its plots, under the sub-page's own name
    expect(rowsFor("resource", "power-house-and-plots").map((r) => r.sub)).toEqual(["Power house and plots"]);
    // Reliability and rules reads as Service continuity's second row
    expect(rowsFor("supply", "service-continuity").map((r) => r.sub)).toEqual(["Service continuity", "Reliability and rules"]);
    // Context's Country and region finds its row once the tab exists
    expect(tabOf(row("Context", "Country and region"))).toBe("country-and-region");
    // and Rules of the game, its sub-page after it, named Policy and regulation
    expect(tabOf(row("Context", "Rules of the game"))).toBe("policy-and-regulation");
    expect(fill(row("Context", "Rules of the game").shows, { country: "Mozambique" })).toBe(
      "Licensing, tariffs, the grid's arrival and support programmes for mini-grids in Mozambique, as the country table records them.",
    );
    // Context's Growth, Night lights and People find theirs once they exist
    expect(["Growth", "Night lights", "People"].map((t) => tabOf(row("Context", t)))).toEqual(["growth", "night-lights", "people"]);
    // the Summary row names the Summary page, whose one sub-page draws its own opening: the row's
    // tab is none of its sub-pages, so the page shows no sentence block
    expect(pageOf(row("Summary", "Summary"))).toBe("summary");
    expect(rowsFor("summary", "the-study-at-a-glance")).toEqual([]);
  });

  it("gives every page's first tab a row, but for the pages listed here", () => {
    const without = PAGE_DEFS.filter((p) => p.open && rowsFor(p.id, p.defaultTab).length === 0).map((p) => p.id);
    // Summary opens on its own verdict and answers, not on a sentence block
    expect(without).toEqual(["summary"]);
  });
});

describe("filling a template from the run", () => {
  it("puts each figure in its slot", () => {
    expect(fill("The selected site is {site}, in {district}, {country}.", { site: "Riverbend", district: "Funhalouro", country: "Mozambique" })).toBe(
      "The selected site is Riverbend, in Funhalouro, Mozambique.",
    );
  });

  it("leaves out a clause whose figure is missing, and a sentence with nothing left", () => {
    const t = "The nearest line is {distance_km} km away, from {line_source}; {planned_line_text}.";
    expect(fill(t, { distance_km: "65", line_source: "the mapped lines" })).toBe("The nearest line is 65 km away, from the mapped lines.");
    expect(fill(t, { planned_line_text: "a planned line passes 12 km away" })).toBe("A planned line passes 12 km away.");
    expect(fill("{site}: {verdict}. A mini-grid for {connections} connections.", { connections: "694" })).toBe("A mini-grid for 694 connections.");
    expect(fill(t, {})).toBe("");
    // a clause with no figure goes with the one it leans on
    const o = "{n_on} of the study's {n_switches} switches are on; the others keep the default design.";
    expect(fill(o, { n_switches: "34" })).toBe("");
    expect(fill(o, { n_switches: "34", n_on: "27" })).toBe("27 of the study's 34 switches are on; the others keep the default design.");
    // a caveat after a figure goes with it
    const c = "In the modelled year, the plant falls short in {hours_year} hours. Breakdowns are not modelled.";
    expect(fill(c, {})).toBe("");
    expect(fill(c, { hours_year: "12" })).toBe("In the modelled year, the plant falls short in 12 hours. Breakdowns are not modelled.");
    // a sentence with no figure at all stays
    expect(fill("The study's executive summary and contents.", {})).toBe("The study's executive summary and contents.");
  });

  it("keeps a figure's full stop inside its sentence", () => {
    // The second pass: 3.4% and 66,640.9 are figures, not two sentences each
    const t = "{gate}A 2014 study found about 3.4% of 66,640.9 TWh (IRENA and KTH, 2014). The run reads {x} kWh.";
    expect(fill(t, { gate: "", x: "5" })).toBe("A 2014 study found about 3.4% of 66,640.9 TWh (IRENA and KTH, 2014). The run reads 5 kWh.");
    // without the gate the whole dated sentence goes, not just its first half
    expect(fill(t, { x: "5" })).toBe("The run reads 5 kWh.");
    expect(fill("Year 5. Then more.", {})).toBe("Year 5. Then more.");
    // Wealth's "each 2.4 km cell" stays one figure
    const wealth = NARRATIVE.find((r) => r.page === "Context" && r.sub === "Wealth")!;
    expect(fill(wealth.shows, { site: "Riverbend", country: "Mozambique" })).toContain("the relative wealth index under Riverbend and how wide its margin is");
  });

  it("reads a template's slots", () => {
    expect(slotsOf("USD {capex_usd}: {share_generation} for generation")).toEqual(["capex_usd", "share_generation"]);
  });

  it("keeps decimal figures in their sentences, including a clause with a missing slot", () => {
    expect(fill("At 3.4%, the site uses 66,640.9 kWh. The saved count is {users}.", { users: "27" })).toBe(
      "At 3.4%, the site uses 66,640.9 kWh. The saved count is 27.",
    );
    expect(fill("At 3.4%, {missing}; the selected case is {case_name}.", { case_name: "central" })).toBe("The selected case is central.");
  });
});
