// Context's Growth, Night lights and People (once one sub-page, "How this place has changed",
// #/context/2): settlement growth, night lights since 1992 and buildings lit by year, and
// population with its pyramid, its projection to 2035 and the grid-arrival migration parameter. All
// three read GET /api/runs/{id}/history, computed once per polygon and kept in the site store. The
// charts are the kit's: a title that states the finding, values on hover and tap, the data as a
// CSV.

import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { LineChart, PyramidChart, type Series } from "../charts/kit";
import { TagChip, fmt, fmtGrouped } from "../components/Num";
import { AllOutputs, Block, Callout, More, Parts, Tile } from "../components/ui";
import { siteLayer } from "../map/MapView";
import { OnMap } from "../map/onMap";
import type { PageProps } from "../App";
import { CardFigures } from "./contextFigures";
import { loadHistory, NEVER_LIT, yearColor } from "../history";
import { underFifteen } from "../narrativeValues";
import type { ContextSheet, History, Tag } from "../types";
import { useWorkingNotes } from "../workingNotes";
import { Legend, usePageMap } from "./maps";

/** Context's four tabs that read the history. */
export type HistoryPart = "growth" | "night-lights" | "people" | "age-and-sex";

// the two tabs of people, which draw no buildings on the map
const peopleTab = (part: HistoryPart) => part === "people" || part === "age-and-sex";

const pct = (x: number | null | undefined, d = 0) => (x === null || x === undefined ? "n/a" : `${fmt(x * 100, d)}%`);
const num = (x: number | null | undefined, d = 0) => (x === null || x === undefined ? "n/a" : fmt(x, d));

type Pt = { year: number; value: number | null };

/** The years of several series, in order, so they share one axis. */
export function yearsOf(...lists: Pt[][]): number[] {
  return [...new Set(lists.flat().map((p) => p.year))].sort((a, b) => a - b);
}

/** A series on a shared axis: its value at each year, a gap where it has none. */
export function onYears(years: number[], pts: Pt[]): (number | null)[] {
  const at = new Map(pts.map((p) => [p.year, p.value]));
  return years.map((y) => at.get(y) ?? null);
}

function line(years: number[], label: string, pts: Pt[], color?: string, dashed?: boolean): Series {
  return { label, values: onYears(years, pts), color, dashed };
}

/** A projection case's label for the chart and the 2035 figures. */
export function shortSensitivity(label: string): string {
  const m = /([+-]?\d+(?:\.\d+)?) points? a year/.exec(label);
  if (m) return `${m[0]} after grid arrival (illustrative)`;
  return label
    .replace("national rate (UN WPP 2024)", "National population growth")
    .replace(/^the (rural|urban) rate \(World Bank WDI\)/, "$1 population growth")
    .replace(/^this site's WorldPop trend/, "Local population trend")
    .replace(/, held constant$/, "");
}

/** A share in percent, for a chart in %. */
const percent = (x: number | null) => (x === null ? null : x * 100);

/** A building-presence threshold in words: 0.5, the default, is "fairly sure"; any other value says
 * its share. */
export function sureWords(t: number): string {
  return t === 0.5 ? "fairly sure" : `at least ${fmt(t * 100, 0)}% sure`;
}

/** A light-score threshold in words: 0.5, block 1's default, is "more likely lit than not". */
export function litWords(t: number): string {
  return t === 0.5 ? "more likely lit than not" : `lit with a score of ${fmt(t * 100, 0)}% or more`;
}

/** How a population series ends, read from its own last year: still rising there, or peaking at its
 * largest year before it. */
export function trendTail(pts: Pt[]): string {
  const vals = pts.filter((p): p is { year: number; value: number } => typeof p.value === "number").sort((a, b) => a.year - b.year);
  const lastPt = vals.at(-1);
  if (!lastPt || vals.length < 2) return "";
  const top = vals.reduce((m, p) => (p.value > m.value ? p : m), vals[0]);
  if (lastPt.value >= top.value) return vals[vals.length - 2].value < lastPt.value ? `, still rising in ${lastPt.year}` : "";
  return `, peaking in ${top.year}`;
}

function useHistory(runId: string | null, ready: boolean): { h: History | null; error: string | null } {
  const [h, setH] = useState<History | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setH(null);
    setError(null);
    if (!runId || !ready) return;
    let live = true;
    loadHistory(runId)
      .then((x) => live && setH(x))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [runId, ready]);
  return { h, error };
}

export function HistoryPage({ study, setMap, part }: PageProps & { part: HistoryPart }) {
  const ready = Boolean(study.blocks.block2) && study.blockRun.block2 === study.runId;
  const { h, error } = useHistory(study.runId, ready);
  // the map follows the tab: Growth colours the buildings Open Buildings sees by a year,
  // Night lights by the first year HREA saw them lit, People shows the site alone
  const mode = part === "growth" ? "built" : "lit";
  const fp = h?.footprints ?? null;
  const fpYears = fp?.years ?? [];
  const [builtBy, setBuiltBy] = useState<number | null>(null);
  const byYear = builtBy ?? (fpYears.length ? fpYears[fpYears.length - 1] : 0);

  const lit = h?.buildings_lit;
  const yrs = lit ? lit.series.map((r) => r.year) : [];
  const first = yrs.length ? Math.min(...yrs) : 0;
  const last = yrs.length ? Math.max(...yrs) : 0;
  const points = useMemo(() => {
    if (!lit) return [];
    return lit.first_lit.id.map((id, i) => ({
      id,
      position: [lit.first_lit.lon[i], lit.first_lit.lat[i]] as [number, number],
      year: lit.first_lit.year[i],
      seen: fp?.first_seen[i] ?? null,
    }));
  }, [lit, fp]);
  const layers = useMemo(
    () => [
      ...siteLayer(study.site?.geometry ?? null),
      ...(peopleTab(part)
        ? []
        : [
            new ScatterplotLayer({
              id: "first-lit",
              data: points,
              getPosition: (d: (typeof points)[number]) => d.position,
              getFillColor: (d: (typeof points)[number]) =>
                (mode === "lit"
                  ? [...yearColor(d.year, first, last), 230]
                  : d.seen !== null && d.seen <= byYear
                    ? [...yearColor(d.seen, fpYears[0] ?? byYear, byYear), 235]
                    : [...NEVER_LIT, d.seen === null ? 70 : 25]) as [number, number, number, number],
              updateTriggers: { getFillColor: [mode, byYear] },
              getRadius: 3,
              radiusUnits: "pixels",
              radiusMinPixels: 2,
              pickable: true,
            }),
          ]),
    ],
    [points, study.site, first, last, mode, byYear, fpYears, part],
  );
  const legend = useMemo(
    () =>
      peopleTab(part) ? undefined : mode === "built" && fp ? (
        <Legend
          title={`Buildings seen from space by ${byYear}, where the map is ${sureWords(fp.threshold)} one stands`}
          items={[
            ...[fpYears[0], byYear].filter((y, i, a) => y !== undefined && a.indexOf(y) === i).map(
              (y) => [String(y), `rgb(${yearColor(y as number, fpYears[0] ?? byYear, byYear).join(",")})`, "dot"] as [string, string, "dot"],
            ),
            ["not yet built, or not seen from space", `rgb(${NEVER_LIT.join(",")})`, "dot"],
          ]}
        />
      ) : lit ? (
        <Legend
          title={`Buildings by the first year they are ${litWords(lit.threshold)}`}
          items={[
            ...[first, Math.round((first + last) / 2), last].map(
              (y) => [String(y), `rgb(${yearColor(y, first, last).join(",")})`, "dot"] as [string, string, "dot"],
            ),
            [`never lit to ${last}, or not covered`, `rgb(${NEVER_LIT.join(",")})`, "dot"],
          ]}
        />
      ) : undefined,
    [lit, first, last, mode, fp, byYear, fpYears, part],
  );
  usePageMap(setMap, layers, h || peopleTab(part) ? null : "the buildings appear once the history lands", legend, {
    tooltip: (info: PickingInfo) => {
      const o = info.object as { year?: number | null; seen?: number | null } | undefined;
      if (!o) return null;
      if (mode === "built") return o.seen ? `seen from space from ${o.seen}` : `not seen from space by ${byYear}`;
      return o.year ? `first lit ${o.year}` : `not lit by ${last}`;
    },
  });

  // Growth's year slider: the buildings seen from space by a year. It changes the map only, so it
  // sits on the map, in its key (the sentence says "the slider on the map")
  const head =
    part === "growth" && fp && fpYears.length > 0 ? (
      <OnMap title="Growth">
      <div className="row" data-testid="map-mode">
        <label>
          Buildings on the map by{" "}
          <input
            type="range"
            min={fpYears[0]}
            max={fpYears[fpYears.length - 1]}
            step={1}
            value={byYear}
            onChange={(e) => setBuiltBy(Number(e.target.value))}
            aria-label="year"
          />{" "}
          <span className="num">{byYear}</span>: {points.filter((x) => x.seen !== null && x.seen <= byYear).length} of {points.length} buildings
        </label>
      </div>
      </OnMap>
    ) : null;
  if (!study.runId || !ready) {
    return (
      <div>
        <div className="waiting">The history reads the site's buildings; it starts once they are mapped. The map stays usable.</div>
      </div>
    );
  }
  if (error) {
    return (
      <div>
        <div className="error">The history could not load: {error}</div>
      </div>
    );
  }
  if (!h) {
    return (
      <div>
        <div className="waiting">
          Reading night-time lights since 1992, homes with light by year, built-up area, buildings by year and population over this
          site. The first look at a site takes 10 to 20 s; every later run of the same site reads it from the site store.
        </div>
      </div>
    );
  }
  return <HistoryView h={h} head={head} part={part} sheet={study.blocks.block1 as ContextSheet | undefined} />;
}

/** A tab with its history loaded (pure, so tests and the report can render it). */
export function HistoryView({ h, head, part, sheet }: { h: History; head?: ReactNode; part: HistoryPart; sheet?: ContextSheet }) {
  return (
    <div>
      {head}
      {!peopleTab(part) && Object.keys(h.unavailable).length > 0 && (
        <Callout kind="info">
          Not available here: {Object.entries(h.unavailable).map(([k, v]) => `${k} (${v})`).join("; ")}.
        </Callout>
      )}
      {part === "growth" && <Growth h={h} />}
      {part === "night-lights" && <NightLights h={h} />}
      {part === "people" && <People h={h} sheet={sheet} />}
      {part === "age-and-sex" && <AgePyramid h={h} />}
      <WorkingNotes h={h} />
    </div>
  );
}

/** Settlement growth: GHSL's built-up area and Open Buildings' count, never merged. */
function Growth({ h }: { h: History }) {
  const growth = h.growth;
  const lit = h.buildings_lit;
  const ghslFirst = growth.ghsl[0];
  const ghsl2020 = growth.ghsl.find((r) => r.year === 2020);
  const ob = growth.open_buildings.filter((r) => r.buildings !== null);
  const obFirst = ob[0];
  const obLast = ob.at(-1);
  const ghslPts = growth.ghsl.map((r) => ({ year: r.year, value: r.built_ha }));
  const ghslYears = yearsOf(ghslPts);
  const obPts = growth.open_buildings.map((r) => ({ year: r.year, value: r.buildings }));
  const obYears = yearsOf(obPts);
  return (
    <Block
      title="Settlement growth"
      how={
        <>
          GHSL R2023A built-up surface (JRC, 100 m) summed over the polygon for every epoch from 1975; 2025 and 2030 are GHSL's own
          projections and are drawn dashed. Google Open Buildings 2.5D Temporal building counts per year from 2016 to 2023: the sum of its
          fractional building count read at its 4 m overview, with no confidence threshold applied (the fractional count is the
          dataset's own count estimate, every detection weighted as published). Open Buildings includes small, low-confidence structures
          that the tool's own buildings (from Overture) mostly leave out, so it counts more buildings than the tool does; the tool's count
          is shown beside it, never on the same line. Area and counts are never merged.
        </>
      }
    >
      <div className="row history-charts">
        <LineChart
          title={
            ghslFirst && ghsl2020
              ? `Built-up area from ${num(ghslFirst.built_ha, 1)} ha in ${ghslFirst.year} to ${num(ghsl2020.built_ha, 1)} ha in 2020`
              : "Built-up area over time"
          }
          x={ghslYears}
          series={[
            line(ghslYears, "Built-up area", ghslPts.filter((p) => p.year <= 2020), "--oi-blue"),
            line(ghslYears, "Built-up area, its projection", ghslPts.filter((p) => p.year >= 2020), "--oi-purple", true),
          ]}
          unit="ha"
          digits={1}
        />
        <LineChart
          title={obFirst && obLast ? `${num(obFirst.buildings)} buildings seen from space in ${obFirst.year}, ${num(obLast.buildings)} in ${obLast.year}` : "Buildings seen from space by year"}
          x={obYears}
          series={[line(obYears, "Buildings with heights and dates (Google)", obPts, "--oi-orange")]}
          digits={0}
        />
      </div>
      <div className="row">
        {/* the satellite count's last year is the chart's last point and its title, so the
            tiles give only what the chart doesn't: the tool's count and how many of its buildings
            the map sees */}
        <Tile label="Buildings the tool counts" value={lit.buildings} digits={0} unit="buildings" tag="proxy" sub="as the other pages count them; never merged with the count beside it" />
        {h.footprints && (
          <Tile
            label={`Of these, seen from space by ${h.footprints.years.at(-1) ?? ""}`}
            value={h.footprints.first_seen.filter((y) => y !== null).length}
            digits={0}
            unit={`of ${lit.buildings}`}
            tag="default"
            sub={`where the map is ${sureWords(h.footprints.threshold)} one stands; the map's year slider`}
          />
        )}
      </div>
    </Block>
  );
}

/** Night lights since 1992 beside the site's buildings lit by year, the detail in a fold. */
function NightLights({ h }: { h: History }) {
  const ntl = h.night_lights;
  const lit = h.buildings_lit;
  const p = h.parameters;
  const tagOf = (k: string): Tag => (p[k]?.tag ?? "default") as Tag;
  const yrs = lit.series.map((r) => r.year);
  const first = yrs.length ? Math.min(...yrs) : 0;
  const last = yrs.length ? Math.max(...yrs) : 0;
  const lastLit = lit.series.filter((r) => r.lit_share !== null).at(-1);
  const lastJoined = ntl.joined.filter((r) => r.lit_share !== null).at(-1);
  const li = ntl.li.map((r) => ({ year: r.year, value: r.mean_dn }));
  const bm = ntl.black_marble_as_dn.map((r) => ({ year: r.year, value: r.mean_dn }));
  const dnYears = yearsOf(li, bm);
  const joinedYears = ntl.joined.map((r) => r.year);
  const bmYears = ntl.black_marble.map((r) => r.year);
  return (
    <Block
      title="Night lights since 1992"
      how={
        <>
          Li et al.'s harmonised series (figshare v10: DMSP calibrated to 2013, VIIRS made DMSP-like from 2014, DN 0 to 63, 1 km) is the
          long series. NASA Black Marble VNP46A4 (VIIRS radiance, nW/cm²/sr, 500 m) is put on the Li scale by a quantile map: over all of
          Mozambique's 30 arc-second cells in {ntl.join_year ?? "the join year"}, Black Marble averaged onto the Li grid and Li are
          matched at the same quantile, and each Black Marble pixel takes the DN at its radiance's quantile. The joined series is Li up to{" "}
          {ntl.join_year ?? "its last year"} and converted Black Marble after it. The dashed line shows the conversion over the years both
          exist; the mean gap there is {num(ntl.overlap_mean_abs_gap_dn, 2)} DN. A cell is lit at DN {ntl.lit_dn} or more, and the first
          lit year is the first year {pct(ntl.first_lit_share)} of the polygon's cells are lit, with light the year after. Sums and means
          are weighted by the share of each cell inside the polygon. Beside it, HREA v1.1 (University of Michigan) lightscore at each of
          the tool's {num(lit.buildings)} building centroids, every year from {first} to {last}: a building is lit at a lightscore of{" "}
          {fmt(lit.threshold, 2)} or more, block 1's threshold, so this tab and Served today agree. The map colours each building by the
          first year it was lit. Of the {num(lit.buildings)} buildings, {num(lit.not_covered)} sit outside HREA's settlement mask
          (unknown, not dark). The lowest 3-year rolling mean of the share lit is{" "}
          {lit.steadiness.lowest === null
            ? "not known"
            : `${fmt(lit.steadiness.lowest * 100, 1)}%, ${lit.steadiness.steady ? "at or above" : "below"} the 90% a stable grid keeps`}
          ; HREA drifts on its own, so the largest year-to-year fall of that mean ({fmt(lit.steadiness.largest_drop * 100, 2)} points) is
          shown, not tested. Night lights see a small mini-grid late, and read a recent first-lit year as "by then at the latest": at
          Mawayela, whose 200 kW PV mini-grid has run since June 2023 (Come Zebra et al. 2026, Sustainability 18(12) 5841), Black Marble
          first shows light in 2023 at 0.14 nW/cm²/sr, the Li series in 2024, and HREA, which ends in 2020, not at all.
        </>
      }
    >
      {/* the takeaways first, above the charts, never in a fold; the four charts in
         two parts, two at a time */}
      <div className="row">
        <Tile label="First lit year" value={ntl.first_lit_year ?? "never"} tag={tagOf("first_lit_share")} sub={`${pct(ntl.first_lit_share)} of the site's cells bright enough to count as lit, two years running`} />
        <Tile label={`Buildings never lit to ${last}`} value={lit.never_lit} digits={0} unit={`of ${num(lit.buildings)}`} tag="proxy" sub="read at each building" />
      </div>
      <Parts
        label="The night lights charts"
        parts={[
          {
            id: "lit",
            title: "Lit at night, and buildings lit",
            body: (
            <div className="row history-charts">
              <LineChart
                title={
                  ntl.first_lit_year
                    ? `Lit at night since ${ntl.first_lit_year}`
                    : `Not lit at night in any year to ${ntl.joined.at(-1)?.year ?? "the last year"}`
                }
                x={dnYears}
                series={[line(dnYears, "Night-time lights, 1992 to 2018", li, "--oi-blue"), line(dnYears, "Night-time lights (NASA), on the same scale", bm, "--oi-orange", true)]}
                unit="brightness, 0 to 63"
                digits={2}
              />
              <LineChart
                title={lastLit ? `${pct(lastLit.lit_share)} of ${num(lastLit.sampled)} buildings likely lit in ${lastLit.year}` : "Buildings lit by year"}
                x={yrs}
                series={[{ label: "share of buildings lit", values: lit.series.map((r) => percent(r.lit_share)), color: "--lit" }]}
                unit="%"
                digits={0}
              />
            </div>
            ),
          },
          {
            id: "cells",
            title: "Cells lit, and NASA's own reading",
            body: (
            <div className="row history-charts">
              <LineChart
                title={lastJoined ? `${pct(lastJoined.lit_share)} of the site's cells lit in ${lastJoined.year}` : "Share of the site's cells lit"}
                x={joinedYears}
                series={[{ label: "share of cells lit, Night-time lights since 1992", values: ntl.joined.map((r) => percent(r.lit_share)), color: "--oi-vermillion" }]}
                unit="%"
                digits={0}
              />
              <LineChart
                title={ntl.black_marble_first_light ? `NASA's satellite first sees light here in ${ntl.black_marble_first_light}` : "NASA's satellite sees no light here"}
                x={bmYears}
                series={[{ label: "Night-time lights (NASA), mean brightness", values: ntl.black_marble.map((r) => r.mean_radiance), color: "--oi-orange" }]}
                unit="nW/cm²/sr"
                digits={2}
              />
            </div>
            ),
          },
        ]}
      />
    </Block>
  );
}

/** The pyramid's title, its finding: the share under 15, else the year alone. */
export function pyramidTitle(under15: string | null, year: number | string | null | undefined): string {
  const y = year ? `, ${year}` : "";
  return under15 ? `${under15} of the people here are under 15${y}` : `Age pyramid${y}`;
}

type PopulationPoints = History["population"]["worldpop"];
const populationPoints = (rows: PopulationPoints): Pt[] => rows.map(({ year, people }) => ({ year, value: people }));
const PROJECTION_COLORS = ["--oi-orange", "--oi-green", "--oi-vermillion", "--oi-purple"];

function countIn2035(rows: PopulationPoints | null): string {
  const people = rows?.find((r) => r.year === 2035)?.people;
  return people == null ? "unavailable" : fmtGrouped(people);
}

/** WorldPop and the tool's population estimates, with all projection cases shown together. */
function People({ h, sheet }: { h: History; sheet?: ContextSheet }) {
  const pop = h.population;
  const p = h.parameters;
  const wp2025 = pop.worldpop.find((r) => r.year === 2025)?.people ?? null;
  const proj = pop.projection;
  const anchor = proj?.anchor_year ?? 2025;
  const central = proj && { label: "Central projection", points: populationPoints(proj.central), grid: proj.central, tool: proj.twin };
  const alternatives = Object.values(proj?.sensitivities ?? {}).map((s, i) => ({
    label: shortSensitivity(s.label),
    points: populationPoints(s.series),
    grid: s.series,
    tool: s.twin,
    color: PROJECTION_COLORS[i % PROJECTION_COLORS.length],
  }));
  const wpPast = populationPoints(pop.worldpop.filter((r) => r.year <= anchor));
  const wpOwn = populationPoints(pop.worldpop.filter((r) => r.year >= anchor));
  const ghsl = populationPoints(pop.ghsl);
  const years = yearsOf(wpPast, wpOwn, ghsl, central?.points ?? [], ...alternatives.map((s) => s.points));
  const series: Series[] = [
    // the two grids by their plain names: the yearly one is the population grid, the one modelled
    // for 2020, 2025 and 2030 the second (the working notes' sources name both)
    line(years, "Population grid", wpPast, "--oi-blue"),
    line(years, "Population grid, its projection", wpOwn, "--oi-sky", true),
    line(years, "Second population grid", ghsl, "--oi-grey"),
    ...alternatives.map((s) => line(years, s.label, s.points, s.color, true)),
    // The solid line sits above the alternatives where their years coincide.
    ...(central ? [line(years, central.label, central.points, "--ink")] : []),
  ];
  const tail = trendTail([...wpPast, ...(central?.points ?? wpOwn)]);
  return (
    <Block
      title="Population"
      how={
        <>
          The population grid adds up WorldPop's estimates of people in 100 m cells within the site for each year from 2015 to 2030.
          Population growth is the compound yearly rate from {pop.growth_period[0]} to {pop.growth_period[1]}. The peak year has the largest
          population estimate. The tool estimates its own count from the number of households and the average number of people per household.
          The dashed WorldPop line shows its own population projections after {anchor}. The second population grid uses estimates from the
          EU global map for 2020, 2025 and 2030. Open Age pyramid to see how the people here are distributed by age.{" "}
          {proj && (
            <>
              The projections start from WorldPop's population estimate in {anchor}, its last year before it starts projecting.{" "}
              {proj.rate_held_constant
                ? `The central projection holds Mozambique's ${proj.growth_class} population growth at ${pct(proj.rate, 2)} a year to 2035, using the World Bank's rate for ${anchor}. The United Nations' 2024 national population projections give an alternative rate of ${pct(proj.national_growth, 2)} a year.`
                : `The central projection uses the United Nations' 2024 national population projections for Mozambique, with growth averaging ${pct(proj.national_growth, 2)} a year from ${anchor} to 2035.`}{" "}
              For each case, the same growth factor is applied to the number of people the tool counts from buildings. The study sizes
              the plant using the tool's count, since population grids often undercount people in rural places
              (Láng-Ritter et al. 2025, Nature Communications).{" "}
            </>
          )}
          Growth after the grid arrives is{" "}
          {fmt(h.migration.value, 1)} percentage points a year from {num(p.grid_arrival_year?.value as number | undefined)} (placeholder)
          by default ({h.migration.tag}). The evidence is mixed: {h.migration.evidence} The default, no change, rests on{" "}
          {h.migration.default_source}. The other two values are{" "}
          {Object.values(h.migration.sensitivities)
            .map((x) => x.label)
            .join(" and ")}
          : illustrative, since no study publishes how much faster a place grows after grid arrival.{" "}
          {h.migration.findings.map((f) => `${f.study}: ${f.finding} (${f.source}).`).join(" ")}
        </>
      }
    >
      {/* two parts, so each fits one screen with How this is calculated open: the people, their
         growth and the chart; then how the counts are made, All indicators' people and settlement
         figures on the card they belong to */}
      <Parts
        label="Parts of People"
        parts={[
          {
            id: "people",
            title: "People",
            body: (
              <>
                <div className="row" data-testid="population-counts">
                  <Tile label="Population grid, 2025" value={wp2025} unit="people" tag="proxy" grouped />
                  <Tile label="People the tool counts" value={pop.buildings_estimate} unit="people" tag="proxy" grouped />
                  <Tile label={`Population growth ${pop.growth_period[0]} to ${pop.growth_period[1]}`} value={pop.growth_rate === null ? null : `${fmt(pop.growth_rate * 100, 1)}%`} unit="a year" tag="proxy" />
                </div>
                <LineChart title={wp2025 === null ? "Population over time" : `${fmtGrouped(wp2025)} people in 2025${tail}`} x={years} series={series} unit="people" digits={0} whole />
                {central && proj ? (
                  <div data-testid="projection-2035">
                    <p className="note"><strong>People in 2035</strong> <TagChip tag={proj.tag} /></p>
                    <div className="kv">
                      {[central, ...alternatives].map((s) => (
                        <Fragment key={s.label}>
                          <div className="k">{s.label}</div>
                          <div className="v">
                            Population grid <b className="num">{countIn2035(s.grid)}</b> · Tool estimate <b className="num">{countIn2035(s.tool)}</b>
                          </div>
                        </Fragment>
                      ))}
                    </div>
                  </div>
                ) : (
                  <p className="note">The 2035 population projection is unavailable for this site.</p>
                )}
              </>
            ),
          },
          ...(sheet
            ? [
                {
                  id: "counts",
                  title: "How the counts are made",
                  body: <CardFigures sheet={sheet} card="people" lead="How the counts are made" />,
                },
              ]
            : []),
        ]}
      />
    </Block>
  );
}

/** The age pyramid, with the dependants and the sex ratio. */
function AgePyramid({ h }: { h: History }) {
  const pop = h.population;
  if (!pop.pyramid) return <p className="note">The population grid has no age pyramid for this site.</p>;
  return (
    <Block
      title="Age pyramid"
      how={
        <>
          The age pyramid uses WorldPop's population estimates for {pop.pyramid_year ?? 2025}. It weights each 1 km cell by its share
          inside the site and scales the result to the population count from the 100 m grid for that year. WorldPop uses one set of
          shares of men and women by age per administrative unit, so sites in the same province show the same pyramid. Of the{" "}
          {num(pop.pyramid.dependency_ratio)} dependants per 100 people aged 15 to 64, {num(pop.pyramid.child_dependency ?? null)} are children
          and {num(pop.pyramid.old_dependency ?? null)} are 65 or over.
        </>
      }
    >
      <div className="row">
        <Tile label="Under 15" value={underFifteen(h)} unit="of the people" tag="proxy" />
        <Tile label="Men per 100 women" value={pop.pyramid.sex_ratio} unit="men" tag="proxy" />
        <Tile label="Dependants per 100 people aged 15 to 64" value={pop.pyramid.dependency_ratio} unit="people" tag="proxy" />
      </div>
          <div data-testid="pyramid">
            {/* the kit's pyramid: its title the finding, each band's people on hover and tap */}
            <PyramidChart
              title={pyramidTitle(underFifteen(h), pop.pyramid_year)}
              groups={pop.pyramid.groups}
              whole
              note={
                <>
                  {num(pop.pyramid.sex_ratio)} men per 100 women. {num(pop.pyramid.dependency_ratio)} dependants per 100 people aged 15 to 64.{" "}
                  <TagChip tag="proxy" />
                </>
              }
            />
          </div>
    </Block>
  );
}

/** The page's assumptions, its sources and every output: working notes only. */
function WorkingNotes({ h }: { h: History }) {
  const notes = useWorkingNotes();
  if (!notes) return null;
  const p = h.parameters;
  return (
    <>
      <More title="This page's assumptions" count={Object.keys(p).length}>
        <table className="t">
          <thead>
            <tr><th>parameter</th><th className="n">value</th><th>tag</th><th>basis</th></tr>
          </thead>
          <tbody>
            {Object.entries(p).map(([k, v]) => (
              <tr key={k}>
                <td className="mono">history.{k}</td>
                <td className="n">
                  {String(v.value)} {v.unit ?? ""}
                </td>
                <td>
                  <TagChip tag={v.tag} />
                </td>
                <td className="note">{v.basis}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </More>
      <More title="Sources and licences" count={h.sources.length}>
        <table className="t">
          <thead>
            <tr><th>dataset</th><th>version</th><th>licence</th><th>attribution</th></tr>
          </thead>
          <tbody>
            {h.sources.map((s) => (
              <tr key={s.dataset}>
                <td>
                  <a href={s.homepage} target="_blank" rel="noreferrer">
                    {s.title}
                  </a>
                </td>
                <td className="mono">{s.versions}</td>
                <td>{s.licence}</td>
                <td className="note">{s.attribution}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="note">
          {h.from_site_store ? "Read from the site store" : "Computed on this request and kept in the site store"} (site{" "}
          <span className="mono">{h.site_hash.slice(0, 12)}</span>, key <span className="mono">{h.key.slice(0, 12)}</span>).
        </p>
      </More>
      <AllOutputs title="Every output of this page" data={h} output="history" />
    </>
  );
}
