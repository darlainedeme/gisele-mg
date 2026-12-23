// The network checks' wording on the Network page: each feeder's drop against the country's
// tolerance and its losses, and each motor's start.

type Rec = Record<string, unknown>;

const pct = (x: number, digits = 1) => `${(x * 100).toFixed(digits)}%`;

/** The feeder's drop at the design-horizon load, and whether it is over the country's tolerance. */
export function feederDrop(f: Rec, tolerance: number | null): { text: string; bad: boolean } {
  const d = f.voltage_drop_horizon;
  if (typeof d !== "number") return { text: "–", bad: false };
  const bad = f.within_country_limit === false || (tolerance !== null && d > tolerance + 1e-9);
  return { text: pct(d), bad };
}

/** The feeder's losses over the year, as a share of its energy (kWh when the share is not known). */
export function feederLosses(f: Rec): string {
  const share = f.losses_share;
  const kwh = f.losses_annual_kwh;
  if (typeof share === "number") return pct(share);
  if (typeof kwh === "number") return `${Math.round(kwh).toLocaleString("en-GB")} kWh`;
  if (typeof f.losses_peak_kw === "number") return `${(f.losses_peak_kw as number).toFixed(2)} kW`;
  return "–";
}

/** The voltage check in a sentence: the country's tolerance, the design's limit, the result. */
export function voltageLine(vc: Rec | undefined): string | null {
  if (!vc || typeof vc.country_tolerance !== "number") return null;
  const tol = vc.country_tolerance as number;
  const plan = typeof vc.planning_drop_limit === "number" ? vc.planning_drop_limit : null;
  const over = (vc.feeders_over_country_limit ?? []) as number[];
  const limits = `The country's supply tolerance is ${pct(tol, 0)}${plan === null ? "; the planning limit was not recorded" : `; the design is sized to ${pct(Math.min(plan, tol), 0)}, the tighter limit`}.`;
  if (vc.status === "not checked") return `No feeder was checked at future demand. ${limits}`;
  if (over.length) {
    return `Over the tolerance at future demand: feeder${over.length > 1 ? "s" : ""} ${over.map((x) => x + 1).join(", ")}. ${limits}`;
  }
  if (vc.status !== "passes" || typeof vc.feeders_checked !== "number" || vc.feeders_checked === 0) {
    return `No passing feeder check was recorded at future demand. ${limits}`;
  }
  const worst = vc.worst_feeder;
  return `All ${String(vc.feeders_checked)} pass${
    typeof worst === "number" && typeof vc.worst_drop === "number" ? `; the largest drop is ${pct(vc.worst_drop as number)} on feeder ${worst}` : ""
  } at future demand. ${limits}`;
}

export interface MotorLine {
  key: string;
  what: string;
  where: string;
  dol: string;
  verdict: string;
  fix: string;
  bad: boolean;
}

/** One motor's start as a table row: what it is, where, its dip started on line, the verdict and the fix. */
export function motorLine(row: Rec): MotorLine {
  const methods = (row.methods ?? []) as Rec[];
  const dol = methods[0];
  const what = `${String(row.type ?? "motor")}, ${Number(row.motor_kw ?? 0)} kW, ${row.phases === 3 ? "three-phase" : "single-phase"}`;
  // No routed feeder means no start was tested. It is not an electrical failure.
  if (row.status === "not on the design" || row.status === "not in the design") {
    return {
      key: String(row.id ?? what), what, where: "No connection on the routed network",
      dol: "Not checked", verdict: "Not checked", fix: "Confirm its location and connection before checking its motor start", bad: false,
    };
  }
  const where =
    row.status === "checked"
      ? `feeder ${String(row.feeder)}, ${Math.round(Number(row.path_m ?? 0))} m from ${String(row.source ?? "its source")}`
      : String(row.status ?? "–");
  const dolText = dol ? `${pct(Number(dol.dip ?? 0))} dip, ${Math.round(Number(dol.start_kva ?? 0))} kVA` : "–";
  const fix = (row.fix ?? null) as Rec | null;
  let verdict = String(row.verdict ?? "");
  let fixText = "none needed";
  if (!verdict) {
    // the network's side alone: the inverter is not sized yet
    const pick = row.network_pick;
    verdict = pick === "direct on line" ? "passes on the network" : pick ? "flagged on the network" : "flagged";
    fixText = pick && pick !== "direct on line" ? String(pick) : pick ? "none needed" : "a stronger line";
  } else if (fix) {
    const cost = typeof fix.cost_usd === "number" ? ` (about USD ${Math.round(fix.cost_usd as number).toLocaleString("en-GB")})` : "";
    const kw = typeof fix.inverter_kw_needed === "number" ? `, a battery inverter of about ${Math.round(fix.inverter_kw_needed as number)} kW` : "";
    fixText = `${String(fix.method)}${cost}${kw}`;
  }
  return {
    key: String(row.id ?? what),
    what,
    where,
    dol: dolText,
    verdict,
    fix: fixText,
    bad: verdict.startsWith("flagged"),
  };
}

/** What the tool does not yet check on the network's protection, said as a list rather than
 * "pending". The run stores only the protection's mode; the four checks a protection study needs
 * are named. */
export const PROTECTION_NOT_DONE = [
  "the minimum fault current at the far end of each feeder",
  "earthing",
  "protection coordination while the system runs on its own",
  "surge protection",
];

export function protectionLine(protection: Rec | undefined): string | null {
  const mode = typeof protection?.mode === "string" ? protection.mode : null;
  if (mode === null) return null;
  const list = `${PROTECTION_NOT_DONE.slice(0, -1).join(", ")} and ${PROTECTION_NOT_DONE[PROTECTION_NOT_DONE.length - 1]}`;
  return mode === "grid_connected"
    ? `Not yet checked in this tool for a design joined to the grid: ${list}. A protection study does these before detailed engineering.`
    : `Not yet checked in this tool: ${list}. A protection study does these before detailed engineering.`;
}
