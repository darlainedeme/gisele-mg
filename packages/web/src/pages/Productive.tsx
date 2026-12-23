// Page 5, Productive use (walkthrough s5, UX v2): who uses power to earn, and how much?

import { useMemo } from "react";
import { BarsH, DayProfile, YearsChart } from "../components/charts";
import { ProductiveDay, ProductiveEnergy, ProductivePopulation, ProductiveYears, useStoredProductive } from "./ProductivePopulation";
import { fmt } from "../components/Num";
import { AllOutputs, Block, Callout, InFull, PageHead, Story, Tile } from "../components/ui";
import { InPlaceOpts } from "../components/InPlaceOpts";
import { siteLayer } from "../map/MapView";
import { lever2Line, lever2Share, productiveStory, usersByType, v2Sized } from "../narratives";
import type { PageProps } from "../App";
import { BlockWait, at, band, val, type Rec } from "./common";
import { OI, hex } from "./legends";
import { Legend, points, usePageMap } from "./maps";
import { V2Switch } from "./ProductiveV2";

export function ProductivePage({ study, setMap, tab, go }: PageProps) {
  // the sections of the tab on screen: block 4's page is Uptake and load, and its interview list
  // Who to interview
  const on = (t: string) => tab === t;
  const b = study.blocks.block4 as Rec | undefined;
  const population = at(b, "parameters", "population_productive", "value") === true;
  // the run's saved record, for the reference range and the energy by year (one ask)
  const stored = useStoredProductive(population ? study.runId ?? null : null);
  const L = study.layers;
  const layers = useMemo(
    () => [...siteLayer(study.site?.geometry ?? null), ...points("loads", L["block4/loads"], OI.blue, 6)],
    [study.site, L],
  );
  const legend = useMemo(
    () => <Legend title="Productive use" items={[["a business found or pinned", hex(OI.blue), "dot"]]} />,
    [],
  );
  usePageMap(setMap, layers, "Each business block 4 placed: found on the map, pinned, or an anchor. Hover for its type and load.", legend);
  const head = (
    <>
      <PageHead page="productive" n={5} title="Productive use" question="Who uses power to earn a living, and how much?" />
      <V2Switch />
      <ProductivePopulation data={b} record={stored.record} />
    </>
  );
  if (!b) {
    return (
      <>
        {head}
        <BlockWait study={study} block="block4" what="Productive use" />
      </>
    );
  }
  const years = (at(b, "by_year") ?? []) as Rec[];
  const y5 = years[Math.min(4, years.length - 1)];
  const byType = usersByType(b);
  const daily = (at(b, "daily_profile_kw") ?? {}) as Record<string, number[]>;
  const day5 = (daily.year5_productive ?? []).map((x, i) => x + (daily.year5_residential_public?.[i] ?? 0));
  const warnings = (at(b, "warnings") ?? []) as string[];
  // lever 2's share: tagged the user's where they entered one, with the note
  const l2 = lever2Share(b);
  const l2line = lever2Line(b);
  if (on("in-full")) {
    return (
      <>
        {head}
        <InFull>
          <AllOutputs title="Block 4's output in full" output="block4" data={b} />
        </InFull>
      </>
    );
  }
  return (
    <>
      {head}
      {/* Study options in place: what the run sizes */}
      <InPlaceOpts study={study} ids={["productive", "entrepreneurs", "seasonality"]} onAll={() => go("options")} />
      {warnings.map((w) => (
        <Callout key={w}>{w}</Callout>
      ))}
      <Story>{productiveStory(b)}</Story>
      <div className="tiles">
        <Tile label="Users, year 5" value={band(y5, "users")?.p50 ?? null} tag="default" sub={bandText(band(y5, "users"))} digits={1} />
        <Tile label="of which new micro-businesses" value={band(y5, "new_entrepreneurs")?.p50 ?? null} tag={l2?.entered ? "user" : "default"} digits={1} />
        <Tile label="Energy, year 5" v={val(b, "kwh_year")} digits={0} />
        <Tile label="Peak, year 5" v={val(b, "peak_kw")} digits={1} />
        <Tile label="Daytime share, the site" v={val(b, "daytime_share_site")} />
        <Tile label="Tariff they face" v={val(b, "tariff_usd_kwh")} digits={3} />
        <Tile label="Price response" v={val(b, "price_multiplier")} digits={3} />
        <Tile label="Three-phase loads" value={Number(at(b, "three_phase_loads") ?? 0)} tag="default" />
      </div>
      {l2line && (
        <p className="note" data-testid="lever2-line">
          {l2line}
        </p>
      )}
      <Block
        title="Users by type"
        how={
          at(b, "parameters", "population_productive", "value") === true
            ? "The active users in year 5: found businesses, placed candidates and household entrepreneurs, within one population-based total."
            : v2Sized(b)
            ? "The list the run sizes: the businesses found on the ground, the ones you pin and the anchors, and productive use v2's candidates in the strong band, one unit each."
            : "Layer one: businesses the twin finds (roadside strips, tagged shops) typed from the sector shares, plus the ones you pin and the anchors. Layer three: new micro-businesses by year, which work from home and add load, not connections."
        }
      >
        <BarsH
          rows={Object.entries(byType)
            .sort((a, x) => x[1] - a[1])
            .map(([k, v]) => ({ label: k.replace(/_/g, " "), value: v,
              color: population && k === "new_entrepreneurs" ? "var(--oi-purple)" : "var(--oi-blue)" }))}
        />
      </Block>
      {years.length > 0 && (
        <Block title="Year by year" how={population ? "Active users each year, with household entrepreneurs in purple within the total." : "Users (P50) as bars and the productive peak as the line, the block's twenty years."}>
          {population ? <ProductiveYears years={years} /> : <YearsChart
            years={years.map((y) => Number(y.year))}
            bars={years.map((y) => band(y, "users")?.p50 ?? 0)}
            line={years.map((y) => band(y, "peak_kw")?.p50 ?? 0)}
            barLabel="productive users"
            lineLabel="peak kW"
          />}
        </Block>
      )}
      {population && study.runId && <ProductiveEnergy stored={stored} />}
      {/* Who to interview moved to Field plan's Who to meet (Productive use) */}
      <p className="note" data-testid="interview-pointer">
        The businesses the field team should visit first are on{" "}
        <button className="link" onClick={() => go("fieldplan", "who-to-meet")}>
          Field plan, Who to meet
        </button>
        .
      </p>
      {day5.length > 0 && (
        <Block title="The site's day, year 5" how="Households, public buildings and businesses together, the P50 day of year 5; the businesses shift load into the day.">
          {population ? <ProductiveDay total={day5}
            entrepreneurs={(at(b, "daily_by_activity_kw", "year5", "household businesses") as number[] | undefined) ?? new Array(24).fill(0)} />
            : <DayProfile values={day5} />}
        </Block>
      )}
    </>
  );
}

function bandText(b: { p10: number; p90: number } | null): string | undefined {
  return b ? `P10 to P90 ${fmt(b.p10, 1)} to ${fmt(b.p90, 1)}` : undefined;
}
