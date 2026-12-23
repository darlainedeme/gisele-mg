import { fmt, fmtCount, fmtShare } from "./components/Num";
import { riverSplitOf, riverSplitSentence } from "./components/RiverSplit";
import type { Values } from "./narrative";
import { at, num, str, type Rec } from "./pages/common";
import { billName, cableName } from "./pages/networkDisplay";
import { motorLine } from "./pages/networkChecks";
import type { Study } from "./study";

function known(o: unknown, ...path: string[]): number | null {
  const field = at(o, ...path) as Rec | undefined;
  if (field && typeof field === "object" && field.status && field.status !== "computed") return null;
  const n = num(o, ...path);
  return n !== null && Number.isFinite(n) ? n : null;
}
const count = (n: number | null) => n === null ? null : fmtCount(n);
const amount = (n: number | null) => n === null ? null : fmt(n, 0);
const share = (n: number | null) => n === null ? null : fmtShare(n);
const noun = (n: number | null, one: string, many: string) => n === null ? null : Math.round(n) === 1 ? one : many;

export function networkValues(study: Pick<Study, "blocks">): Values {
  const b = study.blocks.block7 as Rec | undefined;
  if (!b) return {};
  const set = at(b, "connected_set");
  const bill = (at(b, "bill") ?? {}) as Rec;
  const feeders = at(b, "feeders");
  const customers = Array.isArray(feeders) ? feeders.map((f) => known(f, "customers")) : [];
  const mv = str(b, "mv_option", "chosen");
  const lvCost = known(b, "mv_option", "comparison", "lv_only_usd");
  const mvCost = known(b, "mv_option", "comparison", "mv_lv_usd");
  const computed = b.status === "computed";
  const lvInfeasible = computed && mv === "mv_lv" && str(b, "mv_option", "lv_only", "status") === "infeasible";
  const comparisonMissing = computed && (mv === "mv_lv" || mv === "lv_only") && (lvCost === null || mvCost === null);
  const route = known(b, "lengths", "route_m");
  const mvRoute = mv === "mv_lv" ? known(b, "lengths", "mv_route_m") : mv === "lv_only" ? 0 : null;
  const beyond = Array.isArray(b.unreachable) ? b.unreachable.length : null;
  const capped = Array.isArray(b.not_connected) ? b.not_connected.length : null;
  const outside = beyond !== null && capped !== null ? beyond + capped : null;
  const cap = known(study.blocks.block7_connect, "cap_usd");
  const coverage = outside === null ? null : outside === 0 ? "no potential connections are recorded outside the routed design" : [
    beyond ? `${fmtCount(beyond)} cannot be reached by the route` : "",
    capped ? `${fmtCount(capped)} exceed the connection cost cap${cap === null ? "" : ` of USD ${fmt(cap, 0)}`}` : "",
    riverSplitSentence(riverSplitOf(b))?.replace(/\.$/, "") ?? "",
  ].filter(Boolean).join("; ");
  const vc = at(b, "electrical", "voltage_check") as Rec | undefined;
  const checked = known(vc, "feeders_checked");
  const total = known(vc, "feeders");
  const over = at(vc, "feeders_over_country_limit");
  const motorRows = at(b, "electrical", "motor_starting", "rows");
  const motors = Array.isArray(motorRows) ? motorRows.map(motorLine) : null;
  const checkSummary = checked !== null && total !== null && Array.isArray(over) && motors ? [
    `${fmtCount(checked)} of ${fmtCount(total)} feeders checked at future demand`,
    `${over.length} over the country voltage limit`,
    `${motors.filter((m) => m.bad).length} motor starts flagged`,
    `${motors.filter((m) => m.verdict === "Not checked").length} motor starts not checked`,
  ].join(", ") : null;
  const single = known(bill, "meters_single_phase");
  const three = known(bill, "meters_three_phase");
  const transformers = Object.entries(bill).filter(([k]) => /^transformer_[13]ph_/.test(k));
  const phaseSummary = three === null ? null : [
    `${fmtCount(three)} three-phase meters`,
    ...transformers.flatMap(([k, v]) => known(v) === null ? [] : [`${fmtCount(known(v)!)} ${billName(k).replace(/^./, (c) => c.toLowerCase())}`]),
  ].join(", ");
  const cable = [b.cable_m, b.mv_cable_m].flatMap((group, index) =>
    group && typeof group === "object" ? Object.entries(group).map(([name, v]) => {
      const m = known(v);
      return m === null ? null : `${fmt(m, 1)} m of ${index === 0 ? "low-voltage" : "medium-voltage"} ${cableName(name).replace(/^./, (c) => c.toLowerCase())}`;
    }) : [],
  );
  const tariff = known(study.blocks.block3, "offer", "tariff_usd_per_kwh");
  return {
    connected_households: count(known(set, "households_in_set_p50")),
    connected_businesses: count(known(set, "productive_users")),
    connected_facilities: count(known(set, "public_facilities")),
    household_noun: noun(known(set, "households_in_set_p50"), "household", "households"),
    business_noun: noun(known(set, "productive_users"), "business", "businesses"),
    facility_noun: noun(known(set, "public_facilities"), "facility", "facilities"),
    tariff_usd: tariff === null ? null : fmt(tariff, 4),
    network_route_km: route === null || mvRoute === null ? null : fmt((route + mvRoute) / 1000, 2),
    outside_design_count: count(outside),
    coverage_explanation: coverage,
    n_feeders: count(known(b, "feeders_chosen") ?? (Array.isArray(feeders) ? feeders.length : null)),
    largest_feeder_connections: customers.length && customers.every((n) => n !== null) ? count(Math.max(...customers as number[])) : null,
    network_check_summary: checkSummary,
    max_voltage_drop: share(known(vc, "worst_drop")),
    voltage_drop_limit: share(known(vc, "country_tolerance")),
    meter_count: single === null || three === null ? null : count(single + three),
    pole_count: count(known(bill, "poles_total")),
    phase_summary: phaseSummary,
    cable_quantity_summary: cable.length && cable.every((c) => c !== null) ? cable.join(", ") : null,
    lv_cost_usd: amount(lvCost),
    mv_cost_usd: amount(mvCost),
    selected_network_option: b.status !== "computed" ? null : mv === "mv_lv" ? "the medium-voltage backbone" : mv === "lv_only" ? "low voltage alone" : null,
    // V2: where the comparison's figures are missing, one line says why. No low-voltage design may
    // pass the network's checks, voltage or thermal (so it has no cost); otherwise the run stores
    // no comparison at all
    lv_infeasible: lvInfeasible ? "" : null,
    no_mv_comparison: comparisonMissing && !lvInfeasible ? "" : null,
  };
}
