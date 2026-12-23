// Charts sized to the card, the map's message, Wealth's colours, and Trees and crops' own
// map.

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p, ApiError: class extends Error {} }));

import { fitTo, MIN_DRAW } from "./charts/fitWidth";
import { classUrl, keepColours, readClassUrl } from "./map/classTiles";
import { LAYER_PAGES, mapNotice } from "./mapNotice";
import { NARROW_PX, panelFit, WIDE_PX } from "./panelWidth";
import { RWI_SPAN, RWI_STOPS, rwiHex } from "./rwiMap";
import { cropLayer, cropTooltip, layersFor, rasterSpec, treesAndCrops, type RunLayer, type RunLayerManifest } from "./runLayers";

const raster = (over: Partial<RunLayer> = {}): RunLayer => ({
  id: "solar-GHI", layer: "solar", band: "GHI", title: "Global horizontal irradiation", theme: "resource", kind: "raster",
  url: "/api/runs/r/tiles/solar-GHI.pmtiles", min_zoom: 9, max_zoom: 10, pages: [{ page: "resource/sun", on: true }], ...over,
});
const landCover = raster({
  id: "land_cover-classes", layer: "land_cover", band: "classes", title: "Land cover", url: "/api/runs/r/tiles/land_cover-classes.pmtiles",
  pages: [{ page: "context/land-cover", on: true }],
  legend: { type: "classes", classes: [{ value: 10, label: "Tree cover", colour: "#006400" }, { value: 30, label: "Grassland", colour: "#ffff4c" }, { value: 40, label: "Cropland", colour: "#f096ff" }] },
});

describe("a chart is drawn for its box", () => {
  it("at the box's width, narrow or wide, never under the least, and at its own until measured", () => {
    expect(fitTo(400, null)).toBe(400);
    expect(fitTo(400, 900)).toBe(900);
    expect(fitTo(400, 382)).toBe(382);
    expect(fitTo(800, 382)).toBe(382);
    expect(fitTo(400, 59)).toBe(MIN_DRAW);
    expect(fitTo(160, 59)).toBe(160);
  });
  it("and the card is narrow by its own width", () => {
    expect([382, NARROW_PX, WIDE_PX - 1, WIDE_PX].map(panelFit)).toEqual(["narrow", "medium", "medium", "wide"]);
  });
});

describe("the map's message", () => {
  const at = (over: Partial<Parameters<typeof mapNotice>[0]>) =>
    mapNotice({ scope: "resource/sun", run: true, state: "drawn", shown: [raster()], opens: [raster()], rasters: {}, zoom: 12, ...over });
  it("says nothing where the layer is drawn, and nothing on a page with none", () => {
    expect(at({})).toBeNull();
    expect(at({ scope: "demand/price", state: "none", shown: [], opens: [] })).toBeNull();
    expect(at({ run: false, state: "asking", shown: [], opens: [] })).toBeNull();
    // the reader turned it off
    expect(at({ shown: [] })).toBeNull();
  });
  it("says what each page waits for, has not, or lost, so no map is blank without a word", () => {
    for (const scope of Object.keys(LAYER_PAGES)) {
      const none = { scope, shown: [], opens: [] };
      expect(at({ ...none, state: "asking" })?.kind).toBe("waiting");
      expect(at({ ...none, state: "working" })?.text).toContain("appears here by itself");
      expect(at({ ...none, state: "none" })?.kind).toBe("none");
      expect(at({ ...none, state: "lost" })).toMatchObject({ kind: "lost", again: true });
      expect(at({ ...none, state: "drawn" })?.text).toContain("could not be drawn");
    }
  });
  it("names a raster that failed, while it is read again and once it is given up on", () => {
    expect(at({ rasters: { "solar-GHI": "retrying" } })).toEqual({ kind: "waiting", text: "Global horizontal irradiation did not load. Trying again." });
    expect(at({ rasters: { "solar-GHI": "failed" } })).toEqual({ kind: "lost", text: "Global horizontal irradiation did not load.", again: true });
    expect(at({ rasters: { "wind-wind": "failed" } })).toBeNull();
  });
  it("asks for a closer look where the map is further out than the layer is drawn", () => {
    expect(at({ zoom: 6.5 })).toEqual({ kind: "zoom", text: "Zoom in to see the sun map." });
    expect(at({ zoom: 8.1 })).toBeNull();
  });
});

describe("Trees and crops' own map", () => {
  it("draws the land cover map's trees and cropland alone, and says which map it is", () => {
    const [own] = layersFor({ layers: [landCover] } as RunLayerManifest, "context/trees-and-crops");
    expect(own).toMatchObject({ on: true, layer: { id: "land_cover-trees-and-crops", title: "Tree cover and cropland, from the land cover map", keep: ["#006400", "#f096ff"] } });
    expect(own.layer.legend?.classes?.map((c) => c.label)).toEqual(["Tree cover", "Cropland"]);
    expect(rasterSpec(own.layer)?.keep).toEqual(["#006400", "#f096ff"]);
    // Land cover's own page keeps the map whole
    const [whole] = layersFor({ layers: [landCover] } as RunLayerManifest, "context/land-cover");
    expect(whole.layer).toBe(landCover);
  });
  it("names the land cover map where no class can be picked", () => {
    expect(treesAndCrops({ ...landCover, legend: undefined }).title).toBe("Land cover (the same map as Land cover)");
  });
  it("reads a tile in the colours kept alone", () => {
    const url = classUrl("https://x/api/runs/r/tiles/land_cover-classes.pmtiles?v=9", ["#006400", "#F096FF"]);
    expect(url).toBe("classes://006400-f096ff/https://x/api/runs/r/tiles/land_cover-classes.pmtiles?v=9");
    expect(readClassUrl(url)).toEqual({ keep: [0x006400, 0xf096ff], url: "https://x/api/runs/r/tiles/land_cover-classes.pmtiles?v=9" });
    expect(readClassUrl(`${url}/12/34/56`)?.url).toBe("https://x/api/runs/r/tiles/land_cover-classes.pmtiles?v=9/12/34/56");
    expect(readClassUrl("pmtiles://x")).toBeNull();
    const px = new Uint8ClampedArray([0, 100, 0, 255, 255, 255, 76, 255, 240, 150, 255, 255]);
    keepColours(px, [0x006400, 0xf096ff]);
    expect([px[3], px[7], px[11]]).toEqual([255, 0, 255]);
    // a see-through tile's pixel comes back from a canvas a step off its colour; a class does not
    const seen = new Uint8ClampedArray([0, 99, 0, 200, 0, 100, 200, 200, 239, 149, 255, 200]);
    keepColours(seen, [0x006400, 0xf096ff]);
    expect([seen[3], seen[7], seen[11]]).toEqual([200, 0, 200]);
  });
  it("offers the crops recorded around the site, with a cell's crops on the hover", () => {
    const cell = (t_yr: number) => ({ type: "Feature", geometry: { type: "Polygon", coordinates: [] }, properties: { t_yr, top_crops: [{ crop: "maize", t_yr: 40 }] } }) as GeoJSON.Feature;
    const l = cropLayer({ layer: { type: "FeatureCollection", features: [cell(100), cell(10)] }, attribution: "IFPRI", licence: "CC BY-SA" })!;
    expect(l).toMatchObject({ id: "crops-mapspam", kind: "vector", pages: [{ page: "context/trees-and-crops", on: false }] });
    expect(l.data!.features.map((f) => f.properties!.colour)).toEqual(["#006837", "#f7fcb9"]);
    expect(l.legend?.stops?.at(-1)?.value).toBe(100);
    expect(cropTooltip(l, l.data!.features[0])).toContain("100 tonnes of crops a year.\nLargest: maize 40 t.");
    expect(cropTooltip(landCover, cell(1))).toBeUndefined();
    expect(cropLayer({ layer: { type: "FeatureCollection", features: [] } })).toBeNull();
    expect(cropLayer(undefined)).toBeNull();
  });
});

describe("Wealth's colours", () => {
  const cells = (rwi: number) => ({ layers: [{ ...raster(), id: "wealth-cells", layer: "wealth", kind: "vector", pages: [{ page: "context/wealth", on: true }],
    legend: { type: "ramp", stops: [{ value: -1.5, colour: "#a50026" }, { value: 1.5, colour: "#006837" }] },
    data: { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "Polygon", coordinates: [] }, properties: { rwi, error: 0.3, colour: "#fffebe" } }] } }] }) as unknown as RunLayerManifest;
  const contrast = (hex: string) => {
    const lum = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((a, c, i) => a + c * [0.2126, 0.7152, 0.0722][i], 0);
    return (lum("#f8f4f0") + 0.05) / (lum(hex) + 0.05);
  };
  it("are the country map's, on the map and in its key, and the index is unchanged", () => {
    const [{ layer }] = layersFor(cells(-0.216), "context/wealth");
    const p = layer.data!.features[0].properties!;
    expect(p).toMatchObject({ rwi: -0.216, error: 0.3, colour: rwiHex(-0.216) });
    expect(layer.legend?.stops).toBe(RWI_STOPS);
    expect([RWI_STOPS[0].value, RWI_STOPS.at(-1)!.value]).toEqual(RWI_SPAN);
  });
  it("stand out from the map's pale ground where most places are", () => {
    // a middling index: the server's red to green gives about 1.1
    expect(contrast("#fffebe")).toBeLessThan(1.2);
    for (const v of [-1, -0.5, -0.216, 0, 0.3]) expect(contrast(rwiHex(v)), String(v)).toBeGreaterThan(2.4);
  });
});
