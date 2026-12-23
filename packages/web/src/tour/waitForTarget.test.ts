// A tour step's wait (runner.ts): the route and a visible target within 3 s or the step is skipped,
// and a map step whose map shows in time gets up to 10 s to settle. Under a full test run the grid
// step's map settled after 3 s and the step was skipped.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { registerTourMap } from "./bridge";
import { MAP_SETTLE_MS, SHOW_MS, waitForTarget } from "./runner";
import { TOUR_STEPS } from "./steps";

const grid = TOUR_STEPS.find((s) => s.id === "grid")!;
const panel = { dataset: { page: grid.page, tab: grid.subpage, tourReady: "true" } };
const map = { dataset: { tour: "map" }, getBoundingClientRect: () => ({ width: 800, height: 600 }), querySelector: () => null };
let shownTarget: typeof map | null = null;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "performance"] });
  vi.stubGlobal("document", { querySelector: (s: string) => (s === '[data-tour="page-panel"]' ? panel : shownTarget) });
  vi.stubGlobal("window", { setTimeout: (f: () => void, ms: number) => setTimeout(f, ms) });
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  vi.stubGlobal("getComputedStyle", () => ({ visibility: "visible" }));
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  shownTarget = null;
});

describe("a tour step's wait", () => {
  it("waits for a map that shows in time but settles after 3 s", async () => {
    let settled = false;
    const off = registerTourMap(map as unknown as Element, () => settled);
    shownTarget = map;
    const found = waitForTarget(grid, () => false);
    await vi.advanceTimersByTimeAsync(6000);
    settled = true;
    await vi.advanceTimersByTimeAsync(100);
    expect(await found).toBe(map);
    off();
  });

  it("skips a map that never settles, at 10 s and not before", async () => {
    const off = registerTourMap(map as unknown as Element, () => false);
    shownTarget = map;
    let done = false;
    const found = waitForTarget(grid, () => false).then((t) => ((done = true), t));
    await vi.advanceTimersByTimeAsync(MAP_SETTLE_MS - 200);
    expect(done).toBe(false);
    await vi.advanceTimersByTimeAsync(400);
    expect(await found).toBeNull();
    off();
  });

  it("still skips a target that never shows at 3 s", async () => {
    let done = false;
    const found = waitForTarget(grid, () => false).then((t) => ((done = true), t));
    await vi.advanceTimersByTimeAsync(SHOW_MS + 100);
    expect(done).toBe(true);
    expect(await found).toBeNull();
  });
});
