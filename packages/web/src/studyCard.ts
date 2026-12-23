// A study's card on Home: the last run's state and its headline number, with no verdict colour,
// since no rule sorts a study into the board's three colours today. The headline is the business
// model's first column on the planner's lens: the subsidy per connection at the site's own
// affordable tariff, present value, from the affordability step as stored (before MicroGridsPy's
// swap). It is the figure Portfolio ranks a batch on, read the same way
// (`portfolio.at_affordable`), so a study and a batch site read alike. It is also the figure
// Summary prints for the run's planner view: Summary reads the grant at the affordable tariff from
// the same stored step (`lensView(...).unswapped`), never from MicroGridsPy's re-cost, so the two
// agree (`cardSummary.test.ts` holds them together on every recorded run). The buildings are block
// 2's count.

import { api } from "./api";
import { fmt } from "./components/Num";
import { SHORTFALL_LABEL_CAP, headlineFigure, perConnection } from "./grant";
import { at, num } from "./pages/common";
import type { Study } from "./types";

export const CORRECTIONS = {
  at: "2026-10-14T19:54:50Z",
  label: "computed by an earlier version",
  title:
    "Computed by an earlier version of the tool. Its stored figures are kept as they were; a new run of the site computes them again.",
};

/** Whether a run started before the corrections, so on the code before them. */
export function beforeCorrections(createdAt: string | null | undefined): boolean {
  if (!createdAt) return false;
  const t = Date.parse(createdAt);
  return Number.isFinite(t) && t < Date.parse(CORRECTIONS.at);
}

/** A run's start and the engine it ran on, from its row. */
export interface RunInfo {
  createdAt: string | null;
  sha: string | null;
}

const infos = new Map<string, Promise<RunInfo>>();

/** A run's date and engine sha, read once per run. */
export function runInfo(runId: string): Promise<RunInfo> {
  let p = infos.get(runId);
  if (!p) {
    p = api
      .run(runId)
      .then((r) => ({ createdAt: r.run.created_at ?? null, sha: r.run.git_sha ?? null }))
      .catch(() => ({ createdAt: null, sha: null }));
    infos.set(runId, p);
  }
  return p;
}

/** When a run started, from its id (r_20261006031701_…), before its row is read. */
export function runIdDate(runId: string | null | undefined): string | null {
  const m = /^r_(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})_/.exec(runId ?? "");
  return m ? `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:${m[6]}Z` : null;
}

export function runText(info: RunInfo | undefined, createdAt?: string | null, bare = false): string {
  const at = info?.createdAt ?? createdAt ?? null;
  const when = at ? new Date(at).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : null;
  const sha = info?.sha ? `${bare ? "" : "engine "}${info.sha.slice(0, 7)}` : null;
  return [when, sha].filter(Boolean).join(" · ");
}

export interface CardHead {
  buildings: number | null;
  // the grant per connection, USD, present value, planner lens; on a run computed before the grant
  // headline the present value of the tariff shortfall on billed sales (`beforeGrant`)
  subsidy: number | null;
  beforeGrant?: boolean;
  tariff: number | null; // the affordable tariff, USD/kWh
  connections: number | null; // at that tariff, year 5
}

/** A card's figures from the run's stored affordability step and block 2. */
export function headOf(aff: unknown, b2: unknown): CardHead {
  const pc = perConnection(at(aff, "at_affordable"));
  return {
    buildings: num(b2, "summary", "buildings"),
    subsidy: headlineFigure(pc),
    beforeGrant: pc.beforeGrant,
    tariff: num(aff, "at_affordable", "tariff_usd_kwh"),
    connections: num(aff, "at_affordable", "connections_year5"),
  };
}

// a run's stored outputs do not change once it is done: read each card's once
const heads = new Map<string, Promise<CardHead>>();

/** A finished run's card figures. The planner's branch, or the plain step of a run saved
 * before the lenses had branches, as the batch's table reads them. */
export function cardHead(runId: string): Promise<CardHead> {
  let p = heads.get(runId);
  if (!p) {
    const aff = api.block(runId, "affordability@planner").catch(() => api.block(runId, "affordability").catch(() => null));
    const b2 = api.block(runId, "block2").catch(() => null);
    p = Promise.all([aff, b2]).then(([a, b]) => headOf(a, b));
    heads.set(runId, p);
  }
  return p;
}

/** A card's headline: the grant per connection at the affordable tariff, planner lens; a run
 * computed before the grant headline says its tariff shortfall under its label. */
export function headline(h: CardHead | undefined): string | null {
  if (!h) return null;
  if (h.subsidy === null) return "No figure at the affordable tariff stored with this run";
  if (h.beforeGrant)
    return `${SHORTFALL_LABEL_CAP}: USD ${fmt(h.subsidy)} per connection at the affordable tariff (computed before the grant headline; a new run gives the grant)`;
  return h.subsidy > 0
    ? `Needs a grant of USD ${fmt(h.subsidy)} per connection at the affordable tariff`
    : "Needs no grant at the affordable tariff";
}

export function stateText(r: Study, info?: RunInfo): string {
  if (!r.last_run) return "no run yet";
  const runs = `${r.run_count} ${r.run_count === 1 ? "run" : "runs"}`;
  const when = r.last_run_at ? new Date(r.last_run_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : null;
  const sha = info?.sha ? ` · engine ${info.sha.slice(0, 7)}` : "";
  return `${runs} · last ${when ? `on ${when}, ` : ""}${r.last_status ?? "state unknown"}${sha}`;
}
