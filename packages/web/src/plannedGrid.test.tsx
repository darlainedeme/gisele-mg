// The planned grid on the map and the Context page: planned lines dotted, under construction
// dash-dot, under study faint and dotted, in the voltage colours the grid already uses, never the
// dash of gridfinder's modelled lines; the distances beside the existing grid's; every source named
// with its date.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import {
  PLANNED_DASH,
  PLANNED_STATUSES,
  PlannedGridLegend,
  plannedLadder,
  plannedLinePaint,
  plannedTileLayers,
  withPlannedRows,
} from "./plannedGrid";

const GRIDFINDER_DASH = [2, 2]; // MapView's modelled-line dash

function row(key: string, value: number | null, status = "computed") {
  return {
    key,
    section: "3.1 Grid and plan",
    label: `Distance to the nearest ${key}`,
    value: { value, unit: "km", tag: "proxy", status, sources: ["grid-planned@v1-test"], note: "n" },
  };
}

describe("the planned grid's line styles", () => {
  it("dots planned lines, dash-dots those under construction, and never borrows gridfinder's dash", () => {
    expect(PLANNED_STATUSES).toEqual(["planned", "under_construction", "under_study"]);
    expect(PLANNED_DASH.planned).toEqual([0.5, 2]);
    expect(PLANNED_DASH.under_construction).toEqual([4, 2, 0.5, 2]);
    expect(PLANNED_DASH.under_study).toEqual([0.5, 4]);
    for (const s of PLANNED_STATUSES) expect(PLANNED_DASH[s]).not.toEqual(GRIDFINDER_DASH);
  });

  it("paints in the grid's voltage colours, under study fainter", () => {
    const hv = plannedLinePaint("planned", "HV");
    expect(hv["line-color"]).toBe("#c0392b");
    expect(hv["line-dasharray"]).toEqual(PLANNED_DASH.planned);
    expect(plannedLinePaint("under_construction", "MV")["line-color"]).toBe("#e67e22");
    expect(plannedLinePaint("planned", "unknown")["line-color"]).toBe("#7f8c8d");
    expect(plannedLinePaint("under_study", "HV")["line-opacity"]).toBeLessThan(
      plannedLinePaint("planned", "HV")["line-opacity"],
    );
  });

  it("gives the national tiles one line layer a status, filtered on it", () => {
    const layers = plannedTileLayers("tiles-grid-planned-MOZ", "planned");
    expect(layers.map((l) => l.id)).toEqual([
      "tiles-grid-planned-MOZ-planned",
      "tiles-grid-planned-MOZ-under_construction",
      "tiles-grid-planned-MOZ-under_study",
    ]);
    for (const [i, l] of layers.entries()) {
      expect(l.type).toBe("line");
      expect(l.source).toBe("tiles-grid-planned-MOZ");
      expect(l["source-layer"]).toBe("planned");
      expect(JSON.stringify(l.filter)).toContain(`"${PLANNED_STATUSES[i]}"`);
      expect(l.paint["line-dasharray"]).toEqual(PLANNED_DASH[PLANNED_STATUSES[i]]);
    }
  });
});

describe("the planned grid on the Context page", () => {
  const rows = [
    row("grid.planned.hv.edge_km", 19.31),
    row("grid.planned.hv.centroid_km", 20.33),
    row("grid.under_construction.mv.edge_km", 7.74),
    row("grid.under_construction.mv.centroid_km", 8.85),
    row("grid.planned.mv.edge_km", null, "unavailable"),
    row("grid.planned.mv.centroid_km", null, "unavailable"),
  ];

  it("ladders the computed distances, planned first, MV before HV", () => {
    const items = plannedLadder(rows);
    expect(items.map((i) => [i.label, i.centre, i.edge])).toEqual([
      ["Planned HV line", 20.33, 19.31],
      ["MV line under construction", 8.85, 7.74],
    ]);
  });

  it("puts the rows in place of block 1's three placeholders", () => {
    const sheet = [
      row("grid.mapped.edge_km", 3.1),
      row("grid.planned.centroid_km", null, "not_yet_computed"),
      row("grid.under_construction.centroid_km", null, "not_yet_computed"),
      row("grid.under_study.centroid_km", null, "not_yet_computed"),
    ];
    const keys = withPlannedRows(sheet, rows).map((r) => r.key);
    expect(keys).toEqual(["grid.mapped.edge_km", ...rows.map((r) => r.key)]);
    // with no planned rows (the request failed or the country has none) the sheet stays
    expect(withPlannedRows(sheet, null)).toEqual(sheet);
  });

  it("leaves a block1/17 sheet, which holds the plan's rows itself, as it is", () => {
    const sheet = [row("grid.mapped.edge_km", 3.1), ...rows];
    expect(withPlannedRows(sheet, rows)).toEqual(sheet);
  });

  it("names every source with its date in the legend", () => {
    const html = renderToStaticMarkup(
      <PlannedGridLegend
        sources={[
          {
            source: "worldbank-africa-grid-20170906",
            source_date: "2017-09-06",
            licence: "CC-BY-4.0",
            link: "https://energydata.info/dataset/africa-electricity-transmission-and-distribution-grid-map-2017",
            features: 3,
          },
        ]}
      />,
    );
    expect(html).toContain("Planned line");
    expect(html).toContain("Under construction");
    expect(html).toContain("Under study");
    expect(html).toContain("worldbank-africa-grid-20170906");
    expect(html).toContain("2017-09-06");
    expect(html).toContain('stroke-dasharray="0.5 2"');
    expect(html).toContain('stroke-dasharray="4 2 0.5 2"');
  });
});
