// The Risks register's country background: what a reader should know about the country behind a row
// of the register, with its public sources.

export type CountryBackground = {
  title: string;
  text: string;
  sources: string[];
  /** the register's row ids it stands behind */
  rows: string[];
};

export const COUNTRY_BACKGROUND: Record<string, CountryBackground[]> = {
  MOZ: [
    {
      title: "Grid arrival",
      rows: ["grid_arrival"],
      text: "When EDM's national grid is due to reach a mini-grid's concession, the operator must be given at least 180 days' notice, and ARENE decides whether the mini-grid stays isolated, connects, sells power to the grid, is transferred or closes. Where compensation is due, it is the audited book value of the assets plus 12 months of audited net revenue. Mozambique's off-grid plan treats communities within 30 km of a medium-voltage line or substation as possible grid candidates, but no public source gives arrival dates: of 247 power-system projects due by 2022, an evaluation that year found 17 complete.",
      sources: [
        "Decree 93/2021, art. 22",
        "ARENE RN 2/ARENE-CA/2022, Boletim da República I Série no. 93, 16 May 2023, arts. 5 to 8 (p. 918)",
        "Resolution 52/2023, para. 15 and table 2",
        "JICA evaluation, May 2023, p. 3",
      ],
    },
    {
      title: "Currency",
      rows: ["currency"],
      text: "The metical went from 39.98 per US dollar in 2015 to 63.06 in 2016 and 69.46 in 2020, and has held between 63.85 and 63.91 since 2022. A mini-grid earns meticais but often pays for imported equipment and hard-currency loans in dollars, a mismatch lenders name as a barrier to finance.",
      sources: [
        "World Bank WDI, PA.NUS.FCRF",
        "Banco de Moçambique reference rate",
        "RMI and UNDP, Mitigating Currency Risk in African Minigrid Finance, June 2026",
      ],
    },
    {
      title: "Regulation",
      rows: ["regulatory", "tariff_cap"],
      text: "Every off-grid mini-grid up to 10 MW needs a concession of up to 30 years, normally awarded by public tender. Systems up to 150 kW are the smallest category and need no licence, though ARENE inspects them. ARENE approves each tariff as efficient costs plus a regulated return, may cap it at what customers can afford, and reviews it after two years and then every four. It can adjust for the exchange rate only at those reviews, or in an extraordinary one.",
      sources: [
        "Decree 93/2021, arts. 4, 6 to 10 and 23",
        "Diploma 68/2023, arts. 4, 6 and 9",
        "ARENE RN 1/2022, 15 May 2023, arts. 4 to 14 and 20 to 23",
      ],
    },
    {
      title: "Climate",
      rows: ["cyclone", "flood", "access"],
      text: "Mozambique is exposed to tropical cyclones and floods: Cyclone Idai damaged two of FUNAE's mini-hydro schemes in Manica in 2019, and Chido, Dikeledi and Jude crossed the country in 2024 and 2025. Floods also cut road access, and World Bank rural energy projects plan concrete poles, restoration equipment and restocking after cyclones.",
      sources: [
        "FUNAE, Mini Hídricas, 2019, slides 4 to 12",
        "NOAA IBTrACS v04r01",
        "Espinet et al., World Bank WPS8490, 2018, pp. 13 to 15",
        "World Bank P175295 appraisal, 2021, p. 44 and annex 5",
      ],
    },
    {
      title: "Security",
      rows: ["security"],
      text: "Cabo Delgado, in the north, hosts the largest share of Mozambique's internally displaced people: IOM counted 663,664 displaced people and 730,480 returnees nationally in May to June 2026. The register's conflict row counts recorded events near the site, and a count of zero does not prove a site is safe.",
      sources: [
        "IOM DTM Mobility Tracking, round 24, July 2026",
        "UCDP GED 26.1",
      ],
    },
    {
      title: "Demand",
      rows: ["payment"],
      text: "Ability to pay is low: in INE's 2022 survey, half of the rural households assessed (56.6% in Cabo Delgado) would need more than 5% of income for a basic 365 kWh a year, and FUNAE reports average revenue below USD 5 per user a month in many areas. At one studied mini-grid, most supplied connections were shops, and some households reported using food money to pay.",
      sources: [
        "INE, Impact of Access to Sustainable Energy Survey, 2023, section 5.3.5, table 5.10",
        "FUNAE +ENERGIA call, December 2025, section 2",
        "Come Zebra et al., Energy for Sustainable Development, 2023, appendices C.1 and F",
      ],
    },
  ],
};

/** The background behind one register row, for the site's country (its ISO 3 code), or null
 * where the country has none written yet. */
export function backgroundFor(
  country: string | null | undefined,
  rowId: string,
): CountryBackground | null {
  if (!country) return null;
  return (
    COUNTRY_BACKGROUND[country]?.find((b) => b.rows.includes(rowId)) ?? null
  );
}
