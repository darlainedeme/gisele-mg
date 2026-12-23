import type { Lens, RunParams, Value } from "./types";
import { REPORT_PAGES } from "./content/reportPages";
import { at, num, type Rec } from "./pages/common";
import { perConnection } from "./grant";

export const REPORT_CASES = ["low", "central", "high"] as const;
export type ReportCase = typeof REPORT_CASES[number];
export const CASE_LABEL = { low: "Low", central: "Central", high: "High" };

/** The design uses central when requested, otherwise the first requested case (graph's bundle axis). */
export function reportCase(params?: Pick<RunParams, "bundles"> | null): ReportCase | null {
  const names = params?.bundles ?? [];
  const selected = names.includes("central") ? "central" : names[0];
  return REPORT_CASES.find(name => name === selected) ?? null;
}

export function reportDemand(block: unknown, name: ReportCase) {
  const bundle = at(block, "bundles", name) as Rec | undefined;
  const value = (key: string): Value<number> | null => {
    const v = bundle?.[key];
    const n = num(v);
    return v && typeof v === "object" && n !== null && Number.isFinite(n) ? v as Value<number> : null;
  };
  return {
    connections: value("connected_households"),
    share: value("connection_share"),
    consumption: value("kwh_per_connection_month"),
  };
}

/** The headline per connection at the affordable tariff: the grant heads, with the present value of
 * the tariff shortfall beside it; a run computed before the grant headline carries the shortfall
 * alone, which the page shows under its own label. */
export function reportHeadline(affordability: unknown) {
  const pc = perConnection(at(affordability, "at_affordable"));
  // A tariff alone is not a completed affordability assessment.
  if (pc.grant === null && pc.shortfall === null) return { ...pc, tariff: null, connections: null };
  return {
    ...pc,
    tariff: num(affordability, "at_affordable", "tariff_usd_kwh"),
    connections: num(affordability, "at_affordable", "connections_year5"),
  };
}

/** The report's contents for an edition, as the server orders its pages: each main page, then one
 * line for each annex family. Written from the server's own list (scripts/report_pages_web.py), so
 * the two cannot drift. */
export function reportContents(lens: Lens): readonly (readonly [string, string])[] {
  return REPORT_PAGES[lens === "investor" ? "investor" : "planner"];
}
