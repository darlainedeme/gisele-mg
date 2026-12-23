import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null, designLayers: () => [], designLegend: () => [] }));

import { amounts, bundleGap, gapPerConnection, rowPerConnection, rowPublicCost, rowShareOfCapex } from "./Business";

describe("a subsidy row's amounts", () => {
  it("reads the operating account's row by its fields", () => {
    const row = {
      instruments: ["operating_subsidy", "capital_grant"],
      amount: { operating_subsidy_usd_kwh: 0.0343, capital_grant_share_of_capex: 1.0 },
      unit: "USD per kWh sold every year, and a share of all capex",
    };
    expect(amounts(row)).toBe("operating subsidy USD 0.034 a kWh sold + capital grant 100% of the capex");
  });

  it("prints a dash for a field the row doesn't carry", () => {
    const row = { instruments: ["operating_subsidy", "capital_grant"], amount: { operating_subsidy_usd_kwh: 0.0274 } };
    expect(amounts(row)).toBe("operating subsidy USD 0.027 a kWh sold + capital grant –");
  });

  // Where even a grant of all the capex leaves the account below zero, block 9 holds no grant
  // share, no gap, and writes `reachable: false` on its split
  it("says not reachable where no grant closes the account, never a dash or USD 0", () => {
    const row = {
      instruments: ["operating_subsidy", "capital_grant"],
      amount: { operating_subsidy_usd_kwh: 0.0274, capital_grant_share_of_capex: null },
      reaches: false,
      capital_gap_per_connection_usd: null,
      per_connection_usd: null,
    };
    expect(amounts(row)).toBe("operating subsidy USD 0.027 a kWh sold + capital grant: not reachable");
    expect(rowPerConnection(row)).toBe("not reachable");
    expect(rowPerConnection({ ...row, amount: { operating_subsidy_usd_kwh: 0.0274, capital_grant_share_of_capex: 0.4 }, per_connection_usd: 812.4 })).toBe("812");

    const gap = { status: "needs_operating_subsidy", capital: { grant_share_of_capex: null, gap_usd: null, per_connection_usd: null }, reachable: false };
    expect(gapPerConnection(gap)).toBe("not reachable");
    // a split that closes carries no `reachable` field and keeps its figure
    expect(gapPerConnection({ status: "needs_operating_subsidy", capital: { per_connection_usd: 1840.2 } })).toBe("1840");
    expect(gapPerConnection({ status: "covers", capital: { per_connection_usd: 0 } })).toBe("0");
  });

  // The row's other two columns, and the currency table's capital gap, say so too, where they read
  // a dash
  it("says not reachable in the row's share of capex and public cost, a dash where the row carries neither", () => {
    const row = {
      instruments: ["operating_subsidy", "capital_grant"],
      amount: { operating_subsidy_usd_kwh: 0.0274, capital_grant_share_of_capex: null },
      reaches: false,
      per_connection_usd: null,
    };
    expect(rowShareOfCapex(row)).toBe("not reachable");
    expect(rowPublicCost(row)).toBe("not reachable");
    // a grant that closes: the operating account's row carries neither figure, so the dash is true
    const closes = { ...row, amount: { operating_subsidy_usd_kwh: 0.0274, capital_grant_share_of_capex: 1.0 }, reaches: true };
    expect(rowShareOfCapex(closes)).toBe("–");
    expect(rowPublicCost(closes)).toBe("–");
    // a single instrument keeps its figures
    const grant = { instruments: ["capital_grant"], amount: 0.8948, share_of_capex: 0.8948, public_cost_pv_usd: 412345.6 };
    expect(rowShareOfCapex(grant)).toBe("89%");
    expect(rowPublicCost(grant)).toBe("412,346");
  });

  it("says not reachable in a currency bundle's capital gap where its split needed one and holds none", () => {
    expect(bundleGap({ status: "needs_operating_subsidy", capital_gap_per_connection_usd: null })).toBe("not reachable");
    expect(bundleGap({ status: "capital_gap", capital_gap_per_connection_usd: null })).toBe("not reachable");
    expect(bundleGap({ status: "viable", capital_gap_per_connection_usd: null, reachable: false })).toBe("not reachable");
    expect(bundleGap({ status: "needs_operating_subsidy", capital_gap_per_connection_usd: 3108.8 })).toBe("3109");
    // no sales: no gap a connection for another reason, so the dash stays
    expect(bundleGap({ status: "no_sales", capital_gap_per_connection_usd: null })).toBe("–");
    expect(bundleGap({ status: "viable", capital_gap_per_connection_usd: 0 })).toBe("0");
  });

  it("keeps the single and paired instruments as before", () => {
    expect(amounts({ instruments: ["capital_grant"], amount: 0.8948 })).toBe("89% of the capex");
    expect(amounts({ instruments: ["rbf"], amount: 412.3 })).toBe("USD 412 a connection");
    expect(amounts({ instruments: ["capital_grant", "buy_down"], amount: { capital_grant: 0.4474, buy_down: 0.0512 } })).toBe(
      "capital grant 45% of the capex + buy down USD 0.051 a kWh",
    );
  });
});
