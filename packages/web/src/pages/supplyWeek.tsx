// Supply, One week, hour by hour: who uses the energy the plant supplies (Supply: productive
// use visibly included in sizing). The server splits the first week's load into the customer
// classes the sizing read, hour by hour, beside the dispatch (`first_week_by_class`): households,
// public buildings, businesses, electric cooking and the network's losses, in kW, each meter class
// carrying the safety margin where the sizing serves one. The five series add up to the week's load
// exactly. Nothing is computed here.
//
// A sizing whose week cannot be split carries null: a run saved before the split, or the detailed
// sizing's verdict on an affordability pass's load, whose classes the run does not store. The
// chart then shows the dispatch alone, as before.

import { useEffect, useState } from "react";
import { LineChart } from "../charts/kit";
import { fmtShare } from "../components/Num";
import { at } from "./common";
import { NARROW_PX, usePanelPx } from "../panelWidth";

export interface WeekClass {
  key: "households" | "productive" | "public" | "cooking" | "losses";
  label: string;
  values: number[];
  color: string;
}

// the order the areas stack in, households at the bottom, losses on top; the colours are the
// Sizes chart's (supplyServes.tsx), so a class reads the same on both sub-pages
const CLASSES: Omit<WeekClass, "values">[] = [
  { key: "households", label: "Households", color: "--oi-blue" },
  { key: "productive", label: "Businesses (productive use)", color: "--oi-orange" },
  { key: "public", label: "Schools, health and other public buildings", color: "--oi-purple" },
  { key: "cooking", label: "Electric cooking", color: "--oi-vermillion" },
  { key: "losses", label: "Network losses", color: "--oi-grey" },
];

const sum = (xs: number[]) => xs.reduce((t, x) => t + x, 0);

/** The week's load by class, each a list of hourly kW; null where the sizing carries no split,
 * or one that is not five lists of the week's length. A class with no load all week is left out. */
export function weekByClass(b: unknown, hours: number): WeekClass[] | null {
  const split = at(b, "first_week_by_class");
  if (!split || typeof split !== "object") return null;
  const out: WeekClass[] = [];
  for (const c of CLASSES) {
    const v = (split as Record<string, unknown>)[c.key];
    if (!Array.isArray(v) || v.length !== hours || !v.every((x) => typeof x === "number" && Number.isFinite(x))) return null;
    if (v.some((x) => x !== 0)) out.push({ ...c, values: v as number[] });
  }
  return out.length > 0 ? out : null;
}

/** Businesses' share of the week's load at the meters (losses left out), as the title says it. */
export function businessShareOfWeek(classes: WeekClass[]): number | null {
  const meters = sum(classes.filter((c) => c.key !== "losses").flatMap((c) => c.values));
  const biz = classes.find((c) => c.key === "productive");
  return meters > 0 ? (biz ? sum(biz.values) : 0) / meters : null;
}

export function weekClassTitle(classes: WeekClass[]): string {
  const s = businessShareOfWeek(classes);
  return s !== null && s > 0
    ? `Who uses each hour's load in the first week: businesses take ${fmtShare(s)} of it at the meters`
    : "Who uses each hour's load in the first week";
}

type View = "supply" | "use";

// the week's axis: one label a day, "day 1" at its first hour, set from the hour it names (the
// hover keeps the hour's full name); and a drawing twice the kit's width, so the week fills the
// panel's width at the same height
const dayLabel = (i: number): string | null => (i % 24 === 0 ? `day ${i / 24 + 1}` : null);
const WEEK_W = 800;
// on a phone the panel is the screen's width: the kit's own 400 keeps the chart's height and its
// type readable there (an 800 drawing at 360 px would be 85 px high, its labels 4 px)
const WIDE = "(min-width: 700px)";

/** Whether the card is wide enough for two charts side by side: by its own width, which its
 * Narrow, Wide and Full buttons set, and by the window's where no card is measured. */
export function useWide(): boolean {
  const px = usePanelPx();
  const [wide, setWide] = useState(() => typeof window === "undefined" || !window.matchMedia || window.matchMedia(WIDE).matches);
  useEffect(() => {
    if (!window.matchMedia) return;
    const q = window.matchMedia(WIDE);
    const on = () => setWide(q.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);
  return px === null ? wide : px >= NARROW_PX;
}

/** The first week's chart: what supplies each hour (the dispatch), and where the sizing carries
 * the split, who uses it, one view at a time with a switch so the sub-page keeps one screen. */
export function WeekChart({
  x,
  dispatch,
  classes,
}: {
  x: string[];
  dispatch: { label: string; values: number[]; color: string; dashed?: boolean }[];
  classes: WeekClass[] | null;
}) {
  const [view, setView] = useState<View>("supply");
  const w = useWide() ? WEEK_W : undefined;
  const shown: View = classes ? view : "supply";
  return (
    <div data-testid="supply-week" data-view={shown}>
      {classes && (
        <span className="seg years" role="group" aria-label="The first week by" data-testid="supply-week-view">
          {(["supply", "use"] as const).map((v) => (
            <button key={v} className={v === shown ? "on" : ""} aria-pressed={v === shown} onClick={() => setView(v)}>
              {v === "supply" ? "What supplies it" : "Who uses it"}
            </button>
          ))}
        </span>
      )}
      {shown === "use" && classes ? (
        <LineChart
          key="use"
          title={weekClassTitle(classes)}
          x={x}
          unit="kW"
          area
          xLabel={dayLabel} w={w}
          series={classes.map((c) => ({ label: c.label, values: c.values, color: c.color }))}
        />
      ) : (
        <LineChart key="supply" title="Each hour of the design year's first week" x={x} unit="kW" xLabel={dayLabel} w={w} series={dispatch} />
      )}
    </div>
  );
}
