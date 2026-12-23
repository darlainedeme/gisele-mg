import { describe, expect, it } from "vitest";
import { V2_KEY, v2SwitchOn } from "./productiveV2Switch";

const store = (v: string | null) => ({ getItem: (k: string) => (k === V2_KEY ? v : null) });

describe("the productive use v2 switch", () => {
  it("is off by default, so page 5 stays block 4's alone", () => {
    expect(v2SwitchOn(store(null))).toBe(false);
    expect(v2SwitchOn(null)).toBe(false);
    expect(v2SwitchOn()).toBe(false); // no browser storage at all
  });

  it("is on only once the viewer turns it on", () => {
    expect(v2SwitchOn(store("on"))).toBe(true);
    expect(v2SwitchOn(store("off"))).toBe(false);
  });

  it("reads as off when the storage throws", () => {
    const broken = { getItem: () => { throw new Error("blocked"); } };
    expect(v2SwitchOn(broken)).toBe(false);
  });
});
