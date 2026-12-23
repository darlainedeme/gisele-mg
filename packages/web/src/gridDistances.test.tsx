import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { GridDistanceTiles, GridEvidence, breakevenSensitivityRows, distanceText, gridDistanceLabel, gridReading, gridSourceLabel, gridVerdict, readingText } from "./gridDistances";
import { BusinessGrid, lensRow } from "./pages/BusinessGrid";
import type { ContextSheet, Value } from "./types";
import type { Study } from "./study";
import type { Sizing } from "./sizing";

const value = (km: number | null): Value<number | null> => ({
  value: km, status: "computed", unit: "km", tag: "proxy", sources: [], band: null, note: null,
});
const sheet = (osm: number | null, predicted: number | null, status = "computed") => ({
  indicators: [["grid.mapped", osm], ["grid.mv_model", predicted]].flatMap(([key, km]) => ["centroid", "edge"].map((basis) => ({
    key: `${key}.${basis}_km`, value: { ...value(km as number | null), status },
  }))),
}) as ContextSheet;

function alternatives(osm: number | null, predicted: number | null) {
  const distances = [["current", osm], ["gridfinder", predicted]].filter(([, km]) => km !== null).map(([key, km]) => ({ key, km }));
  const study = { lensView: () => ({
    unswapped: {}, blocks: { block9: { grid_comparison: { distances } } }, swapped: false,
  }) } as unknown as Study;
  return renderToStaticMarkup(<BusinessGrid rows={[lensRow(study, "planner")]} sizing={{ state: "absent" } as Sizing} />);
}

describe("the grid distance evidence", () => {
  it("keeps both Riverbend source distances labelled in tiles, evidence and business alternatives", () => {
    // the evidence names its source; Business model's grid names the layer in plain words
    for (const html of [renderToStaticMarkup(<GridEvidence sheet={sheet(132.6, 7.1)} />), alternatives(132.6, 7.1)]) {
      expect(html).toMatch(/crowdsourced map of existing lines|mapped existing lines/);
      expect(html).toContain("predicted MV line (an estimate)");
      expect(html).toContain("132.6");
      expect(html).toContain("7.1");
      expect(html).not.toContain("not assessed");
    }
    // Context's tiles name the layers in a reader's words
    const tiles = renderToStaticMarkup(<GridDistanceTiles sheet={sheet(132.6, 7.1)} />);
    expect(tiles).toContain("mapped connection point (MV line or substation)");
    expect(tiles).toContain("predicted MV line (an estimate)");
    expect(tiles).not.toMatch(/OpenStreetMap|gridfinder/);
    expect(tiles).toContain("132.6");
    expect(tiles).toContain("7.1");
    expect(tiles).not.toContain("not assessed");
  });

  it.each([[132.6, null], [null, 7.1]])("shows one source and marks the other not assessed (%s, %s)", (osm, predicted) => {
    for (const html of [renderToStaticMarkup(<GridDistanceTiles sheet={sheet(osm, predicted)} />), renderToStaticMarkup(<GridEvidence sheet={sheet(osm, predicted)} />), alternatives(osm, predicted)]) {
      expect(html).toMatch(/crowdsourced map of existing lines|mapped connection point|mapped existing lines/);
      expect(html).toContain("predicted MV line");
      expect(html.match(/not assessed/g)).toHaveLength(1);
      expect(html).toContain(String(osm ?? predicted));
    }
  });

  it("marks both sources not assessed when absent, null, unavailable or not yet computed", () => {
    for (const s of [undefined, { indicators: [] } as unknown as ContextSheet, sheet(null, null), sheet(132.6, 7.1, "unavailable"), sheet(132.6, 7.1, "not_yet_computed")]) {
      const html = renderToStaticMarkup(<GridEvidence sheet={s} />);
      expect(html.match(/not assessed/g)).toHaveLength(2);
      expect(html).not.toMatch(/132.6|7.1|0 km/);
      if (s) expect(renderToStaticMarkup(<GridDistanceTiles sheet={s} />).match(/not assessed/g)).toHaveLength(2);
    }
    expect(alternatives(null, null).match(/not assessed/g)).toHaveLength(2);
    for (const km of [undefined, null, NaN, Infinity, "7"]) expect(distanceText(km)).toBe("not assessed");
    expect(distanceText(0)).toBe("0 km");
  });

  it("labels historical, HV and published sources without guessing an unknown layer", () => {
    expect(gridDistanceLabel({ key: "as_of", label: "OpenStreetMap as of 2020" })).toContain("crowdsourced map of existing lines, as of 2020");
    // the lexicon's name
    expect(gridDistanceLabel({ key: "hv_corridor" })).toBe("High-voltage corridor (needs a new substation)");
    expect(gridDistanceLabel({ key: "named", label: "Plan", source: "utility plan" })).toBe("Plan (utility plan)");
    expect(gridDistanceLabel({ label: "Old distance" })).toContain("layer not recorded");
    const comparison = { verdict: "At 133 km from mapped grid.", distances: [{ key: "current", label: "mapped grid", km: 133 }] };
    const before = JSON.stringify(comparison);
    expect(gridVerdict(comparison)).toBe("At 133 km from connection point in the crowdsourced map of existing lines.");
    expect(JSON.stringify(comparison)).toBe(before);
  });

  it("names mapped, predicted and published grid sources in reader words", () => {
    expect(gridSourceLabel("osm")).toBe("crowdsourced map of existing lines");
    expect(gridSourceLabel("gridfinder")).toBe("predicted lines");
    expect(gridSourceLabel("worldbank-africa-grid-20170906")).toBe("World Bank open grid map");
    expect(gridSourceLabel("internal_row_412")).toBeNull();
  });
});

describe("the break-even's terrain sensitivity and stress", () => {
  it("shows terrain alone and the labelled stress on 06's sourced lines", () => {
    const rows = breakevenSensitivityRows({
      terrain_sensitivity: { terrain: [1.0, 1.6], breakeven_km: [5.1, 3.19], rule: "" },
      combined_adverse_stress: { per_km_usd: 64597.04, multiple_of_central: 2.5137, breakeven_km: 2.03, label: "" },
    });
    expect(rows).toEqual([
      ["Terrain 1.00 to 1.60, MV line at its central", "5.1 km to 3.2 km"],
      ["Combined adverse stress, MV line's high times terrain's high (2.51 times the central)", "2 km, not a band"],
    ]);
  });

  it("shows nothing for a run on the v5 catalogue", () => {
    expect(breakevenSensitivityRows({ breakeven_km: 3.25, breakeven_band_km: [0.91, 8.13] })).toEqual([]);
    expect(breakevenSensitivityRows({ terrain_sensitivity: null, combined_adverse_stress: null })).toEqual([]);
  });
});

describe("too close to call inside the MV rate's band", () => {
  const band = [2.633, 10.435];
  it("reads the three cases, the band's ends inside", () => {
    expect(gridReading(132.6, band)).toBe("mini-grid");
    expect(gridReading(6.5, band)).toBe("too close to call");
    expect(gridReading(0.0, band)).toBe("grid");
    expect(gridReading(2.633, band)).toBe("too close to call");
    expect(gridReading(10.435, band)).toBe("too close to call");
    for (const [km, b] of [[null, band], [6.5, null], [6.5, [2.6]], [6.5, [null, 10.4]], [NaN, band]] as [unknown, unknown][]) {
      expect(gridReading(km, b)).toBeNull();
    }
  });

  it("gives the band with the close reading", () => {
    expect(readingText(6.5, band)).toBe("too close to call (band 2.6 to 10.4 km)");
    expect(readingText(132.6, band)).toBe("mini-grid (beyond the band's 10.4 km)");
    expect(readingText(0.0, band)).toBe("grid (below the band's 2.6 km)");
    expect(readingText(6.5, null)).toBeNull();
  });

  function rows(lens: "planner" | "investor") {
    const study = { lensView: () => ({
      unswapped: {},
      blocks: { block9: { grid_comparison: {
        headline_distance: "current",
        winner_at_headline: "mini-grid",
        breakeven_band_km: band,
        distances: [{ key: "current", km: 132.6 }, { key: "gridfinder", km: 6.5 }],
      } } },
      swapped: false,
    }) } as unknown as Study;
    return renderToStaticMarkup(<BusinessGrid rows={[lensRow(study, lens)]} sizing={{ state: "absent" } as Sizing} />);
  }

  it("names each layer with its reading in the business grid's verdict", () => {
    const investor = rows("investor");
    // each layer by its plain name
    expect(investor).toContain("at mapped existing lines, the headline: a mini-grid");
    expect(investor).toContain("predicted lines (estimate): too close to call (band 2.6 to 10.4 km)");
    // a run before the two-layer build has no stored layers, so no flag
    expect(investor).not.toContain("predicted-grid-flag");
    expect(investor).not.toMatch(/flip/);
    // the planner's cell names no winner: its distances stay as they were
    expect(rows("planner")).toContain("mapped existing lines: 132.6 km; predicted MV line (an estimate): 6.5 km)");
  });
});

