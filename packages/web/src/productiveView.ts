import type { Dataset, FC, Value } from "./types";
import type { Rec } from "./pages/common";
import { readerText } from "./readerMode";
import { fmt, fmtCount } from "./components/Num";
import type { Study } from "./study";
import type { Values } from "./narrative";
import { closestType, communityTypes } from "./pages/communityType";

export const FOUND_STATUS: Record<string, string> = {
  existing: "Mapped business",
  existing_untyped: "Mapped building, activity estimated",
  surveyed: "Field survey",
  pinned: "User supplied business",
  anchor: "User supplied anchor load",
};

export const numberOf = (v: unknown): number | null => typeof v === "number" && Number.isFinite(v) ? v : null;
export const rowsOf = (v: unknown): Rec[] => Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : [];
export const words = (v: unknown): string => typeof v === "string" ? readerText(v) : "";
export const activityName = (r: Rec): string => words(r.type_name ?? r.name) || "Unclassified activity";
export const foundLoads = (b: Rec): Rec[] => rowsOf(b.loads).filter((r) => Object.hasOwn(FOUND_STATUS, String(r.status)));
export const candidateLoads = (b: Rec): Rec[] => rowsOf(b.loads).filter((r) => r.status === "candidate_v2");
export const percentile = (r: Rec | undefined, key: string, p = "p50"): number | null => numberOf((r?.[key] as Rec | undefined)?.[p]);

export function countsByActivity(rows: Rec[]): { name: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const r of rows) {
    const name = activityName(r);
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return [...counts].map(([name, count]) => ({ name, count })).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

/** Keep the run's missing years missing, including the distinction between absent and zero. */
export function storedYears(b: Rec): Rec[] {
  return rowsOf(b.by_year).filter((y) => numberOf(y.year) !== null).sort((a, c) => Number(a.year) - Number(c.year));
}

/** Only the served layer supplies coordinates; never reconstruct private points from loads. */
export function productiveMapData(data: FC | undefined, kind: "found" | "candidate" | "all", activity: string): FC | undefined {
  if (!data) return undefined;
  return {
    type: "FeatureCollection",
    features: data.features.filter((f) => {
      const p = f.properties ?? {};
      const found = Object.hasOwn(FOUND_STATUS, String(p.status));
      return (kind === "all" || (kind === "found" ? found : p.status === "candidate_v2")) &&
        (!activity || activityName(p) === activity);
    }).map((f) => {
      const p = f.properties ?? {};
      return { ...f, properties: {
        activity: activityName(p),
        evidence: FOUND_STATUS[String(p.status)] ?? (p.status === "candidate_v2" ? "Proposed business in this run" : "Modelled business"),
        rated_kW: numberOf(p.rated_kw),
        kWh_per_day: numberOf(p.daily_kwh),
      } };
    }),
  };
}

/** Source wording is cleaned even when working notes are enabled. */
export function cleanValue(v: unknown): Value | null {
  if (!v || typeof v !== "object" || !("value" in v)) return null;
  const x = v as Value;
  return { ...x, note: words(x.note) || null };
}

/** Hourly breakdowns are summed only when supplied by the run, without inventing a split. */
export function dayParts(b: Rec, year: number): { label: string; values: number[]; color: string }[] {
  const all = (b.daily_by_activity_kw ?? {}) as Record<string, Record<string, number[]>>;
  const groups = all[`year${year}`];
  if (!groups) return [];
  const classes = [
    { label: "Found businesses", color: "--oi-blue", keys: Object.keys(groups).filter((k) => k !== "household businesses" && !k.startsWith("candidate, ")) },
    { label: "Proposed businesses", color: "--oi-orange", keys: Object.keys(groups).filter((k) => k.startsWith("candidate, ")) },
    { label: "Household businesses", color: "--oi-purple", keys: Object.keys(groups).filter((k) => k === "household businesses") },
  ];
  if (Object.values(groups).some((v) => !Array.isArray(v) || v.length !== 24 || v.some((x) => numberOf(x) === null))) return [];
  return classes.filter((g) => g.keys.length > 0).map((g) => ({
    label: g.label, color: g.color,
    values: Array.from({ length: 24 }, (_, h) => g.keys.reduce((sum, key) => sum + groups[key][h], 0)),
  }));
}

/** Bind the reviewed sentences to saved evidence only. */
// a business case's inputs in words, for Business cases' sentence
const INPUT_WORDS: Record<string, (v: number) => string> = {
  rated_kw: (v) => `${fmt(v, v < 10 ? 1 : 0)} kW of rated power`,
  hours_day: (v) => `${fmt(v, 0)} ${v === 1 ? "hour" : "hours"} of use a day`,
  days_year: (v) => `${fmt(v, 0)} days of use a year`,
};

/** The inputs a business case depends on, in words: its rated power, hours a day and days a
 * year, as the run stores them; null where it stores none of them. */
export function caseAssumptions(selected?: Rec): string | null {
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const row of rowsOf(selected?.inputs)) {
    const name = typeof row.name === "string" ? row.name : "";
    const value = numberOf(row.value);
    if (!INPUT_WORDS[name] || value === null || seen.has(name)) continue;
    seen.add(name);
    parts.push(INPUT_WORDS[name](value));
  }
  return parts.length ? (parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`) : null;
}

/** What it could support: the activities that pass the screen's gates, and the three ranked
 * first, from the run's stored candidates. */
export function candidateWords(record?: Rec | null): { count: string; leading: string } | null {
  const rows = rowsOf((record?.v2 as Rec | undefined)?.candidates);
  if (!rows.length) return null;
  const passing = rows.filter((r) => r.gates_passed !== false);
  const ranked = [...passing].filter((r) => typeof r.name === "string").sort((a, b) => (numberOf(a.rank) ?? 1e9) - (numberOf(b.rank) ?? 1e9)).slice(0, 3);
  const names = ranked.map((r) => String(r.name).charAt(0).toLowerCase() + String(r.name).slice(1));
  if (!names.length) return null;
  return { count: fmtCount(passing.length), leading: names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` };
}

export function productiveNarrativeValues(study: Study, datasets: Dataset[] = [], selected?: Rec, record?: Rec | null): Values {
  const b = (study.blocks.block4 ?? {}) as Rec;
  const years = storedYears(b);
  const first = years[0];
  const later = years[Math.min(4, years.length - 1)];
  const found = foundLoads(b);
  const count = (n: number | null) => n === null ? null : fmtCount(n);
  const quantity = (n: number | null) => n === null ? null : fmt(n, 1);
  const mode = (b.parameters as Record<string, Rec> | undefined)?.productive_v2?.value ?? study.status?.run.params.productive_v2;
  const treatment = mode === "on" ? "the sizing includes found and proposed businesses" : mode === "found_only" ? "the sizing includes only businesses found or supplied" : mode === "none" ? "productive electricity is excluded from sizing" : null;
  // A retrieval date is not an observation date. Use dated source versions, never the run date.
  const evidence = datasets.filter((d) => /(?:overture.*(?:buildings|places)|osm|openstreetmap)/i.test(d.dataset_id));
  const dates = [...new Set(evidence.map((d) => /\d{4}-\d{2}-\d{2}/.exec(d.version)?.[0]).filter(Boolean))];
  const finance = (selected?.finance as Rec | undefined)?.status === "pre-finance case";
  const noSales = selected?.model === "service" || (selected?.capability as Rec | undefined)?.status === "no sales ledger";
  const closest = closestType(communityTypes(record));
  const candidates = candidateWords(record);
  return {
    site: study.site?.site.name ?? null,
    mapped_business_count: found.length ? count(found.length) : null,
    // the second wording, only once the run's businesses are read and none is mapped
    none_mapped: study.blocks.block4 && found.length === 0 ? "" : null,
    mapped_activity_list: found.length ? countsByActivity(found).map((g) => g.name.toLowerCase()).join(", ") : null,
    mapped_as_of: dates.length ? dates.join(" and ") : null,
    proposed_business_count: count(candidateLoads(b).length),
    selected_activity: selected ? words(selected.name) : null,
    equipment_cost_usd: quantity(numberOf(selected?.capex_usd)),
    annual_cash_balance_usd: finance || noSales ? null : quantity(numberOf(selected?.margin_usd)),
    first_year: quantity(numberOf(first?.year)),
    first_year_business_users: count(percentile(first, "users")),
    first_year_business_kwh: quantity(percentile(first, "kwh")),
    later_year: quantity(numberOf(later?.year)),
    n_adopting: count(percentile(later, "users")),
    kwh_year: quantity(percentile(later, "kwh")),
    // the headline's energy rounded, and its users split by where they come from (household
    // businesses have no map dot)
    first_year_business_energy: energyWords(percentile(first, "kwh")),
    later_year_business_energy: energyWords(percentile(later, "kwh")),
    later_year_users: usersSplit(percentile(later, "users"), found.length, percentile(later, "new_entrepreneurs")),
    productive_demand_treatment: treatment,
    case_name: ["low", "central", "high"].includes(String(b.scenario)) ? String(b.scenario) : null,
    // the run's stored record: the closest community type and why, the activities that pass the
    // screen, and what a business case depends on
    place_type: closest?.name ?? null,
    classification_reasons: closest?.reasons ?? null,
    candidate_activity_count: candidates?.count ?? null,
    leading_activities: candidates?.leading ?? null,
    key_business_assumptions: caseAssumptions(selected),
  };
}

/** Energy in a year, rounded as a sentence says it: "66 MWh", "1.2 MWh", "450 kWh". */
export function energyWords(kwh: number | null): string | null {
  if (kwh === null || !Number.isFinite(kwh) || kwh < 0) return null;
  if (kwh >= 10_000) return `${Math.round(kwh / 1000).toLocaleString("en-GB")} MWh`;
  if (kwh >= 1_000) return `${(Math.round(kwh / 100) / 10).toLocaleString("en-GB")} MWh`;
  return `${Math.round(kwh / 10) * 10} kWh`;
}

/** A year's users with how they split: found on the map, placed by the tool, and household
 * businesses, which are counted from the households and have no dot on the map. */
export function usersSplit(users: number | null, found: number, households: number | null): string | null {
  if (users === null || !Number.isFinite(users)) return null;
  const all = `${fmtCount(users)} ${users === 1 ? "user" : "users"}`;
  const home = households !== null && Number.isFinite(households) ? Math.max(0, Math.round(households)) : 0;
  const foundHere = Math.min(found, Math.round(users));
  const placed = Math.max(0, Math.round(users) - foundHere - home);
  if (foundHere + placed + home !== Math.round(users)) return all;
  const parts = [
    ...(foundHere ? [`${fmtCount(foundHere)} found on the map`] : []),
    ...(placed ? [`${fmtCount(placed)} placed by the tool`] : []),
    ...(home ? [`${fmtCount(home)} household ${home === 1 ? "business" : "businesses"} with no dot on the map`] : []),
  ];
  if (parts.length < 2) return all;
  return `${all} (${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]})`;
}

/** One year of the population plan's saved plan: the users the run counts, and how they split. */
export interface PlanYear {
  year: number;
  users: number;
  found: number;
  machines: number;
  entrepreneurs: number;
  // placed businesses by activity id
  placed: Record<string, number>;
}

/** The population plan's saved plan (the run's stored productive answer) as users by year: each placed
 * business counted by its activity in the years it trades, household businesses in theirs, and
 * the found businesses and the machines sized on the harvest or the water as the plan's own
 * counts (the 4b row "users change across years"). Null where there is no plan, or where the
 * parts don't add up to the year's users, so the chart never shows a split the run didn't make. */
export function planYears(plan: Rec | null | undefined): PlanYear[] | null {
  const byYear = plan?.by_year;
  if (!byYear || typeof byYear !== "object" || Array.isArray(byYear)) return null;
  const placements = rowsOf(plan.placements);
  const has = (list: unknown, year: number) => Array.isArray(list) && list.includes(year);
  const out: PlanYear[] = [];
  for (const [key, row] of Object.entries(byYear as Record<string, Rec>).sort(([a], [b]) => Number(a) - Number(b))) {
    const year = Number(key);
    const users = numberOf(row?.users);
    if (!Number.isInteger(year) || users === null) return null;
    const found = numberOf(row.found) ?? 0;
    const machines = numberOf(row.machines) ?? 0;
    const placed: Record<string, number> = {};
    let entrepreneurs = 0;
    for (const p of placements) {
      if (has(p.years, year)) {
        const id = String(p.activity_id ?? "");
        placed[id] = (placed[id] ?? 0) + 1;
      }
      if (has(p.entrepreneur_years, year)) entrepreneurs += 1;
    }
    const parts = Object.values(placed).reduce((s, n) => s + n, 0) + entrepreneurs + found + machines;
    if (parts !== users) return null;
    out.push({ year, users, found, machines, entrepreneurs, placed });
  }
  return out.length ? out : null;
}

const ACTIVITY_COLOURS = ["--oi-orange", "--oi-green", "--oi-vermillion", "--oi-sky"];

/** The plan's years as stacked bars: what was found, the four activities placed most often
 * over the years, the rest of the placed businesses, the machines, and household businesses in
 * their own colour. Each year's bars add to its users. */
export function usersByActivity(years: PlanYear[], name: (id: string) => string): {
  categories: string[];
  series: { label: string; color: string; values: number[] }[];
} {
  const totals: Record<string, number> = {};
  for (const y of years) for (const [id, n] of Object.entries(y.placed)) totals[id] = (totals[id] ?? 0) + n;
  const top = Object.entries(totals).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 4).map(([id]) => id);
  const rest = (y: PlanYear) => Object.entries(y.placed).filter(([id]) => !top.includes(id)).reduce((s, [, n]) => s + n, 0);
  const series = [
    { label: "Found today", color: "--oi-blue", values: years.map((y) => y.found) },
    ...top.map((id, i) => ({ label: name(id), color: ACTIVITY_COLOURS[i], values: years.map((y) => y.placed[id] ?? 0) })),
    { label: "Other placed businesses", color: "--oi-grey", values: years.map(rest) },
    { label: "Mills and other machines", color: "--oi-yellow", values: years.map((y) => y.machines) },
    { label: "Household businesses", color: "--oi-purple", values: years.map((y) => y.entrepreneurs) },
  ].filter((s) => s.values.some((v) => v > 0));
  return { categories: years.map((y) => String(y.year)), series };
}

/** One sentence on how the users change: from year 1 to the year they stop rising, and after. */
export function usersTrendLine(years: PlanYear[]): string {
  const first = years[0];
  const top = years.reduce((m, y) => (y.users > m.users ? y : m), first);
  const after = years.filter((y) => y.year > top.year);
  const level = after.every((y) => y.users === top.users);
  if (top.year === first.year) return `The run counts ${fmtCount(first.users)} productive users in year ${first.year}${level ? ", and the same every year after" : ""}.`;
  return `Productive users rise from ${fmtCount(first.users)} in year ${first.year} to ${fmtCount(top.users)} in year ${top.year}${level ? ", then stay level" : ""}.`;
}

/** An activity's name from the run's own loads ("Carpentry workshop"), else its id in words. */
export function activityNames(b: Rec | undefined): (id: string) => string {
  const names = new Map<string, string>();
  for (const r of rowsOf(b?.loads)) if (r.type_id && r.type_name) names.set(String(r.type_id), words(r.type_name));
  return (id) => names.get(id) || (id ? id.charAt(0).toUpperCase() + id.slice(1).replaceAll("_", " ") : "Unclassified activity");
}
