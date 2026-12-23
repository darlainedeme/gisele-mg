// Biomass sized beside the PV on Supply: each genset on its fuel's year, the share of the budget it
// burns, its floor credit as a conditional case, the fuel on both procurement cases, a fuel the
// reading did not find shown as not evaluated, and nothing with the switch off.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { BiomassSizing, biomassCheckLine, biomassKw, biomassOf } from "./biomassSizing";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const b6 = {
  sizes: {
    gasifier_kw: { value: 18.5, unit: "kW", tag: "default", status: "computed" },
    biogas_kw: { value: 0, unit: "kW", tag: "default", status: "computed" },
  },
  biomass: {
    screen: "annual fuel-budget scenario, seasonal availability not modelled",
    firm: "a biomass genset counts for the power floor only as a conditional-availability case (D)",
    conversion: "one conversion route, block 5's",
    package: "a per-kW package screen, not an engineered plant",
    mgpy: "MicroGridsPy sizes each genset beside the preview as a generator of its own",
    kw: 18.5,
    gensets: [
      {
        pool: "residues",
        genset: "gasifier genset",
        fuel: "crop residues",
        status: "computed",
        kw: 18.5,
        budget_kwh: 150000,
        used_kwh: 150000,
        budget_used_share: 1,
        fuel_burnt_t: 195,
        mass_basis: "dry",
        firm_credit_kw: 17.12,
      },
      { pool: "dung", genset: "biogas genset", fuel: "cattle dung", status: "not_evaluated", note: "block 5's reading found no GLW4 cells" },
    ],
    procurement: { case: "consumed", consumed_usd_year: 7800, committed_usd_year: 7800 },
  },
};

describe("biomass sized beside the PV on Supply", () => {
  it("shows each genset on its fuel's year, the share it burns and its conditional credit", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={b6} />));
    expect(html).toContain("18.5 kW of biomass gensets, on an annual fuel budget: seasonal availability is not modelled.");
    expect(html).toContain('data-testid="biomass-gensets"');
    expect(html).toContain("150 MWh");
    expect(html).toContain("(100%)");
    expect(html).toContain("195 t dry");
    expect(html).toContain("17.12 kW");
    expect(html).toContain("conditional-availability case");
    expect(html).toContain("MicroGridsPy sizes each genset beside the preview as a generator of its own");
  });

  it("shows a fuel the reading did not find as not evaluated, never zero", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={b6} />));
    expect(html).toContain("not evaluated: block 5's reading found no GLW4 cells");
  });

  it("names both procurement cases", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={b6} />));
    expect(html).toContain("The fuel, consumed-only: USD 7800 a year for what burns");
    expect(html).toContain("not sized again");
  });

  it("with the seasonal limit on, a gasifier with no dated cohort is not evaluated, never too dear", () => {
    const why = "the GGCMI calendar is not in the catalogue for this country";
    const none = {
      ...b6,
      biomass: {
        ...b6.biomass,
        kw: 0,
        season: { status: "not_evaluated", reason: why, note: "not evaluated: no residue cohort has a checked GGCMI date at this site" },
        gensets: [
          { pool: "residues", genset: "gasifier genset", fuel: "crop residues", status: "not_evaluated", note: `no seasonal fuel, so no genset (${why})` },
          { ...b6.biomass.gensets[0], pool: "dung", genset: "biogas genset", fuel: "cattle dung", kw: 0 },
        ],
      },
    };
    const html = text(renderToStaticMarkup(<BiomassSizing b={none} />));
    expect(html).toContain(
      `No biomass genset is sized: the gasifier genset is not evaluated (no seasonal fuel, so no genset (${why})); the biogas genset's fuel year is too small, or too dear beside the PV and the battery.`,
    );
    expect(html).not.toContain("seasonal availability is not modelled");
    expect(html).not.toContain("the fuel's year is too small");
    const sized = text(renderToStaticMarkup(<BiomassSizing b={{ ...b6, biomass: { ...b6.biomass, season: { status: "computed", cohorts: [] } } }} />));
    expect(sized).toContain("18.5 kW of biomass gensets: the gasifier genset on the seasonal residue limit, the biogas genset on its annual fuel budget.");
    const failed = text(renderToStaticMarkup(<BiomassSizing b={{ ...b6, biomass: { ...b6.biomass, season: { status: "failed", reason: "x" } } }} />));
    expect(failed).toContain("the seasonal residue limit is not shown as computed, its replay failed for the gasifier genset");
  });

  it("adds the two gensets for the tile and writes nothing with the switch off", () => {
    expect(biomassKw(b6)?.value).toBe(18.5);
    expect(biomassKw({ sizes: {} })).toBeUndefined();
    expect(biomassOf({ sizes: {} })).toBeNull();
    expect(renderToStaticMarkup(<BiomassSizing b={{ sizes: {} }} />)).toBe("");
  });
});

describe("the every-combination check after the pages", () => {
  const agree = { status: "computed", agrees: true, note: "A check of the biomass units on the full year, with the diesel generator in whole units and each gasifier's fuel store, run after these pages, chose the same units: no biomass unit." };
  const differ = {
    status: "computed",
    agrees: false,
    note: "A check of the biomass units on the full year, with the diesel generator in whole units and each gasifier's fuel store, run after these pages, chose a 20 kWe gasifier genset where this page's quick search chose no biomass unit, USD 1,200 cheaper over the project. Re-run with the whole-unit search on these pages to size the system on them. It is a limited search: with the diesel generator's units chosen again for each combination, the two rules it skips sizes on (a cost bound and convexity) are not proved, so a size it skipped could cost less.",
  };

  it("says nothing until the check has run, or where it wasn't needed", () => {
    expect(biomassCheckLine(undefined)).toBeNull();
    expect(biomassCheckLine({ status: "not_needed", note: "x" })).toBeNull();
    const html = renderToStaticMarkup(<BiomassSizing b={b6} check={{ status: "not_needed" }} onWholeUnits={() => undefined} />);
    expect(html).not.toContain('data-testid="biomass-check"');
  });

  it("confirms the units in plain words, with no re-run, when the check agrees", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={b6} check={agree} onWholeUnits={() => undefined} />));
    expect(html).toContain("chose the same units: no biomass unit.");
    expect(html).not.toContain('data-testid="biomass-check-run"');
  });

  it("names both choices and the gap, and offers the re-run, when the check differs", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={b6} check={differ} onWholeUnits={() => undefined} />));
    expect(html).toContain("chose a 20 kWe gasifier genset where this page's quick search chose no biomass unit, USD 1,200 cheaper");
    expect(html).toContain("Add the whole-unit search to the run</button>");
    expect(html).toContain("It is a limited search");
    expect(renderToStaticMarkup(<BiomassSizing b={b6} check={differ} />)).not.toContain('data-testid="biomass-check-run"');
  });
});

describe("the engines' note on a run MicroGridsPy sized", () => {
  // MicroGridsPy's record carries its own line and none of the preview's, so the note reads
  // only the parts there are, never a stray full stop
  const mgpy = {
    ...b6,
    biomass: {
      mgpy: "MicroGridsPy sized these gensets, each on its fuel's year a year",
      gensets: [],
      kw: 0,
      procurement: { case: "consumed", consumed_usd_year: 0, committed_usd_year: 0 },
    },
  };

  it("joins only the parts the record carries", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={mgpy} />));
    expect(html).toContain("MicroGridsPy sized these gensets, each on its fuel's year a year. MicroGridsPy's biomass has a yearly limit");
    expect(html).not.toMatch(/>\s*\.\s*\./);
    expect(html).not.toContain(". .");
  });

  it("keeps the preview's parts in their order", () => {
    const html = text(renderToStaticMarkup(<BiomassSizing b={b6} />));
    expect(html).toContain(
      "conditional-availability case (D). One conversion route, block 5's. MicroGridsPy sizes each genset beside the preview as a generator of its own. MicroGridsPy's biomass",
    );
  });
});
