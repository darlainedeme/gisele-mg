// The choice is kept per browser, and only v3 needs keeping: a browser that chose v4 before it was
// the default reads v4 as it did.

import { useSyncExternalStore } from "react";

export type Frame = "v3" | "v4";

const KEY = "gisele.frame";

function fromAddress(): Frame | null {
  try {
    const f = new URLSearchParams(window.location.search).get("frame");
    return f === "v4" || f === "v3" ? f : null;
  } catch {
    return null;
  }
}

function stored(): Frame {
  try {
    return localStorage.getItem(KEY) === "v3" ? "v3" : "v4";
  } catch {
    return "v4";
  }
}

function remember(f: Frame): void {
  try {
    if (f === "v3") localStorage.setItem(KEY, "v3");
    else localStorage.removeItem(KEY);
  } catch {
    // a private window: the choice holds for this page only
  }
}

let current: Frame = (() => {
  if (typeof window === "undefined") return "v4";
  const asked = fromAddress();
  if (asked) remember(asked);
  return asked ?? stored();
})();
const listeners = new Set<() => void>();

/** The frame the app draws. */
export function frame(): Frame {
  return current;
}

/** Draw the app in a frame, and remember it in this browser. */
export function setFrame(f: Frame): void {
  remember(f);
  if (f === current) return;
  current = f;
  for (const l of listeners) l();
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useFrame(): Frame {
  return useSyncExternalStore(subscribe, frame, frame);
}

/** The panel's three widths over the map: narrow, wide, or full, covering the map. */
export type PanelWidth = "narrow" | "wide" | "full";

/** The width a tab's panel opens at: Narrow, with or without a map (before, a tab with no map
 * opened Full and many opened Wide). */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function defaultWidth(_hasMap?: boolean): PanelWidth {
  return "narrow";
}

// Narrow's width in px: narrower than v3's 600 px, and the reader drags the panel's edge to set it,
// kept in this browser
export const NARROW_DEFAULT = 420;
export const NARROW_MIN = 360;
export const NARROW_MAX = 720;
const NARROW_KEY = "gisele.narrow";

/** How far a width's edge drags (the card's width draggable in Narrow, Wide and Full). Narrow
 * is in px; Wide and Full are shares of the map's width, each in its own range so the three
 * buttons keep meaning narrow, wide and full. Full's share ends 24 px short of the map's edges
 * (`pad`), as the panel always has. */
export interface WidthRange {
  min: number;
  max: number;
  initial: number;
  unit: "px" | "%";
  step: number;
  pad: number;
  key: string;
}

export const WIDTH_RANGE: Record<PanelWidth, WidthRange> = {
  narrow: { min: NARROW_MIN, max: NARROW_MAX, initial: NARROW_DEFAULT, unit: "px", step: 20, pad: 0, key: NARROW_KEY },
  wide: { min: 50, max: 80, initial: 64, unit: "%", step: 2, pad: 0, key: "gisele.wide" },
  full: { min: 80, max: 100, initial: 100, unit: "%", step: 2, pad: 24, key: "gisele.full" },
};

/** A width's own size, kept in this browser, or its first one. */
export function readWidth(w: PanelWidth): number {
  const r = WIDTH_RANGE[w];
  try {
    const v = Number(localStorage.getItem(r.key));
    return localStorage.getItem(r.key) !== null && Number.isFinite(v) && v >= r.min && v <= r.max ? v : r.initial;
  } catch {
    return r.initial;
  }
}

export function storeWidth(w: PanelWidth, v: number): void {
  const r = WIDTH_RANGE[w];
  try {
    if (v === r.initial) localStorage.removeItem(r.key);
    else localStorage.setItem(r.key, String(v));
  } catch {
    // a private window: the width holds for this page only
  }
}

/** A dragged edge's width in px as the width's own value, kept in its range: px for Narrow, a
 * share of the map's width for Wide and Full. */
export function widthFromPx(w: PanelWidth, px: number, mapPx: number): number {
  const r = WIDTH_RANGE[w];
  const v = r.unit === "px" ? px : ((px + r.pad) / Math.max(mapPx, 1)) * 100;
  return Math.round(Math.min(r.max, Math.max(r.min, v)));
}

export function readNarrow(): number {
  return readWidth("narrow");
}

export function storeNarrow(px: number): void {
  storeWidth("narrow", px);
}
