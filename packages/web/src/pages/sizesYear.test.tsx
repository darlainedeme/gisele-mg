import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { PageProps } from "../App";
import type { Study } from "../study";
import { sizesYear } from "./sizesYear";
import { sizesAnswer } from "./supplySizes";

vi.mock("../api", () => ({ api: {}, apiUrl: (p: string) => p, REPORT_WAIT_MS: 1 }));
const { SummaryPage } = await import("./Summary");

const steps = [
  { step: 1, from_year: 1, to_year: 5, pv_kwp: 107.023, battery_kwh: 189.822, genset_kw: 7.2, gasifier_kw: 0 },
  { step: 2, from_year: 6, to_year: 10, pv_kwp: 120.94, battery_kwh: 208.513, genset_kw: 7.2, gasifier_kw: 0 },
  { step: 3, from_year: 11, to_year: 15, pv_kwp: 120.94, battery_kwh: 208.513, genset_kw: 7.2, gasifier_kw: 0 },
  { step: 4, from_year: 16, to_year: 20, pv_kwp: 120.94, battery_kwh: 208.513, genset_kw: 7.2, gasifier_kw: 0 },
];
const swapped = { swapped: true, blocks: { block6_mgpy: { sizes_by_step: steps } } } as unknown as Study;
const preview = { swapped: false, blocks: {} } as unknown as Study;

describe("the year the stored sizes stand for", () => {
  it("is the first year of the step where the final sizing's sizes stop changing", () => {
    expect(sizesYear(swapped, { design_year: 6 })).toEqual({ year: 6, words: "from year 6", brief: "from year 6", short: "from year 6" });
    // built in full at the start: the sizes hold from year 1
    const flat = { swapped: true, blocks: { block6_mgpy: { sizes_by_step: steps.slice(1).map((s, i) => ({ ...s, from_year: i * 5 + 1 })) } } } as unknown as Study;
    expect(sizesYear(flat, {})?.words).toBe("from year 1");
  });

  it("is the year the system is sized for where no final sizing's steps are in", () => {
    expect(sizesYear(preview, { design_year: 6 })).toEqual({ year: 6, words: "for year 6, the year of largest demand", brief: "for year 6", short: "year 6" });
    expect(sizesYear(preview, {})).toBeNull();
  });

  it("puts the year in Supply's lead sentence", () => {
    const b = { design_year: 6, shares: { renewable: 0.98 }, lcoe_usd_kwh: 0.193, energy_kwh: { served: 100, pv: 98, genset: 2 } };
    expect(sizesAnswer(b, { words: "the cost-covering tariff", usd: 0.547 }, "steps", sizesYear(swapped, b))).toBe(
      "The detailed sizing sizes the system year by year at the cost-covering tariff, USD 0.547/kWh; the sizes shown hold from year 6.",
    );
    expect(sizesAnswer(b, { words: "the offer tariff", usd: 0.104 }, "first", sizesYear(preview, b))).toBe(
      "A first estimate sizes the system at the offer tariff, USD 0.104/kWh, for year 6, the year of largest demand.",
    );
  });
});

describe("Summary's system sentence", () => {
  const value = (v: number, unit: string) => ({ value: v, status: "computed", tag: "default", sources: [], unit, note: null });
  const studyOf = (block6: unknown, isSwapped: boolean, mgpy?: unknown): Study => {
    const blocks = { block6, ...(mgpy ? { block6_mgpy: mgpy } : {}) };
    return {
      runId: "r",
      lens: "planner",
      lenses: ["planner", "investor"],
      blocks,
      swapped: isSwapped,
      blockRun: Object.fromEntries(Object.keys(blocks).map((k) => [k, "r"])),
      status: { run: { status: "done" }, blocks: [] },
      lensView: () => ({ blocks, unswapped: blocks, swapped: isSwapped, blockRun: Object.fromEntries(Object.keys(blocks).map((k) => [k, "r"])) }),
    } as unknown as Study;
  };
  const render = (s: Study) => renderToStaticMarkup(<SummaryPage {...({ study: s, bundle: "central", setMap: vi.fn() } as unknown as PageProps)} />);
  // the planner's sentence and the label over it; the investor's is the same on these studies
  const text = (html: string) => (html.match(/data-testid="summary-system-planner">(.*?)<\/p>/)?.[1] ?? "").replace(/<[^>]+>/g, "");
  const label = (html: string) => (html.match(/data-testid="summary-system"><div><span class="summary-view">(.*?)<\/span><span class="summary-number">/)?.[1] ?? "").replace(/<[^>]+>/g, "");

  it("says solar first, with the battery and the generator, and the year they stand for", () => {
    const block6 = {
      status: "computed",
      design_year: 6,
      sizes: { pv_kwp: value(120.94, "kWp"), battery_kwh_usable: value(208.513, "kWh"), genset_kw: value(7.2, "kW") },
    };
    const html = render(studyOf(block6, true, { sizes_by_step: steps }));
    // each size with its tag chip ("D", assumed), as everywhere on the page
    expect(text(html)).toBe("of solar, with a 209 kWh D battery and a 7.2 kW D generator.");
    // the sizing and the year beside the view's name (every size names the
    // sizing that made it), the final state on its hover
    expect(label(html)).toBe("Planner, the detailed sizing, from year 6");
    expect(html).toContain('title="The sizes from year 6, from the detailed sizing"');
    expect(html).not.toContain("Preliminary sizing");
    // the quick sizing (the lexicon's name for the first estimate): the year it is sized for, why
    // that year on hover
    const preliminary = render(studyOf(block6, false));
    expect(label(preliminary)).toBe("Planner, the quick sizing, for year 6");
    expect(preliminary).toContain("<p>Preliminary sizing.</p>");
    expect(preliminary).toContain('title="The sizes for year 6, the year of largest demand, from the quick sizing"');
  });

  it("takes wind as 'of wind' and keeps the battery's article", () => {
    const block6 = {
      status: "computed",
      design_year: 6,
      sizes: { pv_kwp: value(50, "kWp"), battery_kwh_usable: value(80, "kWh"), wind_kw: value(10, "kW") },
    };
    expect(text(render(studyOf(block6, false)))).toBe("of solar, with a 80 kWh D battery and 10 kW D of wind.");
  });
});
