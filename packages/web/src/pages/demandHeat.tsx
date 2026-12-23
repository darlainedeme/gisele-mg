// Demand's heat map on The day and the year, the demand step's download's squares
// coloured by the kWh a day their customers are expected to use (demandCells.ts). No building is
// drawn on it: households appear only in their squares.

import { useWorkingNotes } from "../workingNotes";
import { useEffect, useState } from "react";
import { PathLayer, PolygonLayer } from "@deck.gl/layers";
import { api } from "../api";
import { fmt, fmtGrouped } from "../components/Num";
import { cellRing } from "./FieldPlan";
import { FEW, type DemandCells, type DrawnCell, hatch, heatShare, mostlyFew, topKwh } from "./demandCells";
import { OI, type RGB, hex } from "./legends";

// pale for a quiet square to deep blue for the busiest, so the site's orange outline stays in
// sight over the squares
const STOPS: RGB[] = [[222, 235, 247], [66, 146, 198], [8, 48, 107]];
// a square with no figures: a light grey wash under grey strokes
const FEW_FILL: RGB = [200, 200, 200];
const FEW_LINE: RGB = [110, 110, 110];

/** A square's colour from its place on the ramp, 0 to 1. */
export function heatColor(t: number): RGB {
  const x = Math.min(Math.max(t, 0), 1) * (STOPS.length - 1);
  const k = Math.min(Math.floor(x), STOPS.length - 2);
  const f = x - k;
  return [0, 1, 2].map((i) => Math.round(STOPS[k][i] + (STOPS[k + 1][i] - STOPS[k][i]) * f)) as RGB;
}

// the download read once per run, the tab left and opened again reading none
const READ = new Map<string, Promise<unknown>>();

async function readDownload(runId: string): Promise<unknown> {
  const { blob } = await api.stepDownload(runId, "block3");
  return JSON.parse(await blob.text());
}

export type HeatState = { runId: string; data: unknown } | { runId: string; error: string } | null;

/** The demand step's download for the run, read while `on` (the tab is on screen). */
export function useDemandDownload(runId: string | null, on: boolean): HeatState {
  const [state, setState] = useState<HeatState>(null);
  useEffect(() => {
    if (!on || !runId || state?.runId === runId) return;
    let live = true;
    let p = READ.get(runId);
    if (!p) {
      p = readDownload(runId);
      READ.set(runId, p);
      p.catch(() => READ.delete(runId));
    }
    p.then(
      (data) => live && setState({ runId, data }),
      (e: unknown) => live && setState({ runId, error: e instanceof Error ? e.message : String(e) }),
    );
    return () => {
      live = false;
    };
  }, [runId, on, state?.runId]);
  return state?.runId === runId ? state : null;
}

/** The heat map's layers: each square shown in its colour, each few one washed grey and
 * hatched. */
export function heatLayers(d: DemandCells) {
  const top = topKwh(d);
  const few = d.cells.filter((c) => c.few);
  return [
    new PolygonLayer<DrawnCell>({
      id: "demand-heat",
      data: d.cells,
      getPolygon: (c) => cellRing(c.bounds),
      filled: true,
      stroked: true,
      getFillColor: (c) => (c.few ? ([...FEW_FILL, 70] as [number, number, number, number]) : ([...heatColor(heatShare(c.kwh_day ?? 0, top)), 200] as [number, number, number, number])),
      getLineColor: (c) => (c.few ? ([...FEW_LINE, 200] as [number, number, number, number]) : ([...OI.ink, 60] as [number, number, number, number])),
      getLineWidth: 1,
      lineWidthUnits: "pixels",
      pickable: true,
      autoHighlight: true,
      highlightColor: [42, 36, 32, 70],
      updateTriggers: { getFillColor: [top] },
    }),
    new PathLayer<[number, number][]>({
      id: "demand-heat-few",
      data: few.flatMap((c) => hatch(c.bounds)),
      getPath: (p) => p,
      getColor: [...FEW_LINE, 220] as [number, number, number, number],
      getWidth: 1,
      widthUnits: "pixels",
      pickable: false,
    }),
  ];
}

/** What a square holds, for the pointer: its figures, or why it has none. */
export function heatTooltip(c: DrawnCell | undefined, cellM: number, designYear: number | null = null): string | null {
  if (!c) return null;
  if (c.why === "held") return `No figures shown: held back with the squares of fewer than ${FEW} customer buildings, so theirs can't be worked out from the rest`;
  if (c.few) return `Fewer than ${FEW} customer buildings in this ${cellM} m square: no figures shown`;
  const n = c.rows ?? 0;
  const hh = c.households ?? 0;
  const head = `${fmtGrouped(n)} customer building${n === 1 ? "" : "s"}${hh ? `, ${fmtGrouped(hh)} household${hh === 1 ? "" : "s"}` : ""} · ${fmt(c.kwh_day ?? 0)} ${perDay(designYear)}`;
  // each class's part, where the run stored the surface
  const parts = (c.by_class ?? []).map(([k, v]) => `${k} ${fmt(v)}`);
  return parts.length ? `${head}\n${parts.join(", ")}` : head;
}

/** What a square's figure is: kWh a day in the design year, or, on a run that gives no design
 * year, the customers' expected use at the household decision. */
export const perDay = (designYear: number | null): string =>
  designYear !== null ? "kWh a day in the design year" : "kWh a day at the household decision";

export const heatHint = (cellM: number) =>
  `Point at a ${cellM} m square for what its customers use. A hatched square holds fewer than ${FEW} customer buildings and shows no figures.`;

/** The note under the legend: the server's where it serves 500 m squares, or a plain word
 * where most squares show nothing. */
export function heatNote(d: DemandCells): string | null {
  if (d.mapNote) return d.mapNote;
  if (mostlyFew(d)) return `Most of this site's ${d.cellM} m squares hold fewer than ${FEW} customer buildings, so most show no figures.`;
  return null;
}

export function HeatLegend({ d, state }: { d: DemandCells | null; state: HeatState }) {
  if (!d) {
    const text =
      state && "error" in state
        ? `The demand squares could not be read: ${state.error}`
        : state && "data" in state
          ? "This run's download holds no demand squares."
          : "Reading the demand squares.";
    return (
      <div data-testid="heat-legend">
        <b>Where the load sits</b>
        <div className="note">{text}</div>
      </div>
    );
  }
  const top = topKwh(d);
  const note = heatNote(d);
  return (
    <div data-testid="heat-legend">
      <b>Where the load sits</b>
      <div className="note" data-testid="heat-source" data-source={d.source ?? "download"}>
        Use in each {d.cellM} m square, {perDay(d.designYear)}
        {d.designYear !== null && ` (year ${d.designYear})`}
        {d.source === "surface" && ", every class: households, cooking, public buildings and productive use"}
      </div>
      <div className="stack" style={{ background: `linear-gradient(90deg, ${STOPS.map(hex).join(", ")})`, height: 10 }} />
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="note">0</span>
        <span className="note">{fmt(top / 4)}</span>
        <span className="note">{fmt(top)}</span>
      </div>
      <div className="item">
        <i
          className="swatch"
          style={{
            background: `repeating-linear-gradient(135deg, ${hex(FEW_LINE)} 0 1px, rgba(200,200,200,0.3) 1px 4px)`,
            border: `1px solid ${hex(FEW_LINE)}`,
          }}
        />
        fewer than {FEW} customer buildings: no figures{" "}
        <span className="note">
          {d.few} of {d.cells.length}
        </span>
      </div>
      {note && (
        <div className="note" data-testid="heat-note">
          {note}
        </div>
      )}
      <HeatHow designYear={d.designYear} basis={d.source === "surface" ? d.basis ?? null : null} />
    </div>
  );
}

/** How the squares are calculated, folded in the legend as on the panel's blocks. */
function HeatHow({ designYear, basis = null }: { designYear: number | null; basis?: string | null }) {
  const [open, setOpen] = useState(false);
  // a working note, as on the panel's blocks
  if (!useWorkingNotes()) return null;
  return (
    <>
      <button className="why" onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="heat-how">
        How this is calculated
      </button>
      {open && (
        <div className="why-box">
          {basis ? (
            <>
              {basis} Each square&apos;s figure is its year&apos;s kWh over 365. The colour runs on a square-root scale, so the many
              quiet squares are told apart.
            </>
          ) : (
          <>
          Each square holds the demand step's customer buildings in it, on the fixed 100 m lattice the downloads use. A square's
          share is its customers' expected use at the household decision, each home's chance of connecting included.
          {designYear !== null
            ? ` The squares are scaled by one factor so that all of them, the hatched ones included, add up to the design year's use a day, year ${designYear}, the figure Baseline gives and the plant is sized on.`
            : " The run gives no design year, so the squares show that expected use as it is."}{" "}
          The colour runs on a square-root scale, so the many quiet squares are told apart.
          </>
          )}
        </div>
      )}
    </>
  );
}
