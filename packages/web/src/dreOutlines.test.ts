import { describe, expect, it } from "vitest";
import { CONTAINED, TOUCHED, boxOf, drawnWords, outlineColor, outlineTip, outlinesOf, roleWords, type Overlap } from "./dreOutlines";

const sq = (x: number, y: number): GeoJSON.Polygon => ({ type: "Polygon", coordinates: [[[x, y], [x + 0.01, y], [x + 0.01, y + 0.01], [x, y]]] });
const atlas = (id: string, x: number): GeoJSON.Feature => ({ type: "Feature", geometry: sq(x, -16), properties: { geohash: id, village_name: "Millbrook", num_buildings: 120 } });
const ov = (id: string, role: "site" | "neighbour", share: number, people?: number): Overlap => ({
  dre_id: id, name: "Millbrook", atlas_buildings: 124, buildings_in_outline: 135, buildings_inside: 85, inside_share: share, role,
  ...(people === undefined ? {} : { atlas_population: people }),
});

describe("the atlas outlines the run's outline touches", () => {
  it("takes the site's box, padded, from any polygon", () => {
    expect(boxOf(sq(35, -16), 0)).toEqual([35, -16, 35.01, -15.99]);
    const multi: GeoJSON.MultiPolygon = { type: "MultiPolygon", coordinates: [sq(35, -16).coordinates, sq(35.1, -16.1).coordinates] };
    expect(boxOf(multi, 0.002)).toEqual([34.998, -16.102, 35.112, -15.988]);
    expect(boxOf(null)).toBeNull();
  });

  it("keeps the outlines the panel names, once each, the contained ones drawn last, on top", () => {
    const fc: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [atlas("a", 35), atlas("b", 35.02), atlas("x", 35.04), atlas("a", 35)] };
    const out = outlinesOf(fc, [ov("a", "site", 1), ov("b", "neighbour", 0.06)]);
    expect(out.map((f) => f.properties?.geohash)).toEqual(["b", "a"]);
    expect(outlineColor(out[1])).toEqual(CONTAINED);
    expect(outlineColor(out[0])).toEqual(TOUCHED);
    expect(outlinesOf(fc, [])).toEqual([]);
    expect(outlinesOf(null, [ov("a", "site", 1)])).toEqual([]);
  });

  it("says each one in the hover, with its id, counts and share inside", () => {
    const [touched, contained] = outlinesOf({ type: "FeatureCollection", features: [atlas("a", 35), atlas("b", 35.02)] }, [ov("a", "site", 0.6296, 812), ov("b", "neighbour", 0.0602)]);
    expect(outlineTip(contained)).toBe("Millbrook (settlement atlas record a)\n124 buildings in the atlas, 812 people\ncontained: 63% of its buildings inside the outline");
    expect(outlineTip(touched)).toBe("Millbrook (settlement atlas record b)\n124 buildings in the atlas\ntouched: 6% of its buildings inside the outline");
    expect(outlineTip(atlas("z", 1))).toBeNull();
    expect(roleWords({ role: "site" })).toBe("contained");
    expect(roleWords({ role: "neighbour" })).toBe("touched");
  });

  it("says how many are drawn only when some are missing", () => {
    expect(drawnWords(15, 15)).toBeNull();
    expect(drawnWords(0, 0)).toBeNull();
    expect(drawnWords(10, 15)).toBe("The map draws 10 of the 15 outlines; zoom in on the site for the rest.");
  });
});
