import { useEffect, useRef, useState } from "react";
import type { TourBridge } from "./bridge";
import { readProgress, takeStartIntent } from "./state";

const START = "gisele:start-tour";
const linkIntent = typeof window !== "undefined" && takeStartIntent();
export function TourButton({ replay = false, top = false }: { replay?: boolean; top?: boolean }) {
  // the top bar's copy (always in sight near the top, on every page and in every frame) carries
  // no tour hook, so the tour's first step still points at Home's own button
  if (top) {
    return <button type="button" className="btn tour-top" data-testid="tour-top" onClick={() => window.dispatchEvent(new Event(START))}>
      Take the tour
    </button>;
  }
  return <button type="button" data-tour={replay ? "replay" : "start"} onClick={() => window.dispatchEvent(new Event(START))}>
    {replay ? "Replay the tour" : "Take the tour"}
  </button>;
}

/** No Driver.js, stylesheet or step list enters the normal page's bundle. */
export function TourLauncher({ bridge, ready }: { bridge: TourBridge; ready: boolean }) {
  const latest = useRef(bridge);
  latest.current = bridge;
  const tried = useRef(false);
  const running = useRef(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!ready) return;
    let disposed = false;
    let stop: (() => void) | undefined;
    const start = async (automatic = false, resume = false) => {
      if (running.current) return;
      running.current = true;
      setError(null);
      try {
        const { startTour } = await import("./runner");
        if (disposed) return;
        const end = await startTour(latest.current, { automatic, resume, onEnd: () => { running.current = false; } });
        if (disposed) end();
        else stop = end;
      } catch {
        running.current = false;
        setError("The reference study could not be opened. You can try the tour again from Home.");
      }
    };
    const manual = () => { void start(); };
    window.addEventListener(START, manual);
    // The deferred start survives React's development-mode effect cleanup/replay.
    queueMicrotask(() => {
      if (disposed || tried.current) return;
      tried.current = true;
      // the tour starts only when asked (never on its own, only from "Take the tour"): the button,
      // a shared link that asks for it (?tour=1), or a tour this tab was already taking when it
      // reloaded
      if (readProgress()) void start(false, true);
      else if (linkIntent) void start(false);
    });
    return () => {
      disposed = true;
      window.removeEventListener(START, manual);
      stop?.();
    };
  }, [ready]);
  return error ? <div className="tour-error" role="alert">{error} <button onClick={() => setError(null)}>Close</button></div> : null;
}
