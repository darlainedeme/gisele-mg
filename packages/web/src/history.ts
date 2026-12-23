// How this place has changed: one request per run, shared by the page and the prefetch that starts
// once the run's pages have landed, so the page is usually ready when it opens. The run is never
// slower for it: it is not a step of the run, and the prefetch waits for the pages.

import { useEffect, useState } from "react";
import { api } from "./api";
import type { History } from "./types";

const pending = new Map<string, Promise<History>>();

/** A run's history once its request has landed, for the narrative block of Context's Growth, Night
 * lights and People; null until then, or for no run. It asks nothing new: it waits on the request
 * the page or the prefetch started. */
export function useHistoryFor(runId: string | null): History | null {
  const [h, setH] = useState<History | null>(null);
  useEffect(() => {
    setH(null);
    if (!runId) return;
    let live = true;
    loadHistory(runId)
      .then((x) => live && setH(x))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [runId]);
  return h;
}

export function loadHistory(runId: string): Promise<History> {
  let p = pending.get(runId);
  if (!p) {
    p = api.history(runId);
    // a failure is not kept, so the page can ask again
    p.catch(() => pending.delete(runId));
    pending.set(runId, p);
  }
  return p;
}

/** Colours for the first-lit year (a sequential scale, oldest darkest), grey for never. */
export const NEVER_LIT: [number, number, number] = [153, 153, 153];

export function yearColor(year: number | null, first: number, last: number): [number, number, number] {
  if (year === null) return NEVER_LIT;
  const t = last > first ? (year - first) / (last - first) : 0;
  // from deep blue (lit early) to light orange (lit late), the palette's blue and orange
  const a: [number, number, number] = [0, 70, 130];
  const b: [number, number, number] = [240, 190, 90];
  return [0, 1, 2].map((i) => Math.round(a[i] + (b[i] - a[i]) * t)) as [number, number, number];
}
