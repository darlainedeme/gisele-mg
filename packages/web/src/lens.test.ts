// The lens as a view of one run: the projection the switch changes, with no request and no
// recompute.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  branchName,
  project,
  projectKey,
  projectRows,
  runLenses,
  shownLens,
  splitBranch,
  storedLens,
  storeLens,
} from "./lens";
import type { BlockStatus, RunStatus } from "./types";

function row(block: string, status = "done"): BlockStatus {
  return {
    block,
    status,
    cache_key: null,
    output_sha256: null,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    error: null,
  };
}

function run(blocks: string[], extra: Partial<RunStatus> = {}, lens?: "public" | "investor"): RunStatus {
  return {
    run: {
      run_id: "r_1",
      site_id: "s_1",
      run_key: "k",
      profile: "test",
      code_version: "x",
      git_sha: "x",
      seed: 1,
      params: { as_of_year: null, offer: null, bundles: ["central"], overrides: {}, pinned: {}, draws: 200, seed: 1, ...(lens ? { lens } : {}) },
      status: "done",
      created_at: "",
      updated_at: "",
      name: null,
      iso3: null,
    },
    blocks: blocks.map((b) => row(b)),
    ...extra,
  };
}

const BRANCHED = ["block3", "block6@planner", "block6@investor", "block9@planner", "block9@investor"];

// the browser's storage, in memory (the tests run without a browser)
const memory = new Map<string, string>();
const storage = {
  getItem: (k: string) => memory.get(k) ?? null,
  setItem: (k: string, v: string) => void memory.set(k, v),
  removeItem: (k: string) => void memory.delete(k),
  clear: () => memory.clear(),
};

describe("the lens as a view", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis, "localStorage", { value: storage, configurable: true });
  });
  afterEach(() => memory.clear());

  it("reads a stored name as a step and its lens", () => {
    expect(splitBranch("block6@planner")).toEqual(["block6", "planner"]);
    expect(splitBranch("block3")).toEqual(["block3", null]);
    expect(projectKey("block6@investor/losses", "investor")).toBe("block6/losses");
    expect(projectKey("block6@investor/losses", "planner")).toBeNull();
    expect(projectKey("block2/buildings", "planner")).toBe("block2/buildings");
  });

  it("projects a run's outputs onto plain names for the lens shown", () => {
    const raw = { block3: "demand", "block6@planner": "social", "block6@investor": "wacc" };
    expect(project(raw, "planner")).toEqual({ block3: "demand", block6: "social" });
    expect(project(raw, "investor")).toEqual({ block3: "demand", block6: "wacc" });
    const rows = projectRows(BRANCHED.map((b) => row(b)), "investor").map((b) => b.block);
    expect(rows).toEqual(["block3", "block6", "block9"]);
  });

  it("prefers the current run's output where an older one is still on screen", () => {
    const raw = { block6: "old run", "block6@planner": "new run" };
    const runs: Record<string, string> = { block6: "r_old", "block6@planner": "r_new" };
    expect(project(raw, "planner", (k) => runs[k], "r_new")).toEqual({ block6: "new run" });
    // the new run's branch not there yet: the old output stays on screen
    expect(project({ block6: "old run" }, "planner", (k) => runs[k], "r_new")).toEqual({ block6: "old run" });
  });

  it("holds both lenses on a run with branches, and the one an older run was saved with", () => {
    expect(runLenses(run(BRANCHED, { branched: true, lenses: ["planner", "investor"] }))).toEqual(["planner", "investor"]);
    expect(runLenses(run(BRANCHED))).toEqual(["planner", "investor"]);
    // The public lens is the planner's, its default the investor's
    expect(runLenses(run(["block3", "block6"], {}, "public"))).toEqual(["planner"]);
    expect(runLenses(run(["block3", "block6"]))).toEqual(["investor"]);
    const old = run(["block3", "block6"], { branched: false, lenses: ["investor"] });
    expect(shownLens(old, "planner")).toBe("investor");
    expect(shownLens(run(BRANCHED), "investor")).toBe("investor");
  });

  it("names a step's branch under the lens, a shared step by its own name", () => {
    const s = run(BRANCHED);
    expect(branchName("block9", "investor", s)).toBe("block9@investor");
    expect(branchName("block3", "investor", s)).toBe("block3");
    expect(branchName("block9", "planner", run(["block9"]))).toBe("block9");
  });

  it("remembers the lens per browser, the planner at first", () => {
    expect(storedLens()).toBe("planner");
    storeLens("investor");
    expect(storedLens()).toBe("investor");
    storage.setItem("gisele.lens", "banker");
    expect(storedLens()).toBe("planner");
  });
});

describe("the lens without storage", () => {
  it("falls back to the planner when the browser blocks storage", () => {
    Object.defineProperty(globalThis, "localStorage", {
      get() {
        throw new Error("blocked");
      },
      configurable: true,
    });
    expect(storedLens()).toBe("planner");
    expect(() => storeLens("investor")).not.toThrow();
  });
});
