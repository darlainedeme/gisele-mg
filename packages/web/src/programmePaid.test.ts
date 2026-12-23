// The shared fixture (tests/fixtures/programme_paid.json) is the across view's USD 420 surplus case
// in one batch. The across view's own test (tests/api) reads the same rows, so the Programme tab
// and the API give the same paid figures: that is the parity test.

import { describe, expect, it } from "vitest";
import { atOrBelow, curve, readOff, wholeCost, type Ask } from "./programme";
import shared from "../../../tests/fixtures/programme_paid.json";
import type { BatchRow } from "./types";

const steps = curve(shared.rows as unknown as BatchRow[]);
const ids = (xs: { n: number }[]) => xs.map((s) => s.n);

describe("the shared fixture's curve and totals", () => {
  it("keeps each site's signed need and pays it only where it is positive", () => {
    expect(
      steps.map((s) => ({
        n: s.n,
        subsidy: s.subsidy,
        connections: s.connections,
        stored: s.stored,
        need_usd: s.need,
        paid_usd: s.paid,
        surplus_usd: s.surplus,
        to: s.to,
        cum_need_usd: s.cumNeed,
        cum_paid_usd: s.cumPaid,
      })),
    ).toEqual(shared.curve);
  });

  it("pays USD 6,500 for all 43 connections, with USD 420 surplus at one site, where the signed rule said 6,080", () => {
    const all = readOff(steps, { kind: "target", connections: shared.totals.connections });
    expect(all.connections).toBe(shared.totals.connections);
    expect(all.paid).toBe(shared.totals.paid_usd);
    expect(all.surplus).toBe(shared.totals.surplus_usd);
    expect(all.funded.filter((s) => s.surplus > 0)).toHaveLength(shared.totals.surplus_sites);
    expect(steps[steps.length - 1].cumNeed).toBe(shared.totals.need_signed_before_usd);
    expect(wholeCost(steps)).toBe(shared.totals.paid_usd);
  });

  // the parity with the across view: at each level, the sites, their connections, what they are
  // paid and their surplus, as tests/api reads the same rows
  it("gives each level's sites, connections, paid and surplus as the across view does", () => {
    for (const l of shared.at_level) {
      const inside = steps.filter((s) => s.subsidy <= l.level_usd_per_connection);
      expect(atOrBelow(steps, l.level_usd_per_connection), `${l.level_usd_per_connection}`).toBe(l.sites);
      expect(inside.reduce((n, s) => n + s.connections, 0), `${l.level_usd_per_connection}`).toBe(l.connections);
      expect(inside.reduce((n, s) => n + s.paid, 0), `${l.level_usd_per_connection}`).toBe(l.paid_usd);
      expect(inside.reduce((n, s) => n + s.surplus, 0), `${l.level_usd_per_connection}`).toBe(l.surplus_usd);
    }
  });
});

describe("the shared fixture's read-offs, on paid amounts", () => {
  for (const r of shared.read_offs) {
    const what = r.ask.kind === "budget" ? `USD ${r.ask.usd}` : `${r.ask.connections} connections`;
    it(`${r.policy}, ${what}: sites ${r.funded.join(", ")}, ${r.connections} connections for USD ${r.paid_usd}`, () => {
      const got = readOff(steps, r.ask as Ask, "need", r.policy as "prefix" | "exact");
      expect(ids(got.funded)).toEqual(r.funded);
      expect(got.connections).toBe(r.connections);
      expect(got.paid).toBe(r.paid_usd);
      expect(got.surplus).toBe(r.surplus_usd);
      if ("left_usd" in r) expect(got.left).toBe(r.left_usd);
    });
  }

  it("a budget of USD 4,800 no longer reaches site B1 on the surplus: 18 connections, where the signed rule gave 38", () => {
    const r = shared.read_offs.find((x) => x.policy === "prefix" && x.ask.kind === "budget" && x.ask.usd === 4800)!;
    expect(r.connections).toBe(18);
    expect(r.signed_before.connections).toBe(38);
  });
});

describe("one flat grant", () => {
  it("pays no flat grant at a site that needs nothing, and never goes below zero", () => {
    // USD 4,800 at a flat grant: B2 (USD -50) is paid nothing, A1 sets USD 100 on its own 10
    // connections, and B1 at USD 200 on 30 paid connections (USD 6,000) doesn't fit
    const r = readOff(steps, { kind: "budget", usd: 4800 }, "flat");
    expect(ids(r.funded)).toEqual([4, 1]);
    expect(r).toMatchObject({ flat: 100, flatTotal: 1000, left: 3800 });
    // a curve of surplus sites alone costs nothing at a flat grant of zero
    const only = readOff(steps.slice(0, 1), { kind: "budget", usd: 0 }, "flat");
    expect(only).toMatchObject({ flat: 0, flatTotal: 0, left: 0, connections: 8 });
    expect(wholeCost(steps, "flat")).toBe(300 * 35);
  });
});
