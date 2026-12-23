
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { powerCheckOf, sizingOf } from "../sizing";
import type { BlockStatus, RunParams } from "../types";
import { PowerCheckNotice } from "./sizing";

const FLOOR_FAIL = {
  status: "fail",
  imposed: false,
  switch: true,
  shortfall_kw: 14.14,
  worst_step: 4,
  steps: [
    { step: 3, from_year: 11, to_year: 15, floor_kw: 178.776, floor_year: 15, firm_kw: 184.334, shortfall_kw: 0, meets: true },
    { step: 4, from_year: 16, to_year: 20, floor_kw: 198.474, floor_year: 20, firm_kw: 184.334, shortfall_kw: 14.14, meets: false },
  ],
};
const TEXT =
  "MicroGridsPy's plant falls 14.1 kW short of the power floor in years 16 to 20. Its battery inverter and generators carry " +
  "184.3 kW against a floor of 198.5 kW, the largest night-time load of year 20. The quick sizing holds this floor; " +
  "MicroGridsPy's sizing is only checked against it, so in those years this plant may not carry its night-time peak.";

const POINT = { tariff_usd_kwh: 1.2, cost_reflective_usd_kwh: 1.24, supply: { pv_kwp: 235.7, battery_kwh: 710, genset_kw: 7.2, npc_usd: 742205 } };
const AFF = { status: "fixed_point", fixed_point: POINT, verdict_supply: { kind: "fixed_point", tariff_usd_kwh: 1.2, rule: "where price and uptake meet", on: "run" } };
const ROW: BlockStatus = {
  block: "block6_mgpy",
  status: "done",
  cache_key: null,
  output_sha256: null,
  started_at: "2026-12-13T23:54:08+00:00",
  finished_at: "2026-12-14T00:53:54+00:00",
  duration_ms: 3586557,
  error: null,
};
const mg = (power_floor: unknown) => ({
  status: "computed",
  power_floor,
  verdict: { status: "computed", kind: "fixed_point", tariff_usd_kwh: 1.2, mgpy: POINT, banner: false, rows: [], outcome: null, rerun: null },
});

describe("MicroGridsPy's power check", () => {
  it("says a failure in the API verdict's words", () => {
    const c = powerCheckOf(mg(FLOOR_FAIL));
    expect(c?.status).toBe("fail");
    expect(c?.head).toBe("Power check failed");
    expect(c?.body).toBe(TEXT);
    expect(c?.shortfallKw).toBe(14.14);
  });

  it("names every short step's years", () => {
    const two = { ...FLOOR_FAIL, steps: FLOOR_FAIL.steps.map((s) => ({ ...s, meets: false, shortfall_kw: s.step === 3 ? 2 : 14.14 })) };
    expect(powerCheckOf(mg(two))?.body).toContain("in years 11 to 15 and 16 to 20.");
  });

  it("passes quietly and says nothing when not checked", () => {
    const ok = { ...FLOOR_FAIL, status: "pass", shortfall_kw: 0, steps: FLOOR_FAIL.steps.map((s) => ({ ...s, meets: true, shortfall_kw: 0 })) };
    expect(powerCheckOf(mg(ok))?.body).toBe("MicroGridsPy's plant carries the power floor at every expansion step, up to 198.5 kW.");
    expect(powerCheckOf(mg({ status: "not checked" }))).toBeNull();
    expect(powerCheckOf(mg(undefined))).toBeNull();
    expect(powerCheckOf(null)).toBeNull();
  });

  it("rides on the verdict once MicroGridsPy's figures are the verdict's, and draws a callout only when it fails", () => {
    const params: Partial<RunParams> = { supply_engine: "preview" };
    const done = sizingOf(params, ROW, mg(FLOOR_FAIL), AFF);
    expect(done.state).toBe("done");
    const html = renderToStaticMarkup(<PowerCheckNotice s={done} />);
    expect(html).toContain('class="callout"');
    expect(html).toContain('role="alert"');
    expect(html).toContain("<b>Power check failed.</b> " + TEXT.replace(/'/g, "&#x27;"));
    // before MicroGridsPy lands the figures are the preview's, whose sizing holds the floor
    const running = sizingOf(params, { ...ROW, status: "running", finished_at: null, duration_ms: null }, null, AFF);
    expect(running.check ?? null).toBeNull();
    expect(renderToStaticMarkup(<PowerCheckNotice s={running} />)).toBe("");
    const passed = sizingOf(params, ROW, mg({ ...FLOOR_FAIL, status: "pass" }), AFF);
    expect(renderToStaticMarkup(<PowerCheckNotice s={passed} />)).toBe("");
  });
});
