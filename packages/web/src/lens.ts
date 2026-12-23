// The lens as a view of one run. The page shows one lens at a time by projecting the run's outputs
// onto plain names, so the switch is display only, with no request and no recompute.

import type { BlockStatus, Lens, RunStatus } from "./types";

export const LENSES: Lens[] = ["planner", "investor"];
export const DEFAULT_LENS: Lens = "planner";
const KEY = "gisele.lens";

export const LENS_LABEL: Record<Lens, string> = {
  planner: "planner",
  investor: "investor",
};

export const LENS_NOTE: Record<Lens, string> = {
  planner:
    "the planner discounts at the country's social rate, the public operating model leads and the connection cost cap is off",
  investor:
    "the investor discounts at the country's cost of capital, a local private developer leads and the connection cost cap is on",
};

function isLens(x: unknown): x is Lens {
  return x === "planner" || x === "investor";
}

/** The lens this browser shows by default: the one it last chose, the planner at first. */
export function storedLens(): Lens {
  try {
    const v = globalThis.localStorage.getItem(KEY);
    return isLens(v) ? v : DEFAULT_LENS;
  } catch {
    return DEFAULT_LENS;
  }
}

export function storeLens(lens: Lens): void {
  try {
    globalThis.localStorage.setItem(KEY, lens);
  } catch {
    // a private window or blocked storage: the choice lasts for this page only
  }
}

/** A stored name's step and lens: `block6@planner` is block6 on the planner's branch. */
// a step's rows in these states have landed (its output is there to read)
export const FINISHED = new Set(["done", "cached"]);

export function splitBranch(name: string): [string, Lens | null] {
  const i = name.indexOf("@");
  if (i < 0) return [name, null];
  const lens = name.slice(i + 1);
  return [name.slice(0, i), isLens(lens) ? lens : null];
}

/** The lenses a run holds: both on a run with branches, the one a run saved before them was run
 * with (its default the investor's). */
export function runLenses(status: RunStatus | null | undefined): Lens[] {
  if (!status) return LENSES;
  if (status.lenses && status.lenses.length) return status.lenses.filter(isLens);
  if (status.blocks.some((b) => b.block.includes("@"))) return LENSES;
  const old = status.run.params.lens;
  return [old === "public" ? "planner" : "investor"];
}

/** The lens the page shows: the chosen one when the run holds it, else the run's own. */
export function shownLens(status: RunStatus | null | undefined, chosen: Lens): Lens {
  const held = runLenses(status);
  return held.includes(chosen) ? chosen : held[0] ?? chosen;
}

/** A stored key (`block6@planner`, `block6@planner/losses`, `block3`) as the lens sees
 * it (`block6`, `block6/losses`, `block3`), or null when it belongs to the other lens. */
export function projectKey(key: string, lens: Lens): string | null {
  const slash = key.indexOf("/");
  const head = slash < 0 ? key : key.slice(0, slash);
  const rest = slash < 0 ? "" : key.slice(slash);
  const [step, on] = splitBranch(head);
  if (on !== null && on !== lens) return null;
  return step + rest;
}

/** A store keyed by stored names, as the lens sees it. Where a plain name and a branch
 * meet (an older run's output still on screen while the new run lands), the entry of
 * `current` wins, then the branch. */
export function project<T>(
  raw: Record<string, T>,
  lens: Lens,
  runOf?: (key: string) => string | undefined,
  current?: string | null,
): Record<string, T> {
  const out: Record<string, T> = {};
  const from: Record<string, string> = {};
  for (const [key, value] of Object.entries(raw)) {
    const k = projectKey(key, lens);
    if (k === null) continue;
    const prev = from[k];
    if (prev !== undefined) {
      const prevNow = runOf !== undefined && current != null && runOf(prev) === current;
      const thisNow = runOf !== undefined && current != null && runOf(key) === current;
      if (prevNow && !thisNow) continue;
      if (prevNow === thisNow && !key.includes("@")) continue;
    }
    out[k] = value;
    from[k] = key;
  }
  return out;
}

/** The run's step rows as the lens sees them, under plain names. */
export function projectRows(rows: BlockStatus[], lens: Lens): BlockStatus[] {
  const out: BlockStatus[] = [];
  for (const b of rows) {
    const k = projectKey(b.block, lens);
    if (k !== null) out.push(k === b.block ? b : { ...b, block: k });
  }
  return out;
}

/** The stored name of a step under a lens: its branch where the run has one, its plain
 * name for a shared step or a run saved before the branches. */
export function branchName(step: string, lens: Lens, status: RunStatus | null | undefined): string {
  const name = `${step}@${lens}`;
  return status?.blocks.some((b) => b.block === name) ? name : step;
}
