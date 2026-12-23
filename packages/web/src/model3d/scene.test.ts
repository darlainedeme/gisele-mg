// The 3D village view's rules: the camera's four views, no free rotate or tilt, two building
// colours, two line colours, greys only in the base, the terrain's decoder with the stated
// exaggeration, and the ground read from the Network page's own design.

import { describe, expect, it, vi } from "vitest";

// the API module reads the page's location when it loads
vi.hoisted(() => {
  (globalThis as { window?: unknown }).window = { location: { origin: "http://gisele.test", href: "http://gisele.test/" } };
});
import type { DemandBuilding, FC } from "../types";
import { basemapNote, vectorTiles } from "./base";
import {
  BACKGROUND,
  BASE,
  BEARINGS,
  BUILDING,
  CONTROLLER,
  FALLBACK_ROOF,
  compass,
  GROUND,
  LV,
  MV,
  PITCH,
  groundOf,
  heightText,
  heightsById,
  isGrey,
  terrainDecoder,
  terrainText,
  turn,
  type Model3DHeights,
} from "./scene";

const HEIGHTS: Model3DHeights = {
  available: true,
  note: null,
  ids: ["a", "b"],
  height_m: [4.5, 3],
  measured: [true, false],
  counts: { total: 2, measured: 1, fallback: 1 },
  tags: { measured: "proxy", fallback: "default" },
  rule: {
    buffer_m: { value: 2, unit: "m", basis: "" },
    min_m: { value: 2, unit: "m", basis: "" },
    storey_m: { value: 3, unit: "m", basis: "" },
  },
  dataset: { id: "open-buildings-25d-temporal", version: "v1-2023-06-30", epoch: "2023-06-30" },
};

describe("the camera", () => {
  it("opens isometric and turns through four views a quarter turn at a time", () => {
    expect(PITCH).toBe(55);
    expect(BEARINGS[0]).toBe(45);
    const right = [45];
    for (let i = 0; i < 4; i++) right.push(turn(right[right.length - 1], 1));
    expect(right).toEqual([45, 135, 225, 315, 45]);
    expect(turn(45, -1)).toBe(315);
    expect(new Set(right)).toEqual(new Set(BEARINGS));
    // deck's -135 is the compass's 225
    expect([-135, -45, 0, 180, 405].map(compass)).toEqual([225, 315, 0, 180, 45]);
  });

  it("refuses free rotate and tilt by mouse, touch and keyboard, and keeps pan and zoom", () => {
    expect(CONTROLLER.dragRotate).toBe(false);
    expect(CONTROLLER.touchRotate).toBe(false);
    expect(CONTROLLER.keyboard).toEqual({ rotateSpeedX: 0, rotateSpeedY: 0 });
    expect(CONTROLLER.dragPan && CONTROLLER.scrollZoom).toBe(true);
  });
});

describe("the buildings", () => {
  it("are drawn in two colours only, both neutral: white, and a pale roof for the convention", () => {
    expect(BUILDING).not.toEqual(FALLBACK_ROOF);
    expect(isGrey(BUILDING) && isGrey(FALLBACK_ROOF)).toBe(true);
  });

  it("take their height by id, and a building the answer does not name is one storey", () => {
    const h = heightsById(HEIGHTS);
    expect(h("a")).toEqual({ m: 4.5, measured: true });
    expect(h("b")).toEqual({ m: 3, measured: false });
    expect(h("not-in-the-answer")).toEqual({ m: 3, measured: false });
    expect(heightsById(null)("a")).toEqual({ m: 3, measured: false });
  });

  it("say where each height comes from, with its tag", () => {
    expect(heightText({ m: 4.5, measured: true }, HEIGHTS)).toBe(
      "Height 4.5 m, measured: Open Buildings 2.5D Temporal 2023 (proxy)",
    );
    expect(heightText({ m: 3, measured: false }, HEIGHTS)).toBe(
      "Height 3.0 m, drawn at 3 m a storey: no measured height (default)",
    );
  });
});

describe("the ground and the lines", () => {
  it("draw the base in greys only and the network in two colours", () => {
    for (const c of [...Object.values(BASE), BACKGROUND]) expect(isGrey(c)).toBe(true);
    expect(MV).not.toEqual(LV);
  });

  it("decode the terrain with the stated exaggeration", () => {
    // 412.25 m, Terrarium-encoded
    const v = 412.25 + 32768;
    const r = Math.floor(v / 256);
    const g = Math.floor(v - r * 256);
    const b = Math.floor((v - Math.floor(v)) * 256);
    const d = terrainDecoder(1.5);
    expect(r * d.rScaler + g * d.gScaler + b * d.bScaler + d.offset).toBeCloseTo(412.25 * 1.5, 6);
    // from the ground's lowest point: the relief alone, exaggerated
    const low = terrainDecoder(1.5, 390.9);
    expect(r * low.rScaler + g * low.gScaler + b * low.bScaler + low.offset).toBeCloseTo((412.25 - 390.9) * 1.5, 6);
    expect(terrainText({ available: true, note: "a surface model (trees and roofs included)", exaggeration: 1.5 })).toBe(
      "Terrain ×1.5, Copernicus GLO-30, a surface model (trees and roofs included)",
    );
    expect(terrainText({ available: false, note: "no elevation model here; the ground is drawn flat", exaggeration: 1.5 })).toBe(
      "Terrain: no elevation model here; the ground is drawn flat",
    );
  });

  it("colour each building's ground as the Network page reads the design", () => {
    const poly = { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] } as GeoJSON.Polygon;
    const b = (id: string, props: Record<string, unknown>) => ({ type: "Feature", geometry: poly, properties: { id, ...props } });
    const L: Record<string, FC> = {
      "block2/buildings": {
        type: "FeatureCollection",
        features: [
          b("h1", { class: "residential" }),
          b("h2", { class: "residential" }),
          b("shop", { class: "commercial" }),
          b("school", { class: "public" }),
          b("shed", { class: "ancillary" }),
        ],
      } as FC,
      "block7/drops": { type: "FeatureCollection", features: [b("h1", {})] } as FC,
    };
    const rows = [
      { id: "h1", customer_class: "residential", households: 1 },
      { id: "h2", customer_class: "residential", households: 1 },
    ] as unknown as DemandBuilding[];
    const of = groundOf(L, rows, { loads: [{ building_id: "shop" }] });
    const props = (id: string) => L["block2/buildings"].features.find((f) => f.properties?.id === id)?.properties ?? {};
    expect(["h1", "h2", "shop", "school", "shed"].map((id) => of(props(id)))).toEqual([
      "connected",
      "not_connected",
      "productive",
      "public",
      "other",
    ]);
    expect(Object.keys(GROUND)).toHaveLength(5);
  });
});

describe("the base map", () => {
  it("is the style's vector source, found through its TileJSON", async () => {
    const answers: Record<string, unknown> = {
      style: { sources: { shade: { type: "raster", tiles: ["r/{z}/{x}/{y}.png"] }, omt: { type: "vector", url: "https://h/api/basemap/planet" } } },
      "https://h/api/basemap/planet": { tiles: ["https://h/api/basemap/planet/v/{z}/{x}/{y}.pbf"] },
    };
    const get = (async (url: string) => ({
      json: async () => answers[url.endsWith("/style") ? "style" : url],
    })) as unknown as typeof fetch;
    expect(await vectorTiles("/style", get)).toBe("https://h/api/basemap/planet/v/{z}/{x}/{y}.pbf");
  });

  it("says it did not load in the map's own words, and the view draws on its plain background", () => {
    expect(basemapNote("https://tiles.example/styles/positron", "TypeError: Failed to fetch")).toBe(
      "The basemap did not load from tiles.example (TypeError: Failed to fetch); a plain background is shown.",
    );
  });
});
