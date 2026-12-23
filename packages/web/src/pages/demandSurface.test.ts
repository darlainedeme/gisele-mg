// Demand's heat map from the run's stored 100 m squares, every class in them.
import { describe, expect, it, vi } from "vitest";
import { ofRun } from "../fixtures/example";
import type { DemandSurface } from "./demandBreakdown";
import { FEW, surfaceCells } from "./demandCells";
import { heatTooltip } from "./demandHeat";

vi.mock("../api", () => ({ api: {} }));

const surface = ofRun<Extract<DemandSurface, { status: "available" }>>("/demand/surface?year=6&bundle=central");

describe("the heat map from the stored surface", () => {
  it("draws every square in its year, adding up to the year's use over 365", () => {
    const d = surfaceCells(surface)!;
    expect(d.source).toBe("surface");
    expect(d.designYear).toBe(6);
    expect(d.cellM).toBe(100);
    expect(d.cells).toHaveLength(205);
    const shown = d.cells.reduce((a, c) => a + (c.kwh_day ?? 0), 0);
    const hidden = surface.features.filter((_, k) => d.cells[k].few).reduce((a, f) => a + (f.properties.total_kwh ?? 0), 0);
    expect(shown * 365 + hidden).toBeCloseTo(43_292, 0);
  });

  it("applies the few-buildings rule itself until the server does, the guard included", () => {
    const d = surfaceCells(surface)!;
    surface.features.forEach((f, k) => {
      if (f.properties.customers < FEW) expect(d.cells[k].few).toBe(true);
      if (d.cells[k].few) {
        expect(d.cells[k].kwh_day).toBeNull();
        expect(d.cells[k].by_class).toBeNull();
      }
    });
    // once the server applies it (the release), its marks are read as they are
    const marked = {
      ...surface,
      rule: "fewer than 3 homes",
      features: surface.features.map((f, k) => ({ ...f, properties: { ...f.properties, few_buildings: k === 0 } })),
    };
    const m = surfaceCells(marked)!;
    expect(m.cells.filter((c) => c.few)).toHaveLength(1);
    expect(m.cells[0].few).toBe(true);
  });

  it("names each class's kWh a day on hover, productive use by its parts", () => {
    const d = surfaceCells(surface)!;
    const c = d.cells.find((x) => !x.few && (x.by_class ?? []).length > 1)!;
    const tip = heatTooltip(c, d.cellM, d.designYear)!;
    expect(tip).toMatch(/^\d+ customer buildings? · [\d.,]+ kWh a day in the design year\n/);
    expect(tip.split("\n")[1]).toMatch(/^(households|public buildings|businesses|electric cooking|household entrepreneurs) [\d.,]+(, [a-z ]+ [\d.,]+)*$/);
    const sum = (c.by_class ?? []).reduce((a, [, v]) => a + v, 0);
    expect(sum).toBeCloseTo(c.kwh_day ?? 0, 6);
  });

  it("draws nothing from a run that stores no surface", () => {
    expect(surfaceCells({ status: "not_stored" })).toBeNull();
    expect(surfaceCells(null)).toBeNull();
  });
});
