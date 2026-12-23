import { fmt as formatKnown, fmtCount } from "../components/Num";
import { at, num, str, type Rec } from "./common";

export function networkNumber(value: number | null, digits?: number): string {
  return value === null ? "not recorded" : formatKnown(value, digits);
}
export function networkCount(value: number | null): string {
  return value === null ? "not recorded" : fmtCount(value);
}
const fmt = networkNumber;

/** Compare recorded quantities; an absent quantity is never an unchanged zero. */
export function adjustedQuantities(pruned: Rec): string {
  return ([
    ["cable", "cable_m_design", "cable_m", " m", "is"],
    ["service drops", "drops_design", "drops", "", "are"],
    ["meters", "meters_design", "meters", "", "are"],
  ] as const).map(([label, from, to, unit, verb]) => {
    const before = num(pruned, from), after = num(pruned, to);
    if (before === null || after === null || !Number.isFinite(before) || !Number.isFinite(after)) return `${label}: change not recorded`;
    return before === after ? `${label} ${verb} unchanged at ${fmt(after, 1)}${unit}` : `${label} ${verb === "is" ? "changes" : "change"} from ${fmt(before, 1)} to ${fmt(after, 1)}${unit}`;
  }).join("; ");
}

export function adjustedCheck(pruned: Rec): string {
  const beyond = num(pruned, "buildings_beyond_p90_set");
  if (beyond === null || !Number.isFinite(beyond)) return "The adjusted connections' electrical check is not recorded.";
  if (beyond === 0) return "The saved voltage and loading checks cover the larger customer group used to size the cables.";
  return `${networkCount(beyond)} additional ${beyond === 1 ? "building connects" : "buildings connect"} outside the larger customer group used to size the cables, so the saved voltage check may not cover these connections.`;
}

/** Why a saved run has no network design: nobody to connect, or block 7's own reason where it
 * found none, such as the input guard's sentence naming the building, the load and the rule. */
export function noDesignLine(b: Rec): string {
  const status = str(b, "status");
  const why = status === "no_customers" ? "nobody is available to connect" : status === "infeasible" ? str(b, "message") : "";
  return `The saved run has no completed network design${why ? `: ${why}` : ""}. Its available results are shown below.`;
}

/** An exceeded distance target does not invalidate a recorded passing voltage check. */
export function lvReachExplanation(b: Rec): string | null {
  const vc = at(b, "electrical", "voltage_check") as Rec | undefined;
  const drop = num(vc, "worst_drop"), limit = num(vc, "country_tolerance");
  if (b.status !== "computed" || at(b, "mv_option", "chosen") !== "lv_only" || at(b, "power_house", "within_reach") !== false) return null;
  if (vc?.status !== "passes" || drop === null || limit === null || !Number.isFinite(drop) || !Number.isFinite(limit) || drop > limit || (num(vc, "feeders_checked") ?? 0) <= 0) return null;
  return `The LV reach target is a distance guide. Low voltage is still kept because the worst voltage drop at future demand is ${fmt(drop * 100, 1)}%, within the ${fmt(limit * 100, 1)}% limit.`;
}

/** The routing inputs, never reconstructed from meter totals or business candidates. */
export function networkSizing(b: Rec, offer: number | null): string | null {
  const s = at(b, "connected_set") as Rec | undefined;
  const households = num(s, "households_in_set_p50");
  const businesses = num(s, "productive_users");
  const facilities = num(s, "public_facilities");
  const year = num(s, "design_year");
  if ([households, businesses, facilities].some((v) => v === null)) return null;
  return `Sized for ${fmtCount(households!)} households, ${fmtCount(businesses!)} businesses and ${fmtCount(facilities!)} public ${facilities === 1 ? "facility" : "facilities"}${year === null ? "" : ` in year ${fmt(year)}`}${offer === null ? ". The offer tariff was not recorded." : ` at USD ${fmt(offer, 4)}/kWh (the offer).`}`;
}

const BILL_NAMES: Record<string, string> = {
  backbone_route_m: "Feeder route", breakers_feeder: "Feeder breakers", earthing_sets: "Earthing sets",
  meters_single_phase: "Single-phase meters", meters_three_phase: "Three-phase meters",
  poles_angle: "Angle poles", poles_drop: "Service-drop poles", poles_intermediate: "Intermediate poles",
  poles_junction: "Junction poles", poles_terminal: "Terminal poles", poles_total: "Poles, total",
  service_drop_m: "Service-drop cable", service_drops: "Service drops", stays: "Pole stays",
  switches_sectionalising: "Sectionalising switches", transformers: "Transformers", transformers_total: "Transformers, total",
  transformer_kva: "Transformer capacity", step_up_kva: "Step-up transformer capacity",
  mv_route_m: "Medium-voltage route", mv_cable_m: "Medium-voltage cable", mv_poles: "Medium-voltage poles",
  mv_reclosers: "Medium-voltage reclosers",
};

export function billName(key: string): string {
  const transformer = /^transformer_(1|3)ph_(\d+)kva$/.exec(key);
  if (transformer) return `${transformer[1] === "1" ? "Single-phase" : "Three-phase"} transformer, ${transformer[2]} kVA`;
  return BILL_NAMES[key] ?? key.replace(/_/g, " ").replace(/^mv\b/, "Medium-voltage").replace(/^lv\b/, "Low-voltage");
}

export function cableName(name: string): string {
  return name.replace(/^ABC\s+/, "Aerial bundled cable ").replace(/(\d+)x(\d+)$/, "$1 × $2 mm²").replace(/^ACSR\s+/, "Aluminium conductor, steel reinforced ");
}

/** Only engineering attributes belong in a line's tooltip, never routing node ids. */
export function networkLineText(layer: string, p: Rec): string {
  if (layer === "drops") return `Service drop${num(p, "drop_m") === null ? "" : `, ${fmt(num(p, "drop_m"), 1)} m`}`;
  if (layer === "backbone") return `Low-voltage feeder${num(p, "feeder") === null ? "" : ` ${num(p, "feeder")! + 1}`}${typeof p.conductor === "string" ? ` · ${cableName(p.conductor)}` : ""}`;
  if (layer === "mv-line") return `Medium-voltage line${typeof p.conductor === "string" ? ` · ${cableName(p.conductor)}` : ""}`;
  if (layer === "transformers") {
    const rating = num(p, "rating_kva") ?? num(p, "kva");
    return `Pole transformer${rating === null ? "" : `, ${fmt(rating)} kVA`}${p.phases === 1 ? ", single-phase" : p.phases === 3 ? ", three-phase" : ""}`;
  }
  if (layer === "power-house") return "The power house";
  if (layer === "pruned") return p.change === "added" ? "Connection added at the adjusted tariff" : "Connection removed at the adjusted tariff";
  if (layer === "not-connected") return "Not connected: above the connection cost cap";
  if (layer === "unreachable") return "Not connected: beyond the routed network";
  return "Site boundary";
}
