// Biomass in whole units on Supply: the summary unit by unit, each route's label with its reason
// and caveat, the full year's candidates priced three ways, and the store the chosen gasifier buys,
// or why there is none.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { BiomassSizing } from "./biomassSizing";
import { BiomassUnits, unitsSummary } from "./biomassUnits";

const text = (html: string) =>
  html
    .replace(/&#x27;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");

const failing = {
  chosen: { residues: 0, dung: 10 },
  labels: {
    residues: {
      label: "fails_on_storage",
      text: "fails on storage in either form: it wins with no store and loses with the baled store",
      lp_zero: false,
      relaxed_kw: 27.368,
      basis: "the full year",
      caveat: "a baled win is certain and a baled loss may not be",
    },
    dung: {
      label: "built",
      text: "built: it wins with the loose store",
      lp_zero: false,
      relaxed_kw: 6.3,
      basis: "the full year",
    },
  },
  full_year: [
    {
      kw: { residues: 30, dung: 10 },
      no_store_usd: 2409697.85,
      loose_usd: 2622331.6,
      baled_usd: 2544386.62,
      loose: { area_m2: { shed: 1279 } },
    },
    {
      kw: { residues: 0, dung: 10 },
      no_store_usd: 2470083.42,
      loose_usd: 2470083.42,
      baled_usd: 2470083.42,
      loose: { area_m2: { shed: 0 } },
    },
  ],
  store_basis: {
    lp: "the LP dispatches before the store is priced, so a candidate's cost with its store may overstate the best design",
  },
};

describe("biomass in whole units on Supply", () => {
  it("says what was bought unit by unit, and each route's label", () => {
    expect(unitsSummary(failing)).toBe(
      "Biomass in commercial unit sizes, provisional: no gasifier genset (fails on storage), one 10 kWe biogas genset.",
    );
    const html = text(renderToStaticMarkup(<BiomassUnits u={failing} />));
    expect(html).toContain('data-testid="biomass-labels"');
    expect(html).toContain(
      "Gasifier genset: fails on storage in either form: it wins with no store and loses with the baled store. On the full year.",
    );
    expect(html).toContain(
      "A baled win is certain and a baled loss may not be.",
    );
    expect(html).toContain(
      "Biogas genset: built: it wins with the loose store.",
    );
  });

  it("says how much of a route's fuel is left unused when none is built", () => {
    const gensets = [{ pool: "residues", status: "computed", budget_kwh: 2308000, used_kwh: 0 }];
    const html = text(renderToStaticMarkup(<BiomassUnits u={failing} gensets={gensets} />));
    expect(html).toContain("2308 MWh of its fuel a year is left unused.");
    const built = text(renderToStaticMarkup(<BiomassUnits u={{ ...failing, chosen: { residues: 30 } }} gensets={gensets} />));
    expect(built).not.toContain("left unused");
  });

  it("shows the full year's candidates three ways and no store with no gasifier", () => {
    const html = text(renderToStaticMarkup(<BiomassUnits u={failing} />));
    expect(html).toContain('data-testid="biomass-candidates"');
    expect(html).toContain("USD 2,409,698");
    expect(html).toContain("USD 2,544,387");
    expect(html).toContain("USD 2,622,332");
    expect(html).toContain("1279 m²");
    expect(html).toContain("No store is bought: no gasifier genset is built.");
    expect(html).toContain("The LP dispatches before the store is priced");
  });

  it("names the store the chosen gasifier buys and the reason a label was given before storage", () => {
    const built = {
      ...failing,
      chosen: { residues: 30 },
      labels: {
        residues: {
          label: "fails_before_storage",
          text: "fails before storage: on present costs the plant does not win even with no store",
          reason_text:
            "a fully priced zero beats every candidate's complete cost with no store",
          lp_zero: true,
          relaxed_kw: 0,
          basis: "the representative days",
        },
      },
      store_bought: {
        area_m2: 1279,
        usd_m2: 125,
        usd: 159875,
        npc_usd: 212663.75,
      },
      held: "the run's block 6 choice, held on this pass and not searched again",
    };
    const html = text(renderToStaticMarkup(<BiomassUnits u={built} />));
    expect(html).toContain(
      "The store: 1279 m² of open-sided roofed shed at USD 125 a m², USD 159,875 before installation labour and tax, bought once with no O&M (USD 212,664 of net present cost with the soft costs). The project cost includes the fuel store.",
    );
    expect(html).toContain(
      ": a fully priced zero beats every candidate's complete cost with no store. On the representative days. The LP alone left the route at zero (0 kW relaxed).",
    );
    expect(html).toContain(
      "The run's block 6 choice, held on this pass and not searched again.",
    );
  });

  it("reads a store the days cannot price as not evaluated, and the panel's summary follows the units", () => {
    const days = {
      ...failing,
      full_year: [],
      store:
        "not evaluated: representative days hold no stock, so the store needs the full year",
    };
    const html = text(renderToStaticMarkup(<BiomassUnits u={days} />));
    expect(html).toContain(
      "The store is not evaluated: representative days hold no stock, so the store needs the full year.",
    );
    expect(html).not.toContain('data-testid="biomass-candidates"');
    const b6 = {
      biomass: { kw: 10, gensets: [], procurement: {}, units: failing },
    };
    const panel = text(renderToStaticMarkup(<BiomassSizing b={b6} />));
    expect(panel).toContain(
      "Biomass in commercial unit sizes, provisional",
    );
  });

  it("says the pages priced the store from the run's dispatch and left the comparison to after them", () => {
    const pages = {
      ...failing,
      chosen: { residues: 30, dung: 10 },
      full_year: [],
      full_year_after_pages: true,
      labels: {
        ...failing.labels,
        residues: {
          label: "not_evaluated",
          reason: "after_pages",
          text: "not evaluated yet: the comparison with its fuel store needs the full year, which runs after these pages",
          reason_text:
            "until it reports, the run builds the gasifier the quick search chose and prices its store from the run's own dispatch",
          basis: "the representative days",
        },
      },
      store_bought: { area_m2: 1632, usd_m2: 125, usd: 204000, npc_usd: 271320, markup: 1.33 },
    };
    const html = text(renderToStaticMarkup(<BiomassUnits u={pages} />));
    expect(html).toContain(
      "These pages chose the units on representative days with no store and priced the store from the run's own full-year dispatch",
    );
    expect(html).not.toContain("ranked on the full year with the loose store");
    expect(html).toContain(
      "not evaluated yet: the comparison with its fuel store needs the full year, which runs after these pages: until it reports",
    );
    expect(html).not.toContain("is missing");
  });

  it("labels a search with whole generator units a limited search, and only that one", () => {
    const limited = text(renderToStaticMarkup(<BiomassUnits u={{ ...failing, search: "limited" }} />));
    expect(limited).toContain('data-testid="biomass-search-limited"');
    expect(limited).toContain("These units come from a limited search");
    expect(limited).toContain("a size it skipped could cost less");
    const proved = renderToStaticMarkup(<BiomassUnits u={{ ...failing, search: "on_both_grounds" }} />);
    expect(proved).not.toContain("biomass-search-limited");
    expect(renderToStaticMarkup(<BiomassUnits u={failing} />)).not.toContain("biomass-search-limited");
  });
});
