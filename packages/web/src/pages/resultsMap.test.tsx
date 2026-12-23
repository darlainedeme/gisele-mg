// The Results map's Map sub-page: every layer the run stored, grouped by theme, each
// shown, faded or hidden in the map's key, drawn areas under lines under points until the reader
// brings one on top, with plain hovers and nothing computed.
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Layer } from "@deck.gl/core";
import type { PageProps } from "../App";
import type { FC } from "../types";

const map = vi.hoisted(() => ({ layers: [] as Layer[], showTiles: undefined as boolean | undefined }));
vi.mock("./maps", async (original) => ({
  ...(await original<typeof import("./maps")>()),
  usePageMap: (_set: unknown, layers: Layer[], _hint: unknown, _legend: unknown, extra: { showTiles?: boolean }) => {
    map.layers = layers;
    map.showTiles = extra.showTiles;
  },
}));
vi.mock("../map/MapView", async () => {
  const { GeoJsonLayer } = await import("@deck.gl/layers");
  return { siteLayer: (g: unknown, id = "site") => (g ? [new GeoJsonLayer({ id, data: { type: "Feature", geometry: g, properties: {} } as unknown as GeoJSON.Feature })] : []) };
});
vi.mock("../api", () => ({ api: {}, apiUrl: (p: string) => `http://x${p}` }));
vi.mock("./demandHeat", () => ({
  heatColor: () => [0, 0, 0],
  heatLayers: () => [],
  heatTooltip: () => null,
  useDemandDownload: () => null,
}));
import {
  DRAW_ORDER,
  RESULT_LAYERS,
  ResultsMap,
  available,
  drawn,
  lengthKm,
  mapCounts,
  openDefs,
  openLegend,
  townDef,
  resetShown,
  setMode,
  tipOf,
  toFront,
  type Ctx,
} from "./resultsMap";

const fc = (type: string, coordinates: unknown, properties: Record<string, unknown> = {}): FC =>
  ({ type: "FeatureCollection", features: [{ type: "Feature", geometry: { type, coordinates }, properties }] }) as unknown as FC;
const square = [[[0, 0], [0.001, 0], [0.001, 0.001], [0, 0.001], [0, 0]]];
const line = [[0, 0], [0.01, 0]];

const L: Record<string, FC> = {
  "block1/grid": fc("LineString", line, { feature: "line", source: "gridfinder", voltage_class: "MV", voltage_kv: null }),
  "block2/buildings": fc("Polygon", square, { class: "residential", subtype: "house", households: 1, area_m2: 55.01, homestead: "h1" }),
  "block2/homesteads": fc("Polygon", square, { buildings: 2, households: 1, homestead: "h1", dropped: false }),
  "block2/sections": fc("Polygon", square, { section: 0, buildings: 142, households: 90 }),
  "block4/loads": fc("Point", [0, 0], { type_name: "Retail shop", daily_kwh: 0.379, rated_kw: 0.35, status: "existing_untyped" }),
  "block5/plots": fc("Polygon", square, { rank: 1, area_m2: 2990, landcover: "grassland" }),
  "block7/backbone": fc("LineString", line, { feeder: 0, conductor: "ABC 4x50" }),
  "block7/drops": fc("LineString", line, { drop_m: 36.9 }),
  "block7/power_house": fc("Point", [0, 0], { feeders: 5 }),
};

function study(layers: Record<string, FC> = L) {
  return {
    layers,
    blocks: {},
    blockRun: {},
    site: { geometry: { type: "Polygon", coordinates: square } },
    status: { blocks: [], run: { params: {} } },
    swapped: false,
    lens: "planner",
    lensView: () => ({ blocks: {}, unswapped: {}, swapped: false }),
    runId: "r_1",
  } as unknown as PageProps["study"];
}

function props(layers: Record<string, FC> = L): PageProps {
  return { study: study(layers), bundle: "central", tab: "map", setMap: () => undefined, go: () => undefined, config: { tiles: [] } } as unknown as PageProps;
}

const ctx = (layers: Record<string, FC> = L): Ctx => ({ L: layers, site: { type: "Polygon", coordinates: square } as GeoJSON.Polygon, ph: undefined, drawing: null, heat: null, tiles: false });

afterEach(() => resetShown());

describe("the Results map's Map", () => {
  it("groups the run's layers by theme, in the left menu's order, leaving out what the run did not store", () => {
    const groups = available(ctx());
    expect(groups.map((g) => g.theme.id)).toEqual(["place", "community", "demand", "resource", "network"]);
    expect(groups.find((g) => g.theme.id === "community")!.layers.map((d) => d.id)).toEqual(["buildings", "homesteads", "sections"]);
    // no protected area, no route, no MV line in this run: none listed
    const ids = groups.flatMap((g) => g.layers.map((d) => d.id));
    expect(ids).not.toContain("protected");
    expect(ids).not.toContain("mv");
    expect(ids).not.toContain("national");
  });

  it("lists every layer once in the drawing order, each with a source and the sub-page that explains it", () => {
    expect(new Set(RESULT_LAYERS.map((d) => d.id)).size).toBe(RESULT_LAYERS.length);
    // every layer has its place in the drawing order; the nearest town, a layer of the run's
    // manifest, has one too
    // and so do the risk register's hazards (riskLayers.ts)
    expect([...DRAW_ORDER].sort()).toEqual([...RESULT_LAYERS.map((d) => d.id), "town", "risk-flood", "risk-tree", "risk-heritage"].sort());
    for (const d of RESULT_LAYERS) {
      expect(d.source.length, d.id).toBeGreaterThan(0);
      expect(d.where.words.length, d.id).toBeGreaterThan(0);
    }
  });

  it("draws areas under lines under points, and a layer brought on top over all of them", () => {
    const shown = (defs: typeof RESULT_LAYERS) => defs.map((d) => d.id);
    setMode("homesteads", "show");
    const before = shown(drawn(available(ctx()).flatMap((g) => g.layers)));
    expect(before.indexOf("buildings")).toBeLessThan(before.indexOf("lv"));
    expect(before.indexOf("lv")).toBeLessThan(before.indexOf("power"));
    toFront("homesteads");
    const after = shown(drawn(available(ctx()).flatMap((g) => g.layers)));
    expect(after.at(-1)).toBe("homesteads");
  });

  it("draws the shown layers at their opacity, hides the hidden ones, and counts them for the sentence", () => {
    renderToStaticMarkup(<ResultsMap {...props()} />);
    const ids = map.layers.map((l) => l.id);
    expect(ids).toContain("rm-buildings");
    expect(ids).toContain("rm-backbone");
    // off when the page opens: homesteads, sections and plots
    expect(ids).not.toContain("rm-homesteads");
    expect(ids).not.toContain("rm-sections");
    expect(mapCounts(study())).toEqual({ layers: 11, themes: 5, shown: 7 });
    setMode("homesteads", "faint");
    setMode("buildings", "hide");
    renderToStaticMarkup(<ResultsMap {...props()} />);
    const faint = map.layers.find((l) => l.id === "rm-homesteads")!;
    expect(faint.props.opacity).toBeCloseTo(0.25);
    expect(map.layers.map((l) => l.id)).not.toContain("rm-buildings");
    expect(mapCounts(study())).toEqual({ layers: 11, themes: 5, shown: 7 });
  });

  it("lists each theme's layers with where each comes from and a link to the sub-page that explains it", () => {
    const html = renderToStaticMarkup(<ResultsMap {...props()} />);
    expect(html).toContain("The place (2)");
    expect(html).toContain("The network (3)");
    expect(html).toContain("Context, The grid");
    expect(html).toContain("Mapped lines (crowdsourced)");
    expect(html).toContain("Settings, Data and licences");
    expect(html).toContain("3D model");
  });

  it("says so when no layer has landed, and draws nothing", () => {
    const html = renderToStaticMarkup(<ResultsMap {...{ ...props({}), study: { ...study({}), site: null } as unknown as PageProps["study"] }} />);
    expect(html).toContain("No layer of this study has landed yet");
    expect(map.layers).toEqual([]);
  });

  it("names a feature in plain words, never by a field's code", () => {
    const b = tipOf("rm-buildings", { class: "residential", subtype: "house", households: 2, area_m2: 55.01, lit: true })!;
    expect(b).toBe("Building · residential, house · 2 households · 55 m² · lit at night");
    expect(tipOf("rm-grid", { feature: "line", source: "gridfinder", voltage_class: "MV" })).toContain("predicted lines");
    expect(tipOf("rm-productive", { type_name: "Retail shop", daily_kwh: 0.379, rated_kw: 0.35, status: "existing_untyped" })).toBe(
      "Retail shop · 0.4 kWh a day · 0.35 kW rated · found on the ground",
    );
    expect(tipOf("rm-backbone", { feeder: 0, conductor: "ABC 4x50" })).toContain("Low-voltage feeder 1");
    expect(tipOf("rm-facilities", { name: "Escola", category: "school", class: "primary", from: "official list" })).toBe("Escola · school, primary · from the official list");
    for (const t of [b, tipOf("rm-homesteads", { buildings: 2, households: 1 })!]) expect(t).not.toMatch(/_|homestead_role|area_m2/);
  });

  it("measures a line layer's length along the ground", () => {
    // a hundredth of a degree of longitude on the equator is about 1.11 km
    expect(lengthKm(fc("LineString", line))).toBeCloseTo(1.112, 2);
    expect(lengthKm(undefined)).toBe(0);
  });
});

describe("the satellite and open-data layers (the manifest)", () => {
  const ramp = { type: "ramp" as const, unit: "m", span: "the band's 2nd to 98th percentile", stops: [{ value: 388.7, colour: "#333399" }, { value: 460.85, colour: "#ffffff" }] };
  const manifest = {
    version: 1,
    layers: [
      { id: "elevation-dem", layer: "elevation", band: "dem", title: "Elevation", theme: "terrain", pages: [{ page: "context/terrain", on: true }], kind: "raster" as const, url: "/api/runs/r_1/tiles/elevation-dem.pmtiles", min_zoom: 9, max_zoom: 13, bounds_wgs84: [36.75, -13.7, 36.81, -13.65] as [number, number, number, number], legend: ramp, source: { attribution: "Copernicus DEM GLO-30", licence: "free" } },
      { id: "night_lights-2014", layer: "night_lights", band: "2014", title: "Night lights by year (harmonised)", theme: "light", pages: [{ page: "context/night-lights", on: true }], kind: "raster" as const, url: "/api/runs/r_1/tiles/night_lights-2014.pmtiles", legend: ramp },
      { id: "night_lights-2023", layer: "night_lights", band: "2023", title: "Night lights by year (harmonised)", theme: "light", pages: [{ page: "context/night-lights", on: true }], kind: "raster" as const, url: "/api/runs/r_1/tiles/night_lights-2023.pmtiles", legend: ramp },
      { id: "land_cover-2021", layer: "land_cover", band: "2021", title: "Land cover (ESA WorldCover)", theme: "land", pages: [{ page: "nowhere/x", on: true }], kind: "raster" as const, url: "/api/runs/r_1/tiles/land_cover-2021.pmtiles", legend: { type: "classes" as const, classes: [{ value: 10, label: "Tree cover", colour: "#006400" }, { value: 40, label: "Cropland", colour: "#f096ff" }] } },
      { id: "wealth-cells", layer: "wealth", band: "rwi", title: "Relative wealth index, 2.4 km cells", theme: "people", pages: [{ page: "context/wealth", on: true }], kind: "vector" as const, data: fc("Polygon", square, { rwi: -0.31, error: 0.22, colour: "#ab5c3e" }), legend: ramp },
    ],
  };

  it("names each layer in plain words, a series by its year, each linked to the sub-page that explains it", () => {
    const defs = openDefs(manifest);
    expect(defs.map((d) => d.title)).toEqual(["Ground height", "Night-time lights, 2014", "Night-time lights, 2023", "Land cover", "Relative wealth (estimated)"]);
    expect(defs.every((d) => d.theme === "open" && d.on === false)).toBe(true);
    expect(defs[0].where).toEqual({ page: "context", tab: "terrain", words: "Context, Terrain" });
    // a sub-page the app does not have sends the reader to the sources' list
    expect(defs[3].where.page).toBe("settings");
    expect(defs[0].source).toBe("Copernicus DEM GLO-30, free");
    expect(openDefs(null)).toEqual([]);
  });

  it("draws a raster from its archive's tiles and the wealth cells in their colours, under the run's own layers", () => {
    const defs = openDefs(manifest);
    const raster = defs[0].build(ctx())[0];
    expect(raster.id).toBe("rm-open-elevation-dem");
    expect(raster.props).toMatchObject({ minZoom: 9, maxZoom: 13, tileSize: 256, extent: [36.75, -13.7, 36.81, -13.65] });
    expect(defs[4].build(ctx())[0].id).toBe("rm-open-wealth-cells");
    setMode("open-elevation-dem", "show");
    const order = drawn([...available(ctx(), defs).flatMap((g) => g.layers)]).map((d) => d.id);
    expect(order.indexOf("open-elevation-dem")).toBeLessThan(order.indexOf("site"));
    expect(tipOf("rm-open-wealth-cells", { rwi: -0.31, error: 0.22 }, defs)).toBe("Relative wealth -0.31, give or take 0.22 (from -1.5, poorer, to 1.5, wealthier)");
  });

  it("draws the biomass reading's feedstock cells with their disk, says what each holds, and says so where a layer holds none", () => {
    // The shape: each cell its value, each crop's tonnes and its share inside the reading's disk
    const disk = { centre: [36.78, -13.68], radius_km: 5.572, reach_km: 5, geometry: { type: "Polygon", coordinates: [square] } };
    const feed = (id: string, layer: string, props: Record<string, unknown>) => ({
      id,
      layer,
      band: id,
      title: id,
      theme: "resource",
      pages: [{ page: "resource/biomass", on: true }],
      kind: "vector" as const,
      data: fc("Polygon", square, props),
      legend: { type: "ramp" as const, unit: "tonnes of cereal a year, as reported", stops: [{ value: 0, colour: "#ffffe5" }, { value: 1142, colour: "#004529" }] },
      disk,
    });
    const m = {
      layers: [
        feed("feedstock-cereals", "feedstock_cereals", { value: 455.76 + 59.58, by: { maize_t: 455.76, sorghum_t: 59.58, rice_t: 0 }, in_disk: 0.62, colour: "#41ab5d" }),
        feed("feedstock-cattle", "feedstock_cattle", { value: 0.12, in_disk: 0.62, colour: "#fff5eb" }),
      ],
    };
    const [cereals, cattle] = openDefs(m);
    expect([cereals.title, cattle.title]).toEqual(["Cereal production, 2020 (MapSPAM)", "Cattle, 2015 (GLW4)"]);
    expect(cereals.holds(ctx())).toBe("1 cell, and the 5.6 km disk the biomass reading counts");
    expect(cereals.build(ctx()).map((l) => l.id)).toEqual(["rm-open-feedstock-cereals", "rm-open-feedstock-cereals-disk"]);
    expect(cereals.legend(ctx()).map((x) => x[0])).toEqual(["0 to 1142 tonnes of cereal a year, as reported", "the disk the biomass reading counts"]);
    expect(tipOf("rm-open-feedstock-cereals", { value: 515.34, by: { maize_t: 455.76, sorghum_t: 59.58, rice_t: 0 }, in_disk: 0.62 }, [cereals])).toBe(
      "Cereals: 515 t a year, as reported (maize 456, sorghum 60); 62% of the cell inside the disk the reading counts",
    );
    // The words where a layer holds nothing, never a near-empty legend
    expect(cattle.holds(ctx())).toBe("no cattle recorded here in GLW4: under one head in any cell");
    expect(cattle.legend(ctx())).toEqual([]);
  });

  it("keys a ramp as one gradient from its first value to its last, and classes one by one", () => {
    expect(openLegend(manifest.layers[0])).toEqual([["389 to 461 m", "linear-gradient(90deg, #333399, #ffffff)"]]);
    expect(openLegend(manifest.layers[3])).toEqual([
      ["Tree cover", "#006400"],
      ["Cropland", "#f096ff"],
    ]);
  });
});

describe("the nearest town (the manifest)", () => {
  const town = {
    name: "Funhalouro",
    people: 23219,
    distance_km: 6.98,
    line: { type: "LineString" as const, coordinates: [[36.78, -13.68], [36.83, -13.63]] },
  };

  it("is a layer of the place: the line from the site's edge, its point, and the figure in words", () => {
    const [d] = townDef({ layers: [], nearest_town: town });
    expect(d.theme).toBe("place");
    expect(d.on).toBe(true);
    expect(d.holds(ctx())).toBe("Funhalouro, 23,219 people, 6.98 km from the site's edge");
    expect(d.build(ctx()).map((l) => l.id)).toEqual(["rm-town", "rm-town-point"]);
    expect(tipOf("rm-town", { name: "Funhalouro" }, [d])).toBe("Nearest town: Funhalouro, 23,219 people, 6.98 km from the site's edge");
    expect(openDefs({ layers: [], nearest_town: town }).map((x) => x.id)).toEqual(["town"]);
  });

  it("is left out where the town is inside the site, or the atlas holds none", () => {
    expect(townDef({ layers: [], nearest_town: { ...town, distance_km: 0, line: null } })).toEqual([]);
    expect(townDef({ layers: [], nearest_town: null })).toEqual([]);
    expect(townDef({ layers: [] })).toEqual([]);
  });
});

