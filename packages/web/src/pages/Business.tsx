// Page 11, Business model (walkthrough s10, UX v2): what tariff pays for it, who can
// afford it, and what closes the gap? The affordability loop lands here.

import { MinigridNotice, useMinigrids } from "../minigrids";
import { breakevenRouteText, breakevenSensitivityRows, distanceText, gridDistanceLabel, gridVerdict, layerRows, predictedFlagText, readingText, storedLayers } from "../gridDistances";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api";
import { businessTariffRelationship, lensGapSentence, type LensGap } from "../answers";
import { useViews } from "../views";
import { bandLine, breachLine, localRate, localTile, minimumCoverWords, regulatorLine } from "../viewLines";
import { splitBranch } from "../lens";
import { FINISHED, type Study } from "../study";
import type { Mark } from "../components/charts";
import { BusinessBandChart as BandChart } from "./businessCharts";
import { BarChart, LineChart } from "../charts/kit";
import { TagChip, fmt, fmtCount, fmtShare } from "../components/Num";
import { PriceDate, benchmarkPriceKey, usePriceDateText } from "../components/PriceDate";
import type { Tag } from "../types";
import { AllOutputs, Callout, InFull, KV, PageHead, Tile, type KvRow } from "../components/ui";
import { siteLayer } from "../map/MapView";
import { useCutsDrawn } from "../drawnAt";
import { BankabilityTab } from "./Bankability";
import { BusinessGrid, KitMatrix, lensRow, verdictPanel } from "./BusinessGrid";
import { GrantLedgers } from "./GrantLedgers";
import { irrigationPointsLine } from "../irrigationPoints";
import { RateScenarios } from "./RateScenarios";
import type { PageProps } from "../App";
import { BlockWait, at, band, num, pct, str, val, type Rec } from "./common";
import { LoopVerdict, leastSubsidyFlag, leastSubsidySub, unboundedLine } from "./loop";
import { AffordabilityLines } from "./affordability";
import { wealthReadsIndex } from "../rwiCredit";
import { BEFORE_GRANT, SHORTFALL_LABEL, SHORTFALL_LABEL_CAP, headlineFigure, perConnection } from "../grant";
import { operatorLine } from "../instalments";
import { paymentLines } from "../payment";
import { ServedSensitivityLine } from "./servedRuleLive";
import { COSTED_ANNUAL } from "../sizing";
import { PowerCheckNotice, pageEngine, useSizing } from "./sizing";
import { Legend, designLayers, designLegend, usePageMap } from "./maps";
import { BusinessPlaceholder, CashChart, DeRisking, GapTiles, GapWaterfall, OfferComparison, PaymentFlows, SensitivityChart, supportName, supportWords } from "./businessContent";
import { BusinessBlock as Block, BusinessEvidence as More } from "./businessSections";
import { readerText } from "../readerMode";
import { tariffWords } from "../tariffNames";
import "./business.css";

interface Point extends Rec {
  tariff_usd_kwh: number;
}

type Columns = Record<string, (number | string | null)[]>;
// block 9's year-by-year tables by run, stored name and table, kept for the page's life
// (exported for the swap test, which fills it as the page's fetch would)
export const ANNUAL = new Map<string, Columns | null>();

/** Block 9's year-by-year table under the lens on screen (`on`: only where it is read): the run's
 * own, or once MicroGridsPy is done the one its re-cost of the verdict's point wrote (one sizing
 * per page). Both lenses' tables are fetched as they land, so the lens switch reads a loaded one. */
// every reader of the cache, told when a table lands: the page and the narrative block above it
const READERS = new Set<() => void>();

export function useAnnual(study: Study, on = true): Columns | null {
  const [, bump] = useState(0);
  useEffect(() => {
    const tell = () => bump((x) => x + 1);
    READERS.add(tell);
    return () => {
      READERS.delete(tell);
    };
  }, []);
  const shownRun = study.blockRun.block9;
  const current = study.runId;
  const rows = study.statusAll?.blocks;
  const swapped = study.swapped;
  const costedName = study.costedName;
  useEffect(() => {
    if (!on || !current || shownRun !== current) return;
    const wanted: [string, string][] = [];
    for (const b of rows ?? []) {
      if (!FINISHED.has(b.status)) continue;
      if (splitBranch(b.block)[0] === "block9") wanted.push([b.block, "annual"]);
      if (swapped && b.block === costedName) wanted.push([b.block, COSTED_ANNUAL]);
    }
    for (const [block, name] of wanted) {
      const key = `${current}/${block}/${name}`;
      if (ANNUAL.has(key)) continue;
      ANNUAL.set(key, null);
      api
        .table(current, block, name)
        .then((t) => {
          ANNUAL.set(key, t.data);
          for (const tell of READERS) tell();
        })
        .catch(() => ANNUAL.delete(key));
    }
  }, [on, current, shownRun, rows, swapped, costedName]);
  if (!on || !shownRun) return null;
  const key = swapped ? `${shownRun}/${costedName}/${COSTED_ANNUAL}` : `${shownRun}/${study.nameOf("block9")}/annual`;
  return ANNUAL.get(key) ?? null;
}

// the loop's three points side by side: a row per figure, a column per point
const POINT_ROWS: [string, (p: Rec) => string][] = [
  ["Tariff, USD/kWh", (p) => fmt(Number(p.tariff_usd_kwh), 3)],
  ["It needs, USD/kWh", (p) => (p.cost_reflective_usd_kwh === null ? "none" : fmt(Number(p.cost_reflective_usd_kwh), 3))],
  ["Households, P50", (p) => fmt(Number(at(p, "households", "p50")))],
  ["P10 to P90", (p) => `${fmt(Number(at(p, "households", "p10")))} to ${fmt(Number(at(p, "households", "p90")))}`],
  ["Take-up", (p) => (p.take_up_p50 === null ? "–" : pct(Number(p.take_up_p50)))],
  ["PV kWp", (p) => fmt(Number(at(p, "supply", "pv_kwp") ?? 0), 1)],
  ["Battery kWh", (p) => fmt(Number(at(p, "supply", "battery_kwh") ?? 0), 1)],
  ["LV cable m", (p) => fmt(Number(at(p, "network", "lv_cable_m") ?? 0))],
  ["USD per connection", (p) => fmt(Number(at(p, "costs", "cost_per_connection_usd") ?? 0))],
  ["Capital gap per connection", (p) => gapPerConnection(at(p, "gap"))],
  // the headline: the grant per connection, the tariff shortfall beside it; a point stored before
  // the grant has none
  ["Grant per connection", (p) => (perConnection(p).beforeGrant ? "–" : perConnection(p).grant === null ? "not reachable" : fmt(perConnection(p).grant as number, 0))],
  [`${SHORTFALL_LABEL_CAP}, per connection`, (p) => (perConnection(p).shortfall === null ? "–" : fmt(perConnection(p).shortfall as number, 0))],
  ["Subsidy per connection a year", (p) => fmt(Number(at(p, "gap", "operating", "subsidy_per_connection_year_usd") ?? 0))],
];

function PointsTable({ cols }: { cols: [string, Rec | null | undefined, boolean?][] }) {
  const shown = cols.filter((c): c is [string, Rec, boolean?] => !!c[1]);
  return (
    <div className="tw">
      <table className="t" data-testid="loop-points">
        <thead>
          <tr>
            <th />
            {shown.map(([label, , hi]) => (
              <th key={label} className={`n${hi ? " hi" : ""}`}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {POINT_ROWS.map(([label, f]) => (
            <tr key={label}>
              <td>{label}</td>
              {shown.map(([c, p, hi]) => (
                <Fig key={c} className={`n${hi ? " hi" : ""}`} text={f(p)} />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// the curve's dots by where the point came from
const FROM_COLOR: Record<string, string> = { grid: "--ink-3", golden: "--oi-sky", offer: "--oi-orange", loop: "--oi-blue" };

/** The subsidy per connection against the tariff over the whole range searched, and the gap per kWh
 * under it: the curve the smallest was read from, so a flat curve, a second valley or a smallest
 * at an end of the range shows. */
export function SubsidyCurve({ ls, offered }: { ls: Rec; offered: number | null }) {
  // the grant per connection at each tariff; a search stored before the grant drew the tariff
  // shortfall, which then stands under its own label
  const before = perConnection(ls).beforeGrant;
  const fig = (r: Rec): number | null => headlineFigure(perConnection(r));
  const name = before ? `${SHORTFALL_LABEL}, per connection` : "grant per connection";
  const all = ((at(ls, "curve") ?? []) as Rec[]).filter((r) => fig(r) !== null);
  const rows = all.filter((r) => r.counted !== false).sort((p, q) => Number(p.tariff_usd_kwh) - Number(q.tariff_usd_kwh));
  if (rows.length < 2) return null;
  const x = rows.map((r) => Number(r.tariff_usd_kwh));
  const s = rows.map((r) => fig(r) as number);
  const g = rows.map((r) => Number(r.gap_usd_kwh ?? 0));
  const t = num(ls, "tariff_usd_kwh");
  // the verdict at the full-year value, the tile's figure: the dots are sized on representative
  // days, so it can sit a little off the curve
  const sFull = fig(ls);
  const gFull = num(ls, "gap_usd_kwh");
  const sDays = before ? num(ls, "subsidy_loop_usd") : num(ls, "grant_loop_usd");
  const second = (at(ls, "second") ?? null) as Rec | null;
  // the affordable tariff the headline stays at or below, and the whole range's smallest
  const bound = num(ls, "bound_usd_kwh");
  const ub = (at(ls, "unbounded") ?? null) as Rec | null;
  const tU = num(ub, "tariff_usd_kwh");
  const marks: Mark[] = [
    ...(offered !== null ? [{ x: offered, label: `offer ${fmt(offered, 2)}`, color: "--oi-orange" }] : []),
    ...(bound !== null ? [{ x: bound, label: `affordable ${fmt(bound, 2)}`, color: "--oi-green" }] : []),
    ...(t !== null && (offered === null || Math.abs(t - offered) > 1e-6) && (bound === null || Math.abs(t - bound) > 1e-6)
      ? [{ x: t, label: `smallest ${fmt(t, 2)}`, color: "--oi-purple" }]
      : []),
    ...(second ? [{ x: Number(second.tariff_usd_kwh), label: `second valley ${fmt(Number(second.tariff_usd_kwh), 2)}`, color: "--ink-3" }] : []),
  ];
  const dots = (ys: number[]) => rows.map((r, i) => ({ x: x[i], y: ys[i], color: FROM_COLOR[String(r.from)] ?? "--ink-3" }));
  const verdict = (y: number | null, label: string, yU: number | null, labelU: string) => [
    ...(t !== null && y !== null ? [{ x: t, y, label, color: "--oi-purple" }] : []),
    ...(tU !== null && yU !== null ? [{ x: tU, y: yU, label: labelU, color: "--oi-vermillion" }] : []),
  ];
  const sU = ub ? fig(ub) : null;
  const gU = num(ub, "gap_usd_kwh");
  const searched = (at(ls, "searched_usd_kwh") ?? []) as number[];
  const out = all.length - rows.length;
  return (
    <Block
      title={before ? "The tariff shortfall against the tariff" : "The grant against the tariff"}
      how={`${before ? `${SHORTFALL_LABEL_CAP} per connection at each tariff searched: the gap per kWh on the kWh sold whose tariff moves (public loads at a fixed tariff stay out), in present value at the lens's rate over the project's life, over the connections in year 5. ${BEFORE_GRANT}`: "The grant per connection at each tariff searched: block 9's capital gap in present value, with the operating subsidy's on every kWh sold where the running costs are not covered, at the lens's rate over the project's life, over the connections in year 5; the whole public money that brings the lens's value to zero."} Under it, the gap per kWh. The search runs on representative days like the loop's passes; the smallest is sized again on the full year, the tile's figure. Grey dots are the search's grid, light blue its golden-section steps, blue the loop's passes, orange the offer; the purple point is the verdict on the full year, the vermillion one the smallest without the affordability bound, the green line the affordable tariff.`}
    >
      <div data-testid="subsidy-curve">
        <BandChart
          x={x}
          p10={s}
          p50={s}
          p90={s}
          xLabel="tariff (USD/kWh, log scale)"
          yLabel={`${name} (USD, present value)`}
          xFormat={(v) => v.toFixed(2)}
          yFormat={(v) => fmt(v, 0)}
          marks={marks}
          points={[
            ...dots(s),
            ...verdict(
              sFull,
              sFull === null ? "" : `USD ${fmt(sFull, 0)}, full year`,
              sU,
              sU === null ? "" : `USD ${fmt(sU, 0)} unbounded, full year`,
            ),
          ]}
          logX
        />
        <BandChart
          x={x}
          p10={g}
          p50={g}
          p90={g}
          xLabel="tariff (USD/kWh, log scale)"
          yLabel="gap (USD/kWh)"
          xFormat={(v) => v.toFixed(2)}
          yFormat={(v) => fmt(v, 2)}
          marks={marks}
          points={[
            ...dots(g),
            ...verdict(
              gFull,
              gFull === null ? "" : `USD ${gFull.toFixed(3)}, full year`,
              gU,
              gU === null ? "" : `USD ${gU.toFixed(3)} unbounded`,
            ),
          ]}
          height={150}
          logX
        />
      </div>
      <div className="note" data-testid="subsidy-curve-note">
        {typeof ls.bound_basis === "string"
          ? num(ls, "bound_usd_kwh") !== null
            ? `The headline is the smallest ${before ? SHORTFALL_LABEL : "grant"} ${ls.bound_basis}. `
            : `${ls.bound_basis.charAt(0).toUpperCase()}${ls.bound_basis.slice(1)}. `
          : ""}
        {tU !== null ? `Without that bound it is smallest at USD ${tU.toFixed(3)}/kWh${str(ub, "where") === "ceiling" ? ", the top of block 3's curve, still falling" : ""}. ` : ""}
        {searched.length === 2 ? `Searched USD ${fmt(searched[0], 3)} to ${fmt(searched[1], 3)}/kWh. ` : ""}
        {leastSubsidyFlag(ls, true)}
        {sFull !== null && t !== null
          ? ` The dots are sized on representative days, like the loop's passes; the purple point is the verdict sized again on the full year, the tile's figure${
              sDays !== null ? `: USD ${fmt(sFull, 0)} against USD ${fmt(sDays, 0)} on representative days at USD ${t.toFixed(3)}/kWh` : ""
            }.`
          : ""}
        {out > 0 ? ` ${fmt(out)} tariff${out === 1 ? "" : "s"} where households are priced out ${out === 1 ? "is" : "are"} left out.` : ""}
      </div>
    </Block>
  );
}

const INDEXATION: Record<string, string> = { local_cpi: "indexed to local inflation", local_fixed: "fixed in nominal terms" };

// how each instrument's amount reads
const AMOUNT: Record<string, (v: number) => string> = {
  capital_grant: (v) => `${pct(v)} of the capex`,
  rbf: (v) => `USD ${fmt(v, 0)} a connection`,
  buy_down: (v) => `USD ${fmt(v, 3)} a kWh`,
  operating_subsidy: (v) => `USD ${fmt(v, 3)} a kWh sold`,
};

// the field an instrument's amount sits under where the row keys its amounts by field: the
// operating account's row, where the affordable tariff doesn't cover the running costs (block 9's
// subsidies)
const AMOUNT_FIELD: Record<string, string> = {
  operating_subsidy: "operating_subsidy_usd_kwh",
  capital_grant: "capital_grant_share_of_capex",
};

// Where even a grant of all the capex leaves the account below zero, block 9 holds no grant share
// and no capital gap: the figure reads "not reachable", never a dash or USD 0
const NOT_REACHABLE = "not reachable";

/** The operating account's row with no grant share: its grant field is there, and null. */
export function grantNotReachable(x: Rec): boolean {
  const a = x.amount;
  return a !== null && typeof a === "object" && AMOUNT_FIELD.capital_grant in a && (a as Rec)[AMOUNT_FIELD.capital_grant] === null;
}

export function amounts(x: Rec): string {
  const ins = (x.instruments ?? []) as string[];
  const a = x.amount;
  const one = (k: string, v: unknown) =>
    typeof v === "number" ? (AMOUNT[k] ?? ((n: number) => fmt(n, 3)))(v) : "–";
  if (a !== null && typeof a === "object") {
    const by = a as Rec;
    const unreachable = grantNotReachable(x);
    return ins
      .map((k) =>
        k === "capital_grant" && unreachable
          ? `capital grant: ${NOT_REACHABLE}`
          : `${k.replace(/_/g, " ")} ${one(k, k in by ? by[k] : by[AMOUNT_FIELD[k]])}`,
      )
      .join(" + ");
  }
  return ins.length === 1 ? one(ins[0], a) : fmt(Number(a), 3);
}

/** A subsidy row's USD a connection: "not reachable" where its grant is, not USD 0. */
export function rowPerConnection(x: Rec): string {
  if ((x.per_connection_usd === null || x.per_connection_usd === undefined) && grantNotReachable(x)) return NOT_REACHABLE;
  return fmt(Number(x.per_connection_usd));
}

/** A subsidy row's share of capex: "not reachable" where its grant is. The operating account's row
 * carries no share of its own, so a grant that closes keeps the dash. */
export function rowShareOfCapex(x: Rec): string {
  if (grantNotReachable(x)) return NOT_REACHABLE;
  return pct(Number(x.share_of_capex));
}

/** A subsidy row's public cost: "not reachable" where its grant is. */
export function rowPublicCost(x: Rec): string {
  if (grantNotReachable(x)) return NOT_REACHABLE;
  return fmt(Number(x.public_cost_pv_usd));
}

// a currency bundle's split whose capital gap is null although it needs one: block 9's gap split
// holds no share where even all the capex does not close the account. The bundle writes no
// `reachable` field of its own yet, so its status says it needed a gap.
const NEEDS_A_GAP = ["capital_gap", "needs_operating_subsidy"];

/** A currency bundle's capital gap a connection: "not reachable" where its split is, a dash where
 * it has none for another reason, such as no sales. */
export function bundleGap(r: Rec): string {
  const g = r.capital_gap_per_connection_usd;
  if (g !== null && g !== undefined) return fmt(Number(g), 0);
  return r.reachable === false || NEEDS_A_GAP.includes(String(r.status)) ? NOT_REACHABLE : "–";
}

/** A figure's cell: "not reachable" reads as words, in the body's type, and wraps, so the table
 * fits a phone. */
function Fig({ text, className = "n", label }: { text: string; className?: string; label?: string }) {
  return <td className={className} data-label={label}>{text === NOT_REACHABLE ? <span className="note">{text}</span> : text}</td>;
}

/** The capital gap a connection from block 9's gap split: "not reachable" where the split says so
 * (`reachable: false`), where `?? 0` used to read USD 0. */
export function gapPerConnection(gap: unknown): string {
  if (at(gap, "reachable") === false) return NOT_REACHABLE;
  return fmt(Number(at(gap, "capital", "per_connection_usd") ?? 0));
}

/** The flag under a cost-reflective tariff whose solve ran out of passes: block 9 keeps the solve's
 * last tariff and says so. The residual can be far below a thousandth, so it keeps two significant
 * digits. */
export function notConvergedNote(b: Rec | null | undefined): string | undefined {
  if (at(b, "tariffs", "cost_reflective", "converged") !== false) return undefined;
  const r = num(b, "tariffs", "cost_reflective", "residual_usd_kwh");
  return `not converged: the solve's last tariff, residual ${r === null ? "unknown" : `${Number(r.toPrecision(2))} USD/kWh`}`;
}

export function BusinessPage({ study, setMap, bundle, tab, config, go }: PageProps) {
  const priceDate = usePriceDateText();
  const benchmarkLabel = (row: Rec) => {
    const key = benchmarkPriceKey(String(row.benchmark));
    return `${readerText(String(row.label))}${key ? ` (${priceDate(key)})` : ""}`;
  };
  // the Study options board's view rows, this browser's
  const views = useViews();
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const b = study.blocks.block9 as Rec | undefined;
  const aff = study.blocks.affordability as Rec | undefined;
  // the affordable tariff reads the households' consumption, priced at the wealth score: the
  // verdict's grid marks its figures BY-NC where that score reads the index, the one rule for every
  // page; the page's credit is App's
  const rwi = str(b, "tariffs", "affordable", "basis") === "consumption" && wealthReadsIndex(study.blocks);
  const b3 = study.blocks.block3;
  const L = study.layers;
  // the design with what the loop cuts at the fixed point, the page's tariff; its Drawn at chip
  // switches to the design at the offer
  const { cuts, chip: drawnAt } = useCutsDrawn(study, "business");
  const layers = useMemo(() => [...siteLayer(study.site?.geometry ?? null), ...designLayers(L, cuts)], [study.site, L, cuts]);
  const legend = useMemo(() => <Legend title="The network it pays for" items={designLegend(L, cuts)} />, [L, cuts]);
  usePageMap(
    setMap,
    layers,
    cuts ? "How the network changes at the cost-covering tariff." : "The design the business model pays for.",
    legend,
    { drawnAt },
  );
  const mini = useMinigrids(study.runId, config);
  const annual = useAnnual(study);
  // The shares: the bankability route's split of the gap between the lenses, asked once per run
  // while The verdict is open; until it answers, or where it has no split, the neutral sentence
  // stands
  const [lensGap, setLensGap] = useState<{ runId: string; gap: LensGap | null } | null>(null);
  const verdictOpen = tab === "the-verdict";
  useEffect(() => {
    const runId = study.runId;
    if (!verdictOpen || !runId || lensGap?.runId === runId) return;
    let live = true;
    api
      .bankability(runId)
      .then((r) => live && setLensGap({ runId, gap: r.lens_gap ?? null }))
      .catch(() => live && setLensGap({ runId, gap: null }));
    return () => {
      live = false;
    };
  }, [verdictOpen, study.runId, lensGap?.runId]);
  // where MicroGridsPy's sizing of the verdict's point is, and its figures; nothing on a run saved
  // before it
  const sz = useSizing(study);

  const head = (
    <>
      <PageHead page="business" n={11} title="Business model" question="What tariff pays for it, who can afford it, and what closes the gap?" />
    </>
  );
  if (!b) {
    // block 9 could not compute: the loop says so as its third outcome, infeasible, with the step
    // and the reason, never a bare error
    return (
      <>
        {head}
        {aff ? (
          <>
            <LoopVerdict aff={aff} onRerun={study.site ? () => void study.rerun({}) : undefined} />
            <PowerCheckNotice s={sz} />
            {mini && <MinigridNotice sentence={mini.sentence} overlap={mini.overlap} />}
          </>
        ) : (
          <BlockWait study={study} block="block9" what="The business model" />
        )}
      </>
    );
  }
  if (b.status === "not_computed") {
    return <>{head}<GrantLedgers scenario={at(b, "toggles", "instrument_scenario") as Rec | undefined} /></>;
  }
  const lens = study.lens;
  // block 9 here is the run's at the offer (the preview), or once MicroGridsPy is done its re-cost
  // at the verdict's tariff, which the study swaps in whole: every figure on the page from one
  // sizing, tagged with its engine. The run's offer is an input of the run, the same on both.
  const swapped = study.swapped;
  const eng = swapped ? "MicroGridsPy" : pageEngine(sz);
  const pointTariff = num(b, "tariffs", "offered_usd_kwh");
  const offered = swapped ? (num(aff, "offer_usd_kwh") ?? pointTariff) : pointTariff;
  const atTheOffer = pointTariff !== null && offered !== null && Math.abs(pointTariff - offered) < 1e-6;
  const turned = at(aff, "mgpy_outcome", "flips") === true;
  const cr = num(b, "tariffs", "cost_reflective", "tariff_usd_kwh");
  const crNote = notConvergedNote(b);
  const afford = num(b, "tariffs", "affordable", "tariff_usd_kwh");
  const status = str(aff, "status");
  const fp = (at(aff, "fixed_point") ?? null) as Point | null;
  const ap = (at(aff, "at_affordable") ?? null) as Point | null;
  const op = (at(aff, "at_offer") ?? null) as Point | null;
  const passes = (at(aff, "passes") ?? []) as Rec[];
  // where they never meet: the tariff with the smallest subsidy per connection and the curve it was
  // read from; a run saved before it has the least gap per kWh
  const ls = (at(aff, "least_subsidy") ?? null) as Rec | null;
  const lg = ls ? null : ((at(aff, "least_gap") ?? null) as Rec | null);
  const least = ls ?? lg;
  const leastAt = (at(least, "at") ?? null) as Point | null;
  // the monthly payment per connected household at the verdict's tariff
  const payPoint = (fp ?? ap ?? leastAt ?? op) as Rec | null;
  const paid = paymentLines(at(payPoint, "household_payment"));
  const leastT = num(least, "tariff_usd_kwh");
  const leastName = ls ? "the least-subsidy tariff" : "the least-gap tariff";
  const scan = (at(least, "scan") ?? []) as Rec[];
  // the smallest at the offer itself: one mark and one column, not two alike
  const leastAtOffer = leastT !== null && offered !== null && Math.abs(leastT - offered) < 1e-6;
  // how public facilities are billed and who pays, where the site has any
  const billing = (at(b, "offer", "public_billing") ?? null) as Rec | null;
  const facilities = num(op, "public_facilities");
  const curve = b3?.bundles[bundle]?.affordability_tariff ?? Object.values(b3?.bundles ?? {})[0]?.affordability_tariff;
  const marks: Mark[] = [
    ...(offered !== null
      ? [{ x: offered, label: `offer ${fmt(offered, 2)}${leastAtOffer ? `, ${leastName}` : ""}`, color: "--oi-orange" }]
      : []),
    ...(afford !== null ? [{ x: afford, label: `affordable ${fmt(afford, 2)}`, color: "--oi-green" }] : []),
    ...(fp
      ? [
          {
            x: Number(fp.tariff_usd_kwh),
            label: `${turned ? "met on the preview" : "where they meet"} ${fmt(Number(fp.tariff_usd_kwh), 2)}`,
            color: "--oi-blue",
          },
        ]
      : cr !== null
        ? [{ x: cr, label: `cost-covering ${fmt(cr, 2)}`, color: "--oi-vermillion" }]
        : []),
    ...(leastT !== null && !leastAtOffer
      ? [{ x: leastT, label: `${ls ? "least-subsidy" : "least-gap"} ${fmt(leastT, 2)}`, color: "--oi-purple" }]
      : []),
  ];
  const coc = (at(b, "cost_of_capital") ?? {}) as Rec;
  const metrics = (at(b, "metrics", "headline") ?? {}) as Rec;
  const bench = (at(b, "benchmarks") ?? []) as Rec[];
  const subs = ((at(b, "subsidies", "rows") ?? []) as Rec[]).slice().sort((x, y) => Number(x.public_cost_pv_usd) - Number(y.public_cost_pv_usd));
  const models = (at(b, "operating_models") ?? []) as Rec[];
  const gc = (at(b, "grid_comparison") ?? {}) as Rec;
  const kits = Array.isArray(gc.shs_eligibility) ? gc.shs_eligibility as Rec[] : undefined;
  const dists = (gc.distances ?? []) as Rec[];
  const toggles = (at(b, "toggles") ?? {}) as Rec;
  const tornado = (at(b, "tornado") ?? []) as Rec[];
  const cur = (at(b, "currency") ?? {}) as Rec;
  // the local view: money tiles in the country's currency at block 9's year-0 rate, the USD beside
  // each; off, every tile is as it was
  const local = views.local ? localRate(b) : null;
  const lt = (x: number | null, unit: string, digits: number) => localTile(x, unit, digits, local);
  const besides = (first: ReactNode, usdLine: string | null): ReactNode =>
    first && usdLine ? <>{first}<br />{usdLine}</> : (first ?? usdLine ?? undefined);
  const bundles = (at(cur, "bundles") ?? {}) as Record<string, Rec>;
  const tl = (at(b, "technical_losses") ?? {}) as Rec;
  const warnings = (at(b, "warnings") ?? []) as string[];
  const rows = study.lenses.map((l) => lensRow(study, l));
  const selectedRow = rows.find((r) => r.lens === lens);
  const relationship = selectedRow && businessTariffRelationship(selectedRow, offered);
  const capitalEffect = lensGapSentence(rows, lensGap?.runId === study.runId ? lensGap.gap : null);
  const rateResults = study.lenses.map((l) => ({ lens: l, result: study.lensView(l).unswapped.block9_rates }));
  const showRates = rateResults.some((r) => r.result?.status === "computed");
  const panel = verdictPanel(study, study.lens);
  const content = (
    <div className="business-page" data-tab={tab}>
      {head}
      {on("the-verdict") && (
        <div className="business-verdict" data-testid="answer" data-tour="finding">
          <div data-col="affordable">
            <h2 data-testid="grant-headline" title={panel.beforeGrant ? "This study was saved before the grant was recorded." : undefined}>
              {!panel.beforeGrant && panel.subsidy !== null
                ? `USD ${fmt(panel.subsidy, 0)} grant per connection`
                : "Grant per connection unavailable"}
            </h2>
          </div>
          <p className="answer" data-testid="verdict-tariff">{panel.sentence}</p>
          <div className="note" data-col="affordable">
            {relationship && <p data-testid="verdict-tariff-relationship">{relationship}</p>}
            {capitalEffect && (
              <p data-testid="verdict-cost-of-capital" title={capitalEffect.hover ?? undefined}>
                {capitalEffect.text}
              </p>
            )}
            {!panel.beforeGrant && panel.subsidy !== null && (
              <p>Present value at the affordable tariff on the {lens} lens.</p>
            )}
            {panel.shortfall != null && (
              <p>USD {fmt(panel.shortfall, 0)} per connection is {SHORTFALL_LABEL} at the affordable tariff.</p>
            )}
          </div>
        </div>
      )}
      {/* MicroGridsPy's plant short of the power floor, beside the verdict */}
      {on("the-verdict") && <PowerCheckNotice s={sz} />}
      {on("the-verdict") && mini && <MinigridNotice sentence={mini.sentence} overlap={mini.overlap} />}
      {on("the-verdict") && <BusinessGrid rows={rows} sizing={sz} study={study} rwi={rwi} onAssumptions={() => go("settings", "assumptions")} />}
      {on("the-verdict") && <p className="note" data-testid="business-sizing-note">
        {study.swapped || sz.runEngine === "mgpy" ? "These figures use the detailed sizing." : "These figures are preliminary while detailed sizing is unavailable."}{" "}
        {study.runId && <a href={api.verdictCsvUrl(study.runId)} download>Export the verdict (CSV)</a>}
        {showRates && <> {"· "}<button className="link" onClick={() => go("business", "what-moves-it")}>Discount-rate scenarios</button></>}
      </p>}
      {on("tariff-and-uptake") && <OfferComparison aff={aff} offered={offered} />}
      {on("what-moves-it") && showRates && <RateScenarios results={rateResults} />}
      {on("the-verdict") && (warnings.map((w) => (
        <Callout key={w}>{w}</Callout>
      )))}
      {on("the-verdict") && !!kits?.length && (
        <button className="link" onClick={() => go("business", "who-gets-what")}>Solar kit eligibility</button>
      )}
      {/* the cost of capital's placeholder is said on the rate in the grid, its basis on that
         word's hover, not in a callout of its own */}
      {on("cash-20-years") && <CashChart annual={annual} />}
      {on("cash-20-years") && operatorLine(annual, num(coc, "rate")) && <p className="note" data-testid="instalment-operator">{operatorLine(annual, num(coc, "rate"))}</p>}
      <div className="tiles">
        {on("cash-20-years") && (lens === "investor" ? (
          <>
            <Tile
              label="Project return, real"
              value={num(metrics, "project_irr_real")}
              unit="share"
              tag="default"
              engine={eng}
              empty="none"
              sub={num(metrics, "project_irr_real") === null ? "it never pays back at the offered tariff" : undefined}
            />
            <Tile label="Cost of capital" v={val(coc, "wacc")} />
            <Tile
              label="Lowest debt cover"
              value={num(metrics, "dscr_min")}
              tag="default"
              engine={eng}
              digits={2}
              empty="none"
              sub={num(metrics, "dscr_min") === null ? "no year services debt" : (breachLine(b) ?? undefined)}
            />
            <Tile
              label="Average debt cover"
              value={num(metrics, "dscr_avg")}
              tag="default"
              engine={eng}
              digits={2}
              empty="none"
              sub={num(metrics, "dscr_avg") === null ? "no year services debt" : "over the years that service debt"}
            />
            <Tile
              label="Loan life cover"
              value={num(metrics, "llcr")}
              tag="default"
              engine={eng}
              digits={2}
              empty="none"
              sub={num(metrics, "llcr") === null ? "no loan drawn, or a run before block9/27" : "cash for debt service over the loan's life, at the debt rate, over the loan"}
            />
            <Tile
              label="Equity return, real"
              value={num(metrics, "equity_irr_real")}
              unit="share"
              tag="default"
              engine={eng}
              empty="none"
              sub={num(metrics, "equity_irr_real") === null ? "the equity's cash never turns positive" : "the equity's cash after debt service and tax"}
            />
          </>
        ) : null)}
        {on("tariff-and-uptake") && (
        <Tile
          label="Offered tariff"
          {...(() => {
            const m = lt(offered, "USD/kWh", 3);
            return { value: m.value, unit: m.unit, digits: m.digits, sub: besides(undefined, m.usdLine) };
          })()}
          tag="default"
        />
        )}
        {on("tariff-and-uptake") && (
        <Tile
          label={atTheOffer ? "Cost-reflective, at the offer's demand" : `Cost-reflective, at USD ${fmt(pointTariff ?? NaN, 3)}'s demand`}
          {...(() => {
            const m = lt(cr, "USD/kWh", 3);
            return { value: m.value, unit: m.unit, digits: m.digits, sub: besides(crNote, m.usdLine) };
          })()}
          tag="default"
          engine={eng}
        />
        )}
        {on("tariff-and-uptake") && (ls && leastT !== null && (
          <Tile
            label={
              // the grant per connection; a search stored before it, the shortfall
              perConnection(ls).beforeGrant
                ? `${SHORTFALL_LABEL_CAP}, smallest per connection`
                : turned
                  ? "Smallest grant on the preview's sizing"
                  : num(ls, "bound_usd_kwh") !== null
                    ? "Smallest grant per connection, affordable tariffs"
                    : "Smallest grant per connection"
            }
            value={headlineFigure(perConnection(ls))}
            unit="USD"
            tag="default"
            engine={eng}
            digits={0}
            empty="none"
            sub={leastSubsidySub(
              ls,
              leastT,
              headlineFigure(perConnection(op)),
              str(aff, "statement", "id") === "least_subsidy" ? ((at(aff, "statement") ?? {}) as Rec) : ls,
            )}
          />
        ))}
        {/* the whole range's smallest, the headline's second line: shown on the sizing it was read
           on, the preview's; the loop's sentence keeps its tariff */}
        {on("tariff-and-uptake") && (ls && headlineFigure(perConnection(at(ls, "unbounded"))) !== null && (
          <Tile
            label={perConnection(at(ls, "unbounded")).beforeGrant ? `${SHORTFALL_LABEL_CAP}, without the affordability bound` : "Smallest grant, without the affordability bound"}
            value={headlineFigure(perConnection(at(ls, "unbounded")))}
            unit="USD"
            tag="default"
            engine={eng}
            digits={0}
            sub={unboundedLine((at(ls, "unbounded") ?? {}) as Rec)}
          />
        ))}
        {on("tariff-and-uptake") && (lg && leastT !== null && (
          <Tile
            label={turned ? "Least-gap tariff on the preview's sizing" : "Least-gap tariff"}
            value={leastT}
            unit="USD/kWh"
            tag="default"
            engine={eng}
            digits={3}
            sub={`the system needs ${fmt(Number(at(lg, "cost_reflective_usd_kwh") ?? NaN), 3)} there, ${fmt(Number(at(lg, "gap_usd_kwh") ?? NaN), 3)} above it`}
          />
        ))}
      </div>
      {on("tariff-and-uptake") && (paid && (
        <div className="note" data-testid="household-payment" title={String(at(payPoint, "household_payment", "basis") ?? "")}>
          <TagChip tag="default" /> {paid.join(" ")}
        </div>
      ))}
      {on("tariff-and-uptake") && (billing && typeof billing.text === "string" && (facilities === null || facilities > 0 || billing.tag !== "default") && (
        <div className="note" data-testid="public-billing" title={String(billing.basis ?? "")}>
          <TagChip tag={(billing.tag as Tag | undefined) ?? "default"} /> {billing.text}
          {billing.billing === "fixed" && <PriceDate price="block9.public_tariff_usd_kwh" />} Change public-facility payment terms in Settings, Assumptions.
        </div>
      ))}
      {on("tariff-and-uptake") && views.regulator && regulatorLine(b, study.status?.run.iso3) && (
        <div className="note" data-testid="regulator-line">
          <TagChip tag="default" /> {regulatorLine(b, study.status?.run.iso3)}
        </div>
      )}
      {on("tariff-and-uptake") && (Number(tl.annual_kwh ?? 0) > 0 && (
        <div className="note" title={String(tl.rule ?? "")}>
          The network loses {fmt(Number(tl.annual_kwh))} kWh a year between the power house and the meters (
          {fmt(Number(tl.share_of_supply) * 100, 1)}% of what the supply serves). At the generation cost that is{" "}
          {fmt(Number(tl.cost_usd_year))} USD a year, {fmt(Number(tl.usd_per_kwh_sold), 3)} USD per kWh sold, already in the costs and
          every tariff on this page.
        </div>
      ))}
      {on("tariff-and-uptake") && (curve && curve.x.length > 0 && (
        <Block
          title="The tariff against uptake"
          how={`Block 3's share of households connecting at each tariff (P50 and its P10 to P90 band), with the offer, the affordable tariff (block 9's rule, on its tile), and the cost-covering tariff the loop found (or the cost-covering tariff at the offer's demand in fixed-offer mode, and where no tariff covers cost, ${leastName}). The blue dots are the loop's passes, the grey ones its search for ${leastName}.`}
        >
          <BandChart
            x={curve.x}
            p10={curve.share.map((s) => s.p10)}
            p50={curve.share.map((s) => s.p50)}
            p90={curve.share.map((s) => s.p90)}
            xLabel="tariff (USD/kWh)"
            yLabel="share connecting"
            yMax={1}
            yFormat={(v) => `${Math.round(v * 100)}%`}
            xFormat={(v) => v.toFixed(2)}
            marks={marks}
            points={[
              ...scan
                .filter((p) => typeof p.connection_share_p50 === "number")
                .map((p) => ({ x: Number(p.tariff_usd_kwh), y: Number(p.connection_share_p50), color: "--ink-3" })),
              ...passes
                .filter((p) => typeof p.connection_share_p50 === "number")
                .map((p) => ({ x: Number(p.tariff_usd_kwh), y: Number(p.connection_share_p50), color: "--oi-blue" })),
            ]}
          />
        </Block>
      ))}
      {on("tariff-and-uptake") && (ls && <SubsidyCurve ls={ls} offered={offered} />)}
      {on("tariff-and-uptake") && (ls && (
        <AffordabilityLines
          affordable={(at(b, "tariffs", "affordable") ?? null) as Rec | null}
          lines={(at(b, "tariffs", "affordable_sensitivities") ?? []) as Rec[]}
          headline={ls}
          searched={(at(ls, "sensitivities") ?? []) as Rec[]}
        />
      ))}
      {on("tariff-and-uptake") && (ls && <ServedSensitivityLine study={study} rule={study.blocks.block2?.served_rule} />)}
      {/* the loop and the reference prices on Affordability (as Country and region did) */}
      {on("affordability") && (
      <Block
        title="The affordability loop"
        how={tariffWords(String(at(aff, "rule") ?? "The loop runs after block 9 in cost-covering mode."))}
      >
        {!aff ? (
          <BlockWait study={study} block="affordability" what="The loop" />
        ) : status === "fixed_offer" ? (
          <div className="note">Fixed-offer mode: the offer is the price; the gap above is the gap at it.</div>
        ) : (
          <>
            <LoopVerdict aff={aff} onRerun={study.site ? () => void study.rerun({}) : undefined} />
            <PowerCheckNotice s={sz} />
            {mini && <MinigridNotice sentence={mini.sentence} overlap={mini.overlap} />}
            <PointsTable
              cols={[
                ["the offer", op],
                ["where they meet", fp, true],
                [leastName, leastAtOffer ? null : leastAt, true],
                ["affordable", ap],
              ]}
            />
            {passes.length > 0 && (
            <More
              title="The passes"
              count={`${passes.length} passes${scan.length ? `, ${scan.length} in the ${ls ? "least-subsidy" : "least-gap"} search` : ""}`}
            >
              <div className="tw">
                <table className="t" data-testid="loop-passes">
                  <thead>
                    <tr>
                      <th className="n">Pass</th>
                      <th className="n">tariff</th>
                      <th className="n">needs</th>
                      <th className="n">gap</th>
                      <th className="n" title="the grant per connection, present value over the project's life">
                        grant/conn.
                      </th>
                      <th className="n" title={`${SHORTFALL_LABEL}, per connection`}>
                        {SHORTFALL_LABEL}
                      </th>
                      <th className="n">households</th>
                      <th className="n">LV m</th>
                      <th className="n">PV kWp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...passes, ...scan].flatMap((p) => [
                      <tr key={String(p.pass)} className="lead">
                        <td className="n">{String(p.pass)}</td>
                        <td className="n">{fmt(Number(p.tariff_usd_kwh), 3)}</td>
                        <td className="n">{p.cost_reflective_usd_kwh === null ? "none" : fmt(Number(p.cost_reflective_usd_kwh), 3)}</td>
                        <td className="n">{p.gap_usd_kwh === null || p.gap_usd_kwh === undefined ? "–" : fmt(Number(p.gap_usd_kwh), 3)}</td>
                        <td className="n">{typeof p.grant_per_connection_usd === "number" ? fmt(p.grant_per_connection_usd, 0) : "–"}</td>
                        <td className="n">{typeof p.subsidy_pv_per_connection_usd === "number" ? fmt(p.subsidy_pv_per_connection_usd, 0) : "–"}</td>
                        <td className="n">{fmt(Number(p.households_p50 ?? 0))}</td>
                        <td className="n">{fmt(Number(p.lv_cable_m ?? 0))}</td>
                        <td className="n">{p.pv_kwp === null ? "–" : fmt(Number(p.pv_kwp), 1)}</td>
                      </tr>,
                      <tr key={`${String(p.pass)}r`} className="sub">
                        <td colSpan={9} className="note">
                          {String(p.rule ?? "")}
                        </td>
                      </tr>,
                    ])}
                  </tbody>
                </table>
              </div>
            </More>
            )}
            <ul className="note" style={{ margin: 0, paddingLeft: 18 }}>
              {((at(aff, "notes") ?? []) as string[]).map((n) => (
                <li key={n}>{n}</li>
              ))}
              {/* a detailed pass is on the full year already, and its notes give its gap */}
              {fp && fp.search_point === undefined && typeof fp.cost_reflective_loop_usd_kwh === "number" && typeof fp.cost_reflective_usd_kwh === "number" &&
                Math.abs(Number(fp.cost_reflective_usd_kwh) - Number(fp.tariff_usd_kwh)) > 0.01 * Number(fp.tariff_usd_kwh) && (
                  <li key="full-year">
                    on the full year the cost-covering tariff's system needs USD {fmt(Number(fp.cost_reflective_usd_kwh), 3)}/kWh against the USD{" "}
                    {fmt(Number(fp.tariff_usd_kwh), 3)}/kWh the loop settled at on representative days
                  </li>
                )}
            </ul>
          </>
        )}
      </Block>
      )}
      {on("affordability") && (bench.length > 0 && (
        <Block
          title="Against what people pay now"
          how="Never targets: the grid's tariffs (which a mini-grid almost always exceeds), the regulated cap, what households spend today on kerosene, candles and phone charging, a small diesel generator, and a solar home system of the same service level."
        >
          <BarChart title="Reference prices beside the cost of this design" categories={[
            ...(cr !== null ? ["Cost-reflective here"] : []), ...bench.filter((x) => typeof x.usd_kwh === "number").map(benchmarkLabel),
          ]} series={[{ label: "Price", values: [...(cr !== null ? [cr] : []), ...bench.filter((x) => typeof x.usd_kwh === "number").map((x) => Number(x.usd_kwh))], color: "--oi-blue" }]} unit="USD/kWh" digits={3} />
          <p className="note">Reference prices are comparisons, not targets for this mini-grid.</p>
        </Block>
      ))}
      {on("closing-the-gap") && <GapTiles b={b} local={lt} engine={eng} range={views.range ? bandLine(b) : undefined} />}
      {on("closing-the-gap") && <div className="business-two-charts"><GapWaterfall toggles={toggles} /><DeRisking toggles={toggles} /></div>}
      {on("closing-the-gap") && <BusinessPlaceholder id="residual-gap" title="Remaining funding gap">The amount still to cover after each evaluated support package will appear here when it is saved with the study. A package marked as reaching the target does not yet include a saved residual amount.</BusinessPlaceholder>}
      {on("closing-the-gap") && <GrantLedgers scenario={toggles.instrument_scenario as Rec | undefined} />}
      {on("closing-the-gap") && <DebtCurrency rec={toggles.debt_currency as Rec | undefined} />}
      {on("closing-the-gap") && (subs.length > 0 && (
        <Block
          title="What closes the gap"
          how={`Combinations of instruments that bring the tariff to what the target share of households can pay, sorted by public cost. ${((at(b, "subsidies", "not_priced") ?? []) as string[]).join("; ")}`}
        >
          <div className="tw">
            <table className="t fit-narrow" data-testid="subsidies">
              <thead>
                <tr>
                  <th>Instruments</th>
                  <th className="n">USD/conn.</th>
                  <th className="n">Share of capex</th>
                  <th className="n">Public cost (PV)</th>
                </tr>
              </thead>
              <tbody>
                {subs.flatMap((x, i) => [
                  <tr key={i} className="lead">
                    <td>
                      {supportName(x)}
                      {x.reaches === false && <span className="note"> (does not reach)</span>}
                    </td>
                    <Fig text={rowPerConnection(x)} />
                    <Fig text={rowShareOfCapex(x)} />
                    <Fig text={rowPublicCost(x)} />
                  </tr>,
                  <tr key={`${i}u`} className="sub">
                    <td colSpan={4} className="note">
                      {readerText(amounts(x))}; {readerText(supportWords(String(x.unit ?? "")))}
                    </td>
                  </tr>,
                ])}
              </tbody>
            </table>
          </div>
        </Block>
      ))}
      {on("ways-to-run-it") && (models.length > 0 && (
        <Block
          title="Four ways to run it"
          how="Public agency, community, a local private developer and a portfolio developer, side by side: each changes staffing, metering and collection, the rate the project is discounted at, grants and tax. Per model the tariff it needs, its capital gap per connection and its operating subsidy per connection a year, in USD."
        >
          <div className="tw">
            <table className="t" data-testid="operating-models">
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="n">Needs USD/kWh</th>
                  <th className="n">Gap/conn.</th>
                  <th className="n">Subsidy/yr</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => (
                  <tr key={String(m.model)} className={m.model === str(b, "offer", "operating_model") ? "hi" : undefined}>
                    <td>
                      {String(m.model).replace(/_/g, " ")}
                      <div className="note">
                        {String(m.metering ?? "")}, {pct(Number(m.payment_rate))} paid
                      </div>
                    </td>
                    <td className="n">{m.cost_reflective_usd_kwh === null ? "none" : fmt(Number(m.cost_reflective_usd_kwh), 3)}</td>
                    <td className="n">{fmt(Number(m.capital_gap_per_connection_usd))}</td>
                    <td className="n">{fmt(Number(m.operating_subsidy_per_connection_year_usd))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Block>
      ))}
      {on("who-gets-what") && <PaymentFlows annual={annual} />}
      {on("who-gets-what") && <KitMatrix rows={kits} />}
      {on("who-gets-what") && (gc.verdict !== undefined && (
        <Block
          title="Grid, mini-grid or solar home systems"
          how="The grid extension priced on the MV route along the roads from the power house to the connection point, against the mini-grid and a solar home system per household; the breakeven distance is where they cost the same. Each grid layer's priced route is read against the band in km of route: inside it, too close to call; beyond its high end, the mini-grid; below its low end, the grid."
        >
          <div className="story">{gridVerdict(gc)}</div>
          {storedLayers(gc).length > 0 && predictedFlagText(gc) && <div className="note" data-testid="predicted-grid-flag">{predictedFlagText(gc)}</div>}
          <KV
            rows={[
              ["Breakeven distance", `${distanceText(gc.breakeven_km)} (band ${((gc.breakeven_band_km ?? []) as unknown[]).map(distanceText).join(" to ")})`],
              ...(breakevenRouteText(gc) ? [["Breakeven, km of route", breakevenRouteText(gc)] as KvRow] : []),
              ...breakevenSensitivityRows(gc),
              ...layerRows(gc),
              ...dists.filter((d) => !storedLayers(gc).length || !["current", "as_of", "gridfinder"].includes(String(d.key))).map(
                (d) =>
                  [
                    <>
                      {gridDistanceLabel(d)}
                      <span className="note">{String(d.priced_by ?? "")}</span>
                    </>,
                    `${distanceText(d.km)}${typeof d.km === "number" && typeof d.grid_per_connection_usd === "number" ? `, grid USD ${fmt(d.grid_per_connection_usd)}/conn.` : ""}${readingText(d.km, gc.breakeven_band_km) ? `: ${readingText(d.km, gc.breakeven_band_km)}` : ""}`,
                  ] as KvRow,
              ),
            ]}
          />
        </Block>
      ))}
      {on("cash-20-years") && (
      <Block title="The currency" how="Revenue in local currency, costs partly imported; the exchange rate follows purchasing-power parity from the inflation difference, and the tariff is indexed to local inflation by default, fixed in nominal terms as the named sensitivity. The table gives, under each, the real revenue per kWh, the tariff the project needs and the operating subsidy per connection a year, in USD.">
        <KV
          rows={[
            ["Currency", <>{`${String(cur.currency ?? "–")}, ${fmt(Number(cur.fx0 ?? 0), 2)} per USD at the start`}<PriceDate price="fx_per_usd" /></>],
            ["Tariff indexation", INDEXATION[String(cur.indexation)] ?? String(cur.indexation ?? "–").replace(/_/g, " ")],
            [
              <>
                Inflation difference, local over USD
                <span className="note">{String(cur.inflation_note ?? "")}</span>
              </>,
              typeof cur.inflation_differential === "number" ? `${fmt(cur.inflation_differential * 100, 2)}% a year` : "–",
            ],
            [
              "Net open position, USD",
              Array.isArray(cur.net_open_position_usd)
                ? `${fmt(Math.max(...(cur.net_open_position_usd as number[])))} at most, ${fmt(Number((cur.net_open_position_usd as number[]).at(-1) ?? 0))} in the last year`
                : "–",
            ],
          ]}
        />
        {Object.keys((cur.indexation_both_ways ?? {}) as Rec).length > 0 && (
          <div className="tw">
            <table className="t" data-testid="indexation">
              <thead>
                <tr>
                  <th>Tariff</th>
                  <th className="n">Earns, real</th>
                  <th className="n">Needs</th>
                  <th className="n">Subsidy/yr</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(cur.indexation_both_ways as Record<string, Rec>).map(([k, r]) => (
                  <tr key={k} className={r.base ? "hi" : undefined}>
                    <td>{INDEXATION[k] ?? k.replace(/_/g, " ")}</td>
                    <td className="n">{fmt(Number(r.revenue_usd_kwh_real), 3)}</td>
                    <td className="n">{r.cost_reflective_usd_kwh === null ? "none" : fmt(Number(r.cost_reflective_usd_kwh), 3)}</td>
                    <td className="n">{fmt(Number(r.operating_subsidy_per_connection_year_usd ?? 0))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {Object.keys(bundles).length > 0 && (
          <div className="tw">
            <table className="t" data-testid="currency-bundles">
              <caption className="note">
                The gap under each currency bundle at the offered tariff. The low and high bundles are documented stress choices
                (D), not sourced bounds: each keeps the central inflation difference and its parity path, and adds only its extra
                real depreciation and its one-off devaluation, shown apart.
              </caption>
              <thead>
                <tr>
                  <th>Bundle</th>
                  <th className="n">Extra real depreciation</th>
                  <th className="n">Devaluation</th>
                  <th>Result</th>
                  <th className="n">Operating subsidy, USD/kWh</th>
                  <th className="n">Capital gap per connection, USD</th>
                </tr>
              </thead>
              <tbody>
                {["central", "low", "high"].filter((k) => k in bundles).map((k) => {
                  const r = bundles[k];
                  return (
                    <tr key={k} className={k === "central" ? "hi" : undefined}>
                      <td>
                        {k} {k !== "central" && <TagChip tag="default" />}
                      </td>
                      <td className="n" data-label="Extra real depreciation">{`${fmt(Number(r.extra_depreciation ?? 0) * 100, 1)}% a year`}</td>
                      <td className="n" data-label="Devaluation">{Number(r.devaluation ?? 0) ? `${fmt(Number(r.devaluation) * 100, 0)}%` : "none"}</td>
                      <td data-label="Result">{String(r.status ?? "–").replace(/_/g, " ")}</td>
                      <td className="n" data-label="Operating support, USD/kWh">{r.operating_subsidy_usd_kwh === null || r.operating_subsidy_usd_kwh === undefined ? "–" : fmt(Number(r.operating_subsidy_usd_kwh), 3)}</td>
                      <Fig text={bundleGap(r)} label="Capital gap, USD per connection" />
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {Array.isArray(cur.fx_path) && (
          <LineChart title="The exchange-rate path used in this run" x={(cur.fx_path as number[]).map((_, i) => i)}
            series={[{ label: `${String(cur.currency ?? "local")} per USD`, values: cur.fx_path as number[], color: "--oi-purple" }]} unit="per USD" digits={2} />
        )}
      </Block>
      )}
      {on("what-moves-it") && <SensitivityChart rows={tornado} lens={lens} />}
      {on("tariff-and-uptake") && (
      <div className="note">
        Connections in year 5: {fmtCount(Number(at(b, "gap", "connections_year5") ?? 0))}. Households at the offer: P10 to P90{" "}
        {band(op, "households") ? `${fmt(band(op, "households")!.p10)} to ${fmt(band(op, "households")!.p90)}` : "–"}.
        {irrigationPointsLine(study.blocks.block4) && <div data-testid="irrigation-points">{irrigationPointsLine(study.blocks.block4)}</div>}
      </div>
      )}
      {on("in-full") && (
        <InFull>
          <AllOutputs title="Block 9's output in full" output="block9" data={b} />
          {aff && <AllOutputs title="The loop's output in full" output="affordability" data={aff} />}
        </InFull>
      )}
      {on("the-verdict") && <p className="note">No local rank is shown: no reference set holds a grant per connection, neither the settlement atlas nor the 1 km cells.</p>}
      <button className="link business-methods-link" onClick={() => go("settings", "assumptions")}>Sources and business model methods →</button>
    </div>
  );
  // Bankability: the panel's own children, so each part's scroll box takes the height left; block
  // 9's stored financing record is its last part
  if (on("bankability")) {
    return (
      <>
        {/* the Business page's marker for its phone rules (bankability.css), as .business-page */}
        <span className="bankability-page" hidden />
        {head}
        <BankabilityTab study={study} go={go} financeTab={<FinanceTab rec={toggles.finance_structure as Rec | undefined} lt={lt} />} />
      </>
    );
  }
  // Keep the extra mini-grid evidence within the verdict panel.
  return on("the-verdict") && mini?.sentence
    ? <div className="fillpanel" style={{ gap: 4 }}>{content}</div>
    : content;
}

// the debt's currency (finance.debt_currency): shown only when the user set it, with what was
// asked, what the run used and why, and the legacy hedge toggle's note
const DEBT_LABEL: Record<string, string> = {
  hard: "hard currency (USD)",
  local: "local currency, at the local lending rate",
  hard_hedged: "hard currency with a priced hedge",
};

export function DebtCurrency({ rec }: { rec: Rec | undefined }) {
  if (!rec) return null;
  const pct = (x: unknown) => (typeof x === "number" ? `${(x * 100).toFixed(2)}%` : "–");
  const rows: KvRow[] = [
    ["Asked", <>{DEBT_LABEL[String(rec.asked)] ?? String(rec.asked)} <TagChip tag={"user" as Tag} /></>],
    ["Used", DEBT_LABEL[String(rec.used)] ?? String(rec.used)],
    ["Debt rate, real", pct(rec.rate_real)],
    ["Hard-currency rate, real", pct(rec.hard_rate_real)],
  ];
  if (typeof rec.hedge_cost_points === "number") rows.push(["Hedge cost", pct(rec.hedge_cost_points), "a placeholder until each currency's hedge cost is sourced"]);
  if (rec.legacy_hedge_toggle) rows.push(["Currency hedge toggle", String(rec.legacy_hedge_toggle)]);
  // the note in view, a refusal above all (never a silent zero)
  if (rec.note) rows.push(["Note", String(rec.note)]);
  return (
    <Block title="The debt's currency" how="finance.debt_currency in Study options or the Assumptions drawer: hard by default; local at the country table's local lending rate, refused where it has none; or hard with a priced hedge.">
      <KV rows={rows} />
    </Block>
  );
}

// the Finance tab: block 9's stored record of the finance structure as it is, and nothing it
// doesn't hold; every term is a placeholder (D)
type LocalTileFn = (x: number | null, unit: string, digits: number) => ReturnType<typeof localTile>;

const besideUsd = (first: ReactNode, usdLine: string | null): ReactNode =>
  first && usdLine ? <>{first}<br />{usdLine}</> : (first ?? usdLine ?? undefined);

export function FinanceTab({ rec, lt }: { rec: Rec | undefined; lt: LocalTileFn }) {
  if (!rec) {
    return (
      <Block title="Finance" how="The finance structure is block9.finance_structure in the Assumptions drawer: corporate by default, single-site project finance, or the portfolio SPV, a batch's sites as one borrower, sized on the Portfolio page.">
        <div className="note" data-testid="finance-corporate">
          This run finances the operator as one company. It borrows the chosen share of construction costs after grants and repays the loan in equal annual payments. Change the financing structure and debt share in Settings, Assumptions.
        </div>
      </Block>
    );
  }
  if (rec.status !== "computed") {
    return (
      <Block title="Finance" how="block9.finance_structure in the Assumptions drawer.">
        <div className="note" data-testid="finance-note">{String(rec.note ?? "")}</div>
      </Block>
    );
  }
  const n = (x: unknown) => (typeof x === "number" ? x : null);
  const tenor = Number(rec.tenor_years ?? 0);
  const cfads = ((rec.cfads_p90_usd ?? []) as number[]).slice(1, tenor + 1);
  const service = ((rec.service_usd ?? []) as number[]).slice(1, tenor + 1);
  const years = cfads.map((_, i) => i + 1);
  const negative = cfads.map((x, i) => [i + 1, x] as [number, number]).filter(([, x]) => x < 0);
  const funded = ((rec.dsra_usd ?? []) as number[]).find((x) => x < 0);
  const debt = lt(n(rec.debt_usd), "USD", 0);
  const reserve = lt(funded === undefined ? null : -funded, "USD", 0);
  const months = Number(rec.dsra_months ?? 0);
  // A loan whose ramp-up interest is capitalised says how much, and when
  const capYears = Number(rec.capitalised_years ?? 0);
  const added = ((rec.capitalised_interest_usd ?? []) as number[]).reduce((a, b) => a + b, 0);
  const capd = lt(capYears > 0 ? added : null, "USD", 0);
  const repaid = service.reduce((last, amount, i) => amount > 0 ? i + 1 : last, 0);
  const released = ((rec.dsra_usd ?? []) as number[]).findIndex((amount, i) => i > 0 && amount > 0);
  const capacity = lt(n(rec.capacity_usd), "USD", 0);
  const cap = fmtShare(Number(rec.debt_share_cap));
  const rate = n(rec.debt_rate_nominal);
  const covenant = Number(rec.dscr_target);
  const headerStyle = { whiteSpace: "normal", overflowWrap: "anywhere" } as const;
  return (
    <>
      <div className="tiles">
        <Tile
          label="Debt"
          value={debt.value}
          unit={debt.unit}
          digits={debt.digits}
          tag="default"
          sub={besideUsd(<>
            {rec.capped ? <span data-testid="capped">capped at the debt share</span> : null}
            {rec.capped ? "; " : null}<span data-testid="finance-capacity">{rec.capped
              ? `the P90 cash flow would carry ${capacity.unit} ${fmt(capacity.value!, capacity.digits)}; the ${cap} debt share caps it`
              : `inside the ${cap} debt share`}</span>
          </>, debt.usdLine)}
        />
        <Tile label="Debt cover sized to" value={n(rec.dscr_target)} digits={2} tag="default" sub="on the P90 cash flow, every year of the tenor" />
        <Tile label="Tenor" value={tenor} unit="years" digits={0} tag="default" sub={repaid > 0 ? <span data-testid="finance-repaid">{`repaid in year ${repaid} of ${tenor}`}</span> : undefined} />
        <Tile label="Debt rate, nominal" value={rate === null ? null : `${(rate * 100).toFixed(2)}%`} tag="default" />
        <Tile
          label="Reserve"
          value={reserve.value}
          unit={reserve.unit}
          digits={reserve.digits}
          tag="default"
          sub={besideUsd(<>
            <span data-testid="reserve-months">{`${fmt(months, 0)} months of the first service, funded at close`}</span>
            {released > 0 && <> <span data-testid="finance-reserve-release">{`released in year ${released}`}</span></>}
          </>, reserve.usdLine)}
        />
        {capYears > 0 && (
          <Tile
            label="Interest capitalised"
            value={capd.value}
            unit={capd.unit}
            digits={capd.digits}
            tag="default"
            sub={besideUsd(<span data-testid="capitalised">{`through year ${fmt(capYears, 0)}, a placeholder, then paid in cash`}</span>, capd.usdLine)}
          />
        )}
      </div>
      <Block title="Debt service against the P90 cash flow" how={`The bars are the cash flow available for debt service at P90, the 10th percentile of block 9's draws, year by year; the line is the debt service, sized so the cover on the bars meets ${minimumCoverWords(covenant)}, every year of the tenor.`}>
        {years.length > 0 && (
          <LineChart title="Cash available and scheduled repayments on the same scale" x={years} series={[{ label: "Lower estimate of cash available", values: cfads, color: "--oi-blue" }, { label: "Loan repayments", values: service, color: "--oi-orange" }]} unit="USD, nominal" digits={0} />
        )}
        <div className="note" data-testid="finance-years">
          {years.length} years of the tenor
          {negative.length > 0 && `; the P90 cash flow is negative in ${negative.map(([y, x]) => `year ${y} (USD ${fmt(x, 0)})`).join(", ")}, and no debt is serviced from it`}
        </div>
        <table className="t" data-testid="finance-cover" style={{ tableLayout: "fixed", overflowWrap: "anywhere" }}>
          <thead>
            <tr>
              <th scope="col" style={headerStyle}>Year</th>
              <th scope="col" style={headerStyle}>P90 cash flow (USD, nominal)</th>
              <th scope="col" style={headerStyle}>Debt service (USD, nominal)</th>
              <th scope="col" style={headerStyle}>Cover</th>
              <th scope="col" style={headerStyle} title={minimumCoverWords(covenant)}>{`Against ${fmt(covenant, 2)}x`}</th>
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: tenor }, (_, i) => {
              const cover = service[i] === 0 ? null : cfads[i] / service[i];
              return <tr key={i + 1} data-testid="finance-cover-row">
                <td>{i + 1}</td>
                <td>{fmt(cfads[i], 0)}</td>
                <td>{fmt(service[i], 0)}</td>
                <td>{cover === null ? "no service" : fmt(cover, 2)}</td>
                <td>{cover === null ? null : cover < covenant - 0.0001 ? <span data-testid="finance-cover-below">below</span> : "meets"}</td>
              </tr>;
            })}
          </tbody>
        </table>
      </Block>
      <Block title="The structure" how="One project company holds the site: the lender's debt against the P90 cash flow, the equity behind it with the reserve funded at close, and the users paying the tariff.">
        <StructureDiagram />
      </Block>
      <Block title="Loan terms and repayment" how="The record's own words, as block 9 stored them.">
        <KV
          rows={[
            ["Rule", <span data-testid="finance-rule">{readerText(String(rec.rule ?? ""))}</span>],
            ["Sized on", readerText(String(rec.sized_on ?? ""))],
            ["Cash available", "The lower estimate: 90% of the saved simulations have at least this much cash."],
            ["Interest", readerText(String(rec.interest ?? ""))],
            ["Owing at maturity", <span data-testid="finance-residual">{rec.maturity_residual_usd === 0 ? "none" : `USD ${fmt(Number(rec.maturity_residual_usd), 0)}`}</span>],
          ]}
        />
        <div className="note">The structure moves the equity view on Cash, 20 years (the equity return, the debt cover, the loan life cover) and never the capital gap or the subsidy, which stay the unlevered project's.</div>
      </Block>
    </>
  );
}

function StructureDiagram() {
  const box = (x: number, y: number, w: number, label: string, sub: string) => (
    <g>
      <rect x={x} y={y} width={w} height={44} rx={6} style={{ fill: "none", stroke: "var(--ink-3)" }} />
      <text x={x + w / 2} y={y + 19} textAnchor="middle" style={{ fontSize: 12 }}>{label}</text>
      <text x={x + w / 2} y={y + 34} textAnchor="middle" style={{ fontSize: 10 }}>{sub}</text>
    </g>
  );
  const arrow = (x1: number, y1: number, x2: number, y2: number, label: string) => (
    <g>
      <line x1={x1} y1={y1} x2={x2} y2={y2} style={{ stroke: "var(--ink-2)" }} markerEnd="url(#fin-arrow)" />
      <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 - 6} textAnchor="middle" style={{ fontSize: 10 }}>{label}</text>
    </g>
  );
  return (
    <svg className="chart" viewBox="0 0 640 220" width="100%" role="img" aria-label="the project company between the lender, the equity and the users" data-testid="finance-diagram">
      <defs>
        <marker id="fin-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" style={{ fill: "var(--ink-2)" }} />
        </marker>
      </defs>
      {box(240, 88, 160, "Project company", "the site's mini-grid")}
      {box(470, 20, 150, "Lender", "the debt, its minimum cover")}
      {box(20, 20, 150, "Equity", "the reserve, funded at close")}
      {box(240, 168, 160, "Users", "the tariff")}
      {arrow(400, 100, 470, 52, "P90 cash flow to debt service")}
      {arrow(170, 52, 240, 100, "equity at close")}
      {arrow(320, 168, 320, 132, "the tariff")}
    </svg>
  );
}

