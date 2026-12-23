// The Study options board's view rows: lines the pages and the report draw from what every run
// already computes. Turning one on or off starts no run and changes no stored output, so the choice
// is this browser's, kept like the board's open section, and every page that draws a view line
// redraws in the same render. The report gets the rows that are on as its `view` query
// (gisele.api.report.views_of) once they leave the defaults.

import { useSyncExternalStore } from "react";

export type ViewId = "range" | "regulator" | "local";

// the regulated tariff line is on (a display of a computed value, under the standing rule on
// switches), the verdict's P10 to P90 band off, money in local currency off
export const VIEW_DEFAULTS: Readonly<Record<ViewId, boolean>> = { range: false, regulator: true, local: false };

const KEY = "gisele.views";
const listeners = new Set<() => void>();
let state: Record<ViewId, boolean> = load();

function load(): Record<ViewId, boolean> {
  const out = { ...VIEW_DEFAULTS };
  try {
    const kept = JSON.parse(globalThis.localStorage.getItem(KEY) ?? "{}") as Record<string, unknown>;
    for (const id of Object.keys(out) as ViewId[]) if (typeof kept[id] === "boolean") out[id] = kept[id] as boolean;
  } catch {
    // storage may be blocked (a private window) or hold something else: the defaults
  }
  return out;
}

export function setView(id: ViewId, on: boolean): void {
  state = { ...state, [id]: on };
  try {
    globalThis.localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    // storage may be blocked: the choice holds for this page's life
  }
  for (const f of listeners) f();
}

function subscribe(f: () => void): () => void {
  listeners.add(f);
  return () => listeners.delete(f);
}

/** The view rows, on or off, redrawn wherever they change. */
export function useViews(): Readonly<Record<ViewId, boolean>> {
  return useSyncExternalStore(subscribe, () => state, () => state);
}

/** The report's `view` query: the rows on, comma separated ("" for none), or undefined at
 * the defaults, so a default request keeps its old address and the server draws its own
 * defaults (gisele.api.report.DEFAULT_VIEWS, the same rows). */
export function viewQuery(v: Readonly<Record<ViewId, boolean>> = state): string | undefined {
  const ids = Object.keys(v) as ViewId[];
  if (ids.every((k) => v[k] === VIEW_DEFAULTS[k])) return undefined;
  return ids.filter((k) => v[k]).join(",");
}

/** Back to the defaults (tests, and a cleared browser). */
export function resetViews(): void {
  state = { ...VIEW_DEFAULTS };
  try {
    globalThis.localStorage.removeItem(KEY);
  } catch {
    // nothing kept to remove
  }
  for (const f of listeners) f();
}
