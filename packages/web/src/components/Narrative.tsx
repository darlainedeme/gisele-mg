// The narrative block at the top of every sub-page: what the tab shows, filled from the run, then
// why it matters and what the reader can change, from the sentence file. While the tab's step is
// still computing, the fixed parts show with "Still computing".

import { useState, type ReactNode } from "react";
import { citation, findingFor } from "../content/studies";
import { LEXICON } from "../lexicon";
import { fill, rowsFor, type Values } from "../narrative";
import type { MainPage } from "../pagedefs";

// Study options still needs its own layout pass. Business now has room for its opening.
const NO_ROOM = new Set(["options/what-the-study-may-do"]);

export const UPTAKE_WORDS = "Uptake is the share of households that would connect at a given price; who connects is the households this run connects, year by year.";
const TAB_WORDS: Record<string, { label: string; text: string }> = Object.fromEntries(
  ["demand/uptake", "demand/who-connects", "business/tariff-and-uptake"].map((k) => [k, { label: "Uptake and who connects.", text: UPTAKE_WORDS }]),
);

/** The sentence that tells a tab's two words apart, or null on a tab that uses neither. */
export function tabWords(page: MainPage, tab: string): { label: string; text: string } | null {
  return TAB_WORDS[`${page}/${tab}`] ?? null;
}

// the dated country comparisons on Sun, Wind, Water and Biomass name their source in words; the
// full reference and its pages are on the hover (checked against the publishers' PDFs)
export const CITATIONS: Record<string, string> = {
  "(IRENA and KTH, 2014, Tables 9 and 10)":
    "Source: IRENA and KTH (2014), Estimating the Renewable Energy Potential in Africa: A GIS-based approach, table 10, p. 36 (Mozambique), with the regional sums of table 9.",
  "(UNIDO and ICSHP, 2022, pp. 14 and 15)": "Source: UNIDO and ICSHP (2022), World Small Hydropower Development Report 2022, pp. 14 to 15.",
  "(IRENA, 2026, p. 30)": "Source: IRENA (2026), installed renewable capacity at the end of 2025, p. 30.",
};

/** A sentence with each named source wrapped in its hover. */
export function cited(text: string): ReactNode {
  const found = Object.keys(CITATIONS).filter((k) => text.includes(k));
  if (!found.length) return text;
  const split = new RegExp(`(${found.map((k) => k.replace(/[()]/g, "\\$&")).join("|")})`);
  return text.split(split).map((part, i) =>
    CITATIONS[part] ? (
      <span key={i} className="cite" title={CITATIONS[part]} tabIndex={0}>
        {part}
      </span>
    ) : (
      part
    ),
  );
}

/** The sentences a tab's block shows: "What this shows" filled (empty when nothing fills), and
 * the fixed parts; null for a tab the file has no row for. */
export function narrativeText(
  page: MainPage,
  tab: string,
  values: Values,
  computing: { seconds: number | null } | null,
): { shows: string; why: string; change: string } | null {
  const rows = rowsFor(page, tab);
  if (!rows.length || NO_ROOM.has(`${page}/${tab}`)) return null;
  const shows = computing
    ? `Still computing${computing.seconds !== null ? `: about ${secondsWords(computing.seconds)}` : ""}.`
    : rows
        .map((r) => fill(r.shows, values))
        .filter(Boolean)
        .join(" ");
  // a tab's second wording rows carry no why of their own: the first that has one
  return { shows, why: rows.map((r) => r.why).find(Boolean) ?? "", change: rows.map((r) => r.change).find(Boolean) ?? "" };
}

/** A wait in whole seconds, never "1 seconds". */
export function secondsWords(s: number): string {
  const n = Math.max(1, Math.round(s));
  return `${n} ${n === 1 ? "second" : "seconds"}`;
}

export function Narrative({
  page,
  tab,
  values,
  computing,
}: {
  page: MainPage;
  tab: string;
  values: Values;
  computing: { seconds: number | null } | null;
}) {
  const text = narrativeText(page, tab, values, computing);
  const found = findingFor(page, tab) !== null;
  if (!text) return null;
  return (
    <div className="narrative" data-testid="narrative" data-tour="intro" aria-label="What this tab shows">
      {text.shows && (
        <p className="shows" data-testid="narrative-shows">
          {cited(text.shows)}
        </p>
      )}
      <Found page={page} tab={tab} />
      {/* where the studies say why the tab matters, they stand in for Why it matters, so the block
         stays under 80 words */}
      {(!found || text.change) && (
        <p className="why">
          {!found && (
            <>
              <b>Why it matters.</b> {text.why}
            </>
          )}
          {text.change && (
            <>
              {found ? "" : " "}
              <b>What you can change.</b> {text.change}
            </>
          )}
        </p>
      )}
    </div>
  );
}

/** The line that tells a tab's two words apart, under the tab's opening; nothing on a tab
 * that uses neither word. */
export function TabWords({ page, tab }: { page: MainPage; tab: string }) {
  const words = tabWords(page, tab);
  if (!words) return null;
  return (
    <p className="tab-words" data-testid="narrative-words">
      <b>{words.label}</b> {words.text}
    </p>
  );
}

/** What the studies behind the tab found, in plain words, their sources in the same popover as How
 * this is calculated: nothing for a tab with no studies behind it. */
function Found({ page, tab }: { page: MainPage; tab: string }) {
  const [open, setOpen] = useState(false);
  const f = findingFor(page, tab);
  if (!f) return null;
  return (
    <>
      <p className="found" data-testid="narrative-found">
        <b>What the studies found.</b> {f.text}{" "}
        <button className="sources" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          Sources
        </button>
      </p>
      {open && (
        <div className="why-box" data-testid="narrative-sources">
          <ul>
            {f.cites.map((key) => {
              const c = citation(key, LEXICON);
              if (!c) return null;
              // a link where the lexicon's title ends in one
              const url = /https:\/\/\S+$/.exec(c.title)?.[0].replace(/\.$/, "") ?? null;
              const title = url ? c.title.slice(0, c.title.lastIndexOf(url)).trim() : c.title;
              return (
                <li key={key}>
                  {c.name}, {title}
                  {url && (
                    <>
                      {" "}
                      <a href={url} target="_blank" rel="noreferrer">
                        {url.replace(/^https:\/\//, "")}
                      </a>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </>
  );
}
