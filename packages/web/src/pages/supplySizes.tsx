// Two charts lead side by side, the capacity by source with the battery beside it, and the energy
// each source delivers over the year; then how the system grows over the project and what it is
// sized to serve; then one table, the sources considered, each with what was sized and one plain
// sentence on why or why not, read from the run's own figures. Every figure is the sizing in force:
// the first estimate until the final sizing lands, then the final sizing's, swapped in whole. Each
// source shows once, in one colour on every chart.
//
// The method behind each source (the search over machine counts, the fuel's procurement cases, the
// power floor's credit and the engines compared) is for working notes: it stays on the parts below
// with working notes on (moved, never lost).

import type { ReactNode } from "react";
import { BarChart, LineChart } from "../charts/kit";
import { Num, fmt, fmtShare } from "../components/Num";
import { ScrollBox } from "../components/ui";
import { SolarLine, solarOf } from "../components/SolarLine";
import type { Study } from "../study";
import type { Value } from "../types";
import { at, num, str, val, type Rec } from "./common";
import { biomassKw, biomassOf } from "./biomassSizing";
import { hydroOf } from "./hydroSizing";
import { windOf } from "./windSizing";
import { useWide } from "./supplyWeek";
import type { SizingKind } from "../supplySelected";
import { sizesYear, type SizesYear } from "./sizesYear";

export type SourceKey = "solar" | "generator" | "biomass" | "wind" | "water";

// one colour a source on every Supply chart: the week's and the months' (otherSources.ts)
export const SOURCE_COLOR: Record<SourceKey | "battery" | "unserved", string> = {
  solar: "--oi-orange",
  battery: "--oi-blue",
  generator: "--oi-vermillion",
  biomass: "--oi-green",
  wind: "--oi-sky",
  water: "--oi-purple",
  unserved: "--oi-grey",
};

export const SOURCE_LABEL: Record<SourceKey, string> = {
  solar: "Solar",
  generator: "Generator",
  biomass: "Biomass",
  wind: "Wind",
  water: "Water",
};

const ORDER: SourceKey[] = ["solar", "generator", "biomass", "wind", "water"];

const n = (v: unknown, d = 1): string => (typeof v === "number" && Number.isFinite(v) ? fmt(v, d) : "–");
const mwh = (kwh: number | null): string => (kwh === null ? "–" : kwh >= 10_000 ? `${fmt(kwh / 1000, 0)} MWh` : `${fmt(kwh / 1000, 1)} MWh`);
const recs = (v: unknown): Rec[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Rec[]) : []);
const kwOf = (v: Value<unknown> | undefined): number => (v && typeof v.value === "number" ? v.value : 0);

/** The hydro scheme the run holds, its rating; null where it holds none. */
function heldHydroKw(hb: unknown): number | null {
  const sized = num(hb, "sizes", "hydro_kw");
  if (sized !== null) return sized;
  const r = hydroOf(hb);
  if (!r) return null;
  const run = recs(r.candidates).find((c) => c.reach_id === r.run_sizing);
  return run && typeof run.rating_kw === "number" ? run.rating_kw : null;
}

export interface Capacity {
  key: SourceKey;
  kw: number;
  v?: Value<unknown>;
}

/** Each source's capacity in force, zeros kept, and the battery beside them. */
export function capacityOf(b: unknown, hb: unknown): { sources: Capacity[]; battery: { kwh?: Value<unknown>; inverter?: Value<unknown> } } {
  const water = heldHydroKw(hb);
  const v: Record<SourceKey, Value<unknown> | undefined> = {
    solar: val(b, "sizes", "pv_kwp"),
    generator: val(b, "sizes", "genset_kw"),
    biomass: biomassKw(b) ?? val(b, "sizes", "biogas_kw"),
    wind: val(b, "sizes", "wind_kw"),
    water: val(b, "sizes", "hydro_kw"),
  };
  return {
    sources: ORDER.map((key) => ({ key, kw: key === "water" && water !== null ? water : kwOf(v[key]), v: v[key] })),
    battery: { kwh: val(b, "sizes", "battery_kwh_usable"), inverter: val(b, "sizes", "battery_inverter_kw") },
  };
}

export interface EnergyPart {
  key: SourceKey | "unserved";
  label: string;
  share: number;
  kwh: number | null;
}

/** The energy delivered over the year by source, as shares of the energy served: the generator's
 * is the sizing's own diesel share, the renewable share split among the sun, the wind, the water
 * and biomass by the energy each delivered, and what nothing serves is unserved. The parts add up
 * to the whole, and the sun's share is the one the headline says. */
export function energyOf(b: unknown): { parts: EnergyPart[]; served: number | null } | null {
  const e = (k: string) => num(b, "energy_kwh", k);
  const served = e("served") ?? e("load");
  const renewable = num(b, "shares", "renewable");
  const diesel = num(b, "shares", "diesel");
  if (renewable === null && diesel === null) return null;
  const unserved = num(b, "shares", "unserved") ?? 0;
  const ren: [SourceKey, number][] = [
    ["solar", e("pv_used") ?? 0],
    ["biomass", e("biomass") ?? 0],
    ["wind", e("wind_used") ?? 0],
    ["water", e("hydro_used") ?? 0],
  ];
  let total = ren.reduce((t, [, x]) => t + Math.max(0, x), 0);
  // an output from before the energy by source: the renewable share is the sun's where the sun is
  // the only renewable source built, and is said as the renewables' together otherwise
  let label: string | null = null;
  if (total === 0 && renewable) {
    const others = ["gasifier_kw", "biogas_kw", "wind_kw", "hydro_kw"].some((k) => (num(b, "sizes", k) ?? 0) > 0);
    ren[0][1] = 1;
    total = 1;
    if (others) label = "Solar and other renewables";
  }
  const parts: EnergyPart[] = [
    ...ren.map(([key, x]) => {
      const share = total > 0 ? ((renewable ?? 0) * Math.max(0, x)) / total : 0;
      return { key, label: key === "solar" && label ? label : SOURCE_LABEL[key], share, kwh: served !== null ? share * served : null };
    }),
    { key: "generator", label: SOURCE_LABEL.generator, share: diesel ?? 0, kwh: served !== null && diesel !== null ? diesel * served : null },
    { key: "unserved", label: "Unserved", share: unserved, kwh: served !== null ? unserved * served : null },
  ];
  // a part under 0.05% would read as 0% on the chart: it is left out, and said nowhere
  return { parts: parts.filter((p) => p.share >= 0.0005), served };
}

/** The sizes by step of the final sizing, where it builds in steps; null for a single build. */
export function growthOf(study: Study): { x: string[]; series: { key: SourceKey | "battery"; label: string; values: number[] }[]; title: string } | null {
  if (!study.swapped) return null;
  const steps = recs(at(study.blocks.block6_mgpy, "sizes_by_step"));
  if (steps.length < 2) return null;
  // the steps by their years, "years" said once in the title
  const x = steps.map((s) => (s.from_year === s.to_year ? n(s.from_year, 0) : `${n(s.from_year, 0)} to ${n(s.to_year, 0)}`));
  const span = `years ${n(steps[0].from_year, 0)} to ${n(steps[steps.length - 1].to_year, 0)}`;
  const col = (k: string) => steps.map((s) => (typeof s[k] === "number" ? (s[k] as number) : 0));
  const bio = steps.map((s) => (Number(s.gasifier_kw) || 0) + (Number(s.biogas_kw) || 0));
  const any = (xs: number[]) => xs.some((v) => v > 0);
  const series = [
    { key: "solar" as const, label: "Solar kWp", values: col("pv_kwp") },
    { key: "battery" as const, label: "Battery kWh", values: col("battery_kwh") },
    { key: "generator" as const, label: "Generator kW", values: col("genset_kw") },
    ...(any(bio) ? [{ key: "biomass" as const, label: "Biomass kW", values: bio }] : []),
    ...(any(col("wind_kw")) ? [{ key: "wind" as const, label: "Wind kW", values: col("wind_kw") }] : []),
  ];
  const pv = col("pv_kwp");
  const grows = pv[pv.length - 1] > pv[0] + 0.05;
  const title = grows
    ? `How the system grows, ${span}: solar ${n(pv[0])} to ${n(pv[pv.length - 1])} kWp`
    : `How the system grows, ${span}: built in full at the start`;
  return { x, series, title };
}

export interface SourceRow {
  key: SourceKey | "battery";
  label: string;
  sized: ReactNode;
  why: string;
}

const pctOf = (x: number | null) => (x === null ? "–" : fmtShare(x));
// "an 18 m hub", "a 24 m hub": the article a number takes as it is said
const article = (num: string) => (/^(8|11(\D|$)|18(\D|$)|8\d)/.test(num) ? "an" : "a");

/** Wind's reason from the site's own reading: the plot's mean at the hub of the machine size that
 * comes closest to passing, against the threshold a turbine needs, where block 5 recorded it. */
function windAtPlot(b5: unknown): { mean: number; hub: number; threshold: number } | null {
  const plot = recs(at(b5, "wind", "placements")).find((p) => p.placement === "plot" || p.label === "plot") ?? recs(at(b5, "wind", "placements"))[0];
  const classes = recs(plot?.classes);
  const best = classes
    .map((c) => ({ mean: num(c, "hub_mean_ms"), hub: num(c, "hub_m"), threshold: num(c, "entry", "threshold_ms"), passes: at(c, "entry", "passes") }))
    .filter((c) => c.mean !== null && c.hub !== null && c.threshold !== null);
  if (best.length === 0) return null;
  const top = best.reduce((a, c) => ((c.mean as number) - (c.threshold as number) > (a.mean as number) - (a.threshold as number) ? c : a));
  return { mean: top.mean as number, hub: top.hub as number, threshold: top.threshold as number };
}

/** The rows of Sources considered: each source once, from the sizing in force. */
export function sourceRows(b: unknown, hb: unknown, b5: unknown): SourceRow[] {
  const cap = capacityOf(b, hb);
  const kw = (k: SourceKey) => cap.sources.find((s) => s.key === k)?.kw ?? 0;
  const energy = energyOf(b);
  const share = (k: SourceKey) => energy?.parts.find((p) => p.key === k)?.share ?? 0;
  const e = (k: string) => num(b, "energy_kwh", k);
  const rows: SourceRow[] = [];

  // the sun
  const avail = e("pv_available");
  const curt = e("pv_curtailed");
  const spilled = avail && curt !== null && avail > 0 ? curt / avail : null;
  rows.push({
    key: "solar",
    label: SOURCE_LABEL.solar,
    sized: <Num v={val(b, "sizes", "pv_kwp")} digits={1} />,
    why:
      kw("solar") > 0
        ? `${pctOf(share("solar"))} of the energy delivered over the year${spilled !== null && spilled > 0.005 ? `, with ${pctOf(spilled)} of what the panels could make spilled when the battery is full and the load is met` : ""}.`
        : "No panels: the run sizes none.",
  });

  // the battery
  const dis = e("battery_discharge");
  rows.push({
    key: "battery",
    label: "Battery",
    sized: (
      <>
        <Num v={cap.battery.kwh} digits={1} /> usable, <Num v={cap.battery.inverter} digits={1} /> inverter
      </>
    ),
    why:
      kwOf(cap.battery.kwh) > 0
        ? `Carries ${dis !== null ? `${mwh(dis)} a year ` : "energy "}from the sunny hours into the evening and the night; its inverter is sized for the largest discharge.`
        : "No battery: the run sizes none.",
  });

  // the generator
  const litres = num(b, "fuel", "litres_per_year");
  rows.push({
    key: "generator",
    label: SOURCE_LABEL.generator,
    sized: <Num v={val(b, "sizes", "genset_kw")} digits={1} />,
    why:
      kw("generator") > 0
        ? `Covers the hours the sun and the battery cannot: ${pctOf(share("generator"))} of the energy${litres !== null ? `, about ${fmt(litres, 0)} litres of diesel a year` : ""}.`
        : "Not built: the sun and the battery serve every hour.",
  });

  // biomass
  const bio = biomassOf(b);
  const gensets = recs(bio?.gensets);
  const budget = gensets.reduce((t, g) => t + (typeof g.budget_kwh === "number" ? g.budget_kwh : 0), 0);
  const fuels = [...new Set(gensets.filter((g) => g.status === "computed").map((g) => String(g.fuel ?? g.genset ?? "")))].filter(Boolean);
  rows.push({
    key: "biomass",
    label: SOURCE_LABEL.biomass,
    sized: kw("biomass") > 0 ? <Num v={biomassKw(b) ?? val(b, "sizes", "biogas_kw")} digits={1} /> : "none",
    why: !bio
      ? "Not considered: the biomass reading is off in Settings, Study options."
      : kw("biomass") > 0
        ? `Burns local ${fuels.length ? fuels.join(" and ") : "fuel"}: ${pctOf(share("biomass"))} of the energy, from a fuel that could make ${mwh(budget)} a year.`
        : budget > 0
          ? `Not built: the local fuel could make about ${mwh(budget)} a year, but the sun and the battery serve the load for less.`
          : "Not built: the reading finds no fuel near the site.",
  });

  // wind
  const w = windOf(b);
  const d = (w?.default ?? {}) as Rec;
  const plot = windAtPlot(b5);
  rows.push({
    key: "wind",
    label: SOURCE_LABEL.wind,
    sized:
      kw("wind") > 0 ? (
        <>
          {typeof d.units === "number" ? `${n(d.units, 0)} machines, ` : ""}
          <Num v={val(b, "sizes", "wind_kw")} digits={1} />
        </>
      ) : (
        "none"
      ),
    why: !w
      ? "Not considered: the wind reading is off in Settings, Study options."
      : kw("wind") > 0
        ? `${pctOf(share("wind"))} of the energy, from the wind at the power house's plot.`
        : d.status === "no_pass" && plot
          ? `Not built: the wind at the plot averages ${n(plot.mean, 1)} m/s at ${article(n(plot.hub, 0))} ${n(plot.hub, 0)} m hub, under the ${n(plot.threshold, 1)} m/s a turbine needs.`
          : d.status === "no_pass"
            ? "Not built: the wind at the plot is too weak for any turbine size considered."
            : "Not built: a turbine would cost more per kWh than the sun and the battery it would replace.",
  });

  // water
  const r = hydroOf(hb);
  const water = kw("water");
  const read = at(b5, "hydro") as Rec | undefined;
  const radius = num(read, "radius_km");
  const flagged = at(read, "flag", "value") === true;
  const noFlow = at(read, "power", "value") === null || at(read, "power", "value") === undefined;
  const candidates = recs(r?.candidates);
  const none = (r?.no_hydro ?? {}) as Rec;
  rows.push({
    key: "water",
    label: SOURCE_LABEL.water,
    sized: water > 0 ? `${n(water)} kW` : "none",
    why:
      water > 0
        ? `A ${n(water)} kW scheme on a nearby stream, held at its rating; the rest of the plant is sized around it.`
        : str(r, "status") === "computed" && candidates.length > 0
          ? `Not built: no scheme within reach costs less over the project than going without one${typeof none.npc_usd === "number" ? ` (USD ${fmt(none.npc_usd, 0)})` : ""}.`
          : flagged && noFlow
            ? `Not sized: streams within ${radius !== null ? `${n(radius, 0)} km` : "reach"} fall enough for a small scheme, but no flow is mapped, so no power can be estimated.`
            : read
              ? `Not built: no mapped stream within ${radius !== null ? `${n(radius, 0)} km` : "reach"} falls enough for a scheme.`
              : "Not considered: the run reads no streams.",
  });
  return rows;
}

/** The headline: the tariff the system is sized at, its energy from the sun and its cost per kWh,
 * in plain words; no engine named. What the figures are is the server's word where it serves one:
 * a first estimate, the final sizing year by year, or the year of largest demand sized once where
 * no final sizing comes. */
export const WHICH_SIZING =
  "The quick sizing finds the tariff; the detailed sizing then sizes PV, the battery and the diesel at that tariff, and those are the sizes shown. Where wind, biomass or a hydro scheme is in the study, their sizes are the quick sizing's, and the detailed sizing builds around them.";

/** Supply's lead, one plain sentence: what sizes the system, at which tariff, and for which year.
 * The energy and its cost follow on the charts and the prices' line. */
export function sizesAnswer(b: unknown, tariff: { words: string; usd: number | null } | null, kind: SizingKind, year: SizesYear | null = null): string {
  const at_ = tariff && tariff.usd !== null ? ` at ${tariff.words}, USD ${fmt(tariff.usd, 3)}/kWh` : "";
  const design = num(b, "design_year");
  const largest = `${design !== null ? `year ${n(design, 0)}, the year` : "the year"} of largest demand`;
  // the year the sizes stand for, the year Summary leads with too
  const held = year ? (year.words.startsWith("from") ? `; the sizes shown hold ${year.words}` : `; the sizes shown are ${year.words}`) : "";
  return kind === "steps"
    ? `The detailed sizing sizes the system year by year${at_}${held}.`
    : kind === "once"
      ? `The detailed sizing sizes the system for ${largest}${at_ ? `,${at_}` : ""}.`
      : `A first estimate sizes the system${at_}${year ? `, ${year.words}` : design !== null ? `, for ${largest}` : ""}.`;
}

export function sizesAnswerWhy(kind: SizingKind): string {
  return kind === "first" ? `These are the quick sizing's figures until the detailed sizing is in. ${WHICH_SIZING}` : WHICH_SIZING;
}

export function SupplySizes({
  study,
  b,
  hb,
  answer,
  answerWhy,
  above,
  serves,
  below,
  kind,
}: {
  study: Study;
  b: unknown;
  hb: unknown;
  answer: string;
  // which sizing, on the hover
  answerWhy?: string;
  // what the figures are: the growth note says a final sizing is coming only while one is
  kind?: SizingKind;
  above?: ReactNode;
  serves?: ReactNode;
  below?: ReactNode;
}) {
  const cap = capacityOf(b, hb);
  const energy = energyOf(b);
  const growth = growthOf(study);
  const rows = sourceRows(b, hb, study.blocks.block5);
  const solar = solarOf(study.blocks.block5);
  const design = num(b, "design_year");
  const year = sizesYear(study, b);
  const sunShare = energy?.parts.find((p) => p.key === "solar")?.share ?? null;
  const unserved = energy?.parts.find((p) => p.key === "unserved")?.share ?? 0;
  // on a phone each chart takes the screen's width: the kit's own drawing keeps its type readable
  const wide = useWide();
  // a fragment, so the table's box is the panel's own last child and takes the height left
  return (
    <>
      <p className="answer" data-testid="answer" data-tour="finding" title={answerWhy}>
        {answer}
      </p>
      {above}
      <div className="supply-sizes-row" data-testid="supply-sizes">
        <div className="supply-cap" data-testid="supply-capacity">
          {/* zeros kept: a source not built is a bar of 0, and the table says why; the categories
              name the sources in their colours, so no legend repeats them */}
          <BarChart
            title={`Installed capacity by source${year ? `, ${year.short}` : ""}`}
            categories={cap.sources.map((s) => SOURCE_LABEL[s.key])}
            series={cap.sources.map((s, i) => ({
              label: SOURCE_LABEL[s.key],
              values: cap.sources.map((_, j) => (j === i ? Math.round(s.kw * 10) / 10 : 0)),
              color: SOURCE_COLOR[s.key],
            }))}
            unit="kW"
            digits={1}
            stacked
            legend={false}
            w={wide ? 240 : 300}
          />
          <div className="supply-battery" data-testid="supply-battery" style={{ borderColor: `var(${SOURCE_COLOR.battery})` }}>
            <b>Battery</b>
            <span>
              <Num v={cap.battery.kwh} digits={1} />
            </span>
            <span className="sub">usable</span>
            <span>
              <Num v={cap.battery.inverter} digits={1} />
            </span>
            <span className="sub">inverter</span>
          </div>
        </div>
        <div className="supply-energy" data-testid="supply-energy">
          {energy && energy.parts.length > 0 ? (
            <BarChart
              title={`Energy delivered${energy.served !== null ? `, ${fmt(energy.served, 0)} kWh a year` : " over the year"}${sunShare !== null ? `: ${fmtShare(sunShare)} from the sun` : ""}${unserved > 0 ? `, ${fmtShare(unserved)} unserved` : ""}`}
              categories={[design !== null ? `Year ${n(design, 0)}` : "The year"]}
              series={energy.parts.map((p) => ({
                label: p.label,
                values: [Math.round(p.share * 1000) / 10],
                color: SOURCE_COLOR[p.key],
              }))}
              unit="%"
              digits={1}
              stacked
              w={340}
            />
          ) : (
            <p className="note">The sizing reports no energy by source.</p>
          )}
          {/* who it is sized to serve, under what delivers it: the year's energy both ways */}
          {serves}
        </div>
      </div>
      <div className={`supply-sizes-row${below ? "" : " one"}`}>
        <div className="supply-growth" data-testid="supply-growth">
          {growth ? (
            <LineChart
              title={growth.title}
              x={growth.x}
              series={growth.series.map((s) => ({ label: s.label, values: s.values, color: SOURCE_COLOR[s.key] }))}
              height={wide ? 110 : 140}
              w={wide ? (below ? 320 : 640) : undefined}
              digits={1}
            />
          ) : (
            <p className="note">
              <b>How the system grows.</b>{" "}
              {(kind ?? (study.swapped ? "steps" : "first")) === "steps"
                ? "Built in full at the start: the sizes hold for every year of the project."
                : `Sized once, for year ${design !== null ? n(design, 0) : "–"}, the year of largest demand${kind === "once" ? "." : ", until the final sizing adds its steps."}`}
            </p>
          )}
        </div>
        {below && <div className="supply-below">{below}</div>}
      </div>
      <ScrollBox label="Sources considered">
        <table className="t supply-sources" data-testid="supply-sources">
          <thead>
            <tr>
              <th>Sources considered</th>
              <th>What was sized{year ? `, ${year.short}` : ""}</th>
              <th>Why, from this run&apos;s figures</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} data-source={r.key}>
                <td>
                  <span className="swatch" style={{ background: `var(${SOURCE_COLOR[r.key]})` }} aria-hidden="true" /> {r.label}
                </td>
                <td>
                  {r.sized}
                  {r.key === "solar" && solar ? (
                    <div className="sub">
                      <SolarLine s={solar} />
                    </div>
                  ) : null}
                </td>
                <td>{r.why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollBox>
    </>
  );
}
