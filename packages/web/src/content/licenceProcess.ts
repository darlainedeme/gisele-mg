// How a mini-grid gets permission to operate ("how the licence process works (who applies,
// thresholds, steps, time)"), on Context's Policy and regulation. The text is the reading of the
// decree itself, every sentence with the article it rests on; a reference to the decree links to
// ARENE's copy of its gazetted text. Display only: no run step reads it.

/** One sentence and the article it rests on. `in` names another instrument where the sentence
 * rests on one (it has no link here); without it the reference is to the country's decree. */
export type LicenceLine = { text: string; ref: string; in?: string };

export type LicenceSection = { id: string; title: string; lines: LicenceLine[] };

/** A size category: its number, its range in words and its upper bound in kW (null: none). */
export type LicenceCategory = { n: number; range: string; maxKw: number; minKw: number };

export type LicenceProcess = {
  /** the decree, as a reader names it, and its gazette reference */
  decree: string;
  gazette: string;
  url: string;
  /** the largest mini-grid the decree covers, in kW */
  maxKw: number;
  categories: LicenceCategory[];
  /** the article that sets the categories */
  categoriesRef: string;
  /** what a category's licences are: the categories exempt from the establishment and operating
   * licences, with the article that exempts them */
  exempt: { categories: number[]; ref: string };
  sections: LicenceSection[];
};

export const LICENCE_PROCESS: Record<string, LicenceProcess> = {
  MOZ: {
    decree: "Decree 93/2021",
    gazette: "Boletim da República, I Série, No. 239, 10 Dec 2021, pp. 1975 to 1986",
    url: "https://arene.org.mz/wp-content/uploads/2023/06/Regulamento-de-Acesso-a-Energia-nas-Zonas-Fora-da-Rede-Decreto-932021.pdf",
    maxKw: 10_000,
    categories: [
      { n: 3, range: "up to 150 kW", minKw: 0, maxKw: 150 },
      { n: 2, range: "151 kW to 1 MW", minKw: 150, maxKw: 1_000 },
      { n: 1, range: "1.001 MW to 10 MW", minKw: 1_000, maxKw: 10_000 },
    ],
    categoriesRef: "Art. 7(1)",
    exempt: { categories: [3], ref: "Art. 7(3)" },
    sections: [
      {
        id: "covers",
        title: "What the decree covers",
        lines: [
          { text: "Off-grid electricity supply through mini-grids up to 10 MW, and energy services such as solar home systems.", ref: "Art. 2" },
          { text: "Mini-grids up to 10 MW stay under these rules.", ref: "Decree 31/2026", in: "Decree 31/2026" },
        ],
      },
      {
        id: "who",
        title: "Who applies, and to whom",
        lines: [
          { text: "Legal entities, public or private, apply; individuals don't.", ref: "Art. 3(1)" },
          { text: "The application goes to ARENE, the energy regulator, addressed to the competent entity.", ref: "Art. 10(2)" },
          { text: "The minister responsible for energy decides on the tender and on the award, and may delegate it.", ref: "Art. 4(1) and (2)" },
        ],
      },
      {
        id: "categories",
        title: "The size categories",
        lines: [
          { text: "Category 3 needs no establishment licence and no operating licence. It still needs the concession, and ARENE still inspects it.", ref: "Art. 7(3)" },
          { text: "A concession over several areas takes the category of its largest mini-grid.", ref: "Art. 7(2)" },
        ],
      },
      {
        id: "route",
        title: "The route: a concession, normally by public tender",
        lines: [
          { text: "A concession is awarded by public tender.", ref: "Art. 6(1)" },
          {
            text: "It goes on request in four cases only: the tender is void, the original concessionaire can't do the work, private financing requires it, or there is public interest with a majority public-law partner.",
            ref: "Art. 6(2)",
          },
          { text: "Competing requests for one area go to a competitive process.", ref: "Art. 13" },
        ],
      },
      {
        id: "application",
        title: "What the application contains",
        lines: [
          {
            text: "The company's identification and registration, its technical and financial capacity, a technical description, a financial plan and business model with a market study of the consumers, the concession area on a map, proof that environmental licensing is under way, a schedule to commercial operation, a reasoned tariff proposal, any agreements with the communities, and the list of licences.",
            ref: "Art. 10(2)",
          },
          { text: "For a solar mini-grid the environmental impact counts as negligible, and the applicant files a document of good environmental management practice.", ref: "Art. 24(2) and (3)" },
        ],
      },
      {
        id: "steps",
        title: "The steps",
        lines: [
          { text: "ARENE checks the legal, technical and financial eligibility, and runs the process.", ref: "Arts. 10(1) and 11" },
          { text: "The competent entity awards the concession.", ref: "Art. 4(1) and (2)" },
          { text: "The contract goes to the Administrative Court (Tribunal Administrativo) for prior review.", ref: "Art. 12(2)" },
          { text: "A performance guarantee of up to 5% of the investment covers construction.", ref: "Art. 12(4)" },
        ],
      },
      {
        id: "times",
        title: "Times and terms",
        lines: [
          { text: "The decree sets no deadline for ARENE's assessment or for the award.", ref: "Decree 93/2021" },
          { text: "Construction must start within 18 months of the concession taking effect.", ref: "Art. 17(1)(b)" },
          { text: "Commercial operation must start within 36 months, or 48 for mini-hydro.", ref: "Art. 17(1)(c)" },
          { text: "Missing either is a ground for revocation, with 90 days' notice.", ref: "Art. 15(2)" },
          { text: "The concession lasts up to 30 years, with exclusivity for mini-grid supply in its area.", ref: "Arts. 8 and 9(2)" },
          { text: "Energy services other than mini-grids register with ARENE for 5 years.", ref: "Art. 26" },
        ],
      },
      {
        id: "fees",
        title: "Fees",
        lines: [
          { text: "The decree applies ARENE's regulatory levy, on terms ARENE sets.", ref: "Art. 33" },
          { text: "Off-grid mini-grids are exempt from that levy.", ref: "Decree 81/2022", in: "Decree 81/2022" },
          { text: "Mini-grids up to 10 MW pay no concession fee.", ref: "Law 12/2022, Art. 20", in: "Law 12/2022" },
        ],
      },
      {
        id: "grid",
        title: "When the grid arrives",
        lines: [
          {
            text: "Five outcomes are set out: the concession continues without interconnection; it interconnects, with the operator buying from the grid; it becomes a generation concession selling to the grid; it ends, with operation subcontracted; or it transfers in full.",
            ref: "Art. 22",
          },
          { text: "Compensation is at audited book value where the decree says so.", ref: "Arts. 15(7) and 22(5) and (6)" },
        ],
      },
    ],
  },
};

/** The category an installed capacity falls in, or null above the decree's largest mini-grid. */
export function categoryOf(p: LicenceProcess, kw: number): LicenceCategory | null {
  if (kw > p.maxKw) return null;
  return p.categories.find((c) => kw <= c.maxKw) ?? null;
}
