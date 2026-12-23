// The wind at the hub on Site and resource: each placement and each turbine class on its own tower,
// the optimistic case always labelled, and the switch-off callout.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { WindReading, classesOf, placementName, placementWhere, placementsOf, windAsked, windOf } from "./windReading";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const cls = (name: string, hub: number, mean: number, passes: boolean) => ({
  turbine_class: name,
  rated_kw: Number(name.split(" ")[0]),
  hub_m: hub,
  height_basis: "interpolated",
  hub_mean_ms: { value: mean, unit: "m/s", tag: "proxy", status: "computed", sources: [] },
  capacity_factor: { value: 0.05, tag: "default", status: "computed", sources: [] },
  entry: { threshold_ms: 4.5, passes, note: passes ? "reaches" : "is under" },
});

const b5 = {
  wind: {
    atlas: "Global Wind Atlas 4",
    rank_hub_m: 24,
    curve: "generic turbine scenario: cut-in 3, rated 11, cut-out 25 m/s, shut down from cut-out, less 10% losses (D)",
    note: "the default at the plot, and the optimistic case on the windiest cell nearby. Wind never counts as firm power.",
    hours: { value: 2.5, unit: "m/s", tag: "proxy", status: "computed", sources: [], note: "ERA5's hourly speed at 10 m in PVGIS's typical year" },
    placements: [
      {
        placement: "plot",
        label: "default",
        distance_m: 40,
        nearest_building_m: 20,
        v10_ms: 2.24,
        v50_ms: 3.64,
        alpha: 0.3016,
        classes: [cls("5 kW", 18, 2.67, false), cls("20 kW", 24, 2.92, false), cls("50 kW", 36, 3.36, false)],
      },
      {
        placement: "windiest",
        label: "optimistic case",
        distance_m: 1500,
        nearest_building_m: 400,
        v10_ms: 5.1,
        v50_ms: 9.2,
        alpha: 0.366,
        classes: [cls("5 kW", 18, 6.3, true), cls("20 kW", 24, 7.0, true), cls("50 kW", 36, 8.0, true)],
      },
    ],
  },
};

describe("the wind at the hub", () => {
  it("reads both placements, each class on its own tower", () => {
    const w = windOf(b5);
    expect(w).not.toBeNull();
    const ps = placementsOf(w!);
    expect(ps.map((p) => p.placement)).toEqual(["plot", "windiest"]);
    expect(classesOf(ps[0]).map((c) => c.hub_m)).toEqual([18, 24, 36]);
    const html = text(renderToStaticMarkup(<WindReading b5={b5} />));
    expect(html).toContain("5 kW on 18 m");
    expect(html).toContain("20 kW on 24 m");
    expect(html).toContain("50 kW on 36 m");
    expect(html).toContain("Global Wind Atlas 4");
    expect(html).toContain("generic turbine scenario");
    expect(html).toContain("never counted as firm power");
  });

  it("labels the windiest cell the optimistic case wherever it shows", () => {
    const [plot, best] = placementsOf(windOf(b5)!);
    expect(placementName(plot)).toBe("At the power-house plot (default)");
    expect(placementName(best)).toBe("Windiest cell nearby (optimistic case)");
    const html = text(renderToStaticMarkup(<WindReading b5={b5} />));
    // one placement at a time: the plot first, the pager naming the windiest cell next
    expect(html).toContain("Windiest cell nearby (optimistic case)");
    expect(placementWhere(best)).toContain("1,500 m from the plot");
  });

  it("says how to read it when the switch is off", () => {
    expect(windOf({})).toBeNull();
    const html = text(renderToStaticMarkup(<WindReading b5={{}} />));
    expect(html).toContain("Wind isn't read at the hub on this run");
  });

  it("says the atlas's data are missing when the switch was on and nothing was read", () => {
    // outside Mozambique the Global Wind Atlas cells aren't mirrored yet: block 5 asked for the
    // reading (on by default) and wrote none, so the page never says turn it on
    const asked = { parameters: { wind_option: { value: true } }, warnings: ["no Global Wind Atlas 10 m mirror for UGA"] };
    expect(windAsked(asked)).toBe(true);
    expect(windAsked({ parameters: { wind_option: { value: false } } })).toBe(false);
    const html = text(renderToStaticMarkup(<WindReading b5={asked} />));
    expect(html).toContain("the wind atlas cells for this site's country aren't in the tool's data yet");
    expect(html).not.toContain("Study options");
  });
});
