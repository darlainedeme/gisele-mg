// The crops within 10 km under the machine that processes them, on two invented places.
import { describe, expect, it } from "vitest";
import { cropFeeds, feedOf } from "./cropFeeds";
import type { Crops } from "./landChange";

const crops = (rows: [string, number][]): Crops => ({
  available: true,
  note: null,
  radius_km: 10,
  total_t_yr: rows.reduce((a, [, t]) => a + t, 0),
  rows: rows.map(([crop, t_yr]) => ({ crop, t_yr })),
});
// two invented places
const seven = crops([["cassava", 6000], ["maize", 1300], ["sorghum", 200], ["groundnut", 100], ["pearl millet", 60], ["rice", 50], ["sunflower", 40]]);
const nine = crops([["cassava", 32000], ["maize", 21000], ["sorghum", 800], ["groundnut", 700], ["soybean", 400], ["rice", 350], ["sesame", 80], ["sunflower", 10], ["pearl millet", 5]]);

describe("the crops within 10 km by the machine that processes them", () => {
  it("puts each crop under productive use's own feed", () => {
    expect(["maize", "sorghum", "pearl millet", "small millet"].map((c) => feedOf(c).key)).toEqual(["grain", "grain", "grain", "grain"]);
    expect(feedOf("rice").key).toBe("rice");
    expect(feedOf("cassava").key).toBe("cassava");
    expect(["groundnut", "sesame", "sunflower", "soybean"].map((c) => feedOf(c).key)).toEqual(["oilseed", "oilseed", "oilseed", "oilseed"]);
    expect(feedOf("cowpea").key).toBe("other");
  });

  it("states the finding and keeps every crop", () => {
    const f = cropFeeds(seven)!;
    expect(f.finding).toBe("Cassava is 77% of the 7,750 t harvested a year within 10 km, grain 20%, oilseeds 2% and rice under 1%.");
    expect(f.groups.map((g) => [g.feed.key, Math.round(g.t_yr * 10) / 10])).toEqual([
      ["cassava", 6000],
      ["grain", 1560],
      ["oilseed", 140],
      ["rice", 50],
    ]);
    expect(f.rows.map((r) => r.label)).toEqual(["cassava", "maize", "sorghum", "pearl millet", "groundnut", "sunflower", "rice"]);
    expect(f.rows.reduce((a, r) => a + r.value, 0)).toBeCloseTo(7750, 1);
  });

  it("keeps a ninth crop", () => {
    const f = cropFeeds(nine)!;
    expect(f.rows).toHaveLength(9);
    expect(f.rows.map((r) => r.label)).toContain("pearl millet");
    expect(f.finding).toBe("Cassava is 58% of the 55,345 t harvested a year within 10 km, grain 39%, oilseeds 2% and rice under 1%.");
  });

  it("colours each crop by its group", () => {
    const f = cropFeeds(nine)!;
    const colour = Object.fromEntries(f.rows.map((r) => [r.label, r.color]));
    expect(colour.maize).toBe(colour["pearl millet"]);
    expect(colour.soybean).toBe(colour.sesame);
    expect(colour.cassava).not.toBe(colour.maize);
  });

  it("names a crop outside the four feeds as other crops", () => {
    const f = cropFeeds({ available: true, note: null, radius_km: 10, rows: [{ crop: "maize", t_yr: 30 }, { crop: "cowpea", t_yr: 10 }] })!;
    expect(f.finding).toBe("Grain is 75% of the 40 t harvested a year within 10 km, other crops 25%.");
  });

  it("says all when one group holds every tonne, and nothing when the run holds no crop", () => {
    expect(cropFeeds({ available: true, note: null, radius_km: 10, rows: [{ crop: "cassava", t_yr: 12 }] })!.finding).toBe(
      "Cassava is all of the 12 t harvested a year within 10 km.",
    );
    expect(cropFeeds({ available: false, note: "MapSPAM 2020 is not in the catalogue here" })).toBeNull();
    expect(cropFeeds({ available: true, note: null, rows: [] })).toBeNull();
    expect(cropFeeds(undefined)).toBeNull();
  });
});
