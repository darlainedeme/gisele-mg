// One "Run with changes" button. Every edit a reader makes on a
// page (a tariff, a switch, a flow, a moved power house) is held as a pending change. The top bar's
// button lists them, says what they re-run and roughly how long, and starts one run with all of
// them. Pure, so the study, the button and their tests share it.

import type { MainPage } from "./pagedefs";
import type { GraphExport, RunParams } from "./types";

/** An edit held for the next run. */
export interface PendingChange {
  // one per control: a later change of the same control replaces the earlier one
  id: string;
  // what the reader sees in the button's list
  label: string;
  // the page it was made on
  page: MainPage;
  // the run graph's keys it changes ("run.offer", "block8.opex_split"), for what it re-runs
  keys: string[];
  // the change, on top of the run's parameters and every change held before it
  apply: (p: Partial<RunParams>) => Partial<RunParams>;
  // the author whose site edits the run takes (Edit the twin), when the change is theirs
  who?: string;
  // the value the control holds, so it can show the held choice before the run
  value?: unknown;
}

/** The value a control holds for the next run, if it holds one. */
export function heldValue(pending: PendingChange[] | undefined, id: string): unknown {
  return pending?.find((c) => c.id === id)?.value;
}

/** The list with `c` in it: last, and in place of an earlier change of the same control. */
export function withChange(list: PendingChange[], c: PendingChange): PendingChange[] {
  return [...list.filter((x) => x.id !== c.id), c];
}

/** Every held change as run parameters, each applied on top of the ones before it, so two
 * changes to the same dictionary (two assumptions, two pinned homes) both hold. */
export function combine(base: Partial<RunParams>, pending: PendingChange[]): Partial<RunParams> {
  let p: Partial<RunParams> = { ...base };
  const out: Partial<RunParams> = {};
  for (const c of pending) {
    const d = c.apply(p);
    p = { ...p, ...d };
    Object.assign(out, d);
  }
  return out;
}

/** The author whose site edits the run takes: the last change that names one. */
export function whoOf(pending: PendingChange[]): string | undefined {
  for (let i = pending.length - 1; i >= 0; i--) if (pending[i].who) return pending[i].who;
  return undefined;
}

/** How long the steps a change re-runs took in the run on screen, along the longest chain of
 * steps that wait for one another; null when the run holds none of their times. */
export function estimateMs(
  g: Pick<GraphExport, "nodes">,
  steps: string[],
  blocks: { block: string; duration_ms: number | null }[],
): number | null {
  const dur = new Map<string, number>();
  for (const b of blocks) {
    if (b.duration_ms === null) continue;
    const id = b.block.split("@")[0];
    dur.set(id, Math.max(dur.get(id) ?? 0, b.duration_ms));
  }
  if (!steps.some((s) => dur.has(s))) return null;
  const inSet = new Set(steps);
  const after = new Map(g.nodes.map((n) => [n.id, n.after]));
  const memo = new Map<string, number>();
  const chain = (id: string): number => {
    const seen = memo.get(id);
    if (seen !== undefined) return seen;
    memo.set(id, 0); // a cycle, which the graph never has, counts once
    const before = (after.get(id) ?? []).filter((a) => inSet.has(a)).map(chain);
    const total = (dur.get(id) ?? 0) + Math.max(0, ...before);
    memo.set(id, total);
    return total;
  };
  return Math.max(0, ...steps.map(chain));
}

/** "under a minute", "about 1 minute", "about 12 minutes". */
export function inMinutes(ms: number | null): string | null {
  if (ms === null) return null;
  const min = Math.round(ms / 60_000);
  if (min < 1) return "under a minute";
  return `about ${min} ${min === 1 ? "minute" : "minutes"}`;
}

/** The keys of a dictionary of edits (the run's assumptions) whose value a change sets
 * differently, added or removed: what the change itself re-runs, not what it carries. */
export function changedKeys(before: Record<string, unknown> | undefined, after: Record<string, unknown> | undefined): string[] {
  const a = before ?? {};
  const b = after ?? {};
  return [...new Set([...Object.keys(a), ...Object.keys(b)])].filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k])).sort();
}

/** The parameters of a run started from a stored run: everything the stored run had (its edits,
 * pins, mode) with the changes on top, so a new run never drops what the user set before. And
 * never fresh nor a field return, whatever the stored run was: a held change on a
 * fresh run would otherwise recompute everything, and one on a field return would
 * call the new run a field return. */
export function rerunParams(
  stored: Partial<RunParams> | undefined,
  changes: Partial<RunParams>,
): Partial<RunParams> & { fresh: false; field_of: null } {
  const { lens: _old, loop_rerun: _rerun, ...base } = stored ?? ({} as Partial<RunParams>);
  void _old;
  void _rerun;
  return {
    ...base,
    as_of_year: base.as_of_year ?? null,
    offer: base.offer ?? null,
    bundles: base.bundles ?? ["central"],
    overrides: base.overrides ?? {},
    pinned: base.pinned ?? {},
    ...changes,
    fresh: false,
    field_of: null,
  };
}
