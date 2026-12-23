// Block 13's portfolio table on the page: what a row says, as pure functions.
//
// A site clears only against a threshold. The threshold is an assumption, the country's RBF per
// connection by default, which Mozambique does not have on record: then the column says "no
// threshold on record" and never marks a site as clearing. The threshold and the two reference
// lines (Nigeria's DARES, tagged R) are subsidies per connection, so every comparison is on the
// same figure.
//
// Every site on one basis. The verdict's subsidy is at the verdict's tariff, a fixed point at a
// high tariff at some sites and the affordable tariff at others, so the sites could not be ranked
// on it. The table, the bars, the threshold and the lines read the subsidy per connection at each
// site's own affordable tariff; a site where price and uptake also meet carries that tariff beside
// it.

import { SHORTFALL_LABEL, rowFigure } from "./grant";
import type { BatchRow, PortfolioReportJob } from "./types";

export const NO_THRESHOLD = "no threshold on record";

export type Lens = "planner" | "investor";

export const SUBSIDY = "grant_at_affordable_usd";
export const SUBSIDY_LABEL = "Grant per connection at the site's affordable tariff, USD, present value over the project's life";
// the mark a row computed before the grant carries beside its figure, the shortfall
export const BEFORE_MARK = " *";
export const BEFORE_NOTE = `* computed before the grant headline: the figure is ${SHORTFALL_LABEL}, not a grant. A new run gives the grant per connection.`;
export const SHS_NOTE =
  "Solar home systems cost less per household than the mini-grid per connection: the kits' present cost per household against the mini-grid's net present cost per connection, block 9's comparison of the two. The service level differs: a kit lights a home and charges phones, the mini-grid serves the site's demand. The kit is a proxy: the one whose label in Wp of PV is nearest the household's service level in W of load, not one checked to serve it. A flag only: it does not change which of grid and mini-grid is cheaper.";
export const SHS_ELIGIBILITY_NOTE =
  "Present cost per household of a kit established for the exact reference service. Missing product facts or service tests mean no kit established. The flag stays null without an established kit.";

export function shsNote(row: BatchRow, lens: Lens): string {
  return row[`shs_eligibility@${lens}`] === undefined ? SHS_NOTE : SHS_ELIGIBILITY_NOTE;
}

export function num(row: BatchRow, key: string): number | null {
  const v = row[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function text(row: BatchRow, key: string): string | null {
  const v = row[key];
  return typeof v === "string" && v ? v : null;
}

/** Whether a site clears at a threshold: its grant per connection at or below it. */
export function clearsLabel(row: BatchRow, lens: Lens, threshold: number | null): string {
  if (row.status !== "done") return "";
  if (threshold === null) return NO_THRESHOLD;
  const sub = rowFigure(row, lens);
  if (sub === null) return "no figure";
  return sub <= threshold ? "clears" : "does not clear";
}

/** Where a subsidy per connection sits against the reference lines: for reading only. */
export function referenceBand(subsidy: number | null, refs: number[]): string {
  if (subsidy === null || refs.length === 0) return "";
  const [low, high] = [Math.min(...refs), Math.max(...refs)];
  if (subsidy <= low) return `at or below ${low}`;
  if (subsidy <= high) return `${low} to ${high}`;
  return `above ${high}`;
}

/** A row's state in words: done, or failed with where and why. */
export function statusText(row: BatchRow): string {
  if (row.status === "failed") {
    const at = text(row, "failed_at");
    const why = text(row, "reason");
    return `failed${at ? ` at ${at}` : ""}${why ? `: ${why}` : ""}`;
  }
  const cont = text(row, "continued");
  return cont ? `${row.status} (${cont})` : row.status;
}

const OUTCOME: Record<string, string> = {
  fixed_point: "the cost-covering tariff",
  never_meet: "no price covers the cost",
  infeasible: "infeasible",
  above_ceiling: "above the ceiling",
};

export function outcomeText(row: BatchRow, lens: Lens): string {
  const o = text(row, `outcome@${lens}`);
  return o ? (OUTCOME[o] ?? o.replace(/_/g, " ")) : "";
}

const WINNER: Record<string, string> = { minigrid: "mini-grid", grid: "grid", shs: "solar home systems" };

/** The tariff at which price and uptake meet, where the loop found one. */
export function fixedPointTariff(row: BatchRow, lens: Lens): number | null {
  return num(row, `fixed_point_tariff_usd_kwh@${lens}`);
}

/** The solar home systems flag: set where the kits cost less per household than the
 * mini-grid per connection (a lower service level), empty otherwise. */
export function shsFlag(row: BatchRow, lens: Lens): string {
  if (row[`shs_eligibility@${lens}`] === "not established") return "no kit established";
  if (row[`shs_eligibility@${lens}`] === "established") {
    const cost = num(row, `shs_per_household_usd@${lens}`);
    return cost === null ? "no kit established" : `USD ${cost.toLocaleString("en-US", { maximumFractionDigits: 0 })} per household`;
  }
  return row[`shs_below_minigrid@${lens}`] === true ? "cost less, lower service" : "";
}

/** What the Sizing column says: the engine behind a row's verdict and its cost-reflective tariff,
 * block 6's quick sizing (a batch run's default) or MicroGridsPy (a site the batch shortlists). */
export const ENGINE_NOTE =
  "The engine behind the verdict and the cost-covering tariff: block 6's quick sizing, a batch run's default, or MicroGridsPy for a site the batch shortlists. The figures at the affordable tariff are the quick sizing's, except where the batch re-ran a site's loop on MicroGridsPy, where they are MicroGridsPy's.";

export function engineText(row: BatchRow, lens: Lens): string {
  const e = text(row, `engine@${lens}`);
  if (!e) return "";
  return e === "MicroGridsPy" ? "MicroGridsPy" : "quick sizing";
}

export function winnerText(row: BatchRow, lens: Lens): string {
  const w = text(row, `winner@${lens}`);
  return w ? (WINNER[w] ?? w) : "";
}

/** Minutes, one decimal under ten. */
export function minutes(seconds: number | null): string {
  if (seconds === null) return "";
  const m = seconds / 60;
  return m < 10 ? m.toFixed(1) : Math.round(m).toString();
}

/** The user's threshold from the field: a non-negative number, or none. */
export function parseThreshold(s: string): number | null {
  const t = s.trim().replace(/[, ]/g, "");
  if (!t) return null;
  const v = Number(t);
  return Number.isFinite(v) && v >= 0 ? v : null;
}

/** The portfolio report's top N choices; the API caps N at 50. */
export const REPORT_TOPS = [5, 10, 20, 50] as const;

/** N to offer first: twenty, or every ranked site when there are fewer. */
export function defaultTop(ranked: number): number {
  return Math.max(1, Math.min(20, ranked));
}

/** What the report's job is doing, in a few words. */
export function reportStatusText(job: PortfolioReportJob | null): string {
  if (!job) return "";
  if (job.status === "queued") return "Starting the report…";
  if (job.status === "building")
    return job.of ? `Building the report: ${job.done} of ${job.of} sites' reports printed…` : "Building the report…";
  if (job.status === "failed") return `The report failed${job.error ? `: ${job.error}` : ""}. Ask again to retry.`;
  const size = job.bytes ? `, ${(job.bytes / 1e6).toFixed(1)} MB` : "";
  const missing = job.failed?.length ? `; ${job.failed.length} site report${job.failed.length > 1 ? "s" : ""} could not be built, listed in the README` : "";
  return `Ready: the comparison, the spreadsheet and ${job.built ?? job.sites ?? 0} sites' reports${size}${missing}.`;
}

/** The N choices for a batch with `ranked` ranked sites: the fixed steps below it, then all
 * of them while that is within the API's cap of 50. */
export function reportTops(ranked: number): number[] {
  const steps: number[] = REPORT_TOPS.filter((n) => n < ranked);
  if (ranked > 0 && ranked <= 50) steps.push(ranked);
  return steps.length ? steps : [1];
}
