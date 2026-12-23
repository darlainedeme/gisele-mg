// The crops grown within 10 km as one chart. Its title is the finding, the key names each group by
// the machine that processes it, a stacked bar gives each group's share of the harvest, and a bar
// for every crop the run holds gives its tonnes and share, coloured by its group. The chart kit's
// frame gives the hover and tap values and the CSV.

import { fmt } from "../components/Num";
import { useFitWidth } from "../charts/fitWidth";
import { ChartFrame, paint, type Bind } from "../charts/frame";
import type { CropFeeds } from "./cropFeeds";

const DRAW_W = 400;
const LW = 96; // the crop's name
const AFTER = 104; // room for "31,976 t 57%" after the bar
const RH = 22;
const TOP = 30; // the stacked bar, then a gap

const share = (v: number, total: number) => (total > 0 ? (v / total) * 100 : 0);
const pctText = (s: number, v: number) => (s < 1 && v > 0 ? "<1" : String(Math.round(s)));

export function CropsChart({ feeds }: { feeds: CropFeeds }) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const BW = W - LW - AFTER;
  const { groups, rows, total, finding } = feeds;
  const h = TOP + rows.length * RH + 17;
  const draw = (bind: Bind) => {
    let x = LW;
    return (
      <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${h}`} width="100%" role="img" data-testid="crops-chart">
        <title>{finding}</title>
        {/* each group's share of the harvest, on the same 0 to 100% axis as the bars */}
        <text x={0} y={15}>All crops</text>
        {groups.map((g) => {
          const w = (share(g.t_yr, total) / 100) * BW;
          const tip = `${g.feed.label}: ${fmt(g.t_yr)} t a year, ${fmt(share(g.t_yr, total), 1)}%`;
          const at = x;
          x += w;
          return (
            <rect key={g.feed.key} {...bind(tip)} x={at} y={4} width={Math.max(w, 1)} height={14} style={{ fill: paint(g.feed.color, 0) }}>
              <title>{tip}</title>
            </rect>
          );
        })}
        {rows.map((r, i) => {
          const y = TOP + i * RH;
          const s = share(r.value, total);
          const bl = Math.max(2, (s / 100) * BW);
          const group = groups.find((g) => g.rows.some((c) => c.crop === r.label));
          const tip = `${r.label}, ${group ? group.feed.label.toLowerCase() : "a crop"}: ${fmt(r.value)} t a year, ${fmt(s, 2)}%`;
          return (
            <g key={r.label} data-crop={r.label} {...bind(tip)}>
              <title>{tip}</title>
              <text x={0} y={y + 15}>{r.label}</text>
              <rect x={LW} y={y + 4} width={bl} height={14} rx={3} style={{ fill: paint(r.color, 0) }} />
              <text className="mono" x={LW + bl + 6} y={y + 15}>
                {fmt(r.value)} t<tspan style={{ fill: "var(--ink-3)" }}> {pctText(s, r.value)}%</tspan>
              </text>
            </g>
          );
        })}
        <g className="mono">
          <line className="grid" x1={LW} x2={LW + BW} y1={h - 13} y2={h - 13} />
          <text x={LW} y={h - 2}>0%</text>
          <text x={LW + BW} y={h - 2} textAnchor="end">100%</text>
        </g>
      </svg>
    );
  };
  return (
    <ChartFrame
      title={finding}
      legend={groups.map((g) => ({ label: g.feed.label, color: paint(g.feed.color, 0) }))}
      note={groups.some((g) => g.feed.key === "cassava") ? "Tonnes as harvested: fresh cassava roots are mostly water, so their weight overstates cassava beside dry grain." : undefined}
      data={{
        name: "crops-within-10-km",
        header: ["Crop", "Processed by", "Tonnes a year", "Share (%)"],
        rows: groups.flatMap((g) => g.rows.map((r) => [r.crop, g.feed.label, r.t_yr, share(r.t_yr, total)])),
      }}
    >
      {draw}
    </ChartFrame>
  );
}
