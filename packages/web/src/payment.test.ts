import { describe, expect, it } from "vitest";
import { paymentLines } from "./payment";

const P = {
  usd_month: { p10: 1.0, p20: 1.25, p50: 2.0, p80: 3.0, p90: 3.75 },
  tariff_usd_kwh: 0.25,
  fixed_charge_usd_month: 0,
  upfront: { upfront_usd: 165, connection_fee_usd: 20, wiring_household_usd: 145, instalment_usd_month: 0, instalment_months: 0 },
  share_of_consumption: {
    available: true,
    shares: { p20: 0.025, p50: 0.025, p80: 0.025 },
    lines: [0.05, 0.1],
    lines_label: "normative thresholds, Off-Grid Solar Market Trends Report 2026, p.34",
  },
};

describe("the monthly payment per connected household", () => {
  it("states the payment at the tariff, the upfront line apart and the matched share", () => {
    const l = paymentLines(P)!;
    expect(l[0]).toBe("A connected household pays USD 2.00 a month at USD 0.250/kWh (P10 USD 1.00 to P90 USD 3.75), the energy charge alone, in the year it connects.");
    expect(l[1]).toBe("Upfront, on its own line: USD 165 at connection (fee USD 20, wiring USD 145).");
    expect(l[2]).toContain("2.5% of the median household's consumption");
    expect(l[2]).toContain("Off-Grid Solar Market Trends Report 2026, p.34");
    expect(l[2]).toContain("not available: no household-level pairing");
    expect(l[2]).toContain("placed on the national consumption distribution by the relative wealth index");
  });
  it("says so when the run holds no consumption, and says nothing for an older run", () => {
    const l = paymentLines({ ...P, share_of_consumption: { available: false } })!;
    expect(l[2]).toBe("Its share of household spending is not available: the run holds no household consumption.");
    expect(paymentLines(null)).toBeNull();
    expect(paymentLines({})).toBeNull();
  });
});
