import { describe, expect, it } from "vitest";
import { protectionLine, feederDrop, feederLosses, motorLine, voltageLine } from "./networkChecks";

describe("the network checks' wording", () => {
  it("never proposes an electrical fix for a motor outside the routed design", () => {
    const m = motorLine({ type: "Carpentry workshop", motor_kw: 3, status: "not on the design", methods: [] });
    expect(m.verdict).toBe("Not checked");
    expect(m.dol).toBe("Not checked");
    expect(m.bad).toBe(false);
    expect(m.fix).not.toBe("a stronger line");
  });
  it("marks a feeder over the country's tolerance", () => {
    expect(feederDrop({ voltage_drop_horizon: 0.052, within_country_limit: true }, 0.1)).toEqual({ text: "5.2%", bad: false });
    expect(feederDrop({ voltage_drop_horizon: 0.12, within_country_limit: false }, 0.1).bad).toBe(true);
    expect(feederDrop({}, 0.1).text).toBe("–");
    expect(feederLosses({ losses_share: 0.034 })).toBe("3.4%");
    expect(feederLosses({ losses_annual_kwh: 1234.4 })).toBe("1,234 kWh");
  });

  it("says where every feeder stands against the tolerance", () => {
    const vc = {
      country_tolerance: 0.1,
      planning_drop_limit: 0.06,
      country_basis: "the country table's",
      status: "passes",
      feeders_checked: 3,
      feeders_over_country_limit: [],
      worst_feeder: 2,
      worst_drop: 0.057,
    };
    const line = voltageLine(vc) ?? "";
    expect(line).toContain("country's supply tolerance is 10%");
    expect(line).toContain("sized to 6%");
    expect(line).toContain("All 3 pass; the largest drop is 5.7% on feeder 2");
    expect(voltageLine({ ...vc, status: "fails", feeders_over_country_limit: [0, 2] })).toContain("feeders 1, 3");
    expect(voltageLine(undefined)).toBeNull();
  });

  it("gives a mill's verdict and its costed fix", () => {
    const row = {
      id: "m1",
      type: "Grain mill",
      motor_kw: 11,
      phases: 3,
      status: "checked",
      feeder: 2,
      path_m: 412.4,
      source: "the power house's busbar",
      methods: [{ method: "direct on line", dip: 0.185, start_kva: 97.06 }],
      verdict: "flagged, fixed",
      fix: { method: "soft starter", cost_usd: 385 },
    };
    const m = motorLine(row);
    expect(m.what).toBe("Grain mill, 11 kW, three-phase");
    expect(m.where).toBe("feeder 2, 412 m from the power house's busbar");
    expect(m.dol).toBe("18.5% dip, 97 kVA");
    expect(m.fix).toBe("soft starter (about USD 385)");
    expect(m.bad).toBe(true);
    // the network's side alone, before the inverter is sized
    const early = motorLine({ ...row, verdict: undefined, fix: undefined, network_pick: "soft starter" });
    expect(early.verdict).toBe("flagged on the network");
    expect(early.fix).toBe("soft starter");
  });
});

describe("the protection status", () => {
  it("names what is not yet checked instead of saying pending", () => {
    const line = protectionLine({ mode: "islanded", status: "islanded protection check pending" });
    expect(line).toContain("the minimum fault current at the far end of each feeder, earthing, protection coordination while the system runs on its own and surge protection");
    expect(line).not.toMatch(/pending/i);
    expect(protectionLine({ mode: "grid_connected", status: "not in M2" })).toContain("joined to the grid");
    expect(protectionLine(undefined)).toBeNull();
  });
});
