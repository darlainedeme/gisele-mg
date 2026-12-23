import { describe, expect, it } from "vitest";
import { incomeBlocks, incomeEnabled } from "./incomeFeedback";

describe("selecting the run's income pass", () => {
  it("keeps baseline while off or when a second pass belongs to an older run", () => {
    const blocks = { block3: "baseline", block4: "baseline", block3_income: "second", block4_income: "second" };
    const on = { assumptions: { "ws03.productive_income_feedback": true } };
    expect(incomeBlocks(blocks, {}, () => true)).toEqual(blocks);
    expect(incomeBlocks(blocks, on, () => false)).toEqual(blocks);
    expect(incomeBlocks(blocks, on, () => true)).toMatchObject({ block3: "second", block4: "second" });
    expect(incomeEnabled({ assumptions: { "ws03.productive_income_feedback": { value: true, measured: true } } })).toBe(true);
  });
});
