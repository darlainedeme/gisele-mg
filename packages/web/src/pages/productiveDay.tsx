// Productive use over the day, by type: one stacked bar a hour, one colour a sector (the map
// legend's), the businesses found on the map in full colour and the ones the tool places in the
// same colour, lighter and hatched; under it, a table a sector of how many and their kWh in the
// chosen year. Nothing is run: the year's rows come from the saved cases
// (`/productive/activities?year=`), each activity's day from the saved plan (`/productive`'s
// `v2.loads`, one business's typical day), and each hour's total is the saved plan's own
// (`by_year[year].daily_by_class_kw`), so the bars add up to what the run stored.

import { useMemo, useState } from "react";
import { BarChart } from "../charts/kit";
import { fmtGrouped } from "../components/Num";
import { OI, hex, type RGB } from "./legends";
import { colourKeys, isFound, rowName, SECTOR_COLOUR, type ActivitiesAnswer, type ActivityRow } from "./productiveActivities";

type Rec = Record<string, unknown>;
export type Season = "average" | "harvest";

const HOURS = 24;
const zeros = (): number[] => new Array(HOURS).fill(0);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** One sector's day: the found businesses' kW each hour, and the placed ones'. */
export interface DayBand {
  key: string;
  words: string;
  colour: RGB;
  found: number[];
  placed: number[];
}

export interface DayStack {
  year: number;
  season: Season;
  bands: DayBand[];
  // household businesses: counted from households, not placed on a building, so of no sector
  households: number[] | null;
  // the activities whose day the season changes, and the months of the main harvest
  seasonal: string[];
  harvestMonths: number[];
}

const nums = (v: unknown): number[] | null =>
  Array.isArray(v) && v.length === HOURS && v.every((x) => typeof x === "number" && Number.isFinite(x)) ? (v as number[]) : null;

/** A day's shape, adding to 1; null where it holds no energy. */
function shapeOf(kw: number[] | null): number[] | null {
  if (!kw) return null;
  const sum = kw.reduce((a, b) => a + Math.max(0, b), 0);
  return sum > 0 ? kw.map((v) => Math.max(0, v) / sum) : null;
}

/** Each activity's monthly factors (12, mean 1), from the saved business cases. */
function monthlyFactors(record: Rec | null): Map<string, number[]> {
  const out = new Map<string, number[]>();
  const cases = (record?.v2 as Rec | undefined)?.business_cases;
  for (const c of (Array.isArray(cases) ? cases : []) as Rec[]) {
    const mf = c.monthly_factor;
    if (Array.isArray(mf) && mf.length === 12 && mf.every((x) => typeof x === "number")) out.set(String(c.activity_id), mf as number[]);
  }
  return out;
}

/** The main harvest's months in the site's zone, from the saved calendar. */
export function harvestMonths(record: Rec | null): number[] {
  const cal = ((record?.v2 as Rec | undefined)?.calendar ?? {}) as Rec;
  const m = (cal.main_harvest_months ?? cal.harvest_months) as unknown;
  return Array.isArray(m) ? m.filter((x): x is number => typeof x === "number" && x >= 1 && x <= 12) : [];
}

/** "May to July", from the months' numbers. */
export function monthsWords(months: number[]): string {
  if (!months.length) return "";
  const first = MONTHS[months[0] - 1];
  const last = MONTHS[months[months.length - 1] - 1];
  return months.length === 1 ? first : `${first} to ${last}`;
}

const placedClass = (r: ActivityRow): "found" | "candidates" | "household_entrepreneurs" =>
  isFound(r.origin) ? "found" : r.origin === "households" ? "household_entrepreneurs" : "candidates";

/**
 * The year's day, by sector, found apart from placed. Each row's kWh is spread over the hours by
 * its activity's own day, then each hour of each class (found, placed) is scaled to the saved
 * plan's own total for that hour, so the stack adds up to the stored day. An activity with no
 * saved day takes its class's. The harvest day multiplies each activity by its mean factor over
 * the main harvest's months (factors average 1 over the year, so the average day is the stored
 * one). Null where the answer or the plan is missing.
 */
export function dayStack(a: ActivitiesAnswer | null, record: Rec | null, season: Season = "average"): DayStack | null {
  if (!a || !record) return null;
  const byYear = ((record.by_year as Rec | undefined) ?? {})[String(a.year)] as Rec | undefined;
  const classDay = (byYear?.daily_by_class_kw ?? {}) as Rec;
  const loads = ((record.v2 as Rec | undefined)?.loads ?? []) as Rec[];
  const shapes = new Map<string, number[]>();
  for (const l of loads) {
    const s = shapeOf(nums(l.kw));
    if (s) shapes.set(String(l.activity_id), s);
  }
  const factors = monthlyFactors(record);
  const months = harvestMonths(record);
  const inSeason = (activity: string): number => {
    if (season !== "harvest" || !months.length) return 1;
    const mf = factors.get(activity);
    return mf ? months.reduce((s, m) => s + mf[m - 1], 0) / months.length : 1;
  };
  const flat = new Array(HOURS).fill(1 / HOURS);
  // each row's raw day, kW
  const rows = a.rows.filter((r) => r.kwh_year > 0);
  const raw = rows.map((r) => {
    const cls = placedClass(r);
    const shape = shapes.get(r.activity) ?? shapeOf(nums(classDay[cls])) ?? flat;
    return shape.map((v) => (v * r.kwh_year) / 365);
  });
  // each class to the stored hour totals
  for (const cls of ["found", "candidates", "household_entrepreneurs"] as const) {
    const target = nums(classDay[cls]);
    if (!target) continue;
    const idx = rows.map((r, i) => (placedClass(r) === cls ? i : -1)).filter((i) => i >= 0);
    const energy = idx.reduce((s, i) => s + rows[i].kwh_year, 0);
    for (let h = 0; h < HOURS; h++) {
      const sum = idx.reduce((s, i) => s + raw[i][h], 0);
      if (sum > 0) for (const i of idx) raw[i][h] *= target[h] / sum;
      // an hour the saved day holds and no activity's own day does: shared by their energy
      else if (target[h] > 0 && energy > 0) for (const i of idx) raw[i][h] = (target[h] * rows[i].kwh_year) / energy;
    }
  }
  const keys = colourKeys(a);
  const bands = new Map<string, DayBand>();
  for (const k of keys) bands.set(k.key, { key: k.key, words: k.words, colour: k.colour, found: zeros(), placed: zeros() });
  let households: number[] | null = null;
  const seasonal = new Set<string>();
  rows.forEach((r, i) => {
    const f = inSeason(r.activity);
    if (Math.abs(f - 1) > 1e-9) seasonal.add(rowName(r));
    const day = raw[i].map((v) => v * f);
    if (r.origin === "households") {
      households = (households ?? zeros()).map((v, h) => v + day[h]);
      return;
    }
    const key = r.sector ?? "other";
    if (!bands.has(key)) {
      bands.set(key, { key, words: key.charAt(0).toUpperCase() + key.slice(1), colour: SECTOR_COLOUR[key] ?? OI.grey, found: zeros(), placed: zeros() });
    }
    const band = bands.get(key)!;
    const into = isFound(r.origin) ? band.found : band.placed;
    for (let h = 0; h < HOURS; h++) into[h] += day[h];
  });
  return {
    year: a.year,
    season,
    bands: [...bands.values()].filter((b) => b.found.some((v) => v > 0) || b.placed.some((v) => v > 0)),
    households,
    seasonal: [...seasonal],
    harvestMonths: months,
  };
}

/** A sector's row of the table: how many and their kWh in the year, found and placed. */
export interface TypeRow {
  key: string;
  words: string;
  colour: RGB | null;
  found: number;
  foundKwh: number;
  placed: number;
  placedKwh: number;
}

/** The table's rows: one a sector, in the legend's order, then household businesses. */
export function typeRows(a: ActivitiesAnswer): TypeRow[] {
  const keys = colourKeys(a);
  const out = new Map<string, TypeRow>(keys.map((k) => [k.key, { key: k.key, words: k.words, colour: k.colour, found: 0, foundKwh: 0, placed: 0, placedKwh: 0 }]));
  let households: TypeRow | null = null;
  for (const r of a.rows) {
    if (r.origin === "households") {
      households ??= { key: "households", words: "Household businesses", colour: null, found: 0, foundKwh: 0, placed: 0, placedKwh: 0 };
      households.placed += r.count ?? 0;
      households.placedKwh += r.kwh_year;
      continue;
    }
    const key = r.sector ?? "other";
    if (!out.has(key)) out.set(key, { key, words: key.charAt(0).toUpperCase() + key.slice(1), colour: SECTOR_COLOUR[key] ?? OI.grey, found: 0, foundKwh: 0, placed: 0, placedKwh: 0 });
    const row = out.get(key)!;
    if (isFound(r.origin)) {
      row.found += r.count ?? 0;
      row.foundKwh += r.kwh_year;
    } else {
      row.placed += r.count ?? 0;
      row.placedKwh += r.kwh_year;
    }
  }
  return [...out.values(), ...(households ? [households] : [])];
}

// a sector's colour in the chart: the map's, with the darkest one following the theme so it
// stays visible on a dark panel
const chartColour = (c: RGB): string => (c === OI.ink ? "--ink" : hex(c));
const HOUSEHOLDS_COLOUR = "--oi-grey";

/** The chart, its typical-day choice and the table, for the answer's year. */
export function ProductiveDayByType({ a, record, growth }: { a: ActivitiesAnswer; record: Rec | null; growth?: number | null }) {
  const [season, setSeason] = useState<Season>("average");
  const months = harvestMonths(record);
  const stack = useMemo(() => dayStack(a, record, season), [a, record, season]);
  const anySeason = useMemo(() => (dayStack(a, record, "harvest")?.seasonal.length ?? 0) > 0, [a, record]);
  const rows = useMemo(() => typeRows(a), [a]);
  if (!stack) return <p className="note" role="status">This run has no saved day by business type.</p>;
  const hours = Array.from({ length: HOURS }, (_, h) => `${h}:00`);
  // the found businesses first, so they sit at the foot of each bar with a dark edge, then the
  // placed ones, hatched, then household businesses
  const series = [
    ...stack.bands.map((b) => ({ label: `${b.words}, found`, values: b.found, color: chartColour(b.colour), edge: true })),
    ...stack.bands.map((b) => ({ label: `${b.words}, placed by the tool`, values: b.placed, color: chartColour(b.colour), hatch: true })),
    ...(stack.households ? [{ label: "Household businesses, placed by the tool", values: stack.households, color: HOUSEHOLDS_COLOUR, hatch: true }] : []),
  ].filter((s) => s.values.some((v) => v > 0));
  const total = (rs: TypeRow[], k: "found" | "foundKwh" | "placed" | "placedKwh") => rs.reduce((s, r) => s + r[k], 0);
  return (
    <div data-testid="productive-day-by-type">
      {anySeason && (
        <label className="productive-select">
          Typical day{" "}
          <select value={season} onChange={(e) => setSeason(e.target.value as Season)} aria-label="Typical day">
            <option value="average">Average day of the year</option>
            <option value="harvest">Main harvest{months.length ? `, ${monthsWords(months)}` : ""}</option>
          </select>
        </label>
      )}
      <div className="productive-day-key" data-testid="productive-day-key">
        {stack.bands.map((b) => (
          <span key={b.key} className="productive-day-key-item">
            <i className="swatch" style={{ background: hex(b.colour) }} aria-hidden="true" />
            {b.words}
          </span>
        ))}
        {stack.households && (
          <span className="productive-day-key-item">
            <i className="swatch hatch-swatch" style={{ background: "var(--oi-grey)" }} aria-hidden="true" />
            Household businesses
          </span>
        )}
        <span className="productive-day-key-item note">
          <i className="swatch edge-swatch" style={{ background: "var(--ink-3)" }} aria-hidden="true" /> found, at the foot, dark edge
          <i className="swatch hatch-swatch" style={{ background: "var(--ink-3)" }} aria-hidden="true" /> placed by the tool, hatched
        </span>
      </div>
      <BarChart
        title={`Business electricity over the day, year ${stack.year}${season === "harvest" ? ", main harvest" : ""}`}
        categories={hours}
        series={series}
        unit="kW"
        stacked
        vertical
        digits={2}
        legend={false}
        yLabel="kW"
      />
      <p className="note">
        Each bar is one hour of a {season === "harvest" ? "day in the main harvest" : "typical day"}, stacked by type in the map&apos;s colours: the businesses found
        on the map at the foot, in full colour with a dark edge; those the tool places above them, lighter and hatched. The hours add up to the run&apos;s saved day
        for year {stack.year}.
        {season === "harvest" && stack.seasonal.length > 0 && ` These run harder in the harvest and less or not at all the rest of the year: ${stack.seasonal.join(", ")}.`}
        {season === "average" && anySeason && " Crop machines run in the harvest; their average over the year is shown."}
      </p>
      <div className="tw">
        <table className="t productive-types" data-testid="productive-types">
          <thead>
            <tr>
              <th>Type</th>
              <th className="n">Found</th>
              <th className="n">Placed by the tool</th>
              <th className="n">kWh, found</th>
              <th className="n">kWh, placed</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} data-type={r.key}>
                <td>
                  {r.colour ? <i className="swatch inline-swatch" style={{ background: hex(r.colour) }} aria-hidden="true" /> : null} {r.words}
                </td>
                <td className="n">{r.key === "households" ? "–" : fmtGrouped(r.found)}</td>
                <td className="n">{fmtGrouped(r.placed)}</td>
                <td className="n">{r.key === "households" ? "–" : fmtGrouped(r.foundKwh)}</td>
                <td className="n">{fmtGrouped(r.placedKwh)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">All, year {a.year}</th>
              <td className="n">{fmtGrouped(total(rows, "found"))}</td>
              <td className="n">{fmtGrouped(total(rows, "placed"))}</td>
              <td className="n">{fmtGrouped(total(rows, "foundKwh"))}</td>
              <td className="n">{fmtGrouped(total(rows, "placedKwh"))}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="note">
        kWh in year {a.year}. Household businesses are counted from the households, not placed on a building, so they have no type and no dot on the map.
        {growth && growth > 1.0005 ? ` The counts are the businesses the plan holds; with the population's growth each stands for ${growth.toFixed(2)} by year ${a.year}, which the kWh include.` : ""}
      </p>
    </div>
  );
}
