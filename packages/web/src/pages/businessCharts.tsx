import type { ComponentProps } from "react";
import { BandChart as LegacyBandChart } from "../components/charts";
import { useFitWidth } from "../charts/fitWidth";
import { ChartFrame, paint, short, type Cell } from "../charts/frame";

/** Keep the saved search points, band and price markers, with exact values and a CSV. */
export function BusinessBandChart(props: ComponentProps<typeof LegacyBandChart>) {
  const { x, p10, p50, p90, xLabel, yLabel, marks = [], points = [], height = 210, logX = false, yMax } = props;
  const [width, fitRef] = useFitWidth(500);
  const pad = { l: 48, r: 15, t: marks.length ? 62 : 22, b: 36 };
  const tx = (n: number) => logX ? Math.log10(Math.max(n, 1e-6)) : n;
  const xs = [...x, ...marks.map((m) => m.x), ...points.map((p) => p.x)].map(tx);
  const low = Math.min(...xs);
  const high = Math.max(...xs);
  const top = yMax ?? Math.max(...p90, ...points.map((p) => p.y), 1e-9) * 1.05;
  const sx = (n: number) => pad.l + (tx(n) - low) / (high - low || 1) * (width - pad.l - pad.r);
  const sy = (n: number) => height - pad.b - n / top * (height - pad.t - pad.b);
  const path = (ys: number[]) => ys.map((n, i) => `${i ? "L" : "M"}${sx(x[i])},${sy(n)}`).join(" ");
  const area = `${path(p90)} ${[...p10].reverse().map((n, i) => `L${sx(x[x.length - 1 - i])},${sy(n)}`).join(" ")} Z`;
  const xf = props.xFormat ?? short;
  const yf = props.yFormat ?? short;
  const exact = (n: number) => String(Number(n.toPrecision(12)));
  const exactY = (n: number) => yMax === 1 ? `${exact(n * 100)}%` : exact(n);
  const rows: Cell[][] = x.map((n, i) => ["Range", n, p10[i], p50[i], p90[i]]);
  rows.push(...points.map((p): Cell[] => [p.label ?? "Search point", p.x, null, p.y, null]));
  rows.push(...marks.map((m): Cell[] => [m.label, m.x, null, null, null]));
  return <ChartFrame title={`${yLabel} against the tariff`} data={{ name: yLabel, header: ["Reading", xLabel, "Lower", "Central", "Upper"], rows }}>
    {(bind) => <svg ref={fitRef} className="chart" viewBox={`0 0 ${width} ${height}`} width="100%" role="img" aria-label={`${yLabel} against ${xLabel}`}>
      {[0, .25, .5, .75, 1].map((p) => <g key={p}><line className="ck-grid" x1={pad.l} x2={width - pad.r} y1={sy(top * p)} y2={sy(top * p)} /><text className="ck-tick" x={pad.l - 5} y={sy(top * p) + 3} textAnchor="end">{yf(top * p)}</text></g>)}
      <path d={area} fill="var(--oi-blue)" opacity={.12} /><path d={path(p50)} fill="none" stroke="var(--oi-blue)" strokeWidth={2} />
      {x.map((n, i) => <g key={i} {...bind(`${xLabel}: ${exact(n)}; ${yLabel}: ${exactY(p50[i])}; range ${exactY(p10[i])} to ${exactY(p90[i])}`)}>
        <rect x={sx(n) - 7} y={pad.t} width={14} height={height - pad.t - pad.b} fill="transparent" />
        <circle cx={sx(n)} cy={sy(p50[i])} r={3} fill="var(--oi-blue)" />
        {(i === 0 || i === x.length - 1 || i % Math.max(1, Math.ceil(x.length / 5)) === 0) && <text className="ck-tick" x={sx(n)} y={height - pad.b + 15} textAnchor="middle">{xf(n)}</text>}
      </g>)}
      {marks.map((m, i) => <g key={`m${i}`} {...bind(`${m.label}: ${exact(m.x)} ${xLabel}`)}>
        <line x1={sx(m.x)} x2={sx(m.x)} y1={pad.t - 5} y2={height - pad.b} stroke={paint(m.color, i)} strokeDasharray="3 3" />
        <text className="ck-tick" x={sx(m.x)} y={16 + i % 3 * 14} textAnchor={sx(m.x) > width / 2 ? "end" : "start"}>{m.label}</text>
      </g>)}
      {points.map((p, i) => <g key={`p${i}`} {...bind(`${p.label ?? "Search point"}: ${exact(p.x)} ${xLabel}, ${exactY(p.y)} ${yLabel}`)}><circle cx={sx(p.x)} cy={sy(p.y)} r={5} fill={paint(p.color, i)} />{p.label && <text className="ck-tick" x={sx(p.x)} y={sy(p.y) - 8} textAnchor={sx(p.x) > width / 2 ? "end" : "start"}>{p.label}</text>}</g>)}
      <text className="ck-tick" x={width / 2} y={height - 3} textAnchor="middle">{xLabel}</text>
    </svg>}
  </ChartFrame>;
}
