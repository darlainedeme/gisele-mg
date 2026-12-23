// The river reaches near the site: on Site and resource's Water tab, block 5's reaches reading with the Study
// options switch "Hydro reading" (block5.hydro_option) on. HydroRIVERS's reaches within the reading's radius, each
// with its fall on GLO-30 (the valley floor and the line's own pixels), RiverATLAS's lowest month as a labelled
// provisional flow, the two abstraction cases and the gate. A single site sizes only the reach the user confirms
// here, and only once its flow is confirmed: an entered natural flow, an entered design take, or the user's
// acceptance of the RiverATLAS figure shown with its label. With the Study options switch "Propose a river reach"
// on, the reaches are numbered 1 to N, the first is proposed in its own colour with one sentence, and its row
// takes the flow it needs.

import { Fragment, useState } from "react";
import { TagChip, fmt } from "../components/Num";
import { Block, Pager, ScrollBox } from "../components/ui";
import { HYDROSHEDS_ATTRIBUTION, RIVERATLAS_ATTRIBUTION, RIVERATLAS_CITATION } from "../content/licences";
import type { RunParams } from "../types";
import { at, type Rec } from "./common";

export const REACH = "block5.hydro_reach";
export const ACCEPT = "block5.hydro_accept_proxy";
export const NATURAL = "block5.hydro_natural_flow_m3s";
export const DESIGN = "block5.hydro_design_flow_m3s";
export const HEAD = "block5.hydro_head_m";

/** Block 5's reaches reading, or null when the switch was off (or the run is older). */
export function reachesOf(b5: unknown): Rec | null {
  const r = at(b5, "hydro_reaches");
  return r && typeof r === "object" ? (r as Rec) : null;
}

/** The run's assumptions with `changes` on top, so a re-run keeps every edit the user made. */
export function withAssumptions(params: Partial<RunParams> | undefined, changes: Record<string, unknown>): Partial<RunParams> {
  return { assumptions: { ...(params?.assumptions ?? {}), ...changes } };
}

/** The inputs that belong to one reach: a newly chosen or cleared reach starts with none of the
 * last one's acceptance, flow, take or head, every other edit kept. */
export const REACH_FIELDS: Record<string, unknown> = { [ACCEPT]: false, [NATURAL]: 0, [DESIGN]: 0, [HEAD]: 0 };

/** The re-run that confirms reach `id`, the last reach's inputs cleared. */
export function selectReach(params: Partial<RunParams> | undefined, id: number): Partial<RunParams> {
  return withAssumptions(params, { ...REACH_FIELDS, [REACH]: id });
}

/** The re-run that clears the confirmed reach and its inputs. */
export function clearReach(params: Partial<RunParams> | undefined): Partial<RunParams> {
  return withAssumptions(params, { ...REACH_FIELDS, [REACH]: 0 });
}

const n = (v: unknown, digits = 1): string => (typeof v === "number" ? fmt(v, digits) : "–");
const cap = (v: unknown): string => {
  const t = String(v ?? "");
  return t ? t[0].toUpperCase() + t.slice(1) : t;
};
const recs = (v: unknown): Rec[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Rec[]) : []);
const TESTS: [string, string][] = [
  ["head", "the drop in elevation"],
  ["q95", "dry-season flow"],
  ["dry_kw", "dry-season power"],
  ["distance", "distance to the site"],
];

// block 5's sentences name the river and elevation datasets; a reader reads what each is (plain
// names). The credits line and How this is calculated keep the names.
const RIVER_WORDS: [RegExp, string][] = [
  [/\bHydroRIVERS and RiverATLAS's\b/g, "the river map and the river flow data's"],
  [/\bHydroRIVERS and RiverATLAS\b/g, "the river map and the river flow data"],
  [/\bHydroRIVERS (reach(?:\(es\)|es)?)(?![\w(])/g, "$1 on the river map"],
  [/\bHydroRIVERS's\b/g, "the river map's"],
  [/\bHydroRIVERS\b/g, "the river map"],
  [/\ba RiverATLAS row\b/g, "a row of the river flow data"],
  [/\bthe RiverATLAS figure\b/g, "the river flow data's figure"],
  [/\bRiverATLAS lowest\b/g, "the river flow data's lowest"],
  [/\bRiverATLAS's\b/g, "the river flow data's"],
  [/\bRiverATLAS\b/g, "the river flow data"],
  [/\bthree GLO-30 cells\b/g, "three cells of the elevation model"],
  [/\bno GLO-30 tile\b/g, "no tile of the elevation model"],
  [/\bGLO-30's\b/g, "the elevation model's"],
  [/\b(?:Copernicus )?GLO-30\b/g, "the elevation model"],
  [/\bthe DEM window\b/g, "the elevation model's window"],
  [/\bthe Overture water lines\b/g, "the open map data's water lines"],
  [/\bOverture's\b/g, "the open map data's"],
  [/\bOverture(?: Maps)?\b/g, "the open map data"],
];

/** Block 5's words with each dataset by a plain description, "The" where one opens a sentence
 * after a full stop (a caller that shows the text as a sentence of its own capitalises it). */
export function riverWords(s: string): string {
  const t = RIVER_WORDS.reduce((x, [re, to]) => x.replace(re, to), s);
  return t.replace(/([.!?]\s+)the (river map|river flow data|elevation model|open map data)/g, "$1The $2");
}

/** Block 5's sentences as the page shows them: a bracketed Study options setting name, which the
 * stored sentence keeps for the record, is dropped, and each dataset reads by what it is. */
export function plain(s: unknown): string {
  return riverWords(String(s ?? "")
    .replace(/\s*\((?:block5\.)?hydro_[a-z0-9_]+\)/g, "")
    .replace(/\bfirm credit is zero\b/gi, "the study counts no dependable power from this estimate")
    .replace(/\bhas no firm credit\b/gi, "does not count as dependable power")
    .replace(/\bUNCONFIRMED\b/g, "awaiting confirmation")
    .replace(/\bgate\b/gi, "initial checks"));
}

/** Why the reaches aren't read, in words: a river table the private store doesn't hold for the
 * site's country reads as data not yet in the tool, never as a storage path. */
export function reachesReason(reason: unknown): string {
  const s = String(reason ?? "");
  if (/could not be read from the private store \(NotFound\)/.test(s)) {
    return "the river map and the river flow data aren't in the tool's data for this site's country yet";
  }
  if (/private store/.test(s)) return "the river data could not be read just now; running the study again may read it";
  return s;
}

// a list in words: "a, b and c"
const and = (xs: string[]): string => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0] ?? "");

/** The initial checks in words, including any the data could not complete. */
export function reachChecks(r: Rec): string {
  const gate = (r.gate ?? {}) as Record<string, string>;
  const failed = TESTS.filter(([k]) => gate[k] === "fail").map(([, w]) => w);
  const open = TESTS.filter(([k]) => gate[k] === "not_evaluated").map(([, w]) => w);
  if (r.outcome === "admitted") return "Passes the initial checks";
  if (failed.length > 0) return `Fails on ${and(failed)}`;
  return open.length > 0 ? `More information needed on ${open.join(", ")}` : "More information needed";
}

/** The fall the proposal's order reads for a reach: the smaller of the valley floor's and the
 * stream line's, as block 5's initial checks read it. */
function headOf(x: Rec): number | null {
  const falls = [x.fall_m, x.line_fall_m].filter((f): f is number => typeof f === "number");
  return falls.length ? Math.min(...falls) : null;
}

/** Why the proposed reach is proposed when it doesn't pass the initial checks, from what the run
 * stores for it: its outcome, the checks it fails and what it needs. Block 5 proposes, of the
 * reaches in the country or near its border, those that pass first, then those it could not check
 * in full, then those that fail a check, each by fall; the sentence says "the largest fall" only
 * where the stored falls bear it out. */
export function proposalReason(b5: unknown): string | null {
  const r = reachesOf(b5);
  const p = (r?.proposal ?? null) as Rec | null;
  if (!r || !p) return null;
  const rows = recs(r.reaches);
  const x = rows.find((y) => y.reach_id === p.reach_id);
  if (!x || x.outcome === "admitted" || (x.outcome !== "fails" && x.outcome !== "not_evaluated")) return null;
  const inside = (y: Rec) => y.border === undefined || y.border === null || y.border === "inside" || y.border === "near";
  const peers = rows.filter((y) => inside(y) && y.outcome === x.outcome);
  const head = headOf(x);
  const largest = head !== null && peers.every((y) => (headOf(y) ?? -Infinity) <= head);
  const group = x.outcome === "fails" ? "the reaches that fail a check" : "the reaches the data could not check in full";
  const where = rows.some((y) => !inside(y)) ? " in the country or near its border" : "";
  const gate = (x.gate ?? {}) as Record<string, string>;
  const failed = TESTS.filter(([k]) => gate[k] === "fail").map(([, w]) => w);
  const open = TESTS.filter(([k]) => gate[k] === "not_evaluated").map(([, w]) => w);
  const why = p.needs === "flow" ? "for a measured flow" : p.needs === "survey" ? "for a survey of its fall" : "for a closer look";
  const tail = x.outcome === "fails" && failed.length ? `; it fails on ${and(failed)}` : open.length ? `; it needs more information on ${and(open)}` : "";
  const number = typeof x.rank === "number" ? x.rank : rows.indexOf(x) + 1;
  return largest
    ? `Reach ${number} has the largest fall of ${group}${where}, ${n(head)} m, so it is proposed ${why}${tail}.`
    : `Reach ${number} comes first of ${group}${where} in the study's order, by fall and then nearness, so it is proposed ${why}${tail}.`;
}

/** A run parameter's value from block 5's stored parameters, or null. */
export function paramOf(b5: unknown, key: string): number | null {
  const v = (at(b5, "parameters") as Rec | null)?.[key] as Rec | undefined;
  return v && typeof v.value === "number" ? v.value : null;
}

/** The share of each day's natural flow that may be taken, the environmental reserve and the
 * share's citation, as the run holds them. */
export function takeRule(b5: unknown): { share: number | null; reserve: number | null; cite: string | null } {
  const note = String(((at(b5, "parameters") as Rec | null)?.hydro_share as Rec | undefined)?.note ?? "");
  return {
    share: paramOf(b5, "hydro_share"),
    reserve: paramOf(b5, "hydro_reserve_fraction"),
    // the author and year only ("Richter et al. 2012"), never a note's own references
    cite: note.match(/[A-Z][A-Za-z'-]+(?: et al\.| and [A-Z][A-Za-z'-]+)? (?:19|20)\d{2}/)?.[0] ?? null,
  };
}

const pct = (v: number): string => fmt(v * 100, 0);

/** A flow with its two significant figures, never fewer than the table's three decimals, so the
 * take shows its last digit (0.0028, not 0.003). */
export function flowText(v: number): string {
  const d = v > 0 ? Math.max(3, 1 - Math.floor(Math.log10(v))) : 3;
  return fmt(v, d);
}

/** A proposal sentence that gives the dry-season take names where it comes from: the lowest
 * month, the share that may be taken and the take, as the table's flow column reads (
 * the sentence's 0.0028 m³/s beside the table's 0.014). */
export function takeWords(sentence: string, x: Rec | undefined, share: number | null): string {
  const m = sentence.match(/The flow it could take in the dry season, ([\d.e-]+) m3\/s, is below the ([\d.e-]+) m3\/s/);
  const lowest = ((x?.flow ?? {}) as Rec).lowest_month_m3s;
  if (!m || typeof lowest !== "number") return sentence;
  const take = Number(m[1]);
  const named =
    share !== null && Math.abs(share * lowest - take) <= Math.max(1e-6, take * 0.01)
      ? `lowest month ${flowText(lowest)} m³/s, of which ${pct(share)}% may be taken = ${flowText(take)} m³/s`
      : `${flowText(take)} m³/s of the lowest month's ${flowText(lowest)} m³/s, after the environmental reserve and any other committed use`;
  return sentence.replace(m[0], `The flow it could take in the dry season (${named}) is below the ${flowText(Number(m[2]))} m³/s`);
}

export function reachSelectionReason(b5: unknown): string | null {
  const r = reachesOf(b5);
  const rows = recs(r?.reaches);
  if (typeof r?.confirmed_reach === "number") {
    return rows.some((x) => x.reach_id === r.confirmed_reach) ? "This reach is highlighted because you selected it for the study." : null;
  }
  const proposal = r?.proposal as Rec | undefined;
  const proposed = proposal && rows.find((x) => x.reach_id === proposal.reach_id);
  if (!proposed) return null;
  if (proposed.outcome === "admitted") return "The study suggests this reach because it offers the most estimated dry-season power among the reaches that pass the initial checks.";
  // a reach proposed without passing: its reason sits beside the count of those that pass,
  // not in a second, vaguer line here
  return null;
}

function Row({
  r,
  number,
  confirmed,
  onUse,
  ranked = false,
  proposed = false,
  highlighted = false,
  onHover,
  lead = false,
}: {
  r: Rec;
  number: number;
  confirmed: boolean;
  onUse?: () => void;
  ranked?: boolean;
  proposed?: boolean;
  highlighted?: boolean;
  onHover?: (id: number | null) => void;
  // a row with its own line under it, the proposed reach's flow
  lead?: boolean;
}) {
  const flow = (r.flow ?? {}) as Rec;
  const centre = recs(r.cases)[0];
  const cls = [confirmed ? "on" : "", proposed ? "proposed" : "", highlighted ? "hi" : "", lead ? "lead" : ""].filter(Boolean).join(" ");
  return (
    <tr
      data-reach={String(r.reach_id)}
      data-proposed={proposed ? "true" : undefined}
      className={cls || undefined}
      onMouseEnter={onHover ? () => onHover(Number(r.reach_id)) : undefined}
      onMouseLeave={onHover ? () => onHover(null) : undefined}
    >
      {ranked && (
        <td className="n">
          <b>{typeof r.rank === "number" ? String(r.rank) : "–"}</b>
        </td>
      )}
      <td>
        {ranked ? "River reach" : `Reach ${number}`}
        {proposed && <span className="proposed-mark">proposed</span>}
        {/* the reach's choice under its name, so no column is kept for it alone */}
        {confirmed ? (
          <div>
            <b>confirmed</b>
          </div>
        ) : onUse ? (
          <div>
            <button className="link nw" onClick={onUse}>
              Use this reach
            </button>
          </div>
        ) : null}
        {/* the border rule: why a reach is not proposable, or that it lies near the border; written
           only with the proposals on */}
        {typeof r.border_note === "string" && (
          <div className="reach-border" data-testid="reach-border">
            {cap(plain(r.border_note))}
          </div>
        )}
      </td>
      <td className="n">{n(r.distance_m, 0)} m</td>
      <td className="n">
        {typeof r.fall_m === "number" ? `${n(r.fall_m)} m` : "not read"}
        {/* the stretch it falls over, then the fall read on the stream line itself, under the
            figure so the column keeps to its width */}
        {typeof r.fall_m === "number" && typeof r.over_m === "number" && <div className="note">{`over\u00a0${n(r.over_m, 0)}\u00a0m`}</div>}
        {typeof r.line_fall_m === "number" && r.line_fall_m !== r.fall_m && (
          <div
            className="note"
            title="The same fall read on the elevation model's cells under the mapped stream line itself, beside the valley floor's reading above it. The initial checks read the smaller of the two."
          >
            {/* a figure and its unit never part, however narrow the column */}
            {n(r.line_fall_m)}
            {"\u00a0"}m on the mapped stream line
          </div>
        )}
      </td>
      <td className="n">
        {flow.outcome === "evaluated" ? (
          <>
            {n(flow.lowest_month_m3s, 3)} m³/s <TagChip tag="proxy" />
          </>
        ) : (
          // the reason under the figure, where a numeric cell's note wraps in body text, so a long
          // reason never runs the table off the card
          // the reason on its own line across the table, under the reach
          "not evaluated"
        )}
      </td>
      {/* the share is the column's, named in its head */}
      <td className="n">{centre ? `${n(centre.dry_kw)} kW` : "–"}</td>
      <td>
        {reachChecks(r)}
        {typeof r.head_note === "string" && <div className="note">{cap(plain(r.head_note))}</div>}
      </td>
    </tr>
  );
}

function OwnFigures({ params, onRerun }: { params?: Partial<RunParams>; onRerun: (c: Partial<RunParams>) => void }) {
  const a = (params?.assumptions ?? {}) as Record<string, unknown>;
  const start = (k: string) => (typeof a[k] === "number" && (a[k] as number) > 0 ? String(a[k]) : "");
  const [natural, setNatural] = useState(start(NATURAL));
  const [design, setDesign] = useState(start(DESIGN));
  const [head, setHead] = useState(start(HEAD));
  const num = (s: string): number => {
    const v = Number(s);
    return Number.isFinite(v) && v > 0 ? v : 0;
  };
  return (
    <div className="note" data-testid="hydro-own-figures">
      Enter your own measurements for this reach. Leave a field empty or enter 0 to keep the study's estimate.{" "}
      <label>
        river flow <input type="number" min="0" step="any" value={natural} onChange={(e) => setNatural(e.target.value)} /> m³/s
      </label>{" "}
      <label>
        flow for the turbine <input type="number" min="0" step="any" value={design} onChange={(e) => setDesign(e.target.value)} /> m³/s
      </label>{" "}
      <label>
        drop in elevation <input type="number" min="0" step="any" value={head} onChange={(e) => setHead(e.target.value)} /> m
      </label>{" "}
      <button className="btn" onClick={() => onRerun(withAssumptions(params, { [NATURAL]: num(natural), [DESIGN]: num(design), [HEAD]: num(head) }))}>
        Add these to the run
      </button>
    </div>
  );
}

/** The proposed reach's one input: the flow at its intake, which sizes it with that flow. */
function ProposedFlow({ id, params, onRerun }: { id: number; params?: Partial<RunParams>; onRerun: (c: Partial<RunParams>) => void }) {
  const [flow, setFlow] = useState("");
  const v = Number(flow);
  const ok = Number.isFinite(v) && v > 0;
  return (
    <span data-testid="hydro-proposed-flow">
      <label>
        flow at the intake <input type="number" min="0" step="any" value={flow} onChange={(e) => setFlow(e.target.value)} /> m³/s
      </label>{" "}
      <button className="btn" disabled={!ok} onClick={() => onRerun(withAssumptions(params, { ...REACH_FIELDS, [REACH]: id, [NATURAL]: v }))}>
        Size it with this flow
      </button>
    </span>
  );
}

/** The re-run that confirms the proposed reach and the river data's flow shown with it: one
 * click, its acceptance said on the button. */
export function confirmProposed(params: Partial<RunParams> | undefined, id: number): Partial<RunParams> {
  return withAssumptions(params, { ...REACH_FIELDS, [REACH]: id, [ACCEPT]: true });
}

export const REACHES_SHOWN = 4;

export function HydroReaches({
  b5,
  params,
  onRerun,
  highlight = null,
  onHover,
}: {
  b5: unknown;
  params?: Partial<RunParams>;
  onRerun?: (changes: Partial<RunParams>) => void;
  /** the reach the map's pointer is on, highlighted in its row */
  highlight?: number | null;
  onHover?: (id: number | null) => void;
}) {
  // four reaches at a time, Previous and Next under the table
  const [from, setFrom] = useState(0);
  const r = reachesOf(b5);
  if (!r) return null;
  const rows = recs(r.reaches);
  const chosen = typeof r.confirmed_reach === "number" ? (r.confirmed_reach as number) : null;
  const accepted = Boolean(((params?.assumptions ?? {}) as Record<string, unknown>)[ACCEPT]);
  const scheme = recs(r.schemes).find((s) => s.reach_id === chosen && s.confirmed);
  const floor = (r.floor_search ?? null) as Rec | null;
  // acceptance is offered only for a valid RiverATLAS figure on the reach chosen
  const picked = rows.find((x) => x.reach_id === chosen);
  const pickedNumber = picked ? (typeof picked.rank === "number" ? picked.rank : rows.indexOf(picked) + 1) : null;
  const validProxy = ((picked?.flow ?? {}) as Rec).outcome === "evaluated";
  const use = (id: number) => onRerun?.(selectReach(params, id));
  // E6: the reaches numbered and the first proposed, with the Study options switch on
  const ranked = rows.some((x) => typeof x.rank === "number");
  const proposal = (r.proposal ?? null) as Rec | null;
  const proposedId = proposal && typeof proposal.reach_id === "number" ? (proposal.reach_id as number) : null;
  const reason = proposalReason(b5);
  const rule = takeRule(b5);
  const actionFor = (x: Rec) =>
    onRerun && x.reach_id === proposedId && proposal?.status === "not_sized" && proposal?.needs === "flow" ? (
      <ProposedFlow id={proposedId as number} params={params} onRerun={onRerun} />
    ) : undefined;
  return (
    <Block
      title="Micro-hydro: the river reaches and their flow"
      how={
        <>
          The river map supplies the reaches within {n(r.radius_km, 0)} km of the site. The elevation model estimates the largest drop.
          The river flow data estimates low flow from the driest month. Check these estimates and the water available for the turbine in the field.
        </>
      }
    >
      {/* the table and its notes in one box that scrolls, the part's last; the reading's summary
         and the proposal open the box, so the part keeps to one screen under the longer sentence
         of the second pass */}
      <ScrollBox label="The river reaches">
        <div className="note" data-testid="hydro-reaches-summary">
          {r.status === "read" ? (
            <>
              {n(r.counted ?? rows.length, 0)} river reaches within {n(r.radius_km, 0)} km of the site.
              {typeof r.admitted === "number" && ` ${n(r.admitted, 0)} ${r.admitted === 1 ? "passes" : "pass"} the initial checks.`}
              {reason ? <span data-testid="hydro-proposal-reason"> {reason}</span> : null} Low flow is estimated from the driest month. The study
              does not count it as power available at all times.
            </>
          ) : `${r.status === "no_reach" ? "No reach" : "Not evaluated"}: ${plain(reachesReason(r.reason ?? r.note))}.`}
        </div>
        {typeof r.proposal_note === "string" && (
          <div className="note" data-testid="hydro-proposal-note">
            {cap(plain(r.proposal_note))}.
          </div>
        )}
        {proposal && (
          <div className="note" data-testid="hydro-proposal">
            {takeWords(plain(proposal.sentence), rows.find((x) => x.reach_id === proposedId), rule.share)}{" "}
            {onRerun && proposal.status === "sized" && proposedId !== null && (
              <button className="btn" onClick={() => onRerun(confirmProposed(params, proposedId))}>
                Confirm reach 1 and the river data&apos;s flow
              </button>
            )}
          </div>
        )}
        {rows.length > 0 && (
          <div className="tw">
            <table className="t fit-narrow" data-testid="hydro-reaches">
              <thead>
                <tr>
                  {ranked && <th className="n">No.</th>}
                  <th>Reach</th>
                  <th className="n">From the outline</th>
                  <th className="n">Largest fall</th>
                  <th className="n">Lowest month</th>
                  {/* the share the run may take, named where the power is read */}
                  <th className="n">
                    <span className="nw">Dry-season power,</span>
                    <br />
                    <span className="nw">{rule.share !== null ? `taking ${pct(rule.share)}% of each day's flow` : "at the scheme"}</span>
                  </th>
                  <th>Initial checks</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(from, from + REACHES_SHOWN).map((x, i) => {
                  const action = actionFor(x);
                  const flow = (x.flow ?? {}) as Rec;
                  const why = flow.outcome !== "evaluated" && flow.reason ? cap(plain(flow.reason)) : null;
                  return (
                    <Fragment key={String(x.reach_id)}>
                      <Row
                        r={x}
                        number={from + i + 1}
                        confirmed={x.reach_id === chosen}
                        onUse={onRerun && !action ? () => use(Number(x.reach_id)) : undefined}
                        ranked={ranked}
                        proposed={x.reach_id === proposedId}
                        highlighted={x.reach_id === highlight}
                        onHover={onHover}
                        lead={Boolean(action || why)}
                      />
                      {/* why the river data gives this reach no flow, on its own line across the
                          table, so the flow column keeps to its figures */}
                      {why && (
                        <tr className={`follow method${x.reach_id === proposedId ? " proposed" : ""}`} data-reach-why={String(x.reach_id)}>
                          <td colSpan={ranked ? 7 : 6}>Its flow: {why}</td>
                        </tr>
                      )}
                      {/* the proposed reach's flow on its own line across the table, so the
                          figures above keep their width */}
                      {action && (
                        <tr className="follow proposed" data-reach-action={String(x.reach_id)}>
                          <td colSpan={ranked ? 7 : 6}>{action}</td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <Pager at={from} size={REACHES_SHOWN} total={rows.length} set={setFrom} label="The river reaches, four at a time" />
        {chosen !== null && (
          <div className="note" data-testid="hydro-confirmed">
            {pickedNumber === null ? "The selected reach does not appear in the list."
              : scheme ? schemeNote(pickedNumber, scheme)
              : `You confirmed reach ${pickedNumber}.${r.confirmed_note ? ` ${cap(plain(r.confirmed_note).replace(/the confirmed reach \d+/i, "this reach"))}.` : ""}`}{" "}
            {onRerun && (
              <>
                {(accepted || validProxy) && (
                  <>
                    <button className="link" onClick={() => onRerun(withAssumptions(params, { [ACCEPT]: !accepted }))}>
                      {accepted ? "Withdraw your acceptance of the river data's flow" : "Accept the river data's flow, as labelled"}
                    </button>{" "}
                    ·{" "}
                  </>
                )}
                <button className="link" onClick={() => onRerun(clearReach(params))}>
                  Clear the confirmed reach
                </button>
              </>
            )}
          </div>
        )}
        {/* the form starts afresh with each reach: none of the last reach's figures carry over */}
        {chosen !== null && onRerun && <OwnFigures key={chosen} params={params} onRerun={onRerun} />}
        {rows.length > 0 && (
          <div className="note">
            On the map each reach is drawn as a straight schematic line between its estimated intake and powerhouse, not the river&apos;s
            course. The dry-season power is the scheme&apos;s own output at the share named, before the tie line to the site.
            {rule.share !== null && (
              <>
                {" "}
                {pct(rule.share)}% is the share of each day&apos;s natural flow that may be taken{rule.cite ? ` (${rule.cite})` : ""}
                {rule.reserve !== null && <>, and the take never leaves less than the environmental reserve, {pct(rule.reserve)}% of the day&apos;s flow, in the river</>}
                ; both are the run&apos;s settings.
              </>
            )}
          </div>
        )}
        {/* the reaches' and the flows' credits, wherever a licensed reach shows */}
        <div className="note" data-testid="hydro-credits" data-reader-keep>
          Reaches: {HYDROSHEDS_ATTRIBUTION} Flows and gradients: {RIVERATLAS_ATTRIBUTION}. {RIVERATLAS_CITATION}.
        </div>
        {floor && (
          <div className="note">
            The valley floor is read in a box {n(floor.cells_x, 0)} cells either way of each pixel ({n(floor.half_x_m)} by {n(floor.half_y_m)} m, up
            to {n(floor.furthest_m)} m on the diagonal) at a {n(floor.floor_m, 0)} m floor: a D screening diagnostic, never a survey.
          </div>
        )}
      </ScrollBox>
    </Block>
  );
}

/** The confirmed reach's candidate in words: its inputs confirmed and its design rating, ready for
 * Supply's comparison, never "sized" (Supply decides whether the run holds it), with the cost
 * model's refusal and the abstraction note where there is one. */
export function schemeNote(chosen: number, scheme: Rec): string {
  // a scheme the cost model refuses leads with the refusal, never "submitted for comparison" first
  const refused = scheme.in_cost_range === false && Boolean(scheme.reason);
  const parts = refused
    ? [
        `You confirmed reach ${chosen} and its inputs, but its scheme, with a design rating of ${n(scheme.rating_kw)} kW, is refused: ${plain(scheme.reason)}.`,
        `Its flow: ${plain(scheme.natural_label)}`,
      ]
    : [
        `You confirmed reach ${chosen} and its inputs: its scheme, with a design rating of ${n(scheme.rating_kw)} kW, is submitted for comparison with the run's other supply options. Whether the run holds it depends on its layout, bill and cost.`,
        `Its flow: ${plain(scheme.natural_label)}`,
      ];
  if (scheme.abstraction_note) parts.push(`${cap(plain(scheme.abstraction_note))}.`);
  // a confirmed reach across the border keeps its sizing and says so, with the consent it needs
  if (typeof scheme.border_note === "string") parts.push(`${cap(plain(scheme.border_note))}.`);
  return parts.join(" ");
}

/** Each reach's stretch, from its intake to its powerhouse, as GeoJSON for the page's map: a
 * straight schematic link between the estimated endpoints, not the river's course. */
export function reachLines(b5: unknown): GeoJSON.FeatureCollection {
  const r = reachesOf(b5);
  const features: GeoJSON.Feature[] = [];
  for (const [i, x] of recs(r?.reaches).entries()) {
    const a = x.intake as Rec | null;
    const b = x.powerhouse as Rec | null;
    if (!a || !b || typeof a.lon !== "number" || typeof b.lon !== "number") continue;
    features.push({
      type: "Feature",
      properties: {
        reach_id: x.reach_id,
        outcome: x.outcome,
        confirmed: x.reach_id === r?.confirmed_reach,
        number: typeof x.rank === "number" ? x.rank : i + 1,
        rank: typeof x.rank === "number" ? x.rank : null,
        proposed: x.reach_id === ((r?.proposal ?? null) as Rec | null)?.reach_id,
        schematic: "a straight link between the estimated intake and powerhouse, not the river's course",
      },
      geometry: {
        type: "LineString",
        coordinates: [
          [a.lon as number, a.lat as number],
          [b.lon as number, b.lat as number],
        ],
      },
    });
  }
  return { type: "FeatureCollection", features };
}

/** Each numbered reach's label for the map: its number at its line's midpoint. */
export function reachNumbers(b5: unknown): { reach_id: number; rank: number; position: [number, number]; proposed: boolean; confirmed: boolean }[] {
  return reachLines(b5)
    .features.filter((f) => typeof (f.properties as Rec).rank === "number")
    .map((f) => {
      const [a, b] = (f.geometry as GeoJSON.LineString).coordinates;
      const p = f.properties as Rec;
      return {
        reach_id: Number(p.reach_id),
        rank: Number(p.rank),
        position: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] as [number, number],
        proposed: Boolean(p.proposed),
        confirmed: Boolean(p.confirmed),
      };
    });
}
