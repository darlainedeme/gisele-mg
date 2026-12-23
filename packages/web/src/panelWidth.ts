// The card's own width, which its charts and columns are laid out for: the
// card is narrow, wide or full over the map and its edge drags, so the window's width says
// nothing of it. At Narrow in a 1440 px window the window's rules left Supply's charts side by
// side in 382 px, one of them 59 px wide.

import { useSyncExternalStore } from "react";

export type PanelFit = "narrow" | "medium" | "wide";

/** Under this a card's charts stand one under the other, each the card's width. */
export const NARROW_PX = 560;
/** From this a card takes three columns. */
export const WIDE_PX = 860;

export function panelFit(px: number): PanelFit {
  return px < NARROW_PX ? "narrow" : px < WIDE_PX ? "medium" : "wide";
}

let width: number | null = null;
let observer: ResizeObserver | null = null;
const listeners = new Set<() => void>();

function read(el: HTMLElement): void {
  const s = getComputedStyle(el);
  const px = Math.round(el.clientWidth - parseFloat(s.paddingLeft || "0") - parseFloat(s.paddingRight || "0"));
  if (!(px > 0)) return; // hidden: the width it had stands
  el.dataset.fit = panelFit(px);
  if (px === width) return;
  width = px;
  listeners.forEach((l) => l());
}

/** The card's element, as React mounts it: its width is kept, and its `data-fit` set, from then on. */
export function watchPanel(el: HTMLElement | null): void {
  observer?.disconnect();
  observer = null;
  if (!el || typeof ResizeObserver === "undefined") return;
  read(el);
  observer = new ResizeObserver(() => read(el));
  observer.observe(el);
}

/** The width inside the card, in px; null where no card has been measured. */
export function usePanelPx(): number | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => width,
    () => null,
  );
}
