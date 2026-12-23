// Terrain's words: the ground's range from the run's elevation record, the dataset named in the
// source line only

import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { terrainSentence, terrainSource } from "./terrainTab";

const example = {
  available: true,
  note: "a surface model (trees and roofs included)",
  exaggeration: 1.5,
  min_m: 212.4,
  max_m: 239.6,
  dataset: { id: "copernicus-dem-glo30", version: "GLO-30-2023_1" },
};

describe("Terrain's elevation summary", () => {
  it("reads the ground's range and relief in metres", () => {
    expect(terrainSentence(example)).toBe("The ground across the site runs from 212 m to 240 m above sea level, 27 m of relief.");
  });
  it("says plainly when the record is loading or missing", () => {
    expect(terrainSentence(undefined)).toBe("Reading the ground's elevation for this site.");
    expect(terrainSentence(null)).toBe("The ground's elevation is not read for this site yet.");
    expect(terrainSentence({ ...example, available: false })).toBe("The ground's elevation is not read for this site yet.");
  });
  it("names the dataset by its reader name in the source line, never in the sentence", () => {
    expect(terrainSentence(example)).not.toMatch(/Copernicus|GLO-30|DEM/);
    // the lexicon's reader name, never its code names (DEM, GLO-30), which the reader suite counts
    expect(terrainSource(example)).toBe("Source: Ground height (30 m), from Copernicus and the European Space Agency, a surface model, so trees and roofs count as ground.");
    expect(terrainSource(example)).not.toMatch(/DEM|GLO-30/);
    expect(terrainSource(null)).toBeNull();
  });
});
