// People are counted whole in a chart's CSV, and the age pyramid's cells add up to the total the
// page shows.

import { describe, expect, it } from "vitest";
import { wholeGroups, wholeParts, wholeValue } from "./whole";

const sum = (v: number[]) => v.reduce((a, b) => a + b, 0);

describe("whole parts of one total", () => {
  it("add up to the total's rounding where rounding each part alone would not", () => {
    const parts = [0.4, 0.4, 0.4, 0.4, 0.4];
    expect(sum(parts.map(Math.round))).toBe(0);
    expect(wholeParts(parts)).toEqual([1, 1, 0, 0, 0]);
    expect(sum(wholeParts([10.6, 10.6, 10.6]))).toBe(32);
  });

  it("leave whole values alone and never move a part by one or more", () => {
    expect(wholeParts([3, 0, 7])).toEqual([3, 0, 7]);
    const parts = [12.49, 0.51, 99.5, 3.999, 0.001, 41.7];
    wholeParts(parts).forEach((w, i) => expect(Math.abs(w - parts[i])).toBeLessThan(1));
    expect(sum(wholeParts(parts))).toBe(Math.round(sum(parts)));
  });

  it("round each value on its own where the list is no total", () => {
    expect(wholeParts([1.6, -0.4, Number.NaN]).slice(0, 2)).toEqual([2, -0]);
  });

  it("give the larger fraction the extra person, the earlier part on a tie", () => {
    expect(wholeParts([1.5, 1.5])).toEqual([2, 1]);
    expect(wholeParts([1.2, 1.8])).toEqual([1, 2]);
  });
});

describe("the age pyramid in whole people", () => {
  it("keeps every band's age and adds up to the rounded total across men and women", () => {
    const groups = Array.from({ length: 18 }, (_, i) => ({ age: `${i * 5}`, male: 59.65 + i * 0.013, female: 63.06 + i * 0.011 }));
    const whole = wholeGroups(groups);
    expect(whole.map((g) => g.age)).toEqual(groups.map((g) => g.age));
    const total = sum(groups.flatMap((g) => [g.male, g.female]));
    expect(sum(whole.flatMap((g) => [g.male, g.female]))).toBe(Math.round(total));
    for (const g of whole) {
      expect(Number.isInteger(g.male)).toBe(true);
      expect(Number.isInteger(g.female)).toBe(true);
    }
  });
});

describe("a value in whole units", () => {
  it("rounds, and keeps a missing value missing", () => {
    expect(wholeValue(2208.87495)).toBe(2209);
    expect(wholeValue(1534.14585)).toBe(1534);
    expect(wholeValue(null)).toBeNull();
    expect(wholeValue(undefined)).toBeNull();
  });
});
