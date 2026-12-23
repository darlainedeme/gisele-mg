// Supply reads the server's selection of its figures only where it names the sizing the study
// shows, so every figure on the pages comes from one sizing; and says what the figures are from the
// server's engine and state, with no engine named.
import { describe, expect, it } from "vitest";
import { agreeing, selectedKey, shownStep, sizingKind, type Selected } from "./supplySelected";

const sel = (source: string, engine: "preview" | "detailed", state: Selected["supply"]["state"]): Selected => ({
  status: "computed",
  first_week_by_class: { households: [1, 2] },
  supply: { source, engine, state, file: "output.json", tables: { step: source, engine, note: null } },
});

describe("Supply's selected figures", () => {
  it("asks again only when the run's answer names another choice", () => {
    const a = selectedKey("r_1", "planner", { source: "block6@planner", engine: "preview", state: "running" });
    const b = selectedKey("r_1", "planner", { source: "block6_mgpy@planner", engine: "detailed", state: "ready" });
    expect(a).toBe("r_1/planner/block6@planner/running");
    expect(b).not.toBe(a);
    expect(selectedKey("r_1", "planner", { source: null, engine: "preview", state: "pending" })).toBeNull();
    expect(selectedKey(null, "planner", { source: "block6", engine: "preview", state: "ready" })).toBeNull();
    expect(selectedKey("r_1", "planner", undefined)).toBeNull();
  });

  it("takes the server's answer only where it names the sizing the study shows", () => {
    const detailed = sel("block6_mgpy@planner", "detailed", "ready");
    expect(agreeing(detailed, shownStep(true, false))).toBe(detailed);
    // the server has switched and the study has not yet loaded the detailed files: the page
    // keeps the study's sizing, figures and week together, until its next answer
    expect(agreeing(detailed, shownStep(false, false))).toBeNull();
    const full = sel("block6@investor", "preview", "running");
    expect(agreeing(full, shownStep(false, false))).toBe(full);
    expect(agreeing(full, shownStep(false, true))).toBeNull();
    expect(agreeing(sel("block6_preview", "preview", "pending"), "block6_preview")).not.toBeNull();
    expect(agreeing(null, "block6")).toBeNull();
    expect(agreeing(undefined, "block6")).toBeNull();
  });

  it("says what the figures are from the engine and the state", () => {
    expect(sizingKind(sel("block6_mgpy@planner", "detailed", "ready"))).toBe("steps");
    // a loop re-run sized by the detailed engine stores it as block 6 itself
    expect(sizingKind(sel("block6@planner", "detailed", "ready"))).toBe("steps");
    expect(sizingKind(sel("block6@planner", "preview", "running"))).toBe("first");
    expect(sizingKind(sel("block6@planner", "preview", "pending"))).toBe("first");
    expect(sizingKind(sel("block6_preview@planner", "preview", "unavailable"))).toBe("first");
    // the final sizing failed, or the run sizes with the quick engine only: no steps are coming
    expect(sizingKind(sel("block6@planner", "preview", "failed"))).toBe("once");
    expect(sizingKind(sel("block6", "preview", "unavailable"))).toBe("once");
    expect(sizingKind(null)).toBeNull();
  });
});
