// The continuation run takes the PV job's 1st plot through blocks 5 to 8 by parameters those blocks already read:
// the power house as a placed point, block 5's area per kWp from the fitted fence, and the civil works as the
// catalogue's plus the plot's site works. The blocks word a placed point and an edit as the user's ("moved by the
// user", "entered by the user as a what-if"), and their code stays as it is, so a run with the switch off keeps
// every key and byte. The tool made those moves, not the user, so the pages read the continuation's mark
// (`pv_siting.from_run`) and show them as the PV siting's. The same rules as the API's (gisele.api.pv_labels),
// tested on the same strings; the stored outputs keep the blocks' own words.

import type { RunParams } from "./types";

export const FROM_RUN = "pv_siting.from_run";
export const PLOT = "pv_siting.plot";
export const PLACED = "placed on the PV plot";
export const WORKS = "site works of the PV plot";
export const FENCED = "fitted fence of the PV plot";
export const SQUARE = "from a square of the plot's area";
// the tool's values, computed from mapped open data at placeholder rates: a proxy (P), not
// the user's what-if (U)
const TAG = "proxy";
const RESOLVED = "the PV siting";
export const HOW_PV = "placed_on_pv_plot";
const HOW_PLACED = "placed_by_user";

// the blocks' own words for a placed point, each with the continuation's
const MOVED = "moved by the user";
const POINT_NOTE =
  "a point the user placed, not one of the plot finder's plots: block 5's land checks are for its plots, so the field plan checks this one";
const PV_POINT_NOTE =
  "the PV siting's 1st plot, not one of the plot finder's plots: block 5's land checks are for its plots, so the field plan checks this one";
const UNPRICED =
  "the power house is not on one of block 5's plots (placed by the user, or the load centre): its access is not priced";
const PV_UNPRICED =
  "the power house is on the PV plot, not one of block 5's plots: its track is in the plot's site works, on the civil works line";
// why block 7 weighs no other plot
const NOT_WEIGHED = "the user placed the power house";
const PV_NOT_WEIGHED = "the PV siting placed the power house on its 1st plot";
// the continuation's two edits as the core words them (an earlier continuation wrote "its site
// works"; a later one's note gives the catalogue's civil works and the
// plot's works it adds)
const WHAT_IF =
  /(?:a user edit; )?entered by the user as a what-if \(the PV siting's plot ([A-Za-z0-9]+) \(run ([A-Za-z0-9_]+)\): (its site works|fitted fence over kWp|the catalogue's civil works USD ([0-9.]+) plus its site works USD ([0-9.]+))\)/g;
export const CATALOGUE = "the catalogue's civil works";
const usd0 = (s: string) => Math.round(Number(s)).toLocaleString("en-US");

// the steps whose outputs carry those words on a continuation (and the pick's map layer)
const STEPS = ["block5", "block5_pick", "block7_plots", "block7_route", "grid_route", "block8"];
const LAYERS = ["block5_pick/points"];

/** The run whose PV plots a continuation takes, and the plot; null for any other run. */
export function pvMark(params?: Partial<RunParams> | null): { fromRun: string; plot: string } | null {
  const a = params?.assumptions;
  if (!a || !(FROM_RUN in a)) return null;
  return { fromRun: String(a[FROM_RUN]), plot: String(a[PLOT] ?? "") };
}

/** One string in the PV siting's words (on a continuation only). */
export function pvText(s: string): string {
  if (s === MOVED) return PLACED;
  if (s === NOT_WEIGHED) return PV_NOT_WEIGHED;
  return s
    .split(POINT_NOTE)
    .join(PV_POINT_NOTE)
    .split(UNPRICED)
    .join(PV_UNPRICED)
    .replace(WHAT_IF, (_m, plot: string, run: string, what: string, catalogue?: string, works?: string) =>
      what === "its site works"
        ? `${WORKS}, plot ${plot} of run ${run}`
        : catalogue !== undefined && works !== undefined
          ? `${CATALOGUE} (USD ${usd0(catalogue)}) plus the ${WORKS} (USD ${usd0(works)}), plot ${plot} of run ${run}`
          : `${FENCED} over its kWp, plot ${plot} of run ${run}`,
    );
}

type Rec = Record<string, unknown>;

function walk(o: unknown): unknown {
  if (typeof o === "string") return pvText(o);
  if (Array.isArray(o)) return o.map(walk);
  if (o === null || typeof o !== "object") return o;
  const src = o as Rec;
  const out: Rec = {};
  let changed = false;
  for (const [k, v] of Object.entries(src)) {
    const w = walk(v);
    if (typeof v === "string" && w !== v) changed = true;
    out[k] = w;
  }
  if (changed && out.tag === "user") out.tag = TAG;
  if (changed && out.resolved_from === "user edit") out.resolved_from = RESOLVED;
  if (out.how === HOW_PLACED) out.how = HOW_PV;
  const uc = out.unit_cost as Rec | undefined;
  const amount = out.amount_usd as Rec | undefined;
  if (out.line === "civil_works" && uc?.tag === TAG && amount && amount.tag === "user") out.amount_usd = { ...amount, tag: TAG };
  if (out.line === "fencing" && typeof out.item === "string" && !out.item.includes(SQUARE)) out.item = `${out.item}, ${SQUARE}`;
  return out;
}

/** A step's output or layer in the PV siting's words: a copy. */
export function pvOutput<T>(o: T): T {
  return walk(o) as T;
}

/** The pages' outputs: on a continuation, the steps of this very run that carry the user's
 * words in the PV siting's (`current` says which came from it); any other run's as they are. */
export function pvMarked<T extends Record<string, unknown>>(
  blocks: T,
  params: Partial<RunParams> | null | undefined,
  current: (name: string) => boolean,
): T {
  if (pvMark(params) === null) return blocks;
  const out: Record<string, unknown> = { ...blocks };
  for (const name of STEPS) if (out[name] !== undefined && current(name)) out[name] = pvOutput(out[name]);
  return out as T;
}

/** The pick's map layer likewise (the Results map's tip names the power house's source). */
export function pvMarkedLayers<T>(
  layers: Record<string, T>,
  params: Partial<RunParams> | null | undefined,
  current: (key: string) => boolean,
): Record<string, T> {
  if (pvMark(params) === null) return layers;
  const out = { ...layers };
  for (const key of LAYERS) if (out[key] !== undefined && current(key)) out[key] = pvOutput(out[key]);
  return out;
}
