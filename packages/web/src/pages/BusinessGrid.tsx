// The business model's two by three: the two lenses as rows whatever lens the top bar shows, and three
// columns, the subsidy at the tariff households can afford, the tariff where price and uptake meet, and
// the alternatives. Every figure is one the run stores; a ratio is computed here from two numbers on the
// same screen, never typed. The first column is the quick sizing's on a preview run, MicroGridsPy sizing
// only the verdict's point, so after its swap it is the page's one figure from the preview, tagged so
// (data-col="affordable"); on a run whose loop is on MicroGridsPy it is MicroGridsPy's, tagged so too.
// The board's DARES ratio stays out: the DARES grants are read with a batch's table only, so its second
// number is not on this screen.

import { businessAnswer } from "../answers";
import type { ReactNode } from "react";
import { askRow } from "../assumptionLink";
import { EngineTag, TagChip, fmt, fmtCount, type EngineName } from "../components/Num";
import { Tile } from "../components/ui";
import { LAYER_NAMES, comparisonDistances, distanceText, gridDistanceLabel, gridReading, layerReadingText, predictedFlagText, readingText, storedLayers } from "../gridDistances";
import type { Study } from "../study";
import type { Lens } from "../types";
import { at, num, str, type Rec } from "./common";
import type { Sizing } from "../sizing";
import { RwiMark } from "../components/RwiLicence";
import { SHORTFALL_LABEL, headlineFigure, perConnection } from "../grant";

/** One lens's row: its loop before and after MicroGridsPy's swap, and its block 9. */
export interface LensRow {
  lens: Lens;
  // the affordable tariff's figures, from the loop before the swap (the preview's sizing)
  // `subsidy`: the grant per connection, the headline; before the grant headline the tariff
  //            shortfall, which `beforeGrant` labels; `shortfall` beside it either way
  affordable: { tariff: number | null; connections: number | null; subsidy: number | null; shortfall?: number | null; beforeGrant?: boolean };
  // where price and uptake meet, or the tariff the loop settled on when they never meet
  point: { kind: "fixed_point" | "least_subsidy" | "least_gap" | "none"; tariff: number | null; subsidy: number | null; beforeGrant?: boolean };
  rate: number | null;
  placeholder: boolean;
  // how the placeholder rate is built, on its hover (a value names its basis in place)
  placeholderBasis?: string;
  minigrid: number | null;
  grid: number | null;
  gridDistances: Rec[];
  layers?: Rec[];
  predictedFlag?: string | null;
  // the break-even band the readings use and the headline layer's key
  band: unknown;
  headline: string | null;
  shs: number | null;
  shsStatus?: string | null;
  shsEligibility?: Rec[];
  winner: string | null;
  swapped: boolean;
}

export function lensRow(study: Study, lens: Lens): LensRow {
  const v = study.lensView(lens);
  const raw = (v.unswapped.affordability ?? {}) as Rec;
  const aff = (v.blocks.affordability ?? {}) as Rec;
  const b9 = (v.blocks.block9 ?? {}) as Rec;
  const status = str(aff, "status");
  const ls = at(aff, "least_subsidy") as Rec | null | undefined;
  const lg = at(aff, "least_gap") as Rec | null | undefined;
  const point: LensRow["point"] =
    status === "fixed_point"
      ? { kind: "fixed_point", tariff: num(aff, "fixed_point", "tariff_usd_kwh"), subsidy: null }
      : ls
        ? { kind: "least_subsidy", tariff: num(ls, "tariff_usd_kwh"), subsidy: headlineFigure(perConnection(ls)), beforeGrant: perConnection(ls).beforeGrant }
        : lg
          ? { kind: "least_gap", tariff: num(lg, "tariff_usd_kwh"), subsidy: null }
          : { kind: "none", tariff: null, subsidy: null };
  const coc = (at(b9, "cost_of_capital") ?? {}) as Rec;
  const gc = (at(b9, "grid_comparison") ?? {}) as Rec;
  const d0 = ((at(gc, "distances") ?? []) as Rec[])[0];
  const pc = perConnection(at(raw, "at_affordable"));
  return {
    lens,
    affordable: {
      tariff: num(raw, "at_affordable", "tariff_usd_kwh"),
      connections: num(raw, "at_affordable", "connections_year5"),
      subsidy: headlineFigure(pc),
      shortfall: pc.shortfall,
      beforeGrant: pc.beforeGrant,
    },
    point,
    rate: num(coc, "rate"),
    placeholder: Boolean(coc.placeholder),
    placeholderBasis: rateBasis(coc),
    minigrid: num(gc, "options", "minigrid", "per_connection_usd"),
    grid: d0 ? num(d0, "grid_per_connection_usd") : null,
    gridDistances: (gc.distances ?? []) as Rec[],
    layers: storedLayers(gc),
    predictedFlag: storedLayers(gc).length ? predictedFlagText(gc) : null,
    band: gc.breakeven_band_km,
    headline: str(gc, "headline_distance"),
    shs: num(gc, "options", "shs", "per_household_usd"),
    shsStatus: str(gc, "options", "shs", "status"),
    shsEligibility: gc.shs_eligibility as Rec[] | undefined,
    winner: str(gc, "winner_at_headline"),
    swapped: v.swapped,
  };
}

export function verdictPanel(study: Study, lens: Lens) {
  const row = lensRow(study, lens);
  return { ...row.affordable, sentence: businessAnswer(study.lenses.map(l => lensRow(study, l))) };
}

const LENS_WORDS: Record<Lens, string> = { planner: "Planner", investor: "Investor" };

// the solar home systems comparator's kit, a proxy until an eligibility check
const SHS_PROXY =
  "A proxy: block 9 prices the kit whose label in Wp of PV is nearest the household's service level in W of load, two different quantities, so nothing checks that the kit serves the load.";

export function KitMatrix({ rows }: { rows?: Rec[] }) {
  if (!rows?.length) return null;
  return (
    <section className="block">
      <h2>Solar home system kits by service level</h2>
      <div className="tw">
        <table className="t" data-testid="solar-kit-table">
          <thead><tr><th scope="col">Reference service</th><th scope="col">50 Wp kit</th><th scope="col">100 Wp kit</th><th scope="col">200 Wp kit</th><th scope="col">Present cost per household</th></tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <th scope="row">{String(r.service_w)} W, {String(r.kwh_month)} kWh/month</th>
                {(r.kits as Rec[]).map((c) => <td key={String(c.kit_row)}>{String(c.status)}</td>)}
                <td>{typeof r.per_household_usd === "number" ? `USD ${fmt(r.per_household_usd)}` : "no kit established"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// block 9's cheaper option at the headline distance, in words
const WINNER: Record<string, string> = { "mini-grid": "a mini-grid", grid: "the grid", shs: "solar home systems" };

/** The headline layer's verdict, named, read against the band: too close to call inside it, given
 * with the band; block 9's cheaper option where there is no band. */
function layerName(d: Rec): string {
  return d.key === "current" ? "mapped existing lines" : d.key === "gridfinder" ? "predicted lines (estimate)" : gridDistanceLabel(d);
}

function headlineVerdict(r: LensRow): string {
  if (r.layers?.length) {
    const layer = r.layers.find((x) => x.key === r.headline);
    const where = layer ? ` at ${LAYER_NAMES[String(layer.key)]}, the headline` : "";
    const reading = layer?.reading as string | undefined;
    return `${where}: ${reading === "too close to call" ? layerReadingText(layer!) : reading ? (WINNER[reading] ?? reading) : "none yet"}`;
  }
  const d = r.gridDistances.find((x) => x.key === r.headline);
  const where = d ? ` at ${layerName(d)}, the headline` : "";
  const reading = d ? gridReading(d.km, r.band) : null;
  if (reading === "too close to call") return `${where}: ${readingText(d?.km, r.band)}`;
  const word = reading ?? r.winner;
  return `${where}: ${word ? (WINNER[word] ?? word) : "none yet"}`;
}

/** The other layers' readings on one line, each named (gridfinder's predicted line). */
function otherReadings(r: LensRow): string | null {
  if (r.layers?.length) {
    const parts = r.layers.filter((d) => d.key !== r.headline && layerReadingText(d))
      .map((d) => `${LAYER_NAMES[String(d.key)]}: ${layerReadingText(d)}`);
    return parts.length ? parts.join("; ") : null;
  }
  const parts = comparisonDistances(r.gridDistances)
    .filter((d) => d.key !== r.headline && readingText(d.km, r.band))
    .map((d) => `${layerName(d)}: ${readingText(d.km, r.band)}`);
  return parts.length ? parts.join("; ") : null;
}

/** "3.7 times", from two numbers both on screen. */
function times(a: number | null, b: number | null): string | null {
  return a !== null && b !== null && b > 0 ? `${fmt(a / b, 1)} times the affordable tariff` : null;
}

function Money({ v, engine, unit = "" }: { v: number | null; engine: EngineName | null; unit?: string }): ReactNode {
  return (
    <span className="money">
      USD {v === null ? "–" : fmt(v, 0)}
      {unit}
      {v !== null && <TagChip tag="default" />}
      {v !== null && <EngineTag engine={engine} />}
    </span>
  );
}

/** The two by three, with the lenses the run holds as its rows. */
/** `rwi`: the affordable tariff reads the households' consumption, so its column's figures carry
 *        the relative wealth index's licence mark. */
export function BusinessGrid({ rows, sizing, study, rwi = false, onAssumptions }: { rows: LensRow[]; sizing: Sizing; study?: Study; rwi?: boolean; onAssumptions?: () => void }) {
  const affEngine: EngineName = sizing.state !== "absent" && sizing.runEngine === "mgpy" ? "MicroGridsPy" : "preview";
  const head = study && rows[0] ? verdictPanel(study, rows[0].lens) : rows[0]?.affordable;
  const predictedFlag = rows.find((r) => r.lens === "investor")?.predictedFlag;
  return (
    <div
      className="grid23"
      data-testid="business-grid"
    >
      <div className="gh" />
      <div className="gh" data-col="affordable">
        <b>At the affordable tariff</b>
        {head?.tariff !== null && head?.tariff !== undefined
          ? `USD ${fmt(head.tariff, 2)}/kWh${head.connections !== null ? ` · ${fmtCount(head.connections)} connections` : ""}`
          : "not computed in this run"}
      </div>
      <div className="gh">
        <b>The business model&rsquo;s tariff</b>
      </div>
      <div className="gh">
        <b>Against the alternatives</b>
        per connection
      </div>
      {rows.map((r) => {
        const affordable = study ? verdictPanel(study, r.lens) : r.affordable;
        const eng: EngineName = r.swapped ? "MicroGridsPy" : "preview";
        const ratePct = r.rate !== null ? `${fmt(r.rate * 100, 1)}%` : null;
        return [
          <div key={`${r.lens}-l`} className="rl">
            <b>{LENS_WORDS[r.lens]}</b>
            {r.lens === "planner"
              ? `public money${ratePct ? ` at ${ratePct}` : ""}`
              : (
                <span title={r.placeholder ? r.placeholderBasis : undefined}>
                  private capital{ratePct ? ` at ${ratePct}` : ""}
                </span>
              )}
            {onAssumptions && <button className="link" onClick={() => { askRow(r.lens === "planner" ? "finance.social_rate_real" : "finance."); onAssumptions(); }}>Rate assumptions</button>}
          </div>,
          <div key={`${r.lens}-a`} className="cell" data-col="affordable">
            <Tile
              label={affordable.beforeGrant ? SHORTFALL_LABEL : "grant per connection, present value"}
              value={affordable.subsidy}
              unit="USD"
              tag="default"
              engine={affEngine}
              mark={rwi ? <RwiMark /> : undefined}
              digits={0}
              sub={[
                head && r.affordable.tariff !== null && r.affordable.tariff !== head.tariff
                  ? `at USD ${fmt(r.affordable.tariff, 3)}/kWh on this lens`
                  : "",
                // beside the grant, one line, never called a grant, a subsidy or a funding need; a
                // study from before the grant says so once, under the grid
                !affordable.beforeGrant && affordable.shortfall !== null && affordable.shortfall !== undefined
                  ? `USD ${fmt(affordable.shortfall, 0)}, ${SHORTFALL_LABEL}`
                  : "",
              ]
                .filter(Boolean)
                .join("; ") || undefined}
            />
          </div>,
          <div key={`${r.lens}-p`} className="cell">
            {r.point.kind === "fixed_point" ? (
              <Tile
                label="Cost-covering tariff"
                value={r.point.tariff}
                unit="USD/kWh"
                tag="default"
                engine={eng}
                digits={3}
                sub={times(r.point.tariff, r.affordable.tariff) ?? undefined}
              />
            ) : r.point.kind === "least_subsidy" ? (
              <Tile
                label={r.point.beforeGrant ? `${SHORTFALL_LABEL}, per connection` : "Smallest grant per connection"}
                value={r.point.subsidy}
                unit="USD"
                tag="default"
                engine={eng}
                digits={0}
                sub={r.point.tariff !== null ? `at the least-subsidy tariff of USD ${fmt(r.point.tariff, 3)}/kWh` : undefined}
              />
            ) : r.point.kind === "least_gap" ? (
              <Tile
                label="Least-gap tariff"
                value={r.point.tariff}
                unit="USD/kWh"
                tag="default"
                engine={eng}
                digits={3}
              />
            ) : (
              <div className="note">No tariff was recorded on this lens.</div>
            )}
          </div>,
          <div key={`${r.lens}-x`} className="cell alt">
            {r.lens === "planner" ? (
              <>
                <div>
                  mini-grid <Money v={r.minigrid} engine={eng} />
                </div>
                <div>
                  grid <Money v={r.grid} engine={eng} />{" "}
                  <span className="note">
                    (site edge: {r.layers?.length
                      ? r.layers.map((d) => `${LAYER_NAMES[String(d.key)]} ${distanceText(d.km)}, ${String(d.reading ?? "not assessed")}`).join("; ")
                      : comparisonDistances(r.gridDistances).map((d) => `${d.key === "current" ? "mapped existing lines" : gridDistanceLabel(d)}: ${distanceText(d.km)}`).join("; ")})
                  </span>
                </div>
                <div>
                  solar home system {r.shsStatus === "not established" ? "no kit established" : <Money v={r.shs} engine={eng} />}{" "}
                  {r.shsStatus ? <span className="note">per household, checked against the reference service</span> : <span className="note" title={SHS_PROXY}>
                    per household, lower service, a proxy kit
                  </span>}
                </div>
              </>
            ) : (
              <>
                <div title="the cheaper of grid and mini-grid at this lens's cost of capital">
                  <b>Verdict</b>
                  {headlineVerdict(r)}
                </div>
                {!r.predictedFlag && <div className="note">{otherReadings(r) ?? "the cheaper of grid and mini-grid at this lens's cost of capital"}</div>}
                {r.shsStatus && <div>solar home system {r.shsStatus === "not established" ? "no kit established" : <Money v={r.shs} engine={eng} />} per household</div>}
              </>
            )}
          </div>,
        ];
      })}
      {predictedFlag && <div className="note grid-route-note" data-testid="predicted-grid-flag">{predictedFlag}</div>}
    </div>
  );
}

/** The investor's placeholder rate in plain words, from its parts: a loan's rate for a share of
 * the money, after tax, and equity's for the rest (no formula, no internal name). Where the record has no parts, it says only that the rate is a placeholder. */
export function rateBasis(coc: Rec): string {
  const c = (coc.components ?? {}) as Record<string, unknown>;
  const n = (k: string) => (typeof c[k] === "number" ? (c[k] as number) : null);
  const [d, kd, ke, t] = [n("debt_share"), n("cost_of_debt_real"), n("cost_of_equity_real"), n("corporate_tax_rate")];
  const pct = (x: number) => `${Math.round(x * 1000) / 10}%`;
  const parts =
    d !== null && kd !== null && ke !== null && t !== null
      ? `It blends a loan at ${pct(kd)} a year for ${pct(d)} of the money, after ${pct(t)} tax, with equity at ${pct(ke)} for the rest, all after inflation. `
      : "";
  return `${parts}Each figure is a placeholder until the country's own rates are sourced.`;
}
