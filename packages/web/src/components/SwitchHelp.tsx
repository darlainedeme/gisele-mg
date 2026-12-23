// What the top bar's two switches mean: an info button beside low, central and high and beside
// planner and investor, each opening three sentences, what it changes, which numbers move and which
// to use when. The lens's three are the own line. The bundles' facts are block 3's: each sets the
// monthly budget households can spend and how fast each connection's use grows.

import { useEffect, useId, useRef, useState } from "react";

export const SCENARIO_HELP = [
  "Low, central and high are three sets of demand assumptions: how much a household can spend on electricity each month, and how fast each connection's use grows (not at all, 8% or 20% a year).",
  "They move who connects and how much they use, and from there the size of the system, its cost, the tariff and the subsidy.",
  "Read central first. Low and high show how far the answer moves if households spend less or more than the evidence suggests. The switch shows the cases this run computed; Study options runs another.",
];

export const LENS_HELP = [
  "The planner asks what it costs to serve everyone.",
  "The investor asks which customers are cost-effective to serve.",
  "The gap between the two networks is the part of the village that needs public money.",
];

// what the lens changes in the run, after the three sentences
export const LENS_MECHANICS =
  "The planner discounts at the country's social rate with a public operator; the investor at the cost of capital with a private developer, and leaves out customers too costly to reach. Both are in every run, so switching recomputes nothing.";

/** An "i" button that opens its sentences under it, closed by Escape or a click elsewhere. */
export function SwitchHelp({ label, lines, extra }: { label: string; lines: string[]; extra?: string }) {
  const [open, setOpen] = useState(false);
  // where the box opens: under the button, kept inside the window's 16 px gutters
  const [at, setAt] = useState<{ left: number; top: number; width: number } | null>(null);
  const box = useRef<HTMLSpanElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <span className="switchhelp" ref={box}>
      <button
        className="info"
        aria-label={label}
        aria-expanded={open}
        aria-controls={id}
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const width = Math.min(340, window.innerWidth - 32);
          setAt({ left: Math.max(16, Math.min(r.left, window.innerWidth - width - 16)), top: r.bottom + 6, width });
          setOpen((o) => !o);
        }}
        data-testid="switch-help"
      >
        i
      </button>
      {open && (
        <div className="switchhelp-box" id={id} role="note" style={at ?? undefined}>
          {lines.map((l) => (
            <p key={l}>{l}</p>
          ))}
          {extra && <p className="note">{extra}</p>}
        </div>
      )}
    </span>
  );
}
