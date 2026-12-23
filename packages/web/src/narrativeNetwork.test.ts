import { describe, expect, it, vi } from "vitest";
vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { narrativeText } from "./components/Narrative";
import { networkValues } from "./narrativeNetwork";
import { narrativeValues } from "./narrativeValues";
import type { Study } from "./study";

const quantity = (value: number, status = "computed") => ({ value, status, unit: "m", tag: "default" });
const network = {
  status: "computed", connected_set: { households_in_set_p50: 10, productive_users: 2, public_facilities: 0 },
  lengths: { route_m: quantity(1250), cable_total_m: quantity(9000), mv_route_m: quantity(500) },
  unreachable: [{ building_id: "a" }], not_connected: [{ building_id: "b" }],
  feeders: [{ feeder: 0, customers: 5 }, { feeder: 1, customers: 7.5 }],
  electrical: {
    voltage_check: { feeders: 2, feeders_checked: 2, feeders_over_country_limit: [1], worst_drop: 0.12, country_tolerance: 0.1 },
    motor_starting: { rows: [{ status: "not on the design" }, { status: "checked", verdict: "flagged" }] },
  },
  bill: { meters_single_phase: quantity(10), meters_three_phase: quantity(2), poles_total: quantity(20), transformer_3ph_25kva: quantity(1) },
  cable_m: { "ABC 4x35": quantity(1000) }, mv_cable_m: { "ACSR 50": quantity(500) },
  mv_option: { chosen: "mv_lv", comparison: { lv_only_usd: 3000, mv_lv_usd: 2500, lv_only_losses_pv_usd: 900, mv_lv_losses_pv_usd: 200 } },
};
const study = (b = network) => ({ blocks: { block7: b, block7_connect: { cap_usd: quantity(800) }, block3: { offer: { tariff_usd_per_kwh: 0.1234 } } } }) as unknown as Study;

describe("Network's LV or MV line where the comparison has no figures", () => {
  const lvOrMv = (b: typeof network) => narrativeText("network", "lv-or-mv", networkValues(study(b)), null)!.shows;
  it("says the comparison's figures where both are stored, and no fallback", () => {
    expect(lvOrMv(network)).toBe("The comparison gives USD 3000 for a low-voltage design and USD 2500 for a design with a medium-voltage backbone, with the medium-voltage backbone selected.");
  });
  it("says low voltage alone cannot reach every connection where its design is stored as infeasible", () => {
    const b = { ...structuredClone(network), mv_option: { chosen: "mv_lv", lv_only: { status: "infeasible", comparison_usd: null }, comparison: { lv_only_usd: null, mv_lv_usd: 521517.9 } } } as unknown as typeof network;
    expect(lvOrMv(b)).toBe("No design on low voltage alone passes the network's checks here, so the design uses a medium-voltage backbone.");
  });
  it("says the run stores no comparison where it has none, and nothing on a design not computed", () => {
    const b = { ...structuredClone(network), mv_option: { chosen: "lv_only" } } as unknown as typeof network;
    expect(lvOrMv(b)).toBe("This run stores no comparison of low and medium voltage, so this page shows the design it chose.");
    expect(lvOrMv({ status: "no_customers" } as typeof network)).toBe("");
  });
});

describe("approved Network sentences", () => {
  it("uses singular and plural customer labels, including zero", () => {
    for (const [n, expected] of [[0, "0 households, 0 businesses and 0 public facilities"], [1, "1 household, 1 business and 1 public facility"], [2, "2 households, 2 businesses and 2 public facilities"]] as const) {
      const b = structuredClone(network);
      b.connected_set = { households_in_set_p50: n, productive_users: n, public_facilities: n };
      expect(narrativeText("network", "design", networkValues(study(b)), null)!.shows).toContain(expected);
    }
  });
  it("fills all six rows with saved inputs, routes, checks and capital costs", () => {
    const s = study();
    const before = JSON.stringify(s);
    const v = networkValues(s);
    expect(v).toMatchObject({ network_route_km: "1.75", tariff_usd: "0.1234", outside_design_count: "2", largest_feeder_connections: "8", meter_count: "12", pole_count: "20", lv_cost_usd: "3000", mv_cost_usd: "2500" });
    expect(v.network_check_summary).toContain("1 motor starts not checked");
    expect(v.coverage_explanation).toContain("USD 800");
    expect(v.phase_summary).toContain("three-phase transformer, 25 kVA");
    for (const tab of ["design", "feeders", "checks", "bill-of-quantities", "lv-or-mv", "meters-poles-and-phases"]) {
      const text = narrativeText("network", tab, narrativeValues(s, "network", tab, "central"), null)!;
      expect(text.shows.length).toBeGreaterThan(20);
      expect(text.change).toContain("Run at the top");
      expect(text.shows).not.toMatch(/NaN|undefined|\{|node|building_id/);
    }
    expect(JSON.stringify(s)).toBe(before);
  });
  it("keeps missing evidence absent, accepts zero and excludes a failed alternative", () => {
    const v = networkValues(study({ status: "no_customers" } as typeof network));
    expect(v.meter_count).toBeNull();
    expect(v.outside_design_count).toBeNull();
    expect(v.selected_network_option).toBeNull();
    expect(narrativeText("network", "checks", v, null)!.shows).toBe("");
    const b = structuredClone(network);
    b.mv_option.chosen = "lv_only";
    b.bill.meters_three_phase = quantity(0);
    b.unreachable = []; b.not_connected = [];
    expect(networkValues(study(b))).toMatchObject({ network_route_km: "1.25", meter_count: "10", outside_design_count: "0" });
    b.bill.meters_single_phase = quantity(100, "unavailable");
    expect(networkValues(study(b)).meter_count).toBeNull();
  });
});
