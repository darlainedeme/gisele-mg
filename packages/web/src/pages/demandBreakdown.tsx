// Demand: the community's demand by class and by end use, over the day of years 1 and 5
// and over every project year, as the run stored it (`GET /demand/day`'s breakdown and `GET
// /demand/years`). Nothing is computed here: every figure is the route's, and each view adds up to
// the load Supply serves.

import { useEffect, useState } from "react";
import { api } from "../api";
import { BarChart, LineChart, type Series } from "../charts/kit";
import { fmt } from "../components/Num";
import { clock, type DayYear } from "./demandDay";
import { trendTitle } from "./demandGrowth";

/** How the households' load is split by end use: an estimate, tagged, with its method. */
export interface EndUseEstimate {
  label: string;
  method: string;
  note?: string;
  tag: string;
  source: string;
  allocated: boolean;
  unallocated_reason?: string | null;
}

export interface NotStored {
  status: "not_stored";
  reason?: string;
}

export interface YearBreakdown {
  year: number;
  total_kwh: number;
  by_class_kwh: Record<string, number>;
  productive_use_parts_kwh: Record<string, number>;
  by_end_use_kwh: Record<string, number>;
}

/** `GET /api/runs/{id}/demand/years`. */
export type DemandYears =
  | NotStored
  | {
      status: "available";
      statistic: string;
      unit: string;
      basis: string;
      classes: string[];
      productive_use_parts: string[];
      end_uses: string[];
      end_use_estimate: EndUseEstimate;
      bundle: string;
      by_year: YearBreakdown[];
    };

/** One 100 m square of the stored surface: its customers, each class's kWh in the year, and whether
 * it holds too few customer buildings to show figures. */
export interface SurfaceSquare {
  type: "Feature";
  geometry: GeoJSON.Polygon;
  properties: {
    cell: [number, number];
    customers: number;
    few_buildings: boolean;
    why: string | null;
    by_class_kwh: Record<string, number> | null;
    productive_use_parts_kwh: Record<string, number> | null;
    total_kwh: number | null;
  };
}

/** `GET /api/runs/{id}/demand/surface`: the heat map of one project year. */
export type DemandSurface =
  | NotStored
  | {
      status: "available";
      bundle: string;
      year: number;
      cell_m: number;
      unit: string;
      tag: string;
      basis: string;
      // the few-buildings rule's words once the server applies it (the release), else null
      rule?: string | null;
      features: SurfaceSquare[];
      unlocated?: { customers: number; total_kwh: number };
    };

/** The surface of a year, read while `on`: null while it is read or before `year` is known. */
export function useDemandSurface(runId: string | null, bundle: string, year: number | null, on: boolean): DemandSurface | { status: "error"; reason: string } | null {
  const key = `${runId}/${bundle}/${year}`;
  const [got, setGot] = useState<{ key: string; data: DemandSurface | { status: "error"; reason: string } } | null>(null);
  useEffect(() => {
    if (!on || !runId || year === null || got?.key === key) return;
    let live = true;
    api
      .demandSurface(runId, year, bundle)
      .then((d) => live && setGot({ key, data: d }))
      .catch((e: unknown) => live && setGot({ key, data: { status: "error", reason: e instanceof Error ? e.message : String(e) } }));
    return () => {
      live = false;
    };
  }, [on, runId, bundle, year, key, got?.key]);
  return got?.key === key ? got.data : null;
}

/** The day's breakdown, `GET /demand/day`'s `breakdown`. */
export type DayBreakdown =
  | NotStored
  | {
      status: "available";
      productive_use_parts: Partial<Record<DayYear, Record<string, number[]>>>;
      end_uses: Partial<Record<DayYear, Record<string, number[]>>>;
      end_use_estimate: EndUseEstimate;
    };

export type View = "class" | "end_use";

export const BUSINESSES = "businesses";
export const ENTREPRENEURS = "household entrepreneurs";

// one colour a class on every Demand chart: the households blue, cooking orange, the public
// buildings purple, productive use vermillion, its household entrepreneurs a lighter vermillion
const CLASS: Record<string, { label: string; color: string }> = {
  households: { label: "Households", color: "--oi-blue" },
  "electric cooking": { label: "Electric cooking", color: "--oi-orange" },
  public: { label: "Public buildings", color: "--oi-purple" },
  [BUSINESSES]: { label: "Businesses", color: "--oi-vermillion" },
  [ENTREPRENEURS]: { label: "Household entrepreneurs", color: "color-mix(in srgb, var(--oi-vermillion) 50%, var(--panel))" },
};

// the households' five end uses and what is left unallocated, then the other classes' whole
// loads in their class colours
const END_USE: Record<string, { label: string; color: string }> = {
  lighting: { label: "Lighting", color: "--oi-yellow" },
  appliances: { label: "Appliances", color: "--oi-blue" },
  cooling: { label: "Cooling", color: "--oi-sky" },
  refrigeration: { label: "Refrigeration", color: "--oi-green" },
  "water heating": { label: "Water heating", color: "color-mix(in srgb, var(--oi-blue) 45%, var(--panel))" },
  unallocated: { label: "Households, unallocated", color: "--oi-grey" },
  "electric cooking": { label: "Electric cooking", color: "--oi-orange" },
  "public services": { label: "Public services", color: "--oi-purple" },
  "productive activities": { label: "Productive activities", color: "--oi-vermillion" },
};

const named = (table: Record<string, { label: string; color: string }>, key: string) =>
  table[key] ?? { label: key.charAt(0).toUpperCase() + key.slice(1), color: "--oi-grey" };

const MWH = 1000;
const any = (v: number[]) => v.some((x) => x > 0);

/** The years' answer for a run and bundle, read while `on`: null while it is read. */
export function useDemandYears(runId: string | null, bundle: string, on: boolean): DemandYears | { status: "error"; reason: string } | null {
  const key = `${runId}/${bundle}`;
  const [got, setGot] = useState<{ key: string; data: DemandYears | { status: "error"; reason: string } } | null>(null);
  useEffect(() => {
    if (!on || !runId || got?.key === key) return;
    let live = true;
    api
      .demandYears(runId, bundle)
      .then((d) => live && setGot({ key, data: d }))
      .catch((e: unknown) => live && setGot({ key, data: { status: "error", reason: e instanceof Error ? e.message : String(e) } }));
    return () => {
      live = false;
    };
  }, [on, runId, bundle, key, got?.key]);
  return got?.key === key ? got.data : null;
}

/** A year's kWh as the chart's series keys, by class (productive use by its two parts) or by
 * end use, in the route's order. */
function rowsOf(y: YearBreakdown, view: View): [string, number][] {
  if (view === "end_use") return Object.entries(y.by_end_use_kwh);
  const classes = Object.entries(y.by_class_kwh).filter(([k]) => k !== "productive use");
  return [...classes, ...Object.entries(y.productive_use_parts_kwh)];
}

/** Every year's use in MWh, one series a class or an end use that carries any. */
export function yearsSeries(d: Extract<DemandYears, { status: "available" }>, view: View): Series[] {
  const keys = d.by_year.length ? rowsOf(d.by_year[0], view).map(([k]) => k) : [];
  const table = view === "end_use" ? END_USE : CLASS;
  return keys
    .map((k) => ({ ...named(table, k), values: d.by_year.map((y) => (Object.fromEntries(rowsOf(y, view))[k] ?? 0) / MWH) }))
    .filter((s) => any(s.values));
}

/** The years' finding, from their totals. */
export function yearsTitle(d: Extract<DemandYears, { status: "available" }>): string {
  return trendTitle(
    d.by_year.map((y) => y.year),
    d.by_year.map((y) => y.total_kwh / MWH),
  );
}

/** The largest part of the last year, for the line under the chart. */
export function yearsLead(d: Extract<DemandYears, { status: "available" }>, view: View): string | null {
  const last = d.by_year[d.by_year.length - 1];
  if (!last || !(last.total_kwh > 0)) return null;
  const [k, v] = rowsOf(last, view).reduce((a, b) => (b[1] > a[1] ? b : a));
  const name = named(view === "end_use" ? END_USE : CLASS, k).label.toLowerCase();
  return `In year ${last.year}, ${name} ${view === "end_use" ? "takes" : "use"} ${Math.round((v / last.total_kwh) * 100)}% of the ${fmt(last.total_kwh / MWH, 1)} MWh.`;
}

export function YearsChart({ d, view }: { d: Extract<DemandYears, { status: "available" }>; view: View }) {
  const lead = yearsLead(d, view);
  return (
    <div data-testid={`years-by-${view}`}>
      <BarChart title={yearsTitle(d)} categories={d.by_year.map((y) => String(y.year))} series={yearsSeries(d, view)} unit="MWh" stacked vertical digits={1} />
      {lead && <p className="note">{lead}</p>}
    </div>
  );
}

/** A day's series by end use, in the route's order, those that carry any load. */
export function endUseSeries(uses: Record<string, number[]>): Series[] {
  return Object.entries(uses)
    .filter(([, v]) => any(v))
    .map(([k, values]) => ({ ...named(END_USE, k), values }));
}

/** The day by end use's finding: its peak, its hour and the end use that draws most of it. */
export function endUseTitle(uses: Record<string, number[]>, year: DayYear): string {
  const rows = Object.entries(uses);
  const total = Array.from({ length: 24 }, (_, h) => rows.reduce((a, [, v]) => a + (v[h] ?? 0), 0));
  const peak = Math.max(...total);
  if (!rows.length || !(peak > 0)) return "The load over the day, by end use";
  const hour = total.indexOf(peak);
  const [k, v] = rows.reduce((a, b) => ((b[1][hour] ?? 0) > (a[1][hour] ?? 0) ? b : a));
  return `Year ${year === "year1" ? 1 : 5}'s ${fmt(peak, 1)} kW peak at ${clock(hour)}: ${named(END_USE, k).label.toLowerCase()} ${Math.round(((v[hour] ?? 0) / peak) * 100)}% of it`;
}

const HOURS = Array.from({ length: 24 }, (_, h) => clock(h));

/** The P50 day of years 1 and 5 by end use, side by side on one axis. */
export function DayByEndUse({ b }: { b: Extract<DayBreakdown, { status: "available" }> }) {
  const years = (["year1", "year5"] as const).filter((y) => Object.keys(b.end_uses[y] ?? {}).length > 0);
  const totals = years.map((y) => Array.from({ length: 24 }, (_, h) => Object.values(b.end_uses[y] ?? {}).reduce((a, v) => a + (v[h] ?? 0), 0)));
  const top = Math.max(1e-9, ...totals.flat());
  return (
    <div className="row history-charts" data-testid="day-by-end-use">
      {years.map((y) => (
        <div key={y} data-testid={`day-end-use-${y}`}>
          <LineChart title={endUseTitle(b.end_uses[y] ?? {}, y)} x={HOURS} series={endUseSeries(b.end_uses[y] ?? {})} unit="kW" area digits={2} height={140} yMax={top} />
        </div>
      ))}
    </div>
  );
}

/** The two views, where the run stored both. */
export function ViewSwitch({ view, set }: { view: View; set: (v: View) => void }) {
  return (
    <span className="seg" role="group" aria-label="Split by" data-testid="demand-view">
      <button className={view === "class" ? "on" : ""} aria-pressed={view === "class"} onClick={() => set("class")}>
        By class
      </button>
      <button className={view === "end_use" ? "on" : ""} aria-pressed={view === "end_use"} onClick={() => set("end_use")}>
        By end use
      </button>
    </span>
  );
}

/** What the end-use split is: an estimate, with its tag, method and source on hover. */
export function EndUseNote({ est }: { est: EndUseEstimate }) {
  return (
    <p className="note" data-testid="end-use-note" title={`${est.method} ${est.note ?? ""} Source: ${est.source}.`.replace(/\s+/g, " ")}>
      The households&apos; split by end use is an {est.label} ({est.tag}), from the RAMP appliances&apos; hours of use.
      {!est.allocated && est.unallocated_reason ? ` ${est.unallocated_reason}` : ""}
    </p>
  );
}

/** Why a run shows no split: the route's own words, and that a newer run shows it. */
export function NotSplit({ reason, testid }: { reason?: string | null; testid: string }) {
  return (
    <p className="note" data-testid={testid}>
      {reason ?? "This run was made before demand was split by end use."} A newer run splits it by end use and shows productive
      use&apos;s businesses and household entrepreneurs apart.
    </p>
  );
}
