// Demand, The day and the year: the P50 day stacked by customer class, from block 3's
// daily_by_class_kw, which adds up to the day block 3 reports. Households by service level on one
// blue ramp, lightest the smallest level; schools, health and the other public buildings; electric
// cooking while it is on. Its title says what the peak is made of, and a line under it says which
// peak is which. A run from before block3/42 has no classes: it draws its total day with the same
// kit, titled for what it shows, and says a newer run shows the classes. Public and critical loads
// draws the public buildings' part of the same day by kind.

import { LineChart, type Series } from "../charts/kit";
import { fmt } from "../components/Num";
import type { BundleResult } from "../types";
import type { DayBreakdown } from "./demandBreakdown";

type Classes = Record<string, number[]>;
export type DayYear = "year1" | "year5";

/** The demand step's day with productive use as its own class (GET /api/runs/{id}/demand/day):
 * block 3's classes for years 1 and 5, plus block 4's productive load as Supply serves it, one
 * ceiling for both years. An older run answers with no years, and the page keeps block 3's
 * classes. */
export interface DemandDay {
  version: number;
  bundle: string | null;
  unit: string;
  basis: string;
  years: Partial<Record<DayYear, Classes>>;
  total_kw: Partial<Record<DayYear, number[]>>;
  kwh_day: Partial<Record<DayYear, Record<string, number>>>;
  y_max_kw: number;
  productive: { included: boolean; class: string; source: string };
  // productive use's two parts and the end uses of the same days, where the run stored
  // them
  breakdown?: DayBreakdown;
}

export const PRODUCTIVE = "productive use";
// productive use's two parts, drawn in its place where the run stored them
const PARTS = ["businesses", "household entrepreneurs"];

/** An hour of the day as the page writes it everywhere, "19:00". */
export const clock = (h: number): string => `${String(h).padStart(2, "0")}:00`;
const HOURS = Array.from({ length: 24 }, (_, h) => clock(h));
// the day's drawing a little lower than the kit's, so the tab keeps it with its notes on one screen
const DAY_H = 140;

/** The group a block 3 class belongs to, for the title and the colours. */
export function groupOf(key: string): "households" | "public" | "cooking" | "productive" {
  if (key.startsWith("households")) return "households";
  if (key === "electric cooking") return "cooking";
  if (key === PRODUCTIVE || PARTS.includes(key)) return "productive";
  return "public";
}

/** Each kind of public building's name and colour, one colour a kind on both charts, The day and
 * the year's and Public and critical loads'. Administration is yellow, not sky, so it never reads
 * as one of the households' blues. Markets take the public facilities' purple, hatched, so
 * vermillion stays productive use's alone. */
export const PUBLIC_KIND: Record<string, { label: string; color: string; hatch?: boolean }> = {
  school: { label: "Schools", color: "--oi-green" },
  health: { label: "Health", color: "--oi-purple" },
  admin: { label: "Administration", color: "--oi-yellow" },
  religious: { label: "Places of worship", color: "--oi-grey" },
  market: { label: "Markets", color: "--oi-purple", hatch: true },
  water: { label: "Water points", color: "--oi-sky" },
};
/** A kind the demand step names that the page has no name for keeps its own, in sky. */
export const kindOf = (kind: string) => PUBLIC_KIND[kind] ?? { label: kind.charAt(0).toUpperCase() + kind.slice(1), color: "--oi-sky" };

/** The households' service levels in watts, smallest first, as block 3 names them. */
const watts = (key: string): number => Number(/([\d.]+)\s*W/.exec(key)?.[1] ?? 0);

/** A blue ramp over the service levels, mixed into the panel so it reads in both themes. */
function ramp(i: number, n: number): string {
  const share = n > 1 ? 35 + Math.round((65 * i) / (n - 1)) : 100;
  return share >= 100 ? "--oi-blue" : `color-mix(in srgb, var(--oi-blue) ${share}%, var(--panel))`;
}

const sum = (a: number[], b: number[]): number[] => a.map((v, i) => v + (b[i] ?? 0));
const any = (v: number[]): boolean => v.some((x) => x > 0);

/** The day's series: each service level that draws any load, then each kind of public building
 * in its colour, then electric cooking. Classes with no load are left out. */
export function daySeries(classes: Classes): Series[] {
  const keys = Object.keys(classes);
  const levels = keys
    .filter((k) => groupOf(k) === "households" && any(classes[k]))
    .sort((a, b) => watts(a) - watts(b));
  const out: Series[] = levels.map((k, i) => ({
    label: `Households, ${watts(k)} W`,
    values: classes[k],
    color: ramp(i, levels.length),
  }));
  out.push(...publicSeries(classes));
  if (classes["electric cooking"] && any(classes["electric cooking"])) {
    out.push({ label: "Electric cooking", values: classes["electric cooking"], color: "--oi-orange" });
  }
  // productive use last, on top, in a colour no other class has, or its two parts
  if (classes[PRODUCTIVE] && any(classes[PRODUCTIVE])) {
    out.push({ label: "Productive use", values: classes[PRODUCTIVE], color: "--oi-vermillion" });
  }
  if (classes.businesses && any(classes.businesses)) {
    out.push({ label: "Businesses", values: classes.businesses, color: "--oi-vermillion" });
  }
  if (classes["household entrepreneurs"] && any(classes["household entrepreneurs"])) {
    out.push({
      label: "Household entrepreneurs",
      values: classes["household entrepreneurs"],
      color: "color-mix(in srgb, var(--oi-vermillion) 50%, var(--panel))",
    });
  }
  return out;
}

/** The chart's finding: the peak, when it comes, and the households' share of it, with
 * electric cooking's beside it while it is on. */
export function dayTitle(classes: Classes, year: DayYear): string {
  const keys = Object.keys(classes);
  if (!keys.length) return "The load over the day";
  const total = keys.reduce<number[]>((a, k) => sum(a, classes[k]), new Array(24).fill(0));
  const peak = Math.max(...total);
  if (!(peak > 0)) return "The load over the day";
  const hour = total.indexOf(peak);
  const share = (g: string) => keys.filter((k) => groupOf(k) === g).reduce((a, k) => a + (classes[k][hour] ?? 0), 0) / peak;
  const pct = (v: number) => `${Math.round(v * 100)}%`;
  const cooking = share("cooking");
  const productive = share("productive");
  const of = `households ${pct(share("households"))} of it${cooking > 0 ? `, electric cooking ${pct(cooking)}` : ""}${productive > 0 ? `, productive use ${pct(productive)}` : ""}`;
  return `Year ${year === "year1" ? 1 : 5}'s day peaks at ${fmt(peak, 1)} kW at ${clock(hour)}, ${of}`;
}

/** The average day's peak, its hour, and its total day, from the classes or the run's total. */
function dayPeak(day: number[]): { peak: number; hour: number } {
  const peak = Math.max(...day, 0);
  return { peak, hour: day.indexOf(peak) };
}

/** Which peak is which: the chart's is the average day's; the summary's is the year's, which allows
 * for many households drawing at the same moment; the plant is sized on that one with the reserve
 * margin and losses added. */
export function PeakNote({ day, yearPeak, year }: { day: number[]; yearPeak: number | null | undefined; year: 1 | 5 }) {
  const { peak } = dayPeak(day);
  if (!(peak > 0) || !(typeof yearPeak === "number" && yearPeak > 0)) return null;
  return (
    <p className="note" data-testid="peak-note">
      This is the average day: its peak, {fmt(peak, 1)} kW, is below year {year}&apos;s {fmt(yearPeak, 1)} kW in the summary,
      which allows for many households drawing at once. The plant is sized on that, with the reserve margin and losses.
    </p>
  );
}

/** The P50 day by customer class, years 1 and 5, or on a run without classes its total day, drawn
 * with the same kit and titled for what it shows. */
/** A day's classes with productive use split into its two parts where the run stored them
 * and they add up to it; else as they are. */
export function withParts(classes: Classes, parts: Record<string, number[]> | undefined): Classes {
  const whole = classes[PRODUCTIVE];
  if (!whole || !parts || !PARTS.every((k) => Array.isArray(parts[k]))) return classes;
  const adds = whole.every((v, h) => Math.abs(v - PARTS.reduce((a, k) => a + (parts[k][h] ?? 0), 0)) <= 1e-6 * Math.max(1, v));
  if (!adds) return classes;
  const { [PRODUCTIVE]: _, ...rest } = classes;
  return { ...rest, ...Object.fromEntries(PARTS.map((k) => [k, parts[k]])) };
}

export function DayByClass({ r, day = null }: { r: BundleResult; day?: DemandDay | null }) {
  // the day with productive use in it where the route has it, else block 3's classes; productive
  // use by its two parts where the run stored them
  const parts = day?.breakdown?.status === "available" ? day.breakdown.productive_use_parts : undefined;
  const byClass = (y: DayYear): Classes =>
    day?.years?.[y] && Object.keys(day.years[y] ?? {}).length ? withParts(day.years[y] as Classes, parts?.[y]) : (r.daily_by_class_kw?.[y] ?? {});
  // years 1 and 5 side by side on one y-axis, in place of a switch between them
  const years = (["year1", "year5"] as const).filter((y) => Object.keys(byClass(y)).length > 0);
  if (!years.length) {
    const day = r.daily_profile_kw.year1_p50 ?? [];
    const { peak, hour } = dayPeak(day);
    return (
      <>
        <LineChart
          title={peak > 0 ? `Year 1's average day, all customers together, peaks at ${fmt(peak, 1)} kW at ${clock(hour)}` : "Year 1's average day"}
          x={HOURS}
          series={[{ label: "All customers", values: day, color: "--oi-blue" }]}
          unit="kW"
          area
          digits={2}
          height={DAY_H}
        />
        <PeakNote day={day} yearPeak={r.by_year?.[0]?.peak_kw?.p50} year={1} />
        <p className="note" data-testid="day-no-classes">
          A newer run splits this day into households, public buildings and cooking.
        </p>
      </>
    );
  }
  const totalOf = (y: DayYear) =>
    Object.values(byClass(y)).reduce<number[]>((a, v) => sum(a, v), new Array(24).fill(0));
  // the demand step's own classes, for the note that compares the day's peak with its year's
  const demandOnly = (y: DayYear) =>
    Object.entries(byClass(y))
      .filter(([k]) => groupOf(k) !== "productive")
      .reduce<number[]>((a, [, v]) => sum(a, v), new Array(24).fill(0));
  const productiveDay = day?.productive?.included ? day.kwh_day?.year1?.[PRODUCTIVE] : undefined;
  // one top for both: the higher year's highest hour
  const top = Math.max(1e-9, ...years.flatMap((y) => totalOf(y)));
  return (
    <div className="row history-charts" data-testid="day-years">
      {years.map((y) => {
        const classes = byClass(y);
        const n = y === "year1" ? 1 : 5;
        return (
          <div key={y} data-testid={`day-${y}`}>
            <LineChart title={dayTitle(classes, y)} x={HOURS} series={daySeries(classes)} unit="kW" area digits={2} height={DAY_H} yMax={top} />
            <PeakNote day={demandOnly(y)} yearPeak={r.by_year?.[n - 1]?.peak_kw?.p50} year={n} />
          </div>
        );
      })}
      {typeof productiveDay === "number" && productiveDay > 0 && (
        <p className="note" data-testid="day-productive">
          Productive use is in the day, as Supply serves it: {fmt(productiveDay, 0)} kWh a day, its seasons averaged over the year.
          The summary&apos;s peaks are the households&apos;, the public buildings&apos; and cooking&apos;s alone.
        </p>
      )}
    </div>
  );
}

// ----------------------------------------------------------------------------- public buildings

/** The public buildings' kinds in the demand step's day, each with its day (the same every year). */
function publicKinds(classes: Classes): [string, number[]][] {
  return Object.entries(classes)
    .filter(([k, v]) => groupOf(k) === "public" && any(v))
    .map(([k, v]) => [k.replace(/^public, /, ""), v] as [string, number[]])
    .sort(([a], [b]) => {
      const order = Object.keys(PUBLIC_KIND);
      const ia = order.indexOf(a) < 0 ? order.length : order.indexOf(a);
      const ib = order.indexOf(b) < 0 ? order.length : order.indexOf(b);
      return ia - ib || a.localeCompare(b);
    });
}

/** The public buildings' day, one series a kind: schools, health, administration, places of
 * worship, then any other kind block 3 names. */
export function publicSeries(classes: Classes): Series[] {
  return publicKinds(classes).map(([kind, values]) => ({ ...kindOf(kind), values }));
}

/** The chart's finding: the public buildings' peak, its hour, and the kind that draws most of it. */
export function publicTitle(classes: Classes): string {
  const kinds = publicKinds(classes);
  if (!kinds.length) return "The public buildings over the day";
  const total = kinds.reduce<number[]>((a, [, v]) => sum(a, v), new Array(24).fill(0));
  const peak = Math.max(...total);
  const hour = total.indexOf(peak);
  const [top, day] = kinds.reduce((a, b) => (b[1][hour] > a[1][hour] ? b : a));
  const name = kindOf(top).label.toLowerCase();
  const of = kinds.length > 1 ? `, ${name} ${Math.round((day[hour] / peak) * 100)}% of it` : `, all ${name}`;
  return `The public buildings peak at ${fmt(peak, peak < 10 ? 2 : 1)} kW at ${clock(hour)}${of}`;
}

/** The public buildings' average day by kind, or why there is none. */
export function PublicDay({ r }: { r: BundleResult }) {
  const classes = r.daily_by_class_kw?.year1;
  if (!r.public_facilities) {
    return (
      <p className="note" data-testid="public-day-none">
        No public building is mapped or pinned on this site, so none draws a load.
      </p>
    );
  }
  if (!classes || !Object.keys(classes).length) {
    return (
      <p className="note" data-testid="public-day-none">
        This run was made before the day was split by customer class. A newer run shows each kind of public building&apos;s day.
      </p>
    );
  }
  return (
    <div data-testid="public-day">
      <LineChart title={publicTitle(classes)} x={HOURS} series={publicSeries(classes)} unit="kW" area digits={2} />
    </div>
  );
}
