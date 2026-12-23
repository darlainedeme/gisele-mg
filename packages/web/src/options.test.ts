// Study options: the board's switches in their three states, and what a wired switch re-runs, read
// from the run graph by the server's own rule. The graph and the server's re-run sets come from
// src/fixtures/graph.json, which tests/api/test_graph_fixture.py keeps equal to the server's graph
// of today.

import { describe, expect, it } from "vitest";
import fixture from "./fixtures/graph.json";
import {
  choiceLabel,
  offWith,
  ECOOKING,
  ECOOKING_CASE,
  ECOOKING_PRESET,
  ECOOKING_TAKEUP,
  EVERYONE,
  GROUPS,
  PRICE_RESPONSE_SCENARIO,
  SWITCHES,
  everyoneYear,
  pagesOf,
  rerunsOf,
  wired,
  type OptContext,
} from "./options";
import type { GraphExport, RunParams } from "./types";

const g = fixture.graph as unknown as GraphExport;
const serverReruns = fixture.reruns as Record<string, string[]>;

describe("population productive defaults", () => {
  it("keeps the method on by default, defaults entrepreneurs on within it, and respects an opt-out", () => {
    const population = wired().find((s) => s.id === "population-productive")!;
    const entrepreneurs = wired().find((s) => s.id === "entrepreneurs")!;
    const key = "block4.population_productive";
    const ent = "block4.household_entrepreneurs";
    expect(population.read(ctx({}))).toBe(true);
    expect(population.read(ctx({ assumptions: { [key]: false } }, { [key]: false }))).toBe(false);
    expect(population.apply(false, ctx({}))).toEqual({ assumptions: { [key]: false } });
    expect(population.apply(true, ctx({ assumptions: { [key]: false } }))).toEqual({ assumptions: {} });
    expect(entrepreneurs.read(ctx({}, { [key]: true }))).toBe(true);
    expect(entrepreneurs.apply(false, ctx({}, { [key]: true }))).toEqual({ assumptions: { [ent]: false } });
    expect(entrepreneurs.read(ctx({ assumptions: { [ent]: false } }, { [key]: true, [ent]: false }))).toBe(false);
    expect(rerunsOf(g, population.keys)).toContain("block4");
  });
});

function ctx(params: Partial<RunParams>, values: Record<string, unknown> = {}, defaults: Record<string, unknown> = {}): OptContext {
  return { params, value: (k) => (k in values ? values[k] : undefined), defaultOf: (k) => defaults[k] };
}

describe("the board's switches", () => {
  it("keeps public-facility off selectable after a server-only default activation", () => {
    const s = wired().find((x) => x.id === "all-public-facilities")!;
    const key = "block3.all_public_facilities";
    expect(s.apply(false, ctx({ assumptions: { [key]: true } }, {}, { [key]: false }))).toEqual({ assumptions: {} });
    expect(s.apply(true, ctx({}, {}, { [key]: false }))).toEqual({ assumptions: { [key]: true } });
    expect(s.apply(false, ctx({}, {}, { [key]: true }))).toEqual({ assumptions: { [key]: false } });
    expect(s.apply(true, ctx({ assumptions: { [key]: false } }, {}, { [key]: true }))).toEqual({ assumptions: {} });
  });
  it("names public facilities' schedules in plain words for a reader, the models only in working notes", () => {
    const s = wired().find((x) => x.id === "all-public-facilities")!;
    expect(s.source?.reader).toBe("published facility schedules");
    expect(s.source?.text).toBe("RAMP and REopt schedules");
  });
  it("are the board’s 42, the household-entrepreneur, seasonality, price-response, household-size, solar-source, safety-margin, power-floor, floor-coincidence, LV reuse and solar P value switches, in six groups, in the board's order", () => {
    expect(SWITCHES).toHaveLength(77);
    // Demand has the board's 7, the household-entrepreneur switch, the harvest seasons, the
    // productive price response and the household size, Supply its 7, the solar source when PVGIS
    // is down, the safety margin, the power floor and its coincidence uplift, Network its 7 and the
    // reuse of mapped LV lines, Data and sharing its 7 and the solar yield's P50 to P99, a display
    // switch beside the verdict's range.
    expect(GROUPS.map((x) => SWITCHES.filter((s) => s.group === x.id).length)).toEqual([10, 18, 19, 8, 12, 10]);
  });

  it("are wired, locked on or not built", () => {
    const of = (st: string) => SWITCHES.filter((s) => s.state === st).map((s) => s.id);
    expect(of("wired")).toEqual([
      "wealth-link",
      "everyone",
      "connection-share",
      "productive",
      "population-productive",
      "all-public-facilities",
      "entrepreneurs",
      "income-feedback",
      "seasonality",
      "price-response",
      "appliance-finance",
      "candidates-realised",
      "growth",
      "unelectrified",
      "household-size",
      "household-library",
      "ecooking",
      "ecooking-takeup",
      "asset-ageing",
      "mgpy",
      "solar-fallback",
      "plot-fit",
      "pv-siting",
      "wind",
      "biomass",
      "residue-season",
      "hydro",
      "hydro-propose",
      "safety-margin",
      "power-floor",
      "floor-coincidence",
      "reliability",
      "mv",
      "cap",
      "reuse-lv",
      "rate-scenarios",
      "shs-eligibility",
      "instrument-scenario",
      "solar-uncertainty",
      "debt-currency",
    ]);
    // the features run on every study, but no run parameter switches them
    expect(of("locked")).toEqual(["minigrid", "grid", "diesel", "lenses"]);
    // block 9's de-risking toggles are live on Closing the gap, not unbuilt, and the fee in
    // instalments on Demand's offer
    expect(of("elsewhere")).toEqual(["instalments", "capital-grant", "rbf", "concessional"]);
    // the view rows only change what the pages show
    expect(of("view")).toEqual(["regulator", "range", "local-currency"]);
    for (const s of SWITCHES) if (s.state === "planned") expect(s.milestone).toBeTruthy();
    for (const s of SWITCHES)
      if (s.state === "elsewhere" && s.id !== "instalments") {
        expect(s.where).toBe("Closing the gap");
        expect(s.note).toMatch(/^Live on Business model, Closing the gap: .*placeholder deltas until an instrument table is sourced$/);
      }
    const inst = SWITCHES.find((s) => s.id === "instalments");
    expect(inst?.state === "elsewhere" && inst.where).toBe("Demand");
    expect(of("planned")).toHaveLength(26);
  });
});

describe("what a wired switch re-runs", () => {
  it("is the server's re-run set, rebuilt from the graph alone", () => {
    for (const [key, steps] of Object.entries(serverReruns)) expect(rerunsOf(g, [key])).toEqual(steps);
  });

  it("names the pages it fills", () => {
    const mgpy = wired().find((s) => s.id === "mgpy")!;
    expect(pagesOf(g, rerunsOf(g, mgpy.keys))).toEqual(["Supply", "Network", "Costs", "Business model"]);
  });
});

describe("a wired switch's value and the run it starts", () => {
  const byId = (id: string) => wired().find((s) => s.id === id)!;

  it("runs electric cooking off by default, or on one case, chosen from a dropdown", () => {
    const sw = byId("ecooking");
    expect(sw.group).toBe("demand");
    expect(sw.dropdown).toBe(true);
    expect(sw.keys).toEqual([ECOOKING, ECOOKING_CASE]);
    expect(sw.choices?.map((c) => c.id)).toEqual(["off", "epc_stacking", "full_electric_mixed", "measured_partial_use", "menu_events"]);
    // the tab's own names for the cases, EPC spelled out
    expect(sw.choices?.map((c) => c.label)).toEqual([
      "Off",
      "Electric pressure cookers beside other fuels",
      "Full electric, mixed menu",
      "Measured partial use",
      "Menu events",
    ]);
    // no recipe record is admitted, so menu events is listed but not offered
    expect(sw.choices?.filter((c) => c.milestone).map((c) => c.id)).toEqual(["menu_events"]);
    expect(sw.read(ctx({}))).toBe("off");
    expect(sw.read(ctx({}, { [ECOOKING]: false, [ECOOKING_CASE]: "full_electric_mixed" }))).toBe("off");
    // the case is the run's row's, its default the register's: none is written here
    expect(sw.read(ctx({}, { [ECOOKING]: true, [ECOOKING_CASE]: "epc_stacking" }))).toBe("epc_stacking");
    expect(sw.read(ctx({}, { [ECOOKING]: true }, { [ECOOKING_CASE]: "full_electric_mixed" }))).toBe("full_electric_mixed");
    const register = { [ECOOKING_CASE]: "epc_stacking" };
    const base = ctx({ assumptions: { "block3.draws_note": 1, [ECOOKING]: true, [ECOOKING_CASE]: "full_electric_mixed" } }, {}, register);
    // off leaves no cooking edit behind, so it lands on the run the default made
    expect(sw.apply("off", base)).toEqual({ assumptions: { "block3.draws_note": 1 } });
    // the register's default case is no edit of the case, whichever case the register names
    expect(sw.apply("epc_stacking", ctx({}, {}, register))).toEqual({ assumptions: { [ECOOKING]: true } });
    expect(sw.apply("measured_partial_use", ctx({}, {}, register))).toEqual({ assumptions: { [ECOOKING]: true, [ECOOKING_CASE]: "measured_partial_use" } });
    expect(sw.apply("measured_partial_use", ctx({}, {}, { [ECOOKING_CASE]: "measured_partial_use" }))).toEqual({ assumptions: { [ECOOKING]: true } });
    // block 3 reads both keys, so the change re-runs demand and every step after it
    expect(rerunsOf(g, sw.keys)).toContain("block3");
    expect(pagesOf(g, rerunsOf(g, sw.keys))).toContain("Supply");
  });

  it("takes cooking's take-up from the register's presets, or the user's own share, and only while cooking is on", () => {
    const sw = byId("ecooking-takeup");
    expect(sw.dropdown).toBe(true);
    expect(sw.keys).toEqual([ECOOKING_PRESET]);
    expect(sw.enabledBy).toBe("ecooking");
    expect(sw.choicesFrom).toBe(ECOOKING_PRESET);
    expect(sw.choices?.map((c) => c.id)).toEqual(["none", "cash_retail", "appliance_finance", "subsidised_epc"]);
    // the stand-ins carry no share: the shares are the register's
    for (const c of sw.choices ?? []) expect(c.label).not.toMatch(/\d/);
    const register = [
      { value: "none", label: "None: the share entered below (0 until set)" },
      { value: "cash_retail", label: "5%: cash retail, no programme" },
      { value: "appliance_finance", label: "25%: appliance finance with training" },
      { value: "subsidised_epc", label: "50%: free or subsidised EPC with training" },
    ];
    expect((sw.choices ?? []).map((c) => choiceLabel(c, register))).toEqual([
      // "entered below" is the drawer's layout, so "none" keeps its own words
      "Your own share, none until you enter one",
      "5%: cash retail, no programme",
      "25%: appliance finance with training",
      "50%: free or subsidised EPC with training",
    ]);
    // a register change reaches the page
    expect(choiceLabel(sw.choices![2], [{ value: "appliance_finance", label: "30%: appliance finance with training" }])).toBe("30%: appliance finance with training");
    expect(sw.shows?.key).toBe(ECOOKING_TAKEUP);
    expect(sw.read(ctx({}))).toBe("none");
    expect(sw.read(ctx({}, { [ECOOKING_PRESET]: "appliance_finance" }))).toBe("appliance_finance");
    expect(sw.apply("appliance_finance", ctx({}))).toEqual({ assumptions: { [ECOOKING_PRESET]: "appliance_finance" } });
    expect(sw.apply("none", ctx({ assumptions: { [ECOOKING_PRESET]: "cash_retail" } }))).toEqual({ assumptions: {} });
    // off while cooking is off, live once a case is chosen
    expect(offWith(sw, (s) => (s.id === "ecooking" ? "off" : "none"))).toBe(true);
    expect(offWith(sw, (s) => (s.id === "ecooking" ? "measured_partial_use" : "none"))).toBe(false);
    expect(offWith(byId("ecooking"), () => "off")).toBe(false);
  });

  it("models who connects by default, and sets everyone from year N with the year beside it", () => {
    const sw = byId("everyone");
    expect(sw.keys).toEqual([EVERYONE]);
    expect(sw.group).toBe("who");
    expect(sw.choices?.map((c) => c.label)).toEqual(["Model who is likely to connect", "Everyone connects"]);
    expect(sw.read(ctx({}))).toBe("model");
    expect(sw.read(ctx({}, { [EVERYONE]: 0 }))).toBe("model");
    expect(sw.read(ctx({}, { [EVERYONE]: 3 }))).toBe("everyone@3");
    expect(sw.apply("everyone", ctx({ assumptions: { other: 1 } }))).toEqual({ assumptions: { other: 1, [EVERYONE]: 1 } });
    expect(sw.apply("everyone@4", ctx({}))).toEqual({ assumptions: { [EVERYONE]: 4 } });
    expect(sw.apply("model", ctx({ assumptions: { other: 1, [EVERYONE]: 4 } }))).toEqual({ assumptions: { other: 1 } });
    expect(everyoneYear("model")).toBeNull();
    expect(everyoneYear("everyone")).toBe(1);
    expect(everyoneYear("everyone@7")).toBe(7);
    // it re-runs from demand on: block 3 and everything after it
    expect(rerunsOf(g, sw.keys)[0]).toBe("block3");
    expect(pagesOf(g, rerunsOf(g, sw.keys))).toEqual(expect.arrayContaining(["Demand", "Supply", "Network", "Business model"]));
  });

  it("keeps asset ageing off by default and clears its edit when turned off", () => {
    const sw = byId("asset-ageing");
    expect(sw.keys).toEqual(["ws05.asset_ageing_enabled"]);
    expect(sw.read(ctx({}))).toBe(false);
    expect(sw.read(ctx({}, { "ws05.asset_ageing_enabled": true }))).toBe(true);
    expect(sw.apply(true, ctx({}))).toEqual({ assumptions: { "ws05.asset_ageing_enabled": true } });
    expect(sw.apply(false, ctx({ assumptions: { "ws05.asset_ageing_enabled": true } }))).toEqual({ assumptions: {} });
    expect(sw.source?.text).toBe("ageing rates (D)");
  });

  it("offers lever 3 off by default, on as the word on, and preserves other edits", () => {
    const sw = byId("candidates-realised");
    const key = "block4.candidates_realised";
    expect(sw.keys).toEqual([key]);
    expect(sw.group).toBe("demand");
    expect(sw.read(ctx({}))).toBe(false);
    expect(sw.read(ctx({}, { [key]: "on" }))).toBe(true);
    expect(sw.apply(true, ctx({ assumptions: { other: 1 } }))).toEqual({ assumptions: { other: 1, [key]: "on" } });
    expect(sw.apply(false, ctx({ assumptions: { other: 1, [key]: "on" } }))).toEqual({ assumptions: { other: 1 } });
    expect(rerunsOf(g, sw.keys)).toContain("block4");
    expect(rerunsOf(g, sw.keys)).not.toContain("block3");
  });

  it("offers the household demand library off by default, on as the word on, and preserves other edits", () => {
    const sw = byId("household-library");
    const key = "block3.household_library";
    expect(sw.keys).toEqual([key]);
    expect(sw.group).toBe("demand");
    expect(sw.read(ctx({}))).toBe(false);
    expect(sw.read(ctx({}, { [key]: "on" }))).toBe(true);
    expect(sw.apply(true, ctx({ assumptions: { other: 1 } }))).toEqual({ assumptions: { other: 1, [key]: "on" } });
    expect(sw.apply(false, ctx({ assumptions: { other: 1, [key]: "on" } }))).toEqual({ assumptions: { other: 1 } });
    expect(rerunsOf(g, sw.keys)).toContain("block3");
  });

  it("offers appliance finance off by default and preserves other edits", () => {
    const sw = byId("appliance-finance");
    const key = "ws03.appliance_finance";
    expect(sw.keys).toEqual([key]);
    expect(sw.group).toBe("demand");
    expect(sw.read(ctx({}))).toBe("off");
    expect(sw.choices?.map((c) => c.id)).toEqual(["off", "paygo", "mfi", "operator-owned"]);
    for (const model of ["paygo", "mfi", "operator-owned"]) {
      expect(sw.read(ctx({}, { [key]: model }))).toBe(model);
      expect(sw.apply(model, ctx({ assumptions: { other: 1 } }))).toEqual({ assumptions: { other: 1, [key]: model } });
    }
    expect(sw.apply("off", ctx({ assumptions: { other: 1, [key]: "paygo" } }))).toEqual({ assumptions: { other: 1 } });
    expect(sw.source?.full).toContain("D_uptake row 6b");
    expect(rerunsOf(g, sw.keys)).toContain("block4");
    expect(rerunsOf(g, sw.keys)).not.toContain("block3");
  });

  it("reads the run's own parameters", () => {
    expect(byId("productive").read(ctx({}))).toBe("on");
    expect(byId("growth").read(ctx({ bundles: ["low", "central", "high"] }))).toBe("all");
    expect(byId("mgpy").read(ctx({ supply_engine: "preview_only" }))).toBe(false);
    expect(byId("unelectrified").read(ctx({}, { "block2.whole_community_unelectrified": true }))).toBe(true);
    expect(byId("mv").read(ctx({}, { "block7.mv_option": "lv_only" }))).toBe(false);
    expect(byId("cap").read(ctx({ assumptions: { "block7.connection_cost_cap_on": false } }))).toBe(false);
    // the reliability target shows its custom value, changed on its Assumptions row
    expect(byId("reliability").read(ctx({}))).toBe("custom");
    expect(byId("reliability").apply("custom", ctx({}))).toEqual({});
    expect(byId("reliability").choices?.find((c) => c.id === "country")?.milestone).toBe(
      "later · reliability and regulator rules",
    );
  });

  it("keeps the household-entrepreneur rule off unless the user turns it on", () => {
    const ent = byId("entrepreneurs");
    expect(ent.keys).toEqual(["block4.household_entrepreneurs"]);
    expect(ent.read(ctx({}))).toBe(false);
    expect(ent.read(ctx({}, { "block4.household_entrepreneurs": false }))).toBe(false);
    expect(ent.read(ctx({}, { "block4.household_entrepreneurs": true }))).toBe(true);
    expect(ent.apply(true, ctx({}))).toEqual({ assumptions: { "block4.household_entrepreneurs": true } });
    const on = ctx({ assumptions: { "block4.household_entrepreneurs": true } });
    expect(ent.apply(false, on)).toEqual({ assumptions: {} });
    // no preset share: the source is the share's own row, 0% unless the user enters one, the named
    // default scenario and why no study supports a positive share
    expect(ent.source?.key).toBe("block4.lever2_share");
    expect(ent.source?.text).toBe("0% unless you enter a share");
    expect(ent.source?.full).toMatch(
      /^No additional businesses: 0% of connected households start a small business by year 5, the named default scenario/,
    );
    expect(ent.source?.full).toMatch(/Lee, Miguel and Wolfram 2020.*Masselus et al\. 2025.*Carabajal et al\. 2024/);
    expect(ent.source?.full).not.toMatch(/5%|15%/);
    // the share is shown beside the switch and set on its Assumptions row; once entered it
    // carries the note
    expect(ent.shows).toEqual({
      key: "block4.lever2_share",
      label: "Households starting a business",
      edited: "No study at rural mini-grid sites yet supports a positive share; this figure is the user's own.",
    });
  });

  it("follows the harvest seasons unless the user turns them off", () => {
    const season = byId("seasonality");
    expect(season.keys).toEqual(["block4.productive_seasonality"]);
    expect(season.read(ctx({}))).toBe(true);
    expect(season.read(ctx({}, { "block4.productive_seasonality": false }))).toBe(false);
    expect(season.read(ctx({}, { "block4.productive_seasonality": true }))).toBe(true);
    expect(season.apply(false, ctx({}))).toEqual({ assumptions: { "block4.productive_seasonality": false } });
    const off = ctx({ assumptions: { "block4.productive_seasonality": false } });
    expect(season.apply(true, off)).toEqual({ assumptions: {} });
    expect(season.source?.full).toContain("On by default");
    // its source: FEWS NET's calendar, credited, and the rule that keeps the year's energy
    expect(season.source?.key).toBe("block4.productive_seasonality");
    expect(season.source?.text).toBe("FEWS NET calendar");
    expect(season.source?.full).toMatch(/FEWS NET's Mozambique Seasonal Calendar \(October 2024\).*year's energy.*Credit FEWS NET/);
    // it re-runs block 4 and everything that sizes on its hourly year
    expect(rerunsOf(g, season.keys)[0]).toBe("block4");
    expect(pagesOf(g, rerunsOf(g, season.keys))).toEqual(expect.arrayContaining(["Productive use", "Supply", "Business model"]));
  });

  it("keeps the productive price response off unless the user turns its -0.5 scenario on", () => {
    const price = byId("price-response");
    expect(price.group).toBe("demand");
    expect(price.label).toBe("Productive price response");
    expect(price.keys).toEqual(["block4.elasticity"]);
    // off: no row yet, or the default elasticity 0; on: any other elasticity, the scenario's
    // or one set on its Assumptions row
    expect(price.read(ctx({}))).toBe(false);
    expect(price.read(ctx({}, { "block4.elasticity": 0 }))).toBe(false);
    expect(price.read(ctx({}, { "block4.elasticity": -0.5 }))).toBe(true);
    expect(price.read(ctx({}, { "block4.elasticity": -0.8 }))).toBe(true);
    // on sets the named scenario, the server's own value (block 4's ELASTICITY_SCENARIO)
    expect(PRICE_RESPONSE_SCENARIO).toBe(fixture.scenarios["block4.elasticity"]);
    expect(price.apply(true, ctx({}))).toEqual({ assumptions: { "block4.elasticity": -0.5 } });
    // off leaves no edit behind, whatever elasticity was set
    const on = ctx({ assumptions: { "block4.elasticity": -0.8, "block7.mv_option": "lv_only" } });
    expect(price.apply(false, on)).toEqual({ assumptions: { "block7.mv_option": "lv_only" } });
    expect(price.source?.key).toBe("block4.elasticity");
    expect(price.source?.text).toBe("-0.5, no local estimate");
    expect(price.source?.full).toMatch(/^Off by default.*\^-0\.5.*range -1\.0 to -0\.2/);
    // it re-runs block 4 and everything that sizes on its load, as the harvest seasons do
    expect(rerunsOf(g, price.keys)).toEqual(rerunsOf(g, ["block4.productive_seasonality"]));
    expect(pagesOf(g, rerunsOf(g, price.keys))).toEqual(expect.arrayContaining(["Productive use", "Supply", "Business model"]));
  });

  it("reads the household size from the census by default, the DHS 2022-23 its named sensitivity", () => {
    const size = byId("household-size");
    expect(size.group).toBe("demand");
    expect(size.keys).toEqual(["block2.household_size_source"]);
    expect(size.choices?.map((c) => c.id)).toEqual(["census", "dhs_2022_23"]);
    expect(size.read(ctx({}))).toBe("census");
    expect(size.read(ctx({}, { "block2.household_size_source": "census" }))).toBe("census");
    expect(size.read(ctx({}, { "block2.household_size_source": "dhs_2022_23" }))).toBe("dhs_2022_23");
    expect(size.apply("dhs_2022_23", ctx({}))).toEqual({ assumptions: { "block2.household_size_source": "dhs_2022_23" } });
    const dhs = ctx({ assumptions: { "block2.household_size_source": "dhs_2022_23" } });
    expect(size.apply("census", dhs)).toEqual({ assumptions: {} });
    expect(size.source?.text).toBe("INE 2017 census");
    expect(size.source?.full).toMatch(/district.*DHS 2022-23.*named sensitivity.*Credit INE/);
    // block 2 resolves it, so the community, the demand and productive use re-run with it
    expect(rerunsOf(g, size.keys).slice(0, 3)).toEqual(["block2", "block3", "block3_high"]);
    expect(pagesOf(g, rerunsOf(g, size.keys))).toEqual(
      expect.arrayContaining(["Community", "Demand", "Productive use", "Business model"]),
    );
  });

  it("takes NASA POWER's year only when the solar-source switch is on, off by default", () => {
    const sun = byId("solar-fallback");
    expect(sun.keys).toEqual(["block5.solar_fallback_nasa"]);
    expect(sun.read(ctx({}))).toBe(false);
    expect(sun.read(ctx({}, { "block5.solar_fallback_nasa": true }))).toBe(true);
    expect(sun.apply(true, ctx({}))).toEqual({ assumptions: { "block5.solar_fallback_nasa": true } });
    expect(sun.apply(false, ctx({ assumptions: { "block5.solar_fallback_nasa": true } }))).toEqual({ assumptions: {} });
    expect(sun.source?.text).toBe("NASA POWER, hourly 2023");
    expect(sun.source?.full).toMatch(/tagged proxy.*PVGIS's typical year, tagged measured, is the default/);
    // it re-runs block 5 and everything after it
    expect(rerunsOf(g, sun.keys)[0]).toBe("block5");
    expect(pagesOf(g, rerunsOf(g, sun.keys))).toEqual(expect.arrayContaining(["Site and resource", "Supply", "Business model"]));
  });

  it("starts the wind, biomass, seasonal residue and hydro readings on, each provisional, and lets the user turn each off", () => {
    for (const [id, key] of [
      ["wind", "block5.wind_option"],
      ["biomass", "block5.biomass_option"],
      ["residue-season", "block5.residue_seasonal"],
      ["hydro", "block5.hydro_option"],
    ] as const) {
      const sw = byId(id);
      expect(sw.read(ctx({})), id).toBe(true);
      expect(sw.read(ctx({}, { [key]: false })), id).toBe(false);
      // off is the user's own choice, kept; on is the default, so the override goes
      expect(sw.apply(false, ctx({})), id).toEqual({ assumptions: { [key]: false } });
      expect(sw.apply(true, ctx({ assumptions: { [key]: false } })), id).toEqual({ assumptions: {} });
      expect(sw.source?.full, id).toMatch(/On by default and provisional/);
      expect(sw.source?.full, id).not.toMatch(/Off, the default/);
    }
  });

  it("sizes the plot for block 6's PV with the plot-PV loop's switch, on by default from the freeze", () => {
    const fit = byId("plot-fit");
    expect(fit.group).toBe("supply");
    expect(fit.keys).toEqual(["block5.plot_fit_loop"]);
    expect(fit.read(ctx({}))).toBe(true);
    expect(fit.read(ctx({}, { "block5.plot_fit_loop": false }))).toBe(false);
    expect(fit.apply(false, ctx({}))).toEqual({ assumptions: { "block5.plot_fit_loop": false } });
    expect(fit.apply(true, ctx({ assumptions: { "block5.plot_fit_loop": false } }))).toEqual({ assumptions: {} });
    expect(fit.source?.full).toMatch(/never cut to fit the land/);
    // it re-runs block 5 and everything after it
    expect(rerunsOf(g, fit.keys)[0]).toBe("block5");
  });

  it("puts the solar yield's P50 to P99 beside the typical year unless its switch is off, on by default", () => {
    const pv = byId("solar-uncertainty");
    expect(pv.group).toBe("data");
    expect(pv.keys).toEqual(["block5.solar_uncertainty"]);
    expect(pv.read(ctx({}))).toBe(true);
    expect(pv.read(ctx({}, { "block5.solar_uncertainty": true }))).toBe(true);
    expect(pv.read(ctx({}, { "block5.solar_uncertainty": false }))).toBe(false);
    expect(pv.apply(false, ctx({}))).toEqual({ assumptions: { "block5.solar_uncertainty": false } });
    expect(pv.apply(true, ctx({ assumptions: { "block5.solar_uncertainty": false } }))).toEqual({ assumptions: {} });
    expect(pv.source?.text).toBe("PVGIS, 19 years");
    expect(pv.source?.full).toMatch(/10th percentile.*SD_y.*5% satellite, 2% model and 2% loss.*Reports only/);
    // block 5 reports it: a change re-runs block 5 and the steps keyed below it, as the solar
    // source's does, though no number moves (the methods record, pvgis-record.md)
    expect(rerunsOf(g, pv.keys)[0]).toBe("block5");
    expect(rerunsOf(g, pv.keys)).toEqual(rerunsOf(g, ["block5.solar_fallback_nasa"]));
  });

  it("serves block 3's safety margin only when its switch is on, off by default", () => {
    const m = byId("safety-margin");
    expect(m.group).toBe("supply");
    expect(m.keys).toEqual(["block6.serve_safety_margin"]);
    expect(m.read(ctx({}))).toBe(false);
    expect(m.read(ctx({}, { "block6.serve_safety_margin": true }))).toBe(true);
    expect(m.apply(true, ctx({}))).toEqual({ assumptions: { "block6.serve_safety_margin": true } });
    expect(m.apply(false, ctx({ assumptions: { "block6.serve_safety_margin": true } }))).toEqual({ assumptions: {} });
    expect(m.source?.text).toBe("no public source yet");
    expect(m.source?.full).toMatch(/safety margin.*tagged default until a public source is pinned.*Off, the default/);
    // it re-runs the supply and everything after it, never the demand or the network's route
    const steps = rerunsOf(g, m.keys);
    expect(steps).toEqual(expect.arrayContaining(["block6_preview", "block6", "block8", "block9", "block6_mgpy"]));
    expect(steps).not.toContain("block3");
    expect(steps).not.toContain("block5");
  });

  it("lifts the power floor by block 3's coincidence factor only when its own switch is on, off by default", () => {
    const u = byId("floor-coincidence");
    expect(u.group).toBe("supply");
    expect(u.label).toBe("Coincidence uplift on the power floor");
    expect(u.keys).toEqual(["block6.power_floor_coincidence"]);
    expect(u.read(ctx({}))).toBe(false);
    expect(u.read(ctx({}, { "block6.power_floor_coincidence": true }))).toBe(true);
    expect(u.apply(true, ctx({}))).toEqual({ assumptions: { "block6.power_floor_coincidence": true } });
    // back off, the default, leaves no edit behind
    expect(u.apply(false, ctx({ assumptions: { "block6.power_floor_coincidence": true } }))).toEqual({ assumptions: {} });
    expect(u.source?.text).toBe("no source yet");
    expect(u.source?.full).toMatch(/coincidence factor.*1\.6 at 20 or fewer, 1\.0 from 200.*Off, the default until the factor has a source/);
    const steps = rerunsOf(g, u.keys);
    expect(steps).toEqual(expect.arrayContaining(["block6_preview", "block6", "block8", "block9", "block6_mgpy"]));
    expect(steps).not.toContain("block3");
  });

  it("carries the power floor to the supply, on by default", () => {
    const f = byId("power-floor");
    expect(f.group).toBe("supply");
    expect(f.keys).toEqual(["block6.power_floor"]);
    // on unless the run turns it off
    expect(f.read(ctx({}))).toBe(true);
    expect(f.read(ctx({}, { "block6.power_floor": true }))).toBe(true);
    expect(f.read(ctx({}, { "block6.power_floor": false }))).toBe(false);
    expect(f.apply(false, ctx({}))).toEqual({ assumptions: { "block6.power_floor": false } });
    // back on, the default, leaves no edit behind and keeps the others
    const off = ctx({ assumptions: { "block6.power_floor": false, "block6.serve_safety_margin": true } });
    expect(f.apply(true, off)).toEqual({ assumptions: { "block6.serve_safety_margin": true } });
    expect(f.source?.text).toBe("a design choice");
    expect(f.source?.full).toMatch(/^On, the default.*Off/);
    // it re-runs the supply and everything after it, never the demand or the network's route
    const steps = rerunsOf(g, f.keys);
    expect(steps).toEqual(expect.arrayContaining(["block6_preview", "block6", "block8", "block9", "block6_mgpy"]));
    expect(steps).not.toContain("block3");
    expect(steps).not.toContain("block7_route");
    expect(pagesOf(g, steps)).toEqual(expect.arrayContaining(["Supply", "Costs", "Business model"]));
  });

  it("buys a mapped LV line as new unless the reuse switch is on, off by default", () => {
    const reuse = byId("reuse-lv");
    expect(reuse.group).toBe("network");
    expect(reuse.label).toBe("Reuse mapped LV lines at no cost");
    expect(reuse.keys).toEqual(["block7.reuse_existing_lv"]);
    expect(reuse.read(ctx({}))).toBe(false);
    expect(reuse.read(ctx({}, { "block7.reuse_existing_lv": false }))).toBe(false);
    expect(reuse.read(ctx({}, { "block7.reuse_existing_lv": true }))).toBe(true);
    expect(reuse.apply(true, ctx({}))).toEqual({ assumptions: { "block7.reuse_existing_lv": true } });
    const on = ctx({ assumptions: { "block7.reuse_existing_lv": true, "block7.mv_option": "lv_only" } });
    expect(reuse.apply(false, on)).toEqual({ assumptions: { "block7.mv_option": "lv_only" } });
    // it re-runs the network from its routing on, as the MV switch does
    expect(rerunsOf(g, reuse.keys)).toEqual(rerunsOf(g, ["block7.mv_option"]));
    expect(pagesOf(g, rerunsOf(g, reuse.keys))).toEqual(expect.arrayContaining(["Network", "Costs", "Business model"]));
  });

  it("sets what it switches and leaves no edit behind when back at the default", () => {
    const c = ctx({ assumptions: { "block6.max_unserved_share": 0.02 } });
    expect(byId("mv").apply(false, c)).toEqual({
      assumptions: { "block6.max_unserved_share": 0.02, "block7.mv_option": "lv_only" },
    });
    const off = ctx({ assumptions: { "block7.mv_option": "lv_only" } }, { "block7.mv_option": "lv_only" });
    expect(byId("mv").apply(true, off)).toEqual({ assumptions: {} });
    expect(byId("growth").apply("all", c)).toEqual({ bundles: ["low", "central", "high"] });
    expect(byId("mgpy").apply(false, c)).toEqual({ supply_engine: "preview_only" });
    expect(byId("mgpy").apply(true, ctx({ supply_engine: "mgpy" }))).toEqual({ supply_engine: "mgpy" });
    expect(byId("cap").apply(true, ctx({ assumptions: { "block7.connection_cost_cap_on": false } }))).toEqual({
      assumptions: {},
    });
  });
});


describe("discount-rate scenarios", () => {
  it("is on by default and reruns only the block 9 finance leaf", () => {
    const sw = wired().find((s) => s.id === "rate-scenarios")!;
    expect(sw.group).toBe("money");
    expect(sw.read(ctx({}))).toBe(true);
    expect(sw.apply(false, ctx({}))).toEqual({ assumptions: { "ws10.rate_scenarios_enabled": false } });
    expect(sw.apply(true, ctx({ assumptions: { "ws10.rate_scenarios_enabled": false } }))).toEqual({ assumptions: {} });
    expect(sw.source?.full).toContain("ws10.country_rate_real");
    expect(rerunsOf(g, sw.keys)).toEqual(["block9_rates"]);
    expect(sw.source?.full).toContain("12.06%");
  });
});

describe("who connects by wealth", () => {
  const sw = wired().find((s) => s.id === "wealth-link")!;

  it("sets block 3's wealth link to the labelled 0.30, and back to the original draw", () => {
    expect(sw.keys).toEqual(["block3.wealth_link_rho"]);
    expect(sw.read(ctx({}))).toBe(false);
    expect(sw.read(ctx({}, { "block3.wealth_link_rho": 0 }))).toBe(false);
    expect(sw.read(ctx({}, { "block3.wealth_link_rho": 0.3 }))).toBe(true);
    expect(sw.apply(true, ctx({}))).toEqual({ assumptions: { "block3.wealth_link_rho": 0.3 } });
    expect(sw.apply(false, ctx({ assumptions: { "block3.wealth_link_rho": 0.3 } }))).toEqual({ assumptions: {} });
  });

  it("re-runs block 3 onward, by the server's rule", () => {
    expect(rerunsOf(g, sw.keys)).toEqual(serverReruns["block3.wealth_link_rho"]);
    expect(rerunsOf(g, sw.keys)[0]).toBe("block3");
  });
});

describe("income feedback", () => {
  it("ships off, restores the absent default and declares its two optional steps", () => {
    const sw = wired().find(s => s.id === "income-feedback")!;
    expect(sw.group).toBe("demand");
    expect(sw.read(ctx({}))).toBe(false);
    expect(sw.apply(true, ctx({}))).toEqual({ assumptions: { "ws03.productive_income_feedback": true } });
    expect(sw.apply(false, ctx({ assumptions: { "ws03.productive_income_feedback": true } }))).toEqual({ assumptions: {} });
    const on = fixture.income_graph as unknown as GraphExport;
    expect(rerunsOf(on, sw.keys)).toEqual(fixture.income_reruns);
    expect(fixture.graph.nodes.some(n => n.id === "block3_income")).toBe(false);
    expect(on.nodes.some(n => n.id === "block3_income")).toBe(true);
    expect(sw.source?.full).toContain("Placeholder (D)");
  });
});
