import { describe, expect, it, vi } from "vitest";
import { defaultWidth, frame, setFrame } from "./frame";
import { hasMap, tabsOf } from "./pagedefs";

// The map as the canvas (v4) is the default, the earlier frame one choice away, and a page with no
// map content opens its floating panel at full width
describe("the frame switch", () => {
  it("draws v4 unless set to v3, and keeps only a v3 choice", () => {
    // the browser's storage, which the tests' runner has none of
    const kept = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
      removeItem: (k: string) => void kept.delete(k),
    });
    expect(frame()).toBe("v4");
    setFrame("v3");
    expect(frame()).toBe("v3");
    expect(localStorage.getItem("gisele.frame")).toBe("v3");
    setFrame("v4");
    expect(frame()).toBe("v4");
    expect(localStorage.getItem("gisele.frame")).toBeNull();
    vi.unstubAllGlobals();
  });

  it("opens every tab Narrow, with a map or without", () => {
    for (const p of ["options", "settings", "runmap", "site", "context", "demand", "supply", "network", "fieldplan", "report"] as const) {
      const tab = tabsOf(p)[0]?.slug ?? "";
      expect(defaultWidth(hasMap(p, tab)), p).toBe("narrow");
    }
    expect(defaultWidth(hasMap("business", "who-gets-what"))).toBe("narrow");
    expect(defaultWidth(hasMap("business", "the-verdict"))).toBe("narrow");
  });
});
