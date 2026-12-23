// The preview-first design: a single-site run shows the verdict on the preview LP's sizing first,
// and MicroGridsPy sizes and re-costs the loop's final point in the background. This reads, under
// the lens on screen, where MicroGridsPy is (waiting for the verdict, running, done, failed), which
// engine the verdict's figures come from, and the figures themselves: the preview's until
// MicroGridsPy is done, then MicroGridsPy's, with both kept for the banner. A run saved before the
// design shows none of it.

import type { BlockStatus, RunParams } from "./types";

export type Engine = "preview" | "MicroGridsPy";

export type MgpyState =
  | "absent" // a run saved before the preview-first design: nothing shown
  | "engine" // the loop re-run on MicroGridsPy: every sizing is MicroGridsPy's
  | "waiting" // for the loop's verdict, whose point MicroGridsPy sizes
  | "running"
  | "done"
  | "failed"
  | "not_run"
  | "off"; // a batch run left on block 6's quick sizing: MicroGridsPy never runs

type Rec = Record<string, unknown>;

export interface Figure {
  key: string;
  quantity: string;
  unit: string;
  digits: number;
  value: number | null;
  preview: number | null;
  mgpy: number | null;
  change: number | null;
  overBanner: boolean;
  engine: Engine;
}

export interface Sizing {
  state: MgpyState;
  // the engine the run sizes its supply with: the preview LP, or MicroGridsPy everywhere
  // (the loop re-run on it)
  runEngine: "preview" | "mgpy";
  engine: Engine; // the engine the verdict's figures come from now
  startedAt: number | null; // epoch ms, the server's clock
  // the server's estimate of the detailed sizing's whole time while it runs, null with none
  expectedMs?: number | null;
  finishedAt: number | null;
  durationMs: number | null;
  reason: string | null;
  // the verdict's point: its kind (fixed_point, least_subsidy, offer), tariff and whether it is the
  // run's own state at the offer ("run") or a pass's
  kind: string | null;
  tariff: number | null;
  on: string | null;
  figures: Figure[];
  banner: boolean;
  statement: string | null;
  outcome: { preview: string; mgpy: string; flips: boolean; statement: string } | null;
  rerun: Partial<RunParams> | null;
  // why no re-run on MicroGridsPy is offered, when the verdict withholds it
  rerunNote?: string | null;
  // MicroGridsPy's point at the verdict (the loop's point shape), when done
  mgpyPoint: Rec | null;
  note: string;
  // MicroGridsPy's plant against block 6's power floor, when its figures are the verdict's (a
  // failure said on the Supply page and in the verdict)
  check?: PowerCheck | null;
}

export interface PowerCheck {
  status: "pass" | "fail";
  head: string;
  body: string;
  shortfallKw: number;
}

const kw1 = (x: number) => x.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

function andList(xs: string[]): string {
  return xs.length < 2 ? (xs[0] ?? "") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
}

/** MicroGridsPy's plant against block 6's power floor in words, as the API's verdict says it
 * (verdict.power_check, the same sentence): MicroGridsPy 2.1 has no inverter-charger variable, so
 * the floor is checked on its sizing, not imposed, unless a hydro scheme is held. Null when the
 * floor was not checked. */
export function powerCheckOf(mg: Rec | null | undefined): PowerCheck | null {
  const pf = (mg?.power_floor ?? null) as Rec | null;
  const status = pf?.status;
  if (status !== "pass" && status !== "fail") return null;
  const steps = (Array.isArray(pf?.steps) ? pf.steps : []).filter((s): s is Rec => !!s && typeof s === "object");
  const n = (s: Rec, k: string) => (typeof s[k] === "number" ? (s[k] as number) : 0);
  if (status === "pass") {
    const top = Math.max(0, ...steps.map((s) => n(s, "floor_kw")));
    return {
      status,
      head: "Power check passed",
      body: `MicroGridsPy's plant carries the power floor at every expansion step, up to ${kw1(top)} kW.`,
      shortfallKw: 0,
    };
  }
  const short = steps.filter((s) => s.meets !== true);
  const worst = short.reduce<Rec | null>((w, s) => (w === null || n(s, "shortfall_kw") > n(w, "shortfall_kw") ? s : w), null) ?? {};
  const years = andList(short.map((s) => `${s.from_year} to ${s.to_year}`));
  const shortfall = typeof pf?.shortfall_kw === "number" ? pf.shortfall_kw : n(worst, "shortfall_kw");
  const held =
    pf?.imposed === true
      ? "The floor was imposed on this sizing and is still not met."
      : "The quick sizing holds this floor; MicroGridsPy's sizing is only checked against it, so in those years this plant may not carry its night-time peak.";
  return {
    status,
    head: "Power check failed",
    body:
      `MicroGridsPy's plant falls ${kw1(shortfall)} kW short of the power floor in years ${years}. ` +
      `Its battery inverter and generators carry ${kw1(n(worst, "firm_kw"))} kW against a floor of ${kw1(n(worst, "floor_kw"))} kW, ` +
      `the largest night-time load of year ${String(worst.floor_year ?? "–")}. ${held}`,
    shortfallKw: shortfall,
  };
}

// the verdict's figures in the order the pages show them: [key, label, unit, digits, path]
export const FIGURES: [string, string, string, number, string[]][] = [
  ["npc_usd", "Net present cost", "USD", 0, ["supply", "npc_usd"]],
  ["lifetime_cost_usd", "Lifetime cost", "USD", 0, ["lifetime_cost_usd"]],
  ["gap_per_connection_usd", "Capital gap per connection", "USD", 0, ["gap", "capital", "per_connection_usd"]],
  ["cost_reflective_usd_kwh", "Cost-reflective tariff", "USD/kWh", 3, ["cost_reflective_usd_kwh"]],
  ["pv_kwp", "PV", "kWp", 1, ["supply", "pv_kwp"]],
  ["battery_kwh", "Battery, usable", "kWh", 1, ["supply", "battery_kwh"]],
  ["genset_kw", "Generator", "kW", 1, ["supply", "genset_kw"]],
  ["capex_usd", "Capital cost", "USD", 0, ["costs", "capex_usd"]],
  ["lcoe_usd_kwh", "Generation cost", "USD/kWh", 3, ["supply", "lcoe_usd_kwh"]],
];

export const PENDING = "preview sizing, MicroGridsPy pending";
export const OFF = "preview sizing, MicroGridsPy off for this batch run";

function at(o: unknown, ...path: string[]): unknown {
  let x: unknown = o;
  for (const k of path) x = x && typeof x === "object" ? (x as Rec)[k] : undefined;
  return x;
}

function num(o: unknown, ...path: string[]): number | null {
  const x = at(o, ...path);
  return typeof x === "number" && Number.isFinite(x) ? x : null;
}

function time(s: string | null | undefined): number | null {
  if (!s) return null;
  const t = Date.parse(s);
  return Number.isFinite(t) ? t : null;
}

/** Whether the run shows the preview first: every run since the design carries its
 * engine in its parameters; a run saved before it opens unchanged. */
export function previewFirst(params: Partial<RunParams> | null | undefined): boolean {
  return !!params && "supply_engine" in params;
}

/** The loop's point the verdict stands on, as the preview sized it. */
export function verdictPoint(aff: Rec | null | undefined): Rec | null {
  const kind = at(aff, "verdict_supply", "kind");
  const p =
    kind === "fixed_point"
      ? at(aff, "fixed_point")
      : kind === "least_subsidy"
        ? at(aff, "least_subsidy", "at")
        : kind === "least_gap"
          ? at(aff, "least_gap", "at")
          : kind === "offer"
            ? at(aff, "at_offer")
            : null;
  return p && typeof p === "object" ? (p as Rec) : null;
}

function figures(point: Rec | null, engine: Engine): Figure[] {
  return FIGURES.map(([key, quantity, unit, digits, path]) => {
    const v = num(point, ...path);
    return {
      key,
      quantity,
      unit,
      digits,
      value: v,
      preview: engine === "preview" ? v : null,
      mgpy: engine === "MicroGridsPy" ? v : null,
      change: null,
      overBanner: false,
      engine,
    };
  });
}

function fromRows(rows: Rec[]): Figure[] {
  const byKey = new Map(rows.map((r) => [String(r.key), r]));
  return FIGURES.map(([key, quantity, unit, digits]) => {
    const r = byKey.get(key) ?? {};
    const mgpy = typeof r.mgpy === "number" ? r.mgpy : null;
    return {
      key,
      quantity,
      unit,
      digits,
      value: mgpy,
      preview: typeof r.preview === "number" ? r.preview : null,
      mgpy,
      change: typeof r.change === "number" ? r.change : null,
      overBanner: r.over_banner_share === true,
      engine: "MicroGridsPy" as Engine,
    };
  });
}

/** MicroGridsPy's state on the lens shown and the verdict's figures. `row` is the
 * block6_mgpy step's row under the lens, `mg` its output when it belongs to this run,
 * `aff` the loop's output; `engineRows` the rows of block 6 (the MicroGridsPy engine's
 * start). */
export function sizingOf(
  params: Partial<RunParams> | null | undefined,
  row: BlockStatus | undefined,
  mg: Rec | null | undefined,
  aff: Rec | null | undefined,
  block6Row?: BlockStatus,
): Sizing {
  const vs = (at(aff, "verdict_supply") ?? null) as Rec | null;
  const base = {
    runEngine: (params?.supply_engine === "mgpy" ? "mgpy" : "preview") as "preview" | "mgpy",
    startedAt: time(row?.started_at),
    expectedMs: typeof row?.expected_ms === "number" && Number.isFinite(row.expected_ms) ? row.expected_ms : null,
    finishedAt: time(row?.finished_at),
    durationMs: row?.duration_ms ?? null,
    reason: null as string | null,
    kind: typeof vs?.kind === "string" ? vs.kind : null,
    tariff: typeof vs?.tariff_usd_kwh === "number" ? vs.tariff_usd_kwh : null,
    on: typeof vs?.on === "string" ? vs.on : null,
    banner: false,
    statement: null as string | null,
    outcome: null,
    rerun: null,
    mgpyPoint: null,
  };
  const point = verdictPoint(aff);
  if (!previewFirst(params)) {
    return { ...base, state: "absent", engine: "preview", figures: figures(point, "preview"), note: "" };
  }
  if (params?.supply_engine === "mgpy") {
    // the loop re-run on MicroGridsPy: its sizing began with block 6 and ends with its step
    const done = row?.status === "done" || row?.status === "cached";
    const failed = row?.status === "failed" || block6Row?.status === "failed";
    const started = time(block6Row?.started_at);
    const finished = done ? time(row?.finished_at) : null;
    return {
      ...base,
      state: failed ? "failed" : done ? "engine" : "running",
      engine: "MicroGridsPy",
      startedAt: started,
      finishedAt: finished,
      durationMs: started !== null && finished !== null ? finished - started : null,
      reason: failed ? (row?.error ?? block6Row?.error ?? "a step failed") : null,
      figures: figures(point, "MicroGridsPy"),
      note: "MicroGridsPy",
      check: done ? powerCheckOf(mg) : null,
    };
  }
  if (params?.supply_engine === "preview_only") {
    return { ...base, state: "off", engine: "preview", figures: figures(point, "preview"), note: OFF };
  }
  const status = row?.status;
  if (status === undefined || status === "pending" || status === "waiting") {
    return { ...base, state: "waiting", engine: "preview", figures: figures(point, "preview"), note: PENDING };
  }
  if (status === "failed") {
    const why = row?.error ?? "the step failed";
    return { ...base, state: "failed", engine: "preview", reason: why, figures: figures(point, "preview"), note: `preview sizing, MicroGridsPy failed: ${why}` };
  }
  if (status === "running" || !mg) {
    return { ...base, state: "running", engine: "preview", figures: figures(point, "preview"), note: PENDING };
  }
  if (mg.status === "not_run") {
    const why = String(mg.message ?? "MicroGridsPy did not run");
    return { ...base, state: "not_run", engine: "preview", reason: why, figures: figures(point, "preview"), note: `preview sizing: ${why}` };
  }
  const verdict = (at(mg, "verdict") ?? {}) as Rec;
  if (mg.status === "computed" && verdict.status === "diagnostic") {
    const why = String(verdict.message ?? "MicroGridsPy's re-cost is a diagnostic only");
    return { ...base, state: "not_run", engine: "preview", reason: why, figures: figures(point, "preview"), note: `preview sizing: ${why}` };
  }
  if (mg.status !== "computed" || verdict.status !== "computed") {
    const why = String(mg.status !== "computed" ? (mg.message ?? "MicroGridsPy could not size the supply") : (verdict.message ?? "the verdict's point was not costed"));
    return { ...base, state: "failed", engine: "preview", reason: why, figures: figures(point, "preview"), note: `preview sizing, MicroGridsPy failed: ${why}` };
  }
  const o = (verdict.outcome ?? null) as Rec | null;
  return {
    ...base,
    state: "done",
    engine: "MicroGridsPy",
    figures: fromRows((verdict.rows ?? []) as Rec[]),
    banner: verdict.banner === true,
    statement: typeof verdict.statement === "string" ? verdict.statement : null,
    outcome: o
      ? { preview: String(o.preview ?? ""), mgpy: String(o.mgpy ?? ""), flips: o.flips === true, statement: String(o.statement ?? "") }
      : null,
    rerun: (verdict.rerun ?? null) as Partial<RunParams> | null,
    rerunNote: typeof verdict.rerun_note === "string" ? verdict.rerun_note : null,
    mgpyPoint: (verdict.mgpy ?? null) as Rec | null,
    note: "MicroGridsPy",
    check: powerCheckOf(mg),
  };
}

/** Seconds as the chip reads them: 42 s, 3 min 05 s. */
export function elapsed(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return "";
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${String(s % 60).padStart(2, "0")} s`;
}

/** The chip's words, with the time: running since it started, done or failed in the time
 * it took. `now` is the browser's clock in epoch ms. */
export function chipText(s: Sizing, now: number): string {
  const since = s.startedAt !== null ? now - s.startedAt : null;
  const took = s.durationMs ?? (s.startedAt !== null && s.finishedAt !== null ? s.finishedAt - s.startedAt : null);
  switch (s.state) {
    case "waiting":
      return "MicroGridsPy sizing: waiting for the verdict";
    case "running":
      return `MicroGridsPy sizing: running${since !== null ? `, ${elapsed(since)}` : ""}`;
    case "done":
      return `MicroGridsPy sizing: done${took !== null ? ` in ${elapsed(took)}` : ""}`;
    case "failed":
      return `MicroGridsPy sizing: failed${took !== null ? ` after ${elapsed(took)}` : ""}${s.reason ? `: ${s.reason}` : ""}`;
    case "not_run":
      return `MicroGridsPy sizing: not run${s.reason ? `: ${s.reason}` : ""}`;
    case "off":
      return "MicroGridsPy sizing: off for this batch run";
    case "engine":
      return `MicroGridsPy sizing: done${took !== null ? ` in ${elapsed(took)}` : ""}, the loop included`;
    default:
      return "";
  }
}


// ------------------------------------------------------------------ one sizing per page

// the files MicroGridsPy's step writes beside its output: blocks 6, 8 and 9 at the verdict's point
// on its sizing, what the pages render once it is done
export const COSTED_FILES = {
  block6: "verdict_block6.json",
  block8: "verdict_block8.json",
  block9: "verdict_block9.json",
} as const;
export const COSTED_ANNUAL = "verdict_block9_annual";

export interface Costed {
  block6: Rec;
  block8: Rec;
  block9: Rec;
}

/** Whether MicroGridsPy's output has costed the verdict's point, with its files. */
export function costedReady(mg: unknown): boolean {
  const v = at(mg, "verdict") as Rec | undefined;
  const files = (v?.files ?? []) as string[];
  return (
    at(mg, "status") === "computed" &&
    v?.status === "computed" &&
    Object.values(COSTED_FILES).every((f) => files.includes(f))
  );
}

/** The loop's output as the pages read it once MicroGridsPy is done: the loop's own facts
 * (its outcome, the verdict's tariff and kind, the ceiling, its parameters and words with
 * no cost figure) and MicroGridsPy's point where the preview's was. The preview's other
 * points, its passes and its search are the preview's alone, so they are not in it: every
 * number the page shows comes from one sizing. */
export function swapAffordability(aff: Rec, mg: Rec): Rec {
  const verdict = (at(mg, "verdict") ?? {}) as Rec;
  const point = (verdict.mgpy ?? null) as Rec | null;
  const vs = (aff.verdict_supply ?? {}) as Rec;
  const kind = String(verdict.kind ?? vs.kind ?? "");
  const on = String(verdict.on ?? vs.on ?? "");
  const t = num(verdict, "tariff_usd_kwh") ?? num(vs, "tariff_usd_kwh");
  const cr = num(point, "cost_reflective_usd_kwh");
  const lg = (aff.least_gap ?? null) as Rec | null;
  const ls = (aff.least_subsidy ?? null) as Rec | null;
  return {
    site_id: aff.site_id,
    mode: aff.mode,
    status: aff.status,
    reason: aff.reason,
    message: aff.message,
    infeasible: aff.infeasible,
    rule: aff.rule,
    verdict: aff.verdict,
    statement: aff.statement,
    parameters: aff.parameters,
    ceiling_usd_kwh: aff.ceiling_usd_kwh,
    ceiling_basis: aff.ceiling_basis,
    notes: aff.notes,
    // the run's own offer: an input of the run, not a figure of either sizing
    offer_usd_kwh: num(aff, "at_offer", "tariff_usd_kwh"),
    verdict_supply: { kind, tariff_usd_kwh: t, rule: vs.rule, on },
    at_offer: on === "run" ? point : null,
    fixed_point: kind === "fixed_point" ? point : null,
    least_gap:
      kind === "least_gap" && lg
        ? {
            tariff_usd_kwh: t,
            cost_reflective_usd_kwh: cr,
            gap_usd_kwh: cr !== null && t !== null ? cr - t : null,
            interior: lg.interior,
            searched_usd_kwh: lg.searched_usd_kwh,
            rule: lg.rule,
            at: point,
            scan: [],
          }
        : null,
    // the smallest subsidy on MicroGridsPy's sizing at the same tariff; the curve and the
    // search are the preview's, so they are not in it, and neither are the flags they give
    least_subsidy:
      kind === "least_subsidy" && ls
        ? {
            tariff_usd_kwh: t,
            // the grant per connection, the tariff shortfall beside it, as the point has them
            ...(point && "grant_per_connection_usd" in point ? { grant_per_connection_usd: num(point, "grant_per_connection_usd") } : {}),
            subsidy_pv_per_connection_usd: num(point, "subsidy_pv_per_connection_usd"),
            cost_reflective_usd_kwh: cr,
            gap_usd_kwh: cr !== null && t !== null ? cr - t : null,
            searched_usd_kwh: ls.searched_usd_kwh,
            rule: ls.rule,
            // the affordable tariff the headline stays at or below, and where the whole
            // range's smallest is: facts of the loop; its figures are the preview's
            bound_usd_kwh: ls.bound_usd_kwh ?? null,
            bound_basis: ls.bound_basis ?? null,
            // the second line's state: its step lands after the verdict
            range: ls.range ?? null,
            range_message: ls.range_message ?? null,
            unbounded: ls.unbounded
              ? {
                  tariff_usd_kwh: (ls.unbounded as Rec).tariff_usd_kwh,
                  where: (ls.unbounded as Rec).where,
                  end: (ls.unbounded as Rec).end,
                }
              : null,
            at: point,
            curve: [],
            minima: [],
            scan: [],
          }
        : null,
    at_affordable: null,
    passes: [],
    // how many passes the loop ran (a fact of the loop, not a figure of a sizing)
    pass_count: ((aff.passes ?? []) as unknown[]).length,
    bracket: null,
    // MicroGridsPy's outcome at the verdict's tariff: whether price and uptake meet on its
    // sizing, and whether that turns the loop's
    mgpy_outcome: verdict.outcome ?? null,
    engine: "MicroGridsPy",
  };
}

/** Where price and uptake never meet, the words with no figure, the twin of
 * `gisele.api.affordability.least_subsidy_headline`: why no tariff covers cost, by where
 * the subsidy is smallest. */
export function leastSubsidyHeadline(where: string): string {
  if (where === "priced_out") return "No tariff covers cost before households are priced out.";
  if (where === "ceiling") return "No tariff up to the top of block 3's curve covers cost.";
  return "No tariff covers cost: use falls faster than tariff rises.";
}

/** The loop's output with its second line merged in from `affordability_range`, the twin of
 * `gisele.api.affordability.with_range`: the whole range's smallest (`least_subsidy.unbounded`,
 * `statement.unbounded`) and the curve's and scan's points above the bound, and the words with no
 * figure (`verdict`) naming where the whole range's smallest sits. `least_subsidy.range` says
 * `pending` until the step lands, then `done`, `none` or `failed` (`status` is the step's row);
 * the verdict reads as finished in every case. */
export function withRange(aff: Rec, rng: Rec | null | undefined, status?: string | null): Rec {
  const ls = (aff.least_subsidy ?? null) as Rec | null;
  if (!ls || ls.range === undefined || ls.range === null) return aff;
  const got = rng ? String(rng.status ?? "") : "";
  if (got !== "computed") {
    const state = status === "failed" || got === "failed" ? "failed" : got === "none" ? "none" : "pending";
    return { ...aff, least_subsidy: { ...ls, range: state, range_message: rng?.message ?? null } };
  }
  const tariff = (r: unknown): number => Number((r as Rec).tariff_usd_kwh);
  const curve = [...((ls.curve ?? []) as Rec[]), ...(((rng as Rec).curve ?? []) as Rec[])].sort(
    (a, b) => tariff(a) - tariff(b),
  );
  const st = (aff.statement ?? null) as Rec | null;
  // the headline's step can only say why no tariff covers cost; the whole range's step
  // knows where its smallest sits (an output from before `where` has it in `unbounded`)
  const where = (rng as Rec).where ?? ((rng as Rec).unbounded as Rec | null | undefined)?.where;
  const words = where ? { verdict: leastSubsidyHeadline(String(where)) } : {};
  return {
    ...aff,
    ...words,
    least_subsidy: {
      ...ls,
      range: "done",
      unbounded: (rng as Rec).unbounded ?? null,
      curve,
      scan: [...((ls.scan ?? []) as Rec[]), ...(((rng as Rec).scan ?? []) as Rec[])],
    },
    statement: st ? { ...st, unbounded: (rng as Rec).statement ?? null } : st,
  };
}

/** The pages' outputs under a lens once MicroGridsPy's re-cost of the verdict's point has landed:
 * its blocks 6, 8 and 9 in place of the preview's, and the loop's facts with its point (one sizing
 * per page). Without it, the outputs as they are. */
export function swapBlocks<T extends Record<string, unknown>>(blocks: T, costed: Costed | null): T {
  const mg = blocks.block6_mgpy as Rec | undefined;
  if (!costed || !mg) return blocks;
  const aff = blocks.affordability as Rec | undefined;
  return {
    ...blocks,
    block6: costed.block6,
    block8: costed.block8,
    block9: costed.block9,
    affordability: aff ? swapAffordability(aff, mg) : aff,
  };
}
