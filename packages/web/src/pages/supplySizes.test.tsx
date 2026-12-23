// Supply, Sizes as one view: the capacity by source with zeros kept and the battery beside it, the
// energy each source delivers, how the system grows, and the sources considered with one plain
// sentence each from the run's own figures.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Study } from "../study";

vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("../api", () => ({ api: {} }));
import { capacityOf, energyOf, growthOf, sizesAnswer, sizesAnswerWhy, sourceRows, SOURCE_COLOR, WHICH_SIZING } from "./supplySizes";

const v = (value: number, unit = "kW") => ({ value, unit, tag: "default", status: "computed" });
const site = {
  design_year: 6,
  sizes: { pv_kwp: v(112.5, "kWp"), battery_kwh_usable: v(190.4, "kWh"), battery_inverter_kw: v(45.2), genset_kw: v(7.2), gasifier_kw: v(0) },
  energy_kwh: { served: v(120000, "kWh"), pv_used: v(124000, "kWh"), pv_available: v(182400, "kWh"), pv_curtailed: v(58400, "kWh"), battery_discharge: v(66000, "kWh"), genset: v(2400, "kWh"), biomass: v(0, "kWh") },
  shares: { renewable: v(0.98, "share"), diesel: v(0.02, "share"), unserved: v(0, "share"), network_losses: v(0.065, "share") },
  fuel: { litres_per_year: v(1010, "L") },
  lcoe_usd_kwh: v(0.21, "USD/kWh"),
  wind: { default: { status: "no_pass", kw: 0 } },
  biomass: { gensets: [{ genset: "gasifier genset", fuel: "crop residues", status: "computed", budget_kwh: 104000, kw: 0 }] },
};
const b5 = {
  wind: { placements: [{ placement: "plot", classes: [{ hub_m: 18, hub_mean_ms: v(2.84, "m/s"), entry: { threshold_ms: 4.5, passes: false } }] }] },
  hydro: { radius_km: 5, flag: { value: true }, power: { value: null } },
};

describe("Sizes as one view", () => {
  it("shows every source's capacity with zeros kept, and the battery beside them", () => {
    const c = capacityOf(site, site);
    expect(c.sources.map((s) => [s.key, s.kw])).toEqual([
      ["solar", 112.5],
      ["generator", 7.2],
      ["biomass", 0],
      ["wind", 0],
      ["water", 0],
    ]);
    expect(c.battery.kwh?.value).toBe(190.4);
    expect(c.battery.inverter?.value).toBe(45.2);
    // one colour a source, the week's and the months'
    expect(SOURCE_COLOR.solar).toBe("--oi-orange");
    expect(SOURCE_COLOR.battery).toBe("--oi-blue");
  });

  it("splits the year's energy by source on the sizing's own shares, adding up to the whole", () => {
    const e = energyOf(site)!;
    expect(e.parts.map((p) => p.key)).toEqual(["solar", "generator"]);
    expect(e.parts[0].share).toBeCloseTo(0.98, 6);
    expect(e.parts.reduce((t, p) => t + p.share, 0)).toBeCloseTo(1, 6);
    expect(e.served).toBeCloseTo(120000, 1);
  });

  it("gives the sun the renewable share on an output from before the energy by source", () => {
    const old = { ...site, energy_kwh: { served: v(130000, "kWh") } };
    const e = energyOf(old)!;
    expect(e.parts.find((p) => p.key === "solar")?.share).toBeCloseTo(0.98, 6);
    expect(e.parts.find((p) => p.key === "solar")?.label).toBe("Solar");
  });

  it("says why each source was or wasn't built, from the run's own figures, in plain words", () => {
    const rows = sourceRows(site, site, b5);
    const why = Object.fromEntries(rows.map((r) => [r.key, r.why]));
    expect(rows.map((r) => r.key)).toEqual(["solar", "battery", "generator", "biomass", "wind", "water"]);
    expect(why.solar).toBe("98% of the energy delivered over the year, with 32% of what the panels could make spilled when the battery is full and the load is met.");
    expect(why.battery).toMatch(/^Carries 66 MWh a year from the sunny hours into the evening and the night/);
    expect(why.generator).toBe("Covers the hours the sun and the battery cannot: 2% of the energy, about 1010 litres of diesel a year.");
    expect(why.biomass).toBe("Not built: the local fuel could make about 104 MWh a year, but the sun and the battery serve the load for less.");
    expect(why.wind).toBe("Not built: the wind at the plot averages 2.8 m/s at an 18 m hub, under the 4.5 m/s a turbine needs.");
    expect(why.water).toBe("Not sized: streams within 5 km fall enough for a small scheme, but no flow is mapped, so no power can be estimated.");
    // the method's words stay off a reader's page
    for (const w of Object.values(why)) expect(w).not.toMatch(/floor credit|convexity|consumed-only|quick|detailed|MicroGridsPy|preview/i);
  });

  it("says a reading that is off is not considered", () => {
    const rows = sourceRows({ ...site, wind: undefined, biomass: undefined }, site, {});
    const why = Object.fromEntries(rows.map((r) => [r.key, r.why]));
    expect(why.wind).toBe("Not considered: the wind reading is off in Settings, Study options.");
    expect(why.biomass).toBe("Not considered: the biomass reading is off in Settings, Study options.");
  });

  it("draws how the system grows from the final sizing's steps, and nothing for one build", () => {
    const steps = [
      { step: 1, from_year: 1, to_year: 5, pv_kwp: 90.6, battery_kwh: 170.2, genset_kw: 7.2, gasifier_kw: 0 },
      { step: 2, from_year: 6, to_year: 20, pv_kwp: 112.5, battery_kwh: 190.4, genset_kw: 7.2, gasifier_kw: 0 },
    ];
    const study = (swapped: boolean) => ({ swapped, blocks: { block6_mgpy: { sizes_by_step: steps } } }) as unknown as Study;
    const g = growthOf(study(true))!;
    expect(g.x).toEqual(["1 to 5", "6 to 20"]);
    expect(g.series.map((s) => s.label)).toEqual(["Solar kWp", "Battery kWh", "Generator kW"]);
    expect(g.title).toBe("How the system grows, years 1 to 20: solar 90.6 to 112.5 kWp");
    expect(growthOf(study(false))).toBeNull();
  });

  it("leads with what sizes the system, at which tariff, for which year, and no engine", () => {
    const from6 = { year: 6, words: "from year 6", brief: "from year 6", short: "from year 6" };
    expect(sizesAnswer(site, { words: "the cost-covering tariff", usd: 0.547 }, "steps", from6)).toBe(
      "The detailed sizing sizes the system year by year at the cost-covering tariff, USD 0.547/kWh; the sizes shown hold from year 6.",
    );
    expect(sizesAnswer(site, { words: "the offer tariff", usd: 0.104 }, "first")).toBe(
      "A first estimate sizes the system at the offer tariff, USD 0.104/kWh, for year 6, the year of largest demand.",
    );
    expect(sizesAnswerWhy("steps")).toBe(WHICH_SIZING);
    expect(WHICH_SIZING).toMatch(/^The quick sizing finds the tariff; the detailed sizing then sizes PV, the battery and the diesel at that tariff, and those are the sizes shown\. Where wind, biomass or a hydro scheme/);
    expect(sizesAnswerWhy("first")).toMatch(/^These are the quick sizing's figures until the detailed sizing is in\. The quick sizing finds/);
    for (const t of [sizesAnswer(site, null, "steps", from6), sizesAnswerWhy("first")]) expect(t).not.toMatch(/MicroGridsPy|MGPy|preview|re-cost/);
  });

  it("says the year of largest demand is sized once where no final sizing comes", () => {
    expect(sizesAnswer(site, { words: "the offer tariff", usd: 0.104 }, "once")).toBe(
      "The detailed sizing sizes the system for year 6, the year of largest demand, at the offer tariff, USD 0.104/kWh.",
    );
  });

  it("renders without a run's battery figures", () => {
    const html = renderToStaticMarkup(<>{sourceRows({ sizes: {} }, {}, {}).map((r) => r.why).join(" ")}</>);
    expect(html).toContain("No battery: the run sizes none.");
  });
});
