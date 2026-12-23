// Context, Policy and regulation: the national electrification plan, the connection rules for
// mini-grids and the results-based funding programmes, each item linked to its primary source
// (content/policyReferences.ts). Display only: nothing here reads or moves a run.

import { Block } from "../components/ui";
import { POLICY_REFERENCES } from "../content/policyReferences";

export function PolicyReferencesBlock({ iso3, country }: { iso3: string; country: string }) {
  const sections = POLICY_REFERENCES[iso3];
  if (!sections) return null;
  return (
    <Block title={`The plan, connection rules and funding in ${country}`}>
      <div className="policy-references" data-testid="policy-references">
        {sections.map((s) => (
          <section key={s.id} data-testid={`policy-${s.id}`}>
            <h4>{s.title}</h4>
            <p>{s.lead}</p>
            <ul>
              {s.items.map((it) => (
                <li key={it.url}>
                  <a href={it.url} target="_blank" rel="noreferrer">
                    {it.name}
                  </a>
                  {it.says ? `: ${it.says}` : null}
                </li>
              ))}
            </ul>
          </section>
        ))}
        <p className="note">
          Each item links its primary source, from research of 18 November 2026.
        </p>
      </div>
    </Block>
  );
}
