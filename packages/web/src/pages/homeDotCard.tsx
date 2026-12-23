// A study's card from its dot on Home's map: selecting a dot, by
// a click or from the map key's picker, opens a short card with the study's name, place, run date
// and status, its headline with its tag, and Open study, which opens Summary. The figure is the
// study cards' own (`studyCard.cardHead`), so a dot and its card in the list never say two things.
//
// Its states: a finished run with its headline; a run still computing (Study in progress, and
// Open progress to that same run); a failed run; a finished run with no figure stored (Result
// unavailable, never a zero); a study with no run yet. While the headline loads, the name,
// place, date and Open study show already (slow connection).

import { useEffect, useRef, useState } from "react";
import { TagChip } from "../components/Num";
import { headline, runIdDate, type CardHead, type RunInfo } from "../studyCard";
import type { Study } from "../types";

// the width under which the page sits below the map (styles.css, 860 px): the card then goes
// at the top of the page, under the map, as the design puts it on a phone
export const NARROW = "(max-width: 860px)";

/** Whether the page sits below the map. */
export function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => typeof window !== "undefined" && Boolean(window.matchMedia?.(NARROW).matches));
  useEffect(() => {
    if (!window.matchMedia) return;
    const q = window.matchMedia(NARROW);
    const on = () => setNarrow(q.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);
  return narrow;
}

export type DotState = "done" | "running" | "failed" | "none";

/** The study's last run as the card states it. */
export function dotState(r: Study): DotState {
  if (!r.last_run) return "none";
  if (r.last_status === "done") return "done";
  if (r.last_status === "failed" || r.last_status === "stopped" || r.last_status === "cancelled") return "failed";
  return "running";
}

/** "21 Nov 2026": the run's own date (its row, else its id), never the site's. */
export function runDate(r: Study, info?: RunInfo): string | null {
  const at = info?.createdAt ?? runIdDate(r.last_run) ?? r.last_run_at;
  if (!at) return null;
  const d = new Date(at);
  return Number.isFinite(d.getTime()) ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : null;
}

/** The card's lines below its title, in reading order: place, run, and the finding. */
export function dotLines(r: Study, info: RunInfo | undefined, head: CardHead | undefined): { place: string; run: string; finding: string | null } {
  const place = [r.admin2, r.admin1, r.iso3].filter(Boolean).join(", ") || "Place not named";
  const date = runDate(r, info);
  const state = dotState(r);
  const run =
    state === "none"
      ? "No run yet"
      : state === "running"
        ? `Study in progress${date ? `, started ${date}` : ""}`
        : state === "failed"
          ? `The run of ${date ?? "an unknown date"} stopped before it finished`
          : `Run of ${date ?? "an unknown date"}, finished`;
  let finding: string | null = null;
  if (state === "done") {
    if (!head) finding = "Reading the headline…";
    else if (head.subsidy === null) finding = "Result unavailable: no figure at the affordable tariff is stored with this run";
    else finding = headline(head);
  }
  return { place, run, finding };
}

export function DotCard({
  study: r,
  title,
  info,
  head,
  open,
  close,
}: {
  study: Study;
  title: string;
  info?: RunInfo;
  head?: CardHead;
  open: (runId: string) => void;
  close: () => void;
}) {
  const box = useRef<HTMLElement | null>(null);
  // the card takes the focus as it opens, so a keyboard reader is in it, and Escape closes it
  useEffect(() => {
    box.current?.focus();
  }, [r.site_id]);
  const { place, run, finding } = dotLines(r, info, head);
  const state = dotState(r);
  const action = state === "running" ? "Open progress" : state === "none" ? null : "Open study";
  return (
    <section
      ref={box}
      className="dotcard"
      role="dialog"
      aria-label={`${title}: the study's card`}
      tabIndex={-1}
      data-testid="dot-card"
      data-site={r.site_id}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          close();
        }
      }}
    >
      <div className="dotcard-head">
        <h3 data-user-text>{title}</h3>
        <button className="link" aria-label="Close the study's card" title="close (Escape)" onClick={close}>
          ×
        </button>
      </div>
      <p className="note">{place}</p>
      <p className="note" data-testid="dot-card-run">
        {run}
      </p>
      {finding && (
        <p className="head" data-testid="dot-card-headline">
          {finding} {head?.subsidy != null && <TagChip tag="default" />}
        </p>
      )}
      {state === "none" && <p className="note">Open it from the saved studies to run it.</p>}
      {action && r.last_run && (
        <div className="row">
          <button className="primary" data-run={r.last_run} data-testid="dot-card-open" onClick={() => open(r.last_run as string)}>
            {action}
          </button>
        </div>
      )}
    </section>
  );
}
