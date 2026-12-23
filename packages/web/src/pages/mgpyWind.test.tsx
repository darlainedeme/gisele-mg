// MicroGridsPy carrying wind on its tab: its kW as a fractional-mix diagnostic, the result costed,
// with a rounded procurement allowance beside it that is never counted, at most the cap allows, the
// verdict's wind it could not carry named, and nothing on a run with no wind sized.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MgpyWind, allowanceLine, mgpyWindOf } from "./mgpyWind";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const wind = {
  carried: true,
  label: "a fractional-mix diagnostic with a rounded procurement allowance",
  rule: "a fractional-mix diagnostic: one source, the kW-weighted mix",
  classes: [
    { turbine_class: "5 kW", rated_kw: 5, preview_kw: 4 },
    { turbine_class: "20 kW", rated_kw: 20, preview_kw: 16 },
  ],
  mgpy_kw: 37.3,
  largest_class: "20 kW",
  rated_kw: 20,
  max_kw: 100,
  allowance: {
    status: "feasible",
    turbines: 2,
    turbines_needed: 2,
    turbines_max: 5,
    kw: 40,
    extra_kw: 2.7,
    npc_per_kw_usd: 5100,
    extra_npc_usd: 13770,
    share_of_npc: 0.0057,
    counted: false,
    reason: null,
  },
  note: "the rounded procurement allowance is whole turbines of the mix's largest class; it is shown beside the result and never added to the run's net present cost or block 8's costs",
};
const b = { status: "computed", wind };

describe("MicroGridsPy's wind as a fractional-mix diagnostic", () => {
  it("shows the mix's kW as the result and the allowance beside it, not counted", () => {
    const html = text(renderToStaticMarkup(<MgpyWind b={b} />));
    expect(html).toContain("MicroGridsPy's wind: a fractional-mix diagnostic");
    expect(html).toContain("MicroGridsPy sizes 37.3 kW of the mix, continuous: the result, costed as it is.");
    expect(html).toContain(
      "Rounded procurement allowance, not counted: 2 turbines of the 20 kW class, 40 kW, 2.7 kW more than sized, about USD 13,770 of net present cost (0.6% of the run's).",
    );
    expect(html).toContain("It is never added to the run's net present cost or its costs.");
    expect(html).toContain('data-testid="mgpy-wind-mix"');
    expect(html).not.toContain("bought as");
    expect(html).not.toContain("Wind as whole turbines");
  });

  it("marks an allowance infeasible under the cap and shows no equipment", () => {
    const capped = {
      ...wind,
      mgpy_kw: 85,
      max_kw: 90,
      allowance: {
        ...wind.allowance,
        status: "infeasible",
        turbines: null,
        turbines_needed: 5,
        turbines_max: 4,
        kw: null,
        extra_kw: null,
        extra_npc_usd: null,
        share_of_npc: null,
        reason: "5 turbines of the 20 kW class (100 kW) would pass the 90 kW cap, and the 4 it allows (80 kW) fall short of the 85 kW sized",
      },
    };
    expect(allowanceLine(capped)).toBe(
      "No rounded procurement allowance within the 90 kW cap: 5 turbines of the 20 kW class (100 kW) would pass the 90 kW cap, and the 4 it allows (80 kW) fall short of the 85 kW sized.",
    );
    const html = text(renderToStaticMarkup(<MgpyWind b={{ wind: capped }} />));
    expect(html).toContain("MicroGridsPy sizes 85 kW of the mix");
    expect(html).not.toContain("Rounded procurement allowance, not counted");
  });

  it("says so when MicroGridsPy sizes no wind", () => {
    const none = { wind: { ...wind, mgpy_kw: 0, allowance: { ...wind.allowance, status: "none", turbines: 0, kw: 0, extra_kw: 0, extra_npc_usd: 0 } } };
    const html = text(renderToStaticMarkup(<MgpyWind b={none} />));
    expect(html).toContain("MicroGridsPy sizes no wind at these prices");
    expect(html).not.toContain('data-testid="mgpy-wind-allowance"');
  });

  it("names the verdict's wind it could not carry", () => {
    const dropped = {
      wind: {
        carried: false,
        label: "the verdict's wind, not carried",
        verdict_wind_kw: 12,
        offer_wind_kw: 0,
        note: "the verdict's pass sized 12 kW of wind, but the offer's block 6, whose classes the mix is weighted by, sized 0 kW and no class to mix: MicroGridsPy re-costs the verdict's point on PV alone",
      },
    };
    const html = text(renderToStaticMarkup(<MgpyWind b={dropped} />));
    expect(html).toContain("MicroGridsPy carries no wind on this run: the verdict's pass sized 12 kW of wind, but the offer's block 6");
    expect(html).toContain("on PV alone.");
    expect(html).not.toContain('data-testid="mgpy-wind-allowance"');
  });

  it("shows nothing on a run with no wind sized", () => {
    expect(mgpyWindOf({ status: "computed" })).toBeNull();
    expect(renderToStaticMarkup(<MgpyWind b={{ status: "computed" }} />)).toBe("");
  });
});

describe("MicroGridsPy holding block 6's machines", () => {
  it("names the machines it holds and shows no allowance", async () => {
    const { MgpyWindRecord } = await import("./mgpyWind");
    const held = { carried: true, held_kw: 40, units: 2, largest_class: "20 kW", mgpy_kw: 40, classes: [] };
    const html = renderToStaticMarkup(<MgpyWindRecord w={held} />);
    expect(html).toContain("the preview&#x27;s machines, held");
    expect(html).toContain("MicroGridsPy holds 2 x 20 kW machines, 40 kW, the preview&#x27;s choice.");
    expect(html).not.toContain("mgpy-wind-allowance");
  });
});
