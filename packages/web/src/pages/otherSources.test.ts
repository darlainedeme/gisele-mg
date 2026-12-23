// The first week, the frontier and the sensitivities carry the wind and the biomass a run sizes,
// and a run with none shows what it showed.
import { describe, expect, it } from "vitest";
import { sourceCell, sourceColumns, weekSources } from "./otherSources";

describe("the other sources on the views that showed only the PV", () => {
  it("adds a column only for the sources the rows carry", () => {
    expect(sourceColumns([{ pv_kwp: 10 }, { pv_kwp: 12 }])).toEqual({ wind: false, biomass: false });
    expect(sourceColumns([{ pv_kwp: 10 }, { pv_kwp: 12, wind_kw: 0 }])).toEqual({ wind: true, biomass: false });
    expect(sourceColumns([{ biomass_kw: 20 }])).toEqual({ wind: false, biomass: true });
  });

  it("reads a row's kW, a dash where it has none or is infeasible", () => {
    expect(sourceCell({ wind_kw: 12.5 }, "wind_kw")).toBe("12.5");
    expect(sourceCell({ wind_kw: 0 }, "wind_kw")).toBe("0");
    expect(sourceCell({ pv_kwp: 3 }, "wind_kw")).toBe("–");
    expect(sourceCell({ biomass_kw: 20 }, "biomass_kw", false)).toBe("–");
  });

  it("plots each source the first week holds, and none on a PV-only run", () => {
    expect(weekSources({ load: [1], pv_used: [1] })).toEqual([]);
    const s = weekSources({ load: [1], wind_used: [0.4], biomass: [2], hydro_used: [3] });
    expect(s.map((x) => x.label)).toEqual(["wind used", "biomass", "hydro used"]);
    expect(s[1].values).toEqual([2]);
  });
});
