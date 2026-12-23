// The lines the Study options board's view rows draw, from what every run's block 9 already holds,
// in the report's own words (gisele.api.report, band_row and regulator_line), so the page and the
// report say the same thing.

import { fmt } from "./components/Num";

type Rec = Record<string, unknown>;

function at(o: unknown, ...path: string[]): unknown {
  let cur = o;
  for (const k of path) {
    if (cur === null || typeof cur !== "object") return undefined;
    cur = (cur as Rec)[k];
  }
  return cur;
}

function n(o: unknown, ...path: string[]): number | null {
  const v = at(o, ...path);
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

const usd = (x: number) => `USD ${fmt(x, 0)}`;

/** The verdict as a range: P10 to P90 of the capital gap per connection, block 9's Monte Carlo, the
 * P50 beside them; "no band in this run" where block 9 kept none. Beside it, how many draws no
 * grant closes, which the band leaves out. */
export function bandLine(b9: unknown): string {
  const draws = n(b9, "parameters", "draws", "value");
  const head = `P10 to P90 (${draws !== null ? `${fmt(draws, 0)} Monte Carlo draws` : "Monte Carlo"})`;
  const band = at(b9, "distributions", "capital_gap_per_connection_usd");
  const [p10, p50, p90] = ["p10", "p50", "p90"].map((k) => n(band, k));
  const k = n(b9, "gap", "band_not_reachable", "draws");
  const of = n(b9, "gap", "band_not_reachable", "of");
  const beside = k && of ? `in ${fmt(k, 0)} of ${fmt(of, 0)} draws no grant closes the account` : "";
  if (p10 === null || p50 === null || p90 === null) return `${head}: no band in this run${beside ? `: ${beside}` : ""}`;
  const line = `${head}: ${usd(p10)} to ${usd(p90)}, P50 ${usd(p50)}`;
  const held = n(b9, "gap", "band_not_reachable", "band_holds");
  return beside && held !== null ? `${line}; ${beside}, and the band holds the other ${fmt(held, 0)}` : line;
}

export function regulatorWords(iso3: string | null | undefined): string {
  const whose = iso3 === "MOZ" ? "an ARENE approval" : "a regulator's approval";
  return `a regulated tariff on the grants-excluded asset base, a generic comparator, not ${whose}`;
}

/** Block 9's regulated tariff with its rule and the capital gap at it, or
 * null on a run without one. */
export function regulatorLine(b9: unknown, iso3: string | null | undefined): string | null {
  const t = n(b9, "tariffs", "regulator", "tariff_usd_kwh");
  if (t === null) return null;
  const rule = at(b9, "tariffs", "regulator", "rule");
  // two decimals and the unit after, as the report's tariff() writes it
  let text = `Regulated tariff line: ${t.toFixed(2)} USD/kWh, ${regulatorWords(iso3)}`;
  text += typeof rule === "string" && rule ? ` (${rule}).` : ".";
  const gap = n(b9, "gap", "at_regulated", "capital", "per_connection_usd");
  if (gap !== null) text += ` At it the capital gap is ${usd(gap)} per connection.`;
  return text;
}

/** The country's currency and block 9's year-0 exchange rate, the local view's rate, or null on a
 * run without both. */
export interface LocalRate {
  code: string;
  fx0: number;
}

export function localRate(b9: unknown): LocalRate | null {
  const fx0 = n(b9, "currency", "fx0");
  const code = at(b9, "currency", "currency");
  if (fx0 === null || fx0 <= 0 || typeof code !== "string" || !code) return null;
  return { code, fx0 };
}

/** A USD tile in the local view: the amount at the year-0 rate in the country's currency,
 * its unit with the code in place of USD, and the USD figure for the line beside it. With no
 * rate (the view off, or a run without one) the tile is as it was. */
export function localTile(
  usdAmount: number | null,
  unit: string,
  digits: number,
  rate: LocalRate | null,
): { value: number | null; unit: string; digits: number; usdLine: string | null } {
  if (rate === null || usdAmount === null || !unit.startsWith("USD")) {
    return { value: usdAmount, unit, digits, usdLine: null };
  }
  const perKwh = unit.endsWith("/kWh");
  return {
    value: usdAmount * rate.fx0,
    unit: rate.code + unit.slice(3),
    digits: perKwh ? 2 : 0,
    usdLine: `USD ${fmt(usdAmount, digits)} at ${fmt(rate.fx0, 2)} ${rate.code} per USD, year 0`,
  };
}

export const AFDB_MINIMUM_WORDS = "the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public mini-grid loan discloses its covenant)";

/** The minimum debt cover a run checks the loan against (block 9's `dscr_covenant`), with what it
 * is: at 1.3x, the words; at any other value, the run's own check, with no source claimed. */
export function minimumCoverWords(value: number): string {
  const x = `${fmt(value, 2)}x`;
  return Math.abs(value - 1.3) < 1e-9 ? `${x}, ${AFDB_MINIMUM_WORDS}` : `${x}, the minimum cover this run checks the loan against`;
}

/** The debt cover line under the lowest DSCR: the years below the minimum cover, or none. That
 * minimum (block 9's `dscr_covenant`) is checked year by year, not a sizing ratio: Bankability
 * sizes its debt by sculpting to a lender's ratio, a different test. */
export function breachLine(b9: unknown): string | null {
  const years = at(b9, "metrics", "headline", "covenant_breach_years");
  const covenant = n(b9, "parameters", "dscr_covenant", "value");
  if (!Array.isArray(years) || covenant === null) return null;
  const c = minimumCoverWords(covenant);
  if (years.length === 0) return `no year below ${c}`;
  const ys = years.map((y) => String(y));
  const list = ys.length === 1 ? ys[0] : `${ys.slice(0, -1).join(", ")} and ${ys.at(-1)}`;
  return `below ${c}, in year${ys.length === 1 ? "" : "s"} ${list}`;
}
