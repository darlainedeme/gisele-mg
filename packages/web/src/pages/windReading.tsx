// The wind at the hub: on Site and resource's "Wind, hydro, biomass" tab, block 5's reading with the Study options
// switch "Wind reading at the hub" (block5.wind_option) on. The default reads the atlas cell that holds the
// power-house plot; the optimistic case the windiest cell within 2 km clear of buildings, labelled so wherever it
// shows. Each placement carries the atlas's two means and, for each turbine class on its own tower, the hub mean,
// the generic turbine scenario's capacity factor and the entry rule. Nothing here sizes a turbine, and wind is never
// firm power.

import { Num } from "../components/Num";
import { useState } from "react";
import { Block, Callout, Pager, ScrollBox } from "../components/ui";
import { at, val, type Rec } from "./common";
import { RanksHere } from "../ranksContext";

export const OPTIMISTIC = "optimistic case";

/** Block 5's wind reading, or null when the switch was off (or the run is older). */
export function windOf(b5: unknown): Rec | null {
  const w = at(b5, "wind");
  return w && typeof w === "object" ? (w as Rec) : null;
}

/** Whether the run asked for the wind reading: block 5's own parameter, on by default since the
 * flip. Without the reading, a switch that was on means the data were missing. */
export function windAsked(b5: unknown): boolean {
  const p = at(b5, "parameters", "wind_option");
  const v = p && typeof p === "object" ? (p as Rec).value : p;
  return v === true;
}

export function placementsOf(w: Rec): Rec[] {
  return ((w.placements as Rec[] | undefined) ?? []).filter((p) => p && typeof p === "object");
}

export function classesOf(p: Rec): Rec[] {
  return ((p.classes as Rec[] | undefined) ?? []).filter((c) => c && typeof c === "object");
}

/** A placement's name as every page writes it: the optimistic case always says so. */
export function placementName(p: Rec): string {
  return p.placement === "windiest" ? `Windiest cell nearby (${OPTIMISTIC})` : "At the power-house plot (default)";
}

/** Where the placement's cell is, against the plot and the buildings. */
export function placementWhere(p: Rec): string {
  const d = Number(p.distance_m ?? 0);
  const b = p.nearest_building_m;
  const parts = [p.placement === "plot" ? "the atlas cell holding the plot's centre" : `${Math.round(d).toLocaleString("en-GB")} m from the plot`];
  if (typeof b === "number") parts.push(`${Math.round(b).toLocaleString("en-GB")} m from the nearest building`);
  return parts.join(", ");
}

export function WindReading({ b5 }: { b5: unknown }) {
  // one placement at a time, the power-house plot first
  const [shown, setShown] = useState(0);
  const w = windOf(b5);
  if (!w && windAsked(b5)) {
    return (
      <Callout kind="info">
        Wind isn&apos;t read at the hub here: the wind atlas cells for this site&apos;s country aren&apos;t in the tool&apos;s data yet,
        so no wind is sized.
      </Callout>
    );
  }
  if (!w) {
    return (
      <Callout kind="info">
        Wind isn't read at the hub on this run. "Wind reading at the hub" in Study options reads it at the power-house plot and on the windiest
        cell nearby, the optimistic case.
      </Callout>
    );
  }
  const all = placementsOf(w);
  const at = Math.min(shown, Math.max(0, all.length - 1));
  const ps = all.slice(at, at + 1);
  return (
    <Block
      title="Wind at the hub"
      how={
        <>
          The Global Wind Atlas sets the level: its 10 m and 50 m means at the cell ({String(w.atlas ?? "")}), carried to each turbine
          class's own tower by the power law through them, a screening transform. The solar typical year's hours set the shape, scaled so
          their mean is each hub's mean. The capacity factor is a generic turbine scenario, not a manufacturer's curve, and every setting is
          a placeholder until it is validated. A class enters the sizing only where its hub mean reaches the entry threshold. Wind is
          never counted as firm power. {String(w.note ?? "")}
        </>
      }
    >
      {ps.length === 0 && <div className="note">The atlas has no valid 10 m and 50 m means at the plot or nearby.</div>}
      {/* the table and its notes in one frame; one placement at a time */}
      <ScrollBox label="The wind at each tower">
        {ps.length > 0 && (
          <div className="tw">
            <table className="t" data-testid="wind-reading">
              <thead>
                <tr>
                  <th>Placement and turbine class</th>
                  <th className="n">Hub mean</th>
                  <th className="n">Factor</th>
                  <th>Entry rule</th>
                </tr>
              </thead>
              <tbody>
                {ps.map((p) => [
                  <tr key={String(p.placement)} data-placement={String(p.placement)}>
                    <td colSpan={4}>
                      <b>{placementName(p)}</b>
                      <div className="note">
                        {placementWhere(p)}; {Number(p.v10_ms).toFixed(2)} m/s at 10 m, {Number(p.v50_ms).toFixed(2)} m/s at 50 m, shear{" "}
                        {Number(p.alpha).toFixed(3)}
                      </div>
                    </td>
                  </tr>,
                  ...classesOf(p).map((c) => {
                    const entry = (c.entry ?? {}) as Rec;
                    return (
                      <tr key={`${String(p.placement)}-${String(c.turbine_class)}`} data-class={`${String(p.placement)} ${String(c.turbine_class)}`}>
                        <td>
                          {String(c.turbine_class)} on {String(c.hub_m)} m
                          <div className="note">{String(c.height_basis ?? "")}</div>
                        </td>
                        <td className="n">
                          <Num v={val(c, "hub_mean_ms")} digits={2} />
                        </td>
                        <td className="n">
                          <Num v={val(c, "capacity_factor")} digits={3} />
                        </td>
                        <td>
                          {entry.passes ? "passes" : "fails"} at {String(entry.threshold_ms)} m/s
                          <div className="note">{String(entry.note ?? "")}</div>
                        </td>
                      </tr>
                    );
                  }),
                ])}
              </tbody>
            </table>
          </div>
        )}
        <Pager
          at={at}
          size={1}
          total={all.length}
          set={setShown}
          label="The wind's placements, one at a time"
          words={`${placementName(ps[0] ?? {})}, ${at + 1} of ${all.length}${all[at + 1] ? `; next, ${placementName(all[at + 1])}` : ""}`}
        />
        <div className="note" data-testid="wind-atlas">
          Source: {String(w.atlas ?? "")}, 250 m cells, its 10 m and 50 m means. Wind is never counted as firm power.
        </div>
        <div className="note" data-testid="wind-curve">
          Curve: {String(w.curve ?? "")}
        </div>
        <div className="note" data-testid="wind-hours">
          Hours: {(val(w, "hours")?.note ?? "").replace(/\bPVGIS's typical year\b/g, "the solar record's typical year")}
        </div>
        {/* the ranks at the box's end, the tab's last (ranksContext.tsx) */}
        <RanksHere />
      </ScrollBox>
    </Block>
  );
}
