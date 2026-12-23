import type { CriticalRecord } from "../types";
import { Block, Tile } from "../components/ui";
import { fmt, fmtShare } from "../components/Num";
import { publicFacilityName, type FacilityMarker } from "./publicFacilityMap";

// Block 3 writes `critical` only while block3.critical_screen is on. the switch named as the
// Assumptions drawer names it, in a full sentence
export const SCREEN_OFF =
  "The critical screen is off, so the run treats no part of the public load as critical. " +
  "To see it, turn on Critical health loads (estimate) in the Assumptions drawer, under Demand.";

export function CriticalLoads({ rec, facilities = [] }: { rec?: CriticalRecord | null; facilities?: FacilityMarker[] }) {
  if (!rec || !rec.facilities) {
    return (
      <div className="note" data-testid="critical-off">
        {SCREEN_OFF}
      </div>
    );
  }
  const names = new Map(facilities.map((f) => [f.id, f.name]));
  return (
    <Block
      title="The critical part of the public load"
      how={`Each facility's critical share is applied hour by hour. Source: ${rec.sources.join(", ")}.`}
    >
      <div className="note" data-testid="critical-screen">
        The estimate covers all hours of the day. Facility operating hours may differ.
      </div>
      <div className="tiles" data-testid="critical-kpis">
        <Tile label="Critical load" v={rec.kwh_day} digits={2} />
        <Tile label="Share of the public load" v={rec.share_of_public} />
        <Tile label="Critical peak" v={rec.peak_kw} digits={2} />
      </div>
      <div className="tw">
        <table className="t" data-testid="critical-facilities">
          <thead>
            <tr>
              <th>Facility</th>
              <th>Class</th>
              <th className="n">kWh a day</th>
              <th className="n">Critical share</th>
              <th className="n">Critical kWh a day</th>
              <th>Basis</th>
            </tr>
          </thead>
          <tbody>
            {rec.facilities.map((f) => (
              <tr key={f.id}>
                <td>
                  {names.get(f.id) ?? publicFacilityName(f.kind)}
                  {f.pinned ? " (pinned)" : ""}
                </td>
                <td>{f.class ?? "no listed class"}</td>
                <td className="n">{fmt(f.kwh_day, 2)}</td>
                <td className="n">{fmtShare(f.share)}</td>
                <td className="n">{fmt(f.critical_kwh_day, 2)}</td>
                <td>{f.basis.replace(/^proportional screen, /, "Estimated share: ").replace(/^whole-total screen: /, "Full load: ").replace(/, block3\.critical_unclassed_health_share of its total/, "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="note">
        {rec.not_designated_facilities ?? 0} other public {rec.not_designated_facilities === 1 ? "facility" : "facilities"} carry
        no critical subset: {rec.not_designated}.
      </div>
      {rec.energy_basis && (
        <div className="note">
          {rec.energy_basis.startsWith("IRENA's critical energy")
            ? "Where total health facility demand comes from the published study, the critical energy uses that total."
            : "The published critical shares are applied to the demand estimated for each type of health facility."}
        </div>
      )}
    </Block>
  );
}
