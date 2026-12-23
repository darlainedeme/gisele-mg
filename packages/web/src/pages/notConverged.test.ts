// A cost-reflective tariff whose solve ran out of passes keeps the solve's last tariff, and the
// Business tile says so under the number with the residual. A converged solve, or a run from before
// the flag, shows no note.

import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null, designLayers: () => [], designLegend: () => [] }));

import { notConvergedNote } from "./Business";

const b9 = (cr: Record<string, unknown>) => ({ tariffs: { cost_reflective: { tariff_usd_kwh: 0.5936, ...cr } } });

describe("the cost-reflective tile's flag", () => {
  it("names the last tariff and the residual when the solve did not converge", () => {
    expect(notConvergedNote(b9({ converged: false, residual_usd_kwh: 0.0612 }))).toBe(
      "not converged: the solve's last tariff, residual 0.061 USD/kWh",
    );
  });

  it("keeps a tiny residual's digits", () => {
    expect(notConvergedNote(b9({ converged: false, residual_usd_kwh: 1.234e-11 }))).toBe(
      "not converged: the solve's last tariff, residual 1.2e-11 USD/kWh",
    );
  });

  it("says unknown when there is no residual", () => {
    expect(notConvergedNote(b9({ converged: false, residual_usd_kwh: null }))).toBe(
      "not converged: the solve's last tariff, residual unknown",
    );
  });

  it("shows nothing for a converged solve or an older run", () => {
    expect(notConvergedNote(b9({ converged: true, residual_usd_kwh: 1e-13 }))).toBeUndefined();
    expect(notConvergedNote(b9({}))).toBeUndefined();
    expect(notConvergedNote(null)).toBeUndefined();
  });
});
