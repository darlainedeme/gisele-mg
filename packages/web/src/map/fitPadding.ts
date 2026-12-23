// How far a site keeps from the map's edges when a view is fitted to it: in the map-as-canvas frame
// the floating panel covers the map's right side, so the site is fitted in what is left of it. The
// 2D map (MapView) and the 3D village (Village3D) both fit this way.

export type Padding = { top: number; bottom: number; left: number; right: number };

export function fitPadding(box: HTMLElement | null, edge = 60): Padding {
  const all = { top: edge, bottom: edge, left: edge, right: edge };
  const panel = typeof document === "undefined" ? null : document.querySelector(".canvas:not(.w-full) > .floatpanel");
  if (!box || !panel || !document.body.classList.contains("frame-v4")) return all;
  const b = box.getBoundingClientRect();
  const p = panel.getBoundingClientRect();
  // on a phone the panel sits under the map, not over it: the map is all the site's
  if (p.top >= b.bottom || p.bottom <= b.top || p.left >= b.right) return all;
  // never more than leaves the site 100 px: a view asked to fit in less refuses (deck.gl
  // asserts, MapLibre stays where it was)
  const right = Math.min(b.right - p.left + 40, b.width - edge - 100);
  return { ...all, right: Math.max(edge, right) };
}

/** The padding with the map's open key cleared on the left: a view that asks for it (the MV route
 * on Context, The grid) is fitted beside the key, not under it. The key shut, or a map too narrow
 * to leave the view 100 px, keeps the padding as it is. */
export function clearKey(pad: Padding, box: HTMLElement | null, key: HTMLElement | null, gap = 20): Padding {
  if (!box || !key) return pad;
  const b = box.getBoundingClientRect();
  const k = key.getBoundingClientRect();
  const left = Math.min(k.right - b.left + gap, b.width - pad.right - 100);
  return left > pad.left ? { ...pad, left } : pad;
}
