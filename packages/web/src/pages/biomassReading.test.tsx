// The biomass reading on Site and resource: the two fuels with their formulas, the cereals counted,
// each dataset's licence, MapSPAM's CC BY-SA 4.0 line with its tonnes, and the switch-off callout.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { BiomassReading, biomassOf, fuelLine, mwh, resourceDigits } from "./biomassReading";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const fuel = (over: Record<string, unknown>) => ({
  available: true,
  by_crop: {},
  cells: 1,
  tag: "proxy",
  ...over,
});

const b5 = {
  biomass: {
    centre: { lon: 36.5, lat: -15.2 },
    radius_km: 5.6,
    disk_km2: 98.5,
    note: "a screening reading at placeholder ratios (D), tagged proxy",
    residues: fuel({
      fuel: "crop residues",
      genset: "gasifier genset",
      resource: 549,
      resource_unit: "t/yr of cereals",
      fuel_amount: 137.25,
      fuel_unit: "t/yr of dry residue",
      kwh_year: 105576.9,
      by_crop: { maize: 500, rice: 40, sorghum: 6, millet: 3 },
      formula: "sum over maize, rice, sorghum and millets of the tonnes in the disk x the crop's residue ratio, x 0.25 recoverable",
      source: "mapspam-2020@2020-v2r2",
      note: "MapSPAM 2020 production in the disk",
    }),
    biogas: fuel({
      fuel: "cattle dung",
      genset: "biogas genset",
      available: false,
      resource: 0,
      resource_unit: "head of cattle",
      fuel_amount: 0,
      fuel_unit: "m3/yr of biogas",
      kwh_year: 0,
      formula: "",
      source: "not in the catalogue for MOZ: glw4",
      cells: 0,
      note: "no GLW4 cut for this country: no biogas reading",
    }),
    attributions: [{ dataset: "mapspam-2020@2020-v2r2", licence: "CC-BY-SA-4.0", attribution: "IFPRI" }],
  },
};

describe("the biomass reading on Site and resource", () => {
  it("shows each fuel, its formula and its electricity, tagged proxy", () => {
    const html = text(renderToStaticMarkup(<BiomassReading b5={b5} />));
    expect(html).toContain('data-testid="biomass-reading"');
    expect(html).toContain("crop residues</b>, for a gasifier genset");
    // each figure with its unit on one line, what it counts under it
    expect(html).toContain('549.0 t/yr<div class="note">of cereals</div>');
    expect(html).toContain('137.3 t/yr<div class="note">of dry residue</div>');
    expect(html).toContain("105.6 MWh/yr");
    // the method on its own row across the table, under the fuel's
    expect(html).toContain('<tr class="follow method" data-method="crop residues"><td colSpan="4" class="note">sum over maize');
    expect(html).toContain("x 0.25 recoverable");
    // the tag the shared chip draws, after the unit
    expect(html.match(/class="tag proxy"/g)?.length).toBe(1);
    expect(html).toContain('105.6 MWh/yr<i class="tag proxy" title="proxy: derived from a public dataset">P</i>');
    // the fuel not read says why, and shows no electricity
    expect(html).toContain("no cut of the livestock map for this country: no biogas reading");
    expect(html).toContain("none read");
  });

  it("shows a modelled head count with the digits that make its product the fuel shown", () => {
    // The check: 20 head x 10 x 0.25 x 0.04 x 365 is 730, but 734.2 is shown; the livestock map's
    // density gives 20.115 head, so the count shows 20.115
    const cattle = fuel({ fuel: "cattle dung", genset: "biogas genset", resource: 20.11507, resource_unit: "head of cattle", fuel_amount: 734.2, fuel_unit: "m3/yr of biogas", kwh_year: 1321.6, formula: "heads in the disk x 10 kg/head/day x 0.25 collected x 0.04 m3/kg x 1.8 kWh/m3 x 365 days" });
    expect(resourceDigits(cattle)).toBe(3);
    const html = text(renderToStaticMarkup(<BiomassReading b5={{ biomass: { ...b5.biomass, biogas: cattle } }} />));
    expect(html).toContain('20.115 head<div class="note">of cattle, a modelled count</div>');
    expect((20.115 * 36.5).toFixed(1)).toBe("734.2");
    // a whole count needs no digits; residues keep their one
    expect(resourceDigits(fuel({ resource: 20, resource_unit: "head of cattle", fuel_amount: 730 }))).toBe(0);
    expect(resourceDigits(b5.biomass.residues)).toBe(1);
  });

  it("names the cereals counted, each dataset's licence and MapSPAM's share-alike line", () => {
    const html = text(renderToStaticMarkup(<BiomassReading b5={b5} />));
    expect(html).toContain("maize 500.0 t, rice 40.0 t, sorghum 6.0 t, millet 3.0 t");
    expect(html).toContain("Cassava isn't counted");
    // the dataset by its reader name, not its id
    expect(html).toContain("Crop map (2020), CC-BY-SA-4.0");
    expect(html).toContain('data-testid="mapspam-licence"');
    expect(html).toContain("CC BY-SA 4.0");
  });

  it("drops MapSPAM's line when no residue was read", () => {
    const none = { biomass: { ...b5.biomass, residues: { ...b5.biomass.residues, available: false } } };
    const html = renderToStaticMarkup(<BiomassReading b5={none} />);
    expect(html).not.toContain('data-testid="mapspam-licence"');
  });

  it("says so when the switch was off", () => {
    expect(biomassOf({})).toBeNull();
    const html = text(renderToStaticMarkup(<BiomassReading b5={{}} />));
    expect(html).toContain("Biomass isn't read on this run");
    expect(html).toContain('"Biomass reading" in Study options');
  });

  it("says the residues are limited by season only with the seasonal residue limit on", () => {
    expect(fuelLine(b5.biomass.residues)).toBe("and the fuel is a yearly total, not yet limited by season.");
    const season = { status: "computed", cohorts: [], not_evaluated: [], kwh_year: 0, note: "each crop's residue released at its GGCMI maturity day" };
    expect(fuelLine({ ...b5.biomass.residues, season })).toBe(
      "the crop residues by season with the seasonal residue limit (the cohorts on Residues by season) and the dung as a yearly total.",
    );
    const on = { biomass: { ...b5.biomass, residues: { ...b5.biomass.residues, season } } };
    // the cohorts and the limit on their own sub-page, Residues by season
    expect(text(renderToStaticMarkup(<BiomassReading b5={on} season />))).toContain("The seasonal residue limit:");
    expect(text(renderToStaticMarkup(<BiomassReading b5={on} />))).not.toContain("The seasonal residue limit:");
  });

  it("names what it left out and its basis", () => {
    const withOut = {
      biomass: {
        ...b5.biomass,
        residues: {
          ...b5.biomass.residues,
          year_basis: "a 365-day typical year (D): an actual year's 366-day conversion is not supported",
          not_evaluated: [
            { crop: "maize", cereal_t: 500, reason: "no residue ratio for this crop" },
            { cells: 2, reason: "MapSPAM cells with a missing or negative value, left out" },
          ],
        },
      },
    };
    const html = text(renderToStaticMarkup(<BiomassReading b5={withOut} />));
    expect(html).toContain('data-testid="biomass-not-evaluated"');
    expect(html).toContain("Not evaluated: maize (no residue ratio for this crop); 2 cells (crop map cells with a missing or negative value, left out).");
    expect(html).toContain("Over a 365-day typical year (D): an actual year's 366-day conversion is not supported.");
    // an older run's record has neither, and says neither
    const old = text(renderToStaticMarkup(<BiomassReading b5={b5} />));
    expect(old).not.toContain("biomass-not-evaluated");
    expect(old).not.toContain("biomass-basis");
  });

  it("prints the disk sampler's approximation", () => {
    const sampler =
      "Each cell's share inside the disk is sampled on a 5 x 5 grid, an approximation. On a uniform field it reads a 5 km disk's area between 12% under and 13% over, depending on where the disk sits on the grid, and about right on average; a 10 km disk within 6% and a 15 km disk within 3%";
    const html = text(renderToStaticMarkup(<BiomassReading b5={{ ...b5, biomass: { ...b5.biomass, sampler } }} />));
    expect(html).toContain('data-testid="biomass-sampler"');
    expect(html).toContain("between 12% under and 13% over");
    // an older run's record has no sampler text and prints none
    expect(text(renderToStaticMarkup(<BiomassReading b5={b5} />))).not.toContain("biomass-sampler");
  });

  it("writes a fuel's year in MWh", () => {
    expect(mwh({ kwh_year: 12417 })).toBe("12.4 MWh/yr");
  });
});

describe("a site with no crop or cattle data around it", () => {
  it("says so in plain words instead of an empty table", () => {
    const none = { biomass: { ...b5.biomass, residues: fuel({ available: false, kwh_year: 0 }), biogas: fuel({ available: false, kwh_year: 0 }) } };
    const html = text(renderToStaticMarkup(<BiomassReading b5={none} />));
    expect(html).toContain("No crop or cattle data covers the area around this site, so biomass isn't read here");
    expect(html).not.toContain('data-testid="biomass-reading"');
  });
});
