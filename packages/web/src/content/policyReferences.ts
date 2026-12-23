// The national electrification plan, the connection rules for mini-grids and the results-based
// funding programmes, each linked to its primary source, on Context's Policy and regulation (the
// road's row for that tab). A sourced reference list: no run step reads it and no number of a study
// moves. Every link answered on 23 Nov 2026.

export type PolicyReference = {
  /** what the source is, in plain words, with its publisher and date where it gives one */
  name: string;
  /** what it says that a reader of this tab needs, with the article where it has one */
  says?: string;
  url: string;
};

export type PolicySection = {
  id: "plan" | "connection" | "funding";
  title: string;
  /** the one sentence the tab opens the section with */
  lead: string;
  items: PolicyReference[];
};

/** The rows of the country table the sourced lists replace on the tab: the table's lines for
 * them are older and unlinked ("no plan data", an unverified connection fee). */
export const SUPERSEDED_ROWS = ["plan.designation", "regulation.connection_fee", "regulation.rbf"];

export const POLICY_REFERENCES: Record<string, PolicySection[]> = {
  MOZ: [
    {
      id: "plan",
      title: "The national electrification plan",
      lead:
        "Mozambique's adopted planning reference is the National Least-Cost Geospatial Electrification Plan 2026 to 2030, launched with the Integrated Electrification Platform. It uses OnSSET to compare the grid, mini-grids and standalone solar. It guides planning; it does not replace site checks or feasibility work.",
      items: [
        {
          name: "EDM, the government's launch of the plan and the platform, published 9 Nov 2026",
          url: "https://www.edm.co.mz/noticia/governo-lanca-instrumentos-para-acelerar-a-electrificacao-de-mocambique",
        },
        {
          name: "MIREME, Radar ETE no. 24, 10 Nov 2026, p. 1",
          url: "https://mireme.gov.mz/wp-content/uploads/2026/11/024_Radar-ETE_10-de-Novembro-2026.pdf",
        },
        {
          name: "The Integrated Electrification Platform, about the platform",
          url: "https://piem.mireme.gov.mz/app/about/",
        },
      ],
    },
    {
      id: "connection",
      title: "Connection rules for mini-grids",
      lead:
        "No fixed connection fee for every mini-grid, and no rule that connections are free, was found. The operator proposes its connection charges and ARENE, the energy regulator, approves them.",
      items: [
        {
          name: "Electricity Law 12/2022",
          says: "A mini-grid up to 10 MW needs a concession and pays no concession fees (Art. 20).",
          url: "https://arene.org.mz/wp-content/uploads/2022/08/Lei-de-Electricidade-2022.pdf",
        },
        {
          name: "Decree 93/2021, the off-grid access regulation",
          says: "Mini-grids up to 10 MW, with their connection obligations, processes and contracts.",
          url: "https://arene.org.mz/wp-content/uploads/2023/06/Regulamento-de-Acesso-a-Energia-nas-Zonas-Fora-da-Rede-Decreto-932021.pdf",
        },
        {
          name: "Decree 31/2026, the electricity law's general regulation",
          says: "It leaves mini-grids up to 10 MW under their own rules.",
          url: "https://arene.org.mz/wp-content/uploads/2026/08/Decreto-31-2026-Regulamento-da-Lei-da-Electricidade.pdf",
        },
        {
          name: "Decree 81/2022, the regulatory levy",
          says: "Off-grid mini-grids pay no regulatory levy.",
          url: "https://arene.org.mz/wp-content/uploads/2023/04/Decreto-nr-81.2022-Regulamento-Taxa-Regulatoria.pdf",
        },
        {
          name: "ARENE Resolution 4/ARENE-CA/2022, technical, safety and quality rules",
          says:
            "A connection is obligatory where the customer can pay and it is technically possible, normally within 5 working days. The operator proposes the charges and ARENE approves them; the text sets no amount (Arts. 11 to 13 and 18).",
          url: "https://arene.org.mz/wp-content/uploads/2023/05/Regulamento-de-Normas-Tecnicas-e-de-Seguranca-e-Regulamento-de-Qualidade.pdf",
        },
        {
          name: "ARENE Resolution 1/ARENE-CA/2022, the mini-grid tariff regulation",
          says: "ARENE approves tariffs, and waiving or financing connection fees can count as an accepted cost (Arts. 5 and 10(3)).",
          url: "https://arene.org.mz/wp-content/uploads/2023/05/Regulamento-Tarifario-para-Mini-Redes-nas-Zonas-Fora-da-Rede.pdf",
        },
      ],
    },
    {
      id: "funding",
      title: "Results-based funding programmes",
      lead:
        "These are named programmes, each with its own eligibility and calls, not a national subsidy every site receives. No open mini-grid call without restrictions was found on 18 Nov 2026.",
      items: [
        {
          name: "BGFA2 Mozambique (Nefco), application guidelines",
          says: "A past funding window for mini-grids.",
          url: "https://beyondthegrid.africa/wp-content/uploads/BGFA2-Application-Guidelines_ENG.pdf",
        },
        {
          name: "+ENERGIA Innovative Grids (FUNAE, managed by Bamboo Capital Partners, World Bank financing), call for proposals, Dec 2025",
          says:
            "Up to USD 500 per connection, paid 15%, 40%, 25% and 20% at signature, equipment order, customs clearance and verified connections.",
          url: "https://maisenergia.co.mz/wp-content/uploads/2025/12/RBF-DRE_Innovative-Grids_Call-for-proposals.pdf",
        },
        {
          name: "ASCENT (Trade and Development Bank and Fund), World Bank project document",
          says: "A regional programme that includes Mozambique.",
          url: "https://documents1.worldbank.org/curated/en/099101526141533559/pdf/P181328-25fc054d-2d97-469c-883b-fe0638678d9c.pdf",
        },
        {
          name: "+SOL, the Mozambique Off-Grid Electrification Accelerator (SNV, with Sweden)",
          says: "In Niassa, Tete and Zambézia.",
          url: "https://www.snv.org/project/mozambique-off-grid-electrification-accelerator",
        },
        {
          name: "PURE Rural Mozambique Climate Project (Enabel and FUNAE, Green Climate Fund FP290)",
          url: "https://www.enabel.be/pure-rural-mozambique-climate-project/",
        },
        {
          name: "MEFA II, Energy for All, second phase (African Development Bank), launched 11 Nov 2026",
          says: "FUNAE's off-grid part includes mini-grid works.",
          url: "https://www.edm.co.mz/noticia/lancamento-da-segunda-fase-do-programa-energia-para-todos-mefa-ii",
        },
      ],
    },
  ],
};
