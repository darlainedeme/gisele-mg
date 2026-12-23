// How a mini-grid gets permission to operate, on Context's Policy and regulation, above the country
// table's rules: one short paragraph per heading, every sentence with its article beside it, linked
// to ARENE's copy of the decree, the size categories as a table, and the category the study's own
// system falls in. A country with no text yet reads so in one line.

import { Block } from "../components/ui";
import { categoryOf, LICENCE_PROCESS, type LicenceLine, type LicenceProcess } from "../content/licenceProcess";
import type { Study } from "../study";
import { capacityOf } from "./supplySizes";

/** The system's installed capacity in kW, the sum of its sources as Supply sizes them (the
 * detailed sizing's, else the preview's), with each source's share; null before Supply sizes. */
export function installedKw(study: Study): { kw: number; parts: { key: string; kw: number }[] } | null {
  const b = study.blocks.block6 ?? study.blocks.block6_preview;
  if (!b) return null;
  const parts = capacityOf(b, b)
    .sources.filter((s) => s.kw > 0)
    .map((s) => ({ key: s.key, kw: s.kw }));
  const kw = parts.reduce((t, p) => t + p.kw, 0);
  return kw > 0 ? { kw, parts } : null;
}

const SOURCE_WORDS: Record<string, string> = { solar: "solar", generator: "generator", biomass: "biomass", wind: "wind", water: "hydro" };

const kwText = (kw: number): string => (kw >= 1000 ? `${(kw / 1000).toLocaleString("en", { maximumFractionDigits: 2 })} MW` : `${Math.round(kw).toLocaleString("en")} kW`);

/** The sentence saying which category the study's system falls in, and what that asks of it. */
export function studyCategoryLine(p: LicenceProcess, installed: ReturnType<typeof installedKw>): string {
  if (!installed) return "The study's category shows here once Supply has sized its system.";
  const what = installed.parts.length > 1 ? ` (${installed.parts.map((x) => `${kwText(x.kw)} ${SOURCE_WORDS[x.key] ?? x.key}`).join(", ")})` : ` of ${SOURCE_WORDS[installed.parts[0].key] ?? installed.parts[0].key}`;
  const head = `As Supply sizes it, this study's system has ${kwText(installed.kw)} installed${what}`;
  const cat = categoryOf(p, installed.kw);
  if (!cat) return `${head}, above the ${kwText(p.maxKw)} the decree covers.`;
  if (p.exempt.categories.includes(cat.n)) return `${head}, so it falls in category ${cat.n}: it needs the concession but neither licence.`;
  return `${head}, so it falls in category ${cat.n} (${cat.range}): it needs the concession and, unlike category ${p.exempt.categories.join(" and ")}, the establishment and operating licences.`;
}

function Ref({ line, url }: { line: LicenceLine; url: string }) {
  if (line.in) {
    return <span className="licence-ref">({line.ref})</span>;
  }
  return (
    <a className="licence-ref" href={url} target="_blank" rel="noreferrer" title="The decree's gazetted text, ARENE's copy">
      ({line.ref})
    </a>
  );
}

function Paragraph({ lines, url }: { lines: LicenceLine[]; url: string }) {
  return (
    <p>
      {lines.map((l, i) => (
        <span key={i}>
          {i > 0 && " "}
          {l.text} <Ref line={l} url={url} />
        </span>
      ))}
    </p>
  );
}

export function LicenceProcessBlock({ study, iso3, country }: { study: Study; iso3: string; country: string }) {
  const p = LICENCE_PROCESS[iso3];
  if (!p) {
    return (
      <p className="note" data-testid="licence-process">
        How a mini-grid gets permission to operate in {country} is not yet written up here.
      </p>
    );
  }
  const installed = installedKw(study);
  return (
    <Block title={`How a mini-grid gets permission to operate in ${country}`}>
      <div className="licence-process" data-testid="licence-process">
        <p className="note">
          From the text of{" "}
          <a href={p.url} target="_blank" rel="noreferrer">
            {p.decree}
          </a>{" "}
          ({p.gazette}), each sentence with its article.
        </p>
        <div className="licence-sections">
          {p.sections.map((s) => (
            <section key={s.id} data-testid={`licence-${s.id}`}>
              <h4>{s.title}</h4>
              {s.id === "categories" && (
                <>
                  <table className="licence-categories" data-testid="licence-categories">
                    <thead>
                      <tr>
                        <th>Category</th>
                        <th>
                          Installed capacity{" "}
                          <a className="licence-ref" href={p.url} target="_blank" rel="noreferrer">
                            ({p.categoriesRef})
                          </a>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {p.categories.map((c) => (
                        <tr key={c.n}>
                          <td>{c.n}</td>
                          <td>{c.range}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
              <Paragraph lines={s.lines} url={p.url} />
              {s.id === "categories" && (
                <p className="licence-study" data-testid="licence-study">
                  {studyCategoryLine(p, installed)}
                </p>
              )}
            </section>
          ))}
        </div>
      </div>
    </Block>
  );
}
