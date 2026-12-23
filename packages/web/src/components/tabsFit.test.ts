import { describe, expect, it } from "vitest";
import { tabsUnderMore } from "./tabsFit";

// In the floating panel, the tabs that don't fit go under More, the open one always in the strip,
// the rest in their order
describe("the tabs under More", () => {
  const w = [100, 100, 100, 100, 100];

  it("lists none where every tab fits", () => {
    expect(tabsUnderMore(w, 0, 520, 80, 5)).toEqual([]);
    expect(tabsUnderMore([], 0, 100, 80, 5)).toEqual([]);
  });

  it("keeps the tabs that fit beside More and lists every tab after them", () => {
    // 400 px: More takes 85, the first tab 100, then two more of 105 each fit
    expect(tabsUnderMore(w, 0, 400, 80, 5)).toEqual([3, 4]);
  });

  it("keeps the open tab in the strip wherever it is", () => {
    expect(tabsUnderMore(w, 4, 400, 80, 5)).toEqual([2, 3]);
    expect(tabsUnderMore(w, 3, 400, 80, 5)).toEqual([2, 4]);
  });

  it("keeps the order: a narrow tab after one that doesn't fit goes under More too", () => {
    expect(tabsUnderMore([100, 100, 200, 20], 0, 400, 80, 5)).toEqual([2, 3]);
  });
});
