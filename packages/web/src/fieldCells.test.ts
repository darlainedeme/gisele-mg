
import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./pages/maps", () => ({ usePageMap: () => undefined, Legend: () => null }));

import { cellLine, cellRing, splitPoints } from "./pages/FieldPlan";
import type { FieldPlan } from "./types";

// an invented plan as the release view gives it: each home to visit as its 100 m cell, never a point
const cell = (id: string, lon: number, homes: number, inCell: number) => ({
  id, kind: "cell", lon: lon + 0.0005, lat: -23.0595, label: `${homes} home to visit`, question: "", homes, homes_in_cell: inCell, rule: `Visit ${homes} of the cell's ${inCell} homes.`,
  bounds: [lon, -23.06, lon + 0.001, -23.059],
});
const other = (id: string, kind: string, label: string) => ({ id, kind, label, lon: 34.73, lat: -23.06, question: "Check on site" });
const cells = {
  points: [cell("C0-0", 34.73, 1, 9), cell("C1-0", 34.731, 2, 12), cell("C2-0", 34.732, 0, 4), other("plot-1", "plot", "Power house, the chosen plot"), other("b-1", "business", "Shop"), other("r-1", "route", "Pole line")],
  home_sample: 3,
  home_cells: [{ id: "C0-0", bounds: [34.73, -23.06, 34.731, -23.059], homes: 9 }],
} as unknown as Pick<FieldPlan, "points" | "home_sample" | "home_cells">;

describe("the field plan's homes as 100 m cells", () => {
  it("draws the cells as squares and keeps the other points as points", () => {
    const { cells: sq, points } = splitPoints(cells.points);
    expect(sq).toHaveLength(3);
    expect(points).toHaveLength(3);
    expect(points.every((p) => p.kind !== "cell")).toBe(true);
    // the cells' homes to visit are the sample's
    expect(sq.reduce((n, c) => n + (c.homes ?? 0), 0)).toBe(cells.home_sample);
  });

  it("gives a cell's square from its bounds, closed, west to east and south to north", () => {
    expect(cellRing([1, 2, 3, 4])).toEqual([
      [1, 2],
      [3, 2],
      [3, 4],
      [1, 4],
      [1, 2],
    ]);
    const c = splitPoints(cells.points).cells[0];
    const ring = cellRing(c.bounds as number[]);
    expect(ring[0][0]).toBeLessThan(c.lon);
    expect(ring[2][0]).toBeGreaterThan(c.lon);
  });

  it("says a cell to visit in a line: its id, how many of its homes, and the rule", () => {
    expect(cellLine({ id: "C3-5", kind: "cell", lon: 0, lat: 0, label: "", question: "", homes: 1, homes_in_cell: 9, rule: "Visit 1 of the cell's 9 homes: the 5th home met from the cell's road side." })).toBe(
      "C3-5: 1 home to visit of 9. Visit 1 of the cell's 9 homes: the 5th home met from the cell's road side.",
    );
    expect(cellLine({ id: "C0-5", kind: "cell", lon: 0, lat: 0, label: "", question: "", homes: 0, homes_in_cell: 10, rule: null })).toBe("C0-5: no home to visit");
  });

  it("puts no point of the plan on a home: every sampled home is a cell", () => {
    const { points } = splitPoints(cells.points);
    expect(points.filter((p) => p.kind === "building" && /home|residential/i.test(p.label))).toEqual([]);
  });
});
