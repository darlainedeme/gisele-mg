// Instalments carry the fee and the house wiring: Demand says what the household pays at connection
// and each month, Business what the operator fronts and what carrying it costs. Neither line shows
// without instalments, the default.
import { describe, expect, it } from "vitest";
import { householdLine, operatorLine } from "./instalments";
import type { DemandResult } from "./types";

const v = (value: number) => ({ value, unit: null, tag: "default", sources: [] }) as never;

function offer(months: number, extra: Record<string, unknown> = {}): DemandResult["offer"] {
  return { instalment_months: v(months), ...extra } as unknown as DemandResult["offer"];
}

describe("the household's line", () => {
  it("says the payment at connection and each month, which add up to the fee and wiring", () => {
    const o = offer(12, { upfront_share: v(0.2), upfront_usd: v(25), monthly_payment_usd: v(8.33) });
    expect(householdLine(o)).toBe(
      "With 12 instalments the household pays USD 25 at connection, 20% of the fee and its wiring, " +
        "then USD 8.33 a month for 12 months.",
    );
  });

  it("shows nothing without instalments or on a run from before", () => {
    expect(householdLine(offer(0, { upfront_share: v(1), upfront_usd: v(125), monthly_payment_usd: v(0) }))).toBeNull();
    expect(householdLine(offer(12))).toBeNull();
  });
});

describe("the operator's line", () => {
  const annual = {
    instalment_gap_real_usd: [0, 6000, 4000],
    instalment_financing_real_usd: [0, 400, 250.4],
    instalment_defaults_real_usd: [0, 600, 400],
  };

  it("sums the gap, the cost of carrying it and the defaults over the project", () => {
    expect(operatorLine(annual, 0.12)).toBe(
      "With instalments the operator fronts USD 10,000 over the project, what households owe after paying at " +
        "connection, and carries it at 12% real: USD 650, with USD 1000 of payments never made.",
    );
  });

  it("shows nothing when nothing is fronted", () => {
    expect(operatorLine({ instalment_gap_real_usd: [0, 0] }, 0.12)).toBeNull();
    expect(operatorLine({}, 0.12)).toBeNull();
    expect(operatorLine(null, 0.12)).toBeNull();
  });
});
