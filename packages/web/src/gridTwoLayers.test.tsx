// The grid comparison against both grid layers. The mapped OpenStreetMap line (observed) stays the
// headline, gridfinder's predicted line (an estimate) is read beside it, each with its route, its
// band and its reading, and a flag when the predicted line is closer.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { LAYER_NAMES, PREDICTED_GRID, layerReadingText, layerRows, predictedFlagText } from "./gridDistances";
import { BusinessGrid, lensRow } from "./pages/BusinessGrid";
import { GridLegend } from "./pages/legends";
import type { Rec } from "./pages/common";
import type { Study } from "./study";
import type { Sizing } from "./sizing";

const FLAG =
  "Predicted grid (gridfinder, an estimate) is 0.9 km away, against 39.5 km on the mapped line; the reading against it is mini-grid. In Mozambique the mapped layers miss most of EDM's 33 kV network, and EDM lines have been confirmed near several towns where gridfinder draws one, so check on the ground before relying on the headline distance.";

const BAND = [0.71, 2.07];

function layer(over: Rec): Rec {
  return {
    key: "current",
    layer: "mapped",
    name: "OpenStreetMap",
    status: "observed",
    km: 39.5,
    route_km: 48.0,
    priced_km: 50.3,
    grid_per_connection_usd: 41234,
    breakeven_route_km: 1.44,
    breakeven_band_route_km: BAND,
    breakeven_km: 1.13,
    breakeven_band_km: [0.56, 1.63],
    reading: "mini-grid",
    ...over,
  };
}

const LAYERS = [
  layer({}),
  layer({
    key: "gridfinder",
    layer: "predicted",
    name: "gridfinder",
    status: "estimate",
    km: 0.9,
    route_km: 2.5,
    priced_km: 2.7,
    grid_per_connection_usd: 3100,
    breakeven_km: 0.48,
    breakeven_band_km: [0.24, 0.69],
  }),
];

function comparison(withLayers: boolean): Rec {
  return {
    headline_distance: "current",
    winner_at_headline: "mini-grid",
    breakeven_band_km: [0.56, 1.63],
    distances: [
      { key: "current", km: 39.5 },
      { key: "gridfinder", km: 0.9 },
    ],
    ...(withLayers
      ? { layers: LAYERS, predicted_flag: { gridfinder_km: 0.9, mapped_km: 39.5, reading: "mini-grid", text: FLAG } }
      : {}),
  };
}

function render(lens: "planner" | "investor", withLayers = true): string {
  const study = {
    lensView: () => ({ unswapped: {}, blocks: { block9: { grid_comparison: comparison(withLayers) } }, swapped: false }),
  } as unknown as Study;
  return renderToStaticMarkup(<BusinessGrid rows={[lensRow(study, lens)]} sizing={{ state: "absent" } as Sizing} />);
}

describe("both grid layers", () => {
  it("names the predicted line an estimate and the mapped line observed", () => {
    expect(PREDICTED_GRID).toBe("predicted MV line (an estimate)");
    expect(LAYER_NAMES).toEqual({
      current: "crowdsourced map of existing lines",
      as_of: "crowdsourced map of existing lines",
      gridfinder: "predicted lines",
    });
  });

  it("reads each layer's route against the band in km of route", () => {
    expect(layerReadingText(LAYERS[0])).toBe("mini-grid (50.3 km of route, beyond the band's 2.1 km)");
    expect(layerReadingText(layer({ reading: "grid", priced_km: 0.5, breakeven_band_route_km: [0.88, 2.55] }))).toBe(
      "grid (0.5 km of route, below the band's 0.9 km)",
    );
    expect(layerReadingText(layer({ reading: "too close to call", priced_km: 2.5, breakeven_band_route_km: [2.12, 6.38] }))).toBe(
      "too close to call (2.5 km of route, band 2.1 to 6.4 km)",
    );
    expect(layerReadingText(layer({ reading: null }))).toBeNull();
  });

  it("gives one row per stored layer, and none for a run before the build", () => {
    expect(layerRows(comparison(true))).toEqual([
      [
        "crowdsourced map of existing lines, from site edge",
        "39.5 km (50.3 km of route), grid USD 41,234/conn.: mini-grid (50.3 km of route, beyond the band's 2.1 km)",
      ],
      [
        "predicted lines, from site edge",
        "0.9 km (2.7 km of route), grid USD 3100/conn.: mini-grid (2.7 km of route, beyond the band's 2.1 km)",
      ],
    ]);
    const missing = { ...comparison(true), layers: [LAYERS[0], layer({ key: "gridfinder", name: "gridfinder", status: "estimate", km: null, priced_km: null, reading: null })] };
    expect(layerRows(missing)[1]).toEqual(["predicted lines, from site edge", "not assessed"]);
    expect(layerRows(comparison(false))).toEqual([]);
  });

  it("gives the stored flag's text, and none without it", () => {
    expect(predictedFlagText(comparison(true))).toContain("Predicted grid (an estimate) is 0.9 km away");
    expect(predictedFlagText(comparison(true))).not.toContain("gridfinder");
    expect(predictedFlagText(comparison(false))).toBeNull();
  });

  it("flags the predicted line beside the investor lens's headline verdict", () => {
    const html = render("investor");
    expect(html).toContain("at crowdsourced map of existing lines, the headline: a mini-grid");
    // the flag's whole text, as React escapes it, inside the flagged element
    expect(html).toContain('data-testid="predicted-grid-flag">Predicted grid (an estimate)');
  });

  it("gives each layer's distance and reading on the planner lens", () => {
    expect(render("planner")).toContain(
      "(site edge: crowdsourced map of existing lines 39.5 km, mini-grid; predicted lines 0.9 km, mini-grid)",
    );
  });

  it("keeps a run before the build as it was stored, with no flag", () => {
    const html = render("investor", false);
    expect(html).not.toContain("predicted-grid-flag");
    expect(html).toContain("predicted lines (estimate): ");
  });

  it("names gridfinder an estimate on the map legend", () => {
    const html = renderToStaticMarkup(<GridLegend />);
    // in a reader's words: the map's attribution names the dataset
    expect(html).toContain("MV line, predicted (an estimate)");
    expect(html).not.toMatch(/gridfinder|OSM/);
    expect(html).not.toContain("modelled (gridfinder)");
  });

  it("names gridfinder an estimate on every page that shows it", () => {
    const read = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8");
    // The grid's chart names its kinds as the map's legend does
    expect(read("./pages/Context.tsx")).toContain('"MV line, predicted (an estimate)"');
    expect(read("./pages/Context.tsx")).not.toContain('"predicted MV line (gridfinder)"');
    expect(read("./pages/Community.tsx")).toContain('"a predicted line (an estimate) within 100 m"');
    expect(read("./pages/servedRule.tsx")).toContain("a predicted power line or settlement atlas record nearby");
    expect(read("./answers.tsx")).toContain("the predicted line (an estimate) is much nearer than the mapped one");
    expect(read("./answers.tsx")).not.toContain("gridfinder's modelled line");
  });
});
