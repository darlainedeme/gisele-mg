// The Results map's Risks theme: the hazards Risks draws, from the same register and drawn by the
// same layers, each with its count, or where it maps nothing, the register's own reading.
import { describe, expect, it, vi } from "vitest";
import type { RiskRegister } from "../types";

vi.mock("../api", () => ({ api: {}, apiUrl: (p: string) => `http://x${p}` }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
import { riskDefs } from "./riskLayers";
import { available, tipOf, type Ctx } from "./resultsMap";

const pt = (x: number, props: Record<string, unknown> = {}) => ({ type: "Feature", geometry: { type: "Point", coordinates: [x, 0] }, properties: props });
const fc = (features: unknown[]) => ({ type: "FeatureCollection", features }) as unknown as GeoJSON.FeatureCollection;
const row = (id: string, evidence: string, sources: string[]) => ({ id, evidence, sources, level: "low" }) as unknown;

// a register with one flood area, no network in tree cover and two heritage places
const reg = {
  rows: [
    row("flood", "100-year flood depth at the plot 0.40 m; 12% of the network in the 100-year extent (JRC, about 1 km cells)", ["jrc-flood-rp100@2016-11-22"]),
    row("tree_cover", "0 m of 9,150 m of network in WorldCover tree cover (0%)", ["esa-worldcover@v200-2021"]),
    row("heritage", "2 mapped historic, religious or burial sites within 50 m", ["overture-land-use@2026-09-23.0-r1"]),
  ],
  layers: {
    flood: fc([{ type: "Feature", geometry: { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] }, properties: { depth_m: 0.4 } }]),
    protected: fc([]),
    tree_points: fc([]),
    heritage: fc([pt(0, { name: "Igreja", kind: "place_of_worship" }), pt(1, { class: "cemetery" })]),
  },
} as unknown as RiskRegister;

const ctx = { L: {}, site: null, ph: undefined, drawing: null, heat: null, tiles: false } as Ctx;

describe("Risks' hazards on the Results map", () => {
  it("lists three of Risks' layers under their own theme, protected areas left to the place theme", () => {
    const defs = riskDefs(reg);
    expect(defs.map((d) => d.id)).toEqual(["risk-flood", "risk-tree", "risk-heritage"]);
    expect(new Set(defs.map((d) => d.theme))).toEqual(new Set(["risks"]));
    const groups = available(ctx, defs);
    expect(groups.map((g) => g.theme.title)).toEqual(["Risks and hazards"]);
    // off when the page opens, as Risks' own map opens them only on its tab
    expect(defs.every((d) => !d.on)).toBe(true);
    expect(riskDefs(null)).toEqual([]);
  });

  it("draws each with Risks' own layer, and nothing for a hazard the register maps none of", () => {
    const [flood, tree, heritage] = riskDefs(reg);
    expect(flood.build(ctx).map((l) => l.id)).toEqual(["risk-flood"]);
    expect(heritage.build(ctx).map((l) => l.id)).toEqual(["risk-heritage"]);
    expect(tree.build(ctx)).toEqual([]);
    expect(tree.legend(ctx)).toEqual([]);
    expect(flood.legend(ctx)).toEqual([["100-year flood extent", expect.any(String)]]);
  });

  it("says what each holds, the register's reading where it maps nothing, and where it comes from", () => {
    const [flood, tree, heritage] = riskDefs(reg);
    expect(flood.holds(ctx)).toBe("1 flooded area");
    expect(heritage.holds(ctx)).toBe("2 places");
    // the register's reading in Risks' words: the reader's name for the land-cover map
    expect(tree.holds(ctx)).toContain("0 m of 9,150 m of network in");
    expect(tree.holds(ctx)).not.toContain("WorldCover");
    expect(flood.source).toBe("Flood map, once in 100 years (2016-11-22)");
    expect(flood.where.page).toBe("risks");
    expect(flood.where.tab).toBe("hazards-on-the-map");
  });

  it("hovers as Risks does", () => {
    const defs = riskDefs(reg);
    expect(tipOf("risk-flood", { depth_m: 0.4 }, defs)).toBe("100-year flood depth 0.4 m");
    expect(tipOf("risk-tree", {}, defs)).toBe("Network sample in global tree cover; check on site.");
    expect(tipOf("risk-heritage", { name: "Igreja", kind: "place_of_worship" }, defs)).toMatch(/^Igreja, /);
  });
});
