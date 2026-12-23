import { describe, expect, it } from "vitest";
import { irrigationPointsLine } from "./irrigationPoints";

describe("the irrigation points' own line", () => {
  it("reads the count from block 4 and says they are not connections", () => {
    const b4 = { irrigation_points: { points: 369, label: "369 irrigation points on field-edge buildings" } };
    expect(irrigationPointsLine(b4)).toBe(
      "369 irrigation points on field-edge buildings, not counted as connections: their meters are in the network, the costs and the load.",
    );
  });
  it("shows nothing on a run without them", () => {
    expect(irrigationPointsLine({})).toBeNull();
    expect(irrigationPointsLine(undefined)).toBeNull();
    expect(irrigationPointsLine({ irrigation_points: { points: 0 } })).toBeNull();
  });
});
