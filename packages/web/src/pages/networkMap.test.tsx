import { expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Layer } from "@deck.gl/core";
import type { PageProps } from "../App";

const map = vi.hoisted(() => ({ layers: [] as Layer[] }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("../api", () => ({ api: {} }));
vi.mock("../drawnAt", () => ({ useCutsDrawn: () => ({ cuts: false, setCuts: () => undefined, chip: null }) }));
vi.mock("./NetworkResults", () => ({ NetworkResults: () => null }));
vi.mock("./maps", async (original) => ({
  ...await original<typeof import("./maps")>(),
  usePageMap: (_set: unknown, layers: Layer[]) => { map.layers = layers; },
}));
import { NetworkPage } from "./Network";
import { CHECK_COLOURS, feederCheck, feederEvidence } from "./networkMap";

it("distinguishes LV, MV and drops by stroke, keeping the saved routes", () => {
  const route = { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "LineString", coordinates: [[0, 0], [0.01, 0.01]] }, properties: { feeder: 0 } }] };
  const props = { study: { blocks: { block7: { status: "computed" } }, layers: { "block7/backbone": route, "block7/mv_line": route, "block7/drops": route } }, bundle: "central", tab: "lv-or-mv", setMap: () => undefined, go: () => undefined } as unknown as PageProps;
  renderToStaticMarkup(<NetworkPage {...props} />);
  const lv = map.layers.find((l) => l.id === "backbone")!.props as unknown as Record<string, unknown>;
  const mv = map.layers.find((l) => l.id === "mv-line")!.props as unknown as Record<string, unknown>;
  const drop = map.layers.find((l) => l.id === "drops")!.props as unknown as Record<string, unknown>;
  expect(lv.data).toBe(route);
  expect(mv.data).toBe(route);
  expect(mv.getDashArray).toEqual([4, 2]);
  expect(Number(mv.getLineWidth)).toBeGreaterThan(Number(lv.getLineWidth));
  expect(Number(lv.getLineWidth)).toBeGreaterThan(Number(drop.getLineWidth));
});

it("switches from connections to feeder checks, cable types and equipment with the tab", () => {
  const route = { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "LineString", coordinates: [[0, 0], [0.01, 0.01]] }, properties: { feeder: 2, conductor: "ABC 4x35" } }] };
  const block = { feeders: [{ feeder: 2, voltage_drop_horizon: 0.12, customers: 5 }], electrical: { voltage_check: { country_tolerance: 0.1 } } };
  const props = { study: { blocks: { block7: block }, layers: { "block7/backbone": route, "block7/mv_line": route, "block7/drops": route, "block7/unreachable": route } }, bundle: "central", setMap: () => undefined, go: () => undefined } as unknown as PageProps;
  const ids = (tab: string) => { renderToStaticMarkup(<NetworkPage {...props} tab={tab} />); return map.layers.map((l) => l.id); };
  expect(ids("design")).toContain("unreachable");
  expect(ids("feeders")).toEqual(["backbone"]);
  expect(ids("checks")).toEqual(["backbone"]);
  const colour = (map.layers[0].props as unknown as { getLineColor: (f: unknown) => number[] }).getLineColor;
  expect(colour(route.features[0])).toEqual([...CHECK_COLOURS.over, 240]);
  expect(ids("bill-of-quantities")).toEqual(["drops", "backbone", "mv-line"]);
  expect(ids("meters-poles-and-phases")).toEqual(["drops"]);
  expect(feederCheck(99, block)).toBe("unknown");
  expect(feederCheck(2, { feeders: [{ feeder: 2 }] })).toBe("unknown");
  expect(feederEvidence(2, block)).toContain("12% future voltage drop against 10%");
});
