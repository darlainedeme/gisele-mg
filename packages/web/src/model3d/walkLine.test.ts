// Walk the line: the poles of each feeder's longest branch in order from the power house, the
// ground under each from the terrain image, and each span's slope, as read figures only.
import { describe, expect, it } from "vitest";
import { feederLines, groundAt, metres, terrarium, walkWords, walks, type HeightGrid } from "./walkLine";

// a feeder running east from the power house at (0, 0) for about 333 m, with a short branch
// north at its middle; 0.001 degree is about 111 m at the equator
const line = (coords: number[][], feeder = 0): GeoJSON.Feature => ({ type: "Feature", properties: { feeder }, geometry: { type: "LineString", coordinates: coords } });
const backbone: GeoJSON.FeatureCollection = {
  type: "FeatureCollection",
  features: [line([[0, 0], [0.001, 0]]), line([[0.001, 0], [0.002, 0]]), line([[0.002, 0], [0.003, 0]]), line([[0.001, 0], [0.001, 0.0005]])],
};
const poles = [
  { lon: 0.002, lat: 0, kind: "intermediate" },
  { lon: 0, lat: 0, kind: "terminal" },
  { lon: 0.003, lat: 0.00001, kind: "terminal" },
  { lon: 0.001, lat: 0, kind: "angle" },
  { lon: 0.001, lat: 0.0005, kind: "terminal" }, // on the branch, not the walk
  { lon: 0.05, lat: 0.05, kind: "terminal" }, // on no line
];
// the ground rises 1 m every 0.0001 degree east, from 400 m
const grid: HeightGrid = {
  width: 40,
  height: 10,
  bounds: [0, -0.0005, 0.004, 0.0005],
  z: Float32Array.from({ length: 400 }, (_, i) => 400 + (i % 40)),
};

describe("walking a feeder", () => {
  it("reads a Terrarium pixel and the ground under a place", () => {
    expect(terrarium(129, 144, 128)).toBeCloseTo(400.5);
    expect(groundAt(grid, [0.0015, 0])).toBe(415);
    expect(groundAt(grid, [0.01, 0])).toBeNull();
  });

  it("orders the longest branch's poles from the power house, with each span's rise and slope", () => {
    const [w] = walks(feederLines(backbone), poles, [0, 0], grid);
    expect(w.feeder).toBe(0);
    expect(w.poles.map((p) => p.kind)).toEqual(["terminal", "angle", "intermediate", "terminal"]);
    expect(w.poles.map((p) => p.n)).toEqual([1, 2, 3, 4]);
    expect(w.length_m).toBeCloseTo(metres([0, 0], [0.003, 0]), 0);
    expect(w.spans).toHaveLength(3);
    expect(w.spans[0].rise_m).toBe(10);
    expect(w.spans[0].slope_pct).toBeCloseTo((10 / metres([0, 0], [0.001, 0])) * 100, 2);
    expect(w.branches).toBe(1);
    expect(w.path[0]).toEqual([0, 0]);
  });

  it("counts one pole per place where the layer stacks a pole per feeder", () => {
    const stacked = [...poles, { lon: 0.001, lat: 0, kind: "angle" }, { lon: 0.001, lat: 0.000001, kind: "angle" }];
    const [w] = walks(feederLines(backbone), stacked, [0, 0], grid);
    expect(w.poles.map((p) => p.kind)).toEqual(["terminal", "angle", "intermediate", "terminal"]);
    expect(w.spans.every((s) => s.length_m > 0)).toBe(true);
  });

  it("says the branch in figures only, never a judgement", () => {
    const [w] = walks(feederLines(backbone), poles, [0, 0], grid);
    expect(walkWords(w)).toBe("Its longest branch runs 0.33 km with 4 poles; the ground under them runs from 400 m to 430 m; the steepest span, poles 1 to 2, is 9.0% over 111 m, and 1 branch leaves it.");
  });

  it("walks nothing without heights it can't read, but still orders the poles", () => {
    const [w] = walks(feederLines(backbone), poles, [0, 0], null);
    expect(w.poles.every((p) => p.ground_m === null)).toBe(true);
    expect(w.spans.every((s) => s.slope_pct === null)).toBe(true);
    expect(walkWords(w)).toBe("Its longest branch runs 0.33 km with 4 poles, and 1 branch leaves it.");
  });
});
