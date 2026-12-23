// The Flags tab's "Around the site" list: each context line with its value, its tag and its source
// on hover. It never holds the tab up: while it reads, it says so; if the read fails, it says why.
//
// each line gives its figure once, in its own sentence; each group says in one
// line why it matters to a mini-grid; a line the server could not fill reads as a plain empty
// state, "not yet available for this country" where the gap is the country's, with the
// server's own words on hover.

import type { ReactNode } from "react";
import { TagChip } from "./Num";
import { Block, ScrollBox } from "./ui";
import { lineValue, type ContextLine, type SiteContext } from "../siteContext";
import { plainReason } from "../seen";

// the tab's groups, by what a line is about (nearby places and services together, so the list reads
// at 1440 by 900 on a tab of its own)
export const GROUPS: [string, (key: string) => boolean][] = [
  ["Money and phones", (k) => k.startsWith("money.") || k.startsWith("telecom.")],
  ["Getting there and services", (k) => k.startsWith("access.")],
  ["Water and projects", (k) => k.startsWith("water.") || k.startsWith("projects.")],
  ["Displacement", (k) => k.startsWith("security.")],
  ["Economic activity", (k) => k.startsWith("economy.")],
];

// why each group matters to a mini-grid, a line under its name
export const GROUP_WHY: Record<string, string> = {
  "Money and phones": "How people could pay: mobile money and a phone signal let a mini-grid sell prepaid power and collect from afar.",
  "Getting there and services": "How far the site is from towns, a port and health care: it sets what bringing in equipment and keeping a technician near costs.",
  "Water and projects": "Water points and development projects nearby: possible loads, and partners already at work in the area.",
  Displacement: "People forced from their homes in the district: a sign of insecurity that can delay building and change who lives here.",
  "Economic activity": "Industry and services around the site: the activity that productive loads and paying customers can grow from.",
};

export const NOT_FOR_COUNTRY = "Not yet available for this country.";

/** A line the server could not fill, in plain words: the country's gap, a read that failed,
 * or the server's note as it is. */
export function plainMissing(note: string | null): string {
  const n = (note ?? "").trim();
  if (!n) return "Not available.";
  if (/for this country|mirror/i.test(n)) return NOT_FOR_COUNTRY;
  if (/not read|not reached/i.test(n)) return "Could not be read for this site this time.";
  return `${n.charAt(0).toUpperCase()}${n.slice(1)}${/[.!?]$/.test(n) ? "" : "."}`;
}

// the server's sentences name their sources; a reader sees each by the lexicon's reader name or a
// plain description, the raw name kept in the line's hover and in How this is calculated. Until the
// server gives a reader's text of its own, the page rewrites the names it writes in its fixed
// sentences.
const READER_TEXT: [RegExp, string][] = [
  [/ \(Findex, national\)/g, " (a World Bank survey, national)"],
  [/\bOpenStreetMap and Overture map\b/g, "open maps show"],
  [/\bOpenCelliD maps ([\d,]+) cells\b/g, "The open list of phone masts holds $1 masts"],
  [/ \(AfTS-Db\)/g, ""],
  [/\(Malaria Atlas Project, (\d{4})'s facilities\)/g, "($1's list of facilities)"],
  [/\breported to WPdx\b/g, "on the water point register"],
  [/\bWPdx holds\b/g, "The register holds"],
  [/\bno IATI activity\b/g, "no aid project"],
  [/\(IOM DTM round \d+, ([^)]*)\)/g, "(the UN migration agency's count, $1)"],
  // the economic activity map's units by the lexicon's name, the figure still first ("32 on the
  // activity index for market services")
  [/\bCCG units of\b/g, "on the activity index for"],
];

/** A line's sentence with its sources by reader names. */
export function readerText(text: string): string {
  return READER_TEXT.reduce((t, [re, to]) => t.replace(re, to), text);
}

/** A line's reading with its figure once: the figure in bold where the line's own sentence
 * opens with it, as the page rounds it or as the sentence writes it ("5.0 h", "24.6 min"),
 * else the sentence alone (as "none mapped within 10 km" for 0 places). */
export function readingOf(l: ContextLine): { figure: string | null; rest: string } {
  const text = readerText(l.text.trim());
  if (typeof l.value !== "number") return { figure: null, rest: text };
  const v = lineValue(l);
  if (text.startsWith(v)) return { figure: v, rest: text.slice(v.length) };
  const own = /^\d[\d.,]*/.exec(text)?.[0];
  if (own && l.unit && text.slice(own.length).startsWith(` ${l.unit}`)) {
    const figure = `${own} ${l.unit}`;
    return { figure, rest: text.slice(figure.length) };
  }
  return { figure: null, rest: text };
}

export function groupLines(lines: ContextLine[]): [string, ContextLine[]][] {
  const out = GROUPS.map(([name, has]) => [name, lines.filter((l) => has(l.key))] as [string, ContextLine[]]);
  const placed = new Set(out.flatMap(([, ls]) => ls.map((l) => l.key)));
  const rest = lines.filter((l) => !placed.has(l.key));
  if (rest.length) out.push(["Other", rest]);
  return out.filter(([, ls]) => ls.length > 0);
}

function Status({ ctx, error }: { ctx: SiteContext | null; error: string | null }) {
  if (error) return <div className="note">The site's context could not be read ({error}).</div>;
  if (!ctx) return <div className="note">Reading the site's context…</div>;
  return null;
}

// the Context sub-page each group sits on (and a tab far past one screen splits as Country and
// region did): how to get there and pay on Around the site, the activity and the area's water,
// projects and displacement on Activity nearby Displacement came back from Activity nearby once
// that tab opened on its finding, so each keeps under two screens (B1's rule)
export const AROUND_FIRST = ["Getting there and services", "Money and phones", "Displacement"];

/** The groups of one sub-page: Around the site's own, or every other (`rest`). */
export function aroundGroups(lines: ContextLine[], rest: boolean): [string, ContextLine[]][] {
  return groupLines(lines).filter(([name]) => AROUND_FIRST.includes(name) !== rest);
}

/** The Context page's "Around the site" and "Activity nearby" sub-pages: their lines, grouped. */
export function AroundTheSite({ ctx, error, after, rest = false }: { ctx: SiteContext | null; error: string | null; after?: ReactNode; rest?: boolean }) {
  const title = rest ? "Activity nearby" : "Around the site";
  return (
    <Block title={title} how="Read on request from the site's country, district and surroundings; nothing here enters the study's numbers. Hover a line for its source.">
      <Status ctx={ctx} error={error} />
      {ctx && (
        <ScrollBox label={title}>
          <table className="t around-lines" data-testid="around-the-site">
            {/* fixed columns, so a long name wraps in its own column at every panel width and never
               pushes the reading off the panel */}
            <colgroup>
              <col className="around-name" />
              <col />
              <col className="around-tag" />
            </colgroup>
            {aroundGroups(ctx.lines, rest).map(([name, lines]) => (
              <tbody key={name}>
                <tr className="around-group">
                  <th colSpan={3}>
                    {name}
                    {GROUP_WHY[name] && <span className="around-why">{GROUP_WHY[name]}</span>}
                  </th>
                </tr>
                {lines.map((l) => (
                  <ContextRow key={l.key} l={l} />
                ))}
              </tbody>
            ))}
          </table>
          {/* the card's own line, the figures not in the tool yet, at the list's end */}
          {after}
        </ScrollBox>
      )}
    </Block>
  );
}

/** Flags' pointer to the tab: how many lines were read, and the way there. */
export function AroundSummary({ ctx, error, open }: { ctx: SiteContext | null; error: string | null; open: () => void }) {
  const read = ctx?.lines.filter((l) => l.available).length ?? 0;
  return (
    <div className="around-summary" data-testid="around-summary">
      <b>Around the site</b>{" "}
      {ctx ? (
        <span className="note">
          {read} of {ctx.lines.length} lines read: money and phones, access and health care, water, projects, displacement and economic activity.{" "}
        </span>
      ) : (
        <Status ctx={ctx} error={error} />
      )}
      <button className="link" onClick={open}>
        See them grouped
      </button>
    </div>
  );
}

export function ContextRow({ l }: { l: ContextLine }) {
  return (
    <tr data-line={l.key} title={[l.source, l.date].filter(Boolean).join(", ")}>
      <td>{l.label}</td>
      <td>
        {l.available ? (
          <Reading l={l} />
        ) : (
          <span className="note" title={plainReason(l.note)}>
            {plainMissing(l.note)}
          </span>
        )}
      </td>
      <td>
        <TagChip tag={l.tag} />
      </td>
    </tr>
  );
}

function Reading({ l }: { l: ContextLine }) {
  const { figure, rest } = readingOf(l);
  return (
    <span className="around-reading">
      {figure && <b>{figure}</b>}
      {rest}
    </span>
  );
}

/** The displacement line under the Risks register's security row. */
export function DisplacementEvidence({ ctx }: { ctx: SiteContext | null }) {
  const l = ctx?.lines.find((x) => x.key === "security.displacement");
  if (!l) return null;
  return <span data-testid="displacement"> {l.available ? l.text : l.note}</span>;
}
