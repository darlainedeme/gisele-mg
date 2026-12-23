import { describe, expect, it } from "vitest";
import { OI } from "./pages/legends";
import { areaTip, areasLine, areasText, drawnAreas, readingColor, type ServedAreasResponse } from "./servedAreas";

const feature = (props: Record<string, unknown>): GeoJSON.Feature => ({
  type: "Feature",
  geometry: { type: "Polygon", coordinates: [[[35, -16], [35.001, -16], [35.001, -16.001], [35, -16]]] },
  properties: props,
});

// the route's shape
const computed: ServedAreasResponse = {
  status: "computed",
  areas: {
    type: "FeatureCollection",
    features: [
      feature({ area: 1, lit_buildings: 12, dark_buildings_inside: 4, with_evidence: 7, share: 0.5833, reading: "partly", strongest: "osm_line" }),
      feature({ area: 2, lit_buildings: 5, dark_buildings_inside: 0, with_evidence: 5, share: 1, reading: "evidence", strongest: "gridfinder_line" }),
      feature({ area: 3, lit_buildings: 1, dark_buildings_inside: 1, with_evidence: 0, share: 0, reading: "none", strongest: null }),
    ],
  },
  summary: { areas: 3, lit_buildings: 18, with_evidence: 12, readings: { evidence: 1, partly: 1, none: 1 } },
  parameters: { lit_area_gap_m: { value: 100, unit: "m", tag: "default" } },
  code_version: "lit_areas/1",
};

describe("served areas", () => {
  it("draws nothing without the route, for a run with no buildings, or with no lit area", () => {
    expect(drawnAreas(null)).toBeNull();
    expect(drawnAreas({ status: "unavailable", note: "the run has no stored buildings yet" })).toBeNull();
    expect(drawnAreas({ ...computed, areas: { type: "FeatureCollection", features: [] } })).toBeNull();
    expect(areasLine({ status: "unavailable" })).toBeNull();
    expect(drawnAreas(computed)?.features).toHaveLength(3);
  });

  it("colours an area by its one reading", () => {
    expect(readingColor("evidence")).toEqual(OI.green);
    expect(readingColor("partly")).toEqual(OI.purple);
    expect(readingColor("none")).toEqual(OI.orange);
    expect(readingColor("anything else")).toEqual(OI.grey);
  });

  it("says each area's reading and counts in the hover", () => {
    const [partly, all, none] = computed.areas!.features.map((f) => f.properties as Record<string, unknown>);
    expect(areaTip(partly)).toBe(
      "Lit area 1: served evidence for 7 of 12 lit buildings (58%), the strongest a mapped distribution line. 4 dark buildings inside it",
    );
    expect(areaTip(all)).toBe("Lit area 2: served evidence for all 5 lit buildings, the strongest a predicted line (an estimate)");
    expect(areaTip(none)).toBe("Lit area 3: no served evidence for its 1 lit building. 1 dark building inside it");
  });

  it("gives the card one line, with the gap and its tag apart", () => {
    const l = areasLine(computed)!;
    expect(l.gap).toEqual({ value: 100, tag: "default" });
    expect(areasText(computed)).toBe(
      "The 18 lit buildings form 3 lit areas (buildings within 100 m of one another): 1 with served evidence throughout, 1 partly and 1 with none.",
    );
    // a reading no area takes is left out
    const two = { ...computed, summary: { ...computed.summary!, areas: 2, readings: { evidence: 1, none: 1 } } };
    expect(areasText(two)).toContain("form 2 lit areas (buildings within 100 m of one another): 1 with served evidence throughout and 1 with none.");
  });

  it("says a reading every area takes once, for all of them", () => {
    const millbrook = { ...computed, summary: { areas: 55, lit_buildings: 268, with_evidence: 0, readings: { evidence: 0, partly: 0, none: 55 } } };
    expect(areasText(millbrook)).toBe(
      "The 268 lit buildings form 55 lit areas (buildings within 100 m of one another), none with served evidence.",
    );
    const one = { ...computed, summary: { areas: 1, lit_buildings: 4, with_evidence: 4, readings: { evidence: 1 } } };
    expect(areasText(one)).toContain("form 1 lit area (buildings within 100 m of one another), with served evidence for every lit building.");
    const each = { ...computed, summary: { areas: 3, lit_buildings: 9, with_evidence: 4, readings: { partly: 3 } } };
    expect(areasText(each)).toContain("form 3 lit areas (buildings within 100 m of one another), each with served evidence for some of its lit buildings.");
  });
});
