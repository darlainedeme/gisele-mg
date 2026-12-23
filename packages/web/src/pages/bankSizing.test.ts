// Bankability: each column names the sizing its plant and cost come from,
// read from the investor's stored affordability points (as the route gives them), never
// written by hand.
import { describe, expect, it } from "vitest";
import { columnSizing, columnSizingLine, npcAgreement } from "./bankSizing";

const aff = (affordable: string | null, fixed: string | null) => ({
  at_affordable: { supply: affordable ? { engine: affordable } : {} },
  fixed_point: { supply: fixed ? { engine: fixed } : {} },
});
const mgpy = {
  agreement: {
    rows: [
      { quantity: "Net present cost, USD", difference: -0.0317, within: true },
      { quantity: "PV, kWp", difference: -0.0139, within: true },
    ],
  },
};

describe("Bankability's columns name their sizing", () => {
  it("reads each column's engine from its own stored point", () => {
    expect(columnSizing(aff("preview", "preview"), "affordable")).toBe("the quick sizing");
    expect(columnSizing(aff("preview", "MicroGridsPy"), "cost_covering")).toBe("the detailed sizing");
    expect(columnSizing(aff(null, null), "affordable")).toBeNull();
    expect(columnSizing(undefined, "cost_covering")).toBeNull();
  });

  it("says the affordable column's plant is the one the grant is costed on", () => {
    expect(columnSizingLine("affordable", aff("preview", "preview"), mgpy)).toBe(
      "The plant and its cost in this column are the quick sizing's at the affordable tariff, the plant the grant is costed on.",
    );
  });

  it("says how close the cost-covering column's plant is to Supply's, from the run's agreement row", () => {
    expect(npcAgreement(mgpy)).toBeCloseTo(0.0317);
    expect(columnSizingLine("cost_covering", aff("preview", "preview"), mgpy)).toBe(
      "The plant and its cost in this column are the quick sizing's where price and uptake meet. Supply shows the detailed sizing's plant at the same tariff, within 3.2% of it in net present cost.",
    );
    // no agreement row: the comparison is left out, never guessed
    expect(columnSizingLine("cost_covering", aff("preview", "preview"), {})).toBe(
      "The plant and its cost in this column are the quick sizing's where price and uptake meet.",
    );
    // sized by the detailed sizing throughout: nothing to compare
    expect(columnSizingLine("cost_covering", aff("MicroGridsPy", "MicroGridsPy"), mgpy)).toBe(
      "The plant and its cost in this column are the detailed sizing's where price and uptake meet.",
    );
  });

  it("draws no line where the run stores no engine", () => {
    expect(columnSizingLine("affordable", aff(null, null), mgpy)).toBeNull();
  });
});
