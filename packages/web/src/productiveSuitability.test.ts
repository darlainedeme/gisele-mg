import { describe, expect, it } from "vitest";
import { combine, withChange, type PendingChange } from "./pending";
import { DROPPED_PLACEMENTS, placementChange, reviewPlacements, savedSuitability, suitabilityCells } from "./productiveSuitability";

const saved = {
  v2: { candidates: [
    { activity_id: "mill", name: "Amer Meal" },
    { activity_id: "charging", name: "Phone charging" },
    { activity_id: "no_surface", name: "A business with no surface" },
  ] },
  surface: {
    cell_m: 200,
    cells: [[0, 0], [null, 0], [0.004, 0]],
    activities: { mill: { score: [0, 0.3, 0.9523] }, charging: { score: [0.5, 0, 0.1] } },
    tag: "default",
  },
  placements: [
    { activity_id: "mill", id: "population:mill:one", lon: 0, lat: 0, score: 0, kept: true },
    { activity_id: "mill", id: "population:mill:two", lon: 0.004, lat: 0, score: 0.9523, kept: false },
  ],
};

describe("saved productive suitability", () => {
  it("uses the activity ID to join scores, positions, names and dropped placements", () => {
    const map = savedSuitability(saved)!;
    expect(map.cellM).toBe(200);
    expect(map.tag).toBe("default");
    expect(map.activities.map((a) => a.name)).toEqual(["Amer Meal", "Phone charging"]);
    const [mill, charging] = map.activities;
    expect(suitabilityCells(map.centers, mill.scores)).toEqual([
      { position: [0, 0], score: 0 }, { position: [0.004, 0], score: 0.9523 },
    ]);
    expect(suitabilityCells(map.centers, charging.scores).map((c) => c.score)).toEqual([0.5, 0.1]);
    expect(mill.placements.map((p) => p.kept)).toEqual([true, false]);
    expect(charging.placements).toEqual([]);
  });

  it("leaves missing and invalid scores out of the grid", () => {
    expect(savedSuitability(null)).toBeNull();
    expect(savedSuitability({ v2: saved.v2 })).toBeNull();
    expect(suitabilityCells([[0, 0], [1, 0], [2, 0], [3, 0]], [null, 1.01, 0.7])).toEqual([
      { position: [2, 0], score: 0.7 },
    ]);
  });
});

describe("placement edits", () => {
  const [one, two] = saved.placements.map((p) => p.id);
  const placements = savedSuitability(saved)!.activities[0].placements;
  const base = { assumptions: { [DROPPED_PLACEMENTS]: { value: [two, "previous-drop"], measured: true }, "block4.logistic_years": 3 } };

  it("can queue an explicit Keep even for a placement the run already includes", () => {
    const pending = [placementChange(one, "Amer Meal placement 1", true)];
    expect(combine({}, pending)).toEqual({ assumptions: { [DROPPED_PLACEMENTS]: [] } });
    expect(reviewPlacements(placements, base, pending).map((p) => [p.nextKept, p.queued])).toEqual([
      [true, true], [false, false],
    ]);
  });

  it("composes several placements and other edits in the Run queue", () => {
    const other: PendingChange = {
      id: "other", page: "settings", label: "Other edit", keys: ["block4.logistic_years"],
      apply: ({ assumptions }) => ({ assumptions: { ...assumptions, "block4.logistic_years": 4 } }),
    };
    const pending = [other, placementChange(two, "Amer Meal placement 2", true), placementChange(one, "Amer Meal placement 1", false)];
    expect(combine(base, pending)).toEqual({ assumptions: { [DROPPED_PLACEMENTS]: [one, "previous-drop"], "block4.logistic_years": 4 } });
    const revised = withChange(pending, placementChange(one, "Amer Meal placement 1", true));
    expect(revised).toHaveLength(3);
    expect(combine(base, revised).assumptions?.[DROPPED_PLACEMENTS]).toEqual(["previous-drop"]);
    expect(base.assumptions[DROPPED_PLACEMENTS].value).toEqual([two, "previous-drop"]);
  });

  it("reflects the final choice if the drop list is also edited in Assumptions", () => {
    const drop = placementChange(one, "Amer Meal placement 1", false);
    const reset: PendingChange = {
      id: "reset", page: "settings", label: "Reset the drop list", keys: [DROPPED_PLACEMENTS],
      apply: () => ({ assumptions: { "block4.logistic_years": 3 } }),
    };
    expect(reviewPlacements(placements, base, [drop, reset]).map((p) => p.nextKept)).toEqual([true, true]);
    expect(reviewPlacements(placements, base, [reset, drop]).map((p) => p.nextKept)).toEqual([false, true]);
    expect(reviewPlacements(placements, base, []).map((p) => p.nextKept)).toEqual([true, false]);
  });
});
