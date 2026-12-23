// The chart kit: one set of charts every page pass draws with. Bars and stacked bars, lines and
// stacked areas, a donut, a treemap, a Sankey, a waterfall, a small-multiple tile with its
// sparkline, and a ranked-position strip for where a place sits among others, and an age and sex
// pyramid (People's joins the kit). Each sits in the kit's frame (frame.tsx): a title that states
// the finding, values on hover and tap, the data as a CSV, and a table a screen reader reads. Plain
// SVG, coloured through the palette's CSS variables.

import { wholeGroups, wholeValue } from "./whole";
import { fmt, fmtGrouped } from "../components/Num";
import { ChartFrame, paint, short, ticks, topOf, withUnit, type Bind, type Cell } from "./frame";
import { useFitWidth } from "./fitWidth";
import { useId, type ReactNode } from "react";
import type { Tag } from "../types";

/** A chart's drawing width until its box is measured (`useFitWidth`). */
const DRAW_W = 400;

export interface Series {
  label: string;
  values: (number | null)[];
  color?: string;
  dashed?: boolean;
  // a stacked area hatched over its colour, to tell it from another of the same hue (Markets
  // in the public facilities' purple beside Health)
  hatch?: boolean;
  // bars drawn with a dark edge, to stand out from the hatched ones above them
  edge?: boolean;
}

function legendOf(series: { label: string; color?: string; hatch?: boolean }[]) {
  return series.map((s, i) => ({ label: s.label, color: paint(s.color, i), ...(s.hatch ? { hatch: true } : {}) }));
}

function fit(label: string, chars: number): string {
  return label.length > chars ? `${label.slice(0, Math.max(1, chars - 1))}…` : label;
}

// ----------------------------------------------------------------------------- bars

/** Bars by category, one series or several, side by side or stacked; horizontal by default
 * (category names read best on the left), vertical for a few short ones such as years. */
export function BarChart({
  title,
  categories,
  series,
  unit,
  stacked = false,
  vertical = false,
  digits,
  yMax,
  w: drawn = DRAW_W,
  legend: showLegend = true,
  yLabel,
}: {
  title: string;
  categories: string[];
  series: Series[];
  unit?: string;
  stacked?: boolean;
  vertical?: boolean;
  digits?: number;
  // the drawing's width in the chart's units, 400 by default: narrower for a chart in half a panel,
  // so its type keeps its size there
  w?: number;
  // the legend, left out where the categories already name each series in its colour
  legend?: boolean;
  // the axis's top, where two charts read side by side share one
  yMax?: number;
  // the value axis's unit, written over it (vertical bars)
  yLabel?: string;
}) {
  const [w, fitRef] = useFitWidth(drawn);
  // a hatched series (vertical, stacked or not): its colour lighter, the hatch over it; one
  // pattern a chart so its id is never shared
  const hatchId = `ck-bhatch-${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const data = {
    name: title,
    header: ["", ...series.map((s) => (unit ? `${s.label} (${unit})` : s.label))],
    rows: categories.map((c, i) => [c, ...series.map((s) => s.values[i] ?? null)] as Cell[]),
  };
  const val = (s: Series, i: number) => Math.max(0, s.values[i] ?? 0);
  const totals = categories.map((_, i) => series.reduce((a, s) => a + val(s, i), 0));
  const most = Math.max(1e-9, ...(stacked ? totals : series.flatMap((s) => categories.map((_, i) => val(s, i)))));
  // a share reads on 0 to 100% and paired charts share one top: a top given wins, then 100 for a
  // chart in %
  const max = yMax ?? (unit === "%" ? Math.max(100, most) : most);
  const tipOf = (c: string, s: Series, i: number) =>
    `${c}${series.length > 1 ? `, ${s.label}` : ""}: ${withUnit(s.values[i] ?? null, unit, digits)}`;
  const legend = showLegend ? legendOf(series) : undefined;
  if (vertical) {
    const h = yLabel ? 200 : 190;
    const PAD = { l: 40, r: 8, t: yLabel ? 20 : 10, b: 28 };
    const band = (w - PAD.l - PAD.r) / Math.max(categories.length, 1);
    const groups = stacked ? 1 : series.length;
    const bw = Math.max(2, (band * 0.72) / groups);
    const sy = (v: number) => h - PAD.b - (v / max) * (h - PAD.t - PAD.b);
    const every = Math.ceil(categories.length / 10);
    return (
      <ChartFrame title={title} data={data} legend={legend}>
        {(bind) => (
          <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={title}>
            {series.some((s) => s.hatch) && (
              <defs>
                <pattern id={hatchId} className="ck-bhatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <line x1="0" y1="0" x2="0" y2="5" />
                </pattern>
              </defs>
            )}
            {yLabel && (
              <text className="ck-axis" x={4} y={10}>
                {yLabel}
              </text>
            )}
            {ticks(0, max, 4).map((v) => (
              <g key={v}>
                <line className="ck-grid" x1={PAD.l} x2={w - PAD.r} y1={sy(v)} y2={sy(v)} />
                <text className="ck-tick" x={PAD.l - 5} y={sy(v) + 3} textAnchor="end">
                  {short(v)}
                </text>
              </g>
            ))}
            {categories.map((c, i) => {
              const x0 = PAD.l + i * band + (band - bw * groups) / 2;
              let acc = 0;
              return (
                <g key={`${c}${i}`}>
                  {series.map((s, k) => {
                    const v = val(s, i);
                    const y = stacked ? sy(acc + v) : sy(v);
                    const hh = stacked ? sy(acc) - sy(acc + v) : sy(0) - sy(v);
                    acc += v;
                    const mark = (
                      <rect
                        key={s.label}
                        className="ck-mark"
                        x={stacked ? x0 : x0 + k * bw}
                        y={y}
                        width={bw - 1}
                        height={Math.max(0, hh)}
                        rx={2}
                        style={{ fill: paint(s.color, k), ...(s.edge && hh > 0 ? { stroke: "var(--ink)", strokeWidth: 0.9 } : {}) }}
                        {...(s.hatch ? { fillOpacity: 0.55 } : {})}
                        {...bind(tipOf(c, s, i))}
                      />
                    );
                    if (!s.hatch || hh <= 0) return mark;
                    return [
                      mark,
                      <rect
                        key={`${s.label} hatch`}
                        x={stacked ? x0 : x0 + k * bw}
                        y={y}
                        width={bw - 1}
                        height={Math.max(0, hh)}
                        rx={2}
                        fill={`url(#${hatchId})`}
                        data-hatch=""
                        pointerEvents="none"
                      />,
                    ];
                  })}
                  {i % every === 0 && (
                    <text className="ck-tick" x={PAD.l + i * band + band / 2} y={h - 10} textAnchor="middle">
                      {fit(c, 8)}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
      </ChartFrame>
    );
  }
  const rowH = stacked || series.length === 1 ? 22 : 10 * series.length + 8;
  const h = categories.length * rowH + 4;
  const lw = Math.min(170, Math.max(70, Math.max(0, ...categories.map((c) => c.length)) * 5.8 + 10));
  const chars = Math.floor((lw - 10) / 5.8);
  const valueText = (i: number) => (stacked || series.length === 1 ? withUnit(stacked ? totals[i] : series[0].values[i] ?? null, unit, digits) : "");
  const vw = Math.min(170, Math.max(36, Math.max(0, ...categories.map((_, i) => valueText(i).length)) * 6 + 8));
  const bwMax = w - lw - vw;
  const sx = (v: number) => (v / max) * bwMax;
  return (
    <ChartFrame title={title} data={data} legend={legend}>
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={title}>
          {categories.map((c, i) => {
            const y = i * rowH + 2;
            let acc = 0;
            const sub = stacked || series.length === 1 ? rowH - 8 : 9;
            return (
              <g key={`${c}${i}`}>
                <text className="ck-label" x={0} y={y + rowH / 2 + 3}>
                  {fit(c, chars)}
                </text>
                {series.map((s, k) => {
                  const v = val(s, i);
                  const x = lw + (stacked ? sx(acc) : 0);
                  const yy = stacked || series.length === 1 ? y + 4 : y + 4 + k * 10;
                  acc += v;
                  return (
                    <rect
                      key={s.label}
                      className="ck-mark"
                      x={x}
                      y={yy}
                      width={Math.max(v > 0 ? 1.5 : 0, sx(v))}
                      height={sub}
                      rx={2}
                      style={{ fill: paint(s.color, k) }}
                      {...bind(tipOf(c, s, i))}
                    />
                  );
                })}
                <text className="ck-value" x={lw + sx(stacked ? totals[i] : Math.max(...series.map((s) => val(s, i)))) + 5} y={y + rowH / 2 + 3}>
                  {valueText(i)}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- lines

/** Which x labels a line chart prints: counted back from the last, so the last always shows, at
 * most about eight, and no two closer than a label's width (at 1440 "2025" and "2030" nearly
 * touched, where the last label was forced in beside its neighbour). `slice` is the gap between
 * two x's, in the chart's units. */
export function labelledX(n: number, slice: number, minGap = 34): (i: number) => boolean {
  const every = Math.max(1, Math.ceil(n / 8), Math.ceil(minGap / slice));
  return (i) => (n - 1 - i) % every === 0;
}

/** Which x labels print where the x's sit at their values (`xAt`): the first and the last
 * always, so the axis says where it starts and ends, and between them, counted back from the
 * last, each one at least a label's width from its neighbours. `pos` are the x's places in the
 * chart's units, left to right. */
export function labelledAt(pos: number[], minGap = 34): (i: number) => boolean {
  const keep = new Set<number>(pos.length ? [0, pos.length - 1] : []);
  let right = pos.length ? pos[pos.length - 1] : Infinity;
  for (let i = pos.length - 2; i >= 1; i--) {
    if (right - pos[i] >= minGap && pos[i] - pos[0] >= minGap) {
      keep.add(i);
      right = pos[i];
    }
  }
  return (i) => keep.has(i);
}

/** Lines over a shared x axis, or stacked areas (`area`) where the parts add up to a whole.
 * Hovering anywhere over an x shows every series's value there. */
export function LineChart({
  title,
  x,
  series,
  unit,
  area = false,
  yLabel,
  digits,
  height = 190,
  xAt,
  yMax,
  xLabel,
  w: drawn = DRAW_W,
  whole = false,
}: {
  title: string;
  x: (number | string)[];
  series: Series[];
  unit?: string;
  // a count of people: the CSV's values in whole units, never half a person (whole.ts)
  whole?: boolean;
  // which x's print a label under the axis and what it reads, where the x's own words are too
  // long to print (a week's hours print "day 1" at each day's first hour, and the hover keeps
  // "day 1, 00:00"); by default the kit picks every few x's and prints them whole
  xLabel?: (i: number) => string | null;
  // the drawing's width in the chart's units, 400 by default: wider for a long x axis, so the
  // chart fills a wide panel at the same height (every chart is at most 220 px high)
  w?: number;
  // the axis's top, where two charts read side by side share one
  yMax?: number;
  area?: boolean;
  yLabel?: string;
  digits?: number;
  // each x's value on a numeric scale, where the x's are not evenly spaced (a fee of 0, 5, 10, 20
  // ... 300 USD): the points then sit at their values, not one slot apart (Demand's Uptake)
  xAt?: number[];
  // the drawing's height in the chart's own units (its width is 400); lower where a tab must keep
  // its chart, its notes and its tiles on one screen
  height?: number;
}) {
  const [w, fitRef] = useFitWidth(drawn);
  // the hatch's pattern, one a chart so its id is never shared
  const hatchId = `ck-hatch-${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const data = {
    name: title,
    header: ["", ...series.map((s) => (unit ? `${s.label} (${unit})` : s.label))],
    rows: x.map((xv, i) => [String(xv), ...series.map((s) => (whole ? wholeValue(s.values[i]) : (s.values[i] ?? null)))] as Cell[]),
  };
  const h = height;
  const PAD = { l: 42, r: 10, t: yLabel ? 18 : 10, b: 26 };
  const n = Math.max(x.length, 2);
  const numeric = xAt !== undefined && xAt.length === x.length && x.length > 1;
  const x0 = numeric ? Math.min(...xAt) : 0;
  const x1 = numeric ? Math.max(...xAt) : 1;
  const px = (i: number) =>
    numeric ? PAD.l + ((xAt[i] - x0) / (x1 - x0 || 1)) * (w - PAD.l - PAD.r) : PAD.l + (i / (n - 1)) * (w - PAD.l - PAD.r);
  // stacked: each series sits on the ones before it
  const base = series.map((_, k) => x.map((_, i) => (area ? series.slice(0, k).reduce((a, s) => a + Math.max(0, s.values[i] ?? 0), 0) : 0)));
  const top = series.map((s, k) => x.map((_, i) => (s.values[i] === null ? null : (area ? base[k][i] : 0) + (s.values[i] as number))));
  const all = top.flat().filter((v): v is number => v !== null);
  const lo = area ? 0 : Math.min(0, ...all);
  // a share reads on 0 to 100% and paired charts share one top
  const hi = yMax ?? (unit === "%" ? Math.max(100, ...all) : topOf(lo, Math.max(lo, ...all)));
  const sy = (v: number) => h - PAD.b - ((v - lo) / (hi - lo || 1)) * (h - PAD.t - PAD.b);
  const path = (vals: (number | null)[]) => {
    let d = "";
    let pen = false;
    vals.forEach((v, i) => {
      if (v === null) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${px(i).toFixed(1)},${sy(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  const slice = (w - PAD.l - PAD.r) / (n - 1);
  const labelled = xLabel ? (i: number) => xLabel(i) !== null : numeric ? labelledAt(x.map((_, i) => px(i))) : labelledX(x.length, slice);
  // each x's hover band: halfway to its neighbours where the x's sit at their values
  const band = (i: number): [number, number] => {
    if (!numeric) return [px(i) - slice / 2, slice];
    const left = i === 0 ? PAD.l : (px(i - 1) + px(i)) / 2;
    const right = i === x.length - 1 ? w - PAD.r : (px(i) + px(i + 1)) / 2;
    return [left, Math.max(1, right - left)];
  };
  return (
    <ChartFrame title={title} data={data} legend={legendOf(series)}>
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={title}>
          {area && series.some((s) => s.hatch) && (
            <defs>
              <pattern id={hatchId} className="ck-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="6" />
              </pattern>
            </defs>
          )}
          {yLabel && (
            <text className="ck-axis" x={4} y={10}>
              {yLabel}
            </text>
          )}
          {ticks(lo, hi, 4).map((v) => (
            <g key={v}>
              <line className="ck-grid" x1={PAD.l} x2={w - PAD.r} y1={sy(v)} y2={sy(v)} />
              <text className="ck-tick" x={PAD.l - 5} y={sy(v) + 3} textAnchor="end">
                {short(v)}
              </text>
            </g>
          ))}
          {series.map((s, k) => {
            if (!area)
              return (
                <path
                  key={s.label}
                  d={path(top[k])}
                  fill="none"
                  style={{ stroke: paint(s.color, k) }}
                  strokeWidth={2}
                  strokeDasharray={s.dashed ? "4 3" : undefined}
                />
              );
            const d = `${path(top[k])}${x
              .map((_, j) => x.length - 1 - j)
              .map((i) => `L${px(i).toFixed(1)},${sy(base[k][i]).toFixed(1)}`)
              .join("")}Z`;
            const fill = <path key={s.label} d={d} style={{ fill: paint(s.color, k) }} opacity={0.8} />;
            // a hatched area: its colour, then the hatch over it on the same outline
            return s.hatch ? [fill, <path key={`${s.label} hatch`} d={d} fill={`url(#${hatchId})`} data-hatch="" />] : fill;
          })}
          {x.map((xv, i) =>
            labelled(i) ? (
              <text key={`t${i}`} className="ck-tick" x={px(i)} y={h - 9} textAnchor={xLabel ? "start" : "middle"}>
                {xLabel ? xLabel(i) : String(xv)}
              </text>
            ) : null,
          )}
          {/* the hover bands, one an x, each saying every series's value there */}
          {x.map((xv, i) => (
            <rect
              key={`h${i}`}
              className="ck-hover"
              x={band(i)[0]}
              y={PAD.t}
              width={band(i)[1]}
              height={h - PAD.t - PAD.b}
              fill="transparent"
              {...bind(`${xv}: ${series.map((s) => `${s.label} ${withUnit(s.values[i] ?? null, unit, digits)}`).join("; ")}`)}
            />
          ))}
        </svg>
      )}
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- donut

/** Parts of a whole as a ring, the whole in its middle. */
export function Donut({
  title,
  parts,
  unit,
  digits,
  note,
  showValues = false,
}: {
  title: string;
  parts: { label: string; value: number; color?: string }[];
  unit?: string;
  digits?: number;
  note?: string;
  showValues?: boolean;
}) {
  const total = parts.reduce((a, p) => a + Math.max(0, p.value), 0);
  const data = {
    name: title,
    header: ["", unit ? `value (${unit})` : "value", "share (%)"],
    rows: parts.map((p) => [p.label, p.value, total ? Number(((p.value / total) * 100).toFixed(1)) : null] as Cell[]),
  };
  const R = 70;
  const r = 44;
  const cx = 90;
  const cy = 90;
  const arc = (from: number, to: number) => {
    const large = to - from > Math.PI ? 1 : 0;
    const p = (rad: number, a: number) => `${(cx + rad * Math.cos(a)).toFixed(3)},${(cy + rad * Math.sin(a)).toFixed(3)}`;
    return `M${p(R, from)}A${R},${R} 0 ${large} 1 ${p(R, to)}L${p(r, to)}A${r},${r} 0 ${large} 0 ${p(r, from)}Z`;
  };
  const valueText = (v: number) => (digits === 0 ? fmtGrouped(v) : fmt(v, digits));
  const shareText = (share: number) => {
    if (share > 0 && share < 0.001) return "<0.1%";
    if (share > 0.999 && share < 1) return ">99.9%";
    return `${fmt(share * 100, 1)}%`;
  };
  // each slice's arc, worked out once: the frame may draw its marks more than once
  let a0 = -Math.PI / 2;
  const slices = parts.map((p, i) => {
    const share = total ? Math.max(0, p.value) / total : 0;
    // a whole ring is drawn short of its start, so its arc has a start and an end
    const a1 = a0 + Math.min(share, 0.99999) * 2 * Math.PI;
    const slice = { p, i, share, d: arc(a0, a1) };
    a0 = a1;
    return slice;
  });
  const drawRing = (bind: Bind) => (
    <svg
      className="ck-svg ck-donut"
      viewBox="0 0 180 180"
      width={200}
      role="img"
      aria-label={showValues ? `${title}, ${valueText(total)} ${unit ?? "total"}` : title}
    >
      {slices.map(({ p, i, share, d }) =>
        share > 0 ? (
          <path
            key={p.label}
            className="ck-mark"
            d={d}
            style={{ fill: paint(p.color, i) }}
            {...bind(`${p.label}: ${withUnit(p.value, unit, digits)}, ${showValues ? shareText(share) : `${fmt(share * 100, 0)}%`}`)}
          />
        ) : null,
      )}
      <text className="ck-total" x={cx} y={cy + 4} textAnchor="middle">
        {showValues ? valueText(total) : short(total)}
      </text>
      {unit && (
        <text className="ck-tick" x={cx} y={cy + 18} textAnchor="middle">
          {unit}
        </text>
      )}
    </svg>
  );
  return (
    <ChartFrame title={title} data={data} legend={showValues ? undefined : legendOf(parts)} note={note}>
      {(bind) =>
        showValues ? (
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "4px 12px" }}>
            {drawRing(bind)}
            <div className="ck-legend" role="list" aria-label="Values and shares" style={{ flexDirection: "column" }}>
              {slices.map(({ p, i, share }) => (
                <span key={p.label} role="listitem">
                  <span className="ck-sw" style={{ background: paint(p.color, i) }} aria-hidden="true" />
                  {`${p.label} ${valueText(p.value)} (${shareText(share)})`}
                </span>
              ))}
            </div>
          </div>
        ) : drawRing(bind)
      }
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- treemap

interface Box {
  label: string;
  value: number;
  color: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A squarified treemap's boxes (Bruls, Huizing and van Wijk, 2000) in a w by h rectangle,
 * the items largest first. */
export function squarify(items: { label: string; value: number; color: string }[], w: number, h: number): Box[] {
  const sorted = items.filter((i) => i.value > 0).sort((a, b) => b.value - a.value);
  const total = sorted.reduce((a, i) => a + i.value, 0);
  if (!total) return [];
  const scale = (w * h) / total;
  const out: Box[] = [];
  let rect = { x: 0, y: 0, w, h };
  let row: typeof sorted = [];
  const worst = (r: typeof sorted, side: number) => {
    const areas = r.map((i) => i.value * scale);
    const s = areas.reduce((a, b) => a + b, 0);
    return Math.max(...areas.map((a) => Math.max((side * side * a) / (s * s), (s * s) / (side * side * a))));
  };
  const lay = (r: typeof sorted) => {
    const s = r.reduce((a, i) => a + i.value * scale, 0);
    const across = rect.w >= rect.h;
    const thick = across ? s / rect.h : s / rect.w;
    let at = 0;
    for (const i of r) {
      const len = (i.value * scale) / thick;
      out.push(
        across
          ? { ...i, x: rect.x, y: rect.y + at, w: thick, h: len }
          : { ...i, x: rect.x + at, y: rect.y, w: len, h: thick },
      );
      at += len;
    }
    rect = across ? { x: rect.x + thick, y: rect.y, w: rect.w - thick, h: rect.h } : { x: rect.x, y: rect.y + thick, w: rect.w, h: rect.h - thick };
  };
  for (const item of sorted) {
    const side = Math.min(rect.w, rect.h);
    if (!row.length || worst([...row, item], side) <= worst(row, side)) row.push(item);
    else {
      lay(row);
      row = [item];
    }
  }
  if (row.length) lay(row);
  return out;
}

/** Parts of a whole as rectangles, each its share of the area: for many parts, where a
 * donut's slices would be too thin to read (a capital cost's lines). */
export function Treemap({
  title,
  items,
  unit,
  digits,
  total: reportedTotal,
  fullLabels = false,
}: {
  title: string;
  items: { label: string; value: number; color?: string }[];
  unit?: string;
  digits?: number;
  total?: number;
  fullLabels?: boolean;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const total = reportedTotal ?? items.reduce((a, i) => a + Math.max(0, i.value), 0);
  const data = {
    name: title,
    header: ["", unit ? `value (${unit})` : "value", "share (%)"],
    rows: items.map((i) => [i.label, i.value, total ? Number(((i.value / total) * 100).toFixed(1)) : null] as Cell[]),
  };
  const h = 220;
  const boxes = squarify(
    items.map((it, k) => ({ label: it.label, value: it.value, color: paint(it.color, k) })),
    W,
    h,
  );
  return (
    <ChartFrame title={title} data={data} legend={fullLabels ? items.map((item, i) => ({ label: `${i + 1}. ${item.label}: ${total ? fmt(item.value / total * 100, 1) : "0"}%`, color: paint(item.color, i) })) : undefined}>
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={title}>
          {boxes.map((b) => (
            <g key={b.label} {...bind(`${b.label}: ${withUnit(b.value, unit, digits)}${unit === "%" ? "" : `, ${fmt((b.value / total) * 100, 0)}%`}`)}>
              <rect className="ck-mark" x={b.x + 1} y={b.y + 1} width={Math.max(0, b.w - 2)} height={Math.max(0, b.h - 2)} rx={3} style={{ fill: b.color }} />
              {fullLabels && b.w > 20 && b.h > 20 ? <text className="ck-in" x={b.x + 6} y={b.y + 15}>{items.length === 1 ? b.label : items.findIndex((item) => item.label === b.label) + 1}</text> : !fullLabels && b.w > 60 && b.h > 28 && (
                <>
                  <text className="ck-in" x={b.x + 6} y={b.y + 15}>
                    {fit(b.label, Math.floor((b.w - 10) / 6))}
                  </text>
                  <text className="ck-in ck-in-v" x={b.x + 6} y={b.y + 28}>
                    {fmt((b.value / total) * 100, 0)}%
                  </text>
                </>
              )}
            </g>
          ))}
        </svg>
      )}
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- sankey

/** What became what between two moments (a land cover's first and last year): each left
 * node's total flows to the right nodes, a ribbon's width its amount. */
export function Sankey({
  title,
  flows,
  left,
  right,
  unit,
  colors = {},
  digits,
}: {
  title: string;
  flows: { from: string; to: string; value: number }[];
  left: string;
  right: string;
  unit?: string;
  colors?: Record<string, string>;
  digits?: number;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const data = {
    name: title,
    header: [left, right, unit ? `amount (${unit})` : "amount"],
    rows: flows.map((f) => [f.from, f.to, f.value] as Cell[]),
  };
  const live = flows.filter((f) => f.value > 0);
  const order = (key: "from" | "to") => {
    const sums = new Map<string, number>();
    for (const f of live) sums.set(f[key], (sums.get(f[key]) ?? 0) + f.value);
    return [...sums.entries()].sort((a, b) => b[1] - a[1]);
  };
  const L = order("from");
  const R = order("to");
  const names = [...new Set([...L.map((x) => x[0]), ...R.map((x) => x[0])])];
  const colorOf = (n: string) => paint(colors[n], names.indexOf(n));
  const total = live.reduce((a, f) => a + f.value, 0) || 1;
  const gap = 6;
  const h = 240;
  const PAD = { t: 18, b: 6 };
  const nodeW = 12;
  const xL = 110;
  const xR = W - 110;
  const usable = (n: number) => h - PAD.t - PAD.b - gap * Math.max(0, n - 1);
  const k = Math.min(usable(L.length), usable(R.length)) / total;
  const place = (side: [string, number][]) => {
    let y = PAD.t;
    const at = new Map<string, { y: number; h: number }>();
    for (const [n, v] of side) {
      at.set(n, { y, h: v * k });
      y += v * k + gap;
    }
    return at;
  };
  const posL = place(L);
  const posR = place(R);
  // the ribbons, worked out once (the frame may draw its marks more than once): largest
  // source first, each stacked inside its two nodes in the other side's order
  const rankL = (n: string) => L.findIndex((x) => x[0] === n);
  const rankR = (n: string) => R.findIndex((x) => x[0] === n);
  const outL = new Map<string, number>();
  const inR = new Map<string, number>();
  const ribbons = [...live]
    .sort((a, b) => rankL(a.from) - rankL(b.from) || rankR(a.to) - rankR(b.to))
    .map((f) => {
      const t = f.value * k;
      const y0 = (posL.get(f.from) as { y: number }).y + (outL.get(f.from) ?? 0);
      outL.set(f.from, (outL.get(f.from) ?? 0) + t);
      return { f, t, y0, y1: 0 };
    });
  // the right ends stack in the left side's order, so ribbons into one node never cross
  for (const r of [...ribbons].sort((a, b) => rankR(a.f.to) - rankR(b.f.to) || rankL(a.f.from) - rankL(b.f.from))) {
    r.y1 = (posR.get(r.f.to) as { y: number }).y + (inR.get(r.f.to) ?? 0);
    inR.set(r.f.to, (inR.get(r.f.to) ?? 0) + r.t);
  }
  return (
    <ChartFrame title={title} data={data}>
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={title}>
          <text className="ck-axis" x={xL + nodeW / 2} y={11} textAnchor="middle">
            {left}
          </text>
          <text className="ck-axis" x={xR + nodeW / 2} y={11} textAnchor="middle">
            {right}
          </text>
          {ribbons.map(({ f, t, y0, y1 }) => {
            const x0 = xL + nodeW;
            const x1 = xR;
            const m = (x0 + x1) / 2;
            const d = `M${x0},${y0}C${m},${y0} ${m},${y1} ${x1},${y1}L${x1},${y1 + t}C${m},${y1 + t} ${m},${y0 + t} ${x0},${y0 + t}Z`;
            return (
              <path
                key={`${f.from}>${f.to}`}
                className="ck-ribbon"
                d={d}
                style={{ fill: colorOf(f.from) }}
                {...bind(`${f.from} to ${f.to}: ${withUnit(f.value, unit, digits)}`)}
              />
            );
          })}
          {[...posL.entries()].map(([n, p]) => (
            <g key={`l${n}`} {...bind(`${left}, ${n}: ${withUnit(L.find((x) => x[0] === n)![1], unit, digits)}`)}>
              <rect className="ck-mark" x={xL} y={p.y} width={nodeW} height={Math.max(1, p.h)} style={{ fill: colorOf(n) }} />
              <text className="ck-label" x={xL - 5} y={p.y + p.h / 2 + 3} textAnchor="end">
                {fit(n, 17)}
              </text>
            </g>
          ))}
          {[...posR.entries()].map(([n, p]) => (
            <g key={`r${n}`} {...bind(`${right}, ${n}: ${withUnit(R.find((x) => x[0] === n)![1], unit, digits)}`)}>
              <rect className="ck-mark" x={xR} y={p.y} width={nodeW} height={Math.max(1, p.h)} style={{ fill: colorOf(n) }} />
              <text className="ck-label" x={xR + nodeW + 5} y={p.y + p.h / 2 + 3}>
                {fit(n, 17)}
              </text>
            </g>
          ))}
        </svg>
      )}
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- waterfall

/** How a total is built up, step by step: each step a rise or a fall from the running
 * total, then the total itself. */
export function Waterfall({
  title,
  steps,
  start,
  total = "Total",
  unit,
  digits,
}: {
  title: string;
  steps: { label: string; value: number; axisLabel?: string }[];
  start?: { label: string; value: number };
  total?: string | null;
  unit?: string;
  digits?: number;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  type Bar = { label: string; axisLabel?: string; from: number; to: number; kind: "base" | "up" | "down" };
  const bars: Bar[] = [];
  let run = 0;
  if (start) {
    bars.push({ label: start.label, from: 0, to: start.value, kind: "base" });
    run = start.value;
  }
  for (const s of steps) {
    bars.push({ label: s.label, axisLabel: s.axisLabel, from: run, to: run + s.value, kind: s.value >= 0 ? "up" : "down" });
    run += s.value;
  }
  if (total !== null) bars.push({ label: total, from: 0, to: run, kind: "base" });
  const data = {
    name: title,
    header: ["", unit ? `step (${unit})` : "step", unit ? `running total (${unit})` : "running total"],
    rows: bars.map((b) => [b.label, b.kind === "base" ? b.to : b.to - b.from, b.to] as Cell[]),
  };
  const h = 200;
  const PAD = { l: 42, r: 8, t: 10, b: 34 };
  const lo = Math.min(0, ...bars.flatMap((b) => [b.from, b.to]));
  const hi = Math.max(1e-9, ...bars.flatMap((b) => [b.from, b.to]));
  const sy = (v: number) => h - PAD.b - ((v - lo) / (hi - lo || 1)) * (h - PAD.t - PAD.b);
  const band = (W - PAD.l - PAD.r) / Math.max(bars.length, 1);
  const bw = band * 0.68;
  const color = { base: "var(--ink-2)", up: "var(--oi-blue)", down: "var(--oi-vermillion)" };
  return (
    <ChartFrame
      title={title}
      data={data}
      legend={[
        { label: "adds", color: color.up },
        { label: "takes away", color: color.down },
        { label: "total", color: color.base },
      ]}
    >
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={title}>
          {ticks(lo, hi, 4).map((v) => (
            <g key={v}>
              <line className="ck-grid" x1={PAD.l} x2={W - PAD.r} y1={sy(v)} y2={sy(v)} />
              <text className="ck-tick" x={PAD.l - 5} y={sy(v) + 3} textAnchor="end">
                {short(v)}
              </text>
            </g>
          ))}
          {bars.map((b, i) => {
            const x = PAD.l + i * band + (band - bw) / 2;
            const step = b.kind === "base" ? b.to : b.to - b.from;
            return (
              <g key={`${b.label}${i}`}>
                <rect
                  className="ck-mark"
                  x={x}
                  y={sy(Math.max(b.from, b.to))}
                  width={bw}
                  height={Math.max(1, Math.abs(sy(b.from) - sy(b.to)))}
                  rx={2}
                  style={{ fill: color[b.kind] }}
                  {...bind(`${b.label}: ${b.kind === "base" ? "" : step >= 0 ? "+" : ""}${withUnit(step, unit, digits)}${b.kind === "base" ? "" : `, running total ${withUnit(b.to, unit, digits)}`}`)}
                />
                {i < bars.length - 1 && (
                  <line className="ck-grid" x1={x + bw} x2={x + band} y1={sy(b.to)} y2={sy(b.to)} strokeDasharray="2 2" />
                )}
                <text className="ck-tick" x={x + bw / 2} y={h - 20} textAnchor="middle">
                  {b.axisLabel ?? fit(b.label, Math.max(4, Math.floor(band / 5.5)))}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- tiles

/** A small-multiple tile: a headline figure with its sparkline, for a grid of indicators
 * read at a glance (population, night lights, built-up area over the years). */
export function SparkTile({
  title,
  label,
  value,
  unit,
  x,
  series,
  color = "--oi-blue",
  digits,
}: {
  title: string;
  label: string;
  value: number | null;
  unit?: string;
  x: (number | string)[];
  series: (number | null)[];
  color?: string;
  digits?: number;
}) {
  const data = { name: `${label} ${title}`, header: ["", unit ? `${label} (${unit})` : label], rows: x.map((xv, i) => [String(xv), series[i] ?? null] as Cell[]) };
  const w = 160;
  const h = 40;
  const vals = series.filter((v): v is number => v !== null);
  const lo = Math.min(...vals, 0);
  const hi = Math.max(...vals, 1e-9);
  const px = (i: number) => 2 + (i / Math.max(series.length - 1, 1)) * (w - 4);
  const py = (v: number) => h - 3 - ((v - lo) / (hi - lo || 1)) * (h - 6);
  let d = "";
  let pen = false;
  series.forEach((v, i) => {
    if (v === null) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${px(i).toFixed(1)},${py(v).toFixed(1)}`;
    pen = true;
  });
  return (
    <div className="ck-tile">
      <ChartFrame title={title} data={data}>
        {(bind) => (
          <>
            <div className="ck-tile-l">{label}</div>
            <div className="ck-tile-v">{withUnit(value, unit, digits)}</div>
            <svg className="ck-svg ck-spark" viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={`${label} over time`}>
              <path d={d} fill="none" style={{ stroke: paint(color, 0) }} strokeWidth={1.8} />
              {series.map((v, i) =>
                v === null ? null : (
                  <circle key={i} className="ck-hover" cx={px(i)} cy={py(v)} r={4} fill="transparent" {...bind(`${x[i]}: ${withUnit(v, unit, digits)}`)} />
                ),
              )}
            </svg>
          </>
        )}
      </ChartFrame>
    </div>
  );
}

// ----------------------------------------------------------------------------- rank strip

/** A value's rank among others, as a whole number: 1 is the highest. */
export function rankOf(values: number[], at: number): { rank: number; of: number } {
  const of = values.length;
  const rank = values.filter((v) => v > at).length + 1;
  return { rank, of };
}

// ----------------------------------------------------------------------------- distances

/** One row of a distance chart: a feature, how far it is from the site's centre and from its
 * edge, and its kind (mapped, predicted, planned), which sets its colour and its legend entry. */
export interface DistanceRow {
  label: string;
  centre: number | null;
  edge: number | null;
  kind: string;
  color?: string;
  // a feature not known to stand (a predicted line, a planned one): an open dot and a dashed
  // bar, the dash as the map draws its line (an SVG stroke-dasharray)
  dash?: string;
}

/** Distances on a log axis (Context's The grid): a row a feature, its name on the left, a dot at
 * its distance from the site's centre and a lighter bar back to the site's edge, the figure at the
 * row's end. Rows run nearest first; the colour is the kind, named in the legend beside. Nothing
 * overlaps: the names and the figures sit in columns of their own. */
export function DistanceChart({
  title,
  rows,
  unit = "km",
  min = 0.1,
  max = 300,
  tags,
  note,
}: {
  title: string;
  rows: DistanceRow[];
  unit?: string;
  min?: number;
  max?: number;
  tags?: Tag[];
  note?: ReactNode;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const shown = rows.filter((r) => r.centre !== null).sort((a, b) => (a.centre as number) - (b.centre as number));
  const kinds = [...new Map(shown.map((r, i) => [r.kind, { color: paint(r.color, i), dash: r.dash }])).entries()];
  const data = {
    name: title,
    header: ["", "kind", `from the centre (${unit})`, `from the edge (${unit})`],
    rows: shown.map((r) => [r.label, r.kind, r.centre, r.edge] as Cell[]),
  };
  const LABEL = 150;
  const VALUE = 44;
  // a row's height: 16 units keeps a name, its dot and its figure apart at every width, and a chart
  // of eight rows inside one screen beside its tab's other blocks
  const rh = 16;
  const top = 6;
  const h = top + shown.length * rh + 22;
  const lo = Math.log10(min);
  const hi = Math.log10(max);
  const x = (v: number) => LABEL + ((Math.log10(Math.min(max, Math.max(min, v))) - lo) / (hi - lo)) * (W - LABEL - VALUE - 8);
  const decades = [0.1, 1, 10, 100, 1000].filter((v) => v >= min && v <= max);
  return (
    <ChartFrame title={title} data={data} tags={tags} note={note} legend={kinds.map(([label, k]) => ({ label, ...k }))}>
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={title}>
          {decades.map((v) => (
            <g key={v}>
              <line className="ck-grid" x1={x(v)} x2={x(v)} y1={top} y2={h - 18} />
              <text className="ck-tick" x={x(v)} y={h - 6} textAnchor="middle">
                {`${v} ${unit}`}
              </text>
            </g>
          ))}
          {shown.map((r, i) => {
            const y = top + i * rh + rh / 2;
            const centre = r.centre as number;
            const color = kinds.find(([k]) => k === r.kind)?.[1].color ?? paint(r.color, i);
            return (
              <g key={`${r.kind}-${r.label}`}>
                <text className="ck-label" x={0} y={y + 3}>
                  {fit(r.label, 26)}
                </text>
                {r.edge !== null && r.edge < centre && (
                  <line x1={x(r.edge)} x2={x(centre)} y1={y} y2={y} style={{ stroke: color }} strokeWidth={4} opacity={0.35} strokeDasharray={r.dash} />
                )}
                <circle
                  cx={x(centre)}
                  cy={y}
                  r={r.dash ? 4 : 4.5}
                  style={r.dash ? { fill: "var(--panel)", stroke: color } : { fill: color }}
                  strokeWidth={r.dash ? 2 : undefined}
                />
                <text className="ck-tick" x={W} y={y + 3} textAnchor="end">
                  {`${fmt(centre, centre < 10 ? 1 : 0)} ${unit}`}
                </text>
                <rect
                  className="ck-hover"
                  x={0}
                  y={y - rh / 2}
                  width={W}
                  height={rh}
                  fill="transparent"
                  {...bind(
                    `${r.label} (${r.kind}): ${fmt(centre, 2)} ${unit} from the site's centre${r.edge !== null ? `, ${fmt(r.edge, 2)} ${unit} from its edge` : ""}`,
                  )}
                />
              </g>
            );
          })}
        </svg>
      )}
    </ChartFrame>
  );
}

/** Where a place sits among others (all the settlements of its country, its province, its
 * district): every other place a faint tick on a strip, this one marked, with its rank. */
export function RankStrip({
  title,
  strips,
  unit,
  place = "This place",
  digits,
}: {
  title: string;
  strips: { label: string; values: number[]; at: number }[];
  unit?: string;
  place?: string;
  digits?: number;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const data = {
    name: title,
    header: ["among", "places", "rank (1 is highest)", unit ? `this place (${unit})` : "this place", "lowest", "median", "highest"],
    rows: strips.map((s) => {
      const sorted = [...s.values].sort((a, b) => a - b);
      const { rank, of } = rankOf(s.values, s.at);
      return [s.label, of, rank, s.at, sorted[0] ?? null, sorted[Math.floor(sorted.length / 2)] ?? null, sorted.at(-1) ?? null] as Cell[];
    }),
  };
  const lw = 110;
  const rowH = 34;
  const h = strips.length * rowH + 6;
  return (
    <ChartFrame title={title} data={data}>
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={title}>
          {strips.map((s, i) => {
            const y = i * rowH + 6;
            const lo = Math.min(...s.values, s.at);
            const hi = Math.max(...s.values, s.at);
            const sx = (v: number) => lw + ((v - lo) / (hi - lo || 1)) * (W - lw - 84);
            const { rank, of } = rankOf(s.values, s.at);
            return (
              <g key={s.label}>
                <text className="ck-label" x={0} y={y + 14}>
                  {fit(s.label, 18)}
                </text>
                <line className="ck-grid" x1={lw} x2={W - 84} y1={y + 10} y2={y + 10} />
                {s.values.map((v, j) => (
                  <line key={j} x1={sx(v)} x2={sx(v)} y1={y + 4} y2={y + 16} style={{ stroke: "var(--ink-3)" }} strokeOpacity={0.35} />
                ))}
                <g {...bind(`${place} among ${s.label}: ${withUnit(s.at, unit, digits)}, rank ${fmt(rank, 0)} of ${fmt(of, 0)}`)}>
                  <circle className="ck-mark" cx={sx(s.at)} cy={y + 10} r={6} style={{ fill: "var(--oi-orange)", stroke: "var(--panel)" }} strokeWidth={2} />
                </g>
                <text className="ck-value" x={W - 70} y={y + 14}>
                  {fmt(rank, 0)} of {fmt(of, 0)}
                </text>
                <text className="ck-tick" x={lw} y={y + 29}>
                  {short(lo)}
                </text>
                <text className="ck-tick" x={W - 84} y={y + 29} textAnchor="end">
                  {short(hi)}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </ChartFrame>
  );
}

// ----------------------------------------------------------------------------- pyramid

/** An age and sex pyramid: men to the left, women to the right, the youngest at the bottom, each
 * band's people on hover and tap (People's pyramid joins the kit, where it drew its values in a
 * native tooltip a tap never showed). */
export function PyramidChart({
  title,
  groups: given,
  digits = 0,
  note,
  whole = false,
}: {
  title: string;
  groups: { age: string; male: number; female: number }[];
  digits?: number;
  note?: ReactNode;
  // a count of people: every band in whole people, on hover and in the CSV, rounded together so
  // the bands add up to the total the page shows (whole.ts)
  whole?: boolean;
}) {
  const groups = whole ? wholeGroups(given) : given;
  const [W, fitRef] = useFitWidth(DRAW_W);
  const MEN = paint("--oi-blue", 0);
  const WOMEN = paint("--oi-orange", 1);
  const data = {
    name: title,
    header: ["Age", "Men", "Women"],
    rows: groups.map((g) => [g.age, g.male, g.female] as Cell[]),
  };
  const rh = 11;
  const top = 16;
  const h = groups.length * rh + top + 2;
  const mid = W / 2;
  const gap = 20;
  const half = mid - gap - 4;
  const max = Math.max(1e-9, ...groups.flatMap((g) => [g.male, g.female]));
  const bx = (v: number) => (Math.max(0, v) / max) * half;
  const tip = (g: { age: string; male: number; female: number }) => `Age ${g.age}: ${fmt(g.male, digits)} men, ${fmt(g.female, digits)} women`;
  return (
    <ChartFrame
      title={title}
      data={data}
      legend={[
        { label: "Men", color: MEN },
        { label: "Women", color: WOMEN },
      ]}
      note={note}
    >
      {(bind) => (
        <svg ref={fitRef} className="ck-svg" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={title}>
          <text className="ck-tick" x={mid - gap} y={10} textAnchor="end">
            men
          </text>
          <text className="ck-tick" x={mid + gap} y={10}>
            women
          </text>
          {[...groups].reverse().map((g, i) => {
            const y = top + i * rh;
            return (
              <g key={g.age}>
                <rect className="ck-mark" x={mid - gap - bx(g.male)} y={y} width={bx(g.male)} height={rh - 2} rx={1} style={{ fill: MEN }} {...bind(tip(g))} />
                <rect className="ck-mark" x={mid + gap} y={y} width={bx(g.female)} height={rh - 2} rx={1} style={{ fill: WOMEN }} {...bind(tip(g))} />
                <text className="ck-tick" x={mid} y={y + rh - 3} textAnchor="middle">
                  {g.age}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </ChartFrame>
  );
}
