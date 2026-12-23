// A batch's sites by their subsidy per connection at each site's own affordable tariff, smallest
// first, with the reference lines (tagged R) and the user's threshold drawn across. The bars are
// the lines' own quantity. A site where price and uptake also meet, at a higher tariff, is marked
// with that tariff.

import { SUBSIDY_LABEL, fixedPointTariff, type Lens } from "../batch";
import { SHORTFALL_LABEL_CAP, rowBeforeGrant, rowFigure } from "../grant";
import type { BatchRow } from "../types";
import { fmt } from "./Num";
import { useFitWidth } from "../charts/fitWidth";
import { ChartFrame, type Bind } from "../charts/frame";

const DRAW_W = 620;
const LEAST_W = 480; // its names, figures and markers stand clear of one another from here

/** The axis's top: the largest bar, unless some stand far above the rest (a site with a
 * handful of connections), above 2.5 times the 85th percentile of five or more bars; those
 * are drawn to the edge and marked. */
export function axisTop(values: number[], refs: number[], threshold: number | null): number {
  const sorted = [...values].sort((a, b) => a - b);
  let base = sorted.length ? sorted[sorted.length - 1] : 0;
  if (sorted.length >= 5) {
    const limit = 2.5 * sorted[Math.floor(0.85 * (sorted.length - 1))];
    const inliers = sorted.filter((v) => v <= limit);
    if (limit > 0 && inliers.length) base = inliers[inliers.length - 1];
  }
  return Math.max(base, ...refs, threshold ?? 0, 1);
}

export function SubsidyChart({ rows, refs, threshold, lens = "planner" }: { rows: BatchRow[]; refs: number[]; threshold: number | null; lens?: Lens }) {
  const [W, fitRef] = useFitWidth(DRAW_W, LEAST_W);
  const bars = rows
    .filter((r) => r.status === "done" && rowFigure(r, lens) !== null)
    .map((r) => ({ name: r.name ?? `site ${r.n}`, sub: rowFigure(r, lens) as number, meets: fixedPointTariff(r, lens) }))
    .sort((a, b) => a.sub - b.sub);
  if (!bars.length) return <p className="note">No finished site has a grant per connection at its affordable tariff on this lens.</p>;
  // a batch computed before the grant headline is drawn on its tariff shortfall, so named
  const before = rows.filter((r) => r.status === "done").every((r) => rowBeforeGrant(r, lens));
  const label = before ? `${SHORTFALL_LABEL_CAP} per connection at the site's affordable tariff, USD` : SUBSIDY_LABEL;
  const lw = 150;
  const rh = 18;
  const top = 18;
  const axis = 30;
  const h = top + bars.length * rh + 6 + axis;
  const max = axisTop(bars.map((b) => b.sub), refs, threshold);
  const bw = W - lw - 180;
  const x = (v: number) => lw + (Math.min(Math.max(0, v), max) / max) * bw;
  const draw = (bind: Bind) => (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label={`${label}, ${lens} lens, by site`}>
      {refs.map((v) => (
        <g key={v}>
          <line x1={x(v)} x2={x(v)} y1={top - 4} y2={h - 4 - axis} style={{ stroke: "var(--reference)", strokeDasharray: "4 3" }} />
          <text x={x(v) + 3} y={11} style={{ fill: "var(--ink-3)" }}>
            R {fmt(v)}
          </text>
        </g>
      ))}
      {threshold !== null && <line x1={x(threshold)} x2={x(threshold)} y1={top - 4} y2={h - 4 - axis} style={{ stroke: "var(--user)", strokeWidth: 2 }} />}
      {bars.map((b, i) => {
        const y = top + i * rh;
        const over = b.sub > max;
        const end = x(b.sub);
        const label = `${fmt(b.sub)}${over ? " »" : ""}`;
        const tip = `${b.name}: USD ${fmt(b.sub)} per connection at its affordable tariff, present value, ${lens} lens` +
          (b.meets === null ? "" : `, cost-covering tariff USD ${fmt(b.meets, 3)}/kWh`);
        return (
          <g key={`${b.name}${i}`} {...bind(tip)}>
            <title>
              {`${b.name}: USD ${fmt(b.sub)} per connection at its affordable tariff, present value, ${lens} lens` +
                (b.meets !== null ? `; cost-covering tariff USD ${fmt(b.meets, 3)}/kWh` : "")}
            </title>
            <text x={0} y={y + 12}>
              {b.name.length > 24 ? `${b.name.slice(0, 23)}…` : b.name}
            </text>
            <rect x={lw} y={y + 3} width={Math.max(2, end - lw)} height={11} rx={2} style={{ fill: "var(--oi-blue)" }} />
            <text className="mono" x={end + 5} y={y + 12}>
              {label}
            </text>
            {b.meets !== null && (
              <text x={end + 12 + label.length * 6.5} y={y + 12} style={{ fill: "var(--ink-2)" }} data-testid="meets-marker">
                ◆ meets at {fmt(b.meets, 2)}
              </text>
            )}
          </g>
        );
      })}
      <text x={lw} y={h - 16} style={{ fill: "var(--ink-3)" }} data-testid="subsidy-axis">
        {before ? `${SHORTFALL_LABEL_CAP} per connection at each site's affordable tariff, USD` : "Grant per connection at each site's affordable tariff, USD, present value"}
      </text>
      <text x={lw} y={h - 4} style={{ fill: "var(--ink-3)" }}>
        {`◆ price and uptake also meet at that tariff, USD/kWh; ${lens} lens`}
      </text>
    </svg>
  );
  return (
    <ChartFrame compact title={`${label}, ${lens} lens, by site`} data={{
      name: `funding-by-site-${lens}`,
      header: ["Site", `${label} (USD)`, "Cost-covering tariff (USD/kWh)"],
      rows: bars.map((b) => [b.name, b.sub, b.meets]),
    }}>
      {draw}
    </ChartFrame>
  );
}
