// Demand: the day and the years by class and by end use, read as the run stored them.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ofRun } from "../fixtures/example";
import type { BundleResult } from "../types";
import { DayByEndUse, EndUseNote, NotSplit, YearsChart, endUseSeries, endUseTitle, yearsLead, yearsSeries, yearsTitle, type DayBreakdown, type DemandYears } from "./demandBreakdown";
import { DayByClass, daySeries, withParts, type DemandDay } from "./demandDay";

vi.mock("../api", () => ({ api: {} }));

const years = ofRun<Extract<DemandYears, { status: "available" }>>("/demand/years?bundle=central");
const stored = ofRun<DemandDay>("/demand/day?bundle=central");
const split = stored.breakdown as Extract<DayBreakdown, { status: "available" }>;
// productive use as the sum of its two parts, so that the stored figures' rounding can't matter
const whole = (y: "year1" | "year5") => {
  const [businesses, households] = Object.values(split.productive_use_parts[y]!);
  return { ...stored.years[y]!, "productive use": businesses.map((v, h) => v + households[h]) };
};
const day = { ...stored, years: { year1: whole("year1"), year5: whole("year5") } } as DemandDay;

describe("the years by class and by end use", () => {
  it("stacks each class that carries any use, productive use by its two parts", () => {
    expect(yearsSeries(years, "class").map((s) => s.label)).toEqual(["Households", "Public buildings", "Businesses", "Household entrepreneurs"]);
  });

  it("stacks each end use that carries any use, in the route's order", () => {
    expect(yearsSeries(years, "end_use").map((s) => s.label)).toEqual([
      "Lighting",
      "Appliances",
      "Cooling",
      "Refrigeration",
      "Water heating",
      "Public services",
      "Productive activities",
    ]);
  });

  it("adds up to each year's total in both views", () => {
    for (const view of ["class", "end_use"] as const) {
      const s = yearsSeries(years, view);
      years.by_year.forEach((y, i) => {
        expect(s.reduce((a, x) => a + (x.values[i] ?? 0), 0)).toBeCloseTo(y.total_kwh / 1000, 5);
      });
    }
  });

  it("states the finding and the largest part of the last year", () => {
    expect(yearsTitle(years)).toBe("Use peaks at 43.6 MWh in year 12 and falls to 43 MWh by year 20");
    expect(yearsLead(years, "class")).toMatch(/^In year 20, households use \d+% of the 43 MWh\.$/);
    expect(yearsLead(years, "end_use")).toMatch(/^In year 20, productive activities takes \d+% of the 43 MWh\.$/);
    const html = renderToStaticMarkup(<YearsChart d={years} view="end_use" />);
    expect(html).toContain("years-by-end_use");
    expect(html).toContain("Use peaks at 43.6 MWh in year 12 and falls to 43 MWh by year 20");
  });
});

describe("the day by end use", () => {
  it("draws years 1 and 5 on one axis, each end use that carries load", () => {
    expect(endUseSeries(split.end_uses.year1!).map((s) => s.label)).toEqual([
      "Lighting",
      "Appliances",
      "Cooling",
      "Refrigeration",
      "Water heating",
      "Public services",
      "Productive activities",
    ]);
    expect(endUseTitle(split.end_uses.year1!, "year1")).toMatch(/^Year 1's [\d.]+ kW peak at \d\d:00: [a-z ]+ \d+% of it$/);
    const html = renderToStaticMarkup(<DayByEndUse b={split} />);
    expect(html).toContain("day-end-use-year1");
    expect(html).toContain("day-end-use-year5");
  });

  it("adds up to the same day as the classes", () => {
    for (const y of ["year1", "year5"] as const) {
      const uses = Object.values(split.end_uses[y]!);
      const classes = Object.values(day.years[y]!);
      for (let h = 0; h < 24; h++) {
        expect(uses.reduce((a, v) => a + v[h], 0)).toBeCloseTo(classes.reduce((a, v) => a + v[h], 0), 4);
      }
    }
  });

  it("says the split is an estimate, tagged, with its method and source on hover", () => {
    const html = renderToStaticMarkup(<EndUseNote est={split.end_use_estimate} />);
    expect(html).toContain("The households&#x27; split by end use is an estimated split by end use (proxy)");
    expect(html).toMatch(/title="Each service level&#x27;s hourly load is split by the appliances.*Source: RAMP household archetypes 1\.0\.0/);
  });
});

describe("the day by class, productive use by its parts", () => {
  it("draws businesses and household entrepreneurs in productive use's place where they add up to it", () => {
    const parts = split.productive_use_parts.year1!;
    const classes = withParts(day.years.year1!, parts);
    expect(Object.keys(classes)).not.toContain("productive use");
    expect(daySeries(classes).map((s) => s.label).slice(-2)).toEqual(["Businesses", "Household entrepreneurs"]);
    // parts that do not add up leave productive use whole
    const off = { ...parts, businesses: parts.businesses.map((v) => v + 1) };
    expect(withParts(day.years.year1!, off)).toBe(day.years.year1);
    expect(withParts(day.years.year1!, undefined)).toBe(day.years.year1);
  });

  it("splits it on the chart where the day's answer carries the breakdown", () => {
    const r = { by_year: [], daily_profile_kw: { year1_p50: [] } } as unknown as BundleResult;
    expect(renderToStaticMarkup(<DayByClass r={r} day={day} />)).toContain("Businesses");
    const before = { ...day, breakdown: { status: "not_stored", reason: "x" } } as DemandDay;
    const html = renderToStaticMarkup(<DayByClass r={r} day={before} />);
    expect(html).toContain("Productive use");
    expect(html).not.toContain("Businesses");
  });

  it("says why a run from before shows no split, in the route's own words", () => {
    const html = renderToStaticMarkup(<NotSplit reason="This run was made before demand was split by end use." testid="t" />);
    expect(html).toContain("This run was made before demand was split by end use. A newer run splits it by end use");
  });
});
