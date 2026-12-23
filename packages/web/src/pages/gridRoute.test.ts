// The MV route along the roads on Context, The grid: the view that holds the whole route, and what
// the tab says before the route step has landed.

import { describe, expect, it } from "vitest";
import { hasOtherRoutes, isMainRoute, routeBounds, routeWaitWords } from "./gridRoute";
import type { FC } from "../types";

const line = (key: string, coords: number[][]) => ({ type: "Feature", properties: { key }, geometry: { type: "LineString", coordinates: coords } });
const routes = {
  type: "FeatureCollection",
  features: [line("current", [[36, -17], [36.5, -17.4], [37, -17.2]]), line("gridfinder", [[36, -17], [35, -16]])],
} as unknown as FC;
const site: GeoJSON.Geometry = { type: "Polygon", coordinates: [[[35.98, -17.02], [36.02, -17.02], [36.02, -16.98], [35.98, -17.02]]] };

describe("the view on the whole route", () => {
  it("holds the route to the mapped connection point and the site, not the other targets", () => {
    expect(routeBounds(routes, site)).toEqual([35.98, -17.4, 37, -16.98]);
  });

  it("holds every route where the layer has no main one, and nothing where it is empty", () => {
    const others = { ...routes, features: routes.features.slice(1) } as FC;
    expect(routeBounds(others, null)).toEqual([35, -17, 36, -16]);
    expect(routeBounds({ type: "FeatureCollection", features: [] } as unknown as FC, site)).toBeNull();
    expect(routeBounds(undefined, site)).toBeNull();
  });

  it("tells the main route from the others", () => {
    expect(isMainRoute({ key: "current" })).toBe(true);
    expect(isMainRoute({ key: "hv_corridor" })).toBe(false);
    expect(hasOtherRoutes(routes)).toBe(true);
    expect(hasOtherRoutes({ ...routes, features: routes.features.slice(0, 1) } as FC)).toBe(false);
  });
});

describe("what the tab says before the route is on it", () => {
  it("says the route comes once the power house is placed, while the run computes", () => {
    expect(routeWaitWords({ status: "running" }, { status: "pending" }, false)).toMatch(/once the power house is placed/);
    expect(routeWaitWords({ status: "running" }, undefined, false)).toMatch(/once the power house is placed/);
  });

  it("gives the reason where the step failed, and says nothing once the route is there", () => {
    expect(routeWaitWords({ status: "failed" }, { status: "failed", error: "block5_pick did not finish" }, false)).toBe(
      "The MV route along the roads was not computed in this run: block5_pick did not finish",
    );
    expect(routeWaitWords({ status: "running" }, { status: "done" }, true)).toBeNull();
    // a run saved before the step, or with no run at all
    expect(routeWaitWords({ status: "done" }, undefined, false)).toBeNull();
    expect(routeWaitWords(null, undefined, false)).toBeNull();
  });
});
