// Supply, Critical loads: what the sizing leaves the critical part of the public load.
// Block 6 writes `critical` while the critical screen is on (Settings, Assumptions, under Demand;
// off by default): the critical energy and its peak, the shortage hours it falls in, and bounds on
// its unserved part, since the sizing's dispatch has one shortage per hour, not one per class. With
// critical priority on too, a replay of the design year on the plant the sizing chose serves the
// critical load first and reports what it still leaves unmet. The detailed sizing carries no such
// record, so the full sizing's is read; it says so.

import { Tile } from "../components/ui";
import { fmt } from "../components/Num";
import { at, num, str, val, type Rec } from "./common";
import { SCREEN_OFF } from "./criticalLoads";

export function criticalOf(b: unknown, own: unknown): { rec: Rec; fromOwn: boolean } | null {
  const shown = at(b, "critical") as Rec | undefined;
  if (shown && typeof shown === "object") return { rec: shown, fromOwn: false };
  const mine = at(own, "critical") as Rec | undefined;
  return mine && typeof mine === "object" ? { rec: mine, fromOwn: true } : null;
}

export function SupplyCritical({ b, own, onDemand }: { b: unknown; own: unknown; onDemand?: () => void }) {
  const got = criticalOf(b, own);
  const link = onDemand ? (
    <>
      {" "}
      The facilities and their shares are on{" "}
      <button className="link" onClick={onDemand}>
        Demand, Public and critical loads
      </button>
      .
    </>
  ) : null;
  if (!got || str(got.rec, "status") === "not_evaluated") {
    return (
      <p className="note" data-testid="supply-critical-off">
        {got ? `The critical load is not assessed here: ${str(got.rec, "note") ?? "the sizing gives no shortage by hour"}.` : SCREEN_OFF}
        {link}
      </p>
    );
  }
  const rec = got.rec;
  if (str(rec, "status") === "no_critical_load") {
    return (
      <p className="note" data-testid="supply-critical-none">
        The run holds no critical load: no health facility, or every facility&apos;s critical share is 0.{link}
      </p>
    );
  }
  const pr = at(rec, "priority") as Rec | undefined;
  const lo = num(rec, "critical_unserved_kwh_low");
  const hi = num(rec, "critical_unserved_kwh_high");
  return (
    <div data-testid="supply-critical">
      <div className="tiles">
        <Tile label="Critical energy a year" v={val(rec, "critical_kwh")} digits={0} />
        <Tile label="Critical peak" v={val(rec, "critical_peak_kw")} digits={1} />
        <Tile label="Hours with a shortage and critical load" v={val(rec, "exposed_hours")} digits={0} />
        <Tile
          label="Critical energy unserved, bounds"
          value={lo !== null && hi !== null ? `${fmt(lo, 0)} to ${fmt(hi, 0)}` : null}
          unit="kWh/year"
          tag="default"
          sub="between what the rest of the load can absorb and the whole critical load in those hours"
        />
      </div>
      {pr && str(pr, "status") !== "not_evaluated" && str(pr, "status") !== "infeasible" ? (
        <>
          <p className="note" data-testid="supply-critical-priority">
            With the critical load served first, a replay of the design year on the plant the sizing chose leaves{" "}
            <b>{fmt(num(pr, "critical_unserved_kwh") ?? NaN, 0)} kWh</b> of it unmet, in {fmt(num(pr, "critical_shortage_hours") ?? NaN, 0)} hours,
            the longest run {fmt(num(pr, "critical_longest_episode_h") ?? NaN, 0)} hours.
            {str(pr, "status") === "priority_not_met" ? " In some hours the plant cannot keep the critical load whole." : ""}
          </p>
          <div className="tiles">
            <Tile label="Critical unserved, served first" v={val(pr, "critical_unserved_kwh")} digits={0} />
            <Tile label="Its hours" v={val(pr, "critical_shortage_hours")} digits={0} />
            <Tile label="The longest run" v={val(pr, "critical_longest_episode_h")} digits={0} />
            <Tile label="Other load unserved" v={val(pr, "noncritical_unserved_kwh")} digits={0} />
          </div>
        </>
      ) : (
        <p className="note" data-testid="supply-critical-no-priority">
          {pr && str(pr, "reason")
            ? `Serving it first is not replayed: ${str(pr, "reason")}.`
            : "Serving it first is not replayed: turn on critical priority in Settings, Assumptions, under Demand, then press Run at the top."}
        </p>
      )}
      {(got.fromOwn || link) && (
        <p className="note">
          {got.fromOwn ? "These figures are the full sizing's: the detailed sizing reports no critical load." : ""}
          {link}
        </p>
      )}
    </div>
  );
}
