// Hourly modelled shortages from the same sizing the Supply page shows.

import { EngineTag, Num, type EngineName } from "../components/Num";
import { LineChart } from "../charts/kit";
import { Block } from "../components/ui";
import { at, num, str, val, type Rec } from "./common";

export function ServiceContinuity({ b, engine }: { b: Rec; engine: EngineName | null }) {
  const report = at(b, "service_continuity") as Rec | undefined;
  const computed = str(report, "status") === "computed";
  const hours = (at(report, "unserved_by_hour_kwh") ?? []) as Rec[];
  return (
    <Block title="Service continuity" how="Modelled hourly energy shortages. Customer-level continuity, SAIFI and SAIDI are not evaluated.">
      <div className="note">
        {computed ? str(report, "period") : "Not evaluated: a full chronological hourly dispatch is not available for this output."}{" "}
        <EngineTag engine={engine} />
      </div>
      <div className="note">Customer-level continuity, SAIFI and SAIDI are not evaluated.</div>
      {computed && (
        <>
          <div className="tw">
            <table className="t" data-testid="service-continuity">
              <tbody>
                <tr><th>Unserved energy</th><td className="n"><Num v={val(report, "unserved_kwh")} digits={3} /></td></tr>
                <tr><th>Unserved energy, % of demand</th><td className="n"><Num v={val(report, "unserved_percent")} digits={3} /></td></tr>
                <tr><th>Hours with any unserved load</th><td className="n"><Num v={val(report, "hours_with_unserved_load")} digits={0} /></td></tr>
                <tr><th>Longest continuous modelled outage</th><td className="n"><Num v={val(report, "longest_outage_hours")} digits={0} /></td></tr>
              </tbody>
            </table>
          </div>
          <div className="note">Any positive shortage counts, including partial load. Consecutive hours are counted across midnight; the year's ends are not joined.</div>
          {hours.length === 24 && (
            <>
              <div className="note">Unserved energy by hour of day: total kWh over this period. Hours 00 to 23 use the dispatch clock, with no clock conversion.</div>
              <LineChart
                title="Unserved energy by hour of day"
                x={hours.map((_, h) => `${String(h).padStart(2, "0")}:00`)}
                series={[{ label: "unserved energy", values: hours.map((h) => num(h) ?? 0), color: "--oi-vermillion" }]}
                unit="kWh"
              />
            </>
          )}
        </>
      )}
    </Block>
  );
}
