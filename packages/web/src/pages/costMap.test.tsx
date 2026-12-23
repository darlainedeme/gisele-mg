import { expect, it, vi } from "vitest";
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
import { costLayers, costMapDefaults, costTooltip } from "./costMap";
import type { FC } from "../types";
import type { PickingInfo } from "@deck.gl/core";
import { hasMap, defaultWidthOf } from "../pagedefs";

it("draws each tab's saved assets and enables its map without assigning local costs", () => {
  const line = { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "LineString", coordinates: [[0, 0], [0.01, 0.01]] }, properties: { feeder: 0 } }] } as FC;
  const L = Object.fromEntries(["backbone", "mv_line", "transformers", "drops", "power_house"].map((key) => [`block7/${key}`, line]));
  const before = JSON.stringify(L);
  const expected: Record<string, string[]> = {
    capital: ["cost-backbone", "cost-mv", "cost-transformers", "cost-drops", "cost-plant"],
    "against-benchmarks": ["cost-drops"],
    "running-costs": ["cost-backbone", "cost-mv", "cost-transformers", "cost-plant"],
    "replacements-and-taxes": ["cost-drops", "cost-plant"],
  };
  for (const [tab, ids] of Object.entries(expected)) {
    const layers = costLayers(L, costMapDefaults(tab));
    expect(layers.map((l) => l.id)).toEqual(ids);
    for (const layer of layers) expect(layer.props.data).toBe(line);
    expect(hasMap("costs", tab)).toBe(true);
    expect(defaultWidthOf("costs", tab)).toBe("narrow");
  }
  expect(costLayers({}, costMapDefaults("capital"))).toEqual([]);
  expect(costLayers(L, { plant: false, network: false, connections: false })).toEqual([]);
  expect(JSON.stringify(L)).toBe(before);
});

it("uses reader tooltips without exposing identifiers or claiming mapped prices", () => {
  expect(costTooltip({ layer: { id: "cost-drops" }, object: { properties: { id: "internal-id", drop_m: 15, cost_usd: 700 } } } as PickingInfo)).toBe("Service drop, 15 m");
  expect(costTooltip({ layer: { id: "cost-transformers" }, object: { properties: { rating_kva: 25 } } } as PickingInfo)).toBe("Pole transformer, 25 kVA");
});
