import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ofRun } from "../fixtures/example";
import { applianceText, blankWhy, kwhMonth, typesValues, type HouseholdTypes } from "../householdTypes";
import { fill, rowsFor } from "../narrative";
import { RunsList, TypesTable, plainBasis, plainSteps } from "./HouseholdsByType";
import { READER_RULE } from "../readerRule";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

const VILLAGE = ofRun<HouseholdTypes>("/households/by-type?bundle=central&year=1");
// a smaller place: one household at 200 W, held back, and the next type held back with it
const SMALL: HouseholdTypes = {
  ...VILLAGE,
  types: [47, 28, 17, 1].map((households, i) => {
    const t = VILLAGE.types![i];
    const few = i >= 2;
    return { ...t, households, few_households: few, connected: few ? null : t.connected, kwh_year: few ? null : t.kwh_year, kwh_year_per_connected: few ? null : t.kwh_year_per_connected } as typeof t;
  }),
};
// a place whose year has cooling months, with the fans each type then runs
const COOLED: HouseholdTypes = {
  ...VILLAGE,
  cooling_months: true,
  types: VILLAGE.types!.map((t) => ({ ...t, cooling_appliances: [{ appliance: "fan", units: 2, rated_w: 50 }] })),
};

// Demand, Households by group
describe("Households by group", () => {
  it("lists the example village's types in year 1", () => {
    expect(VILLAGE.year).toBe(1);
    expect(VILLAGE.types?.map((t) => [t.type, t.households])).toEqual([
      ["25 W", 200],
      ["50 W", 106],
      ["100 W", 74],
      ["200 W", 24],
      ["500 W", 3],
    ]);
  });

  it("shows no figures for a type of fewer than 3 households, nor for the one held back with it", () => {
    const [t25, t50, t100, t200] = SMALL.types ?? [];
    expect([t25, t50, t100, t200].map((t) => [t.type, t.households, t.few_households])).toEqual([
      ["25 W", 47, false],
      ["50 W", 28, false],
      ["100 W", 17, true],
      ["200 W", 1, true],
    ]);
    expect(blankWhy(t200)).toBe("Not shown: fewer than 3 households");
    expect(blankWhy(t100)).toBe("Not shown, so the smaller type's can't be worked out from the total");
    expect(blankWhy(t25)).toBeNull();
    expect(kwhMonth(t100)).toBeNull();
    const html = renderToStaticMarkup(<TypesTable d={SMALL} />);
    expect(html).toContain('data-type="200 W" data-few="true"');
    expect(html).toContain("Not shown: fewer than 3 households");
    // the appliances are the tier's, shown for every type, few or not
    expect(renderToStaticMarkup(<RunsList d={SMALL} />)).toContain("light bulbs 4 × 20 W");
  });

  it("gives each type's kWh a month per connected household, and the site's totals", () => {
    const [t25] = VILLAGE.types ?? [];
    expect(kwhMonth(t25)).toBeCloseTo(2446.08 / 67.2 / 12, 9);
    const html = renderToStaticMarkup(<TypesTable d={VILLAGE} />);
    expect(html).toContain("<th>All households</th>");
    expect(html).toContain("407");
    expect(html).toContain("12,667");
    expect(html).not.toContain("Not shown");
    expect(html).not.toContain("hh_");
  });

  it("names each appliance with its count and power, and the cooling ones only in cooling months", () => {
    expect(applianceText({ appliance: "light bulb", units: 3, rated_w: 20 })).toBe("light bulbs 3 × 20 W");
    expect(applianceText({ appliance: "radio", units: 1, rated_w: 10 })).toBe("radio 10 W");
    expect(applianceText({ appliance: "iron", units: 1, rated_w: 1000, note: "weekends" })).toBe("iron 1000 W (weekends)");
    expect(applianceText({ appliance: "phone charger", units: 2, rated_w: 7 })).toBe("phone chargers 2 × 7 W");
    const cooled = renderToStaticMarkup(<RunsList d={COOLED} />);
    expect(COOLED.cooling_months).toBe(true);
    expect(cooled).toContain("in the cooling months also fans 2 × 50 W");
    const none = renderToStaticMarkup(<RunsList d={{ ...COOLED, cooling_months: false }} />);
    expect(none).not.toContain("cooling months");
  });

  it("puts the server's basis in a reader's words", () => {
    for (const d of [VILLAGE, SMALL]) {
      const plain = plainBasis(d.basis);
      for (const { pattern } of READER_RULE) expect(plain).not.toMatch(pattern);
      expect(plain).not.toMatch(/\bRAMP\b|`/);
      for (const { pattern } of READER_RULE) expect(plainSteps(d.basis)).not.toMatch(pattern);
    }
    expect(plainBasis(VILLAGE.basis)).toContain("The run's households at its median draw");
    // a step's number, a code name and the library's short name, each in words
    const raw = "Block 3's households at the bundle's median draw (`tier_for_power`), hours of use from the RAMP library.";
    expect(plainBasis(raw)).toBe("The demand step's households at the case's median draw, hours of use from the Household use through the day library.");
    expect(plainSteps(VILLAGE.rule ?? "")).toMatch(/^Households appear only summed by type/);
  });

  it("fills the tab's sentence from the types that show their use", () => {
    // The row, with its unit at the end and what a type's watts are
    const [row] = rowsFor("demand", "households-by-group");
    expect(fill(row.shows, typesValues(VILLAGE))).toBe(
      "5 kinds of household, by the power their connection allows, from 25 W at 3 kWh a month to 500 W at 60.7 kWh a month.",
    );
    // where the 100 W and 200 W types show no use, the sentence runs to 50 W
    const v = typesValues(SMALL);
    expect([v.n_types, v.low_type, v.high_type]).toEqual(["4", "25 W", "50 W"]);
    expect(typesValues(null).n_types).toBeNull();
    expect(typesValues({ status: "unavailable", version: 1, basis: "" }).n_types).toBeNull();
  });
});
