import { describe, expect, it } from "vitest";
import { RADIUS_MAX_M, RADIUS_NOTE, radiusNote } from "./radius";

describe("the pin's circle", () => {
  it("goes up to 5 km, inside block 0's 80 km2", () => {
    expect(RADIUS_MAX_M).toBe(5000);
    expect(Math.PI * (RADIUS_MAX_M / 1000) ** 2).toBeLessThan(80);
  });

  it("says a large circle may cover several settlements, above 1.5 km only", () => {
    expect(radiusNote(1500)).toBeNull();
    expect(radiusNote(1550)).toBe(RADIUS_NOTE);
    expect(RADIUS_NOTE).toContain("may cover several settlements");
    expect(RADIUS_NOTE).toContain("one network across all of them");
  });
});
