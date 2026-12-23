// MicroGridsPy carrying hydro on its tab: the held scheme's rating, its cost added as a constant
// and the final year's output, and nothing on a run that holds no scheme.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MgpyHydro, mgpyHydroKw, mgpyHydroOf } from "./mgpyHydro";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

// the record test_mgpy_hydro.py's village writes: a flat 2 kW scheme, USD 30,000 of column NPC
const b = {
  status: "computed",
  hydro: {
    reach_id: 11300001,
    rating_kw: 2,
    column_npc_usd: 30000,
    available_kwh: 17520,
    used_kwh: 14016,
    spilled_kwh: 3504,
    note: "the quick sizing holds the scheme at its rating, and MicroGridsPy carries it as one unit at every step, at no price in the solve, its hourly potential the reach's available power: the rest of the plant is sized around it. Its cost, the bill's and the tie line's NPC as the quick sizing holds it, is added to the costed total as a constant. The system's spill is split with the PV's (and the wind's) in proportion to each one's output that hour; what it used is its output less its share, what charges the battery included. It counts for none of the power floor",
  },
};

describe("MicroGridsPy's held hydro scheme", () => {
  it("says first that hydro's cost is provisional, as Supply's panel does", () => {
    const html = text(renderToStaticMarkup(<MgpyHydro b={b} />));
    expect(html).toContain(
      "Hydro's cost here is provisional: method under test against independent bills. It is a curve through four class rates (cost = 6,026 x kWe^1.0026, USD 2025), which lies 0.60 to 2.16 times those rates; the method came out 0.38 to 2.32 times the built schemes it was tested against.",
    );
    expect(html.indexOf('data-testid="hydro-cost-caveat"')).toBeLessThan(html.indexOf('data-testid="mgpy-hydro"'));
  });

  it("shows the scheme at its rating, its cost and what served and spilled", () => {
    const html = text(renderToStaticMarkup(<MgpyHydro b={b} />));
    expect(html).toContain("The hydro scheme, held at its rating");
    expect(html).toContain("Reach 11300001: 2 kW at every step, USD 30,000 of net present cost added to the costed total.");
    expect(html).toContain("In the final year it can give 17.5 MWh, of which 14 MWh serves (80%) and 3.5 MWh spills.");
    expect(html).toContain("The quick sizing holds the scheme at its rating");
    expect(html).toContain("counts for none of the power floor.");
    expect(mgpyHydroKw(b)).toBe(2);
  });

  it("names no person, role or block in its words", () => {
    const html = text(renderToStaticMarkup(<MgpyHydro b={b} />));
    expect(html.match(/block \d/i)?.[0] ?? null).toBeNull();
  });

  it("shows nothing on a run that holds no scheme", () => {
    expect(renderToStaticMarkup(<MgpyHydro b={{ status: "computed" }} />)).toBe("");
    expect(mgpyHydroOf({})).toBeNull();
    expect(mgpyHydroKw({ sizes: {} })).toBeNull();
  });
});
