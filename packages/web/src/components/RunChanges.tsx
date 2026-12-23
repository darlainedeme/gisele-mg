// The top bar's one "Run with changes" button: every edit made on a page is held, the button counts
// them, and its list says what each is, which pages they re-run and roughly how long, with each
// change removable on its own. One press starts one run with all of them.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { PAGE_DEF } from "../pagedefs";
import { estimateMs, inMinutes } from "../pending";
import { inWords, pagesOf, rerunsOf } from "../options";
import { runGraph } from "../runGraph";
import type { Study } from "../study";
import type { GraphExport } from "../types";

export function RunChanges({ study }: { study: Study }) {
  const pending = study.pending ?? [];
  const n = pending.length;
  const [open, setOpen] = useState(false);
  const [g, setG] = useState<GraphExport | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // how far the list moves right of the button's right edge so it stays 16 px inside the
  // screen on a phone, where the button sits left of the middle
  const [shift, setShift] = useState(0);
  useLayoutEffect(() => {
    if (!open || !button.current) return;
    const width = Math.min(420, window.innerWidth - 32);
    setShift(Math.max(0, 16 - (button.current.getBoundingClientRect().right - width)));
  }, [open]);
  useEffect(() => {
    runGraph()
      .then(setG)
      .catch(() => setG(null));
  }, []);
  // the list closes with nothing left in it, and on Escape or a click outside
  useEffect(() => {
    if (!n) setOpen(false);
  }, [n]);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const click = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("keydown", key);
    document.addEventListener("mousedown", click);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("mousedown", click);
    };
  }, [open]);

  const { pages, minutes } = useMemo(() => {
    const keys = pending.flatMap((c) => c.keys);
    if (!g || !keys.length) return { pages: [] as string[], minutes: null };
    const steps = rerunsOf(g, keys);
    return { pages: pagesOf(g, steps), minutes: inMinutes(estimateMs(g, steps, study.statusAll?.blocks ?? [])) };
  }, [g, pending, study.statusAll]);

  // a site fixed with no run yet: the button starts the first run, with the changes held for it
  // (the Site page's switches), and nothing opens
  if (study.firstRun) {
    const held = n ? ` (${n} ${n === 1 ? "change" : "changes"})` : "";
    return (
      <span className="runchanges">
        <button
          className="primary"
          disabled={Boolean(study.busy)}
          data-testid="run-changes"
          data-tour="run"
          title={
            n
              ? `starts the first run with ${pending.map((c) => c.label).join("; ")}`
              : "starts the first run of this study, on the defaults"
          }
          onClick={() => void study.startFirst()}
        >
          Run the study{held}
        </button>
      </span>
    );
  }
  return (
    <span className="runchanges" ref={box}>
      <button
        ref={button}
        className={n ? "primary" : ""}
        disabled={!n}
        aria-expanded={open}
        data-testid="run-changes"
        data-tour="run"
        title={n ? "what the changes are and what they re-run" : "a change made on any page waits here for one run"}
        onClick={() => setOpen(!open)}
      >
        {/* "Run (N changes)", greyed while nothing changed */}
        {n ? `Run (${n} ${n === 1 ? "change" : "changes"})` : "Run (no changes)"}
      </button>
      {open && n > 0 && (
        <div className="runchanges-box" style={{ right: -shift }} role="dialog" aria-label="Changes to run" data-testid="run-changes-list">
          <ul>
            {pending.map((c) => (
              <li key={c.id}>
                <span className="grow">
                  {c.label} <span className="note">· {PAGE_DEF[c.page]?.title ?? c.page}</span>
                </span>
                <button className="link" aria-label={`remove: ${c.label}`} onClick={() => study.unstage(c.id)}>
                  remove
                </button>
              </li>
            ))}
          </ul>
          <p className="note">
            {pages.length ? `Re-runs ${inWords(pages)}` : "Re-runs the steps these change"}
            {minutes ? `, ${minutes} on this run's times` : ""}. Every other step comes back from the cache.
          </p>
          <div className="row">
            <button
              className="primary"
              onClick={() => {
                setOpen(false);
                void study.runPending();
              }}
            >
              Run now
            </button>
            <button className="link" onClick={() => study.clearPending()}>
              discard all
            </button>
          </div>
        </div>
      )}
    </span>
  );
}
