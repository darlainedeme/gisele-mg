// Study options' changes held for the next run: the same on the Study options page and where a page
// draws its switches in place. A change starts nothing: it is held, the line says what it would
// re-run (read from the run graph), and one press starts one run with every change held, as the
// Assumptions drawer's edits do.

import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { runGraph } from "../runGraph";
import {
  CAP_USD,
  SWITCHES,
  choiceLabel,
  everyoneYear,
  inWords,
  pagesOf,
  rerunsOf,
  type OptContext,
  type OptValue,
  type WiredSwitch,
} from "../options";
import type { Study } from "../study";
import type { MainPage } from "../pagedefs";
import { combine } from "../pending";
import type { AssumptionRow, GraphExport, RunParams, Tag } from "../types";

// the run graph, fetched once for every page that draws switches and the top bar's button
const graph = runGraph;

export interface Held {
  runId: string | null;
  row: (key: string) => AssumptionRow | undefined;
  valueOf: (s: WiredSwitch) => OptValue;
  isHeld: (s: WiredSwitch) => boolean;
  set: (s: WiredSwitch, v: OptValue) => void;
  // the connection cost cap's amount, an edit of its own beside the cap's switch
  capNow: number | null;
  capShown: number | null;
  setCap: (usd: number) => void;
  count: number;
  changes: Partial<RunParams>;
  reruns: string[];
  discard: () => void;
}

/** The tag of a switch's rule where it names its source: its Assumptions row's, or, while a change
 * is held, a what-if of the user's (U) unless it goes back to the row's default (D). The default
 * is read through the switch, so a switch over a number compares on or off with on or off. */
export function sourceTag(held: Pick<Held, "row" | "isHeld" | "valueOf">, s: WiredSwitch): Tag | undefined {
  if (!s.source) return undefined;
  const row = held.row(s.source.key);
  if (held.isHeld(s)) {
    const atDefault = s.read({ params: {}, value: (k) => held.row(k)?.default });
    return held.valueOf(s) === atDefault ? "default" : "user";
  }
  return (row?.tag as Tag | undefined) ?? "default";
}

/** The changes held for `study`'s run, with what they would re-run. */
export function useHeld(study: Study, page: MainPage = "options"): Held {
  const [g, setG] = useState<GraphExport | null>(null);
  const [rows, setRows] = useState<AssumptionRow[]>([]);
  const runId = study.runId;
  const params = useMemo(() => (study.statusAll?.run.params ?? {}) as Partial<RunParams>, [study.statusAll]);

  useEffect(() => {
    graph()
      .then(setG)
      .catch(() => setG(null));
  }, []);
  useEffect(() => {
    if (!runId) return;
    api
      .assumptions(runId, study.lens)
      .then((r) => setRows(r.rows))
      .catch(() => setRows([]));
  }, [runId, study.lens]);

  const row = (k: string) => rows.find((r) => r.key === k);
  const ctx: OptContext = { params, value: (k) => row(k)?.value, defaultOf: (k) => row(k)?.default };
  const current = { ...params, ...combine(params, study.pending ?? []) };
  const connectionControl = (s: WiredSwitch) => s.id === "everyone" || s.id === "connection-share";
  const connectionContextFor = (p: Partial<RunParams>): OptContext => ({ ...ctx, params: p, value: (key) => {
    const raw = p.assumptions?.[key];
    return raw && typeof raw === "object" && "value" in raw ? raw.value : raw ?? row(key)?.default;
  } });
  const connectionContext = connectionContextFor(current);
  const capRow = row(CAP_USD);
  const capNow = typeof capRow?.value === "number" ? capRow.value : null;
  // the switches' and the cap's changes among the study's pending ones
  const mine = (study.pending ?? []).filter((c) => c.id.startsWith(OPT_PREFIX));
  const staged = Object.fromEntries(mine.filter((c) => c.id !== CAP_CHANGE).map((c) => [c.id.slice(OPT_PREFIX.length), c.value as OptValue]));
  const capUsd = (mine.find((c) => c.id === CAP_CHANGE)?.value as number | undefined) ?? null;
  const capHeld = capUsd !== null && capUsd !== capNow;
  const keys = mine.flatMap((c) => c.keys);

  const changes = useMemo(() => combine(params, mine), [params, mine]);
  const named = (s: WiredSwitch, v: OptValue) => {
    const c = s.choices?.find((x) => x.id === v);
    return c ? choiceLabel(c, s.choicesFrom ? row(s.choicesFrom)?.choices : undefined) : String(v);
  };
  const shown = (s: WiredSwitch, v: OptValue) => (typeof v === "boolean" ? `${s.label}: ${v ? "on" : "off"}` : `${s.label}: ${named(s, v)}`);

  return {
    runId,
    row,
    valueOf: (s) => connectionControl(s) ? s.read(connectionContext) : (s.id in staged ? staged[s.id] : s.read(ctx)),
    isHeld: (s) => s.id in staged || (s.id === "cap" && capHeld) || (connectionControl(s) && (study.pending ?? []).some((c) => c.keys.some((k) => s.keys.includes(k)))),
    set: (s, v) => {
      let original = ctx;
      if (connectionControl(s)) {
        const own = (study.pending ?? []).filter((c) => c.keys.length === 1 && s.keys.includes(c.keys[0]));
        for (const c of own) study.unstage(c.id);
        const remaining = (study.pending ?? []).filter((c) => !own.includes(c));
        original = connectionContextFor({ ...params, ...combine(params, remaining) });
      }
      // a switch turned off drops the held changes of the ones that only matter with it: they would
      // re-run for nothing
      if (v === "off" || v === false) for (const d of SWITCHES) if (d.state === "wired" && d.enabledBy === s.id) study.unstage(`${OPT_PREFIX}${d.id}`);
      if (v === s.read(original)) return study.unstage(`${OPT_PREFIX}${s.id}`);
      study.stage({
        id: `${OPT_PREFIX}${s.id}`,
        label: shown(s, v),
        page,
        keys: s.keys,
        value: v,
        apply: (p) => s.apply(v, { params: p, value: (k) => row(k)?.value, defaultOf: (k) => row(k)?.default }),
      });
    },
    capNow,
    capShown: capUsd ?? capNow,
    setCap: (usd) => {
      if (usd === capNow) return study.unstage(CAP_CHANGE);
      study.stage({
        id: CAP_CHANGE,
        label: `The connection cost cap: USD ${usd} a connection`,
        page,
        keys: [CAP_USD],
        value: usd,
        apply: (p) => {
          const assumptions = { ...((p.assumptions ?? {}) as Record<string, unknown>) };
          if (usd === capRow?.default) delete assumptions[CAP_USD];
          else assumptions[CAP_USD] = usd;
          return { assumptions };
        },
      });
    },
    count: mine.length,
    changes,
    reruns: g && keys.length ? pagesOf(g, rerunsOf(g, keys)) : [],
    discard: () => {
      for (const c of mine) study.unstage(c.id);
    },
  };
}

// the held changes' ids: a switch's is this and its id
const OPT_PREFIX = "options.";
const CAP_CHANGE = "options.cap_amount";

/** The line under the switches: what the held changes re-run, and the one press that
 * starts them; `idle` when nothing is held. */
export function HeldBar({ held, idle }: { held: Held; study?: Study; idle: React.ReactNode }) {
  return (
    <div className={`optbar${held.count ? " held" : ""}`} data-testid="optbar">
      {!held.runId ? (
        <span className="note">Open a study to change its options.</span>
      ) : held.count ? (
        <>
          <span>
            {held.count} changed: re-runs {inWords(held.reruns)}, counted on the Run button at the top with every
            other change. Every other step comes back from the cache.
          </span>
          <button className="link" onClick={held.discard}>
            discard
          </button>
        </>
      ) : (
        idle
      )}
    </div>
  );
}

/** The connection cost cap's amount, beside its switch. */
export function CapAmount({ held }: { held: Held }) {
  if (held.capNow === null) return null;
  return (
    <span className="usd">
      USD{" "}
      <input
        type="number"
        min={0}
        step={50}
        value={held.capShown ?? held.capNow}
        disabled={!held.runId}
        aria-label="the connection cost cap, USD per connection"
        onChange={(e) => held.setCap(Number(e.target.value))}
      />
    </span>
  );
}

/** The year every household connects from, beside the who-connects switch, once "Everyone connects"
 * is chosen: each year of the study horizon. */
export function FromYear({ held, sw }: { held: Held; sw: WiredSwitch }) {
  const n = everyoneYear(held.valueOf(sw));
  if (n === null) return null;
  const horizon = Number(held.row?.("block3.horizon_years")?.value ?? 20);
  const years = Array.from({ length: horizon }, (_, i) => i + 1);
  return (
    <span className="usd" data-testid="everyone-from-year">
      from year{" "}
      <select
        value={n}
        disabled={!held.runId}
        aria-label="the year every household connects from"
        onChange={(e) => held.set(sw, `everyone@${Number(e.target.value)}`)}
      >
        {years.map((y) => (
          <option key={y} value={y}>
            {y}
          </option>
        ))}
      </select>
    </span>
  );
}
