import { afterEach, describe, expect, it, vi } from "vitest";
import { readOnlyStudy } from "./bridge";
import { assertTourRead, DONE_KEY, isDone, markDone, PROGRESS_KEY, readProgress, saveProgress, setTourReadOnly, takeStartIntent } from "./state";
import { TOUR_STEPS } from "./steps";
import { tabsOf } from "../pagedefs";
import type { Study } from "../study";

afterEach(() => { vi.unstubAllGlobals(); setTourReadOnly(false); });

function storage() {
  const data = new Map<string, string>();
  return { getItem: (key: string) => data.get(key) ?? null, setItem: vi.fn((key: string, value: string) => { data.set(key, value); }), data };
}

describe("the read-only tour", () => {
  it("uses the 4c order, 20 to 30 unique steps, real sub-pages and two short second-person sentences", () => {
    expect(TOUR_STEPS.length).toBeGreaterThanOrEqual(20);
    expect(TOUR_STEPS.length).toBeLessThanOrEqual(30);
    expect(new Set(TOUR_STEPS.map((s) => s.id)).size).toBe(TOUR_STEPS.length);
    const pages = TOUR_STEPS.slice(6).map((s) => s.page);
    expect([...new Set(pages)]).toEqual(["site", "context", "community", "demand", "productive", "resource", "supply", "network", "costs", "model3d", "business", "risks", "fieldplan", "report"]);
    for (const page of new Set(pages)) expect(pages.filter((p) => p === page).length).toBeLessThanOrEqual(2);
    for (const step of TOUR_STEPS) {
      expect(tabsOf(step.page).some((t) => t.slug === step.subpage), step.id).toBe(true);
      expect(step.selector).toMatch(/^\[data-tour=/);
      expect(step.mobile).toMatch(/^\[data-tour=/);
      expect(step.copy.match(/[.!?](?:\s|$)/g), step.id).toHaveLength(2);
      expect(step.copy.split(/\s+/).length, step.id).toBeLessThanOrEqual(45);
      expect(step.copy).toMatch(/\byou(r)?\b/i);
      expect(step.copy).not.toMatch(/\{.*\}|block\d|MicroGridsPy|\u2014/);
    }
  });

  it("keeps route, skips and automatic-skip state in exactly one versioned session key", () => {
    const session = storage(), local = storage();
    vi.stubGlobal("sessionStorage", session); vi.stubGlobal("localStorage", local);
    const progress = { index: 9, skipped: [5], automatic: true, skipAsked: true, returnHash: "#/demand/price/r_original" };
    saveProgress(progress);
    expect(readProgress()).toEqual(progress);
    markDone(); expect(isDone()).toBe(true);
    saveProgress(null); expect(readProgress()).toBeNull();
    expect([...session.data.keys()]).toEqual([PROGRESS_KEY]);
    expect([...local.data.keys()]).toEqual([DONE_KEY]);
    session.setItem(PROGRESS_KEY, '{"index":-1}'); expect(readProgress()).toBeNull();
    session.setItem(PROGRESS_KEY, "broken"); expect(readProgress()).toBeNull();
  });

  it("works when storage is unavailable", () => {
    const denied = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
    vi.stubGlobal("sessionStorage", denied); vi.stubGlobal("localStorage", denied);
    expect(readProgress()).toBeNull(); expect(isDone()).toBe(false);
    expect(() => { saveProgress(null); markDone(); }).not.toThrow();
  });

  it("consumes the link intent without losing another query or the redirect's destination", () => {
    const replaceState = vi.fn();
    vi.stubGlobal("window", { location: { href: "https://example.test/demand?tour=1&frame=v3#/demand/price/r_test" }, history: { state: null, replaceState } });
    expect(takeStartIntent()).toBe(true);
    expect(replaceState).toHaveBeenCalledWith(null, "", "/demand?frame=v3#/demand/price/r_test");
  });

  it("cannot queue a change, start a run, edit a site or change stored lens selection", async () => {
    const writes = ["stage", "unstage", "clearPending", "runPending", "rerun", "createSite", "applyMove", "renameSite", "uploadSite", "reset", "follow", "openRun", "setLens"] as const;
    const actions = Object.fromEntries(writes.map((key) => [key, vi.fn()]));
    const original = { pending: [{ id: "existing-edit" }], blocks: { saved: 17 }, ...actions };
    const before = JSON.stringify(original);
    const readOnly = readOnlyStudy(original as unknown as Study);
    for (const key of writes) await (readOnly[key] as () => unknown)();
    for (const key of writes) expect(actions[key]).not.toHaveBeenCalled();
    expect(readOnly.pending).toEqual([]);
    expect(JSON.stringify(original)).toBe(before);
    setTourReadOnly(true);
    for (const method of ["POST", "PATCH", "PUT", "DELETE"]) expect(() => assertTourRead(method)).toThrow(/read-only/);
    expect(() => assertTourRead("GET")).not.toThrow();
    setTourReadOnly(false); expect(() => assertTourRead("POST")).not.toThrow();
  });
});
