// "Built on the DRE Atlas", on pages 1 and 3: what this run adds to the Atlas record, the figures
// both compute side by side with a callout where they disagree, the Atlas's demand rule applied to
// this polygon's own buildings, and every Atlas attribute tagged proxy with the release.

import { useEffect, useState } from "react";
import { api } from "../api";
import type { DrePanel as Panel } from "../types";
import { roleWords, type Overlap } from "../dreOutlines";
import { TagChip, fmt, fmtGrouped } from "./Num";
import { Block, Parts, ScrollBox } from "./ui";

function show(v: unknown, digits = 1): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return fmt(v, Number.isInteger(v) ? 0 : digits);
  return String(v);
}

// the run's own sentences (the panel's note, its callouts, what the run adds, the rule's basis)
// name the DRE Atlas; a reader reads "the settlement atlas"
export function plainAtlas(text: string): string {
  return text
    .replace(/^Atlas id\b/, "Record id")
    .replace(/\bDRE Atlas settlement(s?)\b/g, "settlement$1 in the settlement atlas")
    .replace(/\b([Tt])he DRE Atlas\b/g, "$1he settlement atlas")
    .replace(/\bDRE Atlas\b/g, "settlement atlas")
    .replace(/\bAtlas\b/g, "atlas");
}

const PLACE: Record<string, string> = {
  gap: "fills a gap: the tool has no layer of its own yet",
  beside: "sits beside the run's own figure",
  info: "for the record",
};

/** "Your area contains N": the settlements of the atlas with at least half
 * of their buildings inside the outline, the largest share first, three named. */
export function containedWords(c: NonNullable<Panel["contained"]>): string {
  if (c.count === 0) return "Your area contains no settlement of the settlement atlas: none has half of its buildings inside the outline.";
  const named = c.settlements.slice(0, 3).map((s) => {
    const people = s.population !== null && s.population !== undefined ? `${fmt(s.population, 0)} people, ` : "";
    return `${s.name} (${people}${fmt(s.inside_share * 100, 0)}% of its buildings inside)`;
  });
  const more = c.count > named.length ? `, and ${c.count - named.length} more` : "";
  const what = c.count === 1 ? "settlement" : "settlements";
  return `Your area contains ${fmt(c.count, 0)} ${what} of the settlement atlas, each with at least half of its buildings inside: ${named.join("; ")}${more}.`;
}

/** The line over the table: how many settlements the outline contains and how many it only
 * touches, by the route's rule (at least half of a settlement's buildings inside). */
export function everyWords(overlaps: Pick<Overlap, "role">[]): string {
  const n = overlaps.filter((o) => o.role === "site").length;
  const t = overlaps.length - n;
  const contained = `${fmt(n, 0)} ${n === 1 ? "is" : "are"} contained, with at least half of ${n === 1 ? "its" : "their"} buildings inside`;
  const touched = t ? `, and ${fmt(t, 0)} ${t === 1 ? "is" : "are"} only touched, with less than half inside` : "";
  const what = overlaps.length === 1 ? "settlement" : "settlements";
  return `The outline touches ${fmt(overlaps.length, 0)} ${what} of the settlement atlas: ${contained}${touched}.`;
}

export function DrePanelView({ p, part }: { p: Panel; part?: string }) {
  const s = p.settlement;
  const rule = p.atlas_rule_here;
  const neighbours = (p.overlaps ?? []).filter((o) => o.role === "neighbour");
  const overlaps = p.overlaps ?? [];
  const how = `The DRE Atlas (VIDA for ESMAP, the World Bank and IFC, CC BY 4.0), release ${p.release ?? ""}. Its values are tagged proxy. The run never uses them as inputs where it has its own method.`;
  const compare = (
    <Block title="Built on the settlement atlas" how={how}>
      {p.entry === "dre_atlas" && (
        <p>
          Started from <b>{s?.name ?? ""}</b> in the settlement atlas, outline {p.edited ? "edited" : "as published"}.
        </p>
      )}
      {p.contained && <p data-testid="dre-contained">{containedWords(p.contained)}</p>}
      {p.note && <p className="note">{plainAtlas(p.note)}</p>}
      {s?.callouts.map((c) => (
        <div key={c} className="callout">
          {plainAtlas(c)}
        </div>
      ))}
      {/* what the run adds, the Atlas method's figure here and the table, in one box that scrolls,
         the part's last */}
      <ScrollBox label="The settlement atlas against this run">
        <div className="kvbox">
          {s && (
            <>
              <p>What this run adds to the settlement atlas's record{p.summed ? ` for ${p.summed.join(", ")}` : ""}:</p>
              <ul>
                {s.adds.map((a) => (
                  <li key={a}>{plainAtlas(a)}</li>
                ))}
              </ul>
            </>
          )}
          {rule && (
            <p>
              The settlement atlas's method gives <b>{fmt(rule.kwh_day, 1)} kWh a day</b> here, on this polygon's own {rule.buildings}{" "}
              buildings <TagChip tag={rule.tag} />
              {s?.published_demand_kwh_day !== null && s?.published_demand_kwh_day !== undefined && (
                <>
                  ; the atlas publishes {fmt(s.published_demand_kwh_day, 1)} kWh a day for {s.name}
                  {s.published_matches_rule === true && ", and the two match within 1%"}
                  {s.published_matches_rule === false && ", and the two differ by more than 1% (footprint sources differ)"}
                </>
              )}
              . <span className="note">{plainAtlas(rule.basis)}.</span>
            </p>
          )}
          {neighbours.length > 0 && (
            <p className="note">
              Neighbours, under half inside:{" "}
              {neighbours.map((o) => `${o.name} (${fmt(o.inside_share * 100, 0)}% of its buildings inside)`).join(", ")}.
            </p>
          )}
          {s && (
            <table className="t">
              <thead>
                <tr>
                  <th>Figure</th>
                  <th>Settlement atlas</th>
                  <th>This run</th>
                  <th>Difference</th>
                </tr>
              </thead>
              <tbody>
                {s.compare.map((c) => (
                  <tr key={c.figure} className={c.flag ? "flag" : ""}>
                    <td>
                      {c.label}
                      {c.unit ? ` (${c.unit})` : ""}
                    </td>
                    <td className="n">{show(c.atlas)}</td>
                    <td className="n">{show(c.ours)}</td>
                    <td className="n">{c.difference === null ? "" : show(c.difference)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </ScrollBox>
    </Block>
  );
  const parts = [{ id: "compare", title: "Against this run", body: compare }];
  // every settlement the outline touches, with its record id and figures, contained ones first
  // (Site: "list every atlas polygon the outline contains"); the map draws the same outlines on
  // this sub-page
  if (overlaps.length > 0)
    parts.push({
      id: "overlaps",
      title: `Every settlement it touches, ${overlaps.length}`,
      body: (
        <Block title="Every settlement of the atlas the outline touches" how={how}>
          <p className="note" data-testid="dre-every-lead">
            {everyWords(overlaps)} Buildings and people are the atlas's own counts.
          </p>
          <ScrollBox label="Every settlement of the atlas the outline touches">
            <table className="t" data-testid="dre-every">
              <thead>
                <tr>
                  <th>Settlement and record id</th>
                  <th>In the outline</th>
                  <th className="n">Buildings</th>
                  <th className="n">People</th>
                </tr>
              </thead>
              <tbody>
                {(overlaps as Overlap[]).map((o) => (
                  <tr key={o.dre_id} data-role={o.role}>
                    <td>
                      {o.name}
                      <span className="note mono dre-id">{o.dre_id}</span>
                    </td>
                    <td>
                      {roleWords(o)}, {fmt(o.inside_share * 100, 0)}% inside
                    </td>
                    <td className="n">{fmt(o.atlas_buildings, 0)}</td>
                    <td className="n">{typeof o.atlas_population === "number" ? fmt(o.atlas_population, 0) : <span className="note">not given</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollBox>
        </Block>
      ),
    });
  if (s)
    parts.push({
      id: "attributes",
      title: `Every attribute in the atlas, ${s.attributes.length}`,
      body: (
        <Block title="Every attribute in the settlement atlas" how={how}>
          <ScrollBox label="Every attribute in the settlement atlas">
            <table className="t">
              <tbody>
                {s.attributes.map((a) => (
                  <tr key={a.field}>
                    <td>{plainAtlas(a.label)}</td>
                    <td className="n">
                      {a.status === "computed" ? show(a.value, 2) : plainAtlas(a.note ?? "")}
                      {a.unit && a.status === "computed" ? ` ${a.unit}` : ""}
                    </td>
                    <td>{a.tag && <TagChip tag={a.tag} />}</td>
                    <td className="muted">{PLACE[a.place]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollBox>
        </Block>
      ),
    });
  return parts.length > 1 ? <Parts label="Parts of what the run built on the settlement atlas" parts={parts} initial={part} /> : compare;
}

/** The run's panel, fetched once its site's buildings are in and the sub-page asks for it. */
export function useDrePanel(runId: string | null, ready: boolean): Panel | null {
  const [p, setP] = useState<{ runId: string; panel: Panel } | null>(null);
  useEffect(() => {
    if (!runId || !ready || p?.runId === runId) return;
    let live = true;
    api
      .dre(runId)
      .then((x) => live && setP({ runId, panel: x }))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [runId, ready, p?.runId]);
  return runId && p?.runId === runId ? p.panel : null;
}

/** The atlas entry's figures for the tab's finding sentence: its name and the people it records,
 * only where the outline started from an atlas entry. */
// `atlas_population`, not `population`: the run's Site values carry the twin's own people as
// `population`, which would otherwise fill "the atlas records ... people" before the panel loads, and
// always on a drawn or uploaded outline A site that holds no settlement of the atlas (drawn, its one
// touched settlement less than half inside) says so. Only where the outline did not start from the
// atlas: one that did, whose settlement the current release no longer holds, also reads a null
// `settlement` (`dre_atlas`, or `dre_atlas_combined` for several picks).
export function atlasFigures(p: Panel | null): { atlas_name: string; atlas_population: string | null } | { no_atlas_settlement: string } | null {
  if (p && p.status === "computed" && !p.settlement && !String(p.entry ?? "").startsWith("dre_atlas")) return { no_atlas_settlement: "" };
  if (!p || p.status !== "computed" || p.entry !== "dre_atlas" || !p.settlement) return null;
  const people = p.settlement.attributes.find((a) => a.field === "population")?.value;
  return { atlas_name: p.settlement.name, atlas_population: typeof people === "number" && Number.isFinite(people) ? fmtGrouped(people) : null };
}

/** The panel, where the run has one to show. */
export function DrePanelShown({ p }: { p: Panel | null }) {
  if (!p || p.status !== "computed") return null;
  if (!p.settlement && !(p.overlaps ?? []).length) return null;
  return <DrePanelView p={p} />;
}

/** The panel for the run on screen, fetched once its site's buildings are in. */
export function DrePanel({ runId, ready }: { runId: string | null; ready: boolean }) {
  return <DrePanelShown p={useDrePanel(runId, ready)} />;
}
