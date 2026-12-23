// Community, Public facilities ("public facilities: people per facility, nearest ones
// outside"): the run's own answer, `GET /api/runs/{id}/community/facilities`, read as it is. The
// people per school, health unit and clinic, and the nearest of each mapped outside the outline
// among the facilities the run saved around it, each with its source. Nothing is computed here.

import { useEffect, useState } from "react";
import { api } from "../api";
import { fmt } from "../components/Num";
import { lookup } from "../lexicon";

type Rec = Record<string, unknown>;
const rec = (x: unknown): Rec => (x && typeof x === "object" && !Array.isArray(x) ? (x as Rec) : {});
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const str = (x: unknown): string | null => (typeof x === "string" && x.trim() ? x : null);

/** The run's answer, read while `on`; null while it is read, or where the run has none. */
export function useCommunityFacilities(runId: string | null, on: boolean): Rec | null {
  const [got, setGot] = useState<{ runId: string; data: Rec | null } | null>(null);
  useEffect(() => {
    if (!on || !runId || got?.runId === runId) return;
    let live = true;
    api
      .communityFacilities(runId)
      .then((d) => live && setGot({ runId, data: d }))
      .catch(() => live && setGot({ runId, data: null }));
    return () => {
      live = false;
    };
  }, [on, runId, got?.runId]);
  return got?.runId === runId ? got.data : null;
}

/** A kind's mapped count and its people per facility, as the run gives them. */
export function ratioOf(answer: Rec | null, kind: "school" | "health" | "clinic"): { count: number | null; perFacility: number | null } {
  const f = rec(rec(rec(answer).facilities)[kind]);
  return { count: num(rec(f.mapped_facilities).value), perFacility: num(rec(f.people_per_facility).value) };
}

// the nearest of each kind outside the outline, in the order a reader asks for them
const NEAREST: [group: "nearest" | "nearest_larger", kind: string, words: string][] = [
  ["nearest", "school", "School"],
  ["nearest_larger", "school", "Secondary school or higher"],
  ["nearest", "health", "Health unit"],
  ["nearest", "clinic", "Clinic or health centre"],
  ["nearest_larger", "health", "Hospital"],
];

/** A facility's source in a reader's words: the lexicon's name, never a dataset's code. */
export function sourceWords(src: Rec): string | null {
  const dataset = str(src.dataset);
  const name = str(src.name);
  const reader = (dataset && lookup(dataset)?.reader) || (name && lookup(name.split("@")[0])?.reader) || null;
  const plain = reader ?? (name && !/[@_]|^[a-z0-9-]+$/.test(name) ? name : null);
  const year = str(src.vintage) ?? str(src.edition);
  return plain ? `${plain}${year ? `, ${year.slice(0, 4)}` : ""}` : null;
}

/** A distance in a reader's words: metres under a kilometre. */
export const distanceWords = (km: number): string => (km < 1 ? `${fmt(Math.round(km * 1000), 0)} m` : `${fmt(km, km < 10 ? 1 : 0)} km`);

export interface NearestRow {
  label: string;
  text: string;
  hover: string | null;
  /** a facility the run found around the outline */
  found: boolean;
  /** none found, and the text is the route's own sentence for what it searched */
  said: boolean;
}

/** The nearest outside the outline, one row a kind; null where the run's answer has none. */
export function nearestRows(answer: Rec | null): NearestRow[] | null {
  const out = rec(rec(answer).outside);
  if (out.status !== "available") return null;
  return NEAREST.map(([group, kind, label]) => {
    const f = rec(rec(out[group])[kind]);
    const km = num(f.distance_km);
    // where the run's ring holds none, the route's own words for what it searched
    const empty = str(rec(out[group === "nearest" ? "not_found" : "not_found_larger"])[kind]);
    if (km === null) return { label, text: empty ?? "none mapped around the site", hover: null, found: false, said: empty !== null };
    const name = str(f.name);
    const src = sourceWords(rec(f.source));
    return {
      label,
      text: `${distanceWords(km)} outside${name ? `, ${name}` : ""}`,
      hover: [src ? `Source: ${src}.` : null, str(out.basis) ? `A ${str(out.basis)}.` : null].filter(Boolean).join(" ") || null,
      found: true,
      said: false,
    };
  });
}

/** The nearest facilities outside the outline: a row for each kind found, with its distance and
 * name, and the route's own sentence for each kind it found none of, together in the note under
 * them (each sentence names its kind, so a label beside it would only repeat it). */
export function NearestOutside({ answer }: { answer: Rec | null }) {
  const rows = nearestRows(answer);
  if (!rows) return null;
  const listed = rows.filter((r) => !r.said);
  const said = rows.filter((r) => r.said);
  const none = rows.every((r) => !r.found);
  return (
    <div data-testid="nearest-outside">
      {listed.length > 0 && (
        <div className="kv">
          {listed.map((r) => (
            <div key={r.label} className="row" title={r.hover ?? undefined}>
              <span>{r.label}</span>
              <span>{r.text}</span>
            </div>
          ))}
        </div>
      )}
      <p className="note">
        {said.length > 0 && <span data-testid="nearest-none">{said.map((r) => r.text).join(" ")} </span>}
        {none
          ? "The run keeps facilities only near the outline, so a farther one may still be the one people use."
          : "The nearest of each kind among the facilities the run keeps near the outline, in a straight line from its edge; a farther one may still be the one people use."}
      </p>
    </div>
  );
}
