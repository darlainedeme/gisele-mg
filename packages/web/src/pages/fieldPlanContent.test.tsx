import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
import { CheckLists, FormDownloads, HouseholdSample, SwingBar, checksData, coverage, fieldNarrativeValues, fieldWords, rankedDesk } from "./fieldPlanContent";
import { BusinessesToInterview, fieldLayers, fieldMapData, fieldReturnNarrativeValues } from "./FieldPlan";
import { narrativeText } from "../components/Narrative";
import { ofRun } from "../fixtures/example";
import { PAGE_DEF } from "../pagedefs";
import type { FC, FieldPlan } from "../types";

const plan = ofRun<FieldPlan>("/fieldplan?days=5&team=4&meeting=true&lens=planner");

describe("Field plan checklist", () => {
  it("keeps the frozen six sub-pages in order", () => {
    expect(PAGE_DEF.fieldplan.tabs.map(t => t.title)).toEqual([
      "What to check, in order", "Household sample", "Who to meet", "Schedule and budget", "Forms", "Field returns",
    ]);
  });

  it("ranks desk checks without mutating the response or inventing width and score", () => {
    const rows = [0, -40, 10, 10].map((swing_usd, i) => ({ parameter: `check${i}`, swing_usd, range: "test range", why: "test" }));
    expect(rankedDesk(rows).map(r => r.parameter)).toEqual(["check1", "check2", "check3", "check0"]);
    expect(rows.map(r => r.swing_usd)).toEqual([0, -40, 10, 10]);
    const data = checksData({ ...plan, desk_only: rows });
    expect(data.rows[0].slice(3, 6)).toEqual([-40, null, null]);
  });

  it("preserves every recorded field rank and number in the download and does not mutate the plan", () => {
    const before = JSON.stringify(plan);
    const data = checksData(plan);
    expect(data.rows.filter(r => r[0] === "Field").map(r => r.slice(1, 6))).toEqual(
      plan.items.map(i => [i.rank, fieldWords(i.title), i.swing_usd, i.width, i.score]),
    );
    const html = renderToStaticMarkup(<CheckLists plan={plan} />);
    expect(html).toContain('data-testid="desk-checks"');
    expect(html).toContain('data-testid="field-checks"');
    expect(html).toContain('download="field-plan-checks.csv"');
    expect(html).not.toContain("<details");
    expect(html).not.toMatch(/How this is calculated|block\s*\d/i);
    expect(html).toContain("not a forecast saving");
    expect(JSON.stringify(plan)).toBe(before);
  });

  it("labels zero swings as untested on both lists while the CSV keeps the returned numbers", () => {
    const base = plan.items[0];
    const example: FieldPlan = {
      ...plan,
      desk_only: [{ parameter: "wacc", swing_usd: 0, range: "", why: "" }],
      items: [
        { ...base, id: "zero", swing_usd: 0, score: 0 },
        { ...base, id: "nonzero", swing_usd: 0.05, score: 0.05 },
        { ...base, id: "missing", swing_usd: null, score: null },
      ],
    };
    const html = renderToStaticMarkup(<CheckLists plan={example} />);
    expect(html.match(/Reported swing: not tested in this run/g)).toHaveLength(2);
    expect(html).toContain("Reported swing: 0.05 USD/connection");
    expect(html).toContain("Reported swing: not supplied");
    expect(html).not.toContain("Priority score 0, ");
    expect(checksData(example).rows.map(row => row[3])).toEqual([0, 0, 0.05, null]);
  });

  it("distinguishes a true zero, a missing score and the largest score", () => {
    expect(renderToStaticMarkup(<SwingBar score={0} max={50} />)).toContain("width:0%");
    expect(renderToStaticMarkup(<SwingBar score={25} max={50} />)).toContain("width:50%");
    expect(renderToStaticMarkup(<SwingBar score={50} max={50} />)).toContain("width:100%");
    expect(renderToStaticMarkup(<SwingBar score={null} max={50} />)).toContain("no number");
  });

  it("shows all sample sections without a fold and names the population used for coverage", () => {
    const html = renderToStaticMarkup(<HouseholdSample plan={plan} hasSections />);
    for (const s of plan.samples) {
      expect(html).toContain(`Section ${s.section + 1}`);
      expect(html).toContain(`${s.sample} interviews`);
    }
    expect(html).toContain("Sampling targets");
    expect(html).toContain("not yet sourced");
    expect(html).not.toContain("<details");
    expect(coverage(20, 80)).toBe("25% of households");
    expect(coverage(0, 0)).toBe("no household count to compare");
    expect(renderToStaticMarkup(<HouseholdSample plan={{ ...plan, samples: [], sample_total: 0 }} hasSections={false} />)).toContain("No household sample was returned");
  });

  it("explains the section-size adjustment using the supplied precision, confidence and household count", () => {
    const html = renderToStaticMarkup(<HouseholdSample hasSections plan={{ ...plan, samples: [
      { section: 0, households: 85, sample: 31, rule: "7.5 points at 95% confidence, finite-population corrected against 85 households" },
      { section: 1, households: 8, sample: 8, rule: "every household (the floor of 15 is above the section's 8)" },
    ] }} />);
    expect(html).toContain("The number of interviews accounts for the 85 households in this section.");
    expect(html).toContain("would connect to within 7.5 percentage points, with 95% confidence.");
    expect(html).not.toContain("finite-population");
    expect(html).toContain("every household");
  });

  it("uses returned section geometry only on Household sample and toggles it without recalculating", () => {
    const sections: FC = { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "Polygon", coordinates: [[[0,0],[1,0],[1,1],[0,0]]] }, properties: { section: 0, households: 80 } }] };
    const show = { sections: true, visits: true, cells: true };
    const sample = fieldMapData(plan, sections, "household-sample");
    const layers = fieldLayers(sample, show, null);
    expect(layers.find(l => l.id === "field-sections")?.props.data).toBe(sections);
    expect(fieldLayers(sample, { ...show, sections: false }, null).some(l => l.id === "field-sections")).toBe(false);
    const meetings = fieldLayers(fieldMapData(plan, sections, "who-to-meet"), show, null);
    expect(meetings.some(l => l.id === "field-sections")).toBe(false);
    expect(meetings.find(l => l.id === "field-points")?.props.data).toEqual(plan.points.filter(p => p.kind === "business"));
  });

  it("scopes route checks, form downloads and returns to their respective layers", () => {
    const point = (kind: string, label = kind) => ({ id: label, kind, label, lon: 1, lat: 2, question: "Check on site" });
    const sample = { ...point("cell"), bounds: [0, 0, 1, 1], homes: 1 };
    const synthetic: FieldPlan = {
      ...plan,
      points: [point("building", "Building, twin says residential/house"), point("business"), point("route"), point("plot"), sample],
      home_cells: [{ id: "C0-0", bounds: sample.bounds, homes: 2 }],
    };
    expect(fieldMapData(synthetic, undefined, "what-to-check-in-order").points.map(p => p.kind)).toEqual(["business", "route", "plot"]);
    expect(fieldMapData(synthetic, undefined, "household-sample").cells).toEqual([sample]);
    expect(fieldMapData(synthetic, undefined, "schedule-and-budget").points.map(p => p.kind)).toEqual(["route", "plot"]);
    expect(fieldMapData(synthetic, undefined, "forms").homeCells).toEqual(synthetic.home_cells);
    expect(fieldMapData(synthetic, undefined, "field-returns")).toEqual({ sections: undefined, points: [], cells: [], homeCells: synthetic.home_cells });
  });

  it("fills the plan and forms rows and leaves the unrecorded swing basis out", () => {
    const opening = (tab: string, hasSections = true) => narrativeText("fieldplan", tab, fieldNarrativeValues(plan, tab, hasSections), null)?.shows;
    expect(opening("what-to-check-in-order")).toContain(`${plan.desk_only.length} desk checks from ${plan.items.length} field checks`);
    expect(opening("what-to-check-in-order")).not.toContain("USD");
    expect(opening("household-sample")).toContain(`${plan.sample_total} household interviews across ${plan.samples.length} sections, shown on the map`);
    expect(opening("household-sample")).toContain("percentage points at 90% confidence");
    expect(opening("household-sample", false)).not.toContain("shown on the map");
    expect(opening("who-to-meet")).toContain(`${plan.informants.length} groups`);
    // a group named inside the sentence keeps no capital article
    const named = narrativeText("fieldplan", "who-to-meet", fieldNarrativeValues({ ...plan, informants: [{ ...plan.informants[0], who: "The chief or community leader" }, { ...plan.informants[0], who: "INGD's district office" }] }, "who-to-meet", true), null)?.shows;
    expect(named).toContain("including the chief or community leader and INGD's district office");
    expect(opening("schedule-and-budget")).toContain("5 days with 4 people and an estimated budget of USD");
    expect(opening("forms")).toContain("The 4 forms cover household connection interest and appliances");
  });

  it("uses accepted files and same-lens field comparisons without inferring a rejected count", () => {
    const upload = { id: "test", kind: "business_survey", filename: "survey.csv", who: null, created: "2026-11-19T12:00:00Z", rows: 1, summary: null };
    const row = { key: "cost", figure: "cost", unit: "USD", desk: 10, field: 9, difference: -1 };
    const values = fieldReturnNarrativeValues([upload], [{ ...row, lens: "investor", field: 8 }, { ...row, lens: "planner" }], "planner");
    expect(values.accepted_return_count).toBe("1");
    expect(values.returns_as_of).toBe("19 November 2026");
    const text = narrativeText("fieldplan", "field-returns", values, null)?.shows;
    expect(text).toContain("the field figure is 9 USD");
    expect(text).not.toContain("submissions needing correction");
    expect(fieldReturnNarrativeValues([], null, "planner").accepted_return_count).toBe("0");
    expect(fieldReturnNarrativeValues(null, null, "planner").accepted_return_count).toBeNull();
  });

  it("describes all four forms and links both languages and the selected lens to existing endpoints", () => {
    const html = renderToStaticMarkup(<FormDownloads plan={plan} runId="r_test" lens="investor" />);
    for (const form of ["household", "business", "key_informant", "prices"]) {
      for (const lang of ["en", "pt"]) expect(html).toContain(`/fieldplan/forms/${form}.xlsx?lang=${lang}&amp;lens=investor`);
    }
    expect(html).toContain("https://support.kobotoolbox.org/xlsform.html");
    expect(html).toContain("A direct KoboToolbox export is not yet supported");
    expect(html).toContain("/fieldplan/points.gpx?lens=investor");
    expect(html).not.toContain("<details");
  });

  it("keeps business interview evidence visible, including an empty list", () => {
    const html = renderToStaticMarkup(<BusinessesToInterview list={[{ id: "b1", type: "small_shop", reason: "twin rule a:roadside-strip: type drawn from the sector shares" }]} />);
    expect(html).toContain("small shop");
    expect(html).toContain("a building in a strip along the road");
    expect(html).not.toContain("<details");
    expect(renderToStaticMarkup(<BusinessesToInterview list={[]} />)).toContain("No businesses needing a classification check");
  });
});
