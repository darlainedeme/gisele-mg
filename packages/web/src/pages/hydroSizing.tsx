// Hydro on Supply: block 6's hydro record with the Study options switch "Hydro reading" (block5.hydro_option) on. A
// single site sizes only the reach the user confirmed; a batch only the reaches that pass every test, UNCONFIRMED.
// Each scheme is held at its rating against no hydro on complete cost, with its estimated bill and its tie line. The
// run holds the cheapest confirmed scheme that beats no hydro on a complete bill with a supplied layout; every other
// comparison stays beside the run and says why: a priced subtotal is a diagnostic, an unconfirmed one never the
// run's. Since E7 the tie runs from the scheme's powerhouse to the mini-grid power house, its losses and limit
// evaluated, and the run sizes on what arrives there; a tie that can't be evaluated or carried, or a batch reach
// under the dry-season gate after the tie, is not sized, and its row says so.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { at, type Rec } from "./common";
import { BESIDE, type SchemeDrawing } from "./schemeDrawing";

/** B1: hydro's cost is a provisional whole-scheme curve, and every panel that prints it says so
 * first, with the curve's misfit to the class rates and the method's tested range. */
export const HYDRO_COST_CAVEAT =
  "Hydro's cost here is provisional: method under test against independent bills. It is a curve through four class rates (cost = 6,026 x kWe^1.0026, USD 2025), which lies 0.60 to 2.16 times those rates; the method came out 0.38 to 2.32 times the built schemes it was tested against.";

/** Block 6's hydro record, or null when the switch was off (or the run is older). */
export function hydroOf(b6: unknown): Rec | null {
  const r = at(b6, "hydro");
  return r && typeof r === "object" ? (r as Rec) : null;
}

/** The block 6 Supply's hydro panel and map read: the one shown, with block 6's own hydro
 *  record where the one shown has none. MicroGridsPy's re-cost, which the pages show once it
 *  lands, carries the record only when the run holds a scheme, so a scheme beside the run is
 *  read from block 6's output before the swap. */
export function withOwnHydro(shown: unknown, own: unknown): unknown {
  const r = hydroOf(own);
  if (hydroOf(shown) || !r || !shown || typeof shown !== "object") return shown;
  return { ...(shown as Rec), hydro: r };
}

const n = (v: unknown, digits = 1): string => (typeof v === "number" ? fmt(v, digits) : "–");
/** Block 6's label as a sentence of its own: its first letter capitalised. */
const cap = (v: unknown): string => {
  const t = String(v ?? "");
  return t ? t[0].toUpperCase() + t.slice(1) : t;
};
const usd = (v: unknown): string => (typeof v === "number" ? `USD ${fmt(v, 0)}` : "–");
const list = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);
const recs = (v: unknown): Rec[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Rec[]) : []);

/** The panel's opening sentence: what the run holds, or why it holds nothing. */
export function hydroSummary(r: Rec): string {
  if (r.status === "no_scheme") return `No hydro scheme to size: ${String(r.note ?? "")}.`;
  if (r.status === "not_computed") return String(r.note ?? "The hydro schemes are written by the final sizing.");
  if (r.status === "held") return "The run's hydro scheme is held at its rating; this pass sizes the rest of the plant around it.";
  if (r.status !== "computed") return `Hydro is not evaluated: ${String(r.reason ?? "")}.`;
  const rows = recs(r.candidates);
  const none = (r.no_hydro ?? {}) as Rec;
  const run = rows.find((c) => c.reach_id === r.run_sizing);
  if (run) {
    return (
      `The run holds the scheme on reach ${String(run.reach_id)}: ${n(run.rating_kw)} kW, chosen against no hydro on complete cost ` +
      `(${usd(run.npc_usd)} against ${usd(none.npc_usd)}), the rest of the plant sized around it.`
    );
  }
  const beside = rows.find((c) => c.reach_id === r.run_sizing_beside);
  if (beside && r.run_sizing_note) {
    const how = beside.complete === false ? " only on a priced subtotal, a diagnostic," : "";
    return (
      `The scheme on reach ${String(beside.reach_id)} comes in below no hydro${how} (${usd(beside.npc_usd)} against ${usd(none.npc_usd)}), ` +
      `but the run doesn't hold it: ${String(r.run_sizing_note)}.`
    );
  }
  const chosen = rows.find((c) => c.reach_id === r.chosen);
  if (chosen) {
    return `The ${String(chosen.label)} beats no hydro (${usd(chosen.npc_usd)} against ${usd(none.npc_usd)}). It's beside the run, never its sizing: an unconfirmed scheme doesn't size a run.`;
  }
  const sub = rows.filter((c) => c.complete === false && c.beats_no_hydro === true);
  if (sub.length > 0) {
    return (
      `No scheme beats no hydro on a complete bill (${usd(none.npc_usd)}), so the run sizes no hydro. ` +
      `${sub.map((c) => `Reach ${String(c.reach_id)}`).join(", ")} comes in below it only on a priced subtotal, a diagnostic beside the run.`
    );
  }
  return `No scheme beats no hydro on complete cost (${usd(none.npc_usd)}), so the run sizes no hydro.`;
}

/** Whether the panel prints a hydro cost: a candidate's complete cost, or the shown scheme's
 * bill or tie. The caveat stands wherever one is printed and nowhere else (no scheme, not
 * computed yet, or only refusals). */
export function printsHydroCost(r: Rec): boolean {
  const shown = shownScheme(r);
  return recs(r.candidates).some((c) => c.status === "computed" && typeof c.npc_usd === "number") || !!shown?.bill || !!shown?.tie_line;
}

/** Why a scheme the panel details is beside the run, said beside its dashed drawing. A scheme
 * the user confirmed that costs more than no hydro gives the cost caveat as its reason: its
 * bill is the method's, which came out well above the built schemes. Every other scheme gives
 * its own: the note that keeps it beside the run, or that an unconfirmed scheme never sizes it. */
export function besideReason(r: Rec): string | null {
  const shown = shownScheme(r);
  if (!shown || shown === r.run) return null;
  const none = (r.no_hydro ?? {}) as Rec;
  if (shown.reach_id === r.run_sizing_beside && r.run_sizing_note) return `${cap(r.run_sizing_note)}.`;
  if (shown.confirmed === false) return "An unconfirmed scheme never sizes a run.";
  if (shown.beats_no_hydro === false) {
    return `It costs more than no hydro on its complete bill (${usd(shown.npc_usd)} against ${usd(none.npc_usd)}). ${HYDRO_COST_CAVEAT}`;
  }
  return null;
}

/** The scheme the panel details and the map draws: the run's, the one that beats no hydro, the
 * one held beside the run, else the scheme the user confirmed, so its tie and the power that
 * arrives are read even when it loses to no hydro. */
export function shownScheme(r: Rec): Rec | null {
  const rows = recs(r.candidates);
  return (
    ((r.run ?? null) as Rec | null) ??
    (rows.find((c) => c.reach_id === r.chosen) as Rec | undefined) ??
    (rows.find((c) => c.reach_id === r.run_sizing_beside) as Rec | undefined) ??
    (rows.find((c) => c.confirmed === true && c.status === "computed") as Rec | undefined) ??
    null
  );
}

function Candidates({ rows, none }: { rows: Rec[]; none: Rec }) {
  return (
    <div className="tw">
      <table className="t" data-testid="hydro-candidates">
        <thead>
          <tr>
            <th>Scheme</th>
            <th className="n">Rating</th>
            <th className="n">Complete cost</th>
            <th className="n">Against no hydro</th>
            <th className="n">Half the bill</th>
            <th className="n">Looser share</th>
            <th className="n">Access as new track</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c) =>
            c.status === "computed" ? (
              <tr key={String(c.reach_id)}>
                <td>
                  {String(c.label)} ({String(c.reach_id)}){c.complete === false ? ", a priced subtotal" : ""}
                </td>
                <td className="n">{n(c.rating_kw)} kW</td>
                <td className="n">{usd(c.npc_usd)}</td>
                <td className="n">
                  {typeof c.npc_usd === "number" && typeof none.npc_usd === "number" ? usd((c.npc_usd as number) - (none.npc_usd as number)) : "–"}
                </td>
                <td className="n">{usd(((c.half_bill ?? {}) as Rec).npc_usd)}</td>
                <td className="n">{usd((((c.looser ?? {}) as Rec).replay as Rec | undefined)?.npc_usd)}</td>
                <td className="n">{((c.access_sensitivity ?? {}) as Rec).status === "computed" ? usd(((c.access_sensitivity ?? {}) as Rec).npc_usd) : "priced"}</td>
              </tr>
            ) : (
              <tr key={String(c.reach_id)}>
                <td>
                  {String(c.label)} ({String(c.reach_id)})
                </td>
                <td className="n" colSpan={6}>
                  {TIE_STATES.has(String(c.status)) ? cap(c.reason) : `not evaluated: ${String(c.reason ?? "")}`}
                  {c.dry && typeof c.dry === "object" ? <> {drySentence(c.dry as Rec)}</> : null}
                </td>
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}

/** What binds the tie's send limit, in words. */
const BINDING: Record<string, string> = {
  ampacity: "the conductor's current rating",
  voltage_drop: "the 5% voltage-drop margin",
  transformer: "the end units' rating at 80% loading",
};

/** E7's states: the row's reason opens with the state's own words. */
const TIE_STATES = new Set(["tie_not_evaluated", "tie_limit_failed", "gate_failed", "gate_not_evaluated"]);

/** The tie to the mini-grid power house: its kind, length and price, what it carries and loses,
 * and both lengths when the run moved the power house. */
export function tieSentence(tie: Rec, held = false): string {
  const d = (tie.delivery ?? null) as Rec | null;
  let t = `The tie line to the mini-grid power house: ${String(tie.kind ?? "")}, ${n(tie.length_m, 0)} m, ${usd(tie.capex_usd)} for the tie line and its end units at catalogue rates, before additions (${String(tie.basis ?? "")}). ${cap(tie.endpoint)}.`;
  if (d) {
    // a year of the scheme's available power before dispatch: what the tie could carry, not what
    // the run sends
    t +=
      ` It carries up to ${n(d.send_limit_kw)} kW (${BINDING[String(d.binding)] ?? String(d.binding ?? "")} binds). Over a year of the scheme's available power,` +
      ` before dispatch: a potential export of ${n(d.sent_kwh_year, 0)} kWh, losses of ${n(d.lost_kwh_year, 0)} kWh at that export, and` +
      ` ${n(d.received_kwh_year, 0)} kWh of power available to the mini-grid, ${held ? "the power the run is sized on" : "the power the hydro option was evaluated on"}: ${String(d.loss_basis ?? "")}.`;
  }
  if (typeof tie.length_earlier_root_m === "number") {
    t += ` The power house moved: the tie was ${n(tie.length_earlier_root_m, 0)} m to the proposed power house, and is rated and sized again to the new one.`;
  }
  return t;
}

/** What the run's dispatch used of the held scheme's power, on its own line: the design
 * year's hydro used and spilled, from the run's energy. None where the run holds no scheme. */
export function dispatchedSentence(b: unknown): string | null {
  const v = (k: string): unknown => at(b, "energy_kwh", k, "value");
  if (typeof v("hydro_used") !== "number") return null;
  return (
    `Hydro dispatched in the run: ${n(v("hydro_used"), 0)} kWh in the design year, of the ${n(v("hydro_available"), 0)} kWh available ` +
    `at the power house; ${n(v("hydro_spilled"), 0)} kWh spilled.`
  );
}

/** The dry-season power at the power house after the tie, at both shares, against the gate. */
export function drySentence(dry: Rec): string {
  const one = (x: Rec | undefined): string =>
    x && x.status === "computed" ? `${n(x.delivered_kw, 2)} kW (${n(x.terminals_kw, 2)} kW at the turbine)` : "not evaluated";
  const c = (dry.centre ?? undefined) as Rec | undefined;
  const l = (dry.looser ?? undefined) as Rec | undefined;
  let t =
    `Dry-season power reaching the power house after the tie: ${one(c)} at the ${n(c?.share, 2)} share, against the ` +
    `${n(dry.gate_kw, 0)} kW a batch reach needs; ${one(l)} at the ${n(l?.share, 2)} share, a sensitivity` +
    `${l?.admits === false && l?.passes === true ? " that admits nothing on its own" : ""}.`;
  if (c && c.status !== "computed") t += ` ${cap(c.note)}.`;
  if (typeof dry.outcome === "string") t += ` ${cap(dry.outcome)}.`;
  return t;
}

function Bill({ bill }: { bill: Rec }) {
  const lines = recs(bill.lines).filter((x) => typeof x.installed_usd === "number" && (x.installed_usd as number) > 0);
  return (
    <div className="tw">
      <table className="t" data-testid="hydro-bill">
        <thead>
          <tr>
            <th>Item</th>
            <th className="n">Quantity</th>
            <th className="n">Installed</th>
            <th className="n">O&amp;M a year</th>
            <th className="n">Life</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((x) => (
            <tr key={String(x.item)}>
              <td>{String(x.label)}</td>
              <td className="n">
                {n(x.quantity, 2)} {String(x.unit ?? "")}
              </td>
              <td className="n">{usd(x.installed_usd)}</td>
              <td className="n">{usd(x.om_usd_year)}</td>
              <td className="n">{n(x.life_years, 0)} years</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** E8: the shown scheme's parts as drawn on Supply's map, each length the bill's, each part
 * estimated or entered, every line straight. */
function Drawn({ d, reason, onShow }: { d: SchemeDrawing; reason?: string | null; onShow?: () => void }) {
  return (
    <>
      <div className="note" data-testid="hydro-drawing-head">
        {!d.held && (
          <>
            <b data-testid="hydro-drawing-beside">This scheme is {BESIDE}</b>: it is drawn dashed, and the run&apos;s sizing and costs
            don&apos;t include it.{" "}
            {reason && (
              <>
                <span data-testid="hydro-drawing-reason">Why: {reason}</span>{" "}
              </>
            )}
          </>
        )}
        The scheme on the map: every line is straight and schematic, not a routed design, and each length below is the one the bill prices
        (the access road&apos;s, where the access is covered, is its straight distance to the nearest mapped road).
        {d.missing.length > 0 && <> {cap(d.missing.join("; "))}.</>}
        {d.border_note && (
          <>
            {" "}
            <span data-testid="hydro-drawing-border">{cap(d.border_note)}.</span>
          </>
        )}
        {onShow && (
          <>
            {" "}
            <button className="link" data-testid="hydro-drawing-show" onClick={onShow}>
              Show the scheme on the map
            </button>
          </>
        )}
      </div>
      <div className="tw">
        <table className="t" data-testid="hydro-drawing">
          <thead>
            <tr>
              <th>Part</th>
              <th className="n">Length</th>
              <th>Estimated or entered</th>
            </tr>
          </thead>
          <tbody>
            {d.parts.map((x) => (
              <tr key={x.key} data-part={x.key}>
                <td>{x.name}</td>
                <td className="n">{x.length_m === null ? "–" : `${fmt(x.length_m, 0)} m`}</td>
                <td>{x.source}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function HydroSizing({
  b,
  drawing = null,
  onShowDrawing,
}: {
  b: unknown;
  drawing?: SchemeDrawing | null;
  onShowDrawing?: () => void;
}) {
  const r = hydroOf(b);
  if (!r) return null;
  const rows = recs(r.candidates);
  const none = (r.no_hydro ?? {}) as Rec;
  const run = (r.run ?? null) as Rec | null;
  const shown = shownScheme(r);
  const bill = (shown?.bill ?? null) as Rec | null;
  const tie = (shown?.tie_line ?? null) as Rec | null;
  const dry = (shown?.dry ?? null) as Rec | null;
  const totals = (r.totals ?? null) as Rec | null;
  const lic = (r.licensing ?? null) as Rec | null;
  return (
    <Block
      title={run ? "Hydro in the run's sizing (provisional)" : "Hydro beside the run (provisional)"}
      how={
        <>
          The reach the user confirmed (a batch: the reaches that pass every test, unconfirmed), held at its rating against no hydro on
          complete cost with its estimated bill and the tie line to the mini-grid power house. The tie is rated on the scheme&apos;s rating,
          and the plant is sized on the power that arrives after its losses. Only a confirmed scheme with a complete bill and a supplied
          layout sizes the run. Every rate, O&amp;M share and life is a placeholder until it is validated.
        </>
      }
    >
      {printsHydroCost(r) && (
        <div className="note" data-testid="hydro-cost-caveat">
          {HYDRO_COST_CAVEAT}
        </div>
      )}
      <div className="note" data-testid="hydro-summary">
        {hydroSummary(r)}
      </div>
      {rows.length > 0 && <Candidates rows={rows} none={none} />}
      {bill && (
        <>
          <div className="note" data-testid="hydro-bill-head">
            {run ? "The run's scheme" : "The scheme beside the run"}, its estimated bill: {usd(bill.installed_usd)} installed, {usd(bill.om_usd_year)} a
            year of O&amp;M, its net present cost {usd(bill.npc_usd)} with the soft-cost markup. {cap(bill.layout_label)}. {cap(bill.access_label)}.
            {list(bill.unpriced).length > 0 && <> Not priced: {list(bill.unpriced).join("; ")}.</>}
            {list(bill.proxies).length > 0 && <> {cap(list(bill.proxies).join("; "))}.</>}
          </div>
          <Bill bill={bill} />
        </>
      )}
      {tie && (
        <div className="note" data-testid="hydro-tie">
          {tieSentence(tie, !!run)}
        </div>
      )}
      {run && dispatchedSentence(b) && (
        <div className="note" data-testid="hydro-dispatched">
          {dispatchedSentence(b)}
        </div>
      )}
      {dry && (
        <div className="note" data-testid="hydro-dry">
          {drySentence(dry)}
        </div>
      )}
      {drawing && Number(drawing.reach_id) === Number(shown?.reach_id) && <Drawn d={drawing} reason={besideReason(r)} onShow={onShowDrawing} />}
      {typeof r.cost_basis === "string" && (
        <div className="note" data-testid="hydro-cost-basis">
          {cap(r.cost_basis)}.
        </div>
      )}
      {totals && (
        <div className="note" data-testid="hydro-totals">
          Complete cost without unconfirmed hydro {usd(totals.without_unconfirmed_npc_usd)}, with it {usd(totals.with_unconfirmed_npc_usd)}:{" "}
          {String(totals.note ?? "")}.
        </div>
      )}
      {lic && (
        <div className="note" data-testid="hydro-licensing">
          Licensing ({String(lic.jurisdiction ?? "no country")}, {n(lic.capacity_kw)} kW of plant): {String(lic.flag ?? "")}. {cap(lic.note)}.
        </div>
      )}
      <div className="note">
        No firm credit: hydro counts for none of the power floor. A run with hydro on is sized on this preview&apos;s LP, which chooses the
        scheme and holds it; MicroGridsPy&apos;s re-cost carries the held scheme at its rating, on the MicroGridsPy tab.
      </div>
    </Block>
  );
}
