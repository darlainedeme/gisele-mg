// Demand, read from GET /demand/classes. F1, What each group runs: for each group of households
// (the power its connection allows), each appliance's count, watts, hours a day and months, and
// "time of day not held" where the run keeps none; the group's average day beside it. F3, on Public
// and critical loads: each kind of public building's kWh a day and its day, where its hourly shape
// comes from in the words, each listed facility's kWh a day with its basis and source, and the one
// plain line.

import { useState, type ReactNode } from "react";
import { LineChart, type Series } from "../charts/kit";
import { fmt, fmtShare, TagChip } from "../components/Num";
import { Block, Pager } from "../components/ui";
import { hoursText, kindName, monthsText, productiveRows, shapeWords, sourceName, useDemandClasses, type ClassLevel, type DemandClasses, type PublicKind } from "../demandClasses";
import { pageHash } from "../route";
import { PUBLIC_KIND, clock, kindOf } from "./demandDay";
import { RampCitations } from "./rampCitations";
import { useNarrativeExtra } from "../narrativeExtra";
import type { Values } from "../narrative";
import type { Tag } from "../types";

const HOURS = Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`);
// the load model's reader name (the lexicon's ramp-archetypes), as Households by group says it
const RAMP_READER = "Household use through the day";
const TAGS = new Set(["measured", "proxy", "default", "user", "reference"]);
const tagOf = (t: string | null | undefined) => (t && TAGS.has(t) ? (t as Tag) : null);

/** A year switch over the years the run keeps the days for, on a block's title line. */
function YearSwitch({ years, year, setYear, id }: { years: number[]; year: number; setYear: (y: number) => void; id: string }) {
  if (years.length < 2) return null;
  return (
    <span className="seg years" role="group" aria-label="The year shown" data-testid={id}>
      {years.map((y) => (
        <button key={y} className={y === year ? "on" : ""} aria-pressed={y === year} onClick={() => setYear(y)}>
          Year {y}
        </button>
      ))}
    </span>
  );
}

/** The answer's state in words: still reading, not on this server yet, or the run holds none. */
function Waiting({ state, what, retry }: { state: ReturnType<typeof useDemandClasses>; what: string; retry: () => void }) {
  if (!state) return <div className="waiting">Reading {what}.</div>;
  if ("error" in state)
    return (
      <p className="note" role="status" data-testid="classes-error">
        {what[0].toUpperCase()}
        {what.slice(1)} could not be read: {state.error} <button className="link" onClick={retry}>Retry</button>
      </p>
    );
  return null;
}

type ClassShown = "households" | "productive" | "public";
const CLASSES: [ClassShown, string][] = [
  ["households", "Households"],
  ["productive", "Productive users"],
  ["public", "Public facilities"],
];

/** F1: how each customer class's demand is built ("Every customer class shows how its demand is
 * built: households by tier, social, productive and public"). Households group by group, appliance
 * by appliance, beside the group's day; productive users activity by activity; public facilities
 * kind by kind, with the counts and each facility's day where they already are (G3's table, Public
 * and critical loads). */
export function GroupAppliances({ runId }: { runId: string | null }) {
  const [year, setYear] = useState(5);
  const [retry, setRetry] = useState(0);
  const [cls, setCls] = useState<ClassShown>("households");
  const [picked, setPicked] = useState<string | null>(null);
  const state = useDemandClasses(runId, year, retry);
  // the tab's finding sentence, from the groups this answer holds
  useNarrativeExtra("demand/what-each-group-runs", state && "data" in state ? groupFigures(state.data.households) : null);
  if (!runId) return null;
  if (!state || "error" in state) return <Waiting state={state} what="what each class runs" retry={() => setRetry((n) => n + 1)} />;
  const d = state.data;
  const h = d.households;
  return (
    <Block
      title={`What each customer class runs, year ${d.year}`}
      aside={<YearSwitch years={d.days_held_for ?? []} year={year} setYear={setYear} id="classes-year" />}
      how={
        <>
          {h.method && <p>{h.method}</p>}
          {h.day_basis && <p>The day: {h.day_basis}.</p>}
        </>
      }
    >
      <span className="seg" role="group" aria-label="The customer class shown" data-testid="classes-class">
        {CLASSES.map(([id, label]) => (
          <button key={id} className={cls === id ? "on" : ""} aria-pressed={cls === id} onClick={() => setCls(id)}>
            {label}
          </button>
        ))}
      </span>
      {cls === "households" && <HouseholdGroups h={h} picked={picked} setPicked={setPicked} />}
      {cls === "productive" && <ProductiveUsers d={d} runId={runId} />}
      {cls === "public" && <PublicClass d={d} runId={runId} />}
    </Block>
  );
}

/** What each group runs' finding: the largest group of households, its share, how many
 * groups there are, and the peak of the largest group's average day, from the answer the tab
 * draws; null where the run keeps no groups, so the sentence leaves the figures out. */
export function groupFigures(h: DemandClasses["households"]): Values | null {
  const levels = h.held ? h.levels.filter((l) => l.share_of_households !== null) : [];
  if (!levels.length) return null;
  const top = levels.reduce((a, b) => ((b.share_of_households ?? 0) > (a.share_of_households ?? 0) ? b : a));
  const day = top.day_kw ?? [];
  const peak = day.length ? Math.max(...day) : 0;
  return {
    top_share: fmtShare(top.share_of_households ?? 0),
    top_group: top.level,
    n_groups: String(h.levels.length),
    // the group's own names: the run's Demand values carry the site's design-year peak as
    // `peak_kw` and `peak_time`, which would otherwise fill this clause before the groups load
    group_peak_kw: peak > 0 ? fmt(peak, peak < 10 ? 2 : 1) : null,
    group_peak_time: peak > 0 ? clock(day.indexOf(peak)) : null,
  };
}

function HouseholdGroups({ h, picked, setPicked }: { h: DemandClasses["households"]; picked: string | null; setPicked: (l: string) => void }) {
  if (!h.held || !h.levels.length) return <p data-testid="classes-unheld">{h.note ?? "This run keeps no appliance list for its households."}</p>;
  const level = h.levels.find((l) => l.level === picked) ?? h.levels[0];
  const notes = [...new Set(level.appliances.map((a) => a.time_of_day_note).filter((n): n is string => !!n))];
  return (
    <>
      <span className="seg" role="group" aria-label="The group shown" data-testid="classes-level">
        {h.levels.map((l) => (
          <button key={l.level} className={l === level ? "on" : ""} aria-pressed={l === level} onClick={() => setPicked(l.level)}>
            {l.level}
            {l.share_of_households !== null && <small> {fmtShare(l.share_of_households)}</small>}
          </button>
        ))}
      </span>
      <div className="classes-group" data-testid="classes-group">
        <LevelAppliances level={level} />
        <div className="classes-day">
          {level.day_kw ? (
            <LineChart
              title={`The ${level.level} group's average day, all its connected households, kW`}
              x={HOURS}
              series={[{ label: level.level, values: level.day_kw, color: "--oi-blue" }]}
              unit="kW"
              digits={2}
              height={150}
            />
          ) : (
            <p className="note">{level.day_note ?? "The run keeps no day for this group."}</p>
          )}
        </div>
      </div>
      {notes.map((n) => (
        <p key={n} className="note" data-testid="classes-time-of-day">
          <b>Time of day:</b> {n}.
        </p>
      ))}
      {h.source && (
        <p className="note" data-testid="classes-source">
          Appliances, hours and the day from {RAMP_READER}: {h.source} <TagChip tag={tagOf(h.shape_source?.tag ?? h.tag)} hover={h.shape_source?.words} />
        </p>
      )}
      {h.source && <RampCitations id="classes-ramp-cites" />}
    </>
  );
}

const PRODUCTIVE_SHOWN = 8;

function ProductiveUsers({ d, runId }: { d: DemandClasses; runId: string }) {
  const [from, setFrom] = useState(0);
  const p = d.productive;
  if (!p?.held || !p.activities.length) return <p data-testid="classes-unheld">{p?.note ?? "This run keeps no productive users."}</p>;
  const rows = productiveRows(p.activities);
  return (
    <>
      <p className="note">
        Each activity's machines, their watts, hours a day and the hours they run. How many of each the run counts, and where:{" "}
        <a href={pageHash("productive", "uptake-and-load", runId)}>Productive use, every activity</a>.
      </p>
      <table className="classes-table" data-testid="classes-productive">
        <thead>
          <tr>
            <th scope="col">Activity</th>
            <th scope="col">Appliances</th>
            <th scope="col">Watts</th>
            <th scope="col">Hours a day</th>
            <th scope="col">Time of day</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(from, from + PRODUCTIVE_SHOWN).map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.name}</th>
              <td title={r.appliancesHover}>{r.appliances}</td>
              <td title={r.wattsHover}>{r.watts}</td>
              <td>{r.hours}</td>
              <td>{r.window}</td>
              <td title={r.source ?? undefined}>
                <TagChip tag={r.tag} hover={r.source ?? undefined} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <Pager at={from} size={PRODUCTIVE_SHOWN} total={rows.length} set={setFrom} label={`The productive uses, ${PRODUCTIVE_SHOWN} at a time`} />
    </>
  );
}

function PublicClass({ d, runId }: { d: DemandClasses; runId: string }) {
  const p = d.public;
  if (!p.held) return <p data-testid="classes-unheld">{p.note ?? "This run keeps no public facilities."}</p>;
  return (
    <>
      <p className="note" data-testid="classes-public-line">
        {p.line} Each facility's own day, with its basis and source: <a href={pageHash("demand", "public-and-critical-loads", runId)}>Public and critical loads</a>.
      </p>
      <KindsTable kinds={p.kinds} />
    </>
  );
}

function LevelAppliances({ level }: { level: ClassLevel }) {
  return (
    <table className="classes-table" data-testid="classes-appliances">
      <thead>
        <tr>
          <th scope="col">Appliance</th>
          <th scope="col">Units</th>
          <th scope="col">Watts</th>
          <th scope="col">Hours a day</th>
          <th scope="col">Months</th>
        </tr>
      </thead>
      <tbody>
        {level.appliances.map((a, i) => {
          const hours = hoursText(a.hours_day);
          return (
            <tr key={`${a.appliance}-${i}`}>
              <th scope="row">{a.appliance}</th>
              <td>{a.units ?? "–"}</td>
              <td>{a.rated_w === null ? "–" : fmt(a.rated_w, 0)}</td>
              <td title={hours.hover}>{hours.text}</td>
              <td>{monthsText(a.months)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** F3: each kind of public building's kWh a day and its day, where its hourly shape comes from, and
 * each listed facility's kWh a day with its basis and source: one row a kind, its day a small line
 * beside it, and the facilities five at a time, so the tab keeps one screen. */
export function PublicKinds({ runId }: { runId: string | null }) {
  const [year, setYear] = useState(5);
  const [retry, setRetry] = useState(0);
  const state = useDemandClasses(runId, year, retry);
  if (!runId) return null;
  if (!state || "error" in state) return <Waiting state={state} what="each kind of public building" retry={() => setRetry((n) => n + 1)} />;
  const p = state.data.public;
  if (!p.held) return null;
  return (
    <Block
      title={`Each kind of public building, year ${state.data.year}`}
      aside={<YearSwitch years={state.data.days_held_for ?? []} year={year} setYear={setYear} id="public-kinds-year" />}
      how={
        <>
          {p.energy_note && <p>{p.energy_note}</p>}
          {p.facilities_note && <p>{p.facilities_note}</p>}
        </>
      }
    >
      <p className="note" data-testid="public-line">
        {p.line}
      </p>
      <KindsTable kinds={p.kinds} />
      {p.kinds.some((k) => k.shapes.some((x) => usesRamp(x.shape_source.profile))) && <RampCitations id="public-ramp-cites" />}
      {p.facilities.length > 0 && <Facilities data={state.data} />}
    </Block>
  );
}

function KindsTable({ kinds }: { kinds: PublicKind[] }) {
  return (
    <table className="classes-table" data-testid="public-kinds">
      <thead>
        <tr>
          <th scope="col">Kind</th>
          <th scope="col">kWh a day</th>
          <th scope="col">The day</th>
          <th scope="col">Where its hourly shape comes from</th>
        </tr>
      </thead>
      <tbody>
        {kinds.map((k) => (
          <KindRow key={k.kind} k={k} />
        ))}
      </tbody>
    </table>
  );
}

/** A day's shape in a line, scaled to its own peak, the peak hour on its hover. */
function DayLine({ day, label }: { day: number[]; label: string }) {
  const top = Math.max(...day, 0);
  const peak = day.indexOf(top);
  const pts = day.map((v, h) => `${(h / 23) * 198 + 1},${top > 0 ? 23 - (v / top) * 21 : 23}`).join(" ");
  const said = `${label}: highest at ${String(peak).padStart(2, "0")}:00, ${fmt(top, 3)} kW`;
  return (
    <svg className="day-line" width="200" height="24" viewBox="0 0 200 24" role="img" aria-label={said}>
      <title>{said}</title>
      <polyline points={pts} fill="none" stroke="var(--oi-purple)" strokeWidth="1.5" />
    </svg>
  );
}

function KindRow({ k }: { k: PublicKind }) {
  // a kind's shapes: one line where they say the same, each named where they differ
  const said = [...new Map(k.shapes.map((s) => [shapeWords(s.shape_source, s.name), s])).entries()].filter(([w]) => w !== null);
  return (
    <tr data-testid="public-kind">
      <th scope="row">{kindName(k.kind)}</th>
      <td>{k.kwh_day !== null ? fmt(k.kwh_day, 1) : <span className="muted" title={k.day_note ?? undefined}>not held</span>}</td>
      <td>{k.day_kw ? <DayLine day={k.day_kw} label={kindName(k.kind)} /> : <span className="muted">{k.day_note ? "not held" : "–"}</span>}</td>
      <td>
        {said.map(([w, s]) => (
          <span key={s.name} className="public-shape" data-testid="public-shape" title={[s.shape_source.words, s.shape_source.source].filter(Boolean).join(". ")}>
            {w}
            {said.length > 1 && ` (${s.name})`} <TagChip tag={tagOf(s.shape_source.tag)} />
          </span>
        ))}
      </td>
    </tr>
  );
}

const FACILITIES_SHOWN = 5;

function Facilities({ data }: { data: DemandClasses }) {
  const [from, setFrom] = useState(0);
  const rows = data.public.facilities;
  return (
    <>
      <table className="classes-table public-facilities" data-testid="public-facilities">
        <thead>
          <tr>
            <th scope="col">Facility</th>
            <th scope="col">kWh a day</th>
            <th scope="col">Basis</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(from, from + FACILITIES_SHOWN).map((f, i) => (
            <tr key={f.id ?? i}>
              <th scope="row">{f.name ?? (f.kind ? kindName(f.kind) : "A public building")}</th>
              <td>
                {f.kwh_day === null ? "–" : fmt(f.kwh_day, 1)} <TagChip tag={tagOf(f.tag)} />
              </td>
              <td title={f.basis ?? undefined}>{f.basis ?? "not held"}</td>
              <td title={f.source ?? undefined}>{sourceName(f.source) ?? "not held"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Pager at={from} size={FACILITIES_SHOWN} total={rows.length} set={setFrom} label={`The public facilities, ${FACILITIES_SHOWN} at a time`} />
    </>
  );
}

/** True where a shape is a RAMP archetype's, not block 3's placeholder day or an assumed schedule. */
export function usesRamp(profile: string | null | undefined): boolean {
  const p = profile ?? "";
  return p !== "" && !p.startsWith("placeholder:") && !p.startsWith("REopt:");
}

// the public kinds in the page's own order (schools, health, administration, places of worship,
// markets, water), then any other kind the run names
function byKind(a: string, b: string): number {
  const order = Object.keys(PUBLIC_KIND);
  const ia = order.indexOf(a) < 0 ? order.length : order.indexOf(a);
  const ib = order.indexOf(b) < 0 ? order.length : order.indexOf(b);
  return ia - ib || a.localeCompare(b);
}

// a kind's colour, lighter for each further facility of the same kind, so the areas tell apart
function shade(color: string, i: number): string {
  if (i === 0) return color;
  const share = Math.max(35, 100 - 20 * i);
  return `color-mix(in srgb, var(${color}) ${share}%, var(--panel))`;
}

// a kind's unlisted buildings, as the title says them inside its sentence ("administration
// buildings not listed draw 23% of it")
const NOT_LISTED: Record<string, string> = {
  school: "school buildings",
  health: "health buildings",
  admin: "administration buildings",
  religious: "places of worship",
  market: "market buildings",
  water: "water points",
};
export const notListedWords = (kind: string): string => NOT_LISTED[kind] ?? `${kindName(kind).toLowerCase()} buildings`;
// each stack's areas of unlisted buildings, by series, with their words for the title
const UNLISTED = new WeakMap<Series, string>();

/** Each public building's average day, stacked: every listed or pinned facility's own day, then
 * each kind's other buildings, counted but not listed, as one area. The areas add up to the kinds'
 * stored days. Null where the run holds no facility's own day. */
export function facilityStack(p: DemandClasses["public"]): Series[] | null {
  const own = p.facilities.filter((f) => Array.isArray(f.day_kw) && f.day_kw.length === 24);
  if (!own.length) return null;
  // only a whole stack: every kind with a load holds its day and the rest beside its listed
  // facilities, so the areas add up to the kinds' days. A run that keeps no kind's day for the
  // year (its others not given) draws the day by kind instead, never part of the load
  if (!p.kinds.length || p.kinds.some((k) => !Array.isArray(k.day_kw) || !k.others)) return null;
  const kinds = [...new Set([...p.kinds.map((k) => k.kind), ...own.map((f) => f.kind ?? "other")])].sort(byKind);
  const out: Series[] = [];
  for (const kind of kinds) {
    const look = kindOf(kind);
    own
      .filter((f) => (f.kind ?? "other") === kind)
      .forEach((f, i) => out.push({ label: f.name ?? kindName(kind), values: f.day_kw as number[], color: shade(look.color, i), ...(i % 2 === 1 || look.hatch ? { hatch: true } : {}) }));
    const rest = p.kinds.find((k) => k.kind === kind)?.others;
    if (rest && rest.kwh_day > 0.0005 && rest.day_kw.length === 24) {
      const area: Series = { label: `Other ${kindName(kind).toLowerCase()}, not listed`, values: rest.day_kw, color: shade(look.color, 3), hatch: true };
      UNLISTED.set(area, notListedWords(kind));
      out.push(area);
    }
  }
  return out;
}

/** The stack's finding: the public buildings' peak, its hour, and the building that draws most of it. */
export function facilityStackTitle(series: Series[]): string {
  const total = Array.from({ length: 24 }, (_, h) => series.reduce((a, s) => a + (s.values[h] ?? 0), 0));
  const peak = Math.max(...total);
  if (!(peak > 0)) return "Each public building over the day";
  const hour = total.indexOf(peak);
  const top = series.reduce((a, b) => ((b.values[hour] ?? 0) > (a.values[hour] ?? 0) ? b : a));
  const share = Math.round(((top.values[hour] ?? 0) / peak) * 100);
  const at = `The public buildings peak at ${fmt(peak, peak < 10 ? 2 : 1)} kW at ${clock(hour)}`;
  const group = UNLISTED.get(top);
  if (group) return share >= 100 ? `${at}; all of it from ${group} not listed` : `${at}; ${group} not listed draw ${share}% of it`;
  return share >= 100 ? `${at}, all of it at ${top.label}` : `${at}, ${top.label} ${share}% of it`;
}

/** Public buildings over the day: each facility's own day stacked where the run's answer holds it,
 * else what the page drew before (`fallback`: the stored facility loads, or the day by kind). */
export function PublicBuildingsDay({ runId, fallback }: { runId: string | null; fallback: ReactNode }) {
  const state = useDemandClasses(runId, 5);
  const p = state && "data" in state ? state.data.public : null;
  const series = p?.held ? facilityStack(p) : null;
  if (!series || !p) return <>{fallback}</>;
  const basis = p.facilities.find((f) => f.day_basis)?.day_basis;
  return (
    <div data-testid="public-facility-stack">
      <LineChart title={facilityStackTitle(series)} x={HOURS} series={series} unit="kW" area digits={2} />
      <p className="note" data-testid="public-facility-stack-note">
        Each listed facility&apos;s day is {basis ?? "its stored daily energy on its kind's hourly shape"}; each kind&apos;s other buildings, counted but not listed, are one area. Together they make each kind&apos;s stored day, the same every year.
      </p>
    </div>
  );
}

