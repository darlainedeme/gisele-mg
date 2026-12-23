// The narrative strips still drawn on a page's other tabs: productive use's on Uptake and load, the
// business model's on Tariff and uptake. Templates filled with the block outputs, no AI key; each
// names the block version it was written against. English; other languages follow the same keys.

import type { ReactNode } from "react";
import { fmt } from "./components/Num";
import { at, num, str, usd, type Rec } from "./pages/common";
import { loopOutcome } from "./pages/loop";

export const TEMPLATE_VERSIONS: Record<string, string> = {
  context: "block1/10",
  community: "block2/5",
  demand: "block3/17",
  productive: "block4/5",
  resource: "block5/2",
  supply: "block6/3",
  network: "block7/18",
  costs: "block8/5",
  business: "block9/8",
  affordability: "affordability/6",
};

/** Whether productive use v2 was sized into the run: block 4's list is then the activities
 * found on the ground and v2's strong-band candidates, one unit each. */
export function v2Sized(b4: Rec): boolean {
  const mode = str(b4, "parameters", "productive_v2", "value");
  return mode !== null && mode !== "off";
}

/** Whether the household-entrepreneur switch brought block 4's new micro-entrepreneurs back on top
 * of v2's list. */
export function entrepreneursOn(b4: Rec): boolean {
  return at(b4, "parameters", "household_entrepreneurs", "value") === true;
}

/** Lever 2's named default scenario, and the note a share the user enters carries wherever it
 * shows: block 4's own words (`productive.LEVER2_SCENARIO`, `LEVER2_NOTE`). */
export const LEVER2_SCENARIO = "No additional businesses: 0% of connected households start a small business by year 5.";
export const LEVER2_NOTE = "No study at rural mini-grid sites yet supports a positive share; this figure is the user's own.";

/** Lever 2's share as the run used it, and whether the user entered it (tagged theirs). */
export function lever2Share(b4: Rec): { value: number; entered: boolean } | null {
  const p = at(b4, "parameters", `${String(at(b4, "scenario") ?? "central")}.lever2_share`) as Rec | undefined;
  if (!p) return null;
  return { value: Number(p.value ?? 0), entered: String(p.tag ?? "default") !== "default" };
}

/** The line Productive use and the report give lever 2 when the switch is on or a share was
 * entered: the named default, or the user's share with the note. Null when neither. */
export function lever2Line(b4: Rec): string | null {
  const l2 = lever2Share(b4);
  if (!l2) return null;
  const start = `${fmt(l2.value * 100, 1)}% of connected households start a small business by year 5`;
  if (l2.entered) return `${start}, entered by the user. ${LEVER2_NOTE}`;
  if (!entrepreneursOn(b4)) return null;
  // a run stored before the decision carries its bundle's preset, and says so
  if (l2.value !== 0) return `${start}, the growth bundle's preset share this run was stored with, before the presets were withdrawn.`;
  return `Household entrepreneurs: ${LEVER2_SCENARIO}`;
}

/** Whether the harvest seasons moved the processing loads into the harvest months: block 4 reports
 * the switch only when it is on. */
export function seasonsOn(b4: Rec): boolean {
  return at(b4, "parameters", "productive_seasonality", "value") === true;
}

/** Productive users by type, as the run sizes them. With productive
 * use v2 sized in, they are counted from block 4's list: the wiring writes the same count
 * since the corrections, but runs stored before them carry block 4's own from before the
 * wiring, new micro-entrepreneurs included, which the run no longer sizes. The
 * household-entrepreneur switch brings those back, as block 4 counts them. With v2 off,
 * block 4's own counts, its new micro-entrepreneurs included. */
export function usersByType(b4: Rec): Record<string, number> {
  if (at(b4, "parameters", "population_productive", "value") === true)
    return (at(b4, "users_by_type") ?? {}) as Record<string, number>;
  if (!v2Sized(b4)) return (at(b4, "users_by_type") ?? {}) as Record<string, number>;
  const out: Record<string, number> = {};
  for (const ld of (at(b4, "loads") ?? []) as Rec[]) {
    const k = String(ld.type_id ?? "unknown");
    out[k] = (out[k] ?? 0) + 1;
  }
  const ent = Number(at(b4, "users_by_type", "new_entrepreneurs") ?? 0);
  if (entrepreneursOn(b4) && ent > 0) out.new_entrepreneurs = ent;
  return out;
}

export function productiveStory(b4: Rec): ReactNode {
  const users = usersByType(b4);
  const total = Object.values(users).reduce((a, x) => a + Number(x), 0);
  const kwh = num(b4, "kwh_year");
  const peak = num(b4, "peak_kw");
  const top = Object.entries(users).sort((a, b) => b[1] - a[1])[0];
  return (
    <>
      <b>{fmt(total, 0)} productive users by year 5</b>
      {top ? `, most of them ${top[0].replace(/_/g, " ")} (${fmt(top[1], 0)})` : ""}, using{" "}
      {kwh !== null ? `${fmt(kwh)} kWh a year` : "an unknown amount"}
      {peak !== null ? ` with a peak near ${fmt(peak)} kW` : ""}.{" "}
      {at(b4, "parameters", "population_productive", "value") === true
        ? "The population-based household share sets one total. Found businesses stay, and additional users enter by year at suitable locations."
        : v2Sized(b4)
        ? "The businesses found on the ground count whole, and productive use v2's candidates in the strong band one unit each."
        : "Businesses found on the map and pinned count whole; new micro-businesses work from home and add load, not connections."}
      {at(b4, "parameters", "population_productive", "value") === true
        ? " Household entrepreneurs are a separate class within that total, using their household connection."
        : v2Sized(b4) && entrepreneursOn(b4) && (lever2Share(b4)?.value ?? 0) > 0
        ? " New micro-businesses started by connected households come on top: they work from home and add load, not connections."
        : ""}
      {v2Sized(b4) && seasonsOn(b4)
        ? " With the harvest seasons on, any mill, huller, sheller or dryer follows the harvest months of FEWS NET's calendar in the hourly year the supply is sized on, keeping its year's energy; the switch's row in Assumptions says which and the peak in the harvest."
        : ""}
    </>
  );
}

export function businessStory(b9: Rec, aff: Rec | undefined): ReactNode {
  // block 9 at the point the page shows: the run's at the offer, or once MicroGridsPy is done its
  // re-cost at the verdict's tariff (one sizing per page)
  const point = num(b9, "tariffs", "offered_usd_kwh");
  const offer = num(aff, "offer_usd_kwh") ?? point;
  const atOffer = point !== null && offer !== null && Math.abs(point - offer) < 1e-6;
  const cr = num(b9, "tariffs", "cost_reflective", "tariff_usd_kwh");
  const afford = num(b9, "tariffs", "affordable", "tariff_usd_kwh");
  // the affordable tariff's rule in words, block 9's own
  const affordRule = str(b9, "tariffs", "affordable", "rule")?.split(":")[0] ?? null;
  const capGap = num(b9, "gap", "capital", "per_connection_usd");
  const opSub = num(b9, "gap", "operating", "subsidy_per_connection_year_usd");
  const o = loopOutcome(aff);
  // no network to cost (block 7 found no design): block 9's tariffs and gaps leave the network
  // out, so the label stands in for them (affordability/25)
  if (o.kind === "no_network") return <>{o.headline}</>;
  const least = (at(aff, "least_subsidy") ?? at(aff, "least_gap") ?? null) as Rec | null;
  const lgT = num(least, "tariff_usd_kwh");
  const lgCap = num(least, "at", "gap", "capital", "per_connection_usd");
  const lgOp = num(least, "at", "gap", "operating", "subsidy_per_connection_year_usd");
  const there =
    o.kind === "never_meet" && lgCap !== null && !(lgT !== null && point !== null && Math.abs(lgT - point) < 1e-6)
      ? ` There it needs ${usd(lgCap, 0)} of capital per connection${lgOp ? ` and ${usd(lgOp, 0)} a year of operating subsidy per connection` : ""}.`
      : "";
  const lead = o.kind === "fixed_point" || o.kind === "never_meet" ? o.headline : "";
  return (
    <>
      {lead ? <b>{lead} </b> : <b>{atOffer ? `At the offer of ${usd(point, 3)} per kWh, ` : `At ${usd(point, 3)} per kWh, `}</b>}
      {o.kind === "never_meet" && o.detail ? `${o.detail}${there} ` : there ? `${there} ` : ""}
      {lead ? (atOffer ? `At the offer of ${usd(point, 3)} per kWh ` : `At ${usd(point, 3)} per kWh `) : ""}
      the project needs {usd(capGap, 0)} of capital per connection
      {opSub ? ` and ${usd(opSub, 0)} a year of operating subsidy per connection` : ""}; the tariff that recovers
      its cost on {atOffer ? "the offer's" : "that tariff's"} demand is {usd(cr, 3)}, against an affordable {usd(afford, 3)}
      {affordRule ? `, ${affordRule}` : ""}.
    </>
  );
}
