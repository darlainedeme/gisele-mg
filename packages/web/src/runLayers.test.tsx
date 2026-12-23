import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RunLayersKey, bandWords } from "./components/RunLayersKey";
import { MAPSPAM_LICENCE } from "./content/licences";
import { feedstockTooltip, layersFor, rasterSpec, resourceWords, rgba, type RunLayer, type RunLayerManifest } from "./runLayers";

const raster = (id: string, layer: string, band: string, pages: [string, boolean][], extra: Partial<RunLayer> = {}): RunLayer => ({
  id, layer, band, title: layer, theme: "x", kind: "raster", url: `/api/runs/r/tiles/${id}.pmtiles`,
  pages: pages.map(([page, on]) => ({ page, on })),
  legend: { type: "ramp", unit: "m", span: "the band's 2nd to 98th percentile", stops: [{ value: 391, colour: "#000000" }, { value: 435, colour: "#ffffff" }] },
  source: { attribution: "Copernicus GLO-30", licence: "CC BY 4.0" },
  ...extra,
});

const manifest: RunLayerManifest = {
  version: 1,
  layers: [
    raster("elevation-dem", "elevation", "dem", [["context/terrain", true]]),
    raster("hillshade-dem", "hillshade", "dem", [["context/terrain", true], ["resource/sun", false]]),
    raster("night_lights-2019", "night_lights", "2019", [["context/night-lights", true]]),
    raster("night_lights-2023", "night_lights", "2023", [["context/night-lights", true]]),
    raster("built_up-2030", "built_up", "2030", [["context/growth", true]], { projected: true }),
    raster("built_up-2020", "built_up", "2020", [["context/growth", true]]),
  ],
};

describe("the run's own layers", () => {
  it("offers the land cover map, off, on Risks' hazards map for its tree cover", () => {
    const withCover: RunLayerManifest = { layers: [...manifest.layers, raster("land_cover-classes", "land_cover", "classes", [["context/land-cover", true]])] };
    expect(layersFor(withCover, "risks/hazards-on-the-map").map((o) => [o.layer.id, o.on])).toEqual([["land_cover-classes", false]]);
    expect(layersFor(withCover, "context/land-cover").map((o) => [o.layer.id, o.on])).toEqual([["land_cover-classes", true]]);
  });

  it("gives a sub-page its own layers on and offers the rest, and none to a page not named", () => {
    expect(layersFor(manifest, "context/terrain").map((o) => [o.layer.id, o.on])).toEqual([
      ["elevation-dem", true],
      ["hillshade-dem", true],
    ]);
    expect(layersFor(manifest, "resource/sun").map((o) => [o.layer.id, o.on])).toEqual([["hillshade-dem", false]]);
    expect(layersFor(manifest, "demand/baseline")).toEqual([]);
    expect(layersFor(null, "context/terrain")).toEqual([]);
    expect(layersFor({ status: "unavailable", layers: [] }, "context/terrain")).toEqual([]);
  });

  it("switches on one band of a layer read by year: the last observed, never a projection", () => {
    expect(layersFor(manifest, "context/night-lights").map((o) => [o.layer.id, o.on])).toEqual([
      ["night_lights-2023", true],
      ["night_lights-2019", false],
    ]);
    expect(layersFor(manifest, "context/growth").map((o) => [o.layer.id, o.on])).toEqual([
      ["built_up-2020", true],
      ["built_up-2030", false],
    ]);
  });

  it("draws a raster from its tiles, the hillshade faint, and no raster from a vector layer", () => {
    expect(rasterSpec(manifest.layers[1])).toMatchObject({ id: "hillshade-dem", opacity: 0.45, url: "/api/runs/r/tiles/hillshade-dem.pmtiles" });
    expect(rasterSpec(manifest.layers[0])?.opacity).toBe(0.75);
    expect(rasterSpec({ ...manifest.layers[0], kind: "vector" })).toBeNull();
    expect(rgba("#0072b2", 140)).toEqual([0, 114, 178, 140]);
  });

  it("keys each offered layer with its legend and source while shown", () => {
    const offered = layersFor(manifest, "context/terrain");
    const html = renderToStaticMarkup(<RunLayersKey offered={offered} shown={(id) => id === "elevation-dem"} toggle={() => undefined} />);
    expect(html).toContain("The run&#x27;s layers");
    expect(html).toContain("391 m");
    expect(html).toContain("Source: Copernicus GLO-30, CC BY 4.0");
    expect(renderToStaticMarkup(<RunLayersKey offered={[]} shown={() => false} toggle={() => undefined} />)).toBe("");
  });
});

// N9: Sun opened on PV output, one cell of about 1 km that fills the view, and Wind's 250 m cells
// blurred pale; each now keys its cells and its spread
describe("the resource layers on Sun and Wind", () => {
  const ramp = (lo: number, hi: number, unit: string) => ({
    legend: { type: "ramp" as const, unit, span: "the band's 2nd to 98th percentile", stops: [{ value: lo, colour: "#ffffb2" }, { value: hi, colour: "#bd0026" }] },
  });
  const pvout = raster("solar-PVOUT", "solar", "PVOUT", [["resource/sun", true]], ramp(4.44, 4.55, "kWh/kWp a day"));
  const ghi = raster("solar-GHI", "solar", "GHI", [["resource/sun", true]], ramp(5.45, 5.53, "kWh/m² a day"));
  const wind = raster("wind-wind", "wind", "wind", [["resource/wind", true]], ramp(3.4, 4.6, "m/s"));

  it("opens Sun on irradiation and offers PV output off, whichever the server lists first", () => {
    for (const layers of [[pvout, ghi], [ghi, pvout]])
      expect(layersFor({ layers }, "resource/sun").map((o) => [o.layer.id, o.on])).toEqual([
        ["solar-GHI", true],
        ["solar-PVOUT", false],
      ]);
  });

  it("draws a resource band near opaque, each cell as a block; every other band as before", () => {
    expect(rasterSpec(ghi)).toMatchObject({ opacity: 0.9, resampling: "nearest" });
    expect(rasterSpec(wind)).toMatchObject({ opacity: 0.9, resampling: "nearest" });
    expect(rasterSpec(manifest.layers[0])).not.toHaveProperty("resampling");
    expect(rasterSpec(manifest.layers[0])?.opacity).toBe(0.75);
  });

  it("says each resource band's cell size and how far apart the key's ends are, as P04 does", () => {
    expect(resourceWords(pvout)).toBe(
      "Its cells are about 1 km across, so close up each one shows as a block of one colour. Across the area drawn, the key's two ends are 2.5% apart, so the colours stretch a small difference.",
    );
    expect(resourceWords(ghi)).toContain("Its cells are about 250 m across");
    expect(resourceWords(ghi)).toContain("1.5% apart, so the colours stretch a small difference.");
    // a spread of 10% or more is said without the stretch's warning
    expect(resourceWords(wind)).toBe(
      "Its cells are 250 m across, so close up each one shows as a block of one colour. Across the area drawn, the key's two ends are 35.3% apart.",
    );
    expect(resourceWords(manifest.layers[0])).toBeNull();
    const html = renderToStaticMarkup(<RunLayersKey offered={layersFor({ layers: [wind] }, "resource/wind")} shown={() => true} toggle={() => undefined} />);
    expect(html).toContain("Its cells are 250 m across");
  });
});

describe("the biomass layers' hover", () => {
  const cereals: RunLayer = {
    id: "feedstock-cereals", title: "Cereal production", theme: "resource", kind: "vector",
    pages: [{ page: "resource/biomass", on: true }],
    disk: { radius_km: 5.572 },
  };
  const side = 1 / 12;
  const cell: GeoJSON.Feature = {
    type: "Feature",
    geometry: { type: "Polygon", coordinates: [[[0, 0], [side, 0], [side, side], [0, side], [0, 0]]] },
    properties: { value: 515.34, in_disk: 0.62, colour: "#41ab5d", by: { maize_t: 455.76, sorghum_t: 59.58 } },
  };

  it("shows the cell's tonnes, area and counted share in plain words, with the licence", () => {
    expect(feedstockTooltip(cereals, cell)).toBe([
      "This cell records 515.34 tonnes of cereal a year, as reported.",
      "This cell covers 8586.3 hectares.",
      "62% of this cell lies inside the 5.6 km circle the reading counts.",
      MAPSPAM_LICENCE,
    ].join("\n"));
  });

  it("keeps fractional cattle estimates and a zero share", () => {
    const cattle = { ...cereals, id: "feedstock-cattle", title: "Cattle" };
    const south = 60;
    const north = south + side;
    const cattleCell: GeoJSON.Feature = {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [[[0, south], [side, south], [side, north], [0, north], [0, south]]] },
      properties: { value: 0.12, in_disk: 0, colour: "#fff5eb" },
    };
    expect(feedstockTooltip(cattle, cattleCell)).toBe([
      "This cell has an estimated 0.12 head of cattle.",
      "This cell covers 4287.8 hectares.",
      "0% of this cell lies inside the 5.6 km circle the reading counts.",
    ].join("\n"));
  });

  it("can show the recorded share without a radius and stays scoped to feedstock cells", () => {
    expect(feedstockTooltip({ ...cereals, disk: undefined }, cell)).toContain("62% of this cell lies inside the circle the reading counts.");
    expect(feedstockTooltip(cereals, { ...cell, properties: { colour: "#41ab5d" } })).toBeNull();
    expect(feedstockTooltip(manifest.layers[0], cell)).toBeUndefined();
  });
});

describe("a layer's band in the key", () => {
  it("names a year or an epoch, never a dataset's code", () => {
    expect(bandWords({ title: "Night lights", band: "2020" })).toBe(", 2020");
    expect(bandWords({ title: "Built-up land", band: "1990-2000" })).toBe(", 1990-2000");
    expect(bandWords({ title: "Night lights, 2020", band: "2020" })).toBe("");
    expect(bandWords({ title: "Ground height (30 m)", band: "dem" })).toBe("");
    expect(bandWords({ title: "Relative wealth index, 2.4 km cells", band: "rwi" })).toBe("");
  });
});


describe("the Age pyramid's map", () => {
  const people: RunLayerManifest = {
    version: 1,
    layers: [
      raster("population-people", "population", "people", [["context/people", true]]),
      raster("population_ghsl-people", "population_ghsl", "people", [["context/people", false]]),
    ],
  };

  it("opens on the people map People opens on, where it drew the outline alone", () => {
    const offered = layersFor(people, "context/age-and-sex");
    expect(offered.map((o) => [o.layer.id, o.on])).toEqual([["population-people", true]]);
  });

  it("leaves People as the run lists it", () => {
    expect(layersFor(people, "context/people").map((o) => [o.layer.id, o.on])).toEqual([
      ["population-people", true],
      ["population_ghsl-people", false],
    ]);
  });
});
