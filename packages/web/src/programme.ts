// Portfolio's Programme: a view over two figures every batch row already stores on the planner's
// lens, the subsidy per connection at the site's own affordable tariff (present value over the
// project's life) and the connections at that tariff. The finished sites sorted by that subsidy
// make a supply curve, and a budget or a target reads off it. Exact allocation is opt-in. No model
// runs here; the allocation functions read stored figures.

import { num } from "./batch";
import { rowFigure } from "./grant";
import type { BatchRow } from "./types";

// the lens the programme reads: public money (the board's "lens: planner")
export const PROGRAMME_LENS = "planner";

/** One site on the curve: its need per connection, its connections, and where it sits. Connections
 * are whole: the stored figure is block 3's P50 over the draws, which over an even number of draws
 * can end in .5, and it counts here rounded half up, as it shows. The site's
 * need stays the stored one, its subsidy per connection times the stored connections, signed. What
 * the programme pays it is that need where it is positive, and nothing where it is not: a site
 * whose need is negative is paid zero and its surplus is reported beside it, never used to fund
 * other sites. The curve's heights per connection stay signed. */
export interface Step {
  n: number;
  name: string;
  runId: string | null;
  subsidy: number; // USD per connection at the site's affordable tariff, present value
  connections: number; // at that tariff, year 5, whole
  stored: number; // the connections as stored (a P50, can end in .5)
  need: number; // subsidy x the stored connections, the site's whole need, signed
  paid: number; // what the programme pays it: its need where positive, else 0
  surplus: number; // minus its need where negative, else 0: kept by the site, funds no other
  from: number; // connections of the cheaper sites before it
  to: number; // from + its own
  cumNeed: number; // the signed need of it and every cheaper site, for the record
  cumPaid: number; // what it and every cheaper site are paid
}

/** What a programme asks: a budget in USD, or a number of connections. */
export type Ask = { kind: "budget"; usd: number } | { kind: "target"; connections: number };

/** How it pays: each site its own need, or one grant per connection that every funded
 * site clears. */
export type Grant = "need" | "flat";

/** Prefixes remain the default; exact pays whole sites their own need. */
export type AllocationPolicy = "prefix" | "exact";

/** What the ask buys on the curve. */
export interface ReadOff {
  funded: Step[]; // the sites inside, cheapest first
  next: Step | null; // the first site outside
  all: boolean; // every site of the curve inside
  connections: number;
  paid: number; // each funded site paid its own need, none to a site whose need is negative
  surplus: number; // the funded sites' surplus, beside what is paid, never spent on another site
  flat: number | null; // one grant per connection that every funded site clears: the last one's need, at least 0
  flatTotal: number | null; // that grant on every funded connection
  left: number | null; // a budget's money not spent, the way it pays
}

/** The batch's finished sites with both figures, cheapest per connection first. */
export function curve(rows: BatchRow[]): Step[] {
  const sites = rows
    .filter((r) => r.status === "done")
    .map((r) => ({
      n: r.n,
      name: r.name ?? `site ${r.n}`,
      runId: typeof r.run_id === "string" ? r.run_id : null,
      // the grant per connection; a row computed before it, its tariff shortfall
      subsidy: rowFigure(r, PROGRAMME_LENS),
      stored: num(r, `connections_at_affordable@${PROGRAMME_LENS}`),
    }))
    .filter(
      (s): s is { n: number; name: string; runId: string | null; subsidy: number; stored: number } =>
        s.subsidy !== null && s.stored !== null,
    )
    .sort((a, b) => a.subsidy - b.subsidy || a.n - b.n);
  let to = 0;
  let cumNeed = 0;
  let cumPaid = 0;
  return sites.map((s) => {
    const need = s.subsidy * s.stored;
    const paid = Math.max(need, 0);
    const connections = whole(s.stored);
    const step = {
      ...s,
      connections,
      need,
      paid,
      surplus: Math.max(-need, 0),
      from: to,
      to: to + connections,
      cumNeed: cumNeed + need,
      cumPaid: cumPaid + paid,
    };
    to = step.to;
    cumNeed = step.cumNeed;
    cumPaid = step.cumPaid;
    return step;
  });
}

/** The sites a budget or a target takes, in order along the curve. A budget takes each site while
 * the total still fits and stops at the first that does not: each site paid its own need (none
 * where it is negative), or, with one flat grant, every connection so far paid the last site's
 * need. A target takes sites until their connections reach it. The exact budget policy instead
 * chooses a whole-site set maximising connections, paying each site its own need. A surplus never
 * lowers what the others cost. */
export function readOff(steps: Step[], ask: Ask, grant: Grant = "need", allocationPolicy: AllocationPolicy = "prefix"): ReadOff {
  if (allocationPolicy === "exact" && ask.kind === "budget") return exactBudget(steps, ask.usd);
  // a flat grant pays every funded connection but a surplus site's, which is paid nothing:
  // those sites are the cheapest, so they all sit before the first site that is paid
  const unpaid = steps.filter((s) => s.paid === 0).reduce((sum, s) => sum + s.connections, 0);
  const cost = (s: Step) => (grant === "need" ? s.cumPaid : flatOf(s) * Math.max(s.to - unpaid, 0));
  const inside =
    ask.kind === "budget"
      ? steps.findIndex((s) => cost(s) > ask.usd)
      : (() => {
          const i = steps.findIndex((s) => s.to >= ask.connections);
          return i < 0 ? -1 : i + 1;
        })();
  const k = inside < 0 ? steps.length : inside;
  const funded = steps.slice(0, k);
  const last = funded[funded.length - 1];
  const connections = last?.to ?? 0;
  const paid = last?.cumPaid ?? 0;
  const flatTotal = last ? flatOf(last) * paidConnections(funded) : null;
  return {
    funded,
    next: steps[k] ?? null,
    all: steps.length > 0 && k === steps.length,
    connections,
    paid,
    surplus: surplusOf(funded),
    flat: last ? flatOf(last) : null,
    flatTotal,
    left: ask.kind === "budget" ? ask.usd - (grant === "need" ? paid : (flatTotal ?? 0)) : null,
  };
}

/** What the whole curve costs, the way it pays: the default budget the Programme opens on. */
export function wholeCost(steps: Step[], grant: Grant = "need"): number {
  const last = steps[steps.length - 1];
  if (!last) return 0;
  return grant === "need" ? last.cumPaid : flatOf(last) * paidConnections(steps);
}

/** One flat grant per connection, the site's need per connection: never below zero, since a site
 * with a surplus is paid nothing. */
function flatOf(s: Step): number {
  return Math.max(s.subsidy, 0);
}

/** The funded connections a flat grant pays: none at a site that is paid nothing. */
function paidConnections(funded: Step[]): number {
  return funded.reduce((sum, s) => sum + (s.paid > 0 ? s.connections : 0), 0);
}

/** The surplus of the funded sites, reported beside what is paid. */
function surplusOf(funded: Step[]): number {
  return funded.reduce((sum, s) => sum + s.surplus, 0);
}

/** Minimum paid need for each reachable whole connection count. Each pass reads only the previous
 * pass, so a site can be taken once. Costs stay at full precision; a site whose need is negative
 * costs nothing and lowers no other site's cost; no USD budget buckets or greedy fallback. Equal
 * connection counts take the cheaper set; equal costs keep the earlier set. */
function exactBudget(steps: Step[], budget: number): ReadOff {
  interface Choice {
    need: number;
    previous: Choice | null;
    step: Step | null;
  }
  let states = new Map<number, Choice>([[0, { need: 0, previous: null, step: null }]]);
  for (const step of steps) {
    const next = new Map(states);
    for (const [connections, state] of states) {
      const total = connections + step.connections;
      const need = state.need + step.paid;
      const current = next.get(total);
      if (!current || need < current.need) next.set(total, { need, previous: state, step });
    }
    states = next;
  }
  let connections = 0;
  let best = states.get(0)!;
  for (const [count, state] of states) {
    if (state.need <= budget && count > connections) {
      connections = count;
      best = state;
    }
  }
  const selected = new Set<Step>();
  for (let choice: Choice | null = best; choice?.step; choice = choice.previous) selected.add(choice.step);
  const funded = steps.filter((s) => selected.has(s));
  const last = funded[funded.length - 1];
  return {
    funded,
    next: null, // an optimum has no first site outside a prefix
    all: steps.length > 0 && funded.length === steps.length,
    connections,
    paid: best.need,
    surplus: surplusOf(funded),
    flat: last ? flatOf(last) : null,
    flatTotal: last ? flatOf(last) * paidConnections(funded) : null,
    left: budget - best.need,
  };
}

/** A count as a whole number, half up, as it shows (`fmtCount`). */
export function whole(v: number): number {
  return Math.floor(v + 0.5);
}

/** How many sites need no more per connection than a reference line. */
export function atOrBelow(steps: Step[], line: number): number {
  return steps.filter((s) => s.subsidy <= line).length;
}

/** A site's line in the programme's table. */
export function standing(step: Step, r: ReadOff, allocationPolicy: AllocationPolicy = "prefix"): string {
  if (allocationPolicy === "exact") return r.funded.some((s) => s.n === step.n) ? "funded" : "outside the budget";
  const last = r.funded[r.funded.length - 1];
  if (last && step.n === last.n) return "clears, sets the flat grant";
  if (r.funded.some((s) => s.n === step.n)) return "clears";
  if (r.next && step.n === r.next.n) return "first site outside";
  return "";
}

/** Money in the unit of the sum it is part of: what is left of a USD 2.00m budget reads
 * "USD 0.07m", as the budget does. */
export function usdLike(v: number, of: number): string {
  return Math.abs(of) >= 1e6 ? `USD ${(v / 1e6).toFixed(2)}m` : usdShort(v);
}

/** A sum of US dollars as the board writes a budget: "USD 1.93m" from a million up. */
export function usdShort(v: number): string {
  if (Math.abs(v) >= 1e6) return `USD ${(v / 1e6).toFixed(2)}m`;
  if (Math.abs(v) >= 1e4) return `USD ${Math.round(v / 1e3).toLocaleString("en-GB")}k`;
  return `USD ${Math.round(v).toLocaleString("en-GB")}`;
}
