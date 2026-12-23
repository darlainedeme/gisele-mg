// Which of a page's tabs stand in its strip, and which go behind More, in the map-as-canvas frame.
// v3 draws the page's head across the map and the panel, so every tab fits in one row; v4 draws it
// in the floating panel, 600 px at 1440, where a long strip ran past the panel's edge and cut a tab
// mid-word. The head stays one row high, as every tab's one-screen fit was measured with it: the
// tabs that fit stand in the strip, the open one always among them, and the rest are listed under
// More, in their order.

/** The indices of the tabs to list under More: none where they all fit in `avail` px; else the
 * open tab and the tabs before the first that doesn't fit next to it and More stand in the
 * strip, in their order, and every tab after that goes under More. */
export function tabsUnderMore(widths: readonly number[], open: number, avail: number, moreW: number, gap: number): number[] {
  const total = widths.reduce((a, w) => a + w, 0) + gap * Math.max(0, widths.length - 1);
  if (total <= avail) return [];
  let room = avail - moreW - gap - (widths[open] ?? 0);
  const under: number[] = [];
  let full = false;
  widths.forEach((w, k) => {
    if (k === open) return;
    if (!full && w + gap <= room) {
      room -= w + gap;
      return;
    }
    full = true;
    under.push(k);
  });
  return under;
}
