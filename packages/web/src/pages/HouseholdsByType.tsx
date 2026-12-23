// Demand, Households by group: in place of the household record and the planned household
// archetypes, one row per type of household, how many there are, how many are connected in the year
// shown, their kWh and the appliances of the RAMP tier block 3 took the type's hourly shape from.
// In the granular view only, the tab links the run's household file, one row per modelled
// household; it offers no upload, which stays off before the release.

import { useState } from "react";
import { api } from "../api";
import { fmt, fmtGrouped, TagChip } from "../components/Num";
import { Block } from "../components/ui";
import { RampCitations } from "./rampCitations";
import { applianceText, blankWhy, kwhMonth, useHouseholdTypes, type HouseholdTypes } from "../householdTypes";

// the load model's reader name (the lexicon's ramp-archetypes)
const RAMP_READER = "Household use through the day";

/** The summary's basis in a reader's words: steps by what they do, the load model by its
 * lexicon name, no code names (the reader rule). The server's own words otherwise, shown in
 * full under How this is calculated. */
export function plainBasis(s: string): string {
  return plainSteps(s)
    .replace(/\bRAMP tier\b/g, `tier in ${RAMP_READER}`)
    .replace(/\bthe RAMP library\b/g, `the ${RAMP_READER} library`)
    .replace(/\bRAMP\b/g, RAMP_READER);
}

/** Steps by what they do and no code names, for How this is calculated, which keeps the
 * sources' own names. */
export function plainSteps(s: string): string {
  return s
    .replace(/\bBlock 3's\b/g, "The demand step's")
    .replace(/\bBlock 3\b/g, "The demand step")
    .replace(/\bblock 3's\b/g, "the demand step's")
    .replace(/\bblock 3\b/g, "the demand step")
    .replace(/\bthe bundle's\b/g, "the case's")
    
    .replace(/\s*\(`[^`]*`\)/g, "")
    .replace(/`([^`]*)`/g, "$1");
}

/** What a household of each type runs: the tier's appliances, and its fans and air conditioner
 * only where the site has cooling months. Shown for every type, few or not: it names no one. */
export function RunsList({ d }: { d: HouseholdTypes }) {
  const cooling = Boolean(d.cooling_months);
  return (
    <dl className="runs" data-testid="types-runs">
      {(d.types ?? []).map((t) => {
        const extra = cooling ? t.cooling_appliances : [];
        return (
          <div key={t.type} data-type={t.type}>
            <dt>{t.type}</dt>
            <dd>
              {t.appliances.map(applianceText).join(", ")}
              {extra.length > 0 && `; in the cooling months also ${extra.map(applianceText).join(", ")}`}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

export function TypesTable({ d }: { d: HouseholdTypes }) {
  const types = d.types ?? [];
  const totals = d.totals;
  const perConnected = totals && totals.connected && totals.kwh_year !== null ? totals.kwh_year / totals.connected / 12 : null;
  return (
    <table className="t fit-narrow" data-testid="households-by-type">
      <thead>
        <tr>
          <th title="Each group is a service level: the largest a household's appliances use and its budget covers">Group</th>
          <th className="n">Households</th>
          <th className="n">Connected</th>
          <th className="n">kWh in the year</th>
          <th className="n">kWh a month, each connected</th>
        </tr>
      </thead>
      <tbody>
        {types.map((t) => {
          const why = blankWhy(t);
          return (
            <tr key={t.type} data-type={t.type} data-few={t.few_households ? "true" : "false"}>
              <td>{t.type}</td>
              <td className="n">{fmtGrouped(t.households)}</td>
              {why ? (
                <td colSpan={3} className="note">
                  {why}
                </td>
              ) : (
                <>
                  <td className="n">{fmt(t.connected ?? 0, 1)}</td>
                  <td className="n">{fmtGrouped(Math.round(t.kwh_year ?? 0))}</td>
                  <td className="n">{fmt(kwhMonth(t) ?? 0, 1)}</td>
                </>
              )}
            </tr>
          );
        })}
      </tbody>
      {totals && (
        <tfoot>
          <tr>
            <th>All households</th>
            <td className="n">{fmtGrouped(totals.households)}</td>
            {totals.few_households || totals.connected === null || totals.kwh_year === null ? (
              <td colSpan={3} className="note">
                Not shown: fewer than 3 households
              </td>
            ) : (
              <>
                <td className="n">{fmt(totals.connected, 1)}</td>
                <td className="n">{fmtGrouped(Math.round(totals.kwh_year))}</td>
                <td className="n">{perConnected === null ? "" : fmt(perConnected, 1)}</td>
              </>
            )}
          </tr>
        </tfoot>
      )}
    </table>
  );
}

/** The household file's link, for the case, draw and year the tab shows: only in the granular view,
 * where the route serves it, and only for a run that stores its households. The file opens on the
 * wealth index's credit where the households read the index. */
export function HouseholdsCsv({ runId, d, year, granular }: { runId: string; d: HouseholdTypes; year: number; granular: boolean }) {
  if (!granular || d.status !== "stored" || !d.bundle) return null;
  return (
    <p className="note types-csv" data-testid="households-csv">
      <a href={api.householdsCsvUrl(runId, d.bundle, d.draw ?? null, d.year ?? year)} download>
        Download households (CSV)
      </a>{" "}
      One row per modelled household, with its building and coordinates.
    </p>
  );
}

export function HouseholdsByType({ runId, bundle, granular = false }: { runId: string | null; bundle: string; granular?: boolean }) {
  const [year, setYear] = useState(1);
  const [retry, setRetry] = useState(0);
  const state = useHouseholdTypes(runId, bundle, year, retry);
  if (!runId) return null;
  if (state && "error" in state)
    return (
      <div role="alert">
        Households by group could not be read: {state.error} <button onClick={() => setRetry((n) => n + 1)}>Retry</button>
      </div>
    );
  if (!state) return <div className="waiting">Reading the households by group.</div>;
  const d = state.data;
  if (d.status === "unavailable")
    return (
      <Block title="Households by group">
        <p data-testid="types-unavailable">{plainBasis(d.basis)}</p>
      </Block>
    );
  const years = [1, 5].filter((y) => y <= (d.years ?? 1));
  return (
    <Block
      title={`Households by group, year ${d.year ?? year}`}
      how={
        <>
          <p>{plainSteps(d.basis)}</p>
          {d.rule && <p>{plainSteps(d.rule)}</p>}
          {/* the citation, in its source's own words */}
          {d.source && <p data-testid="types-source">Appliance lists from {RAMP_READER}: {d.source}.</p>}
          {d.source && <RampCitations id="types-ramp-cites" />}
        </>
      }
    >
      <div className="row">
        <span className="note">
          <TagChip tag="default" /> Synthetic households at the offer, the case's median draw.
        </span>
        {years.length > 1 && (
          <span className="seg years" role="group" aria-label="The year shown" data-testid="types-year">
            {years.map((y) => (
              <button key={y} className={y === year ? "on" : ""} aria-pressed={y === year} onClick={() => setYear(y)}>
                Year {y}
              </button>
            ))}
          </span>
        )}
      </div>
      <TypesTable d={d} />
      <HouseholdsCsv runId={runId} d={d} year={year} granular={granular} />
      <h3 className="runs-head">What a household of each group runs</h3>
      <RunsList d={d} />
      <p className="note types-basis">
        {/* Why the year's connected households are fewer than Who connects' count, and not whole */}
        <span data-testid="types-connected-why">
          Connected is the share of the households that connect at the offer which the take-up ramp has reached by year{" "}
          {d.year ?? year}, all of them from year 3 as Who connects counts them: expected numbers, so not whole.
        </span>{" "}
        <span data-testid="types-basis">{plainBasis(d.basis)}</span>
      </p>
    </Block>
  );
}
