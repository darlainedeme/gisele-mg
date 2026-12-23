
import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import shared from "./fixtures/pvMark.json";
import { resourceValues } from "./narrativeSystem";
import { powerHouse } from "./pages/common";
import { FROM_RUN, HOW_PV, PLACED, PLOT, SQUARE, pvMark, pvMarked, pvMarkedLayers, pvOutput, pvText } from "./pvMark";
import type { Study } from "./study";

const MARK = { [FROM_RUN]: "r_first", [PLOT]: "Pfirst" };
const [moved, pointNote, , , civilUnit, , unpriced] = shared.cases.map((c) => c.in);

describe("the PV siting's words on a continuation", () => {
  it("are the API's, string for string", () => {
    for (const c of shared.cases) expect(pvText(c.in)).toBe(c.out);
    expect(pvText(moved)).toBe(PLACED);
  });

  it("read the mark only: any other run is served as stored", () => {
    expect(pvMark({ assumptions: {} })).toBeNull();
    expect(pvMark({ assumptions: { "pv_siting.activation": true } })).toBeNull();
    expect(pvMark({ assumptions: MARK })).toEqual({ fromRun: "r_first", plot: "Pfirst" });
    const blocks = { block5_pick: { root: { source: moved } } };
    expect(pvMarked(blocks, { assumptions: {} }, () => true)).toBe(blocks);
    expect(pvMarked(blocks, { assumptions: { "pv_siting.activation": true } }, () => true)).toBe(blocks);
  });

  it("relabel the power house, the site works and the fence of this very run, tags proxy, numbers kept", () => {
    const blocks = {
      block5_pick: { how: "placed_by_user", note: pointNote, root: { lon: 1, lat: 2, source: moved, tag: "user" } },
      block8: {
        capex_lines: [
          { line: "civil_works", item: "Civil works on the plot", unit_cost: { value: 1756.42, tag: "user", note: civilUnit }, amount_usd: { value: 1756.42, tag: "user" } },
          { line: "fencing", item: "Fencing", quantity: 82.38, unit_cost: { value: 25, tag: "default", note: "x" }, amount_usd: { value: 2059.5, tag: "default" } },
        ],
        notes: [unpriced],
      },
      block7_route: { root: { source: moved } },
    };
    const shown = pvMarked(blocks, { assumptions: MARK }, (name) => name !== "block7_route");
    const text = JSON.stringify([shown.block5_pick, shown.block8]);
    expect(text).not.toMatch(/by the user|user placed|user edit/);
    const pick = shown.block5_pick;
    expect(pick.how).toBe(HOW_PV);
    expect(pick.root).toEqual({ lon: 1, lat: 2, source: PLACED, tag: "proxy" });
    const [civil, fence] = shown.block8.capex_lines;
    expect(civil.unit_cost.tag).toBe("proxy");
    expect(civil.amount_usd).toEqual({ value: 1756.42, tag: "proxy" });
    expect(civil.unit_cost.note.startsWith("site works of the PV plot, plot Pfirst")).toBe(true);
    expect(fence.item).toBe(`Fencing, ${SQUARE}`);
    expect(fence.quantity).toBe(82.38);
    expect(fence.unit_cost.tag).toBe("default");
    // an output from an earlier run, shown while this one computes, keeps its own words
    expect(shown.block7_route).toBe(blocks.block7_route);
    // the stored objects are untouched, and a second pass changes nothing
    expect(blocks.block5_pick.root.source).toBe(moved);
    expect(pvOutput(shown.block8)).toEqual(shown.block8);
  });

  it("read the civil works as the catalogue's plus the plot's site works", () => {
    const civilNew = shared.cases[shared.cases.length - 1].in;
    const b8 = { capex_lines: [{ line: "civil_works", item: "Civil works on the plot", unit_cost: { value: 9756.42, tag: "user", note: civilNew }, amount_usd: { value: 9756.42, tag: "user" } }] };
    const [civil] = pvMarked({ block8: b8 }, { assumptions: MARK }, () => true).block8.capex_lines;
    expect(civil.unit_cost.note.startsWith("the catalogue's civil works (USD 8,000) plus the site works of the PV plot (USD 1,756), plot Pfirst")).toBe(true);
    expect(civil.unit_cost.tag).toBe("proxy");
    expect(civil.amount_usd).toEqual({ value: 9756.42, tag: "proxy" });
  });

  it("relabel the pick's map layer, so the Results map's tip names the PV plot", () => {
    const layer = { type: "FeatureCollection", features: [{ properties: { kind: "root", source: moved } }] };
    const got = pvMarkedLayers({ "block5_pick/points": layer }, { assumptions: MARK }, () => true);
    expect(got["block5_pick/points"].features[0].properties.source).toBe(PLACED);
  });

  it("give the power house and its sentence to the PV siting, not the user", () => {
    const params = { assumptions: MARK, root_point: [1, 2] as [number, number] };
    // a continuation without its pick yet: the run's point, in the PV siting's words
    const study = { status: { run: { params }, blocks: [] }, blocks: {} } as unknown as Study;
    expect(powerHouse(study).root?.source).toBe(PLACED);
    expect(powerHouse(study).how).toBe(HOW_PV);
    const values = resourceValues(study, "power-house-and-plots");
    expect(values.power_house_location).toBe("the PV siting's 1st plot, fitted on mapped open land");
    expect(values.plot_selection_reason).toBe("The PV siting's ranking of fitted plots by cost");
    // the same point the user placed reads as theirs
    const user = { status: { run: { params: { root_point: [1, 2] } }, blocks: [] }, blocks: {} } as unknown as Study;
    expect(powerHouse(user).root?.source).toBe("moved by the user");
    expect(resourceValues(user, "power-house-and-plots").power_house_location).toBe("the point you placed");
  });
});
