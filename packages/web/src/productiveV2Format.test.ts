import { describe, expect, it } from "vitest";
import { nationalRank, tieNote } from "./productiveV2Format";

describe("productive v2 text", () => {
  it("says where a site sits among the settlements the archetype fires on", () => {
    expect(nationalRank({ n: 2498, share_below: 0.7412, band: "strong" })).toBe(
      "strong: a stronger case than at 74% of the 2,498 settlements in the country where it applies (top 26%)",
    );
    expect(nationalRank({ n: 2498, share_below: 0.2, band: "weak" })).toBe(
      "weak: a weaker case than at 80% of the 2,498 settlements in the country where it applies (bottom 20%)",
    );
    expect(nationalRank(null)).toBeNull();
    expect(nationalRank({ n: 0, share_below: 0.5, band: "weak" })).toBeNull();
  });
  it("marks ties", () => {
    expect(tieNote([])).toBeNull();
    expect(tieNote(["bakery"])).toBe("tied with 1 other: the criteria can't tell them apart here");
    expect(tieNote(["bakery", "welding"])).toContain("2 others");
  });
});
