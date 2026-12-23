import { at, num, type Rec } from "./common";
import { OI, type RGB } from "./legends";
import { feederColour } from "./networkColours";
import { feederDrop, feederLosses } from "./networkChecks";
import { networkNumber } from "./networkDisplay";

/** Each tab starts with its own saved evidence. View choices never alter the run. */
export function networkMapMode(tab: string) {
  return {
    buildings: tab === "design" || tab === "meters-poles-and-phases",
    outlines: tab === "design",
    excluded: tab === "design",
    drops: !["feeders", "checks"].includes(tab),
    lv: tab !== "meters-poles-and-phases",
    mv: !["feeders", "checks", "meters-poles-and-phases"].includes(tab),
    checks: tab === "checks",
    cable: tab === "bill-of-quantities",
  };
}

export const CHECK_COLOURS = { pass: OI.green, over: OI.vermillion, unknown: OI.grey };

/** Join the drawn feeder to its saved check; absent evidence never becomes a pass. */
export function feederCheck(feeder: unknown, block: Rec | undefined): keyof typeof CHECK_COLOURS {
  const row = ((at(block, "feeders") ?? []) as Rec[]).find((f) => f.feeder === feeder);
  const tolerance = num(block, "electrical", "voltage_check", "country_tolerance");
  const drop = num(row, "voltage_drop_horizon");
  if (!row || drop === null || !Number.isFinite(drop) || tolerance === null || !Number.isFinite(tolerance)) return "unknown";
  return feederDrop(row, tolerance).bad ? "over" : "pass";
}

export function cableColour(conductor: unknown, conductors: string[]): RGB {
  const index = conductors.indexOf(String(conductor));
  return index < 0 ? OI.grey : feederColour(index);
}

export function feederEvidence(feeder: unknown, block: Rec | undefined): string {
  const row = ((at(block, "feeders") ?? []) as Rec[]).find((f) => f.feeder === feeder);
  if (!row) return "Feeder checks not recorded";
  const tolerance = num(block, "electrical", "voltage_check", "country_tolerance");
  const drop = num(row, "voltage_drop_horizon");
  const loading = num(row, "max_loading");
  return [
    `${networkNumber(num(row, "customers"), 0)} customers`,
    `${networkNumber(num(row, "length_m"), 0)} m`,
    `${networkNumber(num(row, "coincident_peak_kw"), 1)} kW peak`,
    drop === null ? "Future voltage drop not recorded" : `${networkNumber(drop * 100, 1)}% future voltage drop${tolerance === null ? " (limit not recorded)" : ` against ${networkNumber(tolerance * 100, 1)}%`}`,
    loading === null ? "Loading not recorded" : `${networkNumber(loading * 100, 1)}% loading`,
    `${feederLosses(row)} losses`,
  ].join(" · ");
}

export const NETWORK_MAP_HINTS: Record<string, string> = {
  design: "Connected buildings, exclusions and the routes at the offer. Point at a building for its recorded connection status.",
  feeders: "Low-voltage branches, one colour each. Point at a branch for its customers, load, losses and cable.",
  checks: "Feeder voltage drop at future demand: green within the country limit, orange above, grey not recorded. Motor locations are not recorded.",
  "bill-of-quantities": "Cables coloured by conductor, with service drops and transformers. Route lines do not locate individual poles.",
  "lv-or-mv": "The selected design: solid low-voltage feeders, thick dashed medium-voltage lines and transformers. The alternative's route is not stored.",
  "meters-poles-and-phases": "Saved service drops reach the metered connections; transformers are shown where recorded. Pole positions and each connection's phase are not recorded.",
};
