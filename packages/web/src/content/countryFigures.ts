// Context, Country and region: newer published figures for reference, from the country figures. A
// sidecar the page alone reads: no run step reads it, so no run key moves. Each figure sits on the
// line it belongs to: beside the run's own figure where block 1 gives one, in its place where the
// run's line has none.

export interface ReferenceFigure {
  // as the line shows it beside the run's figure, and in its place where the run has none
  beside: string;
  alone: string;
  // the source in plain words on the page, and in full on hover
  source: string;
  cite: string;
  url?: string;
}

export interface CountryFigures {
  access?: ReferenceFigure;
  population?: ReferenceFigure;
  regulator?: ReferenceFigure;
  rules?: ReferenceFigure;
  // by province name, compared without accents or case
  provincePopulation: Record<string, ReferenceFigure>;
  // the utility's prepaid tariff, beside the postpaid one the run uses
  prepaid?: ReferenceFigure;
}

const WDI = "https://data.worldbank.org/indicator/EG.ELC.ACCS.ZS?locations=MZ";

export const COUNTRY_FIGURES: Record<string, CountryFigures> = {
  MOZ: {
    access: {
      beside: "urban 79.8% (2024)",
      alone: "36.9% of people · urban 79.8% · rural 12.3% (2024)",
      source: "World Bank",
      cite: "World Bank, World Development Indicators: access to electricity, its urban and rural series, 2024",
      url: WDI,
    },
    population: {
      beside: "34,958,973 in 2026",
      alone: "34,958,973 people in 2026",
      source: "the national statistics institute",
      cite: "Mozambique's National Statistics Institute, projection for 2026",
    },
    regulator: {
      beside: "",
      alone: "Autoridade Reguladora de Energia (ARENE)",
      source: "ARENE",
      cite: "ARENE, the energy regulator",
    },
    rules: {
      beside: "",
      alone: "Decree No. 93/2021, the off-grid access regulation; Normative Resolution No. 1/ARENE-CA/2022, the mini-grid tariff regulation, gazetted 2023",
      source: "ARENE",
      cite: "ARENE, the off-grid access regulation and the mini-grid tariff regulation",
    },
    provincePopulation: {
      zambezia: {
        beside: "6,475,125 in 2026",
        alone: "6,475,125 people in 2026",
        source: "the national statistics institute",
        cite: "Mozambique's National Statistics Institute, Zambézia Yearbook 2022, table 2.1.2, projection for 2026",
      },
    },
    prepaid: {
      beside: "prepaid MZN 8.44 a kWh, about USD 0.132",
      alone: "prepaid MZN 8.44 a kWh, about USD 0.132",
      source: "ARENE",
      cite:
        "EDM's Credelec standard prepaid tariff, in force since 1 March 2019. The postpaid bands are MZN 6.63, 9.39 and 9.85 a kWh for 0 to 300, 301 to 500 and above 500 kWh. Source: ARENE, statistical bulletin for the first quarter of 2026, table 7, and its consumer schedule",
    },
  },
};

const plain = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

/** The reference figures for a country (its ISO 3 code), with its province's population where
 * there is one; null where the sidecar has no country. */
export function referenceFigures(iso3: string | null | undefined, province: string | null | undefined): (CountryFigures & { provinceOwn: ReferenceFigure | null }) | null {
  const c = iso3 ? COUNTRY_FIGURES[iso3] : undefined;
  if (!c) return null;
  return { ...c, provinceOwn: province ? (c.provincePopulation[plain(province)] ?? null) : null };
}
