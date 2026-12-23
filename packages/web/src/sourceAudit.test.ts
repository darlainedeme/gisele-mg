// The source audit: its key lists, and what a key's hover says in a study of each
// country.

import { describe, expect, it } from "vitest";
import { SOURCE_AUDIT, auditOf, auditSource, modelChoiceText, rowAudit, rowSource } from "./sourceAudit";

describe("the source audit", () => {
  it("holds 198 keys not yet sourced, 46 sourced or by proxy, and 301 model choices", () => {
    const found = SOURCE_AUDIT.filter((r) => r.audit === "sourced" || r.audit === "proxy");
    const unsourced = SOURCE_AUDIT.filter((r) => r.audit !== "model_choice" && !found.includes(r));
    // sourced from Mozambique, or a proxy from outside it; the three wind tie keys keep their row
    // for a study outside Mozambique
    expect([found.filter((r) => r.audit === "sourced").length, found.filter((r) => r.audit === "proxy").length]).toEqual([8, 38]);
    expect(unsourced).toHaveLength(198);
    expect(SOURCE_AUDIT.filter((r) => r.audit === "model_choice")).toHaveLength(301);
    // 193 unverified, 4 whose source does not match, and the runtime setting the register misses
    const by = (k: string) => unsourced.filter((r) => r.audit === k).length;
    expect([by("unverified"), by("mismatch"), by("unverified (runtime setting)")]).toEqual([193, 4, 1]);
    // The table by page, less the keys sourced since
    const pages: Record<string, number> = {};
    for (const r of unsourced) pages[r.page] = (pages[r.page] ?? 0) + 1;
    expect(pages).toEqual({ context: 14, community: 1, demand: 15, productive: 7, resource: 8, supply: 46, network: 16, costs: 67, business: 24 });
    expect(unsourced.find((r) => r.audit === "unverified (runtime setting)")?.key).toBe("supply.existing_genset_remaining_years");
    // one row a key and country, each with a source where it is sourced or a proxy
    expect(new Set(SOURCE_AUDIT.map((r) => `${r.key}@${r.country}`)).size).toBe(SOURCE_AUDIT.length);
    expect(found.every((r) => r.source.length > 0)).toBe(true);
    expect(SOURCE_AUDIT.filter((r) => !found.includes(r)).every((r) => r.source === "")).toBe(true);
  });

  it("names the finance share's proxies with their locators, and where 1.3x comes from", () => {
    // each locator checked in the source itself; a rating whose source does not hold the figure
    // stays not yet sourced (the cost of debt's 8% is ESMAP's nominal rate, not a real one)
    expect(auditOf("finance.debt_share", "MOZ")).toBe("proxy");
    expect(auditSource("finance.debt_share", "MOZ")).toEqual({
      column: "ESMAP's Mini Grids for Half a Billion People (proxy)",
      hover: "Proxy: the value as ESMAP's Mini Grids for Half a Billion People (2022), p. 76, note 9 (60 percent debt in a worked cost of capital, not an observed capital structure) states it, a source from outside Mozambique.",
    });
    expect(auditSource("finance.social_rate_real", "MOZ")?.hover).toContain("p. 67, footnote 50");
    expect(auditSource("block9.affordability_package_kwh_year", "KEN")?.hover).toContain("Table 6.7, p. 75");
    expect(auditSource("block9.dscr_covenant", "MOZ")?.hover).toContain("1.3x, the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public mini-grid loan discloses its covenant)");
    // CBN's moratorium holds the 2-year grace; its 7-year tenor does not hold 10, which
    // CrossBoundary 2020's sample portfolio does (p. 40); a moratorium is not capitalised interest,
    // so that stays not yet sourced
    expect(auditSource("block9.debt_grace_years", "MOZ")?.hover).toContain("section 6.1.1, p. 7 (a moratorium of up to 2 years");
    expect(auditOf("block9.debt_tenor_years", "MOZ")).toBe("proxy");
    expect(auditSource("block9.debt_tenor_years", "MOZ")?.hover).toContain("p. 40, Exhibit 21 (a sample portfolio's senior debt repaid over the first 10 years");
    for (const k of ["finance.cost_of_debt_real", "finance.cost_of_equity_real", "block9.utility_rate_real", "block9.dsra_months", "block9.capitalised_interest_years"]) expect(auditOf(k, "MOZ")).toBe("unsourced");
    for (const k of ["block9.arrival_year", "block9.grid_detour_factor", "block9.devaluation_high"]) expect(auditOf(k, "MOZ")).toBe("model_choice");
  });

  it("names a key's source: a Mozambique one only in a Mozambique study, a proxy everywhere", () => {
    expect(auditOf("block6.wind_tie_mv_kv", "MOZ")).toBe("sourced");
    expect(auditSource("block6.wind_tie_mv_kv", "MOZ")?.hover).toBe("Sourced, from Mozambique: EDM, notice for 11, 22 and 33 kV three-phase transformers, 17 Mar 2026.");
    // outside Mozambique the wind tie's 11 kV is not yet sourced
    expect(auditOf("block6.wind_tie_mv_kv", "KEN")).toBe("unsourced");
    expect(auditSource("block6.wind_tie_mv_kv", "KEN")).toBeNull();
    expect(auditOf("country.diesel_usd_l", "MOZ")).toBe("sourced");
    expect(auditSource("country.diesel_usd_l", "MOZ")).toEqual({
      column: "ARENE's regulated pump price",
      hover: "Sourced, from Mozambique: ARENE's regulated pump price (6 May 2026) at Banco de Moçambique's rate of 18 Nov 2026; a pump price, not fuel delivered to a remote site.",
    });
    expect(auditSource("block6.wind_tie_lv_v", "MOZ")?.column).toBe("ARENE");
    expect(auditOf("block5.hydro_efficiency", "KEN")).toBe("proxy");
    expect(auditSource("block5.hydro_efficiency", "MOZ")).toEqual({
      column: "Microhydropower Handbook (proxy)",
      hover: "Proxy: the value as Microhydropower Handbook, vol. 1 (US DOE, 1983) states it, a source from outside Mozambique.",
    });
    // a key still not yet sourced, and a model choice, have no source
    expect(auditSource("block3.adoption_ramp", "MOZ")).toBeNull();
    expect(auditSource("block1.drop_distance_m", "MOZ")).toBeNull();
  });

  it("names the demand and network keys as checked at their pages, and the model choices as such", () => {
    expect(auditOf("block3.residential_kwh_month", "MOZ")).toBe("proxy");
    expect(auditOf("block3.residential_kwh_month", "KEN")).toBe("proxy");
    expect(auditSource("block3.residential_kwh_month", "MOZ")).toEqual({
      column: "AMDA and Odyssey Energy Solutions (proxy)",
      hover:
        "Proxy: the value as AMDA and Odyssey Energy Solutions (2024), Benchmarking Africa's Minigrids Report 2024, Table 7, p. 51: residential users' average 6 kWh a month in Eastern and Southern Africa and 8.1 kWh in Western and Central Africa states it, a source from outside Mozambique.",
    });
    expect(auditOf("block4.amda_commercial_kwh_month", "MOZ")).toBe("proxy");
    expect(auditSource("block8.typical_connections", "MOZ")?.hover).toMatch(/p\. 22 and Figure 2: 209 connections a site/);
    for (const key of ["block3.instalment_wtp_multiplier", "block3.landlord_factor", "block3.conn_top", "block3.plateau", "block7.v_min_pu"]) {
      expect(auditOf(key, "MOZ")).toBe("model_choice");
    }
    // the network keys: a proxy everywhere, a Mozambique rule only in a Mozambique study
    expect(auditSource("block7.motor_start_multiplier", "KEN")?.column).toBe("ABB (proxy)");
    expect(auditOf("block7.drop_target_m", "MOZ")).toBe("proxy");
    // ARENE's 10% holds up to 150 kW only, 5% above: the Source column says so, and the hover gives
    // both bands
    expect(auditSource("block7.lv_voltage_tolerance", "MOZ")?.column).toBe("ARENE up to 150 kW");
    expect(auditSource("block7.lv_voltage_tolerance", "MOZ")?.hover).toMatch(/^Sourced, from Mozambique: ARENE up to 150 kW, 5% above: RN 3.*mini-grids up to 150 kW, 5% from 151 kW to 10 MW\.$/);
    expect(auditOf("block7.mv_kv", "MOZ")).toBe("sourced");
    expect(auditOf("block7.mv_kv", "KEN")).toBeNull();
    for (const key of ["block6.battery_eta_charge", "block6.battery_eta_discharge"]) expect(auditOf(key, "MOZ")).toBe("unsourced");
  });

  it("says not yet sourced or model choice by key, a Mozambique key only in a Mozambique study", () => {
    expect(auditOf("block3.adoption_ramp", "MOZ")).toBe("unsourced");
    expect(auditOf("block3.adoption_ramp", "KEN")).toBe("unsourced");
    expect(auditOf("block1.drop_distance_m", "MOZ")).toBe("model_choice");
    expect(auditOf("country.fx_per_usd", "MOZ")).toBe("unsourced");
    expect(auditOf("country.fx_per_usd", "KEN")).toBeNull();
    // a key the audit does not name keeps today's behaviour
    expect(auditOf("block9.a_key_added_later", "MOZ")).toBeNull();
  });

  it("gives a model choice's note as the tool's reasoning, never after Source", () => {
    expect(modelChoiceText("the reach of a line to a building")).toBe("Model choice: the reach of a line to a building");
    expect(modelChoiceText("")).toMatch(/^Model choice: /);
  });
});

// The server's own audit, in the Assumptions answer, comes first; an answer from before it carries
// none, and the page's copy speaks for it
describe("the server's audit of an assumed row", () => {
  it("reads the row's own status for every key, the copy only where the row carries none", () => {
    // a key the copy calls a model choice, which the server now calls not yet sourced
    expect(rowAudit({ key: "block1.drop_distance_m", source_status: "not yet sourced" }, "MOZ")).toBe("unsourced");
    expect(rowAudit({ key: "any.key", source_status: "model choice" }, "MOZ")).toBe("model_choice");
    expect(rowAudit({ key: "any.key", source_status: "sourced" }, "MOZ")).toBe("sourced");
    expect(rowAudit({ key: "any.key", source_status: "proxy" }, "MOZ")).toBe("proxy");
    // a key the copy has no row for, which the server covers
    expect(rowAudit({ key: "no.such.key" }, "MOZ")).toBeNull();
    expect(rowAudit({ key: "no.such.key", source_status: "not yet sourced" }, "MOZ")).toBe("unsourced");
    expect(rowAudit({ key: "block1.drop_distance_m" }, "MOZ")).toBe(auditOf("block1.drop_distance_m", "MOZ"));
  });

  it("names a sourced or proxy row's citation, short in the column, in full on hover, with its link", () => {
    expect(
      rowSource(
        { key: "k", source_status: "sourced", source_evidence: { name: "ARENE's regulated pump price (6 May 2026)", year: 2026, url: null }, reference: { label: "x", url: "https://example.org/review" } },
        "MOZ",
      ),
    ).toEqual({ column: "ARENE's regulated pump price", hover: "Sourced: ARENE's regulated pump price (6 May 2026).", url: "https://example.org/review" });
    expect(
      rowSource({ key: "k", source_status: "proxy", source_evidence: { name: "Uganda's National Electrification Strategy (2021)" } }, "MOZ"),
    ).toEqual({
      column: "Uganda's National Electrification Strategy (proxy)",
      hover: "Proxy: the value as Uganda's National Electrification Strategy (2021) states it, a source from outside the study's country.",
      url: null,
    });
    // a dataset's code in its reader name
    expect(rowSource({ key: "k", source_status: "sourced", source_evidence: { name: "code-x" } }, "MOZ", (n) => (n === "code-x" ? "Reader name" : n))?.column).toBe("Reader name");
    expect(rowSource({ key: "k", source_status: "not yet sourced" }, "MOZ")).toBeNull();
    expect(rowSource({ key: "country.diesel_usd_l" }, "MOZ")?.column).toBe(auditSource("country.diesel_usd_l", "MOZ")?.column);
  });
});
