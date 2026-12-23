import { describe, expect, it } from "vitest";
import { townView } from "./nearestTown";

const TOWN = {
  name: "Funhalouro",
  people: 23219,
  distance_km: 6.98,
  line: { type: "LineString" as const, coordinates: [[36.77856, -13.66832], [36.814861, -13.616105]] },
};
const site: GeoJSON.Polygon = { type: "Polygon", coordinates: [[[36.773, -13.684], [36.789, -13.684], [36.789, -13.666], [36.773, -13.666], [36.773, -13.684]]] };

describe("Around the site's nearest town", () => {
  it("draws the line with its distance, says it in the caption, and frames the site with the town", () => {
    const v = townView(TOWN, site)!;
    expect(v.label).toBe("6.98 km to Funhalouro");
    expect(v.caption).toBe("Dashed line: the nearest town, Funhalouro (23,219 people), 6.98 km from the site's edge.");
    expect(v.end).toEqual([36.814861, -13.616105]);
    expect(v.bounds).toEqual([36.773, -13.684, 36.814861, -13.616105]);
  });
  it("draws nothing where the run names no town or the town holds the site", () => {
    expect(townView(null, site)).toBeNull();
    expect(townView({ ...TOWN, line: null }, site)).toBeNull();
    expect(townView({ ...TOWN, distance_km: 0 }, site)).toBeNull();
  });
});
