// Read from the run's stored files on each call and written nowhere; a field the run doesn't hold
// says so in words. One request per run and year, shared by the tabs that read it.

import { useEffect, useState } from "react";
import { api } from "./api";
import { fmt } from "./components/Num";
import { readerTracked, tracked } from "./readerMode";

export type ShapeSource = {
  measured: boolean;
  tag: string | null;
  words: string;
  profile?: string | null;
  source?: string;
  url?: string | null;
  note?: string;
};

export type ClassAppliance = {
  appliance: string;
  units: number | null;
  rated_w: number | null;
  end_use: string | null;
  // a cooling appliance's hours a day by month ("1": 5, "12": 5) and the months it runs
  hours_day: number | Record<string, number> | null;
  months: string | number[] | null;
  time_of_day: string | null;
  time_of_day_note: string | null;
};

export type ClassLevel = {
  level: string;
  share_of_households: number | null;
  appliances: ClassAppliance[];
  day_kw: number[] | null;
  day_note: string | null;
  shape?: string | null;
};

export type PublicKind = {
  kind: string;
  kwh_day: number | null;
  day_kw: number[] | null;
  day_note: string | null;
  shapes: { name: string; shape_source: ShapeSource }[];
  // the kind's other buildings, counted but not listed: its day less its listed and pinned
  // facilities' days, so the rows add up to the kind's stored day; absent before it
  others?: { day_kw: number[]; kwh_day: number; note: string };
};

export type PublicFacility = {
  id: string | null;
  kind: string | null;
  name: string | null;
  kwh_day: number | null;
  basis: string | null;
  source: string | null;
  tag: string | null;
  day_kw: number[] | null;
  day_note: string | null;
  // how the facility's own day was built, where the route rebuilt it
  day_basis?: string | null;
  shape_source: ShapeSource;
};

export type Param = { low?: number | string | null; central: number | string | null; high?: number | string | null; unit?: string; source?: string; quality?: string; note?: string };

/** One business type's record, for a business found on the map or a household business. */
export type BusinessType = {
  type: string;
  name: string;
  share?: number;
  appliances: string | null;
  rated_kw: number | null;
  daily_kwh: number | null;
  time_of_day: string | null;
  time_of_day_note: string | null;
  source: string | null;
  quality: string | null;
};

export type Activity = {
  activity: string;
  kind: string;
  count: number | null;
  name: string;
  appliances?: string | null;
  parameters?: Record<string, Param>;
  time_of_day?: string | null;
  time_of_day_note?: string | null;
  types?: BusinessType[];
  small_types?: BusinessType[];
};

export type DemandClasses = {
  year: number;
  days_held_for?: number[];
  households: {
    held: boolean;
    levels: ClassLevel[];
    day_basis?: string;
    source?: string;
    method?: string;
    tag?: string;
    shape_source?: ShapeSource;
    note?: string | null;
  };
  productive?: { held: boolean; activities: Activity[]; note?: string | null };
  public: {
    held: boolean;
    line: string;
    count?: number;
    facilities_note?: string;
    energy_note?: string;
    note?: string | null;
    kinds: PublicKind[];
    facilities: PublicFacility[];
  };
};

export type ClassesState = { data: DemandClasses } | { error: string } | null;

const cache = new Map<string, Promise<DemandClasses>>();

/** The answer for a run and year, one request shared by every reader; a failed one is asked again. */
export function loadDemandClasses(runId: string, year: number): Promise<DemandClasses> {
  const key = `${runId}/${year}`;
  let p = cache.get(key);
  if (!p) {
    p = api.demandClasses(runId, year);
    p.catch(() => cache.delete(key));
    cache.set(key, p);
  }
  return p;
}

export function useDemandClasses(runId: string | null, year: number, retry = 0): ClassesState {
  const [state, setState] = useState<{ key: string; got: ClassesState } | null>(null);
  const key = `${runId}/${year}/${retry}`;
  useEffect(() => {
    if (!runId) return;
    let live = true;
    loadDemandClasses(runId, year).then(
      (data) => live && setState({ key, got: { data } }),
      (e: unknown) => live && setState({ key, got: { error: e instanceof Error ? e.message : String(e) } }),
    );
    return () => {
      live = false;
    };
  }, [runId, year, key]);
  return state?.key === key ? state.got : null;
}

/** A shape name as block 3 stores it, in a reader's words: "school/medium" is "medium school",
 * "health: Posto de Saúde" is "Posto de Saúde", "religious/large (pinned)" is "large place of
 * worship, pinned". */
export function shapeName(name: string): string {
  const pinned = /\s*\(pinned\)$/.test(name);
  const bare = name.replace(/\s*\(pinned\)$/, "");
  const said = bare.includes(": ")
    ? bare.split(": ", 2)[1]
    : bare
        .split("/")
        .reverse()
        .map((w) => KIND_WORD[w] ?? w.replaceAll("_", " "))
        .join(" ");
  return `${said}${pinned ? ", pinned" : ""}`;
}

const KIND_WORD: Record<string, string> = {
  religious: "place of worship",
  admin: "administration building",
  administration: "administration building",
  health: "health facility",
  school: "school",
};

/** A facility kind's name as a heading says it: "religious" is "Places of worship". */
export function kindName(kind: string): string {
  return KIND_NAME[kind] ?? `${kind[0]?.toUpperCase() ?? ""}${kind.slice(1).replaceAll("_", " ")}`;
}

const KIND_NAME: Record<string, string> = {
  religious: "Places of worship",
  admin: "Administration",
  administration: "Administration",
  health: "Health facilities",
  school: "Schools",
};

/** Where a facility's hourly shape comes from, in the words: a borrowed archetype's timing, scaled
 * to the facility's stated daily energy; an assumed operating schedule; or "assumed, not yet
 * sourced" where the shape is the demand step's own placeholder day. Null where the run holds no
 * profile. */
export function shapeWords(s: ShapeSource, name?: string): string | null {
  const p = s.profile ?? "";
  if (!p && s.tag === null) return null;
  if (p.startsWith("placeholder:") || (s.tag === "default" && !p.startsWith("REopt:"))) return "Hourly shape: assumed, not yet sourced";
  if (p.startsWith("REopt:")) return `Hourly shape: an assumed operating schedule (${p.slice("REopt:".length).replaceAll("_", " ")}), scaled to this facility's stated daily energy; not measured`;
  return `Hourly shape: the RAMP load model's ${name ? shapeName(name) : "archetype"} timing, scaled to this facility's stated daily energy; borrowed, not measured`;
}

/** A facility's source as a reader names it: the lexicon's name for the dataset ("ingd-schools"
 * reads "Schools (Mozambique's national list)"), its version and the raw name left to the hover.
 * A source the lexicon doesn't know keeps its own words. */
export function sourceName(source: string | null | undefined): string | null {
  if (!source) return null;
  const id = source.split("@")[0].trim();
  const named = readerTracked(tracked(id), true, true).text;
  return named !== id ? named : source;
}

const MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** The months an appliance runs, as spans of the year: "every month", "October to March". */
export function monthsText(m: string | number[] | null): string {
  if (m === null) return "not held";
  if (m === "all") return "every month";
  if (typeof m === "string") return m;
  const on = new Set(m.filter((x) => x >= 1 && x <= 12));
  if (on.size === 12) return "every month";
  if (!on.size) return "no month";
  const runs: string[] = [];
  for (let x = 1; x <= 12; x++) {
    const prev = x === 1 ? 12 : x - 1;
    if (!on.has(x) || on.has(prev)) continue;
    let end = x;
    while (on.has(end === 12 ? 1 : end + 1) && (end === 12 ? 1 : end + 1) !== x) end = end === 12 ? 1 : end + 1;
    runs.push(end === x ? MONTH[x - 1] : `${MONTH[x - 1]} to ${MONTH[end - 1]}`);
  }
  return runs.join(" and ");
}

/** An appliance's hours a day: one figure, or its range by month with each month on the hover. */
export function hoursText(h: number | Record<string, number> | null): { text: string; hover?: string } {
  const one = (x: number) => fmt(x, x > 0 && x < 1 ? 2 : 1);
  if (h === null) return { text: "not held" };
  if (typeof h === "number") return { text: one(h) };
  const by = Object.entries(h)
    .map(([k, v]) => [Number(k), v] as const)
    .filter(([k]) => k >= 1 && k <= 12)
    .sort((a, b) => a[0] - b[0]);
  if (!by.length) return { text: "not held" };
  const vals = by.map(([, v]) => v);
  const lo = Math.min(...vals),
    hi = Math.max(...vals);
  return {
    text: lo === hi ? one(lo) : `${one(lo)} to ${one(hi)} by month`,
    hover: by.map(([k, v]) => `${MONTH[k - 1]} ${one(v)}`).join(", "),
  };
}

/** A time window as the tables store it ("07-13;15-19") in a reader's words: "07:00 to 13:00 and
 * 15:00 to 19:00", "all day". */
export function windowText(w: string | null | undefined): string {
  if (!w) return "not held";
  if (w.trim() === "00-24") return "all day";
  const spans = w.split(";").map((part) => {
    const [a, b] = part.split("-").map((x) => x.trim().padStart(2, "0"));
    return a === "00" && b === "24" ? "all day" : `${a}:00 to ${b}:00`;
  });
  return spans.join(" and ");
}

/** A source's quality as the tables word it, as a tag: an assumption or a placeholder is a default,
 * a measurement is measured, anything published a proxy. */
export function qualityTag(q: string | null | undefined): "default" | "measured" | "proxy" | null {
  if (!q) return null;
  if (/assum|placeholder/i.test(q)) return "default";
  if (/measur/i.test(q)) return "measured";
  return "proxy";
}

export type ProductiveRow = {
  key: string;
  name: string;
  appliances: string;
  appliancesHover?: string;
  watts: string;
  wattsHover?: string;
  hours: string;
  window: string;
  source: string | null;
  tag: "default" | "measured" | "proxy" | null;
};

const watts = (kw: number | null | undefined) => (kw === null || kw === undefined ? "not held" : fmt(kw * 1000, 0));
const notList = (a: string | null | undefined) =>
  !a ? { text: "not held" } : a.startsWith("not held") ? { text: a.startsWith("not held as a list") ? "one machine or set" : "not held", hover: a } : { text: a };

/** Each productive use's appliances, watts, hours a day and time window, one row an activity or a
 * business type: the counts are G3's table's, each facility's day is on Public and critical loads. */
export function productiveRows(acts: Activity[]): ProductiveRow[] {
  const typeRow = (key: string, t: BusinessType, name: string): ProductiveRow => ({
    key,
    name,
    appliances: t.appliances ?? "not held",
    watts: watts(t.rated_kw),
    hours: "not held",
    window: t.time_of_day ? windowText(t.time_of_day) : (t.time_of_day_note ?? "not held"),
    source: t.source,
    tag: qualityTag(t.quality),
  });
  return acts.flatMap((a) => {
    if (a.types?.length) return a.types.map((t) => typeRow(`${a.activity}/${t.type}`, t, t.name));
    if (a.small_types?.length)
      return a.small_types.map((t) => typeRow(`${a.activity}/${t.type}`, t, `${t.name}${t.share !== undefined ? `, ${fmt(t.share * 100, 0)}% of household businesses` : ""}`));
    const p = a.parameters ?? {};
    const kw = typeof p.rated_kw?.central === "number" ? p.rated_kw.central : null;
    const range = (x: Param | undefined) => (x && x.low !== null && x.low !== undefined && x.high !== null && x.high !== undefined ? `${x.low} to ${x.high} ${x.unit ?? ""}`.trim() : undefined);
    const hours = typeof p.hours_day?.central === "number" ? fmt(p.hours_day.central, 1) : "not held";
    const app = notList(a.appliances);
    return [
      {
        key: a.activity,
        name: a.name,
        appliances: app.text,
        appliancesHover: app.hover,
        watts: watts(kw),
        wattsHover: range(p.rated_kw),
        hours,
        window: windowText((a.time_of_day ?? (typeof p.window?.central === "string" ? p.window.central : null)) || null),
        source: p.rated_kw?.source ?? null,
        tag: qualityTag(p.rated_kw?.quality),
      },
    ];
  });
}
