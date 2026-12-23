
import { describe, expect, it } from "vitest";
import { upfrontText } from "./answers";
import type { DemandResult } from "./types";

const v = (value: number) => ({ status: "computed", value, tag: "default" }) as never;

function offer(fee: number, wiring?: number, effective?: number): DemandResult["offer"] {
  return {
    connection_fee_usd: v(fee),
    ...(wiring === undefined ? {} : { wiring_household_usd: v(wiring) }),
    ...(effective === undefined ? {} : { effective_price_usd: v(effective) }),
  } as unknown as DemandResult["offer"];
}

describe("what a household pays upfront", () => {
  it("names the wiring when it is all there is to pay", () => {
    expect(upfrontText(offer(0, 145, 145))).toBe("With USD 145 of wiring to pay upfront");
  });

  it("names the fee and the wiring when both are paid", () => {
    expect(upfrontText(offer(20, 145, 165))).toBe("With USD 165 to pay upfront, a USD 20 fee and USD 145 of wiring");
  });

  it("says nothing is paid only when nothing is", () => {
    expect(upfrontText(offer(0, 0, 0))).toBe("With nothing to pay upfront");
  });

  it("reads the fee alone on a run saved before the wiring split", () => {
    expect(upfrontText(offer(10))).toBe("With USD 10 to connect");
  });
});
