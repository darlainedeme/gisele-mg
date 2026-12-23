// The RAMP archetypes' three citations, wherever Demand names them: the data release, the archetype
// method and the RAMP model, each labelled and linked by its DOI, the full reference on its hover.
// The server's own source text stays beside them as it is: block 3's RAMP_BASIS is step code, and
// changing it would move the lock. One line, so a tab that fits one screen still does; it keeps its
// sources' own words (data-reader-keep).

export interface Citation {
  role: string;
  short: string;
  full: string;
  doi: string;
}

export const RAMP_CITATIONS: Citation[] = [
  {
    role: "Data release",
    short: "Stevanato (2026)",
    full: "Stevanato (2026), Archetypes of rural users in Sub-Saharan Africa for load demand estimation, v1, Zenodo, doi 10.5281/zenodo.22832973, CC BY 4.0.",
    doi: "10.5281/zenodo.22832973",
  },
  {
    role: "Archetype method",
    short: "Stevanato, Sangiorgio, Mereu and Colombo (2023)",
    full: "Stevanato, Sangiorgio, Mereu and Colombo (2023), IEEE PES/IAS PowerAfrica, doi 10.1109/PowerAfrica57932.2023.10363287.",
    doi: "10.1109/PowerAfrica57932.2023.10363287",
  },
  {
    role: "RAMP model",
    short: "Lombardi et al. (2019)",
    full: "Lombardi et al. (2019), Energy 177, doi 10.1016/j.energy.2019.04.097.",
    doi: "10.1016/j.energy.2019.04.097",
  },
];

export function RampCitations({ id }: { id: string }) {
  return (
    <p className="note ramp-cites" data-testid={id} data-reader-keep>
      {RAMP_CITATIONS.map((c, i) => (
        <span key={c.role}>
          {i > 0 && " · "}
          <b>{c.role}:</b>{" "}
          <a href={`https://doi.org/${c.doi}`} title={c.full} target="_blank" rel="noreferrer">
            {c.short}
          </a>
        </span>
      ))}
    </p>
  );
}
