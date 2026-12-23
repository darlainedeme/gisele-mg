import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Dataset, FC } from "./types";
import type { Study } from "./study";
import { fill, rowsFor } from "./narrative";
import type { Rec } from "./pages/common";
import { activityName, candidateLoads, countsByActivity, dayParts, foundLoads, percentile, productiveMapData, productiveNarrativeValues, storedYears } from "./productiveView";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
const { Existing, Uptake } = await import("./pages/ProductiveRedesign");
const { ProductiveBills, StoredBusinessCases } = await import("./pages/ProductiveStoredCases");

const loads = [
  { id: "found", status: "existing", type_name: "Retail shop", daily_kwh_year1: 2 },
  { id: "estimated", status: "existing_untyped", type_name: "Retail shop", daily_kwh_year1: 3 },
  { id: "pin", status: "pinned", type_name: "Hammer mill" },
  { id: "candidate", status: "candidate_v2", type_name: "Hammer mill" },
];

describe("stored Productive use", () => {
  it("keeps observed and supplied businesses apart from proposals", () => {
    expect(foundLoads({ loads })).toHaveLength(3);
    expect(candidateLoads({ loads })).toHaveLength(1);
    expect(countsByActivity(foundLoads({ loads }))).toEqual([{ name: "Retail shop", count: 2 }, { name: "Hammer mill", count: 1 }]);
    expect(activityName({ type_id: "an_internal_id" })).toBe("Unclassified activity");
  });

  it("does not report a mapped building's assumed type as a confirmed business", () => {
    const html = renderToStaticMarkup(<Existing b={{ loads }} activity="" setActivity={() => {}} />);
    expect(html).toContain("2 businesses or business-like buildings");
    expect(html).toContain("1 has an estimated activity");
    expect(html).toContain("1 more were supplied");
    expect(html).not.toContain("data-scrollbox");
    expect(html).not.toContain("<details");
    expect(html).toContain("Download data (CSV)");
  });

  it("says nothing found instead of treating candidates as existing businesses", () => {
    const html = renderToStaticMarkup(<Existing b={{ loads: [loads[3]] }} activity="" setActivity={() => {}} />);
    expect(html).toContain("Nothing found in mapped data");
    expect(html).toContain("does not mean there are no businesses");
    expect(html).not.toContain("Hammer mill");
  });

  it("does not substitute year 2 for a missing year 5", () => {
    const html = renderToStaticMarkup(<Uptake b={{ by_year: [{ year: 2, users: { p50: 99 } }] }} />);
    expect(html).toContain("no saved year-5 user count");
    expect(html).not.toContain("counts 99");
    expect(percentile({ users: { p50: 0 } }, "users")).toBe(0);
    expect(percentile({ users: {} }, "users")).toBeNull();
  });

  it("sorts recorded years without filling gaps or mutating the run", () => {
    const by_year = [{ year: 5 }, { year: 1 }, { year: null }];
    expect(storedYears({ by_year }).map((y) => y.year)).toEqual([1, 5]);
    expect(by_year.map((y) => y.year)).toEqual([5, 1, null]);
  });

  it("filters only the served map geometry and exposes plain tooltips", () => {
    expect(productiveMapData(undefined, "all", "")).toBeUndefined();
    const data: FC = { type: "FeatureCollection", features: loads.map((r) => ({ type: "Feature", geometry: { type: "Point", coordinates: [1, 2] }, properties: r })) };
    const shown = productiveMapData(data, "candidate", "Hammer mill")!;
    expect(shown.features).toHaveLength(1);
    expect(shown.features[0].properties?.evidence).toBe("Proposed business in this run");
    expect(JSON.stringify(shown)).not.toContain("candidate_v2");
    expect(JSON.stringify(shown)).not.toContain('"id"');
    expect(productiveMapData(data, "candidate", "Retail shop")!.features).toHaveLength(0);
    expect(data.features).toHaveLength(4);
  });

  it("stacks household businesses only when the stored hourly split exists", () => {
    const profile = (n: number) => Array(24).fill(n);
    const b = { daily_by_activity_kw: { year5: { "retail shop": profile(1), "candidate, mill": profile(2), "household businesses": profile(3) } } };
    const parts = dayParts(b, 5);
    expect(parts.map((p) => p.values[0])).toEqual([1, 2, 3]);
    expect(parts.find((p) => p.label === "Household businesses")?.color).toBe("--oi-purple");
    expect(parts.reduce((sum, p) => sum + p.values[0], 0)).toBe(6);
    expect(dayParts(b, 1)).toEqual([]);
    expect(dayParts({ daily_by_activity_kw: { year5: { mill: [1, 2] } } }, 5)).toEqual([]);
  });

  it("binds the reviewed copy to dated map evidence, never the run or retrieval date", () => {
    const study = { blocks: { block4: { loads } }, site: { site: { name: "Example place" } } } as unknown as Study;
    const datasets = [{ dataset_id: "overture-places", version: "2026-09-23.0", retrieved_at: "2026-11-18" }] as Dataset[];
    const values = productiveNarrativeValues(study, datasets);
    expect(values.mapped_business_count).toBe("3");
    expect(values.proposed_business_count).toBe("1");
    expect(values.mapped_as_of).toBe("2026-09-23");
    // not held without the run's stored record
    expect(values.place_type).toBeNull();
    expect(values.leading_activities).toBeNull();
    const template = rowsFor("productive", "what-exists-today")[0].shows;
    expect(fill(template, values)).toContain("The map records 3 businesses in Example place");
    expect(fill(template, productiveNarrativeValues(study))).toBe("");
    expect(productiveNarrativeValues(study, [{ ...datasets[0], version: "latest" }]).mapped_as_of).toBeNull();
  });

  it("uses actual saved years and keeps percentiles out of low, central and high comparisons", () => {
    const study = { blocks: { block4: { scenario: "central", parameters: { productive_v2: { value: "found_only" } }, by_year: [
      { year: 5, users: { p50: 27 }, kwh: { p10: 800, p50: 1000.5, p90: 1200 } },
      { year: 1, users: { p50: 3 }, kwh: { p50: 123.4 } },
    ] } } } as unknown as Study;
    const values = productiveNarrativeValues(study);
    expect(values.first_year).toBe("1");
    expect(values.later_year).toBe("5");
    expect(values.kwh_year).toBe("1000.5");
    expect(values.productive_demand_treatment).toContain("only businesses found or supplied");
    expect(values.low_productive_kwh).toBeUndefined();
    expect(fill(rowsFor("productive", "range-of-outcomes")[0].shows, values)).toBe("You have selected the central case.");
  });

  it("withholds the reviewed profit sentence for finance and service-only cases", () => {
    const study = { blocks: {} } as Study;
    const c = { name: "Hammer mill", capex_usd: 1200, margin_usd: 400 };
    const template = rowsFor("productive", "business-cases")[0].shows;
    expect(fill(template, productiveNarrativeValues(study, [], c))).toContain("USD 400 per year");
    expect(fill(template, productiveNarrativeValues(study, [], { ...c, finance: { status: "pre-finance case" } }))).toBe("");
    expect(fill(template, productiveNarrativeValues(study, [], { ...c, capability: { status: "no sales ledger" } }))).toBe("");
  });
});

const venture: Rec = {
  activity_id: "mill", name: "Hammer mill", model: "processing", production: 50, unit: "tonnes",
  revenue_usd: 2000, margin_usd: 400, kwh_year: 900, capex_usd: 1200, payback_months: 36,
  capability: { status: "full" }, in_run: { found: 0, candidate: 1 }, inputs: [],
};

describe("business case display preserves financial qualifications", () => {
  it("shows the selected tariff and the stored revenue without recalculating", () => {
    const result = { stored: true, tariff_usd_kwh: 0.3, business_cases: [venture] };
    const html = renderToStaticMarkup(<StoredBusinessCases result={result} />);
    expect(html).toContain("USD 0.3/kWh");
    expect(html).toContain("36 months");
    expect(html).toContain("Revenue per year");
    expect(html).toContain("not profit forecasts");
    expect(html).not.toContain("data-scrollbox");
    expect(result.business_cases[0]).toEqual(venture);
  });

  it("names missing inputs rather than claiming a missing case never pays back", () => {
    const c = { ...venture, payback_months: null, capability: { status: "not computable", missing: ["revenue_usd"] } };
    expect(renderToStaticMarkup(<StoredBusinessCases result={{ business_cases: [c] }} />)).toContain("not computable (revenue missing)");
  });

  it("does not call the pre-finance energy the financed case's energy", () => {
    const c = { ...venture, kwh_year: 998877, finance: { status: "pre-finance case" } };
    const html = renderToStaticMarkup(<StoredBusinessCases result={{ business_cases: [c] }} />);
    expect(html).toContain("Withheld: use before finance");
    expect(html).not.toContain("998,877");
  });

  it("does not show profits for a case without a sales ledger", () => {
    const c = { ...venture, model: "dryer", capability: { status: "no sales ledger" } };
    const html = renderToStaticMarkup(<StoredBusinessCases result={{ business_cases: [c] }} />);
    expect(html).toContain("does not estimate business profit");
    expect(html).not.toContain("Revenue per year");
    expect(html).not.toContain("Simple payback");
  });

  it("joins bills by the API's key and preserves collected and unallocated amounts", () => {
    const bills = { year: 5, rows: [
      { key: "other", name: "Shop", kind: "found", kwh: 100, usd_year: 30 },
      { key: "mill", name: "Hammer mill", kind: "candidate", kwh: 900, usd_year: 270, collected_usd_year: 243 },
      { key: "unallocated", name: "Not allocated to an activity", kind: "unallocated", kwh: 10, usd_year: 3 },
    ] };
    const html = renderToStaticMarkup(<ProductiveBills bills={bills} activity="mill" paymentRate={0.9} />);
    expect(html).toContain("900 kWh/year");
    expect(html).toContain("243");
    expect(html).toContain("90%");
    expect(html).toContain("Not allocated to an activity");
  });
});
