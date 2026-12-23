// The grid's chart names the nearest feature by its full reader name ("the under MV line"
// came of a kind's first word), and gives each line type the colour the map gives it, so a colour
// means one thing on both.

import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null, designLayers: () => [], designLegend: () => [] }));

import { plannedDistanceRows } from "../plannedGrid";
import type { ContextSheet } from "../types";
import { gridRows, gridTitle } from "./Context";
import { OI, gridColor, type RGB } from "./legends";

const KEYS = ["grid.mapped", "grid.mv_model", "grid.hv", "grid.substation", "grid.transformer", "grid.plant", "grid.unknown"];
const sheetOf = (only: string, km = 7.11): ContextSheet =>
  ({ indicators: KEYS.map((k) => ({ key: `${k}.centroid_km`, value: { status: "computed", value: k === only ? km : null, tag: "proxy" } })) }) as unknown as ContextSheet;

describe("The grid's chart title", () => {
  it("names each kind in full", () => {
    const want: Record<string, string> = {
      "grid.mapped": "Nearest: the mapped connection point, 7.1 km from the site's centre",
      "grid.mv_model": "Nearest: the predicted MV line, 7.1 km from the site's centre",
      "grid.hv": "Nearest: the mapped HV line, 7.1 km from the site's centre",
      "grid.substation": "Nearest: the mapped substation, 7.1 km from the site's centre",
      "grid.transformer": "Nearest: the mapped transformer, 7.1 km from the site's centre",
      "grid.plant": "Nearest: the mapped power plant, 7.1 km from the site's centre",
      "grid.unknown": "Nearest: the mapped line of unknown voltage, 7.1 km from the site's centre",
    };
    for (const k of KEYS) expect(gridTitle(gridRows(sheetOf(k)).rows), k).toBe(want[k]);
    expect(gridTitle(gridRows(sheetOf("none")).rows)).toBe("No grid feature found within 300 km");
    expect(gridRows(sheetOf("grid.hv")).tags).toEqual(["proxy"]);
  });

  // One line's three distances, each by its basis
  it("gives the nearest feature's distance from the site's centre and from its edge", () => {
    const sheet = {
      indicators: [
        { key: "grid.mv_model.centroid_km", value: { status: "computed", value: 7.109, tag: "proxy" } },
        { key: "grid.mv_model.edge_km", value: { status: "computed", value: 6.465, tag: "proxy" } },
      ],
    } as unknown as ContextSheet;
    expect(gridTitle(gridRows(sheet).rows)).toBe("Nearest: the predicted MV line, 7.1 km from the site's centre, 6.5 km from its edge");
  });

  it("names each planned line by its voltage and status, never \"the under MV line\"", () => {
    const row = (key: string) => ({ key, value: { status: "computed", value: 2.3, tag: "reference" } });
    const title = (key: string) => gridTitle(plannedDistanceRows([row(`${key}.centroid_km`)]));
    expect(title("grid.planned.mv")).toBe("Nearest: the planned MV line, 2.3 km from the site's centre");
    expect(title("grid.under_construction.mv")).toBe("Nearest: the MV line under construction, 2.3 km from the site's centre");
    expect(title("grid.under_study.hv")).toBe("Nearest: the HV line under study, 2.3 km from the site's centre");
    expect(title("grid.under_study.unknown")).toBe("Nearest: the line of unknown voltage under study, 2.3 km from the site's centre");
  });
});

describe("one colour per line type, chart and map alike", () => {
  const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const varHex = (v: string) => new RegExp(`${v}:\\s*(#[0-9a-f]{6})`, "i").exec(css)?.[1]?.toLowerCase();
  const hex = (c: RGB) => `#${c.map((x) => x.toString(16).padStart(2, "0")).join("")}`;
  // the map feature each row stands for, as the map's layer colours it (gridColor)
  const MAP: Record<string, Record<string, unknown>> = {
    "grid.mapped": { feature: "line", voltage_class: "MV", source: "osm" },
    "grid.mv_model": { feature: "line", voltage_class: "MV", source: "gridfinder" },
    "grid.hv": { feature: "line", voltage_class: "HV", source: "osm" },
    "grid.substation": { feature: "substation" },
    "grid.transformer": { feature: "transformer" },
    "grid.plant": { feature: "plant" },
    "grid.unknown": { feature: "line", voltage_class: "unknown", source: "osm" },
  };

  it("each row's colour is the map's for its feature", () => {
    for (const k of KEYS) {
      const r = gridRows(sheetOf(k)).rows[KEYS.indexOf(k)];
      expect(varHex(r.color as string), k).toBe(hex(gridColor(MAP[k])));
    }
  });

  it("a predicted line is dashed, as the map dashes it; a mapped one is not", () => {
    const rows = gridRows(sheetOf("grid.mv_model")).rows;
    expect(rows[KEYS.indexOf("grid.mv_model")].dash).toBeTruthy();
    expect(rows.filter((r) => r.dash)).toHaveLength(1);
    expect(hex(OI.vermillion)).toBe(varHex("--oi-vermillion"));
  });

  it("a planned line takes the plan layer's colour for its voltage, dashed by its status", () => {
    const rows = plannedDistanceRows(
      ["grid.planned.mv", "grid.under_construction.mv", "grid.planned.hv"].map((k) => ({ key: `${k}.centroid_km`, value: { status: "computed", value: 3 } })),
    );
    expect(rows.map((r) => [r.kind, r.color])).toEqual([
      ["MV line, planned", "#e67e22"],
      ["HV line, planned", "#c0392b"],
      ["MV line, under construction", "#e67e22"],
    ]);
    expect(new Set(rows.map((r) => r.dash)).size).toBe(2);
  });
});
