// MicroGridsPy carrying wind: on the MicroGridsPy tab, and on Supply once MicroGridsPy's re-cost is swapped in, a run
// sized with the Study options switch "Wind reading" (block5.wind_option) on. Block 6's default-case wind is
// MicroGridsPy's second renewable source, one mix of the classes the preview sized, so its continuous kW is a
// fractional-mix diagnostic, the result costed. Beside it, a rounded procurement allowance of whole turbines of the
// mix's largest class, at most the cap allows, which is never added to the run's net present cost or block 8's costs.
// Since step 3 MicroGridsPy takes block 6's choice: the whole machines the preview's search bought, held at that kW at
// every step, so no allowance is needed.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { at, type Rec } from "./common";

/** MicroGridsPy's wind record on its own output, or null on a run with no wind sized (or an older run). */
export function mgpyWindOf(b: unknown): Rec | null {
  const w = at(b, "wind");
  return w && typeof w === "object" ? (w as Rec) : null;
}

const n = (v: unknown, digits = 1): string => (typeof v === "number" ? fmt(v, digits) : "–");

/** The rounded procurement allowance's line: feasible, infeasible within the cap, or none. */
export function allowanceLine(w: Rec): string | null {
  const a = (w.allowance ?? {}) as Rec;
  if (a.status === "feasible") {
    const t = typeof a.turbines === "number" ? a.turbines : 0;
    const share = typeof a.share_of_npc === "number" ? ` (${fmt(a.share_of_npc * 100, 1)}% of the run's)` : "";
    return (
      `Rounded procurement allowance, not counted: ${t} turbine${t === 1 ? "" : "s"} of the ${String(w.largest_class)} class, ` +
      `${n(a.kw)} kW, ${n(a.extra_kw)} kW more than sized, about USD ${n(a.extra_npc_usd, 0)} of net present cost${share}. ` +
      "It is never added to the run's net present cost or its costs."
    );
  }
  if (a.status === "infeasible") return `No rounded procurement allowance within the ${n(w.max_kw, 0)} kW cap: ${String(a.reason ?? "")}.`;
  return null;
}

/** MicroGridsPy's wind as what it is: the fractional mix's kW, the result, with its allowance beside it. */
export function MgpyWindRecord({ w }: { w: Rec }) {
  if (typeof w.held_kw === "number") return <MgpyHeldWind w={w} />;
  const classes = ((w.classes as Rec[] | undefined) ?? []).filter(Boolean);
  const carried = w.carried !== false;
  const kw = typeof w.mgpy_kw === "number" ? w.mgpy_kw : 0;
  const note = String(w.note ?? "");
  const allowance = carried ? allowanceLine(w) : null;
  return (
    <Block
      title="MicroGridsPy's wind: a fractional-mix diagnostic (provisional)"
      how={
        <>
          MicroGridsPy carries the preview&apos;s wind as one source: the classes the preview sized at the plot, mixed by their kW, at
          the quick sizing&apos;s price, O&amp;M and life, capped at {n(w.max_kw, 0)} kW. It can size that mix up or down but cannot change the
          classes&apos; shares, so its kW, with the mix&apos;s profile and its own dispatch, is a diagnostic, not a plant one could buy. The
          costs read that kW as it is. Beside it, a rounded procurement allowance: whole turbines of the mix&apos;s largest class, rounded up
          and no more than the cap allows, never counted. Prices, O&amp;M and life are placeholders until they are validated.
        </>
      }
    >
      <div className="note" data-testid="mgpy-wind-summary">
        {!carried
          ? `MicroGridsPy carries no wind on this run: ${note}.`
          : kw > 0
            ? `MicroGridsPy sizes ${n(kw)} kW of the mix, continuous: the result, costed as it is.`
            : "MicroGridsPy sizes no wind at these prices: the preview's mix does not pay its way beside the PV and the battery."}
      </div>
      {allowance && (
        <div className="note" data-testid="mgpy-wind-allowance">
          {allowance}
        </div>
      )}
      {classes.length > 0 && (
        <div className="tw">
          <table className="t" data-testid="mgpy-wind-mix">
            <thead>
              <tr>
                <th>Class in the mix</th>
                <th className="n">Rated</th>
                <th className="n">The preview&apos;s kW</th>
              </tr>
            </thead>
            <tbody>
              {classes.map((c) => (
                <tr key={String(c.turbine_class)}>
                  <td>{String(c.turbine_class)}</td>
                  <td className="n">{n(c.rated_kw, 0)} kW</td>
                  <td className="n">{n(c.preview_kw)} kW</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {carried && note && <div className="note">{`${note.charAt(0).toUpperCase()}${note.slice(1)}.`}</div>}
    </Block>
  );
}

/** MicroGridsPy holding block 6's machines: one choice for both engines. */
export function MgpyHeldWind({ w }: { w: Rec }) {
  const units = typeof w.units === "number" ? w.units : 0;
  return (
    <Block
      title="MicroGridsPy's wind: the preview's machines, held (provisional)"
      how={
        <>
          The preview&apos;s search bought whole machines of one class at its own price. MicroGridsPy holds them at that kW at every step,
          priced as the quick sizing prices them, so both engines size the same choice and no procurement allowance is needed. Prices, O&amp;M and life
          are placeholders until they are validated.
        </>
      }
    >
      <div className="note" data-testid="mgpy-wind-summary">
        {`MicroGridsPy holds ${n(units, 0)} x ${String(w.largest_class)} machine${units === 1 ? "" : "s"}, ${n(w.held_kw, 0)} kW, the preview's choice.`}
      </div>
    </Block>
  );
}

/** On the MicroGridsPy tab: its output's wind record, or nothing with no wind sized. */
export function MgpyWind({ b }: { b: unknown }) {
  const w = mgpyWindOf(b);
  return w ? <MgpyWindRecord w={w} /> : null;
}
