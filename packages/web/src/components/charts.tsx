// Charts in place of tables: plain SVG, coloured through the palette's CSS variables so light and
// dark read the same, one colour one meaning within a chart.

import type { ReactNode } from "react";
import { fmt } from "./Num";
import { useFitWidth } from "../charts/fitWidth";
import { ChartFrame, type Bind, withUnit } from "../charts/frame";

// a chart's drawing width until its box is measured (useFitWidth)
const DRAW_W = 400;

function niceTicks(min: number, max: number, n = 4): number[] {
  if (!(max > min)) return [min];
  const raw = (max - min) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

const c = (name: string) => `var(${name})`;

/** A chart's text alternative: the first child of its SVG, read by a screen reader and shown on
 * hover. */
function ChartTitle({ text }: { text: string }) {
  return <title>{text}</title>;
}

/** Up to six of a list's items, then how many more. */
function some(items: string[]): string {
  return items.length > 6 ? `${items.slice(0, 6).join("; ")}; and ${items.length - 6} more` : items.join("; ");
}

/** Axis ticks stay short: 12k, 1.5M, the full figure sits in the tables. */
export function short(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e6) return `${fmt(v / 1e6, a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e4) return `${fmt(v / 1e3, 0)}k`;
  return fmt(v);
}

/** Horizontal bars with the count and, given a total, the share. */
export function BarsH({
  rows,
  total,
  unit = "",
  labelWidth,
}: {
  rows: { label: string; value: number; color?: string; note?: string; hover?: string }[];
  total?: number;
  unit?: string;
  labelWidth?: number;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const rh = rows.some((r) => r.note) ? 36 : 22;
  const showShare = total !== undefined && total > 0;
  const h = rows.length * rh + (showShare ? 17 : 4);
  const max = showShare ? total : Math.max(...rows.map((r) => r.value), 1e-9);
  // about 5.6 px a character at the chart's 11 px, between 80 and 200 px
  const lw = labelWidth ?? Math.min(200, Math.max(80, Math.max(...rows.map((r) => r.label.length), 0) * 5.6 + 10));
  const fit = Math.floor((lw - 10) / 5.6);
  const bw = W - lw - 100;
  const draw = (bind: Bind) => (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img">
      <ChartTitle text={`Bars: ${some(rows.map((r) => `${r.label} ${fmt(r.value)}${unit ? ` ${unit}` : ""}`))}`} />
      {rows.map((r, i) => {
        const y = i * rh + 2;
        const bl = Math.max(2, (r.value / max) * bw);
        const share = showShare ? (r.value / total) * 100 : null;
        const tip = `${r.hover ?? `${r.label}: ${withUnit(r.value, unit)}`}${share === null ? "" : `, ${fmt(share, 2)}%`}`;
        return (
          <g key={`${r.label}${i}`} {...bind(tip)}>
            <title>{tip}</title>
            <text x={0} y={y + 15}>
              {r.label.length > fit ? `${r.label.slice(0, fit - 1)}…` : r.label}
            </text>
            <rect x={lw} y={y + 4} width={bl} height={14} rx={3} style={{ fill: r.color ?? c("--oi-blue") }} />
            <text className="mono" x={lw + bl + 6} y={y + 15}>
              {fmt(r.value)}
              {unit ? ` ${unit}` : ""}
              {share !== null && (
                <tspan style={{ fill: c("--ink-3") }}> {share < 1 && r.value > 0 ? "<1" : Math.round(share)}%</tspan>
              )}
            </text>
            {r.note && <text className="price-date" x={lw} y={y + 30}>{r.note}</text>}
          </g>
        );
      })}
      {showShare && (
        <g className="mono">
          <line className="grid" x1={lw} x2={lw + bw} y1={h - 13} y2={h - 13} />
          <text x={lw} y={h - 2}>0%</text>
          <text x={lw + bw} y={h - 2} textAnchor="end">100%</text>
        </g>
      )}
    </svg>
  );
  return (
    <ChartFrame compact title="Values by category" data={{
      name: "values-by-category",
      header: ["Category", unit ? `Value (${unit})` : "Count", ...(showShare ? ["Share (%)"] : [])],
      rows: rows.map((r) => [r.label, r.value, ...(showShare ? [r.value / total * 100] : [])]),
    }}>
      {draw}
    </ChartFrame>
  );
}

export function Ring({ share, label, color = "--lit" }: { share: number; label: string; color?: string }) {
  const r = 26;
  const circ = 2 * Math.PI * r;
  const draw = (bind: Bind) => (
    <svg className="chart" viewBox="0 0 70 70" width={70} height={70} role="img" {...bind(`${label}: ${fmt(share * 100, 2)}%`)}>
      <ChartTitle text={`${Math.round(share * 100)}%`} />
      <circle cx={35} cy={35} r={r} fill="none" style={{ stroke: c("--line") }} strokeWidth={8} />
      <circle
        cx={35}
        cy={35}
        r={r}
        fill="none"
        style={{ stroke: c(color) }}
        strokeWidth={8}
        strokeDasharray={`${circ * Math.max(0, Math.min(1, share))} ${circ}`}
        transform="rotate(-90 35 35)"
        strokeLinecap="round"
      />
      <text x={35} y={40} textAnchor="middle" className="mono" style={{ fontSize: 14, fill: c("--ink"), fontWeight: 600 }}>
        {Math.round(share * 100)}%
      </text>
    </svg>
  );
  return (
    <ChartFrame compact title={label} data={{ name: label, header: ["Measure", "Share (%)"], rows: [[label, share * 100]] }}>
      {draw}
    </ChartFrame>
  );
}

/** Distances on a log scale from 100 m to 300 km: the dot from the centroid, the
 * faded bar back to the edge. */
export function Ladder({
  items,
}: {
  items: { label: string; centre: number | null; edge: number | null; color: string }[];
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const lo = Math.log10(0.1);
  const hi = Math.log10(300);
  const x = (v: number) => 40 + ((Math.log10(Math.max(0.1, v)) - lo) / (hi - lo)) * (W - 60);
  const shown = items.filter((i) => i.centre !== null);
  const h = shown.length * 24 + 30;
  return (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img">
      <ChartTitle text={`Distances: ${some(shown.map((it) => `${it.label} ${fmt(it.centre as number)} km`))}`} />
      {[0.1, 1, 10, 100].map((v) => (
        <g key={v}>
          <line x1={x(v)} y1={8} x2={x(v)} y2={h - 22} className="grid" />
          <text className="mono" x={x(v)} y={h - 8} textAnchor="middle">
            {v} km
          </text>
        </g>
      ))}
      {shown.map((it, i) => {
        const y = 20 + i * 24;
        const ctr = it.centre as number;
        const right = ctr > 20;
        return (
          <g key={it.label}>
            <line x1={40} y1={y} x2={W - 20} y2={y} className="grid" strokeDasharray="2 3" />
            {it.edge !== null && it.edge > 0.1 && (
              <line x1={x(it.edge)} y1={y} x2={x(ctr)} y2={y} style={{ stroke: c(it.color) }} strokeWidth={3} opacity={0.5} />
            )}
            <circle cx={x(ctr)} cy={y} r={6} style={{ fill: c(it.color) }} />
            <text x={x(ctr) + (right ? -10 : 10)} y={y + 4} textAnchor={right ? "end" : "start"}>
              {it.label}{" "}
              <tspan className="mono" style={{ fill: c("--ink") }}>
                {fmt(ctr)} km
              </tspan>
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export interface Mark {
  x: number;
  label: string;
  color?: string;
}

/** A P50 line with its P10 to P90 band, vertical marks (the offer, the tariffs) and
 * optional points. */
export function BandChart({
  x,
  p10,
  p50,
  p90,
  xLabel,
  yLabel,
  xFormat = (v) => fmt(v),
  yFormat = (v) => fmt(v),
  yMax,
  marks = [],
  points = [],
  height = 190,
  logX = false,
}: {
  x: number[];
  p10: number[];
  p50: number[];
  p90: number[];
  xLabel: string;
  yLabel: string;
  xFormat?: (v: number) => string;
  yFormat?: (v: number) => string;
  yMax?: number;
  marks?: Mark[];
  points?: { x: number; y: number; label?: string; color?: string }[];
  height?: number;
  logX?: boolean;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const rows = Math.min(marks.length, 3);
  const PAD = { l: 44, r: 14, t: rows ? 22 + rows * 11 : 22, b: 34 };
  const H = height;
  const tx = (v: number) => (logX ? Math.log10(Math.max(v, 1e-6)) : v);
  const xs = [...x, ...marks.map((m) => m.x), ...points.map((p) => p.x)].map(tx);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const top = yMax ?? Math.max(...p90, ...points.map((p) => p.y), 1e-9) * 1.05;
  const sx = (v: number) => PAD.l + ((tx(v) - x0) / (x1 - x0 || 1)) * (W - PAD.l - PAD.r);
  const sy = (v: number) => H - PAD.b - (v / (top || 1)) * (H - PAD.t - PAD.b);
  const line = (ys: number[]) => ys.map((y, i) => `${i ? "L" : "M"}${sx(x[i])},${sy(y)}`).join("");
  const band =
    p90.map((y, i) => `${i ? "L" : "M"}${sx(x[i])},${sy(y)}`).join("") +
    p10
      .map((_, i) => p10.length - 1 - i)
      .map((j) => `L${sx(x[j])},${sy(p10[j])}`)
      .join("") +
    "Z";
  const xt = logX ? x.filter((_, i) => i % Math.ceil(x.length / 6) === 0) : niceTicks(x0, x1, 5);
  const yt = niceTicks(0, top, 4);
  return (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={yLabel}>
      <ChartTitle text={`${yLabel} against ${xLabel}: the median line with its P10 to P90 band`} />
      {yt.map((v) => (
        <g key={`y${v}`}>
          <line className="grid" x1={PAD.l} x2={W - PAD.r} y1={sy(v)} y2={sy(v)} />
          <text className="mono" x={PAD.l - 5} y={sy(v) + 3} textAnchor="end">
            {yFormat(v)}
          </text>
        </g>
      ))}
      {xt.map((v) => (
        <text className="mono" key={`x${v}`} x={sx(v)} y={H - PAD.b + 14} textAnchor="middle">
          {xFormat(v)}
        </text>
      ))}
      <text x={(PAD.l + W - PAD.r) / 2} y={H - 4} textAnchor="middle" style={{ fontSize: 10 }}>
        {xLabel}
      </text>
      <text x={4} y={11} style={{ fontSize: 10 }}>
        {yLabel}
      </text>
      <path d={band} style={{ fill: c("--oi-blue") }} opacity={0.15} />
      <path d={line(p50)} fill="none" style={{ stroke: c("--oi-blue") }} strokeWidth={2} />
      {marks.map((m, i) => (
        <g key={`m${i}`}>
          <line
            x1={sx(m.x)}
            x2={sx(m.x)}
            y1={PAD.t - 4}
            y2={H - PAD.b}
            style={{ stroke: c(m.color ?? "--ink-3") }}
            strokeDasharray="3 3"
            strokeWidth={1.5}
          />
          <text
            x={sx(m.x) + (sx(m.x) > W - 110 ? -4 : 4)}
            y={24 + (i % 3) * 11}
            textAnchor={sx(m.x) > W - 110 ? "end" : "start"}
            style={{ fill: c(m.color ?? "--ink-2"), fontSize: 10, fontWeight: 600 }}
          >
            {m.label}
          </text>
        </g>
      ))}
      {points.map((p, i) => (
        <g key={`p${i}`}>
          <circle cx={sx(p.x)} cy={sy(p.y)} r={4.5} style={{ fill: c(p.color ?? "--oi-orange") }} />
          {p.label && (
            <text x={sx(p.x) + 7} y={sy(p.y) - 6} style={{ fontSize: 10 }}>
              {p.label}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}

/** A day's load as an area, the peak hour marked. */
export function DayProfile({ values, unit = "kW" }: { values: number[]; unit?: string }) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const h = 130;
  const peak = Math.max(...values, 1e-9);
  const ph = values.indexOf(peak);
  const px = (i: number) => 32 + (i / Math.max(values.length - 1, 1)) * (W - 44);
  const py = (v: number) => 12 + (1 - v / peak) * (h - 38);
  const path = values.map((v, i) => `${i ? "L" : "M"}${px(i)},${py(v)}`).join("");
  return (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img">
      <ChartTitle text={`The load over the day, its peak ${fmt(peak)} ${unit} at ${ph}h`} />
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line className="grid" x1={32} x2={W - 12} y1={py(f * peak)} y2={py(f * peak)} />
          <text className="mono" x={28} y={py(f * peak) + 4} textAnchor="end">
            {short(f * peak)}
          </text>
        </g>
      ))}
      <path d={`M${px(0)},${py(0)} ${path.slice(1).replace(/^/, "L")} L${px(values.length - 1)},${py(0)} Z`} style={{ fill: c("--accent") }} opacity={0.18} />
      <path d={path} fill="none" style={{ stroke: c("--accent") }} strokeWidth={2} />
      <line x1={px(ph)} x2={px(ph)} y1={py(peak)} y2={py(0)} style={{ stroke: c("--oi-vermillion") }} strokeDasharray="3 3" />
      <text x={px(ph) + (ph > 16 ? -4 : 4)} y={py(peak) + 2} textAnchor={ph > 16 ? "end" : "start"} style={{ fontSize: 10, fill: c("--oi-vermillion") }}>
        peak {fmt(peak)} {unit} at {ph}h
      </text>
      {[0, 6, 12, 18, 23].map((i) => (
        <text className="mono" key={i} x={px(i)} y={h - 8} textAnchor="middle">
          {i}h
        </text>
      ))}
    </svg>
  );
}

/** Bars on the left axis and a line on the right one, by year. */
export function YearsChart({
  years,
  bars,
  line,
  barLabel,
  lineLabel,
}: {
  years: number[];
  bars: number[];
  line: number[];
  barLabel: string;
  lineLabel: string;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const h = 170;
  const n = Math.max(...years, 1);
  const px = (y: number) => 44 + ((y - 1) / Math.max(n - 1, 1)) * (W - 90);
  const bmax = Math.max(...bars, 1e-9) * 1.1;
  const lmax = Math.max(...line, 1e-9) * 1.1;
  const pyB = (v: number) => h - 28 - (v / bmax) * (h - 50);
  const pyL = (v: number) => h - 28 - (v / lmax) * (h - 50);
  const bt = niceTicks(0, bmax, 3);
  const lt = niceTicks(0, lmax, 3);
  const title = `${barLabel} and ${lineLabel} by year`;
  const draw = (bind: Bind) => (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img">
      <ChartTitle text={`${barLabel} (bars) and ${lineLabel} (line), by year`} />
      {bt.map((v) => (
        <g key={`b${v}`}>
          <line className="grid" x1={44} x2={W - 44} y1={pyB(v)} y2={pyB(v)} />
          <text className="mono" x={38} y={pyB(v) + 4} textAnchor="end">
            {short(v)}
          </text>
        </g>
      ))}
      {lt.map((v) => (
        <text key={`l${v}`} className="mono" x={W - 38} y={pyL(v) + 4}>
          {short(v)}
        </text>
      ))}
      {years.map((y, i) => (
        <rect key={y} x={px(y) - 5} y={pyB(bars[i])} width={10} height={Math.max(0, pyB(0) - pyB(bars[i]))} rx={2} style={{ fill: c("--oi-blue") }} opacity={0.35} />
      ))}
      <path d={years.map((y, i) => `${i ? "L" : "M"}${px(y)},${pyL(line[i])}`).join("")} fill="none" style={{ stroke: c("--oi-orange") }} strokeWidth={2} />
      {years.map((year, i) => (
        <rect key={year} className="ck-hover" x={px(year) - 5} y={22} width={10} height={h - 50} fill="transparent"
          {...bind(`Year ${year}: ${barLabel} ${withUnit(bars[i] ?? null)}, ${lineLabel} ${withUnit(line[i] ?? null)}`)} />
      ))}
      {years
        .filter((y) => y === 1 || y % 5 === 0)
        .map((y) => (
          <text key={`t${y}`} className="mono" x={px(y)} y={h - 12} textAnchor="middle">
            {y}
          </text>
        ))}
      <text x={44} y={12} style={{ fontSize: 10 }}>
        {barLabel}
      </text>
      <text x={W - 10} y={12} textAnchor="end" style={{ fontSize: 10, fill: c("--accent-ink") }}>
        {lineLabel}
      </text>
      <text x={W / 2} y={h - 1} textAnchor="middle" style={{ fontSize: 10 }}>
        year
      </text>
    </svg>
  );
  return (
    <ChartFrame compact title={title} data={{
      name: title,
      header: ["Year", barLabel, lineLabel],
      rows: years.map((year, i) => [year, bars[i] ?? null, line[i] ?? null]),
    }}>
      {draw}
    </ChartFrame>
  );
}

/** A single stacked bar with its key. */
export function Stack({ parts, label }: { parts: { label: string; value: number; color: string }[]; label: string }) {
  const total = parts.reduce((a, p) => a + Math.max(p.value, 0), 0) || 1;
  const share = (value: number) => Math.max(value, 0) / total * 100;
  const draw = (bind: Bind) => (
    <div>
      <div className="stack">
        {parts
          .filter((p) => p.value > 0)
          .map((p) => (
            <span
              key={p.label}
              {...bind(`${p.label}: ${fmt(share(p.value), 2)}%`)}
              style={{ width: `${share(p.value)}%`, background: c(p.color) }}
            />
          ))}
      </div>
      <div className="stack-axis" aria-hidden="true"><span>0%</span><span>100%</span></div>
      <div className="stackkey">
        {parts.map((p) => (
          <span key={p.label}>
            <span className="sw" style={{ background: c(p.color) }} />
            {p.label} <span className="num">{fmt(share(p.value), 0)}%</span>
          </span>
        ))}
      </div>
    </div>
  );
  return (
    <ChartFrame compact title={label} data={{
      name: label, header: ["Category", "Share (%)"], rows: parts.map((p) => [p.label, share(p.value)]),
    }}>
      {draw}
    </ChartFrame>
  );
}

/** Several lines over a shared x axis (a week's dispatch, a tariff path). */
export function Lines({
  series,
  xLabels,
  yLabel,
  height = 160,
}: {
  series: { label: string; values: number[]; color: string; dashed?: boolean }[];
  xLabels?: { at: number; text: string }[];
  yLabel: string;
  height?: number;
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const h = height;
  const n = Math.max(...series.map((s) => s.values.length), 2);
  const all = series.flatMap((s) => s.values);
  const lo = Math.min(0, ...all);
  const hi = Math.max(...all, 1e-9);
  const px = (i: number) => 40 + (i / (n - 1)) * (W - 54);
  const py = (v: number) => 14 + (1 - (v - lo) / (hi - lo || 1)) * (h - 42);
  const yt = niceTicks(lo, hi, 3);
  const rows = Array.from({ length: Math.max(0, ...series.map((s) => s.values.length)) }, (_, i) => ({
    period: xLabels?.find((label) => label.at === i)?.text ?? i + 1,
    values: series.map((s) => s.values[i] ?? null),
  }));
  const halfStep = (px(1) - px(0)) / 2;
  const draw = (bind: Bind) => (
    <div>
      <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img">
        <ChartTitle text={`${yLabel}: ${some(series.map((s) => s.label))}`} />
        {yt.map((v) => (
          <g key={v}>
            <line className="grid" x1={40} x2={W - 14} y1={py(v)} y2={py(v)} />
            <text className="mono" x={36} y={py(v) + 4} textAnchor="end">
              {short(v)}
            </text>
          </g>
        ))}
        {series.map((s) => (
          <path
            key={s.label}
            d={s.values.map((v, i) => `${i ? "L" : "M"}${px(i)},${py(v)}`).join("")}
            fill="none"
            style={{ stroke: c(s.color) }}
            strokeWidth={1.8}
            strokeDasharray={s.dashed ? "4 3" : undefined}
          />
        ))}
        {rows.map(({ period, values }, i) => {
          const left = Math.max(px(0), px(i) - halfStep);
          const right = Math.min(px(n - 1), px(i) + halfStep);
          const tip = `${period}: ${series.map((s, j) => `${s.label} ${withUnit(values[j], yLabel)}`).join(", ")}`;
          return <rect key={i} className="ck-hover" x={left} y={14} width={right - left} height={h - 42} fill="transparent" {...bind(tip)} />;
        })}
        {(xLabels ?? []).map((l) => (
          <text key={`${l.at}${l.text}`} className="mono" x={px(l.at)} y={h - 10} textAnchor="middle">
            {l.text}
          </text>
        ))}
        <text x={4} y={10} style={{ fontSize: 10 }}>
          {yLabel}
        </text>
      </svg>
      <div className="stackkey">
        {series.map((s) => (
          <span key={s.label}>
            <span className="sw" style={{ background: c(s.color) }} />
            {s.label}
          </span>
        ))}
      </div>
    </div>
  );
  return (
    <ChartFrame compact title={yLabel} data={{
      name: yLabel,
      header: ["Period", ...series.map((s) => `${s.label} (${yLabel})`)],
      rows: rows.map(({ period, values }) => [period, ...values]),
    }}>
      {draw}
    </ChartFrame>
  );
}

/** Signed bars by year (cash flows), positive up, negative down. */
export function SignedBars({ values, label, color = "--oi-blue" }: { values: number[]; label: string; color?: string }) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const h = 160;
  const lo = Math.min(0, ...values);
  const hi = Math.max(0, ...values, 1e-9);
  const n = values.length;
  const px = (i: number) => 44 + (i / Math.max(n - 1, 1)) * (W - 60);
  const py = (v: number) => 22 + (1 - (v - lo) / (hi - lo || 1)) * (h - 48);
  const bw = Math.max(3, (W - 60) / Math.max(n, 1) - 3);
  const yt = niceTicks(lo, hi, 3);
  return (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img">
      <ChartTitle text={`${label}, by year`} />
      {yt.map((v) => (
        <g key={v}>
          <line className="grid" x1={44} x2={W - 14} y1={py(v)} y2={py(v)} />
          <text className="mono" x={40} y={py(v) + 4} textAnchor="end">
            {short(v)}
          </text>
        </g>
      ))}
      {values.map((v, i) => (
        <rect
          key={i}
          x={px(i) - bw / 2}
          y={Math.min(py(v), py(0))}
          width={bw}
          height={Math.abs(py(v) - py(0))}
          style={{ fill: c(v < 0 ? "--oi-vermillion" : color) }}
          opacity={0.75}
        />
      ))}
      {values.map((_, i) =>
        i % 5 === 0 ? (
          <text key={`t${i}`} className="mono" x={px(i)} y={h - 10} textAnchor="middle">
            {i}
          </text>
        ) : null,
      )}
      <text x={4} y={10} style={{ fontSize: 10 }}>
        {label}
      </text>
    </svg>
  );
}

export function Swatch({ color, kind = "box" }: { color: string; kind?: "box" | "line" | "dot" }): ReactNode {
  return <span className={`swatch${kind === "box" ? "" : ` ${kind}`}`} style={{ background: c(color) }} />;
}

export interface YearSeries {
  label: string;
  points: { year: number; value: number | null }[];
  color: string;
  dashed?: boolean;
  dots?: boolean; // a marker at each point (sparse series: epochs, a few years)
  right?: boolean; // read on the right axis
  hollowFrom?: number; // points from this year drawn hollow (projections)
}

/** Series by calendar year on a shared x axis, with an optional right axis, vertical
 * marks (a join, a first-lit year) and shaded spans (the overlap of two series, a
 * projection). Gaps (null) break a line. */
export function YearChart({
  series,
  yLabel,
  yRightLabel,
  marks = [],
  spans = [],
  height = 200,
  yFormat = short,
  yRightFormat = short,
  yMax,
}: {
  series: YearSeries[];
  yLabel: string;
  yRightLabel?: string;
  marks?: Mark[];
  spans?: { from: number; to: number; label: string; color?: string }[];
  height?: number;
  yFormat?: (v: number) => string;
  yRightFormat?: (v: number) => string;
  yMax?: number; // a fixed top for the left axis (shares: 1)
}) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const H = height;
  const markRows = Math.min(marks.length, 3);
  const PAD = { l: 44, r: yRightLabel ? 44 : 14, t: 18 + markRows * 11, b: 30 };
  const years = series.flatMap((s) => s.points.filter((p) => p.value !== null).map((p) => p.year));
  if (!years.length) return <div className="note">No data for {yLabel} over this polygon.</div>;
  const x0 = Math.min(...years, ...spans.map((s) => s.from));
  const x1 = Math.max(...years, ...spans.map((s) => s.to), x0 + 1);
  const vals = (right: boolean) =>
    series.filter((s) => Boolean(s.right) === right).flatMap((s) => s.points.map((p) => p.value ?? 0));
  const topL = yMax ?? Math.max(...vals(false), 1e-9) * 1.08;
  const topR = Math.max(...vals(true), 1e-9) * 1.08;
  const sx = (y: number) => PAD.l + ((y - x0) / (x1 - x0)) * (W - PAD.l - PAD.r);
  const sy = (v: number, right = false) => H - PAD.b - (v / (right ? topR : topL)) * (H - PAD.t - PAD.b);
  const path = (s: YearSeries) => {
    let d = "";
    let pen = false;
    for (const p of s.points) {
      if (p.value === null || !Number.isFinite(p.value)) {
        pen = false;
        continue;
      }
      d += `${pen ? "L" : "M"}${sx(p.year)},${sy(p.value, s.right)}`;
      pen = true;
    }
    return d;
  };
  const step = x1 - x0 > 30 ? 10 : x1 - x0 > 12 ? 5 : x1 - x0 > 6 ? 2 : 1;
  const xt: number[] = [];
  for (let y = Math.ceil(x0 / step) * step; y <= x1; y += step) xt.push(y);
  const shareAxis = yMax === 1 && !yRightLabel;
  const yearsWithValues = [...new Set(years)].sort((a, b) => a - b);
  const rows = yearsWithValues.map((year) => ({
    year,
    values: series.map((s) => s.points.find((p) => p.year === year)?.value ?? null),
  }));
  const draw = (bind: Bind) => (
    <div>
      <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={yLabel}>
        <ChartTitle text={`${yLabel} by year: ${some(series.map((s) => s.label))}`} />
        {spans.map((s) => (
          <g key={`s${s.from}${s.label}`}>
            <rect
              x={sx(s.from)}
              y={PAD.t - 4}
              width={Math.max(sx(s.to) - sx(s.from), 1)}
              height={H - PAD.b - PAD.t + 4}
              style={{ fill: c(s.color ?? "--ink-3") }}
              opacity={0.08}
            />
            <text x={sx(s.from) + 3} y={H - PAD.b - 4} style={{ fontSize: 9, fill: c("--ink-2") }}>
              {s.label}
            </text>
          </g>
        ))}
        {(shareAxis ? [0, 0.25, 0.5, 0.75, 1] : niceTicks(0, topL, 3)).map((v) => (
          <g key={`y${v}`}>
            <line className="grid" x1={PAD.l} x2={W - PAD.r} y1={sy(v)} y2={sy(v)} />
            <text className="mono" x={PAD.l - 5} y={sy(v) + 3} textAnchor="end">
              {yFormat(v)}
            </text>
          </g>
        ))}
        {yRightLabel &&
          niceTicks(0, topR, 3).map((v) => (
            <text key={`r${v}`} className="mono" x={W - PAD.r + 5} y={sy(v, true) + 3}>
              {yRightFormat(v)}
            </text>
          ))}
        {xt.map((y) => (
          <text key={`x${y}`} className="mono" x={sx(y)} y={H - PAD.b + 14} textAnchor="middle">
            {y}
          </text>
        ))}
        <text x={4} y={10} style={{ fontSize: 10 }}>
          {yLabel}
        </text>
        {yRightLabel && (
          <text x={W - 4} y={10} textAnchor="end" style={{ fontSize: 10 }}>
            {yRightLabel}
          </text>
        )}
        {series.map((s) => (
          <g key={s.label}>
            <path
              d={path(s)}
              fill="none"
              style={{ stroke: c(s.color) }}
              strokeWidth={1.8}
              strokeDasharray={s.dashed ? "4 3" : undefined}
            />
            {s.dots &&
              s.points
                .filter((p) => p.value !== null && Number.isFinite(p.value))
                .map((p) => {
                  const hollow = s.hollowFrom !== undefined && p.year >= s.hollowFrom;
                  return (
                    <circle
                      key={p.year}
                      cx={sx(p.year)}
                      cy={sy(p.value as number, s.right)}
                      r={3.2}
                      style={{ fill: hollow ? c("--bg") : c(s.color), stroke: c(s.color) }}
                      strokeWidth={1.5}
                    >
                      <title>{`${s.label}, ${p.year}: ${fmt(p.value as number)}`}</title>
                    </circle>
                  );
                })}
          </g>
        ))}
        {marks.map((m, i) => (
          <g key={`m${i}`}>
            <line
              x1={sx(m.x)}
              x2={sx(m.x)}
              y1={PAD.t - 4}
              y2={H - PAD.b}
              style={{ stroke: c(m.color ?? "--ink-3") }}
              strokeDasharray="3 3"
              strokeWidth={1.5}
            />
            <text
              x={sx(m.x) + (sx(m.x) > W - 120 ? -4 : 4)}
              y={12 + (i % 3) * 11 + 8}
              textAnchor={sx(m.x) > W - 120 ? "end" : "start"}
              style={{ fill: c(m.color ?? "--ink-2"), fontSize: 10, fontWeight: 600 }}
            >
              {m.label}
            </text>
          </g>
        ))}
        {rows.map(({ year, values }, i) => {
          const left = i === 0 ? PAD.l : (sx(rows[i - 1].year) + sx(year)) / 2;
          const right = i === rows.length - 1 ? W - PAD.r : (sx(year) + sx(rows[i + 1].year)) / 2;
          const tip = values.flatMap((value, j) => value === null ? [] : [
            `${series[j].label} ${shareAxis ? `${fmt(value * 100, 2)}%` : (series[j].right ? yRightFormat : yFormat)(value)}`,
          ]).join(", ");
          return <rect key={year} className="ck-hover" x={left} y={PAD.t} width={right - left} height={H - PAD.t - PAD.b} fill="transparent" {...bind(`${year}: ${tip}`)} />;
        })}
      </svg>
      <div className="stackkey">
        {series.map((s) => (
          <span key={s.label}>
            <span className="sw" style={{ background: c(s.color) }} />
            {s.label}
            {s.right ? " (right axis)" : ""}
          </span>
        ))}
      </div>
    </div>
  );
  return (
    <ChartFrame compact title={yLabel} data={{
      name: yLabel,
      header: ["Year", ...series.map((s) => `${s.label} (${shareAxis ? "%" : s.right ? yRightLabel ?? yLabel : yLabel})`)],
      rows: rows.map(({ year, values }) => [year, ...values.map((value) => shareAxis && value !== null ? value * 100 : value)]),
    }}>
      {draw}
    </ChartFrame>
  );
}
