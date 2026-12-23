// "Other resources" on Wind, hydro, biomass: each switch's state on the run and what it reads and
// sizes, never the stored flags' "parked in v1" or the 5.5 m/s flag at 50 m.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { OtherResources, atlasMean50, biomassLine, hydroLine, switchOn, windLine } from "./otherResources";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const FLAGS = {
  biomass: { note: "biomass is parked in v1", status: "not_yet_computed", value: null, tag: null, sources: [] },
  hydro: { note: "hydro is parked in v1", status: "not_yet_computed", value: null, tag: null, sources: [] },
  wind: {
    note: "mean speed 3.78 m/s at 50 m (Global Wind Atlas), flag above 5.5 m/s: a study, nothing more",
    status: "computed",
    value: false,
    tag: "proxy",
    sources: ["global-wind-atlas@country_tifs_v4"],
  },
};

const cls = (name: string, hub: number, mean: number, passes: boolean) => ({
  turbine_class: name,
  hub_m: hub,
  hub_mean_ms: { value: mean, unit: "m/s", tag: "proxy", status: "computed", sources: [] },
  entry: { threshold_ms: 4.5, passes, note: "" },
});

const WIND = {
  placements: [
    { placement: "plot", classes: [cls("5 kW", 18, 4.21, false), cls("20 kW", 24, 4.47, false), cls("50 kW", 36, 4.86, true)] },
    { placement: "windiest", classes: [cls("5 kW", 18, 6.3, true), cls("20 kW", 24, 7.0, true), cls("50 kW", 36, 8.0, true)] },
  ],
};

describe("Other resources", () => {
  it("with every switch off says so, and quotes the 50 m mean with the tower rule, not the 5.5 m/s flag", () => {
    const b5 = { flags: FLAGS };
    const html = text(renderToStaticMarkup(<OtherResources b5={b5} params={{ assumptions: {} }} />));
    expect(html).toContain("Wind reading at the hub");
    expect(html).toContain("Biomass reading");
    expect(html).toContain("Hydro reading");
    expect(html).toContain("The wind atlas reads 3.78 m/s at 50 m at the site");
    expect(html).toContain("each turbine class is read on its own tower (18, 24 and 36 m) and enters the sizing where its hub mean reaches 4.5 m/s");
    expect(html).toContain("Off: not read, and no genset is sized on it.");
    expect(html).toContain("Off: not read.");
    for (const stale of ["parked", "5.5 m/s", "a study, nothing more"]) expect(html, stale).not.toContain(stale);
    expect(html.match(/data-on="off"/g)?.length).toBe(3);
  });

  it("with the wind reading on, puts each class on its own tower against the 4.5 m/s rule", () => {
    const line = windLine({ flags: FLAGS, wind: WIND }, true);
    expect(line).toContain("5 kW on 18 m 4.21 m/s, 20 kW on 24 m 4.47 m/s, 50 kW on 36 m 4.86 m/s");
    expect(line).toContain("against the 4.5 m/s a class needs at its own tower to enter the sizing");
    expect(line).toContain("50 kW enters and is sized beside the PV on Supply.");
    expect(line).not.toContain("5.5");
    const none = windLine({ wind: { placements: [{ placement: "plot", classes: [cls("5 kW", 18, 2.67, false)] }] } }, true);
    expect(none).toContain("No class enters, so none is sized.");
  });

  it("reads a switch from the run's assumptions or from its reading", () => {
    expect(switchOn({ assumptions: { "block5.hydro_option": true } }, "block5.hydro_option", null)).toBe(true);
    expect(switchOn({ assumptions: {} }, "block5.hydro_option", { status: "flagged" })).toBe(true);
    expect(switchOn(undefined, "block5.hydro_option", null)).toBe(false);
    expect(atlasMean50({ flags: FLAGS })).toEqual({ speed: 3.78, height: 50 });
    expect(atlasMean50({ flags: { wind: { note: "no Global Wind Atlas value at the site" } } })).toBeNull();
  });

  it("says biomass is read and sized, and hydro screening only, when they are on", () => {
    const bio = biomassLine({ biomass: { residues: {}, biogas: {} } }, true);
    expect(bio).toContain("Supply sizes a gasifier genset and a biogas genset beside the PV");
    expect(biomassLine({ biomass: { residues: { season: { cohorts: [] } } } }, true)).toContain("the residues by season with the seasonal residue limit");
    const hydro = hydroLine({ hydro: { status: "flagged", radius_km: 5 } }, true);
    expect(hydro).toContain("On, screening only: the largest fall along each mapped stream within 5 km on the elevation model");
    expect(hydro).toContain("a mapped stream falls past the threshold");
    expect(hydro).toContain("No flow is read and no kW is estimated, so nothing is sized on it.");
    expect(hydroLine({ hydro: { status: "not_evaluated", radius_km: 5 } }, true)).toContain("this run: not evaluated");
    // with the reaches read, the line says what they add
    const reaches = hydroLine({ hydro: { status: "flagged", radius_km: 5 }, hydro_reaches: { admitted: 1, counted: 3 } }, true);
    expect(reaches).toContain("checks nearby river reaches for enough drop, flow and power");
    expect(reaches).toContain("(1 of 3 pass)");
    expect(reaches).not.toContain("screening only");
  });
});

describe("one resource's switch on its own tab", () => {
  it("reads as a sentence under its heading, not a one-row table", () => {
    const html = text(renderToStaticMarkup(<OtherResources b5={{ flags: FLAGS }} params={{ assumptions: {} }} only="Biomass" />));
    expect(html).toContain('<p class="switch-line" data-testid="other-resources" data-resource="Biomass"');
    expect(html).toContain("<b>Biomass reading</b>: ");
    expect(html).not.toContain("<table");
  });
});

