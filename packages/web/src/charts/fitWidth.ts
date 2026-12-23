// A chart drawn for the box it is in: a chart was drawn in its own units and
// scaled to its box, so in a narrow box its type and height shrank with it, and in a wide one the
// type grew and the drawing stopped short of the box at its greatest height. It is drawn at the
// box's own width instead, at its full height and its type's own size, at every width.

import { useCallback, useRef, useState } from "react";

/** The narrowest drawing: a box narrower than this scales it, as before. */
export const MIN_DRAW = 240;

/** The width to draw at for a chart drawn `w` wide where its box is not measured yet, never
 * under `least`. */
export function fitTo(w: number, box: number | null, least: number = MIN_DRAW): number {
  return box === null ? w : Math.max(Math.min(least, w), box);
}

/** The width to draw at, and the ref that measures the chart's box: its `<svg width="100%">`. */
export function useFitWidth(w: number, least: number = MIN_DRAW): [number, (el: SVGSVGElement | null) => void] {
  const [box, setBox] = useState<number | null>(null);
  const observer = useRef<ResizeObserver | null>(null);
  const ref = useCallback((el: SVGSVGElement | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!el || typeof ResizeObserver === "undefined") return;
    const read = () => {
      const px = Math.round(el.getBoundingClientRect().width);
      // hidden, or within a px of what it was: the drawing stands
      if (px > 0) setBox((cur) => (cur !== null && Math.abs(cur - px) < 2 ? cur : px));
    };
    read();
    observer.current = new ResizeObserver(read);
    observer.current.observe(el);
  }, []);
  return [fitTo(w, box, least), ref];
}
