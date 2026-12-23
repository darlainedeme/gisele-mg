// MicroGridsPy's tab reads its sizing costed as block 6 costs the preview's, with MicroGridsPy's
// own objective beside it; an output from before that re-cost carries the objective alone and opens
// as it did.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: { table: vi.fn() }, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./pages/maps", () => ({ usePageMap: () => undefined }));

import { MgpyPage, SupplyTabs, byTechnology, tabState } from "./pages/Mgpy";
import type { PageProps } from "./App";
import type { Sizing } from "./sizing";

type Rec = Record<string, unknown>;
const V = (value: number, unit: string) => ({ value, unit, tag: "default", status: "computed" });
const RUN = "r_test";

const OLD: Rec = {
  site_id: "s",
  status: "computed",
  engine: "MicroGridsPy 2.1",
  tariff: { kind: "offer", tariff_usd_kwh: 0.14, rule: "the offer" },
  sizes: {
    pv_kwp: V(40, "kWp"),
    battery_kwh_usable: V(80, "kWh"),
    genset_kw: V(3, "kW"),
    pv_kwp_first: V(35, "kWp"),
    battery_kwh_first: V(70, "kWh"),
  },
  npc_usd: V(123456, "USD"),
  lcoe_usd_kwh: V(0.5, "USD/kWh"),
  npc_parts: { investment: V(90000, "USD"), battery_wear: V(20000, "USD") },
  battery: { capacity_kwh: 80, wear_npc_usd: 20000 },
  generator: { capacity_kw: 3 },
};
const COSTED: Rec = {
  npc_usd: 111111,
  lcoe_usd_kwh: 0.45,
  objective_npc_usd: 122000,
  parts: { pv: 40000, battery: 50000, battery_inverter: 9000, total: 111111, lost_load_penalty: 1456 },
  lines: { battery_inverter: { capital: 6000, replacements: 3000, salvage: 0, fixed_om: 0, running: 0, total: 9000 } },
  battery_inverter: {
    kw: 15,
    discharge_peak_kw: 15,
    charge_peak_kw: 24.5,
    c_rate_cap_kw: 40,
    raised: false,
    check: { uncapped: { unserved_kwh: 0 }, capped: { unserved_kwh: 0 }, extra_curtailed_kwh: 12, extra_genset_running_hours: 3, extra_fuel_l: 1.5 },
  },
  lives: { battery_years: 10, battery_calendar_years: 10, battery_cycle_life: 4500, battery_cycles_a_year: 315, genset_years: 15 },
  checks: { investment_usd: [90000, 90000] },
};

function render(b: Rec, part?: string): string {
  const study = {
    site: null,
    runId: RUN,
    status: { run: { params: {} }, blocks: [] },
    blocks: { block6_mgpy: b },
    blockRun: { block6_mgpy: RUN },
    swapped: false,
  } as unknown as PageProps["study"];
  const props = { study, config: {}, bundle: "central", go: () => undefined, setMap: () => undefined } as unknown as PageProps;
  return renderToStaticMarkup(<MgpyPage {...props} part={part} />).replace(/,/g, "");
}

describe("MicroGridsPy's tab", () => {
  it("leads with the re-cost on block 6's accounting, the objective beside it", () => {
    const html = render({ ...OLD, costed: COSTED });
    expect(html).toContain("Costed as the quick sizing is costed");
    expect(html).toContain("its net present cost is 111111 USD");
    expect(html).toContain("own objective counts 123456 USD");
    expect(html).toContain("Inverter-charger");
    // the re-cost's own lines are on the tab's Battery and Generator parts
    expect(html).not.toContain("Life in the re-cost");
    const costs = render({ ...OLD, costed: COSTED }, "battery");
    expect(costs).toContain("15 kW: the largest discharge");
    expect(costs).toContain("capped at the rating");
    expect(costs).toContain("the generator +3 hours");
    expect(costs).toContain("Life in the re-cost");
    expect(costs).not.toContain("years at its running hours");
    expect(render({ ...OLD, costed: COSTED }, "generator")).toContain("15 years at its running hours");
    // the re-cost's table is a part of its own, which a run from before the re-cost does not have
    expect(render({ ...OLD, costed: COSTED }, "recost")).toContain("Battery inverter-charger");
  });

  it("opens an output from before the re-cost as it did", () => {
    const html = render(OLD);
    expect(html).toContain("Its net present cost is 123456 USD");
    expect(html).not.toContain("Costed as block 6");
    expect(render(OLD, "battery")).not.toContain("Life in the re-cost");
    expect(render(OLD, "generator")).not.toContain("Life in the re-cost");
    // no re-cost part on such a run: asked for, the tab opens on its first part
    expect(render(OLD, "recost")).toContain("Its net present cost is 123456 USD");
    expect(html).not.toContain("NaN");
  });
});

describe("Investment and O&M by technology, one table", () => {
  it("joins the two on the technology and keeps every row and column", () => {
    const inv = [
      { technology: "PV", first_step_usd: 1000, total_usd: 1500 },
      { technology: "Battery", first_step_usd: 2000, total_usd: 2600 },
    ];
    const om = [
      { technology: "PV", share_of_capex_a_year: 0.015, usd_a_year_last_step: 22.5 },
      { technology: "Wind", share_of_capex_a_year: 0.02, usd_a_year_last_step: 10 },
      { technology: "Battery", share_of_capex_a_year: 0.01, total_usd: 7 },
    ];
    const { rows, digitsOf } = byTechnology(inv, om);
    expect(rows.map((r) => r.technology)).toEqual(["PV", "Battery", "Wind"]);
    expect(rows[0]).toEqual({ technology: "PV", first_step_usd: 1000, total_usd: 1500, share_of_capex_a_year: 0.015, usd_a_year_last_step: 22.5 });
    // a name both tables use keeps the O&M one apart, and the investment's value stays
    expect(rows[1].total_usd).toBe(2600);
    expect(rows[1].om_total_usd).toBe(7);
    expect(digitsOf).toEqual({ share_of_capex_a_year: 3, usd_a_year_last_step: 3, om_total_usd: 3 });
  });
});

describe("MicroGridsPy's tab label", () => {
  const study = (blocks: Rec[]) =>
    ({ status: { run: { params: {} }, blocks } }) as unknown as PageProps["study"];
  const absent = { state: "absent" } as unknown as Sizing;

  it("says a run saved before the step does not have it, never that it is computing", () => {
    const html = renderToStaticMarkup(<SupplyTabs on="preview" go={() => undefined} state="absent" />);
    expect(html).toContain("MicroGridsPy (not in this run)");
    expect(html).not.toContain("computing");
    expect(tabState(study([]), absent, false)).toBe("absent");
  });

  it("follows the step's row on a run from before the preview-first design", () => {
    expect(tabState(study([{ block: "block6_mgpy", status: "done" }]), absent, true)).toBe("done");
    expect(tabState(study([{ block: "block6_mgpy", status: "running" }]), absent, false)).toBe("running");
    expect(tabState(study([{ block: "block6_mgpy", status: "failed" }]), absent, false)).toBe("failed");
    const html = renderToStaticMarkup(<SupplyTabs on="mgpy" go={() => undefined} state="done" />);
    expect(html).toContain(">MicroGridsPy<");
  });
});

// MicroGridsPy is not a sub-page, so each of its parts sits on the Supply sub-page it
// belongs to, and none is lost
describe("MicroGridsPy's parts on Supply's sub-pages", () => {
  it("places every part on one sub-page, in its order, retitled where Supply's own would read twice", async () => {
    const { mgpyPartsOn } = await import("./pages/Supply");
    const html = render({ ...OLD, costed: COSTED });
    const ids = [...html.matchAll(/data-part="([a-z]+)"/g)].map((m) => m[1]);
    expect(ids.length).toBeGreaterThan(5);
    const all = ids.map((id) => ({ id, title: id, body: null }));
    const placed = ["sizes", "one-week-hour-by-hour", "month-by-month"].flatMap((t) => mgpyPartsOn(t, all).map((p) => p.id));
    // the expansion steps are Phase 1 and expansion's own content since Supply's second pass,
    // drawn there directly, not as a part
    expect([...placed, "steps"].sort()).toEqual([...ids].sort());
    expect(placed).not.toContain("steps");
    expect(mgpyPartsOn("sizes", all)[0]).toMatchObject({ id: "sizes", title: "The detailed sizing" });
    expect(mgpyPartsOn("one-week-hour-by-hour", all).map((p) => p.id)).toEqual(ids.filter((i) => i === "days" || i === "charge"));
    expect(mgpyPartsOn("service-continuity", all)).toEqual([]);
  });
});
