import { describe, expect, it } from "vitest";
import graph from "./fixtures/graph.json";
import { example, examplePaths, ofRun } from "./fixtures/example";
import { rerunWords, stepLabel, withoutHomeLocations } from "./stepOutputs";

// The run's outputs as downloads, with no single home located
describe("a step's output as a download", () => {
  it("drops every coordinate of a step that is not the site's own geometry, of any kind", () => {
    const stored = {
      cap_usd: 1500,
      not_connected: [{ id: "a", households: 1, kind: "residential", lat: -16.23, lon: 36.3, cost_per_connection_usd: 2844.89 }],
      loads: [{ building_id: "b", lat: -16.2, lon: 36.31, daily_kwh_year1: 0.26 }],
      // a record of a kind no rule knows: a transformer at a routing node
      clusters: [{ node: 243, kind: "transformer", lat: -13.67, lon: 36.77, kva: 50 }],
      feature: { type: "Feature", geometry: { type: "Point", coordinates: [36.3, -16.2] }, properties: { name: "c" } },
      tile: { x: 1234, y: 5678, rwi: 0.2 },
      curve: { x: 0.42 },
    };
    const out = withoutHomeLocations(stored, "block7@planner") as typeof stored;
    expect(out.not_connected[0]).toEqual({ id: "a", households: 1, kind: "residential", cost_per_connection_usd: 2844.89 });
    expect(out.loads[0]).toEqual({ building_id: "b", daily_kwh_year1: 0.26 });
    expect(out.clusters[0]).toEqual({ node: 243, kind: "transformer", kva: 50 });
    expect(out.feature).toEqual({ type: "Feature", properties: { name: "c" } });
    // x and y as a pair are a position; a lone x is a curve's
    expect(out.tile).toEqual({ rwi: 0.2 });
    expect(out.curve).toEqual({ x: 0.42 });
    expect(out.cap_usd).toBe(1500);
    // a step no rule names keeps none either
    expect(withoutHomeLocations({ point: { lat: 1, lon: 2, v: 3 } }, "a_step_added_later")).toEqual({ point: { v: 3 } });
  });

  it("keeps the site's own geometry: Site's centre, the power house's plots and the route to the grid", () => {
    const plot = { lat: -13.676, lon: 36.778, polygon: { type: "Polygon", coordinates: [[[36.77, -13.67], [36.78, -13.67], [36.77, -13.68], [36.77, -13.67]]] } };
    const block5 = { candidates: [plot], chosen: plot, root: { lat: -13.675, lon: 36.777 }, load_centre: { lat: -13.674, lon: 36.776 } };
    expect(withoutHomeLocations(block5, "block5")).toEqual({ candidates: [plot], chosen: plot, root: {}, load_centre: {} });
    expect(withoutHomeLocations({ chosen: plot, root: { lat: 1, lon: 2 } }, "block5_pick")).toEqual({ chosen: plot, root: {} });
    expect(withoutHomeLocations({ plots: [{ lat: 1, lon: 2, usd: 3 }] }, "block7_plots@investor")).toEqual({ plots: [{ lat: 1, lon: 2, usd: 3 }] });
    const route = { start: { lat: 1, lon: 2 }, routes: { current: { attach: { lat: 3, lon: 4 }, km: 132.7 } } };
    expect(withoutHomeLocations(route, "grid_route")).toEqual(route);
    expect(withoutHomeLocations({ centroid: { lat: 1, lon: 2 }, area_km2: 1.03 }, "block0")).toEqual({ centroid: { lat: 1, lon: 2 }, area_km2: 1.03 });
  });

  it("leaves no point within 3 m of a building in the example village's outputs", () => {
    const outputs: [string, unknown][] = examplePaths().flatMap((url) => {
      const step = /^\/api\/runs\/[^/]+\/blocks\/([^/?]+)$/.exec(url)?.[1];
      return step ? [[step, example(url)] as [string, unknown]] : [];
    });
    const { features: buildings } = ofRun<{ features: { geometry: { coordinates: number[][][] } }[] }>("/layers/block2/buildings");
    expect(outputs.length).toBeGreaterThan(10);
    expect(buildings).toHaveLength(296);
    // each building's centre, as the mean of its outer ring's corners
    const centres = buildings.map((b) => {
      const ring = b.geometry.coordinates[0].slice(0, -1);
      return [ring.reduce((s, p) => s + p[0], 0) / ring.length, ring.reduce((s, p) => s + p[1], 0) / ring.length];
    });
    const metres = (a: number[], b: number[]) => {
      const k = Math.cos((a[1] * Math.PI) / 180);
      return Math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 111_320;
    };
    // every point a file holds: a lat and lon pair, or a [lon, lat] pair anywhere
    const pointsOf = (filter: boolean) => {
      const points: [string, number[]][] = [];
      const walk = (step: string, v: unknown) => {
        if (Array.isArray(v)) {
          if (v.length === 2 && v.every((x) => typeof x === "number")) points.push([step, v as number[]]);
          else for (const x of v) walk(step, x);
        } else if (v && typeof v === "object") {
          const o = v as Record<string, unknown>;
          if (typeof o.lat === "number" && typeof o.lon === "number") points.push([step, [o.lon, o.lat]]);
          for (const x of Object.values(o)) walk(step, x);
        }
      };
      for (const [step, value] of outputs) walk(step, filter ? withoutHomeLocations(value, step) : value);
      return points;
    };
    const near = (points: [string, number[]][]) =>
      points.map(([step, p]) => [step, Math.min(...centres.map((c) => metres(p, c)))] as const).filter(([, d]) => d <= 3);
    expect(near(pointsOf(true))).toEqual([]);
    // and the filter is what makes it so: the stored outputs hold such points
    expect(near(pointsOf(false)).length).toBeGreaterThan(0);
  });

  it("names each step by its page, with its lens", () => {
    expect(stepLabel("block3")).toBe("Demand");
    expect(stepLabel("block6@planner")).toBe("Supply (planner)");
    expect(stepLabel("block7_connect@investor")).toBe("Network, the connection cost cap (investor)");
    expect(stepLabel("something_new")).toBe("Another step");
  });

  it("names every step a run can store, so no label shows a step's key", () => {
    const steps = new Set([...graph.graph.nodes, ...graph.income_graph.nodes].map((n) => n.id));
    expect(steps.size).toBeGreaterThan(20);
    for (const step of steps)
      for (const label of [stepLabel(step), stepLabel(`${step}@planner`)]) {
        expect(label, step).not.toMatch(/\b[a-z]+\d*_[a-z0-9_]+\b|\bblock\d+\b|\brow\d+\b/);
        expect(label, step).not.toBe("Another step");
      }
  });
});

describe("the step an edit re-runs from, in Settings, Assumptions", () => {
  it("names it by its reader name, never its id", () => {
    expect(rerunWords("block7")).toBe("the Network step");
    expect(rerunWords("grid_route")).toBe("the route to the grid");
    expect(rerunWords("nothing_like_it")).toBe("a later step");
    expect(rerunWords(undefined)).toBe("its own step");
    expect(rerunWords("block7")).not.toMatch(/block/);
  });
});
