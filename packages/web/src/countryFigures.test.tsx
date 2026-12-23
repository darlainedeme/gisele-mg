import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { COUNTRY_FIGURES, referenceFigures } from "./content/countryFigures";
import { CountryAndRegion, REFERENCE_HOVER } from "./pages/contextCountry";
import type { ContextSheet, Indicator, SiteCard } from "./types";

const val = (value: unknown, unit: string | null, cite?: string) =>
  ({ value, unit, tag: "proxy", status: "computed", sources: cite ? ["country-table@v0", cite] : ["country-table@v0"], band: null, note: null });
const row = (key: string, label: string, value: unknown, unit: string | null, cite?: string): Indicator =>
  ({ key, section: "3.0 Country and region", label, value: val(value, unit, cite) }) as Indicator;
const TARIFF = row("regulation.utility_tariff", "EDM domestic tariff", 0.104, "USD/kWh");
const WB = "World Bank (2024): https://data.worldbank.org/indicator/EG.ELC.ACCS.ZS?locations=MZ";
// a run before block 1's snapshot rows (the October recording): only the tariff
const OLD = { iso3: "MOZ", indicators: [TARIFF] } as unknown as ContextSheet;
// a run with them (block1/24)
const NEW = {
  iso3: "MOZ",
  indicators: [
    TARIFF,
    row("country.access_share.sdg_7_1_1", "Mozambique, people with electricity: 2024", 36.9, "% of people", WB),
    row("country.population.un_wpp", "Mozambique, population: mid-2025", 35_632_000, "people", WB),
    row("province.population.ine_projection", "Zambezia, population: 2025", 6_313_864, "people", WB),
  ],
} as unknown as ContextSheet;
const card = (province: string) => ({ province: { value: province }, district: { value: "Millbrook" } }) as unknown as SiteCard;
const shown = (sheet: ContextSheet, province = "Zamb\u00e9zia") => renderToStaticMarkup(<CountryAndRegion sheet={sheet} card={card(province)} />);

describe("Country and region's reference figures", () => {
  it("are the published figures, each with its source", () => {
    const moz = COUNTRY_FIGURES.MOZ;
    expect(moz.access?.alone).toBe("36.9% of people \u00b7 urban 79.8% \u00b7 rural 12.3% (2024)");
    expect(moz.population?.alone).toBe("34,958,973 people in 2026");
    expect(moz.provincePopulation.zambezia.alone).toBe("6,475,125 people in 2026");
    expect(moz.prepaid?.beside).toBe("prepaid MZN 8.44 a kWh, about USD 0.132");
    for (const f of [moz.access, moz.population, moz.regulator, moz.rules, moz.prepaid, moz.provincePopulation.zambezia]) {
      expect(f?.source.length).toBeGreaterThan(3);
      expect(f?.cite.length).toBeGreaterThan(10);
    }
  });

  it("are found by country and by province, accents and case aside", () => {
    expect(referenceFigures("MOZ", "Zamb\u00e9zia")?.provinceOwn?.beside).toBe("6,475,125 in 2026");
    expect(referenceFigures("MOZ", "ZAMBEZIA")?.provinceOwn).not.toBeNull();
    expect(referenceFigures("MOZ", "Cabo Delgado")?.provinceOwn).toBeNull();
    expect(referenceFigures("UGA", "Central")).toBeNull();
  });

  it("sit beside the run's own figures, and the prepaid tariff says which one the run uses", () => {
    const html = shown(NEW);
    expect(html).toContain("urban 79.8% (2024), World Bank");
    expect(html).toContain("34,958,973 in 2026, the national statistics institute");
    expect(html).toContain("6,475,125 in 2026, the national statistics institute");
    expect(html).toContain("prepaid MZN 8.44 a kWh, about USD 0.132, ARENE");
    expect(html).toContain(": the run uses the postpaid tariff");
    expect(html).toContain(REFERENCE_HOVER);
    // the run's own figures stay
    expect(html).toContain("36.9");
    expect(html).toContain("35,632,000");
    expect(html).not.toMatch(/\u2014/);
  });

  it("take the place of a line the run has no figure for", () => {
    const html = shown(OLD);
    expect(html).toContain("36.9% of people \u00b7 urban 79.8% \u00b7 rural 12.3% (2024), World Bank");
    expect(html).toContain("34,958,973 people in 2026");
    expect(html).toContain("Autoridade Reguladora de Energia (ARENE), ARENE");
    expect(html).toContain("Decree No. 93/2021");
    expect(html).toContain("6,475,125 people in 2026");
  });

  it("add nothing for a country the sidecar has no figures for", () => {
    const html = renderToStaticMarkup(<CountryAndRegion sheet={{ ...OLD, iso3: "UGA" } as ContextSheet} card={card("Central")} />);
    expect(html).not.toContain(REFERENCE_HOVER);
    expect(html).not.toContain("prepaid");
  });
});
