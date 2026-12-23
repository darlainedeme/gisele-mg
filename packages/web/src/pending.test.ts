import { describe, expect, it } from "vitest";
import { changedKeys, combine, estimateMs, inMinutes, rerunParams, whoOf, withChange, type PendingChange } from "./pending";
import type { RunParams } from "./types";

// Edits are held as pending changes and run once, from the top bar
const change = (id: string, apply: PendingChange["apply"], who?: string): PendingChange => ({ id, label: id, page: "demand", keys: [], apply, who });

describe("pending changes", () => {
  it("keep one change a control, the latest last", () => {
    let list: PendingChange[] = [];
    list = withChange(list, change("offer", () => ({ offer: null })));
    list = withChange(list, change("pin:1", () => ({})));
    list = withChange(list, change("offer", () => ({ mode: "fixed_offer" })));
    expect(list.map((c) => c.id)).toEqual(["pin:1", "offer"]);
  });

  it("combine on top of each other, so two edits of one dictionary both hold", () => {
    const base = { assumptions: { "block1.a": 1 }, pinned: {} } as Partial<RunParams>;
    const out = combine(base, [
      change("split", (p) => ({ assumptions: { ...(p.assumptions ?? {}), "block8.opex_split": "esmap" } })),
      change("rule", (p) => ({ assumptions: { ...(p.assumptions ?? {}), "block2.rule": "buildings" } })),
      change("pin", (p) => ({ pinned: { ...(p.pinned ?? {}), b7: true } })),
    ]);
    expect(out.assumptions).toEqual({ "block1.a": 1, "block8.opex_split": "esmap", "block2.rule": "buildings" });
    expect(out.pinned).toEqual({ b7: true });
  });

  it("take the twin's author from the change that names one", () => {
    expect(whoOf([change("a", () => ({})), change("twin", () => ({}), "Amina"), change("b", () => ({}))])).toBe("Amina");
    expect(whoOf([change("a", () => ({}))])).toBeUndefined();
  });
});

describe("the time a run with changes takes", () => {
  const g = {
    nodes: [
      { id: "block3", after: [] },
      { id: "block4", after: ["block3"] },
      { id: "block5", after: [] },
      { id: "block6", after: ["block4", "block5"] },
    ],
  } as never;
  const blocks = [
    { block: "block3", duration_ms: 10_000 },
    { block: "block4", duration_ms: 20_000 },
    { block: "block5", duration_ms: 90_000 },
    { block: "block6@planner", duration_ms: 60_000 },
    { block: "block6@investor", duration_ms: 50_000 },
  ];

  it("is the longest chain of the steps it re-runs, each lens's slowest", () => {
    expect(estimateMs(g, ["block3", "block4", "block6"], blocks)).toBe(90_000);
    expect(estimateMs(g, ["block3", "block4", "block5", "block6"], blocks)).toBe(150_000);
    expect(estimateMs(g, ["block9"], blocks)).toBeNull();
  });

  it("reads in minutes", () => {
    expect(inMinutes(20_000)).toBe("under a minute");
    expect(inMinutes(90_000)).toBe("about 2 minutes");
    expect(inMinutes(60_000)).toBe("about 1 minute");
    expect(inMinutes(null)).toBeNull();
  });
});

describe("a run started from a stored run", () => {
  it("is never fresh nor a field return, whatever the stored run was", () => {
    const stored = { fresh: true, field_of: "r_field", lens: "planner", loop_rerun: { at: 1 }, pinned: { b1: true }, offer: null } as never;
    const p = rerunParams(stored, { offer: { tariff_usd_per_kwh: 0.35 } } as never);
    expect(p.fresh).toBe(false);
    expect(p.field_of).toBeNull();
    // what the user set before stays, the change sits on top, and the stored lens and loop record go
    expect(p.pinned).toEqual({ b1: true });
    expect((p.offer as { tariff_usd_per_kwh: number }).tariff_usd_per_kwh).toBe(0.35);
    expect(p).not.toHaveProperty("lens");
    expect(p).not.toHaveProperty("loop_rerun");
    // a change can't make it fresh either
    expect(rerunParams(stored, { fresh: true } as never).fresh).toBe(false);
  });
});

describe("what a change of the assumptions re-runs", () => {
  it("is the keys it sets differently, added or removed, not every key it carries", () => {
    expect(changedKeys({ a: 1, b: { value: 2 }, c: 3 }, { a: 1, b: { value: 5 }, d: 4 })).toEqual(["b", "c", "d"]);
    expect(changedKeys(undefined, { a: 1 })).toEqual(["a"]);
    expect(changedKeys({ a: 1 }, { a: 1 })).toEqual([]);
  });
});
