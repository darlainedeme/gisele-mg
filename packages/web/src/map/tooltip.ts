// The map's tooltip box: the text wraps at a fixed width, and the box opens to the left of the
// pointer near the map's right edge and above it near the bottom, so it stays inside the map on
// every page. On a phone's narrow map it opens on the side with more room and wraps to fit it.

export const TOOLTIP_MAX_PX = 320;
const GAP_PX = 14;
const ROOM_BELOW_PX = 180;

// the box's own padding either side, and a few pixels to spare at the map's edge
const PAD_PX = 24;
// narrower than this, a box wraps one word to a line
const MIN_PX = 120;

export function tooltipStyle(x: number, y: number, width: number, height: number): Partial<CSSStyleDeclaration> {
  // on a map too narrow for the full width on either side (a phone), the box opens on the side
  // with more room and wraps to fit it, rather than running off the map's edge
  const roomRight = width - x - GAP_PX;
  const roomLeft = x - GAP_PX;
  const left = roomRight < TOOLTIP_MAX_PX && roomLeft > roomRight;
  const wrap = Math.max(MIN_PX, Math.min(TOOLTIP_MAX_PX, (left ? roomLeft : roomRight) - PAD_PX));
  const up = y + GAP_PX + ROOM_BELOW_PX > height;
  const dx = left ? x - GAP_PX : x + GAP_PX;
  const dy = up ? y - GAP_PX : y + GAP_PX;
  return {
    maxWidth: `${wrap}px`,
    whiteSpace: "pre-line",
    overflowWrap: "break-word",
    lineHeight: "1.35",
    transform: `translate(${dx}px, ${dy}px) translate(${left ? "-100%" : "0"}, ${up ? "-100%" : "0"})`,
  };
}
