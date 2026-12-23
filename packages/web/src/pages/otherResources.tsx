// "Other resources" on Site and resource's Wind, Water and Biomass tabs: what each of the three Study options switches
// does and whether it was on for this run. The flags are still block 5's output, unchanged, in the tab's In full; this
// table reads the run's switches and its readings, and no number in it is new.
//
// The wind rule is the one the sizing uses (block5/wind.py): each turbine class on its own
// tower, 18, 24 and 36 m, enters the sizing where its hub mean reaches 4.5 m/s. With the switch
// on the run carries each class's hub mean and the threshold; off, the table says the rule and
// quotes the atlas's mean at 50 m that the old flag held, as context, with no verdict on it.

import { Block } from "../components/ui";
import { BIOMASS_OPTION, HYDRO_OPTION, WIND_OPTION } from "../options";
import { biomassOf } from "./biomassReading";
import { at, type Rec } from "./common";
import { hydroOf, hydroStatus } from "./hydroReading";
import { reachesOf } from "./hydroReaches";
import { classesOf, placementsOf, windOf } from "./windReading";

// the wind reading's defaults (block5/wind.py PARAMS: wind_hub_5kw_m, wind_hub_20kw_m,
// wind_hub_50kw_m, wind_entry_ms), quoted only when the switch was off and the run carries
// none; tests/api/test_other_resources_text.py holds them equal to the Python defaults
export const WIND_TOWERS_M = [18, 24, 36];
export const WIND_ENTRY_MS = 4.5;

const n = (v: unknown, digits = 1): string =>
  typeof v === "number" ? v.toLocaleString("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "–";

/** Whether a switch was on for this run: the run's own assumptions, or its reading stored. */
export function switchOn(params: Rec | undefined, key: string, reading: Rec | null): boolean {
  const assumptions = (params?.assumptions ?? {}) as Rec;
  return assumptions[key] === true || reading !== null;
}

/** The atlas's mean at 50 m, as block 5's stored wind flag writes it in its note. */
export function atlasMean50(b5: unknown): { speed: number; height: number } | null {
  const note = at(b5, "flags", "wind", "note");
  const m = typeof note === "string" ? /mean speed ([\d.]+) m\/s at (\d+) m/.exec(note) : null;
  return m ? { speed: Number(m[1]), height: Number(m[2]) } : null;
}

const towers = (): string => `${WIND_TOWERS_M.slice(0, -1).join(", ")} and ${WIND_TOWERS_M[WIND_TOWERS_M.length - 1]} m`;

/** The wind line: each class on its own tower against the entry rule, or the rule and the 50 m mean. */
export function windLine(b5: unknown, on: boolean): string {
  const w = windOf(b5);
  if (on && w) {
    const plot = placementsOf(w).find((p) => p.placement === "plot");
    const cls = plot ? classesOf(plot) : [];
    if (!cls.length) return "On. The atlas has no valid means at the power-house plot, so no class enters the sizing.";
    const threshold = Number((cls[0].entry as Rec | undefined)?.threshold_ms ?? WIND_ENTRY_MS);
    const each = cls.map((c) => `${String(c.turbine_class)} on ${n(c.hub_m, 0)} m ${n((c.hub_mean_ms as Rec | undefined)?.value, 2)} m/s`);
    const entering = cls.filter((c) => (c.entry as Rec | undefined)?.passes === true).map((c) => String(c.turbine_class));
    return (
      `On. At the power-house plot: ${each.join(", ")}, against the ${n(threshold, 1)} m/s a class needs at its own tower to enter ` +
      `the sizing. ${entering.length ? `${entering.join(", ")} ${entering.length === 1 ? "enters and is" : "enter and are"} sized beside the PV on Supply.` : "No class enters, so none is sized."} ` +
      "The windiest cell nearby, the optimistic case, is in Wind at the hub."
    );
  }
  if (on) return "On, but the atlas has no cells for the site: nothing is read at the hub or sized.";
  const m = atlasMean50(b5);
  return (
    `Off: not read at the hub, and no turbine is sized. ${m ? `The wind atlas reads ${n(m.speed, 2)} m/s at ${m.height} m at the site. ` : ""}` +
    `With the switch on, each turbine class is read on its own tower (${towers()}) and enters the sizing where its hub mean reaches ` +
    `${n(WIND_ENTRY_MS, 1)} m/s.`
  );
}

/** The biomass line: the reading and the two gensets it sizes, or off. */
export function biomassLine(b5: unknown, on: boolean): string {
  const r = biomassOf(b5);
  if (!on) return "Off: not read, and no genset is sized on it.";
  if (!r) return "On, but the crop map and the livestock map have no cells for the site: nothing is read or sized.";
  const seasonal = ((r.residues ?? {}) as Rec).season ? ", the residues by season with the seasonal residue limit" : "";
  return (
    "On. The crop map's cereal residues and the livestock map's cattle dung around the site are read in Biomass around the site, at placeholder " +
    `ratios, and Supply sizes a gasifier genset and a biogas genset beside the PV on them, each on its fuel's year${seasonal}.`
  );
}

const HYDRO_STATUS: Record<string, string> = {
  flagged: "a mapped stream falls past the threshold",
  below_threshold: "no mapped stream falls past the threshold",
  not_evaluated: "not evaluated",
};

/** The hydro line: off, screening only (a run before the reaches), or the reaches read. */
export function hydroLine(b5: unknown, on: boolean): string {
  const r = hydroOf(b5);
  if (!on) return "Off: not read.";
  if (!r) return "On, but the reading is not on this run.";
  const status = HYDRO_STATUS[hydroStatus(r)] ?? hydroStatus(r);
  const fall = `the largest fall along each mapped stream within ${n(r.radius_km, 0)} km on the elevation model (this run: ${status})`;
  const reaches = reachesOf(b5);
  if (!reaches) {
    return `On, screening only: ${fall}. No flow is read and no kW is estimated, so nothing is sized on it.`;
  }
  const passed = typeof reaches.admitted === "number" ? reaches.admitted : 0;
  return (
    `On: ${fall}. The study also checks nearby river reaches for enough drop, flow and power and for distance to the site ` +
    `(${passed} of ${String(reaches.counted ?? 0)} pass). Confirm a reach and its flow to estimate its size.`
  );
}

/** What each resource's Study options switch reads and sizes, and whether it was on for the run:
 * all three, or `only` the one a tab is about (Wind, Water and Biomass). */
export function OtherResources({ b5, params, only }: { b5: unknown; params: Rec | undefined; only?: string }) {
  const wind = switchOn(params, WIND_OPTION, windOf(b5));
  const biomass = switchOn(params, BIOMASS_OPTION, biomassOf(b5));
  const hydro = switchOn(params, HYDRO_OPTION, hydroOf(b5));
  const all: [string, string, boolean, string][] = [
    ["Wind", "Wind reading at the hub", wind, windLine(b5, wind)],
    ["Biomass", "Biomass reading", biomass, biomassLine(b5, biomass)],
    ["Hydro", "Hydro reading", hydro, hydroLine(b5, hydro)],
  ];
  const rows = all.filter(([name]) => !only || name === only);
  const how = "Each resource has its own setting in Study options. This shows what the setting reads and whether it was on for this study.";
  // one resource's switch reads as a sentence under its heading, not a one-row table whose last
  // cell is a paragraph (no cell past two lines)
  if (only && rows.length === 1) {
    const [name, sw, isOn, line] = rows[0];
    return (
      <Block title="Its Study options switch" how={how}>
        <p className="switch-line" data-testid="other-resources" data-resource={name} data-on={isOn ? "on" : "off"}>
          <b>{sw}</b>: {line}
        </p>
      </Block>
    );
  }
  return (
    <Block title={only ? "Its Study options switch" : "Other resources"} how={how}>
      <div className="tw">
        <table className="t" data-testid="other-resources">
          <thead>
            <tr>
              <th>Resource</th>
              <th>Study options switch</th>
              <th>This run</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, sw, isOn, line]) => (
              <tr key={name} data-on={isOn ? "on" : "off"}>
                <td>{name}</td>
                <td>{sw}</td>
                <td>{line}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Block>
  );
}
