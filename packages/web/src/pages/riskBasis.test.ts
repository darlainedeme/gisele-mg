import { describe, expect, it } from "vitest";
import { SCREENING_NOTE, evidenceWords, parameterBasis, rowBasis } from "./riskBasis";
import type { RiskRow } from "../types";

// The review of the thresholds, as built on Risks
const row = (id: string, evidence = ""): RiskRow =>
  ({ id, evidence, category: "spatial", item: id, level: "low", sources: [], affects: [], standards: [], field_check: "the register's own check", tag: "desk-based", value_tag: null, measure: {}, threshold: null, send_to_field: true }) as RiskRow;
const params = {
  flood_depth_high_m: { value: 0.5 }, flood_share_medium: { value: 0.1 },
  cyclone_storm_kt: { value: 34 }, cyclone_hurricane_kt: { value: 64 }, cyclone_high_storms: { value: 3 },
  cyclone_medium_storms: { value: 1 }, cyclone_medium_ts: { value: 5 }, cyclone_radius_km: { value: 100 }, cyclone_since: { value: 1980 },
  conflict_high_events_25km: { value: 5 }, conflict_medium_events_50km: { value: 1 }, conflict_window_months: { value: 24 },
  diesel_share_medium: { value: 0.2 }, diesel_share_high: { value: 0.5 }, tree_share_medium: { value: 0.1 },
} as never;

describe("what each risk threshold rests on", () => {
  it("cites the sourced thresholds with their page, and calls the rest screening choices", () => {
    expect(rowBasis(row("flood"), params)!.basis).toBe(
      "The 0.5 m depth is a damaging flood depth (ThinkHazard! v2.0, p. 30), read in the European Commission's 100-year flood map. The high and medium grades and the 10% share of the network are a screening choice in this tool, not a published standard.",
    );
    expect(rowBasis(row("cyclone"), params)!.basis).toContain("The 34 kt and 64 kt storm classes are RSMC La Réunion's (WMO), on 10-minute winds.");
    expect(rowBasis(row("cyclone"), params)!.basis).toContain("within 100 km since 1980 are a screening choice in this tool");
    expect(rowBasis(row("security"), params)!.basis).toContain("the 24-month window are a screening choice");
    expect(rowBasis(row("fuel"), params)!.basis).toBe("The 20% and 50% diesel shares are a screening choice in this tool, not a published standard; they can be changed under Mitigations.");
    expect(rowBasis(row("payment"), params)).toBeNull();
  });
  it("cites Mozambique's plan for the 30 km screen only where the row is Mozambique's, and drops the old clause", () => {
    const moz = row("grid_arrival", "mapped grid 133.2 km away. Within 30 km Mozambique's interconnection rule applies (Regulamento de Interligação 2023), placeholder threshold.");
    expect(rowBasis(moz, params)!.basis).toContain("Resolution 52/2023, p. 3537, §15");
    expect(rowBasis(moz, params)!.check).toBe("Confirm the planned arrival and its timing with EDM and the concession authority.");
    expect(evidenceWords(moz)).toBe("mapped grid 133.2 km away.");
    expect(rowBasis(row("grid_arrival", "mapped grid 12 km away."), params)!.basis).toBe(
      "The 30 km screen is a screening choice in this tool, not a published standard. The distance is from the site's centre.",
    );
  });
  it("says where a parameter's value comes from in its hover", () => {
    expect(parameterBasis("cyclone_storm_kt")).toBe("Source: RSMC La Réunion's (WMO) tropical-storm class, 10-minute winds.");
    expect(parameterBasis("tree_share_medium")).toBe("This is a screening choice in this tool, not a published standard.");
    expect(SCREENING_NOTE).toMatch(/^The thresholds marked as screening choices are this tool's/);
  });
});
