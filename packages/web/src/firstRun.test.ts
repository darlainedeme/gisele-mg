// The first run of a study waits for a press: the switches the Site page offers before it, as held
// changes, and where a run can start.

import { describe, expect, it } from "vitest";
import { FIRST_SWITCHES, canRunHere, firstChange, firstId } from "./firstRun";
import { combine, heldValue } from "./pending";

describe("the switches before the first run", () => {
  it("are the two Assumptions rows, each off on its default", () => {
    expect(FIRST_SWITCHES.map((s) => [s.key, s.value])).toEqual([
      ["mgpy.sources", "held"],
      ["ws05.asset_ageing_enabled", false],
    ]);
  });

  it("hold a change under the Assumptions list's own id, so an edit there replaces it", () => {
    for (const s of FIRST_SWITCHES) {
      const c = firstChange(s);
      expect(c.id).toBe(`assumptions.${s.key}`);
      expect(firstId(s)).toBe(c.id);
      expect(c.keys).toEqual([s.key]);
      expect(heldValue([c], c.id)).toBe(s.value);
    }
  });

  it("make the first run's parameters: both on is both keys, none on is the defaults", () => {
    expect(combine({}, [])).toEqual({});
    expect(combine({}, FIRST_SWITCHES.map(firstChange))).toEqual({
      assumptions: { "mgpy.sources": "held", "ws05.asset_ageing_enabled": false },
    });
    // one alone leaves the other on its default
    expect(combine({}, [firstChange(FIRST_SWITCHES[1])])).toEqual({ assumptions: { "ws05.asset_ageing_enabled": false } });
  });

  it("say nothing a reader could take for a dash", () => {
    for (const s of FIRST_SWITCHES) expect(`${s.label} ${s.note}`).not.toMatch(/[\u2013\u2014]/);
  });
});

describe("where a first run can start", () => {
  it("is a country the server holds data for", () => {
    expect(canRunHere("MOZ", ["KEN", "MOZ"])).toBe(true);
    expect(canRunHere("TZA", ["KEN", "MOZ"])).toBe(false);
    expect(canRunHere(null, ["KEN", "MOZ"])).toBe(false);
    expect(canRunHere("MOZ", undefined)).toBe(false);
  });
});
