import { afterEach, describe, expect, it } from "vitest";
import { clearKey, fitPadding } from "./fitPadding";

// A site is fitted in the part of the map the floating panel leaves, and only where the panel lies
// over the map (on a phone it sits under it)
type R = { left: number; right: number; top: number; bottom: number; width: number };
const el = (r: R) => ({ getBoundingClientRect: () => r }) as unknown as HTMLElement;
const rect = (left: number, top: number, width: number, height: number): R => ({ left, top, right: left + width, bottom: top + height, width });

function frame(v4: boolean, panel: R | null) {
  const g = globalThis as unknown as { document?: unknown };
  g.document = {
    body: { classList: { contains: (c: string) => v4 && c === "frame-v4" } },
    querySelector: () => (panel ? el(panel) : null),
  };
}

describe("where a site is fitted", () => {
  afterEach(() => {
    delete (globalThis as unknown as { document?: unknown }).document;
  });

  it("keeps the same edge all round in v3, or with no panel", () => {
    frame(false, rect(828, 52, 600, 840));
    expect(fitPadding(el(rect(200, 52, 1240, 848)))).toEqual({ top: 60, bottom: 60, left: 60, right: 60 });
    frame(true, null);
    expect(fitPadding(el(rect(200, 52, 1240, 848)), 40).right).toBe(40);
  });

  it("fits the site left of the panel at 1440", () => {
    frame(true, rect(828, 56, 600, 840));
    // the map runs to 1440: the panel covers its last 612 px, and 40 more keep the site clear
    expect(fitPadding(el(rect(200, 52, 1240, 848))).right).toBe(652);
  });

  it("fits it on the whole map on a phone, where the panel sits under the map", () => {
    frame(true, rect(0, 600, 390, 1200));
    expect(fitPadding(el(rect(0, 230, 390, 370)), 40)).toEqual({ top: 40, bottom: 40, left: 40, right: 40 });
  });

  it("never leaves the site less than 100 px", () => {
    frame(true, rect(250, 52, 600, 840));
    const p = fitPadding(el(rect(200, 52, 700, 848)), 40);
    expect(700 - p.left - p.right).toBe(100);
  });
});

// The MV route is framed beside the map's open key, not under it
describe("a view fitted beside the open key", () => {
  const pad = { top: 60, bottom: 60, left: 60, right: 480 };
  const box = el(rect(200, 52, 1240, 848));

  it("keeps the key's width, and a gap, clear on the left", () => {
    expect(clearKey(pad, box, el(rect(212, 180, 265, 500)))).toEqual({ ...pad, left: 297 });
  });

  it("changes nothing with the key shut or absent", () => {
    expect(clearKey(pad, box, null)).toBe(pad);
    expect(clearKey(pad, null, el(rect(212, 180, 265, 500)))).toBe(pad);
  });

  it("never leaves the view less than 100 px, and never narrows the padding", () => {
    const narrow = el(rect(200, 52, 700, 848));
    expect(clearKey({ ...pad, right: 400 }, narrow, el(rect(212, 180, 265, 500))).left).toBe(200);
    expect(clearKey({ ...pad, right: 600 }, narrow, el(rect(212, 180, 265, 500))).left).toBe(60);
  });
});
