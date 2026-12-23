// Ten rows do not fit beside the verdict, so the table shows one group at a time: the ungrouped
// cases by default, a group of country overrides, marked unpublished, on a pick in its caption.
// Every rate here is synthetic.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { RateScenarios, rateViews, unpublishedNote } from "./RateScenarios";
import type { Rec } from "./common";

const GROUP = "WACC override, a study";
const CASES: [string, string, string][] = [
  ["planner", "Planner", "default"],
  ["flat", "Flat rate", "default"],
  ["investor", "Investor", "default"],
  ["solar_proxy", "Solar proxy", "proxy"],
  ["stress", "Stress case", "default"],
  ["study_moz", `${GROUP}, Mozambique`, "proxy"],
  ["study_uga", `${GROUP}, Uganda`, "proxy"],
  ["study_ken", `${GROUP}, Kenya`, "proxy"],
  ["study_rwa", `${GROUP}, Rwanda`, "proxy"],
  ["study_nga", `${GROUP}, Nigeria`, "proxy"],
];
// Uganda and Nigeria share a rate; every other case has its own
const RATE = [0.05, 0.06, 0.07, 0.08, 0.09, 0.1, 0.11, 0.12, 0.13, 0.11];

function rows(lens: string, cases = CASES): Rec[] {
  const base = lens === "investor" ? 2000.5 : 100.5;
  return cases.map(([id, label, tag], i) => ({
    id,
    rate_real: RATE[i],
    label,
    tag,
    source: "synthetic",
    unpublished: id.startsWith("study_"),
    group: id.startsWith("study_") ? GROUP : null,
    subsidy: { pv_per_connection_usd: base + i },
    cost_reflective: { status: "solved", converged: true },
    project_npv_usd: -1000 * (i + 1),
  }));
}

const both = (cases = CASES) =>
  ["planner", "investor"].map((lens) => ({
    lens,
    result: { status: "computed", rows: rows(lens, cases), offer: null } as Rec,
  }));

function row(html: string, id: string): string {
  const at = html.indexOf(`data-case="${id}"`);
  expect(at).toBeGreaterThan(-1);
  return html.slice(at, html.indexOf("</tr>", at));
}

describe("discount-rate scenarios in groups", () => {
  it("splits the ten cases into the ungrouped five and the study's five, in that order", () => {
    const views = rateViews(rows("planner"));
    expect(views.map((v) => v.name)).toEqual(["Discount-rate scenarios", `${GROUP} †`]);
    expect(views.map((v) => v.unpublished)).toEqual([false, true]);
    expect(views[0].rows.map((r) => r.id)).toEqual(CASES.slice(0, 5).map(([id]) => id));
    expect(views[1].rows.map((r) => r.id)).toEqual(CASES.slice(5).map(([id]) => id));
    // a grouped case is named by its country, its full label kept for the title
    expect(views[1].rows.map((r) => r.label)).toEqual(["Mozambique", "Uganda", "Kenya", "Rwanda", "Nigeria"]);
    expect(views[1].rows[2].full_label).toBe(`${GROUP}, Kenya`);
    expect(views[0].rows[3].label).toBe("Solar proxy");
    // the figures ride along untouched, Nigeria's apart from Uganda's at the same rate
    const [uga, nga] = [views[1].rows[1], views[1].rows[4]];
    expect(uga.rate_real).toBe(nga.rate_real);
    expect(at(uga)).toBe(106.5);
    expect(at(nga)).toBe(109.5);
  });

  it("opens on the ungrouped five, five rows tall, with a pick for the study's five", () => {
    const html = renderToStaticMarkup(<RateScenarios results={both()} />);
    expect(html.match(/data-case=/g)?.length).toBe(5);
    expect(html).toContain('data-testid="rate-view"');
    expect(html).toContain(">Discount-rate scenarios</option>");
    expect(html).toContain(`>${GROUP} †</option>`);
    expect(row(html, "stress")).toContain(">104.5<");
    expect(row(html, "stress")).toContain(">2004.5<");
    expect(html).not.toContain("study_");
    // the footnote belongs to the study's view only
    expect(html).not.toContain("rate-unpublished");
  });

  it("notes the study's five as its model output with the draft's version", () => {
    const study = rateViews(rows("planner").map((r) => (r.unpublished ? { ...r, version: "draft of a test day" } : r)))[1];
    // no internal name for a reader
    expect(unpublishedNote(study.rows)).toBe("† An unpublished study's model output, draft of a test day.");
    // a run stored before block9_rates/5 has no version and keeps the note it had
    expect(unpublishedNote(rateViews(rows("planner"))[1].rows)).toBe("† Unpublished draft, the author's estimate.");
  });

  it("has no pick when every case is ungrouped", () => {
    const html = renderToStaticMarkup(<RateScenarios results={both(CASES.slice(0, 5))} />);
    expect(html.match(/data-case=/g)?.length).toBe(5);
    expect(html).not.toContain("<select");
    expect(html).toContain("Discount-rate scenarios");
  });

  it("still reads a run stored before block9_rates/2, whose rows have no id", () => {
    const old = both(CASES.slice(0, 5)).map(({ lens, result: r }) => ({
      lens,
      result: {
        ...r,
        rows: (r.rows as Rec[]).map(({ id: _id, unpublished: _u, group: _g, ...rest }) => rest),
      },
    }));
    const html = renderToStaticMarkup(<RateScenarios results={old} />);
    // keyed by rate, as block9_rates/1's five all differ
    expect(html.match(/data-case=/g)?.length).toBe(5);
    expect(row(html, "0.09")).toContain(">2004.5<");
  });
});

function at(r: Rec): unknown {
  return (r.subsidy as Rec).pv_per_connection_usd;
}
