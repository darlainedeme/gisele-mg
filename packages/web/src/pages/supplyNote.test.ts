// The Supply page's sizing note names block 3's safety margin only when block 6 served it, with its
// Study options switch on. Off, the default, the margin's line reads 0 and the note gives the
// meters' load and the network's losses alone.

import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null, SITE_POINTS: {}, kindPoints: () => [] }));

import { floorNote, loadNote } from "./Supply";

const v = (value: number) => ({ value, unit: "kWh/year", tag: "default" });

function block(margin: number | null, lost: number | null) {
  return {
    energy_kwh: {
      load_at_meters: v(153603.3),
      ...(margin === null ? {} : { safety_margin: v(margin) }),
    },
    ...(lost === null ? {} : { network_losses: { annual_kwh: v(lost) } }),
  };
}

describe("the sizing note's load", () => {
  it("leaves the margin out with the switch off, its line at 0", () => {
    const off = loadNote(block(0, 15377.3));
    expect(off).not.toContain("safety margin");
    expect(off).toContain("the meters' 153,603");
    expect(off).toContain("153,603 kWh plus the network's losses, 15,377 kWh a year");
    expect(loadNote(block(0, null))).toBe("");
    // a run from before the margin's line was there
    expect(loadNote(block(null, 15377.3))).not.toContain("safety margin");
  });

  it("names the margin's kWh with the switch on", () => {
    const on = loadNote(block(15360.3, 15377.3));
    expect(on).toContain("the demand step's safety margin on it, 15,360 kWh, plus the network's losses");
    expect(loadNote(block(15360.3, null))).toContain("plus the demand step's safety margin on it, 15,360 kWh a year");
  });
});

// The power floor beside the sizes: the design year's floor with its parts and the firm power that
// carries it; off in Study options, whether the sizing meets it; on MicroGridsPy's sizing, its
// check, not a floor it was sized on.

const kw = (value: number) => ({ value, unit: "kW", tag: "default", status: "computed" });

function floored(imposed: boolean, binds: boolean, firm: number, short: number) {
  return {
    power_floor: {
      imposed: { value: imposed, tag: "default", status: "computed" },
      binds: { value: binds, tag: "default", status: "computed" },
      floor_kw: kw(14.3),
      hourly_peak_kw: kw(13.861),
      coincidence_factor: { value: 1.165434, tag: "default", status: "computed" },
      households: { value: 106.5, unit: "households", tag: "default", status: "computed" },
      firm_kw: kw(firm),
      shortfall_kw: kw(short),
    },
  };
}

describe("the power floor's line", () => {
  it("prints the biomass gensets' conditional credit apart from the firm power", () => {
    // An annual cap is not firm, so its credit is named apart, as a D conditional-availability case
    const run = floored(true, true, 2.5, 0);
    const pf = { ...run.power_floor, conditional_credit_kw: kw(21.7) };
    const on = floorNote({ power_floor: pf });
    expect(on).toContain(
      "The battery inverter and the generator, 2.5 kW, carry it with the biomass gensets' conditional credit, 21.7 kW (a D conditional-availability case, not firm power)",
    );
    const off = floorNote({ power_floor: { ...pf, imposed: { value: false, tag: "default", status: "computed" } } });
    expect(off).toContain("generator carry 2.5 kW with the biomass gensets' conditional credit, 21.7 kW");
    // a run without biomass says nothing of it
    expect(floorNote(floored(true, true, 14.3, 0))).not.toContain("conditional");
  });

  it("says the gasifier on the seasonal residue limit counts for none of the floor", () => {
    // A season with no fuel earns no credit
    const run = floored(true, true, 2.5, 0);
    const pf = { ...run.power_floor, conditional_credit_kw: kw(0.9) };
    const biomass = {
      gensets: [
        { pool: "residues", firm_credit_kw: 0, firm_credit_note: "no power floor credit with the seasonal residue limit" },
        { pool: "dung", firm_credit_kw: 0.9 },
      ],
    };
    const on = floorNote({ power_floor: pf, biomass });
    expect(on).toContain(
      "the biomass gensets' conditional credit, 0.9 kW (a D conditional-availability case, not firm power; the gasifier on the seasonal residue limit counts for none of it, since its cohorts leave days with no usable residue)",
    );
    // without cohorts the line is 10.7's
    const annual = floorNote({ power_floor: pf, biomass: { gensets: [{ pool: "residues", firm_credit_kw: 0.5 }] } });
    expect(annual).toContain("(a D conditional-availability case, not firm power)");
    expect(annual).not.toContain("seasonal");
  });

  it("names the floor, its parts and the firm power that carries it", () => {
    const on = floorNote(floored(true, true, 14.3, 0));
    expect(on).toContain("Power floor 14.3 kW: the design year's hourly peak, 13.9 kW");
    expect(on).toContain("the demand step's coincidence factor, 1.17 at 107 households (a placeholder table)");
    expect(on).toContain("The battery inverter and the generator, 14.3 kW, carry it; the least-cost sizing without it would carry less.");
    expect(floorNote(floored(true, false, 18.6, 0))).toContain("carry it, as the least-cost sizing does without it.");
  });

  it("names the hourly peak, and block 3's factor not applied, with the coincidence uplift off", () => {
    const run = floored(true, true, 14.3, 0);
    const pf = {
      ...run.power_floor,
      floor_kw: kw(13.861),
      coincidence_factor: { value: 1, tag: "default", status: "computed" },
      coincidence_uplift: { value: false, tag: "default", status: "computed" },
      block3_coincidence_factor: { value: 1.165434, tag: "default", status: "computed" },
    };
    const line = floorNote({ power_floor: pf });
    expect(line).toContain("Power floor 13.9 kW: the design year's hourly peak of what the supply serves, 13.9 kW");
    expect(line).toContain("(the coincidence uplift is off in Study options; the demand step's factor at 107 households would be 1.17, a placeholder table)");
    expect(line).not.toContain("lifted by");
  });

  it("names the night hours the floor is taken over", () => {
    const run = floored(true, true, 14.3, 0);
    const pf = {
      ...run.power_floor,
      floor_kw: kw(12.4),
      night_hours: { value: "18:00 to 05:00", tag: "default", status: "computed" },
      coincidence_factor: { value: 1, tag: "default", status: "computed" },
      coincidence_uplift: { value: false, tag: "default", status: "computed" },
      block3_coincidence_factor: { value: 1.165434, tag: "default", status: "computed" },
    };
    const line = floorNote({ power_floor: pf });
    expect(line).toContain(
      "Power floor 12.4 kW: the design year's night-time peak of what the supply serves, over 18:00 to 05:00, the hours with no PV all year (the day's peak is 13.9 kW)",
    );
    expect(line).toContain("the coincidence uplift is off in Study options, and the demand step's factor at 107 households would be 1.17 (a placeholder table)");
  });

  it("says whether the sizing meets it with the switch off", () => {
    const off = floorNote(floored(false, true, 11.747, 2.403));
    expect(off).toContain("not imposed (off in Study options)");
    expect(off).toContain("carry 11.7 kW, 2.4 kW short of it.");
    expect(floorNote(floored(false, false, 18.6, 0))).toContain("which meets it.");
  });

  it("gives MicroGridsPy's check, checked and not sized on, and nothing on a run before it", () => {
    const steps = [{ floor_kw: 13.0 }, { floor_kw: 14.3 }];
    expect(floorNote({ power_floor_check: { status: "pass", steps, shortfall_kw: 0 } })).toBe(
      "MicroGridsPy's battery inverter and generator meet the quick sizing's power floor, up to 14.3 kW, at every expansion step: checked, not sized on.",
    );
    expect(floorNote({ power_floor_check: { status: "fail", steps, shortfall_kw: 1.2, worst_step: 1 } })).toContain(
      "fall 1.2 kW short of the quick sizing's power floor at expansion step 1",
    );
    expect(floorNote({ power_floor_check: { status: "not checked" } })).toBe("");
    expect(floorNote({})).toBe("");
    expect(floorNote(undefined)).toBe("");
  });
});


describe("the asset ageing line", () => {
  it("keeps old and default runs unchanged, and names the three rules when on", async () => {
    const { createElement } = await import("react");
    const { renderToStaticMarkup } = await import("react-dom/server");
    const { AssetAgeingLine } = await import("./Supply");
    const render = (block: unknown) => renderToStaticMarkup(createElement(AssetAgeingLine, { block }));
    expect(render({})).toBe("");
    expect(render({ parameters: { "ws05.asset_ageing_enabled": { value: false } } })).toBe("");
    const on = render({ parameters: { "ws05.asset_ageing_enabled": { value: true } } });
    expect(on).toContain("Asset ageing");
    expect(on).toContain("(1 - 0.006)^age");
    expect(on).toContain("max(age/10, EFC/4500)");
    expect(on).toContain("replaced at 0.80");
    expect(on).toContain("binding design year 20");
  });
});
