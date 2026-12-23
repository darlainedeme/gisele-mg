
import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { fill, rowsFor } from "./narrative";
import { businessValues, capacityText, inMozambique, resourceValues, stepValues, supplyValues } from "./narrativeSystem";
import type { Study } from "./study";

const V = (value: number) => ({ value, tag: "default", status: "computed", unit: null, note: null, sources: [], band: null });
const study = (blocks: Record<string, unknown>, country = "MOZ"): Study =>
  ({ site: { site: { name: "Somewhere", country: { value: country } } }, status: { run: { params: {} }, blocks: [] }, blocks }) as unknown as Study;

describe("the country comparisons", () => {
  it("show in a Mozambique study since the hold was lifted", () => {
    expect(inMozambique(study({}))).toBe("");
    expect(inMozambique(study({}, "KEN"))).toBeNull();
    // the hold's switch still drops them everywhere
    expect(inMozambique(study({}), true)).toBeNull();
  });

  it("show in a Mozambique study only, whole or not at all", () => {
    const [sun] = rowsFor("resource", "sun");
    const values = (s: Study) => ({ site: "Somewhere", kwh_per_kw: "1,650", low_month: "June", ...resourceValues(s, "sun"), in_mozambique: inMozambique(s) });
    const moz = fill(sun.shows, values(study({})));
    expect(moz).toContain("Mozambique's solar PV electricity potential at 22,024 TWh per year, about 3.4% of the 656,728 TWh per year");
    expect(moz).toMatch(/^At Somewhere, the estimated solar output is 1,650 kWh per installed kilowatt each year, with June the weakest month\. /);
    // elsewhere the dated sentence goes whole, never its second half alone
    expect(fill(sun.shows, values(study({}, "KEN")))).toBe("At Somewhere, the estimated solar output is 1,650 kWh per installed kilowatt each year, with June the weakest month.");
  });
});

describe("what a sizing builds", () => {
  it("names each part in its unit, those above 0 only, the generator last", () => {
    expect(capacityText({ pv: 46.43, battery: 69.97, genset: 2.157, wind: 0, biomass: 6.765, hydro: null })).toBe(
      "46.4 kW of solar panels, 70 kWh of batteries, 6.8 kW of biomass gensets and a 2.2 kW generator",
    );
    expect(capacityText({ pv: 0, battery: 0 })).toBeNull();
  });

  it("reads MicroGridsPy's steps as the first step and what each later one adds", () => {
    const steps = [
      { step: 1, from_year: 1, pv_kwp: 40, battery_kwh: 55, genset_kw: 2.5 },
      { step: 2, from_year: 6, pv_kwp: 42, battery_kwh: 55, genset_kw: 2.5 },
      { step: 3, from_year: 11, pv_kwp: 42, battery_kwh: 55, genset_kw: 2.5 },
    ];
    expect(stepValues(steps)).toEqual({
      initial_capacity_summary: "40 kW of solar panels, 55 kWh of batteries and a 2.5 kW generator",
      expansion_summary: "2 kW of solar panels from year 6",
    });
    expect(stepValues([steps[0], { ...steps[0], step: 2, from_year: 6 }]).expansion_summary).toBe("no further capacity within the study period");
    expect(stepValues([])).toEqual({});
  });
});

describe("Supply's week and its rules", () => {
  const b6 = {
    design_year: 6,
    sizes: { pv_kwp: V(40), battery_kwh_usable: V(60), genset_kw: V(2) },
    shares: { unserved: V(0.002) },
    energy_kwh: { load_at_meters: V(80000) },
    first_week: { load: [10, 10], pv_used: [6, 4], battery_net: [-2, 6], genset: [0, 4] },
    parameters: { max_unserved_share: V(0.01) },
    power_floor: { floor_kw: 26.27, imposed: true, shortfall_kw: 0 },
  };

  it("gives each source's share of the week's supply, the battery's discharge only, summing to 100%", () => {
    const v = supplyValues(study({ block6: b6 }));
    expect(v.hourly_supply_summary).toBe("solar panels 50%, the battery 30% and the generator 20% of the energy supplied");
    expect(v.week_label).toBe("the first week of year 6");
    expect(v.annual_served_kwh).toBe("79,840");
    expect(v.served_share_pct).toBe("99.8");
  });

  it("says whether the design meets the rules it was sized to", () => {
    expect(supplyValues(study({ block6: b6 }))).toMatchObject({
      service_rule_result: "meets",
      binding_service_rules: "unserved energy of at most 1% of demand and a power floor of 26.3 kW",
    });
    // the flag as the run stores it, a tagged value
    expect(supplyValues(study({ block6: { ...b6, power_floor: { ...b6.power_floor, imposed: V(1) && { ...V(0), value: true } } } })).binding_service_rules).toBe(
      "unserved energy of at most 1% of demand and a power floor of 26.3 kW",
    );
    const short = { ...b6, power_floor: { ...b6.power_floor, shortfall_kw: 1.2 } };
    expect(supplyValues(study({ block6: short })).service_rule_result).toBe("does not meet");
    const unchecked = { ...b6, shares: {} };
    expect(supplyValues(study({ block6: unchecked })).service_rule_result).toBe("has not yet been checked against");
  });
});

describe("Business model's offers", () => {
  it("gives the cost-covering tariff only where price and uptake meet", () => {
    const aff = (status: string) => ({ status, fixed_point: { tariff_usd_kwh: 0.99, connection_share_p50: 0.537 }, at_offer: { connection_share_p50: 0.557 } });
    const met = businessValues(study({ affordability: aff("fixed_point") }), "central", null);
    expect([met.cost_covering_tariff_usd, met.cost_covering_share, met.offer_share]).toEqual(["0.99", "54%", "56%"]);
    const never = businessValues(study({ affordability: aff("least_subsidy") }), "central", null);
    expect(never.cost_covering_tariff_usd).toBeUndefined();
  });

  it("names the package studied and leaves the gap after it out, as it is not stored yet", () => {
    const b9 = { subsidies: { rows: [{ instruments: ["operating_subsidy", "capital_grant"], per_connection_usd: 3058.59, reaches: true }] } };
    const v = businessValues(study({ block9: b9 }), "central", null);
    expect(v.support_package_summary).toBe("operating subsidy and capital grant, USD 3,059 per connection");
    const [row] = rowsFor("business", "closing-the-gap");
    expect(fill(row.shows, v)).toBe(
      "The support package studied here includes operating subsidy and capital grant, USD 3,059 per connection. The page separates an upfront grant from operating support each year and shows which costs each one changes.",
    );
  });
});


it("does not describe missing accounts as zero cash or payments", () => {
  const annual = { year: [0, 1], project_real_usd: [-1000, null], equity_real_usd: [-500, -50], debt_service_real_usd: [0, 10] };
  const values = businessValues(study({}), "central", annual);
  expect(values.cash_low_usd).toBeUndefined();
  expect(values.payer_summary).toBeNull();
  expect(values.recipient_summary).toContain("a further USD 50");
  const missing = businessValues(study({}), "central", { year: [0, 1] });
  expect(missing.recipient_summary).toBeNull();
});
