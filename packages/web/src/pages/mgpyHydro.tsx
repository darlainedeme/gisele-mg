// MicroGridsPy carrying hydro: on the MicroGridsPy tab, a run with the Study options switch "Hydro reading"
// (block5.hydro_option) on whose block 6 holds a confirmed scheme. The scheme is MicroGridsPy's renewable source
// after the PV (and the wind), one unit of its rating at every step, at no price in the solve, its hourly potential
// block 5's available power. Its cost, block 6's held column (the bill and the tie line), is a constant added to
// the costed total, so the rest of the plant is sized around it.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { at, type Rec } from "./common";
import { HYDRO_COST_CAVEAT } from "./hydroSizing";

/** MicroGridsPy's held hydro scheme, or null on a run that holds none (or an older run). */
export function mgpyHydroOf(b: unknown): Rec | null {
  const r = at(b, "hydro");
  return r && typeof r === "object" ? (r as Rec) : null;
}

/** The scheme's rating, for the tab's tile; null with no scheme held. */
export function mgpyHydroKw(b: unknown): number | null {
  const r = mgpyHydroOf(b);
  return r && typeof r.rating_kw === "number" ? r.rating_kw : null;
}

const mwh = (v: unknown): string => (typeof v === "number" ? `${fmt(v / 1000, 1)} MWh` : "–");

export function MgpyHydro({ b }: { b: unknown }) {
  const r = mgpyHydroOf(b);
  if (!r) return null;
  const note = String(r.note ?? "");
  const share = typeof r.available_kwh === "number" && r.available_kwh > 0 && typeof r.used_kwh === "number" ? r.used_kwh / r.available_kwh : null;
  return (
    <Block
      title="The hydro scheme, held at its rating (provisional)"
      how={
        <>
          The scheme the quick sizing holds on the reach the user confirmed, carried at its rating: MicroGridsPy sizes the PV, the battery
          and the generator around it and never sizes the scheme itself. Every rate, O&amp;M share and life of its bill is a placeholder
          until it is validated.
        </>
      }
    >
      <div className="note" data-testid="hydro-cost-caveat">
        {HYDRO_COST_CAVEAT}
      </div>
      <div className="note" data-testid="mgpy-hydro">
        Reach {String(r.reach_id)}: {fmt(Number(r.rating_kw ?? NaN), 1)} kW at every step, USD {fmt(Number(r.column_npc_usd ?? NaN), 0)} of net
        present cost added to the costed total. In the final year it can give {mwh(r.available_kwh)}, of which {mwh(r.used_kwh)} serves
        {share !== null ? ` (${fmt(share * 100, 1)}%)` : ""} and {mwh(r.spilled_kwh)} spills.
      </div>
      <div className="note">{note ? `${note[0].toUpperCase()}${note.slice(1)}.` : ""}</div>
    </Block>
  );
}
