// MicroGridsPy carrying biomass on its tab: each genset with its kW, its fuel's year and what the
// final year burns of it, and nothing on a run with no biomass fuel.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MgpyBiomass, mgpyBiomassKw, mgpyBiomassOf } from "./mgpyBiomass";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const b = {
  status: "computed",
  biomass: {
    max_kw: 100,
    basis: "the final year's 8,760 hours with the expansion's sizes",
    firm: "MicroGridsPy's floor check counts no biomass genset",
    gensets: [
      {
        pool: "residues",
        genset: "gasifier genset",
        fuel: "crop residues",
        kw: 0.587,
        budget_kwh: 3000,
        used_kwh: 3000,
        budget_used_share: 1,
        fuel_burnt_t: 3.9,
        mass_basis: "dry",
        consumed_usd_year: 156,
      },
      {
        pool: "dung",
        genset: "biogas genset",
        fuel: "cattle dung",
        kw: 0.157,
        budget_kwh: 800,
        used_kwh: 800,
        budget_used_share: 1,
        fuel_burnt_t: 11.1,
        mass_basis: "fresh",
        consumed_usd_year: 55.6,
      },
    ],
  },
};

describe("MicroGridsPy's biomass gensets", () => {
  it("shows each genset on its fuel's year, the final year's burn and its collection", () => {
    const html = text(renderToStaticMarkup(<MgpyBiomass b={b} />));
    expect(html).toContain('data-testid="mgpy-biomass"');
    expect(html).toContain("gasifier genset (crop residues)");
    expect(html).toContain("3 MWh (100%)");
    expect(html).toContain("11.1 t fresh");
    expect(html).toContain("USD 156 a year");
    expect(html).toContain("The final year's 8,760 hours with the expansion's sizes.");
    expect(html).toContain("counts no biomass genset");
    expect(mgpyBiomassKw(b)).toBeCloseTo(0.744, 6);
  });

  it("says its biomass has a yearly limit and no seasons, and when block 6's units are held", () => {
    const html = text(renderToStaticMarkup(<MgpyBiomass b={b} />));
    expect(html).toContain('data-testid="mgpy-biomass-seasons"');
    expect(html).toContain("MicroGridsPy's biomass has a yearly limit and no seasons");
    expect(html).toContain("Biomass gensets (provisional)");
    expect(html).not.toContain("held at the whole units");
    const held = { biomass: { ...b.biomass, gensets: b.biomass.gensets.map((g) => ({ ...g, held_kw: 20 })) } };
    expect(text(renderToStaticMarkup(<MgpyBiomass b={{ status: "computed", ...held }} />))).toContain(
      "held at the whole units the quick sizing chose",
    );
  });

  it("shows nothing on a run with no biomass fuel", () => {
    expect(mgpyBiomassOf({ status: "computed" })).toBeNull();
    expect(mgpyBiomassKw({ status: "computed" })).toBeNull();
    expect(renderToStaticMarkup(<MgpyBiomass b={{ status: "computed" }} />)).toBe("");
  });
});
