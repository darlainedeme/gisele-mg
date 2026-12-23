// Page 7, Supply (walkthrough s7, UX v2): what generates the power, how big, and at
// what cost?

import { useEffect, useMemo, useState } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import { BarChart, LineChart } from "../charts/kit";
import { EngineTag, fmt, fmtCount } from "../components/Num";
import { AllOutputs, Block, Callout, InFull, More, PageHead, Parts, Tile } from "../components/ui";
import { tabState, useMgpyParts, type MgpyPart } from "./Mgpy";
import { siteLayer, type FlyTo } from "../map/MapView";
import type { PageProps } from "../App";
import { BlockWait, at, num, powerHouse, str, val, type Rec } from "./common";
import { OI, hex } from "./legends";
import { Legend, SITE_POINTS, kindPoints, usePageMap, type RGBA } from "./maps";
import { PowerCheckNotice, VerdictSizing, pageEngine, useSizing } from "./sizing";
import { SolarRange } from "./solarRange";
import { ServiceContinuity } from "./serviceContinuity";
import { EcookingDraw } from "./ecookingDraw";
import { WHOLE_UNITS_KEY, BiomassSizing, biomassOf } from "./biomassSizing";
import { FuelCaseNote } from "./residueSeason";
import { EVERY_COUNT_KEY, WindSizing, swappedWindOf, windOf } from "./windSizing";
import { HydroSizing, hydroOf, withOwnHydro } from "./hydroSizing";
import { EveryoneNotice } from "./everyoneConnects";
import { schemeBounds, schemeDrawing, schemeLayers, schemeLegend } from "./schemeDrawing";
import { sourceCell, sourceColumns, weekSources } from "./otherSources";
import { GensetUnits, gensetUnitsOf } from "./gensetUnits";
import { CriticalLoadsCaveat, hasCriticalLoadsNote } from "./criticalCaveat";
import { SupplyServes } from "./supplyServes";
import { SupplyCritical } from "./supplyCritical";
import { WeekChart, weekByClass } from "./supplyWeek";
import { agreeing, shownStep, sizingKind } from "../supplySelected";
import { SupplyPrices, sizedAtWhy } from "./supplyTariff";
import { GrantPlant, sizingWords } from "./grantPlant";
import { SupplySizes, sizesAnswer, sizesAnswerWhy } from "./supplySizes";
import { sizesYear } from "./sizesYear";
import { pageTariff } from "../drawnAt";
import { useWorkingNotes } from "../workingNotes";
import { elapsed } from "../sizing";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// the first week's 168 hours, as the chart's hover and its CSV name them
const WEEK_HOURS = Array.from({ length: 168 }, (_, i) => `day ${Math.floor(i / 24) + 1}, ${String(i % 24).padStart(2, "0")}:00`);

/** The sizing note's load: the meters', block 3's safety margin on them when block 6 served one,
 * and the network's losses. The margin is named only with its Study options switch on: off, the
 * default, its line reads 0 and the note leaves it out. */
export function loadNote(b: Rec | undefined): string {
  const lost = num(b, "network_losses", "annual_kwh");
  const meters = fmt(num(b, "energy_kwh", "load_at_meters") ?? 0);
  const margin = num(b, "energy_kwh", "safety_margin");
  const served = margin !== null && margin > 0;
  if (lost !== null) {
    const m = served ? `, the demand step's safety margin on it, ${fmt(margin)} kWh,` : "";
    return ` · the load is the meters' ${meters} kWh${m} plus the network's losses, ${fmt(lost)} kWh a year (${val(b, "network_losses", "annual_kwh")?.note ?? "the network design"})`;
  }
  return served ? ` · the load is the meters' ${meters} kWh plus the demand step's safety margin on it, ${fmt(margin)} kWh a year` : "";
}

/** The power floor beside the sizes: the design year's floor with its parts (the hourly peak, block
 * 3's coincidence factor and the households it is read at) and the firm power that carries it, the
 * battery inverter and the generator. With its Study options switch off the floor is not imposed
 * and the line says whether the sizing meets it. On MicroGridsPy's sizing, its check against the
 * floor: checked, not sized on. */
export function floorNote(b: Rec | undefined): string {
  const pf = at(b, "power_floor") as Rec | undefined;
  const floor = num(pf, "floor_kw");
  if (pf && floor !== null) {
    const c = num(pf, "coincidence_factor");
    const hh = num(pf, "households");
    const firm = fmt(num(pf, "firm_kw") ?? NaN, 1);
    const short = num(pf, "shortfall_kw") ?? 0;
    // the biomass gensets' conditional credit, apart from the firm power: a D case, not firm; runs
    // without biomass carry none
    const cond = num(pf, "conditional_credit_kw");
    // the seasonal residue limit's gasifier counts for none of it: its record carries why; without
    // cohorts the line is 10.7's
    const gensets = (at(b, "biomass", "gensets") as Rec[] | undefined) ?? [];
    const seasonal = gensets.some((g) => typeof g?.firm_credit_note === "string");
    const credit =
      cond !== null
        ? ` with the biomass gensets' conditional credit, ${fmt(cond, 1)} kW (a D conditional-availability case, not firm power` +
          (seasonal
            ? "; the gasifier on the seasonal residue limit counts for none of it, since its cohorts leave days with no usable residue)"
            : ")")
        : "";
    const at_hh = hh !== null ? ` at ${fmtCount(hh)} households` : "";
    // the coincidence uplift, its own switch, off by default; a run stored before the switch
    // applied block 3's factor
    const b3 = num(pf, "block3_coincidence_factor");
    // the night hours the floor is taken over: those with no PV all year
    const night = at(pf, "night_hours", "value");
    const parts =
      typeof night === "string"
        ? `the design year's night-time peak of what the supply serves, over ${night}, the hours with no PV ` +
          `all year (the day's peak is ${fmt(num(pf, "hourly_peak_kw") ?? NaN, 1)} kW)` +
          (at(pf, "coincidence_uplift", "value") === false
            ? `; the coincidence uplift is off in Study options, and the demand step's factor${at_hh} would be ` +
              `${b3 === null ? "–" : b3.toFixed(2)} (a placeholder table)`
            : `, the households' part lifted by the demand step's coincidence factor, ${c === null ? "–" : c.toFixed(2)}${at_hh} (a placeholder table)`)
        : at(pf, "coincidence_uplift", "value") === false
        ? `the design year's hourly peak of what the supply serves, ${fmt(num(pf, "hourly_peak_kw") ?? NaN, 1)} kW ` +
          `(the coincidence uplift is off in Study options; the demand step's factor${at_hh} would be ` +
          `${b3 === null ? "–" : b3.toFixed(2)}, a placeholder table)`
        : `the design year's hourly peak, ${fmt(num(pf, "hourly_peak_kw") ?? NaN, 1)} kW, with the households' part ` +
          `lifted by the demand step's coincidence factor, ${c === null ? "–" : c.toFixed(2)}${at_hh} (a placeholder table)`;
    if (at(pf, "imposed", "value") === true) {
      const sets = at(pf, "binds", "value") === true;
      return (
        `Power floor ${fmt(floor, 1)} kW: ${parts}. The battery inverter and the generator, ${firm} kW, carry it${credit}` +
        (sets ? "; the least-cost sizing without it would carry less." : ", as the least-cost sizing does without it.")
      );
    }
    return (
      `Power floor ${fmt(floor, 1)} kW, not imposed (off in Study options): ${parts}. The battery inverter and the ` +
      `generator carry ${firm} kW${credit}` +
      (short > 0 ? `, ${fmt(short, 1)} kW short of it.` : ", which meets it.")
    );
  }
  const ck = at(b, "power_floor_check") as Rec | undefined;
  const status = ck ? str(ck, "status") : null;
  if (ck && (status === "pass" || status === "fail")) {
    const steps = (at(ck, "steps") ?? []) as Rec[];
    const top = Math.max(...steps.map((x) => Number(x.floor_kw ?? 0)), 0);
    return status === "pass"
      ? `MicroGridsPy's battery inverter and generator meet the quick sizing's power floor, up to ${fmt(top, 1)} kW, at every expansion step: checked, not sized on.`
      : `MicroGridsPy's battery inverter and generator fall ${fmt(num(ck, "shortfall_kw") ?? NaN, 1)} kW short of the quick sizing's power floor at expansion step ${String(at(ck, "worst_step") ?? "–")}: checked, not sized on.`;
  }
  return "";
}

export function SupplyPage({ study, setMap, tab, bundle, go }: PageProps) {
  // the engines' names and their comparisons are method, shown with working notes on ("The
  // engine names appear only in How this is calculated"); a reader sees one set of figures
  const working = useWorkingNotes();
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  // this run's full sizing, else this run's preview on the meters alone, else whichever is still on
  // screen from the run before
  const full = study.blocks.block6 as Rec | undefined;
  const preview = study.blocks.block6_preview as Rec | undefined;
  const fullNow = full !== undefined && study.blockRun.block6 === study.runId;
  const previewNow = preview !== undefined && study.blockRun.block6_preview === study.runId;
  const b = !fullNow && previewNow ? preview : (full ?? preview);
  const isPreview = b !== undefined && b === preview;
  const L = study.layers;
  // the power house where the run put it: the pick's, or block 5's for a run saved before it
  const { points: phPoints, rank: pickedRank } = powerHouse(study);
  // E8: the hydro scheme the panel details, drawn: its intake, conveyance, penstock,
  // powerhouse, tie line and access road, every line straight
  // the hydro record as block 6 wrote it: MicroGridsPy's re-cost, swapped in once it lands,
  // carries it only when the run holds a scheme
  const { swapped, lensView, lens } = study;
  const own = useMemo(() => (swapped ? lensView(lens).unswapped.block6 : undefined), [swapped, lensView, lens]);
  const hb = useMemo(() => withOwnHydro(b, own), [b, own]);
  const drawing = useMemo(() => schemeDrawing(hb, study.blocks.block5), [hb, study.blocks.block5]);
  const layers = useMemo(
    () => [
      ...siteLayer(study.site?.geometry ?? null),
      // the plot finder's candidate plots, the chosen one filled, as Site and resource draws them,
      // so a reader sees where the plant stands and the plots it was chosen from; the PV array's
      // own layout takes over once PV siting is on
      ...(L["block5/plots"]
        ? [
            new GeoJsonLayer({
              id: "plots",
              data: L["block5/plots"],
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) =>
                (Number((f.properties as Rec).rank) === pickedRank ? [...OI.green, 140] : [...OI.green, 45]) as RGBA,
              updateTriggers: { getFillColor: pickedRank },
              getLineColor: [...OI.green, 240] as RGBA,
              getLineWidth: 2,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...schemeLayers(drawing),
      ...kindPoints("power-house", L[phPoints] ?? L["block5/points"], SITE_POINTS),
    ],
    [study.site, L, phPoints, pickedRank, drawing],
  );
  const legend = useMemo(
    () => (
      <Legend
        title="Supply"
        items={[
          ...(L["block5/plots"]
            ? ([
                ["the chosen plot", hex(OI.green)],
                ["other candidate plots", "rgba(0,158,115,0.3)"],
              ] as [string, string][])
            : []),
          ["the power house", hex(OI.ink), "dot"],
          ["the load centre", hex(OI.sky), "dot"],
          ...schemeLegend(drawing),
        ]}
      />
    ),
    [drawing, L],
  );
  // "Show the scheme on the map" fits the map to the drawing, which can lie kilometres off the site
  const [fly, setFly] = useState<FlyTo | null>(null);
  const showScheme = useMemo(() => {
    const bb = schemeBounds(drawing);
    return bb
      ? () => {
          setFly({ lon: (bb[0] + bb[2]) / 2, lat: (bb[1] + bb[3]) / 2, zoom: 12, bounds: bb, key: `scheme:${Date.now()}` });
          // on a phone the map sits above the panel: bring it into view
          document.querySelector(".maplibregl-map")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      : undefined;
  }, [drawing]);
  usePageMap(setMap, layers, "The power house on the plot the site and resource step chose, among its candidate plots; the sizes are on the right.", legend, { flyTo: fly });
  // MicroGridsPy, block 6's reported engine, when it lands after the loop
  const mg = study.blocks.block6_mgpy as Rec | undefined;
  // where MicroGridsPy's sizing of the verdict's point is, and its figures; nothing on a run saved
  // before it
  const sz = useSizing(study);
  // MicroGridsPy's results, each part on the Supply sub-page it belongs to: MicroGridsPy is not a
  // page
  const mp = useMgpyParts(study);
  const mstate = tabState(study, sz, mg !== undefined);
  // the detailed sizing's expansion steps, Phase 1 and expansion's content
  const stepsPart = mp?.parts.find((p) => p.id === "steps");
  const head = (
    <>
      <PageHead page="supply" n={7} title="Supply" question="What generates the power, how big, and at what cost?" />
    </>
  );
  if (!b) {
    return (
      <>
        {head}
      <AssetAgeingLine block={b} />
        <BlockWait study={study} block="block6" what="Supply" />
      </>
    );
  }
  if (str(b, "status") !== "computed") {
    return (
      <>
        {head}
      <AssetAgeingLine block={b} />
        <Callout>
          No system was sized: {str(b, "status")}. {str(b, "message") ?? ""}
        </Callout>
        <AllOutputs
          title={isPreview ? "The preview's output in full" : "The full sizing's output in full"}
          output={isPreview ? "block6_preview" : "block6"}
          data={b}
        />
      </>
    );
  }
  const mix = (at(b, "monthly_mix_kwh") ?? {}) as Record<string, number[]>;
  const week = (at(b, "first_week") ?? {}) as Record<string, number[]>;
  const npc = (at(b, "npc") ?? {}) as Record<string, unknown>;
  const sens = (at(b, "sensitivities") ?? []) as Rec[];
  const frontier = (at(b, "frontier") ?? []) as Rec[];
  // The wind and the biomass the rows hold, columns only on a run that sizes them
  const { wind: sensWind, biomass: sensBio } = sourceColumns(sens);
  const { wind: frontWind, biomass: frontBio } = sourceColumns(frontier);
  const notes = (at(b, "notes") ?? []) as string[];
  // the critical-loads caveat is the site's, whatever engine sized it: block 6 writes it on its
  // own output and the quick sizing's, and MicroGridsPy's sizing, once swapped in, carries none,
  // so this run's own block 6 outputs are read too (E8's `own`, block 6's output before the swap)
  const caveatNotes = [b, previewNow ? preview : undefined, fullNow ? own : undefined].flatMap((x) => (at(x, "notes") ?? []) as unknown[]);
  const lost = num(b, "network_losses", "annual_kwh");
  const pair = !isPreview && !study.swapped && preview !== undefined && str(preview, "status") === "computed";
  // every figure here comes from one sizing, tagged with its engine: block 6's at the offer (the
  // preview), or once MicroGridsPy is done its sizing of the verdict's point, which the study swaps
  // in whole the server's selection of these figures, where it names the sizing shown: its engine,
  // whether a final sizing is still to come, and the week by customer class
  const sel = agreeing(study.supplySelected, shownStep(study.swapped, isPreview));
  const eng = sel
    ? sel.supply.engine === "detailed"
      ? "MicroGridsPy"
      : "preview"
    : study.swapped && !isPreview
      ? "MicroGridsPy"
      : pageEngine(sz);
  const tile = (v: ReturnType<typeof val>) => ({ v, engine: working ? eng : null });
  // the every-count check that runs after the pages, only this run's: a check left on
  // screen from the run before speaks of that run's machines
  const windCheck = study.blockRun.block6_wind_check === study.runId ? study.blocks.block6_wind_check : undefined;
  const biomassCheck = study.blockRun.block6_biomass_check === study.runId ? study.blocks.block6_biomass_check : undefined;
  // an option switched on for the next run, held for the top bar's one run
  const holdAssumption = (id: string, label: string, key: string) =>
    study.stage({
      id,
      label,
      page: "supply",
      keys: [key],
      apply: (p) => ({ assumptions: { ...((p.assumptions ?? {}) as Record<string, unknown>), [key]: true } }),
    });
  // wind, water and biomass, each sized beside the PV, and the generator's units with electric
  // cooking's draw: a part of Sizes each, so every part keeps one screen (split any sub-page
  // too long)
  const sourceParts = [
    windOf(b) || swappedWindOf(b)
      ? {
          id: "own-wind",
          title: "Wind",
          body: (
            <WindSizing
              b={b}
              check={windCheck}
              onEveryCount={study.site ? () => holdAssumption("supply.wind_every_count", "Wind: every turbine count checked", EVERY_COUNT_KEY) : undefined}
            />
          ),
        }
      : null,
    hydroOf(hb) ? { id: "own-water", title: "Water", body: <HydroSizing b={hb} drawing={drawing} onShowDrawing={showScheme} /> } : null,
    biomassOf(b)
      ? {
          id: "own-biomass",
          title: "Biomass",
          body: (
            <BiomassSizing
              b={b}
              check={biomassCheck}
              onWholeUnits={study.site ? () => holdAssumption("supply.biomass_whole_units", "Biomass: whole gasifier units", WHOLE_UNITS_KEY) : undefined}
            />
          ),
        }
      : null,
    gensetUnitsOf(b) || at(b, "ecooking_draw")
      ? {
          id: "own-units",
          title: "Generator units and cooking",
          body: (
            <>
              <GensetUnits b={b} />
              <EcookingDraw b={b} />
            </>
          ),
        }
      : null,
  ].filter((x): x is { id: string; title: string; body: JSX.Element } => x !== null);
  // whether the figures are preliminary: the first estimate, or the full sizing while the final
  // one waits or runs; and the tariff they are drawn at, named as the top bar names it
  const running = mstate === "waiting" || mstate === "running";
  // what the figures are, in plain words: the server's word where it serves one, else the
  // study's own (a first estimate until the full sizing is in and the final one has finished)
  const kind = sizingKind(sel) ?? (!isPreview && !running ? "steps" : "first");
  const drawn = pageTariff(study, "supply");
  const drawnTariff = drawn && drawn.kind !== "several" ? { words: drawn.words, usd: drawn.tariff } : null;
  const ownBody = (
    <>
      {/* Sizes, one view: two charts, how the system grows and what it is sized to serve, then the
         sources considered; the method is for working notes below */}
      {on("sizes") && (
        <SupplySizes
          study={study}
          b={b}
          hb={hb}
          // one plain sentence first: what sizes the system, at which tariff, for which year; which
          // sizing on its hover
          answer={sizesAnswer(b, drawnTariff, kind, sizesYear(study, b))}
          answerWhy={[sizedAtWhy(study), sizesAnswerWhy(kind)].filter(Boolean).join(" ")}
          kind={kind}
          above={
            <>
              {/* MicroGridsPy's plant short of the power floor, first */}
              <PowerCheckNotice s={sz} />
              {/* The system sized for the whole community while "Everyone connects" is on */}
              <EveryoneNotice r={study.blocks.block3?.bundles[bundle]} />
              {/* the offer, the sizing's tariff and the generation cost in one plain line */}
              <SupplyPrices study={study} b={b} />
              {/* which plant the grant is costed on, beside the sizes shown */}
              <GrantPlant
                aff={study.lensView(study.lens).unswapped.affordability}
                shown={b}
                words={{ sizing: sizingWords(kind), tariff: drawnTariff?.words ?? "the business model's tariff" }}
              />
            </>
          }
          /* what the system is sized to serve, productive use its own colour */
          serves={<SupplyServes study={study} b={b} bundle={bundle} notes={working} compact />}
          /* block 6's caveat on a site with a health facility, which a reader saw only on In full */
          below={hasCriticalLoadsNote(caveatNotes) ? <CriticalLoadsCaveat notes={caveatNotes} /> : undefined}
        />
      )}
      {on("sizes") && working && <VerdictSizing study={study} s={sz} page="supply" figures={false} />}
      {on("sizes") && working && sz.state === "absent" && mg && str(mg, "status") === "computed" && (
        <Callout kind="info">
          <b>MicroGridsPy, the reported engine,</b> sizes {fmt(num(mg, "sizes", "pv_kwp") ?? NaN, 1)} kWp of PV,{" "}
          {fmt(num(mg, "sizes", "battery_kwh_usable") ?? NaN, 1)} kWh of battery and a {fmt(num(mg, "sizes", "genset_kw") ?? NaN, 1)} kW
          generator at the verdict's tariff, year by year;{" "}
          {at(mg, "agreement", "within") === false
            ? "it differs from this preview beyond a threshold, and its sizes are the ones costed and reported"
            : "it agrees with this preview within the thresholds"}
          . Its results are among this sub-page's parts.
        </Callout>
      )}
      {on("sizes") && working && (
      <div className="tiles">
        <Tile label="Renewable share" {...tile(val(b, "shares", "renewable"))} />
        <Tile label="Generation cost" {...tile(val(b, "lcoe_usd_kwh"))} digits={3} />
        {/* each unserved share names its dispatch: the sizing's, where the generator runs at any
           load, and the minimum-load replay the cap is checked on */}
        <Tile label="Unserved share, the sizing's dispatch" {...tile(val(b, "shares", "unserved"))} />
        {val(b, "shares", "unserved_replay") && (
          <Tile label="Unserved share, minimum-load replay" {...tile(val(b, "shares", "unserved_replay"))} />
        )}
        <Tile label="Battery inverter" {...tile(val(b, "sizes", "battery_inverter_kw"))} digits={1} />
        {val(b, "power_floor", "floor_kw") && <Tile label="Power floor" {...tile(val(b, "power_floor", "floor_kw"))} digits={1} />}
      </div>
      )}
      {on("month-by-month") && (
        <div className="tiles">
          <Tile label="Diesel a year" {...tile(val(b, "fuel", "litres_per_year"))} digits={0} />
          {lost !== null && <Tile label="Network losses" {...tile(val(b, "shares", "network_losses"))} />}
        </div>
      )}
      {/* the sizing's basis, method: with working notes on; the load's parts are the chart above */}
      {on("sizes") && working && (
      <div className="note">
        Sized for year {String(at(b, "design_year") ?? "–")}, the year of largest demand · {str(b, "resolution")} · discount rate{" "}
        {fmt((num(b, "discount_rate") ?? 0) * 100, 1)}% ({val(b, "discount_rate")?.note ?? ""})
        {loadNote(b)}
      </div>
      )}
      {on("sizes") && working && floorNote(b) && <div className="note">{floorNote(b)}</div>}
      {on("month-by-month") && mix.load && (
        <Block
          title="Month by month"
          how="The design year's energy by month: the load (the meters' and the network's losses), and what serves it (PV used, the battery's discharge, the generator); what nothing serves is unserved."
        >
          <LineChart
            title="The load and what serves it, month by month"
            x={MONTHS}
            unit="kWh"
            series={[
              { label: "load", values: mix.load, color: "--ink-2", dashed: true },
              ...(mix.network_losses && lost !== null ? [{ label: "of which network losses", values: mix.network_losses, color: "--oi-purple", dashed: true }] : []),
              { label: "PV used", values: mix.pv_used ?? [], color: "--oi-orange" },
              { label: "battery", values: mix.battery_discharge ?? [], color: "--oi-blue" },
              { label: "generator", values: mix.genset ?? [], color: "--oi-vermillion" },
              ...(mix.wind_used ? [{ label: "wind used", values: mix.wind_used, color: "--oi-sky" }] : []),
              ...(mix.biomass ? [{ label: "biomass", values: mix.biomass, color: "--oi-green" }] : []),
              ...(mix.hydro_used ? [{ label: "hydro used", values: mix.hydro_used, color: "--oi-grey" }] : []),
            ]}
          />
        </Block>
      )}
      {/* the typical year the PV is sized on beside the one-year P50 to P99 of PVGIS's years, block
         5's report; none for a run saved before it */}
      {on("month-by-month") && <SolarRange b5={study.blocks.block5} />}
      {on("one-week-hour-by-hour") && week.load && (
        <Block title="The first week, hour by hour" how="The least-cost dispatch of the design year's first 168 hours: the battery charges on the midday sun and carries the evening peak.">
          {/* what supplies each hour, and where the sizing carries the split, who uses it:
             productive use its own colour beside the dispatch */}
          <WeekChart
            x={WEEK_HOURS.slice(0, week.load.length)}
            classes={weekByClass(sel ?? b, week.load.length)}
            dispatch={[
              { label: "load", values: week.load, color: "--ink-2", dashed: true },
              { label: "PV used", values: week.pv_used ?? [], color: "--oi-orange" },
              { label: "battery (net)", values: week.battery_net ?? [], color: "--oi-blue" },
              { label: "generator", values: week.genset ?? [], color: "--oi-vermillion" },
              // The other sources the run sizes, as Month by month shows them
              ...weekSources(week),
            ]}
          />
        </Block>
      )}
      {on("service-continuity") && <ServiceContinuity b={b} engine={eng} />}
      {on("month-by-month") && (
      <Block title="Net present cost" how="Every cost over the project, discounted at the run's lens rate: capital, replacements, operation and fuel, less salvage.">
        <BarChart
          title="Net present cost by item"
          categories={Object.keys(npc).filter((k) => k !== "total").map((k) => k.replace(/_/g, " "))}
          series={[
            {
              label: "net present cost",
              values: Object.entries(npc)
                .filter(([k]) => k !== "total")
                .map(([, v]) => Math.max(0, Number(val(v)?.value ?? 0))),
              color: "--oi-blue",
            },
          ]}
          unit="USD"
          digits={0}
        />
        <div className="note">
          Total {fmt(Number(val(npc.total)?.value ?? 0))} USD <EngineTag engine={working ? eng : null} />
        </div>
      </Block>
      )}
      {on("month-by-month") && sens.length > 0 && (
        <Block title="What moves the sizes" how="One at a time on the representative days: the diesel price and the PV and battery costs at their low and high cases.">
          <div className="tw">
            <table className="t">
              <thead>
                <tr>
                  <th>Input</th>
                  <th>Case</th>
                  <th className="n">PV kWp</th>
                  <th className="n">Battery kWh</th>
                  <th className="n">Generator kW</th>
                  {sensWind && <th className="n">Wind kW</th>}
                  {sensBio && <th className="n">Biomass kW</th>}
                  <th className="n">USD/kWh</th>
                </tr>
              </thead>
              <tbody>
                {sens.map((s, i) => (
                  <tr key={i}>
                    <td>{String(s.parameter)}</td>
                    <td>{String(s.case)}</td>
                    <td className="n">{fmt(Number(s.pv_kwp), 1)}</td>
                    <td className="n">{fmt(Number(s.battery_kwh), 1)}</td>
                    <td className="n">{fmt(Number(s.genset_kw), 1)}</td>
                    {sensWind && <td className="n">{sourceCell(s, "wind_kw")}</td>}
                    {sensBio && <td className="n">{sourceCell(s, "biomass_kw")}</td>}
                    <td className="n">{fmt(Number(s.lcoe_usd_kwh), 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <FuelCaseNote rows={sens} what="These sensitivities" />
        </Block>
      )}
      {on("month-by-month") && frontier.length > 0 && (
        <More title="Renewable share frontier" count={`${frontier.length} points`}>
          <div className="tw">
            <table className="t">
              <thead>
                <tr>
                  <th className="n">Minimum renewable share</th>
                  <th className="n">USD/kWh</th>
                  <th className="n">PV kWp</th>
                  <th className="n">Battery kWh</th>
                  {frontWind && <th className="n">Wind kW</th>}
                  {frontBio && <th className="n">Biomass kW</th>}
                </tr>
              </thead>
              <tbody>
                {frontier.map((f, i) => (
                  <tr key={i}>
                    <td className="n">{fmt(Number(f.renewable_share_min) * 100)}%</td>
                    <td className="n">{f.feasible ? fmt(Number(f.lcoe_usd_kwh), 3) : "infeasible"}</td>
                    <td className="n">{f.feasible ? fmt(Number(f.pv_kwp), 1) : "–"}</td>
                    <td className="n">{f.feasible ? fmt(Number(f.battery_kwh), 1) : "–"}</td>
                    {frontWind && <td className="n">{sourceCell(f, "wind_kw", Boolean(f.feasible))}</td>}
                    {frontBio && <td className="n">{sourceCell(f, "biomass_kw", Boolean(f.feasible))}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <FuelCaseNote rows={frontier} what="These frontier points" />
        </More>
      )}
      {on("sizes") && pair && working && (
        <Block
          title="Before and after the network's losses"
          how="The preview sized the meters' load on representative days; the full sizing serves the meters and the network design's losses over the whole year."
        >
          <div className="tw">
            <table className="t">
              <thead>
                <tr>
                  <th></th>
                  <th className="n">Preview</th>
                  <th className="n">Full</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["PV kWp", ["sizes", "pv_kwp"], 1],
                    ["Battery kWh", ["sizes", "battery_kwh_usable"], 1],
                    ["Generator kW", ["sizes", "genset_kw"], 1],
                    ["Diesel share", ["shares", "diesel"], 3],
                    ["USD/kWh generated", ["lcoe_usd_kwh"], 3],
                  ] as [string, string[], number][]
                ).map(([label, path, digits]) => (
                  <tr key={label}>
                    <td>{label}</td>
                    <td className="n">{fmt(num(preview, ...path) ?? NaN, digits)}</td>
                    <td className="n">{fmt(num(b, ...path) ?? NaN, digits)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Block>
      )}
      {/* Phase 1 and expansion: the detailed sizing's steps, the system sized for the
          years each covers and only ever growing; the staged build at P25 is still to come */}
      {on("phase-1-and-expansion") && <PowerCheckNotice s={sz} />}
      {on("phase-1-and-expansion") &&
        (stepsPart ? (
          stepsPart.body
        ) : (
          <p className="note" data-testid="supply-one-stage">
            {mstate === "waiting" || mstate === "running"
              ? "The detailed sizing sizes the system in steps as demand grows: its steps show here when it finishes."
              : "This run's sizing builds the design year's system at once, in one stage."}
          </p>
        ))}
      {on("critical-loads") && <SupplyCritical b={b} own={own} onDemand={go ? () => go("demand", "public-and-critical-loads") : undefined} />}
      {on("in-full") && (
        <InFull>
          {notes.length > 0 && (
        <Block title="Notes">
          <ul className="note" style={{ margin: 0, paddingLeft: 18 }}>
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </Block>
          )}
          {pair && <AllOutputs title="The preview's output in full" output="block6_preview" data={preview} />}
          <AllOutputs
            title={isPreview ? "The preview's output in full" : eng === "MicroGridsPy" ? "The final sizing's output in full" : "The full sizing's output in full"}
            output={isPreview ? "block6_preview" : "block6"}
            data={b}
          />
        </InFull>
      )}
    </>
  );
  // one small notice on every sub-page while the figures are preliminary: the quick
  // sizing's until the full sizing lands, then until the detailed sizing finishes, with how long
  // it has run; it goes when the detailed sizing's figures are in

  const notice = isPreview ? (
    <p className="note" data-testid="supply-preliminary">
      <b>Preliminary.</b> These are a first estimate&apos;s figures, on representative days before the network&apos;s losses. The final
      figures replace them on every Supply sub-page on their own when they land; only they are costed and priced.
    </p>
  ) : running ? (
    <RunningNotice waiting={mstate === "waiting"} startedAt={sz.startedAt} expectedMs={sz.expectedMs} />
  ) : null;
  // Sizes is one view for a reader: each source's method and the detailed sizing's own parts are
  // for working notes; the other sub-pages keep their parts
  const extra = on("sizes") && !working ? [] : [...(on("sizes") ? sourceParts : []), ...(mp ? mgpyPartsOn(tab, mp.parts, working) : [])];
  return (
    <>
      {head}
      <AssetAgeingLine block={b} />
      {notice}
      {extra.length > 0 && mp?.differ && on("sizes") && working && (
        <Callout>
          <b>The detailed sizing and the quick sizing differ beyond a threshold.</b> Both are among the parts below; the detailed
          sizing&apos;s sizes are the ones costed and reported.
        </Callout>
      )}
      {extra.length > 0 ? (
        <Parts key={tab} label={`Parts of ${OWN_PART[tab] ?? "this sub-page"}`} parts={[{ id: "own", title: OWN_PART[tab] ?? "This sub-page", body: ownBody }, ...extra]} />
      ) : (
        ownBody
      )}
    </>
  );
}

// each Supply sub-page's own part, then MicroGridsPy's parts that belong to it, retitled where its
// own title would read twice: its sizes, against the preview, its sources, the battery and
// generator, its costs and what it was given on Sizes; the typical days and the state of charge
// on One week, hour by hour; its months, years, steps and final year on Month by month
const OWN_PART: Record<string, string> = {
  sizes: "Sizes",
  "one-week-hour-by-hour": "The first week",
  "month-by-month": "Month by month",
};
const MGPY_ON: Record<string, string[]> = {
  sizes: ["sizes", "preview", "sources", "battery", "generator", "recost", "objective", "given"],
  "one-week-hour-by-hour": ["days", "charge"],
  "month-by-month": ["months", "years", "final"],
};
const MGPY_TITLE: Record<string, string> = {
  sizes: "The detailed sizing",
  months: "Months, in detail",
};
// for a reader, the parts are the system's, not the engine's: its sizes over the project
const READER_TITLE: Record<string, string> = {
  sizes: "Over the project",
  sources: "Other sources, year by year",
};
// the engines compared, the inputs and the solver's own objective: method, with working notes on
//; the figures themselves are on the sub-pages already
export const METHOD_PARTS = ["preview", "recost", "objective", "given"];

/** The MicroGridsPy parts a Supply sub-page draws after its own, in its order; for a reader
 * (working notes off), the system's parts only, under the system's names. */
export function mgpyPartsOn(tab: string, parts: MgpyPart[], notes = true): MgpyPart[] {
  const ids = (MGPY_ON[tab] ?? []).filter((id) => notes || !METHOD_PARTS.includes(id));
  return parts
    .filter((p) => ids.includes(p.id))
    .sort((a, b) => ids.indexOf(a.id) - ids.indexOf(b.id))
    .map((p) => ({ ...p, title: (notes ? undefined : READER_TITLE[p.id]) ?? MGPY_TITLE[p.id] ?? p.title }));
}

/** The time left, from the server's estimate (the median time of recent detailed sizings of this
 * site, or of sites half to twice its area) less the time the sizing has run; null with no
 * estimate. Past the estimate it says so rather than count below zero. */
export function timeLeft(expectedMs: number | null | undefined, sinceMs: number): string | null {
  if (typeof expectedMs !== "number" || !(expectedMs > 0)) return null;
  const left = expectedMs - sinceMs;
  if (left <= 0) return `taking longer than recent sizings of sites this size, about ${Math.max(1, Math.round(expectedMs / 60_000))} minutes`;
  if (left < 60_000) return "under a minute left, judging by recent sizings of sites this size";
  return `about ${Math.ceil(left / 60_000)} minutes left, judging by recent sizings of sites this size`;
}

/** The notice while the detailed sizing runs: how long it has run, ticking, and where the run
 * state carries an estimate, about how long is left. */
export function RunningNotice({ waiting, startedAt, expectedMs }: { waiting: boolean; startedAt: number | null; expectedMs?: number | null }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (waiting) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [waiting]);
  const left = startedAt !== null ? timeLeft(expectedMs, now - startedAt) : null;
  return (
    <p className="note" data-testid="supply-preliminary">
      <b>Preliminary.</b>{" "}
      {waiting
        ? "The final sizing starts once the business model has found the tariff it sizes the system at."
        : `The final sizing is still running${startedAt !== null ? `, for ${elapsed(now - startedAt)} so far` : ""}${left ? `, ${left}` : ""}.`}{" "}
      Its figures replace these on every Supply sub-page on their own when it finishes.
    </p>
  );
}


export function AssetAgeingLine({ block }: { block: unknown }) {
  if (at(block, "parameters", "ws05.asset_ageing_enabled", "value") !== true) return null;
  return <p data-testid="asset-ageing">Asset ageing (D): PV cohorts at (1 - 0.006)^age; battery SOH = 1 - 0.20 × max(age/10, EFC/4500), replaced at 0.80; binding design year 20. Catalogue battery lives override 10 years and 4,500 cycles.</p>;
}
