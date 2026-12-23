// What each risk threshold rests on: a sourced threshold cites its source and page, every other one
// is a screening choice in this tool, and each row ends with its field check. The numbers come from
// the run's own parameters, so the page and the register agree. Display only: no grade or value
// moves.

import { fmt } from "../components/Num";
import type { RiskRegister, RiskRow } from "../types";

type Params = RiskRegister["parameters"];

/** The note above the register. */
export const SCREENING_NOTE =
  "The thresholds marked as screening choices are this tool's, set to rank what to check first; they are not published standards for mini-grid sites.";

export const SCREENING = "a screening choice in this tool, not a published standard";

const num = (p: Params, name: string): number | null => {
  const v = p[name]?.value;
  return typeof v === "number" && Number.isFinite(v) ? v : null;
};
// the review's default where a run's register lacks the parameter
const pct = (v: number | null, fallback: number) => `${fmt((v ?? fallback) * 100, 0)}%`;
const n0 = (v: number | null, fallback: string) => (v === null ? fallback : fmt(v, 0));

export interface RowBasis {
  /** What the threshold rests on, in a sentence or two. */
  basis: string;
  check: string | null;
}

/** The threshold's basis and field check for a row the review covers; null for any other row. */
export function rowBasis(r: RiskRow, p: Params): RowBasis | null {
  switch (r.id) {
    case "flood":
      return {
        basis: `The ${fmt(num(p, "flood_depth_high_m") ?? 0.5, 1)} m depth is a damaging flood depth (ThinkHazard! v2.0, p. 30), read in the European Commission's 100-year flood map. The high and medium grades and the ${pct(num(p, "flood_share_medium"), 0.1)} share of the network are ${SCREENING}.`,
        check: "Check the plot's elevation, flood marks and drainage, and the crossings that reach the site: an average share can miss one short link that cuts the site off.",
      };
    case "access":
      return {
        basis: `The ${pct(num(p, "flood_share_medium"), 0.1)} share of the site's roads in the 100-year flood map is ${SCREENING}.`,
        check: "Check the crossings that reach the site: an average share can miss one short link that cuts the site off.",
      };
    case "security":
      return {
        basis: `The counts (${n0(num(p, "conflict_high_events_25km"), "5")} events within 25 km is high, ${n0(num(p, "conflict_medium_events_50km"), "1")} within 50 km is medium) and the ${n0(num(p, "conflict_window_months"), "24")}-month window are ${SCREENING}. No events recorded is not the same as no data.`,
        check: "Check local access and security.",
      };
    case "cyclone":
      return {
        basis: `The ${n0(num(p, "cyclone_storm_kt"), "34")} kt and ${n0(num(p, "cyclone_hurricane_kt"), "64")} kt storm classes are RSMC La Réunion's (WMO), on 10-minute winds. The counts (${n0(num(p, "cyclone_high_storms"), "3")} upper-class storms is high, ${n0(num(p, "cyclone_medium_storms"), "1")} upper-class or ${n0(num(p, "cyclone_medium_ts"), "5")} lesser storms is medium) within ${n0(num(p, "cyclone_radius_km"), "100")} km since ${num(p, "cyclone_since") ?? 1980} are ${SCREENING}. The best-track wind describes the storm, not the site.`,
        check: "Engineering needs the local design wind, surge and terrain.",
      };
    case "fuel":
      return {
        basis: `The ${pct(num(p, "diesel_share_medium"), 0.2)} and ${pct(num(p, "diesel_share_high"), 0.5)} diesel shares are ${SCREENING}; they can be changed under Mitigations.`,
        check: null,
      };
    case "grid_arrival":
      return /Mozambique/.test(r.evidence)
        ? {
            basis: "Mozambique's off-grid electrification plan (Resolution 52/2023, p. 3537, §15) screens communities within 30 km of existing MV lines or substations as potentially served by the grid. The distance is from the site's centre.",
            check: "Confirm the planned arrival and its timing with EDM and the concession authority.",
          }
        : { basis: `The 30 km screen is ${SCREENING}. The distance is from the site's centre.`, check: null };
    case "tree_cover":
      return {
        basis: `The ${pct(num(p, "tree_share_medium"), 0.1)} share of the network is ${SCREENING}.`,
        check: "Walk the route for clearances, growth, pruning access and land permissions.",
      };
    default:
      return null;
  }
}

/** The register's evidence without the old source clause the plan's citation replaces. */
export function evidenceWords(r: RiskRow): string {
  if (r.id !== "grid_arrival") return r.evidence;
  return r.evidence.replace(/\s*Within 30 km Mozambique's interconnection rule applies \([^)]*\),?\s*placeholder threshold\.?/i, "").trim();
}

/** A parameter's hover under Mitigations: its source where the review names one, else a screening
 * choice. */
const PARAM_SOURCE: Record<string, string> = {
  flood_depth_high_m: "ThinkHazard! v2.0, p. 30: a damaging flood depth",
  cyclone_storm_kt: "RSMC La Réunion's (WMO) tropical-storm class, 10-minute winds",
  cyclone_hurricane_kt: "RSMC La Réunion's (WMO) upper storm class, 10-minute winds",
};

export function parameterBasis(name: string): string {
  return PARAM_SOURCE[name] ? `Source: ${PARAM_SOURCE[name]}.` : `This is ${SCREENING}.`;
}
