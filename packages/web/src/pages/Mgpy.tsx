// Page 7's second sub-page, MicroGridsPy: block 6's reported engine at the tariff the verdict
// reports, year by year with capacity expansion. Every output is on the page, the headline ones in
// tiles and charts, the rest foldable, and the whole output in its field tree (rule zero).

import { useMemo, useState, type ReactNode } from "react";
import { useWorkingNotes } from "../workingNotes";
import { YearsChart } from "../components/charts";
import { BarChart, LineChart } from "../charts/kit";
import { fmt } from "../components/Num";
import { NARROW_PX, usePanelPx } from "../panelWidth";
import { AllOutputs, Block, Callout, KV, More, PageHead, Parts, ScrollBox, Story, Tile, human, type KvRow } from "../components/ui";
import { columnWords } from "./mgpyColumns";
import { siteLayer } from "../map/MapView";
import type { PageProps } from "../App";
import { BlockWait, at, num, str, val, type Rec } from "./common";
import { usePageMap } from "./maps";
import { SizingChip } from "../components/Sizing";
import { useSizing } from "./sizing";
import { tariffName } from "../tariffNames";
import { MgpyWind, mgpyWindOf } from "./mgpyWind";
import { MgpyBiomass, mgpyBiomassKw, mgpyBiomassOf } from "./mgpyBiomass";
import { MgpyHydro, mgpyHydroKw, mgpyHydroOf } from "./mgpyHydro";
import type { MgpyState, Sizing } from "../sizing";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// what MicroGridsPy's tab says of its step on this run: nothing once it is done, and
// on a run saved before the step existed, that it is not in the run (never "computing")
const TAB_STATE: Record<MgpyState, string> = {
  absent: " (not in this run)",
  engine: "",
  waiting: " (computing)",
  running: " (computing)",
  failed: " (failed)",
  not_run: " (not run)",
  off: " (off in this batch)",
  done: "",
};

/** MicroGridsPy's state for its tab: the sizing's, and on a run from before the
 * preview-first design whether its step is in the run at all (`loaded`: its output is). */
export function tabState(study: PageProps["study"], s: Sizing, loaded: boolean): MgpyState {
  if (s.state !== "absent") return s.state;
  const row = study.status?.blocks.find((x) => x.block === "block6_mgpy");
  if (!row) return "absent";
  if (row.status === "failed") return "failed";
  return loaded ? "done" : "running";
}

/** The two sub-pages of page 7: the sizing the pages show (the preview LP's, or once
 * MicroGridsPy is done its sizing of the verdict's point) and MicroGridsPy in full. */
export function SupplyTabs({
  on,
  go,
  state,
  swapped = false,
}: {
  on: "preview" | "mgpy";
  go: PageProps["go"];
  state: MgpyState;
  swapped?: boolean;
}) {
  return (
    <div className="seg subtabs" role="tablist" aria-label="Supply engines">
      <button className={on === "preview" ? "on" : ""} role="tab" aria-selected={on === "preview"} onClick={() => go("supply")}>
        {swapped ? "The verdict's sizing" : "Preview LP"}
      </button>
      <button className={on === "mgpy" ? "on" : ""} role="tab" aria-selected={on === "mgpy"} onClick={() => go("mgpy")}>
        MicroGridsPy{TAB_STATE[state] ?? ""}
      </button>
    </div>
  );
}

// the columns of the step's own tables in reading order (the output's keys come sorted)
const COLUMNS: Record<string, string[]> = {
  steps: ["step", "from_year", "to_year", "pv_kwp", "battery_kwh", "genset_kw", "capex_added_usd"],
  yearly: [
    "year",
    "step",
    "demand_kwh",
    "pv_kwh",
    "genset_kwh",
    "battery_discharge_kwh",
    "battery_charge_kwh",
    "unserved_kwh",
    "unserved_share",
    "curtailed_kwh",
    "fuel_l",
    "co2_kg",
    "battery_cycles",
  ],
  monthly: [
    "month",
    "demand_kwh",
    "pv_kwh",
    "pv_used_kwh",
    "curtailed_kwh",
    "discharge_kwh",
    "charge_kwh",
    "genset_kwh",
    "unserved_kwh",
  ],
  investment: ["technology", "first_step_usd", "expansions_usd", "total_usd", "unit_price"],
  om: ["technology", "share_of_capex_a_year", "usd_a_year_last_step"],
  costed: ["line", "capital", "replacements", "salvage", "fixed_om", "running", "total"],
};

// each table's columns in plain words, with their units: `columnWords` in mgpyColumns.ts


// the re-cost's lines as the page names them (block 6's accounting on MicroGridsPy's sizing)
const COSTED_LINES: Record<string, string> = {
  pv_array: "PV array",
  pv_inverter: "PV inverter",
  battery_cells: "Battery cells",
  battery_inverter: "Battery inverter-charger",
  genset_new: "Generator",
  genset_existing: "Existing generator kept",
  fuel: "Fuel",
  genset_running_om: "Generator running O&M",
  wind: "Wind, the fractional mix",
  gasifier_genset: "Gasifier genset",
  biogas_plant: "Biogas genset",
  biomass_fuel: "Biomass fuel collection",
  hydro: "Hydro scheme, held at its rating (bill and tie line)",
};

function Table({
  rows,
  digits = 2,
  order,
  digitsOf,
}: {
  rows: Rec[];
  digits?: number;
  order?: string[];
  // a column's own digits, where one table joins two that had their own (the by-technology table)
  digitsOf?: Record<string, number>;
}) {
  const cols = useMemo(() => {
    const seen: string[] = [...(order ?? [])].filter((c) => rows.some((r) => c in r));
    // any column the order does not name still shows, after the named ones (rule zero)
    for (const r of rows) for (const k of Object.keys(r)) if (!seen.includes(k)) seen.push(k);
    return seen;
  }, [rows, order]);
  const px = usePanelPx();
  const cell = (c: string, v: unknown) =>
    typeof v === "number" ? fmt(v, Math.abs(v) >= 100 ? 0 : (digitsOf?.[c] ?? digits)) : v === null || v === undefined ? "–" : String(v);
  // in a Narrow card a table of many columns turns on its side: one row a column, one column a row,
  // headed by the rows' first column (a step, a technology), so it fits the card instead of
  // scrolling sideways (Narrow the default on every page)
  if (px !== null && px < NARROW_PX && cols.length > 5 && rows.length <= 6) {
    const [head, ...rest] = cols;
    return (
      <div className="tw">
        <table className="t turned" data-turned="">
          <thead>
            <tr>
              <th>{columnWords(head)}</th>
              {rows.map((r, i) => (
                <th key={i} className="n">
                  {cell(head, r[head])}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rest.map((c) => (
              <tr key={c}>
                <th scope="row">{columnWords(c)}</th>
                {rows.map((r, i) => (
                  <td key={i} className={typeof r[c] === "number" ? "n" : ""}>
                    {cell(c, r[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <div className="tw">
      {/* every column a figure: the heads wrap, balanced on two lines at most, so the columns
          narrow to their figures and the table keeps within its card at Wide */}
      <table className="t fit-narrow">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c} className={typeof rows[0]?.[c] === "number" ? "n" : ""}>
                <span className="two" style={{ minWidth: "10ch" }}>
                  {columnWords(c)}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => {
                const v = r[c];
                return (
                  <td key={c} className={typeof v === "number" ? "n" : ""}>
                    {cell(c, v)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Investment and O&M by technology as one table, joined on the technology. Every row and column of
 * both is kept, each O&M column at the three digits its own table gave it; a technology in one
 * table only gets its own row. */
export function byTechnology(inv: Rec[], om: Rec[]): { rows: Rec[]; digitsOf: Record<string, number> } {
  const rows: Rec[] = inv.map((r) => ({ ...r }));
  const invCols = new Set(inv.flatMap((r) => Object.keys(r)));
  const digitsOf: Record<string, number> = {};
  for (const o of om) {
    let row = rows.find((r) => r.technology === o.technology);
    if (!row) {
      row = { technology: o.technology };
      rows.push(row);
    }
    for (const [k, v] of Object.entries(o)) {
      if (k === "technology") continue;
      // a name both tables use keeps the O&M one apart
      const key = invCols.has(k) ? `om_${k}` : k;
      row[key] = v;
      digitsOf[key] = 3;
    }
  }
  return { rows, digitsOf };
}

function pct(x: unknown): string {
  return typeof x === "number" ? `${fmt(x * 100, 1)}%` : "–";
}

// `part` names the part drawn first (the tests' way to read one)
/** A part of MicroGridsPy's results: its id, its title and what it draws. */
export interface MgpyPart {
  id: string;
  title: string;
  body: ReactNode;
}

/** MicroGridsPy's results as parts, once it has sized a system (null before, or when it did not):
 * MicroGridsPy is not a page of its own, so Supply's sub-pages each draw the parts that belong to
 * them. Its story and whether it differs from the preview LP beyond a threshold come with them. */
export function useMgpyParts(study: PageProps["study"]): { b: Rec; differ: boolean; story: ReactNode; parts: MgpyPart[] } | null {
  const b = study.blocks.block6_mgpy as Rec | undefined;
  const [month, setMonth] = useState(0);
  const workingNotes = useWorkingNotes();
  if (!b || str(b, "status") !== "computed") return null;
  const tariff = (at(b, "tariff") ?? {}) as Rec;
  const agree = (at(b, "agreement") ?? {}) as Rec;
  const agreeRows = (agree.rows ?? []) as Rec[];
  const steps = (at(b, "sizes_by_step") ?? []) as Rec[];
  const yearly = (at(b, "yearly") ?? []) as Rec[];
  const monthly = (at(b, "monthly_energy_kwh") ?? []) as Rec[];
  const typical = (at(b, "typical_days") ?? []) as Rec[];
  const parts = (at(b, "npc_parts") ?? {}) as Rec;
  const cc = (at(b, "costed") ?? {}) as Rec;
  const ccLines = (cc.lines ?? {}) as Record<string, Rec>;
  const ccRows: Rec[] = Object.entries(ccLines).map(([k, r]) => ({ line: COSTED_LINES[k] ?? human(k), ...r }));
  const inverter = (cc.battery_inverter ?? {}) as Rec;
  const capCheck = (inverter.check ?? {}) as Rec;
  const capped = (capCheck.capped ?? {}) as Rec;
  const uncapped = (capCheck.uncapped ?? {}) as Rec;
  const signed = (x: unknown, d = 0) => (typeof x === "number" ? `${x >= 0 ? "+" : ""}${fmt(x, d)}` : "–");
  const lives = (cc.lives ?? {}) as Rec;
  const checks = (cc.checks ?? {}) as Record<string, number[]>;
  const costedNpc = typeof cc.npc_usd === "number" ? cc.npc_usd : null;
  const costedLcoe = typeof cc.lcoe_usd_kwh === "number" ? cc.lcoe_usd_kwh : null;
  // a run from before the re-cost (mgpy/2 and earlier) carries MicroGridsPy's objective
  // alone: it opens as it did
  const recost = costedNpc !== null;
  const inv = (at(b, "investment_by_technology") ?? []) as Rec[];
  const om = (at(b, "om_by_technology") ?? []) as Rec[];
  const tech = byTechnology(inv, om);
  const fy = (at(b, "final_year") ?? {}) as Rec;
  const battery = (at(b, "battery") ?? {}) as Rec;
  const gen = (at(b, "generator") ?? {}) as Rec;
  const partial = (gen.partial_load ?? {}) as Rec;
  const inputs = (at(b, "inputs") ?? {}) as Rec;
  const prices = (inputs.prices ?? {}) as Rec;
  // the solver's own settings are for working notes: a reader sees the solver by its name (part B:
  // "hide them")
  const solveAll = (at(b, "solve") ?? {}) as Rec;
  const solve = workingNotes ? solveAll : (Object.fromEntries(Object.entries(solveAll).filter(([k]) => k !== "highs_options")) as Rec);
  const solver = String(solve.solver ?? "");
  const solverShown = workingNotes ? solver : solver.replace(/\s*\([a-z0-9_]+\)$/, "");
  const tables = (at(b, "tables") ?? {}) as Record<string, Rec[]>;
  const notes = (at(b, "notes") ?? []) as string[];
  const row = study.status?.blocks.find((x) => x.block === "block6_mgpy");
  const secs = row?.duration_ms !== null && row?.duration_ms !== undefined ? row.duration_ms / 1000 : null;
  const within = agree.within;
  const days = typical.filter((t) => Number(t.month) === month + 1);
  const years = yearly.map((y) => Number(y.year));
  const stepOf = new Map(steps.map((s) => [Number(s.step), s]));
  const story = (
    <Story>
        At USD {fmt(Number(tariff.tariff_usd_kwh ?? NaN), 3)}/kWh, MicroGridsPy sizes {fmt(num(b, "sizes", "pv_kwp") ?? NaN, 1)} kWp of PV,{" "}
        {fmt(num(b, "sizes", "battery_kwh_usable") ?? NaN, 1)} kWh of battery and a {fmt(num(b, "sizes", "genset_kw") ?? NaN, 1)} kW generator
        {val(b, "sizes", "wind_kw") ? <>, with {fmt(num(b, "sizes", "wind_kw") ?? NaN, 1)} kW of wind</> : null}
        {mgpyHydroKw(b) !== null ? <> around the {fmt(mgpyHydroKw(b) ?? NaN, 1)} kW hydro scheme</> : null}, at{" "}
        {fmt((recost ? costedLcoe : num(b, "lcoe_usd_kwh")) ?? NaN, 3)} USD per kWh served.
    </Story>
  );
  const list: MgpyPart[] = [
          {
            id: "sizes",
            title: "Sizes",
            body: (
              <>
                <p className="note" data-testid="mgpy-sizes-detail">
                  At USD {fmt(Number(tariff.tariff_usd_kwh ?? NaN), 3)}/kWh ({tariffName(tariff.rule ?? tariff.kind)}), the
                  sizes are the last expansion step&apos;s, from {fmt(num(b, "sizes", "pv_kwp_first") ?? NaN, 1)} kWp and{" "}
                  {fmt(num(b, "sizes", "battery_kwh_first") ?? NaN, 1)} kWh in the first
                  {recost ? (
                    <>
                      , with a {fmt(Number(inverter.kw ?? NaN), 1)} kW inverter-charger for its largest discharge. Costed as the quick sizing is
                      costed, its net present cost is {fmt(costedNpc ?? NaN)} USD; MicroGridsPy&apos;s own objective counts{" "}
                      {fmt(num(b, "npc_usd") ?? NaN)} USD.
                    </>
                  ) : (
                    <>. Its net present cost is {fmt(num(b, "npc_usd") ?? NaN)} USD.</>
                  )}{" "}
                  {str(b, "engine")}.
                </p>
                <div className="note">
                  {str(b, "resolution")} · discount rate {fmt((num(b, "discount_rate") ?? 0) * 100, 1)}% ({val(b, "discount_rate")?.note ?? ""})
                </div>
                <ScrollBox label="The sizes in figures">
                  <div className="tiles">
                    <Tile label="PV" v={val(b, "sizes", "pv_kwp")} digits={1} />
                    <Tile label="Battery, usable" v={val(b, "sizes", "battery_kwh_usable")} digits={1} />
                    <Tile label="Generator" v={val(b, "sizes", "genset_kw")} digits={1} />
                    {val(b, "sizes", "wind_kw") && <Tile label="Wind, fractional mix" v={val(b, "sizes", "wind_kw")} digits={1} />}
                    {mgpyBiomassKw(b) !== null && <Tile label="Biomass gensets" value={mgpyBiomassKw(b)} unit="kW" tag="default" digits={1} />}
                    {mgpyHydroKw(b) !== null && <Tile label="Hydro, held" value={mgpyHydroKw(b)} unit="kW" tag="default" digits={1} />}
                    {recost ? (
                      <>
                        <Tile label="Inverter-charger" value={typeof inverter.kw === "number" ? inverter.kw : null} unit="kW" tag="default" digits={1} />
                        <Tile
                          label="Net present cost"
                          value={costedNpc}
                          unit="USD"
                          tag="default"
                          digits={0}
                          sub={`costed as the quick sizing is costed; the detailed sizing's own objective ${fmt(num(b, "npc_usd") ?? NaN)} USD`}
                        />
                        <Tile label="Cost per kWh served" value={costedLcoe} unit="USD/kWh" tag="default" digits={3} />
                      </>
                    ) : (
                      <>
                        <Tile label="Net present cost" v={val(b, "npc_usd")} digits={0} />
                        <Tile label="Cost per kWh served" v={val(b, "lcoe_usd_kwh")} digits={3} />
                      </>
                    )}
                    <Tile label="Diesel over the project" v={val(b, "emissions", "fuel_project_l")} digits={0} />
                    <Tile label="CO2 over the project" v={val(b, "emissions", "co2_project_t")} digits={1} />
                    <Tile label="Unserved, final year" value={typeof fy.unserved_share === "number" ? fy.unserved_share : null} unit="share" tag="default" />
                    <Tile label="Solve" value={secs} unit="s" tag={null} digits={0} sub={solverShown} />
                  </div>
                </ScrollBox>
              </>
            ),
          },
          {
            id: "preview",
            title: "Against the preview LP",
            body: (
              <>
                {within === true && <Callout kind="info">{String(agree.statement ?? "")}</Callout>}
              <Block
                title="Against the preview LP"
                how="The agreement test: at the same inputs, MicroGridsPy's NPC within 10% of the preview's, PV within 15%, battery within 20%. MicroGridsPy's NPC is costed as block 6 costs the preview's, without the lost-load penalty, so what separates them is the sizing and the dispatch."
              >
                <ul className="note" style={{ margin: "0 0 6px", paddingLeft: 18 }}>
                  {((agree.why_they_differ ?? []) as string[]).map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
                <ScrollBox label="The two sizings side by side">
                  <table className="t" data-testid="mgpy-agreement">
                    <thead>
                      <tr>
                        <th></th>
                        <th className="n">Preview LP</th>
                        <th className="n">MicroGridsPy</th>
                        <th className="n">Difference</th>
                        <th className="n">Threshold</th>
                        <th>Within</th>
                      </tr>
                    </thead>
                    <tbody>
                      {agreeRows.map((r) => (
                        <tr key={String(r.quantity)}>
                          <td>{String(r.quantity)}</td>
                          <td className="n">{fmt(Number(r.preview ?? NaN), 1)}</td>
                          <td className="n">{fmt(Number(r.mgpy ?? NaN), 1)}</td>
                          <td className="n">{pct(r.difference)}</td>
                          <td className="n">{r.threshold === null ? "shown" : pct(r.threshold)}</td>
                          <td>{r.within === null ? "–" : r.within ? "yes" : "no"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </ScrollBox>
              </Block>
              </>
            ),
          },
          {
            id: "steps",
            title: "Sizes by year",
            body: (
              <>
              <Block
                title="Sizes by year"
                how="MicroGridsPy's multi-year capacity expansion: the system is sized at the start of each step for the years it covers and may only grow. The capex each step adds is at the catalogue's prices with the soft costs."
              >
                {years.length > 0 && (
                  <YearsChart
                    years={years}
                    bars={years.map((y) => Number(stepOf.get(Number(yearly.find((r) => Number(r.year) === y)?.step))?.battery_kwh ?? 0))}
                    line={years.map((y) => Number(stepOf.get(Number(yearly.find((r) => Number(r.year) === y)?.step))?.pv_kwp ?? 0))}
                    barLabel="battery, kWh"
                    lineLabel="PV, kWp"
                  />
                )}
                <ScrollBox label="The expansion steps as a table">
                  <Table rows={steps} order={COLUMNS.steps} />
                </ScrollBox>
              </Block>
              </>
            ),
          },
          // the other sources MicroGridsPy carried, where the run has any, their own part
          ...(mgpyWindOf(b) || mgpyBiomassOf(b) || mgpyHydroOf(b)
            ? [
                {
                  id: "sources",
                  title: "Wind, water and biomass",
                  body: (
                    <>
                      <MgpyWind b={b} />
                      <MgpyBiomass b={b} />
                      <MgpyHydro b={b} />
                    </>
                  ),
                },
              ]
            : []),
          // the typical day's two parts, where the run has typical days
          ...(typical.length > 0
            ? [
              {
                id: "days",
                title: "Typical days",
                body: (
                  <>
                  {typical.length > 0 && (
                    <Block
                      title="Twelve typical days"
                      how="Each month's average day in the final year, solved on its 8,760 hours with the sizes fixed: the demand, what serves it, the battery's charge and its state of charge."
                    >
                      <div className="seg months" role="tablist" aria-label="month">
                        {MONTHS.map((m, i) => (
                          <button key={m} className={i === month ? "on" : ""} onClick={() => setMonth(i)}>
                            {m}
                          </button>
                        ))}
                      </div>
                      <LineChart
                        title={`An average day in ${MONTHS[month]}, hour by hour`}
                        x={days.map((_, h) => `${String(h).padStart(2, "0")}:00`)}
                        unit="kW"
                        series={[
                          { label: "demand", values: days.map((d) => Number(d.demand_kw)), color: "--ink-2", dashed: true },
                          { label: "PV", values: days.map((d) => Number(d.pv_kw) - Number(d.curtailed_kw)), color: "--oi-orange" },
                          { label: "battery out", values: days.map((d) => Number(d.discharge_kw)), color: "--oi-blue" },
                          { label: "battery in", values: days.map((d) => -Number(d.charge_kw)), color: "--oi-sky" },
                          { label: "generator", values: days.map((d) => Number(d.genset_kw)), color: "--oi-vermillion" },
                          { label: "unserved", values: days.map((d) => Number(d.unserved_kw)), color: "--oi-purple" },
                        ]}
                      />
                    </Block>
                  )}
                  </>
                ),
              },
              {
                id: "charge",
                title: "State of charge",
                body: (
                  <>
                  {typical.length > 0 && (
                    <Block title="The battery's state of charge on the same day">
                      {/* the typical day's second chart, a part of its own (one chart a part); the
                         month chosen here or on the typical day is the same month */}
                      <div className="seg months" role="tablist" aria-label="month">
                        {MONTHS.map((m, i) => (
                          <button key={m} className={i === month ? "on" : ""} onClick={() => setMonth(i)}>
                            {m}
                          </button>
                        ))}
                      </div>
                      {/* a share on a 0 to 100% axis */}
                      <LineChart
                        title={`The battery's charge through an average day in ${MONTHS[month]}`}
                        x={days.map((_, h) => `${String(h).padStart(2, "0")}:00`)}
                        series={[{ label: "state of charge", values: days.map((d) => Number(d.soc_share ?? 0) * 100), color: "--oi-green" }]}
                        unit="%"
                        yMax={100}
                        digits={0}
                        height={130}
                      />
                    </Block>
                  )}
                  </>
                ),
              },
              ]
            : []),
          {
            id: "months",
            title: "Months",
            body: (
              <>
              {monthly.length > 0 && (
                <Block title="Monthly energy balance" how="The final year's energy by month on its 8,760 hours: the demand and what serves it, what the sun gives beyond it (curtailed) and what nothing serves.">
                  <LineChart
                    title="The final year's energy, month by month"
                    x={MONTHS.slice(0, monthly.length)}
                    unit="kWh"
                    series={[
                      { label: "demand", values: monthly.map((m) => Number(m.demand_kwh)), color: "--ink-2", dashed: true },
                      { label: "PV used", values: monthly.map((m) => Number(m.pv_used_kwh)), color: "--oi-orange" },
                      { label: "battery out", values: monthly.map((m) => Number(m.discharge_kwh)), color: "--oi-blue" },
                      { label: "generator", values: monthly.map((m) => Number(m.genset_kwh)), color: "--oi-vermillion" },
                      { label: "curtailed", values: monthly.map((m) => Number(m.curtailed_kwh)), color: "--oi-yellow" },
                      { label: "unserved", values: monthly.map((m) => Number(m.unserved_kwh)), color: "--oi-purple" },
                    ]}
                  />
                  {/* the months' table ends its part in its own box */}
                  <ScrollBox label="The months as a table">
                    <Table rows={monthly} digits={1} order={COLUMNS.monthly} />
                  </ScrollBox>
                </Block>
              )}
              </>
            ),
          },
          {
            id: "years",
            title: "Years",
            body: (
              <>
              <Block
                title="Year by year"
                how="Each year of the capacity expansion, its energies counted for the days each representative day stands for: the demand, the generator's energy and fuel, what is unserved and curtailed, and the battery's cycles."
              >
                {yearly.length > 0 && (
                  <YearsChart
                    years={years}
                    bars={yearly.map((y) => Number(y.fuel_l))}
                    line={yearly.map((y) => Number(y.demand_kwh))}
                    barLabel="diesel, litres"
                    lineLabel="demand, kWh"
                  />
                )}
                {/* the years' table ends its part in its own box */}
                <ScrollBox label="The years as a table">
                  <Table rows={yearly} digits={3} order={COLUMNS.yearly} />
                </ScrollBox>
              </Block>
              </>
            ),
          },
          ...(recost
            ? [
                {
                  id: "recost",
                  title: "Costed as the preview's",
                  body: (
                    <>
                    <Block
                      title="Costed as the quick sizing is costed"
                      how="MicroGridsPy's sizes at each step and its dispatch on block 6's accounting, the NPC the pages and the banner compare: each component bought in its step's first year and replaced at its life, the last unit's remaining life credited at the end, fixed O&M a share of capex on what is installed; the PV inverter at its own life, the battery at its calendar or cycle life (whichever first, on MicroGridsPy's cycles), the inverter-charger from the dispatch, the generator at its life from its running hours. The lost load stays out, as in block 6."
                    >
                      <div className="note">
                        Net present cost {fmt(costedNpc ?? NaN)} USD without the lost load ({fmt(Number((cc.parts as Rec | undefined)?.lost_load_penalty ?? NaN))} USD). MicroGridsPy&apos;s
                        own investment, O&amp;M and salvage rebuilt from its sizes:{" "}
                        {Object.entries(checks)
                          .map(([k, [a, b2]]) => `${human(k).toLowerCase()} ${fmt(a)} against ${fmt(b2)}`)
                          .join(", ")}
                        .
                      </div>
                      {/* the re-cost's table last, in its own box */}
                      <ScrollBox label="Costed as the quick sizing is costed">
                        <Table rows={ccRows} order={COLUMNS.costed} />
                      </ScrollBox>
                    </Block>
                    </>
                  ),
                },
              ]
            : []),
          {
            id: "objective",
            title: "Its own objective",
            body: (
              <>
              <Block title="MicroGridsPy's own objective" how="MicroGridsPy's net present cost as it optimises it: investment at each step, operation and maintenance, the battery's wear on every kWh cycled, the fuel with the generator's running O&M, the lost load, less the salvage value. It sizes and dispatches on this; the re-cost is what the pages compare.">
                <BarChart
                  title="Its objective's parts (the salvage a credit)"
                  categories={Object.keys(parts).map((k) => k.replace(/_/g, " "))}
                  series={[{ label: "net present cost", values: Object.values(parts).map((v) => Math.abs(Number(val(v)?.value ?? 0))), color: "--oi-blue" }]}
                  unit="USD"
                  digits={0}
                />
                <div className="note">
                  MicroGridsPy&apos;s objective {fmt(num(b, "npc_usd") ?? NaN)} USD (the salvage is a credit). By technology at the catalogue&apos;s prices:
                </div>
                {/* investment and O&M by technology, one table joined on the technology, last in
                   its box */}
                <ScrollBox label="By technology">
                  <Table rows={tech.rows} order={[...COLUMNS.investment, ...COLUMNS.om.filter((c) => c !== "technology")]} digitsOf={tech.digitsOf} />
                </ScrollBox>
              </Block>
              </>
            ),
          },
          {
            id: "battery",
            title: "Battery",
            body: (
              <>
              <Block title="Battery" how="MicroGridsPy 2.1 counts the battery's wear as a replacement cost on every kWh charged and discharged, its price over twice its cycle life; it has no capacity fade.">
                <ScrollBox label="Battery">
                  <div className="kvbox">
                    <KV
                      rows={[
                        ["Capacity, usable", `${fmt(Number(battery.capacity_kwh ?? NaN), 1)} kWh`],
                        ["State of charge, lowest and mean", `${pct(battery.soc_min_share)} and ${pct(battery.soc_mean_share)}`],
                        ["Equivalent cycles, final year", fmt(Number(battery.equivalent_cycles_final_year ?? NaN), 0)],
                        ["Throughput, final year", `${fmt(Number(battery.throughput_kwh_final_year ?? NaN))} kWh`],
                        ["Cycle life", fmt(Number(battery.cycle_life ?? NaN))],
                        ["Life at this cycling", battery.implied_life_years === null ? "–" : `${fmt(Number(battery.implied_life_years), 1)} years`],
                        ["Wear cost", `USD ${fmt(Number(battery.wear_usd_per_kwh_cycled ?? NaN), 4)} per kWh cycled`],
                        [recost ? "Wear over the project, in the objective" : "Wear over the project", `USD ${fmt(Number(battery.wear_npc_usd ?? NaN))}`],
                        ...((recost
                          ? [
                              [
                                "Life in the re-cost",
                                `${fmt(Number(lives.battery_years ?? NaN), 1)} years: ${fmt(Number(lives.battery_calendar_years ?? NaN), 0)} on the calendar or ${fmt(Number(lives.battery_cycle_life ?? NaN))} cycles at ${fmt(Number(lives.battery_cycles_a_year ?? NaN), 0)} a year, whichever first`,
                              ],
                              [
                                "Inverter-charger",
                                `${fmt(Number(inverter.kw ?? NaN), 2)} kW: the largest discharge, ${fmt(Number(inverter.discharge_peak_kw ?? NaN), 2)} kW (${String(inverter.discharge_peak_in ?? "–")})${inverter.raised ? `, raised so the capped final year adds at most ${fmt(Number(capCheck.tolerance_kwh ?? NaN), 1)} kWh of unmet load` : ""}${inverter.checked === false ? ` (not checked: ${String(inverter.stopped ?? "")})` : ""}, at most ${fmt(Number(inverter.c_rate_cap_kw ?? NaN), 2)} kW at the C-rate; MicroGridsPy prices no battery power, and its charge peaks at ${fmt(Number(inverter.charge_peak_kw ?? NaN), 2)} kW`,
                              ],
                              ...((Object.keys(capped).length
                                ? [
                                    [
                                      "Final year, charge and discharge capped at the rating",
                                      `unmet load ${fmt(Number(capped.unserved_kwh ?? NaN), 1)} kWh against ${fmt(Number(uncapped.unserved_kwh ?? NaN), 1)} uncapped; curtailment ${signed(capCheck.extra_curtailed_kwh)} kWh, the generator ${signed(capCheck.extra_genset_running_hours)} hours and ${signed(capCheck.extra_fuel_l)} litres`,
                                    ],
                                  ]
                                : []) as KvRow[]),
                            ]
                          : []) as KvRow[]),
                        ["Hours charging and discharging at once, final year", fmt(Number(battery.hours_charging_and_discharging ?? NaN))],
                        ["Degradation", String(battery.degradation ?? "–")],
                      ]}
                    />
                  </div>
                </ScrollBox>
              </Block>
              </>
            ),
          },
          {
            id: "generator",
            title: "Generator",
            body: (
              <>
              <Block title="Generator" how="The final year's generator on its 8,760 hours: running hours, energy, fuel and loading. The partial-load curve needs MicroGridsPy's MILP, the named sensitivity mgpy.milp.">
                <KV
                  rows={
                    [
                      ["Capacity", `${fmt(Number(gen.capacity_kw ?? NaN), 2)} kW`],
                      ["Running hours, final year", fmt(Number(gen.running_hours_final_year ?? NaN))],
                      ...((recost ? [["Life in the re-cost", `${fmt(Number(lives.genset_years ?? NaN), 1)} years at its running hours`]] : []) as KvRow[]),
                      ["Energy, final year", `${fmt(Number(gen.energy_kwh_final_year ?? NaN))} kWh`],
                      ["Diesel, final year", `${fmt(Number(gen.fuel_l_final_year ?? NaN))} l`],
                      ["Loading when running", pct(gen.loading_share)],
                      ["Efficiency", pct(gen.efficiency)],
                      [
                        "Partial-load efficiency",
                        partial.status === "computed"
                          ? `${fmt(Number(partial.hours_part_load ?? NaN))} hours at part load, ${pct(partial.mean_part_load_share)} of the ${fmt(Number(partial.unit_kw ?? NaN), 1)} kW unit on average`
                          : `not computed: ${String(partial.reason ?? "")}`,
                      ],
                    ] as KvRow[]
                  }
                />
              </Block>
              </>
            ),
          },
          {
            id: "final",
            title: "The final year",
            body: (
              <>
              <Block title="The final year on 8,760 hours" how="The expansion's sizes fixed and the final year dispatched hour by hour, unserved energy free to exceed the cap so the check says by how much.">
                {/* the final year's list ends its part in its own box */}
                <ScrollBox label="The final year on 8,760 hours">
                  <div className="kvbox">
                    <KV
                      rows={Object.entries(fy).map(([k, v]) => [human(k), typeof v === "number" ? fmt(v, Math.abs(v) < 1 ? 4 : 1) : String(v)] as KvRow)}
                    />
                  </div>
                </ScrollBox>
              </Block>
              </>
            ),
          },
          {
            id: "given",
            title: "What it was given",
            body: (
              <>
              <Block title="What MicroGridsPy was given" how="The inputs MicroGridsPy was given, its own tables and how the solve ended, as it reports them. They run long, so they scroll in this box.">
                <ScrollBox label="What MicroGridsPy was given">
                  <More title="What MicroGridsPy was given" count={`${Object.keys(inputs).length + Object.keys(prices).length} inputs`}>
                    <KV
                      rows={[
                        ...Object.entries(inputs)
                          .filter(([k]) => k !== "prices" && k !== "days")
                          .map(([k, v]) => [human(k), typeof v === "number" ? fmt(v, 3) : String(v)] as KvRow),
                        ...Object.entries(prices).map(([k, v]) => [human(k), typeof v === "number" ? fmt(v, 4) : String(v)] as KvRow),
                      ]}
                    />
                  </More>
                  {Object.entries(tables).map(([name, rows]) => (
                    <More key={name} title={`MicroGridsPy's table: ${name}`} count={`${rows.length} rows`}>
                      <Table rows={rows} />
                    </More>
                  ))}
                  <More title="The solve" count={String(solve.termination ?? "")}>
                    <KV rows={Object.entries(solve).map(([k, v]) => [human(k), typeof v === "object" ? JSON.stringify(v) : String(v)] as KvRow)} />
                  </More>
                  {notes.length > 0 && (
                    <Block title="Notes">
                      <ul className="note" style={{ margin: 0, paddingLeft: 18 }}>
                        {notes.map((n) => (
                          <li key={n}>{n}</li>
                        ))}
                      </ul>
                    </Block>
                  )}
                  {/* the step's output in full, last in this part, never after it */}
                  <AllOutputs title="MicroGridsPy's output in full" output="block6_mgpy" data={b} />
                </ScrollBox>
              </Block>
              </>
            ),
          },
  ];
  return { b, differ: within === false, story, parts: list };
}

export function MgpyPage({ study, setMap, part }: PageProps & { part?: string }) {
  const b = study.blocks.block6_mgpy as Rec | undefined;
  const layers = useMemo(() => [...siteLayer(study.site?.geometry ?? null)], [study.site]);
  usePageMap(setMap, layers, "MicroGridsPy sizes the supply at the power house; the sizes are on the right.", null);
  const head = (
    <PageHead page="mgpy" n={7} title="Supply, MicroGridsPy" question="What does MicroGridsPy size, year by year, at the tariff the verdict reports?" />
  );
  // where MicroGridsPy's sizing of the verdict's point is (the preview-first design)
  const sz = useSizing(study);
  // its parts, built before any early return, as every hook is
  const m = useMgpyParts(study);
  const tabs = (
    <>
      <SizingChip s={sz} />
    </>
  );
  if (!b) {
    return (
      <>
        {head}
        {tabs}
        <BlockWait study={study} block="block6_mgpy" what="MicroGridsPy" />
        <p className="note">
          MicroGridsPy runs once the affordability loop has its verdict, on its own worker, and takes a minute or two. The preview LP's results
          are on the other tab meanwhile.
        </p>
      </>
    );
  }
  if (str(b, "status") !== "computed") {
    return (
      <>
        {head}
        {tabs}
        <Callout>
          MicroGridsPy did not size a system: {str(b, "status")}. {str(b, "message") ?? ""}
        </Callout>
        <AllOutputs title="MicroGridsPy's output in full" output="block6_mgpy" data={b} />
      </>
    );
  }
  if (!m) return null;
  return (
    <>
      {head}
      {tabs}
      {m.differ && (
        <Callout>
          <b>MicroGridsPy and the preview LP differ beyond a threshold.</b> Both are shown below; MicroGridsPy's sizes are the ones costed and
          reported.
        </Callout>
      )}
      {m.story}
      <Parts label="Parts of the detailed sizing" initial={part} parts={m.parts} />
    </>
  );
}
