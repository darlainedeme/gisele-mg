// The progress rail: the current run's blocks as chips (queued, running, done with its time in
// seconds), fed by the run's real block timings, with one plain sentence on what is happening. It
// replaces every spinner; the map is never blocked.

import { useEffect, useState } from "react";
import type { Study } from "../study";
import type { BlockStatus } from "../types";

// the run's steps in the order they land, with the short names the chips use
export const RAIL: { block: string; label: string }[] = [
  { block: "block1", label: "context" },
  { block: "block2", label: "twin" },
  { block: "block3", label: "demand" },
  { block: "block5", label: "siting" },
  { block: "block4", label: "productive use" },
  { block: "block7_route", label: "routing" },
  { block: "grid_route", label: "grid route" },
  { block: "block7_connect", label: "cost cap" },
  { block: "block6_preview", label: "supply preview" },
  // block 7 in three steps: the search on the loads alone, the kept design in full, and the choice
  // on lifetime cost, the one step a lens switch re-runs
  { block: "block7_search", label: "network search" },
  { block: "block7_chosen", label: "kept design" },
  { block: "block7", label: "network" },
  { block: "block6", label: "supply" },
  { block: "block8", label: "costs" },
  { block: "block9", label: "business model" },
  { block: "affordability", label: "affordability loop" },
  // the verdict's second line, after the pages
  { block: "affordability_range", label: "unbounded comparison" },
  // MicroGridsPy at the verdict's tariff, block 6's reported engine
  { block: "block6_mgpy", label: "MicroGridsPy" },
];

const LABEL = Object.fromEntries(RAIL.map((r) => [r.block, r.label]));

function stateOf(b: BlockStatus | undefined): "queued" | "running" | "done" | "failed" {
  if (!b) return "queued";
  if (b.status === "done" || b.status === "cached") return "done";
  if (b.status === "running") return "running";
  if (b.status === "failed") return "failed";
  return "queued";
}

function ts(x: string | null | undefined): number | null {
  if (!x) return null;
  const t = Date.parse(x);
  return Number.isFinite(t) ? t : null;
}

export function Rail({ study }: { study: Study }) {
  const [now, setNow] = useState(Date.now());
  const run = study.status?.run;
  const running = run?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(t);
  }, [running]);

  if (!study.site) {
    return (
      <div className="rail">
        <div className="now">
          <b>Pick a site to start.</b> Draw, upload or search any polygon; the tool builds the place
          from open data and works ahead of you.
        </div>
      </div>
    );
  }
  const rows = new Map((study.status?.blocks ?? []).map((b) => [b.block, b]));
  const steps = RAIL.filter((r) => rows.has(r.block) || !study.status);
  const states = steps.map((s) => stateOf(rows.get(s.block)));
  const done = states.filter((s) => s === "done").length;
  const failed = steps.filter((_, i) => states[i] === "failed");
  const busy = steps.filter((_, i) => states[i] === "running").map((s) => s.label);
  const start = ts(run?.created_at);
  // the run's whole time, both lenses' steps (the chips show the lens on screen)
  const ends = (study.statusAll?.blocks ?? []).map((b) => ts(b.finished_at)).filter((x): x is number => x !== null);
  const elapsed = start === null ? null : ((running ? now : Math.max(start, ...ends)) - start) / 1000;
  let sentence;
  if (failed.length) {
    const first = rows.get(failed[0].block);
    sentence = (
      <>
        <b>{failed.map((f) => f.label).join(", ")} failed.</b> {first?.error ?? ""} The other pages still
        work; start the run again from the Site page.
      </>
    );
  } else if (!study.status || (running && done === 0)) {
    sentence = (
      <>
        <b>Site fixed.</b> Context and the twin compute in parallel; siting and routing start at once.
      </>
    );
  } else if (running) {
    sentence = (
      <>
        <b>Working ahead of you.</b> {done} of {steps.length} steps ready
        {busy.length ? `; ${busy.join(", ")} running` : ""}. You can keep reading.
      </>
    );
  } else {
    const cached = (study.statusAll?.blocks ?? []).every((b) => b.status === "cached");
    sentence = (
      <>
        <b>All pages ready.</b>{" "}
        {cached
          ? "Every block came from the cache, so opening this study again is instant."
          : "Cached, so opening this study again is instant."}
      </>
    );
  }
  const oneLens =
    study.lenses.length === 1 ? (
      <span className="note" data-testid="one-lens">
        {" "}
        Saved before both lenses were in every run: it shows the {study.lenses[0]} lens only; run it again to
        compute both.
      </span>
    ) : null;
  return (
    <div className="rail" data-testid="rail">
      <div className="now">
        {sentence}
        {oneLens}
      </div>
      <div className="t num">{elapsed === null ? "" : `${elapsed.toFixed(1)} s`}</div>
      <div className="steps">
        {steps.map((s, i) => {
          const b = rows.get(s.block);
          const st = states[i];
          const secs = b?.duration_ms !== null && b?.duration_ms !== undefined ? b.duration_ms / 1000 : null;
          return (
            <span
              key={s.block}
              className={`chipstep ${st}`}
              title={b ? `${LABEL[s.block] ?? s.block}: ${b.status}${b.error ? ` (${b.error})` : ""}` : "queued"}
            >
              <span className="dot" />
              {s.label}
              {st === "done" && secs !== null && (
                <span className="num">{b?.status === "cached" ? "cached" : `${secs.toFixed(1)}s`}</span>
              )}
            </span>
          );
        })}
      </div>
    </div>
  );
}
