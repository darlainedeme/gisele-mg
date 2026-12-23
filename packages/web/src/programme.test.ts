// Every number the board prints comes back.

import { describe, expect, it } from "vitest";
import { atOrBelow, curve, readOff, standing, usdLike, usdShort, type Ask, type Grant } from "./programme";
import prefixResults from "./fixtures/programme-prefix.json";
import demandGolden from "../../../tests/api/golden/demand_defaults.json";
import type { BatchRow } from "./types";

const SITES: [number, string, number, number][] = [
  [1, "Hilltop", 5200.5, 18],
  [2, "Fernhill", 3100.25, 30],
  [3, "Bluehill", 2600.4, 150.5],
  [4, "Woodside", 2700.6, 140],
  [5, "Kingsbury", 1400.2, 500],
  [6, "Southfield", 7000.8, 10],
  [7, "Silverhill", 2550.3, 50],
  [8, "Ashford", 3150.7, 40],
  [9, "Whitehill", 2300.1, 130],
  [10, "Easton", 5000.9, 20],
  [11, "Crossroads", 3400.15, 25],
  [12, "Millbrook", 2500.45, 35],
  [13, "Lakeside", 1700.35, 110],
  [14, "Oakfield", 2000.65, 125],
  [15, "Riverbend (North)", 1000, 600],
  [16, "Longmeadow", 5400.55, 16.5],
  [17, "Redhill", 5350.95, 28],
  [18, "Northfield", 2800.85, 45],
  [19, "Greenhill", 1900.75, 180.5],
];
const ROWS: BatchRow[] = [
  ...SITES.map(([n, name, subsidy, conns]) => ({
    n,
    name,
    status: "done",
    "subsidy_at_affordable_usd@planner": subsidy,
    "connections_at_affordable@planner": conns,
    "subsidy_at_affordable_usd@investor": subsidy * 2,
  })),
  { n: 20, name: "A place with no buildings", status: "failed", "subsidy_at_affordable_usd@planner": null },
];

describe("the programme's supply curve", () => {
  const steps = curve(ROWS);

  it("matches every prefix result captured before exact allocation was added", () => {
    for (const { ask, grant, result } of prefixResults) {
      const r = readOff(steps, ask as Ask, grant as Grant);
      expect({ ...r, funded: r.funded.map((s) => s.n), next: r.next?.n ?? null }).toEqual(result);
      expect(readOff(steps, ask as Ask, grant as Grant, "prefix")).toEqual(r);
      if (grant === "need") expect(readOff(steps, ask as Ask)).toEqual(r);
    }
  });

  it("holds the 19 finished sites, cheapest first, on the planner's figures, in whole connections", () => {
    expect(steps).toHaveLength(19);
    expect(steps.map((s) => s.name).slice(0, 5)).toEqual(["Riverbend (North)", "Kingsbury", "Lakeside", "Greenhill", "Oakfield"]);
    expect(steps[0].subsidy).toBe(1000);
    expect(steps[18].subsidy).toBe(7000.8);
    // three sites store a half (a P50 over 200 draws): Greenhill 180.5, Bluehill 150.5 and
    // Longmeadow 16.5 count 181, 151 and 17, so the batch's 2,253.5 shows as its rows' 2,255
    expect(steps.find((s) => s.name === "Greenhill")).toMatchObject({ stored: 180.5, connections: 181 });
    expect(steps.every((s) => Number.isInteger(s.connections) && Number.isInteger(s.to))).toBe(true);
    expect(steps[18].to).toBe(2255);
  });

  it("reads a USD 2.0m budget: all 1,391 connections of 4 sites for USD 1.83m, USD 0.17m left", () => {
    const r = readOff(steps, { kind: "budget", usd: 2_000_000 });
    expect(r.funded.map((s) => s.n)).toEqual([15, 5, 13, 19]);
    expect(r.connections).toBe(1391);
    // each site's need is the stored one, its subsidy per connection times the stored P50
    expect(Math.round(r.paid)).toBe(1_830_224);
    expect(r.next?.name).toBe("Oakfield");
    expect(Math.round(r.next!.cumNeed)).toBe(2_080_305);
    expect(usdShort(r.paid)).toBe("USD 1.83m");
    expect(Math.round(r.left!)).toBe(169_776);
    expect(usdLike(r.left!, 2_000_000)).toBe("USD 0.17m");
    expect(r.all).toBe(false);
  });

  it("prices the same four at one flat grant, the fourth site's need: USD 1,901 a connection, USD 2.64m", () => {
    const r = readOff(steps, { kind: "budget", usd: 2_000_000 });
    expect(r.flat).toBe(1900.75);
    // a grant is paid on whole connections: 1,900.75 x 1,391
    expect(Math.round(r.flatTotal!)).toBe(2_643_943);
    expect(usdShort(r.flatTotal!)).toBe("USD 2.64m");
  });

  it("buys fewer sites with one flat grant: at USD 2.0m, the two whose flat total fits", () => {
    const r = readOff(steps, { kind: "budget", usd: 2_000_000 }, "flat");
    // 1,700.35 x 1,210 = 2,057,424 is over; 1,400.2 x 1,100 = 1,540,220 fits, USD 459,780 left
    expect(r.funded.map((s) => s.n)).toEqual([15, 5]);
    expect(r.flat).toBe(1400.2);
    expect(Math.round(r.flatTotal!)).toBe(1_540_220);
    expect(r.next?.name).toBe("Lakeside");
    expect(Math.round(r.left!)).toBe(459_780);
  });

  it("reads a target as the sites it takes to reach it", () => {
    const r = readOff(steps, { kind: "target", connections: 1500 });
    expect(r.funded).toHaveLength(5);
    expect(r.connections).toBe(1516);
    expect(r.left).toBeNull();
    expect(r.next?.name).toBe("Whitehill");
    const all = readOff(steps, { kind: "target", connections: 10_000 });
    expect(all.funded).toHaveLength(19);
    expect(all.next).toBeNull();
    expect(all.all).toBe(true);
  });

  it("funds nothing when the cheapest site does not fit", () => {
    const r = readOff(steps, { kind: "budget", usd: 100_000 });
    expect(r.funded).toEqual([]);
    expect(r.flat).toBeNull();
    expect(r.next?.n).toBe(15);
  });

  it("counts no site at DARES's USD 600 or 350, as the board says", () => {
    expect(atOrBelow(steps, 600)).toBe(0);
    expect(atOrBelow(steps, 350)).toBe(0);
    expect(atOrBelow(steps, 1500)).toBe(2);
  });

  it("writes each site's standing in the table as the board does", () => {
    const r = readOff(steps, { kind: "budget", usd: 2_000_000 });
    expect(steps.slice(0, 6).map((s) => standing(s, r))).toEqual([
      "clears",
      "clears",
      "clears",
      "clears, sets the flat grant",
      "first site outside",
      "",
    ]);
  });
});

function synthetic(sites: [number, number][]) {
  return curve(sites.map(([subsidy, connections], i) => ({
    n: i + 1,
    name: `synthetic site ${i + 1}`,
    status: "done",
    "subsidy_at_affordable_usd@planner": subsidy,
    "connections_at_affordable@planner": connections,
  })));
}

describe("exact whole-site allocation", () => {
  it("beats both prefixes by skipping the cheapest site: four connections for USD 10 instead of three for USD 6", () => {
    const steps = synthetic([[2, 3], [2.5, 2], [2.5, 2]]);
    const ask: Ask = { kind: "budget", usd: 10 };
    expect(readOff(steps, ask, "need").connections).toBe(3);
    expect(readOff(steps, ask, "flat").connections).toBe(3);
    const exact = readOff(steps, ask, "need", "exact");
    expect(exact.funded).toEqual(steps.slice(1));
    expect(exact).toMatchObject({ connections: 4, paid: 10, left: 0, next: null, all: false, flat: 2.5, flatTotal: 10 });
    expect(steps.map((s) => standing(s, exact, "exact"))).toEqual(["outside the budget", "funded", "funded"]);
  });

  it("takes a later site when the first is too large and never buys a fraction of a site", () => {
    const steps = synthetic([[1, 20], [2, 3]]);
    expect(readOff(steps, { kind: "budget", usd: 10 }, "need", "exact").funded).toEqual([steps[1]]);
    expect(readOff(steps, { kind: "budget", usd: 5 }, "need", "exact").funded).toEqual([]);
  });

  it("keeps the stored need and half-up connection counts, without rounding USD costs into budget buckets", () => {
    const steps = synthetic([[2.002, 2.5]]);
    const tooSmall = readOff(steps, { kind: "budget", usd: 5 }, "need", "exact");
    expect(tooSmall.funded).toEqual([]);
    const exact = readOff(steps, { kind: "budget", usd: steps[0].need }, "need", "exact");
    expect(exact).toMatchObject({ connections: 3, paid: 2.002 * 2.5, left: 0, all: true });
    expect(exact.funded[0].stored).toBe(2.5);
  });

  it("takes free sites once, handles zero and empty budgets, and never spends a surplus on another site", () => {
    const steps = synthetic([[0, 2], [1, 3]]);
    expect(readOff(steps, { kind: "budget", usd: 0 }, "need", "exact")).toMatchObject({ funded: [steps[0]], connections: 2, paid: 0, left: 0 });
    expect(readOff([], { kind: "budget", usd: 10 }, "need", "exact")).toMatchObject({ funded: [], connections: 0, paid: 0, left: 10, all: false });
    // a site at USD -2 is paid nothing, and its USD 2 surplus doesn't buy the USD 3 site on a
    // budget of 1: under the signed rule both were taken for a need of 1
    const signed = synthetic([[-2, 1], [3, 1]]);
    expect(readOff(signed, { kind: "budget", usd: 1 }, "need", "exact")).toMatchObject({ funded: [signed[0]], connections: 1, paid: 0, surplus: 2, left: 1 });
    expect(readOff(signed, { kind: "budget", usd: 1 })).toMatchObject({ funded: [signed[0]], connections: 1, paid: 0, surplus: 2, left: 1 });
  });

  it("breaks ties by lowest spend, then keeps the earlier equally priced set", () => {
    const steps = synthetic([[3, 2], [2, 2], [2, 2]]);
    expect(readOff(steps, { kind: "budget", usd: 6 }, "need", "exact").funded).toEqual([steps[0]]);
    const cheaper = synthetic([[1, 3], [1.25, 2], [1.25, 2]]);
    expect(readOff(cheaper, { kind: "budget", usd: 3 }, "need", "exact").funded).toEqual([cheaper[0]]);
  });

  it("leaves connection targets on their existing prefix rule", () => {
    const steps = synthetic([[2, 3], [2.5, 2], [2.5, 2]]);
    const ask: Ask = { kind: "target", connections: 4 };
    expect(readOff(steps, ask, "need", "exact")).toEqual(readOff(steps, ask));
  });

  it("keeps the synthetic golden site's stored planner figures under both policies", () => {
    // read from the demand golden, so a change of method that moves the site's need moves the
    // budget with it: a surplus is funded on any budget
    const site = demandGolden["planner.at_affordable"];
    const steps = synthetic([[site.subsidy_pv_per_connection_usd, site.connections_year5]]);
    const need = steps[0].need;
    const paid = Math.max(need, 0);
    const budget = paid + 1;
    const ask: Ask = { kind: "budget", usd: budget };
    const prefix = readOff(steps, ask);
    const exact = readOff(steps, ask, "need", "exact");
    expect(need).toBeCloseTo(site.subsidy_pv_per_connection_usd * site.connections_year5, 6);
    expect(prefix.funded).toEqual(steps);
    // the stored P50 can end in .5; the programme funds whole connections
    expect(steps[0].stored).toBe(site.connections_year5);
    expect(prefix.connections).toBe(steps[0].connections);
    expect(Math.abs(steps[0].connections - site.connections_year5)).toBeLessThanOrEqual(0.5);
    expect(prefix.paid).toBeCloseTo(paid, 6);
    expect(prefix.surplus).toBeCloseTo(Math.max(-need, 0), 6);
    expect(prefix.left).toBeCloseTo(budget - paid, 6);
    expect(exact).toEqual(prefix);
  });

  it("matches exhaustive subset search on small deterministic portfolios", () => {
    for (let seed = 1; seed <= 20; seed++) {
      const steps = synthetic(Array.from({ length: 7 }, (_, i) => [((seed * (i + 3)) % 17 - 2) / 4, (seed + 3 * i) % 9 + 0.5]));
      for (const budget of [0, 5, 20, 100]) {
        let optimum = { connections: 0, need: Infinity };
        for (let mask = 0; mask < 1 << steps.length; mask++) {
          const selected = steps.filter((_, i) => mask & (1 << i));
          const connections = selected.reduce((sum, s) => sum + s.connections, 0);
          const need = selected.reduce((sum, s) => sum + Math.max(s.need, 0), 0);
          if (need <= budget && (connections > optimum.connections || (connections === optimum.connections && need < optimum.need))) optimum = { connections, need };
        }
        const r = readOff(steps, { kind: "budget", usd: budget }, "need", "exact");
        expect({ connections: r.connections, need: r.paid }).toEqual(optimum);
        expect(new Set(r.funded).size).toBe(r.funded.length);
        expect(r.funded.reduce((sum, s) => sum + s.connections, 0)).toBe(r.connections);
        expect(r.funded.reduce((sum, s) => sum + s.paid, 0)).toBe(r.paid);
        expect(r.paid).toBeLessThanOrEqual(budget);
      }
    }
  });
});
