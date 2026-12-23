// Helpers the pages share: reading a path out of a block output, a block's wait or failure (never
// an endless spinner), and small formatters.

import type { ReactNode } from "react";
import { FINISHED } from "../lens";
import type { Study, BlockName } from "../study";
import type { Band, Value } from "../types";
import { fmt } from "../components/Num";
import { Callout } from "../components/ui";
import { HOW_PV, PLACED, pvMark } from "../pvMark";

export type Path = (string | number)[];
export type Rec = Record<string, unknown>;

export function at(o: unknown, ...path: Path): unknown {
  let cur: unknown = o;
  for (const k of path) {
    if (cur === null || cur === undefined || typeof cur !== "object") return undefined;
    cur = (cur as Record<string | number, unknown>)[k];
  }
  return cur;
}

export function val(o: unknown, ...path: Path): Value<unknown> | undefined {
  const v = at(o, ...path);
  return v && typeof v === "object" && "status" in (v as object) ? (v as Value<unknown>) : undefined;
}

/** A number at the path: a Value's value, a Band's P50, or the number itself. */
export function num(o: unknown, ...path: Path): number | null {
  const v = at(o, ...path);
  if (typeof v === "number") return v;
  if (v && typeof v === "object") {
    const r = v as Rec;
    if (typeof r.value === "number") return r.value;
    if (typeof r.p50 === "number") return r.p50;
  }
  return null;
}

export function str(o: unknown, ...path: Path): string | null {
  const v = at(o, ...path);
  if (typeof v === "string") return v;
  if (v && typeof v === "object" && typeof (v as Rec).value === "string") return (v as Rec).value as string;
  return null;
}

export function band(o: unknown, ...path: Path): Band | null {
  const v = at(o, ...path);
  if (v && typeof v === "object" && "p50" in (v as object)) return v as Band;
  if (v && typeof v === "object" && (v as Rec).band) return (v as Rec).band as Band;
  return null;
}

export const usd = (x: number | null | undefined, digits?: number) =>
  x === null || x === undefined || !Number.isFinite(x) ? "–" : `USD ${fmt(x, digits)}`;

export const pct = (x: number | null | undefined, digits = 0) =>
  x === null || x === undefined || !Number.isFinite(x) ? "–" : `${fmt(x * 100, digits)}%`;

/** Sentences from a record's text parts, leaving out the parts it does not carry, so a
 * missing part never prints a stray full stop (". . MicroGridsPy sized these gensets"),
 * each part starting with a capital, as a sentence does. */
export function sentences(...parts: unknown[]): string {
  const kept = parts
    .map((p) => (typeof p === "string" ? p.trim().replace(/\.+$/, "") : ""))
    .filter((p) => p.length > 0)
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1));
  return kept.length > 0 ? `${kept.join(". ")}.` : "";
}

/** Where a run put the power house: block 5's pick step. A run saved before that step has none, so
 * it keeps its original plot, never re-picked: block 5's chosen plot, or the plot or point that
 * run pinned, as its own pages read them. */
export interface PowerHouse {
  fromPick: boolean;
  how: string | null;
  plot: Rec | null;
  root: Rec | null;
  land: Rec | null;
  rank: number | null;
  points: string; // the map layer with the power house and the load centre
}

export function powerHouse(study: Study): PowerHouse {
  const b5 = study.blocks.block5 as Rec | undefined;
  const params = study.status?.run.params;
  // a pick counts only when this run has the step (a stale one from another run does not)
  const hasPick = Boolean(study.status?.blocks.some((x) => x.block === "block5_pick"));
  const pk = hasPick ? (study.blocks.block5_pick as Rec | undefined) : undefined;
  if (pk) {
    const plot = (at(pk, "chosen") ?? null) as Rec | null;
    return {
      fromPick: true,
      how: str(pk, "how"),
      plot,
      root: (at(pk, "root") ?? null) as Rec | null,
      land: (at(pk, "land_status") ?? null) as Rec | null,
      rank: plot ? num(plot, "rank") : null,
      points: "block5_pick/points",
    };
  }
  const cands = (at(b5, "candidates") ?? []) as Rec[];
  const pinned = params?.root_point ? undefined : cands.find((c) => Number(c.rank) === params?.plot_rank);
  if (params?.root_point) {
    const [lon, lat] = params.root_point;
    const pv = pvMark(params) !== null;
    return {
      fromPick: false,
      how: pv ? HOW_PV : "placed_by_user",
      plot: null,
      root: { lon, lat, source: pv ? PLACED : "moved by the user" },
      land: null,
      rank: null,
      points: "block5/points",
    };
  }
  if (pinned) {
    return {
      fromPick: false,
      how: "picked_by_user",
      plot: pinned,
      root: { lon: pinned.lon, lat: pinned.lat, source: `proposed plot, rank ${String(pinned.rank)}` },
      land: (at(pinned, "land_status") ?? null) as Rec | null,
      rank: Number(pinned.rank),
      points: "block5/points",
    };
  }
  const plot = (at(b5, "chosen") ?? null) as Rec | null;
  return {
    fromPick: false,
    how: hasPick ? null : "saved_before_the_pick_step",
    plot,
    root: (at(b5, "root") ?? null) as Rec | null,
    land: (at(b5, "land_status") ?? null) as Rec | null,
    rank: plot ? num(plot, "rank") : null,
    points: "block5/points",
  };
}

/** Block 5's other plots: weighed after the verdict, and only when the kept design's LV run from
 * the power house passes the reach. When one saves more than the threshold, pages 5 and 8 say by
 * how much and offer the move, the same pinned rerun a drag of the power house starts; a batch run
 * moves by itself. */
export function MoveBanner({ study }: { study: Study }): ReactNode {
  const plots = study.blocks.block7_plots as Rec | undefined;
  const rec = at(plots, "recommended_plot") as Rec | null | undefined;
  if (!rec || study.status?.run.params?.batch) return null;
  const rank = String(rec.rank);
  return (
    <Callout kind="info">
      Block 5&apos;s plot {rank} would cut the network&apos;s lifetime cost by {pct(num(rec, "saves_share"), 1)} (
      {usd(num(rec, "saves_usd"), 0)}): an LV network from it costs {usd(num(rec, "lifetime_usd"), 0)} over its life
      against {usd(num(plots, "kept_lifetime_usd"), 0)} from here.{" "}
      <button onClick={() => void study.applyMove()}>Move the power house to plot {rank}</button>
    </Callout>
  );
}

/** The plot search's state in a sentence, for page 8's rows. */
export function plotSearch(study: Study): string {
  const b7 = study.blocks.block7 as Rec | undefined;
  const plots = study.blocks.block7_plots as Rec | undefined;
  const gate = (at(b7, "choice", "plot_search") ?? null) as Rec | null;
  if (!plots) {
    if (!gate) return "not recorded: a run saved before the plot search";
    if (str(gate, "status") !== "needed") return `not needed: ${str(gate, "reason") ?? "–"}`;
    return `${str(gate, "reason") ?? "needed"} (computing)`;
  }
  const status = str(plots, "status");
  if (status === "not needed") return `not needed: ${str(plots, "reason") ?? "–"}`;
  if (status === "not considered") return `not weighed: ${str(plots, "reason") ?? "–"}`;
  const n = ((at(plots, "plots") ?? []) as Rec[]).length;
  const rec = at(plots, "recommended_plot") as Rec | null | undefined;
  const weighed = `${fmt(n)} plot${n === 1 ? "" : "s"} weighed`;
  if (rec) return `${weighed}: plot ${String(rec.rank)} saves ${pct(num(rec, "saves_share"), 1)}`;
  return `${weighed}: ${str(plots, "not_moved") ?? str(plots, "kept") ?? "no other plot costs less"}`;
}

/** A block that has not landed: running, failed with its reason, or the run lost. */
export function BlockWait({ study, block, what }: { study: Study; block: BlockName; what: string }): ReactNode {
  const row = study.status?.blocks.find((b) => b.block === block);
  if (study.connection) return <div className="error">{study.connection}</div>;
  if (row?.status === "failed") {
    return (
      <div className="error">
        {what} failed: {row.error?.split("\n").slice(-2).join(" ")}{" "}
        {study.site && (
          <button className="link" onClick={() => void study.rerun({})}>
            start the run again
          </button>
        )}
      </div>
    );
  }
  if (!study.site) return <div className="note">Fix a site first.</div>;
  // a site fixed with no run yet: nothing is computing, so the page says so
  if (!study.runId && !study.status)
    return (
      <div className="note" data-testid="no-run-yet">
        Nothing has run yet. Press Run the study, in the top bar or on the Site page.
      </div>
    );
  const run = study.status?.run;
  if (!row && run && (run.status === "done" || run.status === "failed")) {
    // a run saved before this step existed: say so and offer the run again, never a page that waits
    // for ever
    return (
      <div className="callout" data-testid="step-missing">
        {what} is not in this run: it was saved on code {run.code_version}, before this step
        existed.{" "}
        <button className="link" onClick={() => void study.rerun({})}>
          start the run again with today&apos;s code
        </button>
      </div>
    );
  }
  const upstream = study.status?.blocks.find((b) => b.status === "failed");
  if (upstream) {
    return (
      <div className="error">
        {what} waits on {upstream.block}, which failed: {upstream.error?.split("\n").slice(-1)[0]}
      </div>
    );
  }
  if (row && FINISHED.has(row.status)) {
    // done, but its output is not here: never "computing"
    const why = study.loadError(block);
    if (why) {
      return (
        <div className="error" data-testid="load-failed">
          {what} is done, but the page could not load it: {why}{" "}
          <button className="link" onClick={() => study.retryBlock(block)}>
            retry
          </button>
        </div>
      );
    }
    return (
      <div className="waiting" data-testid="loading">
        {what} is done; loading it.
      </div>
    );
  }
  return (
    <div className="waiting" data-testid="waiting">
      {what} is computing ({row?.status ?? "queued"}). The page fills in the moment it lands; the map
      stays usable.
    </div>
  );
}
