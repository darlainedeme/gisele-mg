// The day by type: the stack adds up to the saved plan's own hours, found apart from placed, each
// type in its fixed colour; the harvest day scales the crop machines; the table counts each type,
// found and placed, for the year.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { OI } from "./legends";
import type { FC } from "../types";
import { colourKeys, yearPlacements, type ActivitiesAnswer, type ActivityRow } from "./productiveActivities";
import { dayStack, monthsWords, ProductiveDayByType, typeRows } from "./productiveDay";
import { energyWords, usersSplit } from "../productiveView";

vi.mock("../api", () => ({ api: {} }));

const row = (activity: string, origin: ActivityRow["origin"], sector: string | null, count: number, kwh: number): ActivityRow => ({
  activity, name: activity === "new_entrepreneurs" ? "Household businesses" : activity, origin, origin_words: origin, count, kwh_year: kwh,
  source: "", rules: [], found_from: null, card: { in_run: null, year: 5 }, sector,
});

const answer = (rows: ActivityRow[]): ActivitiesAnswer => ({
  stored: true, year: 5, years: [1, 2, 3, 4, 5], cards_year: 5, item12: true, rows,
  by_origin: {}, total: { count: rows.reduce((s, r) => s + (r.count ?? 0), 0), kwh_year: rows.reduce((s, r) => s + r.kwh_year, 0) },
  origins: { found: "found on the map", screen: "placed by the resource screen", plan: "placed from the household density", households: "counted from households" },
  note: "",
});

const hours = (from: number, to: number, kw: number) => Array.from({ length: 24 }, (_, h) => (h >= from && h < to ? kw : 0));
const sum = (v: number[]) => v.reduce((a, b) => a + b, 0);

// one found shop, three placed shops, one mill placed by the screen and five household businesses
const A = answer([
  row("shop", "found", "trade and services", 1, 365),
  row("hammer_mill", "screen", "agro-processing", 1, 3650),
  row("shop", "plan", "trade and services", 3, 730),
  row("new_entrepreneurs", "households", null, 5, 365),
]);
const RECORD = {
  v2: {
    loads: [
      { activity_id: "shop", daily_kwh: 1, kw: hours(8, 18, 0.1) },
      { activity_id: "hammer_mill", daily_kwh: 10, kw: hours(6, 11, 2) },
    ],
    business_cases: [{ activity_id: "hammer_mill", monthly_factor: [0.95, 0.95, 0.95, 0.95, 1.15, 1.15, 1.15, 0.95, 0.95, 0.95, 0.95, 0.95] }],
    calendar: { main_harvest_months: [5, 6, 7] },
  },
  by_year: {
    "5": {
      daily_by_class_kw: {
        // the found shop's saved day is flat, not the catalogue's: the stack follows the saved one
        found: new Array(24).fill(1 / 24),
        candidates: hours(6, 18, 0).map((_, h) => (h >= 6 && h < 11 ? 2 : 0) + (h >= 8 && h < 18 ? 0.2 : 0)),
        household_entrepreneurs: hours(18, 22, 0.25),
      },
    },
  },
};

describe("the day by type", () => {
  it("adds up, hour by hour, to the saved plan's own day", () => {
    const s = dayStack(A, RECORD)!;
    const cls = RECORD.by_year["5"].daily_by_class_kw;
    for (let h = 0; h < 24; h++) {
      const found = sum(s.bands.map((b) => b.found[h]));
      const placed = sum(s.bands.map((b) => b.placed[h]));
      expect(found).toBeCloseTo(cls.found[h], 9);
      expect(placed).toBeCloseTo(cls.candidates[h], 9);
      expect(s.households![h]).toBeCloseTo(cls.household_entrepreneurs[h], 9);
    }
  });

  it("keeps found apart from placed, in each type", () => {
    const s = dayStack(A, RECORD)!;
    const trade = s.bands.find((b) => b.key === "trade and services")!;
    const agro = s.bands.find((b) => b.key === "agro-processing")!;
    expect(sum(trade.found)).toBeCloseTo(1, 9);
    expect(sum(trade.placed)).toBeCloseTo(2, 9);
    expect(sum(agro.found)).toBe(0);
    expect(sum(agro.placed)).toBeCloseTo(10, 9);
  });

  it("gives each type one colour for good, whatever the rows' order", () => {
    const reversed = answer([...A.rows].reverse());
    expect(colourKeys(A).map((k) => k.key)).toEqual(colourKeys(reversed).map((k) => k.key));
    const colour = new Map(colourKeys(A).map((k) => [k.key, k.colour]));
    expect(colour.get("trade and services")).toEqual(OI.blue);
    expect(colour.get("agro-processing")).toEqual(OI.purple);
  });

  it("runs the crop machines harder on a harvest day", () => {
    const avg = dayStack(A, RECORD, "average")!;
    const harvest = dayStack(A, RECORD, "harvest")!;
    const mill = (s: typeof avg) => sum(s.bands.find((b) => b.key === "agro-processing")!.placed);
    expect(mill(harvest)).toBeCloseTo(mill(avg) * 1.15, 9);
    expect(harvest.seasonal).toEqual(["hammer_mill"]);
    expect(avg.seasonal).toEqual([]);
    expect(monthsWords(harvest.harvestMonths)).toBe("May to July");
  });

  it("counts each type, found and placed, and household businesses apart", () => {
    const rows = typeRows(A);
    const trade = rows.find((r) => r.key === "trade and services")!;
    expect([trade.found, trade.placed, trade.foundKwh, trade.placedKwh]).toEqual([1, 3, 365, 730]);
    expect(rows[rows.length - 1]).toMatchObject({ key: "households", placed: 5, placedKwh: 365 });
  });

  it("draws a found business stored with an older type in its type's colour", () => {
    const loads = { type: "FeatureCollection", features: [
      { type: "Feature", properties: { status: "existing_untyped", type_id: "retail_shop" }, geometry: { type: "Point", coordinates: [35, -16] } },
      { type: "Feature", properties: { status: "existing_untyped", type_id: "milling" }, geometry: { type: "Point", coordinates: [35.001, -16] } },
    ] } as unknown as FC;
    const two = answer([...A.rows, row("hammer_mill", "found", "agro-processing", 1, 100)]);
    const keys = yearPlacements(two, null, loads).features.map((f) => (f.properties as Record<string, unknown>).key);
    expect(keys).toEqual(["trade and services", "agro-processing"]);
  });

  it("rounds the headline's energy and splits its users", () => {
    expect(energyWords(66124.1)).toBe("66 MWh");
    expect(energyWords(192687.7)).toBe("193 MWh");
    expect(energyWords(1244)).toBe("1.2 MWh");
    expect(energyWords(453)).toBe("450 kWh");
    expect(usersSplit(394, 43, 194)).toBe("394 users (43 found on the map, 157 placed by the tool and 194 household businesses with no dot on the map)");
    expect(usersSplit(27, 3, 0)).toBe("27 users (3 found on the map and 24 placed by the tool)");
    expect(usersSplit(5, 5, 0)).toBe("5 users");
  });

  it("is absent where the run keeps no plan", () => {
    expect(dayStack(A, null)).toBeNull();
  });

  it("draws placed businesses hatched and the table with its total", () => {
    const html = renderToStaticMarkup(<ProductiveDayByType a={A} record={RECORD} />);
    expect(html).toContain('data-testid="productive-day-by-type"');
    expect(html).toContain("data-hatch");
    expect(html).toContain('aria-label="Typical day"');
    expect(html).toContain("All, year 5");
  });
});
