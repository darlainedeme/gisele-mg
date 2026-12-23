// Three opening sentences: Demand's What each group runs, Run map's What a
// change re-runs and the Report's PDF, each filled only from figures its tab already reads.
import { describe, expect, it, vi } from "vitest";
import { example, ofRun } from "./fixtures/example";
import { fill, rowsFor, wordsOf, type Values } from "./narrative";
import { withExtra } from "./narrativeExtra";
import { readerTracked, tracked } from "./readerMode";
import { reportContents } from "./reportSummary";
import type { DemandClasses } from "./demandClasses";
import type { AssumptionRow, GraphExport, RunStatus } from "./types";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p, reportUrl: () => "" }));
const { groupFigures } = await import("./pages/DemandClasses");
const { rerunFigures } = await import("./pages/RunMap");

const shows = (page: Parameters<typeof rowsFor>[0], tab: string, values: Values) =>
  rowsFor(page, tab)
    .map((r) => fill(r.shows, values))
    .filter(Boolean)
    .join(" ");

describe("Demand, What each group runs: its opening sentence", () => {
  it("has its row, under the cap", () => {
    const [row] = rowsFor("demand", "what-each-group-runs");
    expect(row.shows).toBe("{top_share} of households are in the {top_group} group, the largest of {n_groups}; its average day peaks at {group_peak_kw} kW at {group_peak_time}.");
    expect(row.why).toBe("What each group runs shows which appliances make each group's peak.");
    expect(row.change).toBe("Choose a class and a group to see its appliances and its day.");
    expect(wordsOf(row)).toBeLessThan(80);
  });

  const day = Array.from({ length: 24 }, (_, h) => (h === 20 ? 8.976 : h === 19 ? 8.5 : 1));
  const level = (name: string, share: number, d: number[] | null = null) => ({ level: name, share_of_households: share, day_kw: d, appliances: [] });
  const households = {
    held: true,
    levels: [level("25 W", 0.5313, day), level("50 W", 0.2493), level("100 W", 0.1612), level("200 W", 0.0448), level("500 W", 0.0134)],
  } as unknown as DemandClasses["households"];

  it("names the largest group, its share, how many groups, and the peak of its day", () => {
    expect(shows("demand", "what-each-group-runs", groupFigures(households) ?? {})).toBe(
      "53% of households are in the 25 W group, the largest of 5; its average day peaks at 8.98 kW at 20:00.",
    );
  });

  it("keeps the first clause where the largest group's day is not held", () => {
    const noDay = { ...households, levels: households.levels.map((l) => ({ ...l, day_kw: null })) };
    expect(shows("demand", "what-each-group-runs", groupFigures(noDay) ?? {})).toBe("53% of households are in the 25 W group, the largest of 5.");
  });

  it("says nothing where the run keeps no groups", () => {
    expect(groupFigures({ held: false } as unknown as DemandClasses["households"])).toBeNull();
    expect(shows("demand", "what-each-group-runs", {})).toBe("");
  });

  it("reads the example village's groups", () => {
    const d = ofRun<DemandClasses>("/demand/classes?year=5");
    expect(shows("demand", "what-each-group-runs", groupFigures(d.households) ?? {})).toMatch(
      /^50% of households are in the 25 W group, the largest of 5; its average day peaks at 1\.8\d kW at \d\d:00\.$/,
    );
  });

  // The run's own Demand values carry the site's design-year peak as `peak_kw` and `peak_time`.
  const run: Values = { peak_kw: "56.4", peak_time: "20:00", kwh_year: "180,000" };
  const scope = "demand/what-each-group-runs";

  it("says nothing from the run's own peak before the groups load, or where none are kept", () => {
    expect(shows("demand", "what-each-group-runs", withExtra(run, null, scope))).toBe("");
  });

  it("reads the group's own peak, never the site's, once the groups load", () => {
    const extra = { scope, values: groupFigures(households) ?? {} };
    expect(shows("demand", "what-each-group-runs", withExtra(run, extra, scope))).toBe(
      "53% of households are in the 25 W group, the largest of 5; its average day peaks at 8.98 kW at 20:00.",
    );
  });
});

describe("Run map, What a change re-runs: its opening sentence, with no input chosen", () => {
  it("has its words and change line", () => {
    const [row] = rowsFor("runmap", "what-a-change-re-runs");
    expect(row.shows).toBe("Changing {top_input} re-runs the most: {n_rerun} of the {total_steps} steps{minutes_note}.");
    expect(row.change).toBe("Choose another input to see what it re-runs.");
    expect(wordsOf(row)).toBeLessThan(80);
  });

  const status = ofRun<RunStatus>("");
  const figures = (blocks: RunStatus["blocks"]) =>
    rerunFigures(ofRun<{ rows: AssumptionRow[] }>("/assumptions?lens=planner").rows, example<GraphExport>("/api/graph"), blocks);

  it("on the example village: the inputs that re-run the most steps, by what they set, and the run's own time for them", () => {
    expect(shows("runmap", "what-a-change-re-runs", figures(status.blocks) ?? {})).toMatch(/^Changing an input on served buildings, the grid, households, classification or the run re-runs the most: 26 of the 26 steps, about \d+ min\.$/);
  });

  it("gives no time where the steps hold no start", () => {
    const v = figures(status.blocks.map((b) => ({ ...b, started_at: null })) as RunStatus["blocks"]);
    expect(v?.minutes_note).toBe("");
    expect(shows("runmap", "what-a-change-re-runs", v ?? {})).toBe("Changing an input on served buildings, the grid, households, classification or the run re-runs the most: 26 of the 26 steps.");
  });

  it("says nothing before the inputs or the graph are read", () => {
    expect(rerunFigures([], null, [])).toBeNull();
    expect(shows("runmap", "what-a-change-re-runs", {})).toBe("");
  });
});

describe("Report, PDF: its opening sentence", () => {
  it("names the preview's sections, with no page count and no time", () => {
    const [row] = rowsFor("report", "pdf");
    expect(row.shows).not.toMatch(/n_pages|page|second|minute/);
    const n = reportContents("planner").length;
    expect(shows("report", "pdf", { n_sections: String(n) })).toBe(
      `The PDF is made from the stored run when you ask for it, with the same ${n} sections as the Preview tab.`,
    );
  });

  // Reader mode names the engine "the quick sizing" wherever a lower-case "the preview" stands
  // alone, so the sentence names the tab by its own name, which the rule leaves as it is.
  it("names the Preview tab, never the quick sizing, in reader mode and with working notes on", () => {
    const text = shows("report", "pdf", { n_sections: String(reportContents("planner").length) });
    for (const read of [readerTracked(tracked(text), true).text, readerTracked(tracked(text), true, false).text, readerTracked(tracked(text)).text, text]) {
      expect(read).toContain("as the Preview tab.");
      expect(read).not.toContain("quick sizing");
    }
  });
});
