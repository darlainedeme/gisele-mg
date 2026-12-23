// Walk the line: each feeder's longest branch pole by pole, the ground under each pole as a
// profile, and the steepest spans. Every figure is read from what the run serves
// (model3d/walkLine.ts); no height or slope is judged here, and the page shows the profile and
// nothing more.

import { useEffect, useState } from "react";
import { ChartFrame } from "../charts/frame";
import { fmt } from "../components/Num";
import { PlannedHere } from "../components/Planned";
import { apiUrl } from "../api";
import { heightGrid, walkWords, type HeightGrid, type Walk } from "../model3d/walkLine";
import type { Model3DTerrain } from "../model3d/scene";
import { useFitWidth } from "../charts/fitWidth";

/** The terrain image's heights for the run, read once while the tab is open. */
export function useHeightGrid(runId: string | null, terrain: Model3DTerrain | null, on: boolean): { grid: HeightGrid | null; error: string | null } {
  const [got, setGot] = useState<{ runId: string; grid: HeightGrid | null; error: string | null } | null>(null);
  const image = terrain?.available ? terrain.image : undefined;
  const bounds = terrain?.bounds;
  useEffect(() => {
    if (!on || !runId || !image || !bounds || got?.runId === runId) return;
    let live = true;
    heightGrid(apiUrl(image), {}, bounds)
      .then((grid) => live && setGot({ runId, grid, error: null }))
      .catch((e: unknown) => live && setGot({ runId, grid: null, error: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [on, runId, image, bounds, got?.runId]);
  return got && got.runId === runId ? got : { grid: null, error: null };
}

const DRAW_W = 560;
const H = 180;
const M = { l: 44, r: 12, t: 12, b: 30 };

/** The profile: the ground under each pole along the branch, each pole a mark to click. */
function Profile({ walk, chosen, choose }: { walk: Walk; chosen: number | null; choose: (n: number) => void }) {
  const [W, fitRef] = useFitWidth(DRAW_W);
  const heights = walk.poles.map((p) => p.ground_m).filter((z): z is number => z !== null);
  if (!heights.length) return null;
  const lo = Math.floor(Math.min(...heights) - 2);
  const hi = Math.ceil(Math.max(...heights) + 2);
  const span = Math.max(1, walk.poles[walk.poles.length - 1].along_m);
  const x = (m: number) => M.l + (m / span) * (W - M.l - M.r);
  const y = (z: number) => M.t + (1 - (z - lo) / (hi - lo)) * (H - M.t - M.b);
  const pts = walk.poles.filter((p) => p.ground_m !== null);
  const rows = walk.poles.map((p, i) => {
    const s = walk.spans[i];
    return [p.n, Math.round(p.along_m), p.ground_m === null ? null : Math.round(p.ground_m * 10) / 10, s ? Math.round(s.length_m) : null, s?.rise_m == null ? null : Math.round(s.rise_m * 10) / 10, s?.slope_pct == null ? null : Math.round(s.slope_pct * 10) / 10];
  });
  const title = `Feeder ${walk.feeder + 1}: the ground under each pole`;
  return (
    <ChartFrame
      title={title}
      data={{ name: `walk-f${walk.feeder + 1}`, header: ["Pole", "Distance along the line (m)", "Ground height (m)", "Span to the next pole (m)", "Rise to the next pole (m)", "Slope to the next pole (%)"], rows }}
    >
      {(bind) => (
        <svg ref={fitRef} width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}, ${fmt(lo)} to ${fmt(hi)} m`} data-testid="walk-profile">
          <line x1={M.l} y1={H - M.b} x2={W - M.r} y2={H - M.b} stroke="#8a8a86" />
          <line x1={M.l} y1={M.t} x2={M.l} y2={H - M.b} stroke="#8a8a86" />
          <text x={M.l - 6} y={y(hi) + 4} textAnchor="end" fontSize="11">{fmt(hi)} m</text>
          <text x={M.l - 6} y={y(lo) + 4} textAnchor="end" fontSize="11">{fmt(lo)} m</text>
          <text x={M.l} y={H - 8} fontSize="11">0 m</text>
          <text x={W - M.r} y={H - 8} textAnchor="end" fontSize="11">{fmt(span)} m along the line</text>
          <polyline fill="none" stroke="#0072b2" strokeWidth="2" points={pts.map((p) => `${x(p.along_m)},${y(p.ground_m as number)}`).join(" ")} />
          {pts.map((p) => {
            const s = walk.spans[p.n - 1];
            const tip = `Pole ${p.n}: ${fmt(p.ground_m as number, 1)} m above sea level, ${fmt(p.along_m)} m along the line${s && s.slope_pct !== null ? `; to pole ${s.to}, ${fmt(s.length_m)} m at ${fmt(s.slope_pct, 1)}%` : ""}`;
            const b = bind(tip);
            return (
              <circle
                key={p.n}
                cx={x(p.along_m)}
                cy={y(p.ground_m as number)}
                r={chosen === p.n ? 6 : 3.5}
                fill={chosen === p.n ? "#000" : "#0072b2"}
                stroke="#fff"
                data-pole={p.n}
                {...b}
                onClick={(e) => {
                  b.onClick(e);
                  choose(p.n);
                }}
              />
            );
          })}
        </svg>
      )}
    </ChartFrame>
  );
}

/** The tab's panel: the feeder chosen, its line in words, the profile and its steepest spans. */
export function WalkPanel({ walks, feeder, setFeeder, chosen, choose, heights, polesNote }: {
  walks: Walk[];
  feeder: number | null;
  setFeeder: (f: number) => void;
  chosen: number | null;
  choose: (n: number) => void;
  heights: { grid: HeightGrid | null; error: string | null };
  polesNote: string | null;
}) {
  const walk = walks.find((w) => w.feeder === feeder) ?? walks[0];
  if (!walk) {
    return (
      <section className="block" data-testid="walk-line">
        <p>{heights.error ? `The ground under the poles could not be read: ${heights.error}.` : "Reading the feeders, the poles and the ground for this run."}</p>
        <PlannedHere page="model3d" tab="walk-the-line" />
      </section>
    );
  }
  const steepest = walk.spans.filter((s) => s.slope_pct !== null).sort((a, b) => Math.abs(b.slope_pct as number) - Math.abs(a.slope_pct as number)).slice(0, 3);
  return (
    <section className="block" data-testid="walk-line">
      <p>
        {walks.length} {walks.length === 1 ? "feeder" : "feeders"}, each walked pole by pole from the power house along its longest branch. Choose a pole on
        the profile and the view moves to it.
      </p>
      <label className="field">
        Walk{" "}
        <select aria-label="Feeder" data-testid="walk-feeder" value={walk.feeder} onChange={(e) => setFeeder(Number(e.target.value))}>
          {walks.map((w) => (
            <option key={w.feeder} value={w.feeder}>
              Feeder {w.feeder + 1}, {w.poles.length} poles
            </option>
          ))}
        </select>
      </label>
      <p data-testid="walk-words">{walkWords(walk)}</p>
      <Profile walk={walk} chosen={chosen} choose={choose} />
      {steepest.length > 0 && (
        <table className="t" data-testid="walk-steepest">
          <caption>The steepest spans on this branch</caption>
          <thead>
            <tr>
              <th scope="col">Poles</th>
              <th scope="col">Span</th>
              <th scope="col">Rise</th>
              <th scope="col">Slope</th>
            </tr>
          </thead>
          <tbody>
            {steepest.map((s) => (
              <tr key={`${s.from}-${s.to}`}>
                <th scope="row">
                  <button className="linklike" onClick={() => choose(s.from)}>
                    {s.from} to {s.to}
                  </button>
                </th>
                <td className="num">{fmt(s.length_m)} m</td>
                <td className="num">{s.rise_m === null ? "" : `${s.rise_m > 0 ? "+" : ""}${fmt(s.rise_m, 1)} m`}</td>
                <td className="num">{s.slope_pct === null ? "" : `${fmt(Math.abs(s.slope_pct), 1)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="note">
        The ground heights are read at each pole from the terrain image the 3D view draws, Ground height (30 m) from Copernicus and the
        European Space Agency, a surface model, so trees and roofs count as ground; a span&apos;s slope is its rise over its length along the line. {polesNote ? `${polesNote}.` : ""}
      </p>
      <PlannedHere page="model3d" tab="walk-the-line" />
    </section>
  );
}
