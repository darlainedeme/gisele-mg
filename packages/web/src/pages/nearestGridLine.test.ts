import { describe, expect, it, vi } from "vitest";
import type { FC } from "../types";
import { nearestGridLine } from "./nearestGridLine";

vi.mock("../api", () => ({ api: {}, apiUrl: (path: string) => path }));

const site: GeoJSON.Polygon = {
  type: "Polygon",
  coordinates: [[[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01], [0, 0]]],
};
const line = (coordinates: number[][], source = "osm"): FC["features"][number] => ({
  type: "Feature", properties: { source }, geometry: { type: "LineString", coordinates },
});
const grid = (...features: FC["features"]): FC => ({ type: "FeatureCollection", features });

describe("drawing the nearest grid line", () => {
  it("connects the site edge to the nearer line and fits the site and that line", () => {
    const far = line([[0.05, 0], [0.05, 0.01]]);
    const close = line([[0.02, -0.01], [0.02, 0.02]], "gridfinder");
    const point: FC["features"][number] = { type: "Feature", geometry: { type: "Point", coordinates: [0.011, 0.004] }, properties: {} };
    const measure = nearestGridLine(site, grid(far, close, point));
    expect(measure?.bounds).toEqual([0, -0.01, 0.02, 0.02]);
    expect(measure?.ends[0][0]).toBeCloseTo(0.01, 7);
    expect(measure?.ends[1][0]).toBeCloseTo(0.02, 7);
    expect(measure?.distanceKm).toBeCloseTo(1.112, 3);
    expect(measure?.line).toBe("predicted grid line");
  });

  it("reads a crossing or an internal line as zero distance, with no made-up line for older runs", () => {
    expect(nearestGridLine(site, grid(line([[-0.01, 0.005], [0.02, 0.005]])))?.distanceKm).toBe(0);
    expect(nearestGridLine(site, grid(line([[0.003, 0.003], [0.005, 0.005]])))?.distanceKm).toBe(0);
    expect(nearestGridLine(site, undefined)).toBeNull();
  });
});
