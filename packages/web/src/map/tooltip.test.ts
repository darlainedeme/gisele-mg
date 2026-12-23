// The tooltip box stays inside the map: wrapped at 320 px, opening left of the pointer near the
// right edge and above it near the bottom.

import { describe, expect, it } from "vitest";
import { TOOLTIP_MAX_PX, tooltipStyle } from "./tooltip";

describe("the map's tooltip box", () => {
  it("wraps at a fixed width and opens right and below in the open", () => {
    const s = tooltipStyle(100, 100, 806, 802);
    expect(s.maxWidth).toBe(`${TOOLTIP_MAX_PX}px`);
    expect(s.whiteSpace).toBe("pre-line");
    expect(s.transform).toBe("translate(114px, 114px) translate(0, 0)");
  });

  it("opens to the left near the right edge and above near the bottom", () => {
    expect(tooltipStyle(600, 100, 806, 802).transform).toBe("translate(586px, 114px) translate(-100%, 0)");
    expect(tooltipStyle(100, 700, 806, 802).transform).toBe("translate(114px, 686px) translate(0, -100%)");
    expect(tooltipStyle(790, 790, 806, 802).transform).toBe("translate(776px, 776px) translate(-100%, -100%)");
  });

  it("on a phone's narrow map, opens on the side with more room and wraps to fit it", () => {
    // right of the middle: left, as wide as the room there
    const r = tooltipStyle(284, 100, 390, 800);
    expect(r.transform).toBe("translate(270px, 114px) translate(-100%, 0)");
    expect(r.maxWidth).toBe("246px");
    // left of the middle: right, no longer off the map's left edge
    const l = tooltipStyle(150, 100, 390, 800);
    expect(l.transform).toBe("translate(164px, 114px) translate(0, 0)");
    expect(l.maxWidth).toBe("202px");
  });
});
