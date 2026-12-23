// Portfolio's Programme: the batch's finished sites as a supply curve, each a step as wide as its
// connections and as high as its subsidy per connection at its affordable tariff (planner lens,
// present value), cheapest first. The reference lines are Nigeria's DARES grants (tagged R), for
// reading only; the line across is what the ask buys.

import { fmt, fmtCount } from "./Num";
import { useFitWidth } from "../charts/fitWidth";
import { ChartFrame, type Bind } from "../charts/frame";
import { usdLike, usdShort, type AllocationPolicy, type Ask, type ReadOff, type Step } from "../programme";

const DRAW_W = 620;
const LEAST_W = 480; // its labels' words fit from here
const H = 165;
const L = 48; // the y axis's labels
const R = 12;
const T = 18;
const B = 30; // the x axis's labels

export function SupplyCurve({ steps, refs, read, ask, allocationPolicy = "prefix" }: { steps: Step[]; refs: number[]; read: ReadOff; ask: Ask; allocationPolicy?: AllocationPolicy }) {
  const [W, fitRef] = useFitWidth(DRAW_W, LEAST_W);
  if (!steps.length) return <p className="note">No finished site of this batch has both figures on the planner&rsquo;s lens.</p>;
  const total = steps[steps.length - 1].to;
  const top = Math.max(...steps.map((s) => s.subsidy), ...refs, 1);
  const x = (c: number) => L + (c / total) * (W - L - R);
  const y = (v: number) => T + (1 - v / top) * (H - T - B);
  const path = steps.map((s) => `L${x(s.from)},${y(s.subsidy)} L${x(s.to)},${y(s.subsidy)}`).join(" ");
  const d = `M${x(0)},${y(0)} ${path} L${x(total)},${y(0)}`;
  const funded = read.funded;
  const exact = allocationPolicy === "exact";
  const area = exact
    ? funded.map((s) => `M${x(s.from)},${y(0)} L${x(s.from)},${y(s.subsidy)} L${x(s.to)},${y(s.subsidy)} L${x(s.to)},${y(0)} Z`).join(" ") || null
    : funded.length
    ? `M${x(0)},${y(0)} ${funded.map((s) => `L${x(s.from)},${y(s.subsidy)} L${x(s.to)},${y(s.subsidy)}`).join(" ")} L${x(read.connections)},${y(0)} Z`
    : null;
  // a budget buys whole sites: every connection of each, and says what is left
  const sites = `${read.all ? "all " : ""}${funded.length} ${funded.length === 1 ? "site" : "sites"}`;
  const label =
    ask.kind === "budget"
      ? `${usdShort(ask.usd)} buys all ${fmtCount(read.connections)} connections at ${sites}${read.left !== null ? `, ${usdLike(read.left, ask.usd)} left` : ""}`
      : `${fmtCount(read.connections)} connections at ${sites}`;
  const lx = x(read.connections);
  const draw = (bind: Bind) => (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="the batch's supply curve, planner lens" data-testid="supply-curve">
      {area && <path d={area} style={{ fill: "var(--oi-blue)", opacity: 0.16 }} />}
      {refs.map((v) => (
        <line key={v} x1={x(0)} x2={x(total)} y1={y(v)} y2={y(v)} style={{ stroke: "var(--reference)", strokeDasharray: "4 3" }} />
      ))}
      {refs.length > 0 && (
        // one label for the lines, above the highest: close together they would overprint
        <text x={x(total) - 2} y={y(Math.max(...refs)) - 3} textAnchor="end" style={{ fill: "var(--ink-3)" }}>
          R DARES {refs.map((v) => fmt(v)).join(" and ")}
        </text>
      )}
      <path d={d} style={{ fill: "none", stroke: "var(--ink)", strokeWidth: 1.5 }} />
      {steps.map((s) => (
        <rect key={s.n} x={x(s.from)} y={y(s.subsidy)} width={Math.max(1, x(s.to) - x(s.from))} height={y(0) - y(s.subsidy)} style={{ fill: "transparent" }}
          {...bind(`${s.name}: ${fmtCount(s.connections)} connections, USD ${fmt(s.subsidy)} per connection`)}>
          <title>{`${s.name}: ${fmtCount(s.connections)} connections, USD ${fmt(s.subsidy)} per connection`}</title>
        </rect>
      ))}
      {funded.length > 0 && (
        <g data-testid="supply-readoff">
          {!exact && <line x1={lx} x2={lx} y1={2} y2={y(0)} style={{ stroke: "var(--user)", strokeWidth: 2 }} />}
          <text x={exact ? x(total) : lx > W / 2 ? lx - 6 : lx + 6} y={11} textAnchor={exact || lx > W / 2 ? "end" : "start"} style={{ fill: "var(--ink-2)" }}>
            {label}
          </text>
        </g>
      )}
      <line x1={x(0)} x2={x(0)} y1={T} y2={y(0)} style={{ stroke: "var(--ink-3)" }} />
      <line x1={x(0)} x2={x(total)} y1={y(0)} y2={y(0)} style={{ stroke: "var(--ink-3)" }} />
      <text x={L - 4} y={y(top) + 4} textAnchor="end" className="mono" style={{ fill: "var(--ink-3)" }}>
        {fmt(top)}
      </text>
      <text x={L - 4} y={y(0)} textAnchor="end" className="mono" style={{ fill: "var(--ink-3)" }}>
        0
      </text>
      <text x={x(total)} y={H - 16} textAnchor="end" className="mono" style={{ fill: "var(--ink-3)" }}>
        {fmtCount(total)}
      </text>
      <text x={x(0)} y={H - 16} style={{ fill: "var(--ink-3)" }}>
        connections at each site&rsquo;s affordable tariff, cumulative
      </text>
      <text x={x(0)} y={H - 4} style={{ fill: "var(--ink-3)" }}>
        USD per connection, present value over the project&rsquo;s life, planner lens
      </text>
    </svg>
  );
  return (
    <ChartFrame compact title="Supply curve, planner lens" data={{
      name: "supply-curve",
      header: ["Site", "Connections", "Cumulative connections", "Present value per connection (USD)"],
      rows: steps.map((s) => [s.name, s.connections, s.to, s.subsidy]),
    }}>
      {draw}
    </ChartFrame>
  );
}
