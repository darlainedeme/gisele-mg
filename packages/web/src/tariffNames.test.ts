import { describe, expect, it } from "vitest";
import { tariffName, tariffWords } from "./tariffNames";
import { outcomeText } from "./batch";

// one set of tariff names on every page
describe("the tariff names", () => {
  it("names each kind and rewrites the server's rule sentences", () => {
    expect(tariffName("fixed_point")).toBe("the cost-covering tariff");
    expect(tariffName("least_subsidy")).toBe("the least-subsidy tariff");
    expect(tariffName("least_gap")).toBe("the least-gap tariff");
    expect(tariffName("offer")).toBe("the offer tariff");
    expect(tariffName("where price and uptake meet")).toBe("the cost-covering tariff");
    expect(tariffName("the tariff with the smallest subsidy at or below the affordable tariff")).toBe(
      "the least-subsidy tariff at or below the affordable tariff",
    );
    expect(tariffName(undefined)).toBe("the business model's tariff");
  });
  it("rewrites the loop's own message and the cost-reflective tariff, keeping its figures", () => {
    expect(tariffWords("price and uptake never meet: at USD 1.500/kWh the cost needs USD 2.649/kWh")).toBe(
      "no price covers the cost: at USD 1.500/kWh the cost needs USD 2.649/kWh",
    );
    expect(tariffWords("The loop runs after block 9 in cost-reflective mode.")).toBe("The loop runs after block 9 in cost-reflective mode.");
    expect(tariffWords("the cost-reflective tariff at the offer")).toBe("the cost-covering tariff at the offer");
  });
  it("reads the portfolio's outcomes in the same names", () => {
    const row = { "outcome@planner": "fixed_point", "outcome@investor": "never_meet" } as unknown as Parameters<typeof outcomeText>[0];
    expect(outcomeText(row, "planner")).toBe("the cost-covering tariff");
    expect(outcomeText(row, "investor")).toBe("no price covers the cost");
  });
});
