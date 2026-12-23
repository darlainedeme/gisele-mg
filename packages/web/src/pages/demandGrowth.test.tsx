import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GrowthChart, growthSeries, growthTitle, growthVerb } from "./demandGrowth";
import type { YearRow } from "../types";

const band = (p50: number) => ({ p10: p50 * 0.9, p50, p90: p50 * 1.1 });
const year = (y: number, households: number, publicKwh = 2190): YearRow =>
  ({
    year: y,
    households: 1195,
    connected: band(600),
    connection_share: band(0.5),
    residential_kwh: band(households),
    public_kwh: publicKwh,
    peak_kw: band(40),
    peak_kw_with_margin_and_losses: band(50),
  }) as YearRow;

const VILLAGE = [34004.88, 52000, 65000, 72000, 77105.44, 83273.87, 83273.87, 83273.87, 83273.87, 83273.87].map((kwh, i) => year(i + 1, kwh));

// Demand, Growth over the years
describe("Growth over the years", () => {
  it("stacks each year's use by customer class, in MWh", () => {
    const [households, publicBuildings] = growthSeries(VILLAGE);
    expect(households.label).toBe("Households");
    expect(publicBuildings.label).toBe("Public buildings");
    expect(households.values[0]).toBeCloseTo(34.005, 3);
    expect(publicBuildings.values[0]).toBeCloseTo(2.19, 3);
    expect(households.values).toHaveLength(10);
  });

  it("says in its title when use levels off", () => {
    expect(growthTitle(VILLAGE)).toBe("Use levels off at 85.5 MWh a year from year 6");
  });

  it("says when use still grows in the last year", () => {
    const growing = [10000, 20000, 30000].map((kwh, i) => year(i + 1, kwh, 0));
    expect(growthTitle(growing)).toBe("Use still grows in year 3, to 30 MWh");
  });

  // Use that falls never "levels off from year 1"
  it("says when use falls, from year 1 or from its peak", () => {
    const falling = [30000, 20000, 10000].map((kwh, i) => year(i + 1, kwh, 0));
    expect(growthTitle(falling)).toBe("Use falls from 30 MWh in year 1 to 10 MWh by year 3");
    const peaked = [10000, 30000, 30000, 20000].map((kwh, i) => year(i + 1, kwh, 0));
    expect(growthTitle(peaked)).toBe("Use peaks at 30 MWh in year 2 and falls to 20 MWh by year 4");
    // a dip that comes back is not a fall: it levels off once every year stays within 1%
    const dip = [10000, 20000, 15000, 20000, 20100].map((kwh, i) => year(i + 1, kwh, 0));
    expect(growthTitle(dip)).toBe("Use levels off at 20.1 MWh a year from year 4");
    // flat from the start levels off from year 1
    expect(growthTitle([20000, 20000, 20000].map((kwh, i) => year(i + 1, kwh, 0)))).toBe("Use levels off at 20 MWh a year from year 1");
  });

  it("says which way use goes for the opening sentence", () => {
    expect(growthVerb(VILLAGE)).toBe("grows");
    expect(growthVerb([30000, 10000].map((kwh, i) => year(i + 1, kwh, 0)))).toBe("falls");
    expect(growthVerb([20000, 20100].map((kwh, i) => year(i + 1, kwh, 0)))).toBe("stays level");
    expect(growthVerb([year(1, 1)])).toBeNull();
  });

  it("names no finding with no years", () => {
    expect(growthTitle([])).toBe("Use by year");
  });

  it("draws one stacked bar a year from the kit, with its legend", () => {
    const html = renderToStaticMarkup(<GrowthChart years={VILLAGE} />);
    expect(html).toContain("Use levels off at 85.5 MWh a year from year 6");
    expect(html).toContain("Households");
    expect(html).toContain("Public buildings");
  });
});
