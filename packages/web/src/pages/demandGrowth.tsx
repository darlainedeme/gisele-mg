// Demand, Growth over the years: each year's use stacked by customer class, from block 3's years
// (households at the P50 draw, public buildings), and its title the finding: when use levels off,
// that it still grows, or that it falls. The twenty years in a table stay in the fold under it.

import { BarChart, type Series } from "../charts/kit";
import { fmt } from "../components/Num";
import type { YearRow } from "../types";

const MWH = 1000;

/** The P50 of a band, or the number itself. */
const mid = (v: { p50: number } | number | null | undefined): number | null =>
  v == null ? null : typeof v === "number" ? v : v.p50;

/** Each year's use by customer class, in MWh: households' at the P50 draw, then public
 * buildings'. Productive use is its own page's (block 4), so it is not stacked here. */
export function growthSeries(years: YearRow[]): Series[] {
  return [
    { label: "Households", values: years.map((y) => (mid(y.residential_kwh) ?? 0) / MWH), color: "--oi-blue" },
    { label: "Public buildings", values: years.map((y) => (mid(y.public_kwh) ?? 0) / MWH), color: "--oi-purple" },
  ];
}

/** A year's use, all classes, in MWh. */
const total = (y: YearRow): number => ((mid(y.residential_kwh) ?? 0) + (mid(y.public_kwh) ?? 0)) / MWH;

/** The chart's finding: use that ends below its peak falls, from the peak or from year 1; otherwise
 * it levels off from the earliest year after which every year stays within 1% of the last, or it
 * still grows in the last year. */
export function growthTitle(years: YearRow[]): string {
  return trendTitle(years.map((y) => y.year), years.map(total));
}

/** The same finding for any years and their totals in MWh (the years by class). */
export function trendTitle(years: number[], t: number[]): string {
  if (!years.length) return "Use by year";
  const end = t[t.length - 1];
  const last = years[years.length - 1];
  const peak = Math.max(...t);
  if (end < peak * 0.99) {
    const at = t.indexOf(peak);
    return at === 0
      ? `Use falls from ${fmt(peak, 1)} MWh in year ${years[0]} to ${fmt(end, 1)} MWh by year ${last}`
      : `Use peaks at ${fmt(peak, 1)} MWh in year ${years[at]} and falls to ${fmt(end, 1)} MWh by year ${last}`;
  }
  let from = t.length - 1;
  while (from > 0 && Math.abs(t[from - 1] - end) <= end * 0.01) from--;
  if (from === t.length - 1 && t.length > 1) return `Use still grows in year ${last}, to ${fmt(end, 1)} MWh`;
  return `Use levels off at ${fmt(end, 1)} MWh a year from year ${years[from]}`;
}

/** Which way use goes from the first year to the last, for the tab's opening sentence. */
export function growthVerb(years: YearRow[]): string | null {
  if (years.length < 2) return null;
  const first = total(years[0]);
  const end = total(years[years.length - 1]);
  return end > first * 1.01 ? "grows" : end < first * 0.99 ? "falls" : "stays level";
}

export function GrowthChart({ years }: { years: YearRow[] }) {
  return (
    <BarChart
      title={growthTitle(years)}
      categories={years.map((y) => String(y.year))}
      series={growthSeries(years)}
      unit="MWh"
      stacked
      vertical
      digits={1}
    />
  );
}
