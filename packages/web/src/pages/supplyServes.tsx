// Supply, Sizes: what the supply is sized to serve, by customer class (Supply: "Productive use
// demand must be visibly included in supply and network sizing"). The sizing reads one hourly load,
// the demand step's households and public buildings and the productive use step's businesses
// together (block 6's docstring: "block 4's hourly year (residential, public and productive)"),
// then adds the network's losses and, with its switch on, the safety margin. This draws that load
// split into its parts for the year the system is sized on, from figures the run already holds;
// nothing is computed on the server.
//
// The full sizing's load at the meters is exactly the classes' sum for its design year (868 kWh,
// 700 kWh). The detailed sizing reports its own final year's load, which can differ from the demand
// rows' year: there the load at the meters is split in the demand rows' proportions, and the chart
// says so.

import { BarChart } from "../charts/kit";
import { fmtShare } from "../components/Num";
import type { Study } from "../study";
import { at, num, type Rec } from "./common";

export interface ServesPart {
  key: "households" | "businesses" | "public" | "cooking" | "margin" | "losses";
  label: string;
  kwh: number;
  color: string;
}

export interface Serves {
  year: number;
  parts: ServesPart[];
  total: number;
  // the businesses' share of the load at the meters
  businessShare: number;
  // the load at the meters split in the demand rows' proportions (they differ from it)
  scaled: boolean;
}

const p50 = (x: unknown): number | null => {
  if (typeof x === "number") return x;
  const v = (x as { p50?: unknown; value?: unknown } | null | undefined)?.p50 ?? (x as { value?: unknown } | null | undefined)?.value;
  return typeof v === "number" ? v : null;
};

/** A year's row of a step's by_year, by its year (or its place, year 1 first). */
function rowOf(rows: unknown, year: number): Rec | undefined {
  const xs = Array.isArray(rows) ? (rows as Rec[]) : [];
  return xs.find((r) => Number(r?.year) === year) ?? (xs.every((r) => r?.year === undefined) ? xs[year - 1] : undefined);
}

/** The load the sizing `b` serves, by class, for its design year; null where the run holds
 * none of it (a run saved before the demand rows, or a sizing with no load at the meters). */
export function servesOf(study: Study, b: unknown, bundle: string): Serves | null {
  const year = num(b, "design_year");
  const meters = num(b, "energy_kwh", "load_at_meters");
  if (year === null || meters === null || !(meters > 0)) return null;
  const demand = study.blocks.block3?.bundles[bundle] ?? Object.values(study.blocks.block3?.bundles ?? {})[0];
  const r3 = rowOf(demand?.by_year, year);
  const r4 = rowOf(at(study.blocks.block4, "by_year"), year);
  const households = p50(r3?.residential_kwh) ?? 0;
  const pub = p50(r3?.public_kwh) ?? 0;
  // electric cooking, where the demand rows carry it as its own class
  const cooking = p50(r3?.ecooking_kwh ?? r3?.cooking_kwh) ?? 0;
  const businesses = p50(r4?.kwh) ?? 0;
  const classes = households + pub + cooking + businesses;
  if (!(classes > 0)) return null;
  const k = meters / classes;
  const scaled = Math.abs(k - 1) > 0.005;
  const margin = num(b, "energy_kwh", "safety_margin") ?? 0;
  const losses = num(b, "energy_kwh", "network_losses") ?? 0;
  const parts: ServesPart[] = (
    [
      { key: "households", label: "Households", kwh: households * k, color: "--oi-blue" },
      { key: "businesses", label: "Businesses (productive use)", kwh: businesses * k, color: "--oi-orange" },
      { key: "public", label: "Schools, health and other public buildings", kwh: pub * k, color: "--oi-purple" },
      { key: "cooking", label: "Electric cooking", kwh: cooking * k, color: "--oi-vermillion" },
      { key: "margin", label: "Safety margin", kwh: margin, color: "--oi-sky" },
      { key: "losses", label: "Network losses", kwh: losses, color: "--oi-grey" },
    ] as ServesPart[]
  ).filter((x) => x.kwh > 0);
  return { year, parts, total: parts.reduce((t, x) => t + x.kwh, 0), businessShare: (businesses * k) / meters, scaled };
}

/** The chart's title, its finding: businesses' share of the load the system serves. */
export function titleOf(s: Serves): string {
  return s.businessShare > 0
    ? `What the system is sized to serve, year ${s.year}: businesses are ${fmtShare(s.businessShare)} of the load at the meters`
    : `What the system is sized to serve, year ${s.year}: no business load this year`;
}

// the classes' names in half a panel, so the legend keeps one line
const SHORT: Partial<Record<ServesPart["key"], string>> = { public: "Public buildings", cooking: "Cooking", margin: "Margin", losses: "Losses" };

/** The title in half a panel (Sizes' second row). */
export function shortTitleOf(s: Serves): string {
  return s.businessShare > 0
    ? `Who it serves, year ${s.year}: businesses ${fmtShare(s.businessShare)} at the meters`
    : `Who it serves, year ${s.year}: no business load`;
}

export function SupplyServes({
  study,
  b,
  bundle,
  notes = true,
  compact = false,
}: {
  study: Study;
  b: unknown;
  bundle: string;
  notes?: boolean;
  compact?: boolean;
}) {
  const s = servesOf(study, b as Rec, bundle);
  if (!s) return null;
  return (
    <div className="supply-serves" data-testid="supply-serves" data-business-share={s.businessShare.toFixed(4)}>
      {/* one stacked bar, so Sizes keeps one screen: each part's kWh on hover, all of them in
          the CSV */}
      <BarChart
        title={compact ? shortTitleOf(s) : titleOf(s)}
        categories={[`Year ${s.year}`]}
        series={s.parts.map((x) => ({ label: compact ? (SHORT[x.key] ?? x.label) : x.label, values: [Math.round(x.kwh)], color: x.color }))}
        unit="kWh a year"
        digits={0}
        stacked
        w={compact ? 340 : undefined}
      />
      {/* how the split is made is method: with working notes on */}
      {s.scaled && notes && <p className="note">The load at the meters is split in the demand&apos;s proportions for year {s.year}.</p>}
    </div>
  );
}
