// The chart kit's frame: every chart has a one-line title that states the finding, shows exact
// values on hover and on tap, has a "Download data (CSV)" link with the numbers it draws, and
// carries the same numbers as a table a screen reader reads. Colours are the Okabe-Ito palette the
// app already uses.

import { useCallback, useMemo, useRef, useState, type ReactNode, type PointerEvent as ReactPointerEvent } from "react";
import { TagChip, fmt } from "../components/Num";
import type { Tag } from "../types";
import { withoutHomeLocations } from "../stepOutputs";
import "./kit.css";

// Okabe-Ito, in the order a chart takes them, through the app's CSS variables so dark mode
// reads the same
export const PALETTE = ["--oi-blue", "--oi-orange", "--oi-green", "--oi-vermillion", "--oi-purple", "--oi-sky", "--oi-yellow", "--oi-grey"];

/** A colour token as a CSS value: "--oi-blue" is var(--oi-blue), anything else as given. */
export function paint(color: string | undefined, i: number): string {
  const c = color ?? PALETTE[i % PALETTE.length];
  return c.startsWith("--") ? `var(${c})` : c;
}

/** A value with its unit, as every tooltip and table writes it. */
export function withUnit(v: number | null, unit?: string, digits?: number): string {
  if (v === null || !Number.isFinite(v)) return "no value";
  return `${fmt(v, digits)}${unit ? ` ${unit}` : ""}`;
}

export type Cell = string | number | null;

export interface ChartData {
  // the file's name without its extension
  name: string;
  header: string[];
  rows: Cell[][];
}

/** The columns a chart's CSV may carry. A column for lat, lon, lng, latitude, longitude,
 * coordinates, geometry or centroid goes, and so does an x and y pair; every other stays. */
export function csvColumns(header: string[]): number[] {
  const key = (h: string) => h.replace(/\s*\([^)]*\)\s*$/, "").trim().toLowerCase();
  const kept = withoutHomeLocations(Object.fromEntries(header.map((h) => [key(h), 0])), "chart") as Record<string, unknown>;
  return header.flatMap((h, i) => (key(h) in kept ? [i] : []));
}

/** A CSV file's text: comma-separated, quoted where a cell needs it, one row a line, with no
 * column that locates a place. */
export function toCsv(data: ChartData): string {
  const cell = (c: Cell) => {
    if (c === null) return "";
    const s = typeof c === "number" ? String(c) : c;
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const cols = csvColumns(data.header);
  return [data.header, ...data.rows].map((r) => cols.map((i) => cell(r[i] ?? null)).join(",")).join("\n") + "\n";
}

/** A file name from a title: lower case, words joined by hyphens. */
export function fileName(name: string): string {
  return (
    name
      .toLowerCase()
      .replace(/[’']/g, "")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 60) || "chart"
  );
}

export interface Tip {
  text: string;
  x: number;
  y: number;
}

/** The handlers that show a mark's value: on hover with a pointer, on tap with a finger. */
export type Bind = (text: string) => {
  onPointerEnter: (e: ReactPointerEvent) => void;
  onPointerMove: (e: ReactPointerEvent) => void;
  onPointerLeave: (e: ReactPointerEvent) => void;
  onClick: (e: { clientX: number; clientY: number }) => void;
  "data-tip": string;
};

/** A frame around one chart. `children` draws the marks with `bind` on each. */
/** A legend's entry: its colour, and a dash where the marks are drawn dashed (an SVG
 * stroke-dasharray, as on the map's legend: a predicted or planned line). */
export interface LegendItem {
  label: string;
  color: string;
  dash?: string;
  // hatched as its marks are, beside another entry of the same colour
  hatch?: boolean;
}

export function ChartFrame({
  title,
  data,
  legend,
  note,
  tags,
  compact = false,
  children,
}: {
  title: string;
  data: ChartData;
  legend?: LegendItem[];
  note?: ReactNode;
  // the figures' tags, beside the title, where the marks themselves carry none
  tags?: Tag[];
  compact?: boolean; // the surrounding block already supplies the visible heading
  children: (bind: Bind) => ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<Tip | null>(null);
  const shown = useRef<Tip | null>(null);
  const show = useCallback((t: Tip | null) => {
    shown.current = t;
    setTip(t);
  }, []);
  const place = useCallback(
    (text: string, clientX: number, clientY: number) => {
      const r = box.current?.getBoundingClientRect();
      if (r) show({ text, x: clientX - r.left, y: clientY - r.top });
    },
    [show],
  );
  const bind = useCallback<Bind>(
    (text) => ({
      onPointerEnter: (e) => {
        if (e.pointerType === "mouse") place(text, e.clientX, e.clientY);
      },
      onPointerMove: (e) => {
        if (e.pointerType === "mouse") place(text, e.clientX, e.clientY);
      },
      onPointerLeave: (e) => {
        if (e.pointerType === "mouse") show(null);
      },
      // a tap shows the value, and a second tap on the same mark hides it
      onClick: (e) => {
        if (shown.current?.text === text) show(null);
        else place(text, e.clientX, e.clientY);
      },
      "data-tip": text,
    }),
    [place, show],
  );
  const href = useMemo(() => `data:text/csv;charset=utf-8,${encodeURIComponent(toCsv(data))}`, [data]);
  return (
    <figure className={compact ? "ck ck-compact" : "ck"} ref={box} data-testid="chart">
      <figcaption className={compact ? "ck-sr" : "ck-title"}>
        {title}
        {tags?.map((t) => (
          <span key={t}>
            {" "}
            <TagChip tag={t} />
          </span>
        ))}
      </figcaption>
      {children(bind)}
      {legend && legend.length > 1 && (
        <div className="ck-legend">
          {legend.map((l) => (
            <span key={l.label}>
              {l.dash ? (
                <svg className="ck-sw-line" width="18" height="10" aria-hidden="true">
                  <line x1="1" x2="17" y1="5" y2="5" style={{ stroke: l.color }} strokeWidth={3} strokeDasharray={l.dash} />
                </svg>
              ) : (
                <span
                  className={`ck-sw${l.hatch ? " hatch" : ""}`}
                  style={{ background: l.hatch ? `repeating-linear-gradient(135deg, ${l.color} 0 2.5px, var(--panel) 2.5px 4px)` : l.color }}
                />
              )}
              {l.label}
            </span>
          ))}
        </div>
      )}
      <div className="ck-foot">
        {note && <span className="ck-note">{note}</span>}
        <a className="ck-csv" href={href} download={`${fileName(data.name)}.csv`}>
          Download data (CSV)
        </a>
      </div>
      {tip && (
        <div className="ck-tip" role="status" style={{ left: tip.x, top: tip.y }}>
          {tip.text}
        </div>
      )}
      {/* hidden in a box of its own: a table ignores height: 1px, so on the table itself its rows
         kept their height and pushed the panel past one screen */}
      <div className="ck-sr">
        <table>
        <caption>{title}</caption>
        <thead>
          <tr>
            {data.header.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c === null ? "" : typeof c === "number" ? fmt(c) : c}</td>
              ))}
            </tr>
          ))}
        </tbody>
        </table>
      </div>
    </figure>
  );
}

/** Round axis ticks between two values. */
export function ticks(min: number, max: number, n = 4): number[] {
  if (!(max > min)) return [min];
  const raw = (max - min) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  // the slack is a sliver of a step, not an absolute 1e-9, which on a tiny range ran ticks far past
  // the top and drew them outside the chart (a site never lit: every value 0)
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

/** An axis's top where every value is the same: a unit above it, so a flat series (a site
 * never lit, all zeros) reads 0 to 1 and not five ticks labelled "0". */
export function topOf(lo: number, hi: number): number {
  return hi - lo > 1e-9 ? hi : lo + 1;
}

/** An axis tick kept short: 12k, 1.5M. */
export function short(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e6) return `${fmt(v / 1e6, a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e4) return `${fmt(v / 1e3, 0)}k`;
  return fmt(v);
}
