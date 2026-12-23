import { describe, expect, it } from "vitest";
import { reportCase, reportDemand, reportHeadline } from "./reportSummary";

describe("Report reads the saved run", () => {
  it("states the design case, including runs that did not request central", () => {
    expect(reportCase({ bundles: ["low", "central", "high"] })).toBe("central");
    expect(reportCase({ bundles: ["high", "low"] })).toBe("high");
    expect(reportCase({ bundles: ["low"] })).toBe("low");
    expect(reportCase()).toBeNull();
    expect(reportCase({ bundles: [] })).toBeNull();
  });

  it("preserves each case's values and producer provenance, including zero", () => {
    const value = { value: 0, tag: "proxy", sources: ["census"], unit: "households" };
    const block = { bundles: { low: { connected_households: value }, high: { connected_households: { ...value, value: 120 } } } };
    expect(reportDemand(block, "low").connections).toBe(value);
    expect(reportDemand(block, "high").connections?.value).toBe(120);
    expect(reportDemand(block, "central")).toEqual({ connections: null, share: null, consumption: null });
    expect(reportDemand({ bundles: { low: { connected_households: { value: null } } } }, "low").connections).toBeNull();
  });

  it("never presents a grant ledger or the optimisation point as the affordable headline", () => {
    const aff = { at_affordable: { subsidy_pv_per_connection_usd: 0, tariff_usd_kwh: .1598, connections_year5: 630 }, least_subsidy: { subsidy_pv_per_connection_usd: 500 } };
    // a run computed before the grant headline heads on the shortfall alone
    expect(reportHeadline(aff)).toEqual({ grant: null, shortfall: 0, beforeGrant: true, tariff: .1598, connections: 630 });
    // The grant heads, the shortfall beside it
    const d87 = { at_affordable: { ...aff.at_affordable, subsidy_pv_per_connection_usd: 410, grant_per_connection_usd: 777.29 } };
    expect(reportHeadline(d87)).toEqual({ grant: 777.29, shortfall: 410, beforeGrant: false, tariff: .1598, connections: 630 });
    expect(reportHeadline({ least_subsidy: aff.least_subsidy })).toEqual({ grant: null, shortfall: null, beforeGrant: false, tariff: null, connections: null });
    expect(reportHeadline({ at_affordable: { tariff_usd_kwh: .2 } })).toEqual({ grant: null, shortfall: null, beforeGrant: true, tariff: null, connections: null });
  });
});
