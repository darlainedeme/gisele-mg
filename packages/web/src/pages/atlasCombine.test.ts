import { describe, expect, it } from "vitest";
import type { StudyArea } from "../api";
import { MAX_PICKS, areaLine, distanceWords, pickOf, refusalWords, togglePick } from "./atlasCombine";

// an ApiError as the client throws it: the status and the server's detail
const apiError = (status: number, detail: unknown) => Object.assign(new Error(`answered ${status}`), { status, detail });

const area = (over: Partial<StudyArea> = {}): StudyArea => ({
  geometry: { type: "Polygon", coordinates: [] },
  name: "Hillview",
  combined: true,
  anchor_id: "a",
  dre_ids: ["a", "b"],
  settlements: [
    { dre_id: "a", name: "Hillview", iso3: "MOZ", release: "v1", distance_km: 0 },
    { dre_id: "b", name: "Riverbend", iso3: "MOZ", release: "v1", distance_km: 0.668 },
  ],
  area_km2: 0.394,
  largest_gap_m: 1250,
  radius_km: 5,
  source_label: "Combined DRE Atlas outlines [a (MOZ v1), b (MOZ v1)]",
  source: "DRE Atlas, VIDA for ESMAP, the World Bank and IFC, CC BY 4.0",
  buildings: 1155,
  warnings: [],
  ...over,
});

describe("combined settlements", () => {
  it("adds a pick, takes it out on a second click, and stops at the server's limit", () => {
    const a = { id: "a", name: "A" };
    expect(togglePick([], a)).toEqual([a]);
    expect(togglePick([a], a)).toEqual([]);
    const full = Array.from({ length: MAX_PICKS }, (_, i) => ({ id: `s${i}`, name: `S${i}` }));
    expect(togglePick(full, { id: "extra", name: "Extra" })).toHaveLength(MAX_PICKS);
    expect(togglePick(full, full[3])).toHaveLength(MAX_PICKS - 1);
  });

  it("reads an atlas entry's id and name, and names one with no name by its id", () => {
    expect(pickOf("abc", " Funhalouro ")).toEqual({ id: "abc", name: "Funhalouro" });
    expect(pickOf("abc", "")).toEqual({ id: "abc", name: "Settlement abc" });
    expect(pickOf(undefined, "Funhalouro")).toBeNull();
  });

  it("gives the server's refusal in its own words", () => {
    const gap = "Meadow is 2.6 km from the rest, more than the 1.8 km Block 7 can join.";
    expect(refusalWords(apiError(422, gap))).toBe(gap);
    expect(refusalWords(apiError(422, { refused: "the area has no buildings" }))).toBe("the area has no buildings");
    expect(refusalWords(new Error("offline"))).toBe("offline");
  });

  it("says what the study area holds, from the server's figures", () => {
    expect(areaLine(area())).toBe("2 settlements, 1,155 buildings, 0.39 km²; the largest gap between its parts is 1,250 m.");
    expect(areaLine(area({ largest_gap_m: 0, buildings: null }))).toBe("2 settlements, 0.39 km².");
    expect(distanceWords(area(), "b")).toBe("0.7 km from Hillview");
    expect(distanceWords(area(), "a")).toBeNull();
  });
});
