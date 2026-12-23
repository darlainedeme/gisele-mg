import { describe, expect, it } from "vitest";
import { grantPlantLine, sizingWords, summaryPlantLines, summaryPlantShort } from "./grantPlant";

// the loop's own output, as stored: the affordable point and the point the sizes are drawn at
const aff = (conn: number, pv: number, battery: number, genset: number, fixedConn: number | null) => ({
  status: "fixed_point",
  verdict_supply: { kind: "fixed_point" },
  at_affordable: {
    tariff_usd_kwh: 0.1255,
    connections_year5: conn,
    grant_per_connection_usd: 1000.62,
    supply: { pv_kwp: pv, battery_kwh: battery, genset_kw: genset },
  },
  fixed_point: fixedConn === null ? {} : { connections_year5: fixedConn },
});
// the detailed sizing's sizes as Supply shows them (block6_mgpy, value objects)
const shown = (pv: number, battery: number, genset: number) => ({
  status: "computed",
  sizes: {
    pv_kwp: { value: pv, status: "computed" },
    battery_kwh_usable: { value: battery, status: "computed" },
    genset_kw: { value: genset, status: "computed" },
  },
});
const words = { sizing: sizingWords("steps"), tariff: "the cost-covering tariff" };

describe("the grant's plant beside the sizes shown", () => {
  it("prints an expected count whole and grouped, as people read it", () => {
    expect(grantPlantLine(aff(1689.5, 558.2, 649.1, 84, 1682), shown(582, 536, 48), words)).toMatch(/^The grant is costed on the plant sized at the affordable tariff for about 1,690 connections: /);
  });

  it("reads Riverbend's planner view in plain words", () => {
    expect(grantPlantLine(aff(722, 143.13, 280.44, 7.2, 714.5), shown(120.94, 208.51, 7.2), words)).toBe(
      "The grant is costed on the plant sized at the affordable tariff for 722 connections: 143 kWp solar, 280 kWh battery, 7.2 kW generator. " +
        "The sizes shown here are the detailed sizing at the cost-covering tariff, about 715 connections.",
    );
  });

  it("reads Riverbend's investor view with its own figures", () => {
    expect(grantPlantLine(aff(722, 133.34, 273.13, 12.0, 642.5), shown(93.91, 153.25, 7.2), words)).toBe(
      "The grant is costed on the plant sized at the affordable tariff for 722 connections: 133 kWp solar, 273 kWh battery, 12.0 kW generator. " +
        "The sizes shown here are the detailed sizing at the cost-covering tariff, about 643 connections.",
    );
  });

  it("names a first estimate while the detailed sizing is not in", () => {
    const line = grantPlantLine(aff(722, 143.13, 280.44, 7.2, 714.5), shown(117.47, 213.48, 7.2), { sizing: sizingWords("first"), tariff: "the cost-covering tariff" });
    expect(line).toMatch(/The sizes shown here are a first estimate at the cost-covering tariff, about 715 connections\.$/);
  });

  it("is left out where the run has no affordable point", () => {
    expect(grantPlantLine({ status: "fixed_point", fixed_point: { connections_year5: 714.5 } }, shown(120.94, 208.51, 7.2), words)).toBeNull();
    expect(grantPlantLine(undefined, shown(120.94, 208.51, 7.2), words)).toBeNull();
  });

  it("is left out on a run from before the grant headline, which has no grant to cost", () => {
    const before = aff(722, 143.13, 280.44, 7.2, 714.5);
    delete (before.at_affordable as Record<string, unknown>).grant_per_connection_usd;
    expect(grantPlantLine(before, shown(120.94, 208.51, 7.2), words)).toBeNull();
  });

  it("is left out where the two plants are the same", () => {
    expect(grantPlantLine(aff(722, 143.13, 280.44, 7.2, 722), shown(143.2, 280.3, 7.2), words)).toBeNull();
  });

  it("says no generator where the grant's plant has none, and drops a count the run does not hold", () => {
    expect(grantPlantLine(aff(410, 80.4, 150.6, 0, null), shown(70, 140, 0), words)).toBe(
      "The grant is costed on the plant sized at the affordable tariff for 410 connections: 80 kWp solar, 151 kWh battery, no generator. " +
        "The sizes shown here are the detailed sizing at the cost-covering tariff.",
    );
  });

  it("gives Summary's hover each view's line, named by its view", () => {
    expect(
      summaryPlantLines([
        { lens: "planner", aff: aff(722, 143.13, 280.44, 7.2, 714.5), shown: shown(120.94, 208.51, 7.2), detailed: true },
        { lens: "investor", aff: aff(722, 133.34, 273.13, 12.0, 642.5), shown: shown(93.91, 153.25, 7.2), detailed: true },
      ]),
    ).toBe(
      "Planner: The grant is costed on the plant sized at the affordable tariff for 722 connections: 143 kWp solar, 280 kWh battery, 7.2 kW generator. " +
        "The sizes shown here are the detailed sizing at the cost-covering tariff, about 715 connections. " +
        "Investor: The grant is costed on the plant sized at the affordable tariff for 722 connections: 133 kWp solar, 273 kWh battery, 12.0 kW generator. " +
        "The sizes shown here are the detailed sizing at the cost-covering tariff, about 643 connections.",
    );
    expect(summaryPlantLines([{ lens: "planner", aff: undefined, shown: shown(1, 1, 1), detailed: true }])).toBeNull();
  });

  it("gives Summary's system card one compact line a view, the full sentences on its hover", () => {
    const planner = summaryPlantShort({ lens: "planner", aff: aff(722, 143.13, 280.44, 7.2, 714.5), shown: shown(120.94, 208.51, 7.2), detailed: true })!;
    expect(planner.text).toBe("Grant's plant: 143 kWp, 280 kWh, 7.2 kW.");
    expect(planner.why).toMatch(/^The grant is costed on the plant sized at the affordable tariff for 722 connections: .* about 715 connections\.$/);
    const investor = summaryPlantShort({ lens: "investor", aff: aff(722, 133.34, 273.13, 12.0, 642.5), shown: shown(93.91, 153.25, 7.2), detailed: true })!;
    expect(investor.text).toBe("Grant's plant: 133 kWp, 273 kWh, 12.0 kW.");
    expect(summaryPlantShort({ lens: "planner", aff: aff(722, 143.13, 280.44, 7.2, 722), shown: shown(143.2, 280.3, 7.2), detailed: true })).toBeNull();
  });
});

