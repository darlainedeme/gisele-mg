import { describe, expect, it, vi } from "vitest";
vi.mock("../components/InPlaceOpts", () => ({ InPlaceOpts: () => null }));
import { renderToStaticMarkup } from "react-dom/server";
import type { Study } from "../study";
import { NetworkResults } from "./NetworkResults";
import { adjustedCheck, adjustedQuantities, lvReachExplanation, networkSizing, cableName, networkLineText, noDesignLine } from "./networkDisplay";

const set = { households_in_set_p50: 600, productive_users: 27, public_facilities: 1, design_year: 6 };
const quantity = (value: number, unit: string) => ({ value, unit, tag: "default", status: "computed", sources: [] });
function page(tab: string, network: Record<string, unknown>) {
  const study = { blocks: { block7: network, block3: { offer: { tariff_usd_per_kwh: 0.1039 } } } } as unknown as Study;
  return renderToStaticMarkup(<NetworkResults study={study} tab={tab} go={() => undefined} />);
}

describe("Network, from the stored run", () => {
  it("says why there is no design: block 7's own reason, such as the input guard's sentence", () => {
    const guard = "building b1: its irrigation pump (productive load pu_1) draws 242.8 kVA (194.2 kW at power factor 0.8) on a single-phase connection, above the 15 kVA a single-phase connection carries (block7.guard_1ph_max_kva, D); it needs a dedicated transformer or a medium-voltage connection";
    const stopped = { status: "infeasible", message: guard };
    expect(noDesignLine(stopped)).toBe(`The saved run has no completed network design: ${guard}. Its available results are shown below.`);
    expect(page("design", stopped)).toContain("it needs a dedicated transformer or a medium-voltage connection. Its available results");
    expect(noDesignLine({ status: "no_customers", message: "nobody to connect" })).toBe("The saved run has no completed network design: nobody is available to connect. Its available results are shown below.");
    // an older record with no reason, or a run that has not designed yet, says no more than before
    expect(noDesignLine({ status: "infeasible" })).toBe("The saved run has no completed network design. Its available results are shown below.");
    expect(noDesignLine({})).toBe("The saved run has no completed network design. Its available results are shown below.");
  });
  it("says unchanged for equal quantities and preserves changes or missing evidence", () => {
    expect(adjustedQuantities({ cable_m_design: 9239, cable_m: 9239, drops_design: 12, drops: 10, meters_design: 0, meters: 0 })).toBe("cable is unchanged at 9239 m; service drops change from 12 to 10; meters are unchanged at 0");
    expect(adjustedQuantities({})).not.toContain("unchanged");
    expect(adjustedCheck({ buildings_beyond_p90_set: 1 })).toContain("1 additional building connects outside the larger customer group used to size the cables");
    expect(adjustedCheck({ buildings_beyond_p90_set: 2 })).toContain("2 additional buildings connect");
    expect(adjustedCheck({ buildings_beyond_p90_set: 0 })).toContain("saved voltage and loading checks cover");
    expect(adjustedCheck({})).toContain("not recorded");
  });
  it("explains why a kept LV design can exceed the distance target and links to Checks", () => {
    const network = { status: "computed", mv_option: { chosen: "lv_only" }, power_house: { within_reach: false }, electrical: { voltage_check: { status: "passes", feeders_checked: 2, worst_drop: 0.06, country_tolerance: 0.1 } } };
    expect(lvReachExplanation(network)).toContain("6%, within the 10% limit");
    expect(page("lv-or-mv", network)).toContain("See Checks");
    expect(lvReachExplanation({ ...network, power_house: { within_reach: true } })).toBeNull();
    expect(lvReachExplanation({ ...network, mv_option: { chosen: "mv_lv" } })).toBeNull();
    for (const voltage_check of [{}, { status: "not checked" }, { status: "passes", feeders_checked: 2, worst_drop: 0.12, country_tolerance: 0.1 }]) expect(lvReachExplanation({ ...network, electrical: { voltage_check } })).toBeNull();
    expect(page("design", network)).toContain("Route length counts each shared path once; cable length counts every circuit along it.");
  });
  it("names the actual routing inputs and offer, not the total meter count", () => {
    expect(networkSizing({ connected_set: { ...set, meters_p50: 628 } }, 0.1039)).toBe("Sized for 600 households, 27 businesses and 1 public facility in year 6 at USD 0.1039/kWh (the offer).");
    expect(networkSizing({ connected_set: { ...set, productive_users: 0, public_facilities: 0 } }, 0)).toContain("0 businesses and 0 public facilities in year 6 at USD 0/kWh");
  });
  it("does not turn absent counts or tariffs into zero", () => {
    expect(networkSizing({ connected_set: { households_in_set_p50: 600 } }, 0.1)).toBeNull();
    expect(networkSizing({ connected_set: set }, null)).toContain("offer tariff was not recorded");
    expect(page("design", {})).toContain("does not record all three counts");
  });
  it("puts every cable and equipment quantity in one visible table, preserving units and zero", () => {
    const html = page("bill-of-quantities", { cable_m: { "ABC 4x35": quantity(708.9, "m") }, mv_cable_m: { "ACSR 50 Rabbit": quantity(1200, "m") }, bill: { poles_total: quantity(202, "poles"), transformers: quantity(0, "units") } });
    expect(html).toContain("Aerial bundled cable 4 × 35 mm²");
    expect(html).toContain("708.9");
    expect(html).toContain("MV cable: Aluminium conductor, steel reinforced 50 Rabbit");
    expect(html).toContain("202");
    expect(html).toContain('>0 units<');
    expect(html).not.toMatch(/<details|aria-expanded|How this is calculated/);
    expect(html.match(/<table/g)).toHaveLength(1);
    expect(cableName("unknown conductor")).toBe("unknown conductor");
  });
  it("keeps an unrouted workshop untested and exposes the missing reason", () => {
    const html = page("checks", { electrical: { motor_starting: { rows: [{ id: "workshop", type: "Carpentry workshop", motor_kw: 3, status: "not on the design", methods: [] }] } } });
    expect(html).toContain("No connection on the routed network");
    expect(html).toContain("Not checked");
    expect(html).toContain("does not identify it");
    expect(html).not.toContain("a stronger line");
    expect(html).not.toContain("flagged");
  });
  it("retains the river split finding when the saved run supplies it", () => {
    const html = page("design", { connected_set: set, river_split: { split: true, buildings: 100, served_side_buildings: 60, cut_by_water: 40, served_side: "east" } });
    expect(html).toContain("A river splits this site");
    expect(html).toContain("60 of 100");
  });
  it("explains line types without exposing routing ids or raw attributes", () => {
    expect(networkLineText("backbone", { feeder: 0, conductor: "ABC 4x50", node: 123 })).toBe("Low-voltage feeder 1 · Aerial bundled cable 4 × 50 mm²");
    expect(networkLineText("drops", { drop_m: 36.9, id: "private-id" })).toBe("Service drop, 36.9 m");
    expect(networkLineText("transformers", { rating_kva: 25, phases: 3 })).toBe("Pole transformer, 25 kVA, three-phase");
  });
});
