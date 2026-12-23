import { describe, expect, it, vi } from "vitest";
import { deliverGeometry } from "./drawing";

const polygon: GeoJSON.Polygon = { type: "Polygon", coordinates: [[[0, 0], [1, 0], [0, 1], [0, 0]]] };

describe("the legacy page drawing contracts", () => {
  it("Site gets the same closed GeoJSON polygon", () => {
    const onDrawn = vi.fn();
    deliverGeometry({ onDrawn }, polygon);
    expect(onDrawn).toHaveBeenCalledWith(polygon);
  });
  it("Resource gets the point's longitude and latitude for root_point", () => {
    const onPoint = vi.fn();
    deliverGeometry({ onPoint }, { type: "Point", coordinates: [35, -15] });
    expect(onPoint).toHaveBeenCalledWith([35, -15]);
  });
  it("Productive gets the point's longitude and latitude for a pin", () => {
    const onPoint = vi.fn();
    deliverGeometry({ onPoint }, { type: "Point", coordinates: [36, -16] });
    expect(onPoint).toHaveBeenCalledWith([36, -16]);
  });
});
