// The frozen six sub-pages. Only saved results are read here: productive_v2 is a computing POST and
// must never be called by opening a page.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { PageProps } from "../App";
import type { Rec } from "./common";
import { at, BlockWait } from "./common";
import { BarChart, LineChart } from "../charts/kit";
import { TagChip, fmt } from "../components/Num";
import { Narrative } from "../components/Narrative";
import { PlannedHere } from "../components/Planned";
import { HeldBar, sourceTag, useHeld } from "../components/Held";
import { POPULATION_PRODUCTIVE, SWITCHES, offWith, type WiredSwitch } from "../options";
import { api } from "../api";
import type { Dataset } from "../types";
import { AllOutputs, Block, InFull, Parts, Story, Tile } from "../components/ui";
import { Planned } from "../components/Planned";
import { siteLayer } from "../map/MapView";
import { OnMap } from "../map/onMap";
import { lever2Line } from "../narratives";
import { assumptionValue, placementChange, reviewPlacements, savedSuitability, suitabilityCells, weightsLine } from "../productiveSuitability";
import { activityName, activityNames, candidateLoads, cleanValue, countsByActivity, dayParts, foundLoads, FOUND_STATUS, percentile, planYears, productiveMapData, productiveNarrativeValues, rowsOf, storedYears, usersByActivity, usersTrendLine, words, type PlanYear } from "../productiveView";
import { Legend, points, usePageMap } from "./maps";
import { OI, hex } from "./legends";
import { ProductiveCases } from "./ProductiveStoredCases";
import { ENERGY_WAITING, useStoredProductive, type StoredProductive } from "./ProductivePopulation";
import { placementLayers, SuitabilityKey, suitabilityLayers, SuitabilityReview, suitabilityTooltip } from "./ProductiveSuitability";
import { COUNTRY } from "./PortfolioBatch";
import { CommunityTypes, communityTypes, typesStory } from "./communityType";
import { ActivitiesTable, activitiesStory, colourKeys, isFound, mapCountsByOrigin, useProductiveActivities, yearPlacements, type ActivitiesAnswer } from "./productiveActivities";
import { ProductiveDayByType } from "./productiveDay";
import { GeoJsonLayer } from "@deck.gl/layers";
import "./productive.css";

export function ProductivePlaceholder({ id, title, children }: { id: string; title: string; children: string }) {
  return <Planned box={{ id, page: "productive", tabs: [], milestone: title, text: children }} />;
}

export function ProductiveFacts({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="productive-facts">{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

export function ProductivePage({ study, setMap, tab, go }: PageProps) {
  const b = study.blocks.block4 as Rec | undefined;
  const [activity, setActivity] = useState("");
  const [placementId, setPlacementId] = useState("");
  const [showFound, setShowFound] = useState(true);
  const [showCandidates, setShowCandidates] = useState(true);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  // Uptake and load's year, for its table, its map and its day by type: null reads the cards' year
  const [year, setYear] = useState<number | null>(null);
  useEffect(() => {
    if (tab !== "what-exists-today" || !study.runId) return;
    let active = true;
    api.ledger(study.runId).then((r) => { if (active) setDatasets(r.datasets); }).catch(() => undefined);
    return () => { active = false; };
  }, [study.runId, tab]);
  const support = tab === "what-it-could-support";
  const run = study.status?.run;
  const params = run?.run_id === study.runId ? run.params : undefined;
  const population = assumptionValue(params?.assumptions?.[POPULATION_PRODUCTIVE]) === true ||
    (study.blockRun.block4 === study.runId && at(b, "parameters", "population_productive", "value") === true);
  // the saved record: the suitability maps (What it could support) and the community types
  // (What kind of place this is), on a run with productive users from population
  const placeTab = tab === "what-kind-of-place-this-is";
  // and the year-by-year plan (Uptake and load's years, the 4b row "users change across years")
  const uptakeTab = tab === "uptake-and-load";
  const stored = useStoredProductive((support || placeTab || uptakeTab) && population ? study.runId : null);
  // every activity the run assumes will start, for the cards' year, and its placements on the map,
  // the same counts as the table
  const activities = useProductiveActivities(study.runId, uptakeTab, year);
  const suitability = useMemo(() => savedSuitability(stored.record), [stored.record]);
  const selected = suitability?.activities.find((a) => a.id === activity);
  const reviews = useMemo(() => selected ? reviewPlacements(selected.placements, params ?? {}, study.pending) : [],
    [selected, params, study.pending]);
  const placement = reviews.find((row) => row.id === placementId) ?? reviews[0];
  const cells = useMemo(() => selected && suitability ? suitabilityCells(suitability.centers, selected.scores, weightsLine(selected.build)) : [],
    [selected, suitability]);
  const outline = study.site?.geometry ?? null;
  const heat = useMemo(() => suitabilityLayers(cells, suitability?.cellM ?? 0, outline),
    [cells, suitability?.cellM, outline]);
  const markers = useMemo(() => selected && showCandidates ? placementLayers(reviews, placement?.id, setPlacementId) : [],
    [selected, showCandidates, reviews, placement?.id]);

  const candidatesOnMap = support || tab === "uptake-and-load" || tab === "business-cases";
  const hasMap = tab !== "what-kind-of-place-this-is" && tab !== "range-of-outcomes";
  const loadsLayer = study.layers["block4/loads"];
  const yearFc = useMemo(
    () => (uptakeTab && activities && (!activities.item12 || stored.record) ? yearPlacements(activities, population ? stored.record : null, loadsLayer) : null),
    [uptakeTab, activities, stored.record, population, loadsLayer],
  );
  const yearKeys = useMemo(() => (activities ? colourKeys(activities) : []), [activities]);
  const yearLayer = useMemo(() => {
    if (!yearFc) return [];
    const colour = new Map(yearKeys.map((k) => [k.key, k.colour]));
    return [
      new GeoJsonLayer({
        id: "productive-year",
        data: yearFc,
        pointType: "circle",
        filled: true,
        stroked: true,
        getPointRadius: 6,
        pointRadiusUnits: "pixels",
        // found on the map: a full dot; placed by the tool: a ring of the same colour
        getFillColor: (f: GeoJSON.Feature) => [...(colour.get(String(f.properties?.key)) ?? OI.grey), isFound(f.properties?.origin) ? 235 : 0] as [number, number, number, number],
        getLineColor: (f: GeoJSON.Feature) => (isFound(f.properties?.origin) ? [255, 253, 249, 255] : [...(colour.get(String(f.properties?.key)) ?? OI.grey), 255]) as [number, number, number, number],
        getLineWidth: (f: GeoJSON.Feature) => (isFound(f.properties?.origin) ? 1.5 : 2.5),
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ];
  }, [yearFc, yearKeys]);
  const layers = useMemo(() => [
    ...heat,
    ...siteLayer(outline),
    // Uptake and load: the cards' year's placements, the table's counts
    ...(yearFc ? yearLayer : [
      ...(hasMap && showFound ? points("productive-found", productiveMapData(loadsLayer, "found", selected?.name ?? activity), OI.blue, 6) : []),
      ...(hasMap && candidatesOnMap && showCandidates && !selected ? points("productive-candidates", productiveMapData(loadsLayer, "candidate", activity), OI.orange, 7) : []),
    ]),
    ...markers,
  ], [heat, outline, loadsLayer, selected, activity, showFound, showCandidates, hasMap, candidatesOnMap, markers, yearFc, yearLayer]);
  const legend = useMemo(() => {
    if (!hasMap) return undefined;
    if (yearFc && activities) {
      // the legend matches the table: each colour with the number the map draws in it
      // each type's found businesses as full dots, its placed ones as rings, with their numbers
      const counts = mapCountsByOrigin(yearFc);
      const items = yearKeys.flatMap((k) => {
        const found = counts.get(`${k.key}|found`) ?? 0;
        const placed = counts.get(`${k.key}|placed`) ?? 0;
        return [
          ...(found ? [[`${k.words}, found (${found})`, hex(k.colour), "dot"] as [string, string, "dot"]] : []),
          ...(placed ? [[`${k.words}, placed (${placed})`, hex(k.colour), "ring"] as [string, string, "ring"]] : []),
        ];
      });
      return <Legend title={`Businesses in year ${activities.year}`} items={items} />;
    }
    const items: [string, string, "dot"][] = [["Mapped or user supplied", hex(OI.blue), "dot"]];
    if (selected && reviews.length) {
      items.push(["Kept placement", hex(OI.orange), "dot"], ["Dropped placement", hex(OI.grey), "dot"]);
    }
    if (!selected && candidatesOnMap) items.push(["Proposed business", hex(OI.orange), "dot"]);
    return <>
      {selected && suitability && cells.length > 0 &&
        <SuitabilityKey name={selected.name} cellM={suitability.cellM} tag={suitability.tag} />}
      <Legend title={selected ? "Locations" : "Businesses in the saved run"} items={items} />
    </>;
  }, [hasMap, candidatesOnMap, selected, suitability, cells.length, reviews.length, yearFc, activities, yearKeys]);
  const suitabilityHint = [
    cells.length ? "Point to a square for its score." : "",
    markers.length ? "Select a numbered marker to review that placement." : "",
  ].filter(Boolean).join(" ");
  const hint = selected ? suitabilityHint || null :
    yearFc && activities ? `The businesses the run counts in year ${activities.year}, each where it was found or placed. Point at one for its activity.` :
    hasMap ? "Hover over a business for its activity and electricity use. Proposed businesses need a field check." : null;
  const tooltip = (info: Parameters<typeof suitabilityTooltip>[0]) => {
    const p = (info.object as GeoJSON.Feature | undefined)?.properties as Rec | undefined;
    if (info.layer?.id === "productive-year" && p) {
      const how = activities?.origins[p.origin as keyof ActivitiesAnswer["origins"]] ?? "";
      return `${String(p.name)}: ${isFound(p.origin) ? `found (${how})` : `placed by the tool (${how})`}`;
    }
    return suitabilityTooltip(info);
  };
  usePageMap(setMap, layers, hint, legend, { tooltip });

  const links = <div className="productive-links">
    <button className="link" onClick={() => go("fieldplan", "who-to-meet")}>Field plan: Who to meet</button>
    <button className="link" onClick={() => go("settings", "data-and-licences")}>Data and licences</button>
  </div>;
  return <div className="productive-page">
    {hasMap && !yearFc && <OnMap title="Businesses">
      <label><input type="checkbox" checked={showFound} onChange={(e) => setShowFound(e.target.checked)} /> Mapped or user supplied</label>
      {candidatesOnMap && <label><input type="checkbox" checked={showCandidates} onChange={(e) => setShowCandidates(e.target.checked)} /> {selected ? "Suggested placements" : "Proposed businesses"}</label>}
    </OnMap>}
    {/* the page places business cases' Coming later line (PLACED_BY_PAGE), on its waiting return too */}
    {!b ? <>
      <BlockWait study={study} block="block4" what="Productive use" />
      {tab === "business-cases" && <PlannedHere page="productive" tab="business-cases" />}
    </> : <>
      {tab !== "business-cases" && tab !== "in-full" && <Narrative page="productive" tab={tab} values={productiveNarrativeValues(study, datasets, undefined, population ? stored.record : null)} computing={null} />}
      {tab === "what-exists-today" && <Existing b={b} activity={activity} setActivity={setActivity} />}
      {tab === "what-kind-of-place-this-is" && <PlaceKind study={study} stored={population ? stored : null} />}
      {support && (suitability?.activities.length ? <SuitabilityReview
        activities={suitability.activities}
        activity={selected}
        selectActivity={(id) => { setActivity(id); setPlacementId(""); }}
        hasCells={cells.length > 0}
        rows={reviews}
        placement={placement}
        selectPlacement={setPlacementId}
        choose={(keep) => {
          if (selected && placement) study.stage(placementChange(placement.id, `${selected.name} placement ${placement.number}`, keep));
        }}
      /> : <Support b={b} activity={activity} setActivity={setActivity} stored={population ? stored : null} />)}
      {tab === "business-cases" && <ProductiveCases key={`${study.runId}|${study.lens}`} study={study} />}
      {tab === "uptake-and-load" && <Uptake b={b} study={study} go={go} plan={population ? stored.record : null} activities={activities} onMap={yearFc?.features.length ?? null}
        year={year} setYear={setYear} />}
      {tab === "range-of-outcomes" && <Outcomes b={b} />}
      {tab === "in-full" && <InFull><AllOutputs title="Productive use results" output="block4" data={b} /></InFull>}
      {links}
    </>}
  </div>;
}

function ActivitySelect({ names, value, set, all = true }: { names: string[]; value: string; set: (s: string) => void; all?: boolean }) {
  return <label className="productive-select">Activity
    <select value={value} onChange={(e) => set(e.target.value)}>
      {all && <option value="">All activities</option>}
      {names.map((name) => <option key={name}>{name}</option>)}
    </select>
  </label>;
}

export function Existing({ b, activity, setActivity }: { b: Rec; activity: string; setActivity: (v: string) => void }) {
  const found = foundLoads(b);
  const groups = countsByActivity(found);
  const shown = activity ? found.filter((r) => activityName(r) === activity) : found;
  const mapped = found.filter((r) => r.status === "existing" || r.status === "existing_untyped");
  const estimated = mapped.filter((r) => r.status === "existing_untyped").length;
  const year5 = storedYears(b).find((y) => y.year === 5);
  return <>
    <p className="note">{mapped.length ? `${mapped.length} businesses or business-like buildings were found in mapped data.` : "Nothing found in mapped data for this run."}{" "}
      {estimated > 0 ? `${estimated} ${estimated === 1 ? "has" : "have"} an estimated activity, not a confirmed business type. ` : ""}
      {found.length > mapped.length ? `${found.length - mapped.length} more were supplied by a user or survey. ` : ""}
      Select an activity to see it on the map.</p>
    <div className="tiles">
      <Tile label="Mapped or user supplied" value={found.length} tag="proxy" />
      <Tile label="Users in the run, year 5" value={percentile(year5, "users")} tag="default" />
      <Tile label="Productive peak, year 5" v={cleanValue(b.peak_kw)} digits={1} />
    </div>
    {groups.length > 0 && <>
      <ActivitySelect names={groups.map((g) => g.name)} value={activity} set={setActivity} />
      <BarChart title="Activities recorded here" categories={groups.map((g) => g.name)} series={[{ label: "Businesses", values: groups.map((g) => g.count), color: "--oi-blue" }]} unit="businesses" />
      <p className="note">{[...new Set(shown.map((r) => FOUND_STATUS[String(r.status)]))].join(". ")}. A mapped building is evidence to check, not proof that a business operates today.</p>
    </>}
    {!groups.length && <p className="note">An empty map does not mean there are no businesses. The field visit can identify activities missing from the open maps.</p>}
  </>;
}

function PlaceKind({ study, stored }: { study: PageProps["study"]; stored: StoredProductive | null }) {
  // the run's stored classification (the population plan's record), else today's words
  const types = communityTypes(stored?.record);
  const facts = <ProductiveFacts rows={[
      ["Settlement class", words(study.site?.site.settlement_class.value) || "Not available"],
      ["District", words(study.site?.site.district.value) || "Not available"],
      ["Province or region", words(study.site?.site.province.value) || "Not available"],
      ["Country", COUNTRY[String(study.site?.site.country.value)] ?? (words(study.site?.site.country.value) || "Not available")],
    ]} />;
  if (types) {
    const ranked = types.some((t) => t.national);
    // the site's facts on one line, so the types keep one screen
    const where = [words(study.site?.site.district.value), words(study.site?.site.province.value),
      COUNTRY[String(study.site?.site.country.value)] ?? words(study.site?.site.country.value)].filter(Boolean).join(", ");
    const settlement = words(study.site?.site.settlement_class.value);
    return <>
      <Story>{typesStory(types)}</Story>
      <p className="note" data-testid="productive-place-facts">{[settlement ? `Settlement class: ${settlement}` : null, where || null].filter(Boolean).join(". ")}.</p>
      <CommunityTypes types={types} />
      <p className="note" data-testid="productive-comparisons">
        Point at a type for its activities, a condition for its source{ranked ? ", and a national band for the settlements it compares with" : ""}.
      </p>
    </>;
  }
  return <>
    <Story>The kind of community helps explain which businesses could work here. {stored && !stored.record && stored.message ? `${stored.message} ` : "The stored study does not yet include that classification and its supporting evidence. "}The location details below describe the site, not its business potential.</Story>
    {facts}
    <ProductivePlaceholder id="productive-community-type" title="Community type">
      The saved classification will show which community types fit, the evidence for each, and how strongly the site meets their conditions.
    </ProductivePlaceholder>
    <ProductivePlaceholder id="productive-comparisons" title="Comparisons with other places">
      District, province and country comparisons need a saved reference set and ranks. No relative position is available for this run.
    </ProductivePlaceholder>
  </>;
}

function Support({ b, activity, setActivity, stored }: {
  b: Rec; activity: string; setActivity: (v: string) => void; stored: StoredProductive | null;
}) {
  const candidates = candidateLoads(b);
  const groups = countsByActivity(candidates);
  return <>
    <Story>{candidates.length ? `${candidates.length} proposed businesses are included in this saved run, across ${groups.length} activities.` : "This saved run includes no proposed businesses."}{" "}
      These are potential customers, not observed businesses or the full list of suitable activities. Confirm buyers, operating hours and equipment costs before relying on their demand.</Story>
    {groups.length > 0 && <>
      <ActivitySelect names={groups.map((g) => g.name)} value={activity} set={setActivity} />
      <p className="note">Only proposals with an available saved map location appear as orange points. Selecting an activity only changes the map.</p>
    </>}
    <ProductivePlaceholder id="productive-placement-count" title="Population-based placement count">
      Population-based counts and suggested locations appear on runs that have saved them.
    </ProductivePlaceholder>
    <p className="note" role="status">
      {stored?.message === ENERGY_WAITING ? "Reading the saved suitability maps." : stored?.message ?? "This run has no saved suitability maps."}
      {stored?.retry && <> <button type="button" onClick={stored.again}>Try again</button></>}
    </p>
  </>;
}

export function Uptake({ b, study, go, plan, activities = null, onMap = null, year = null, setYear }: {
  b: Rec; study?: PageProps["study"]; go?: PageProps["go"]; plan?: Rec | null;
  // every activity for the cards' year, and how many of them the map draws
  activities?: ActivitiesAnswer | null; onMap?: number | null;
  // the year the table, the map and the day by type show, and its choice
  year?: number | null; setYear?: (y: number) => void;
}) {
  const years = storedYears(b);
  const planned = useMemo(() => planYears(plan), [plan]);
  const year5 = years.find((y) => y.year === 5);
  const line = lever2Line(b);
  const users = years.map((y) => percentile(y, "users"));
  const flat = users.length > 1 && users.every((v) => v !== null && v === users[0]);
  const groups = countsByActivity(rowsOf(b.loads));
  const shown = activities?.year ?? null;
  const reading = year !== null && shown !== null && year !== shown;
  const growth = Number(((plan?.growth as Rec | undefined)?.by_year as Rec | undefined)?.[String(shown)] ?? 0) || null;
  return <>
    {activities && setYear && activities.years.length > 1 && <label className="productive-select" data-testid="productive-year">Year shown{" "}
      <select value={year ?? shown ?? ""} onChange={(e) => setYear(Number(e.target.value))} aria-label="Year shown">
        {activities.years.map((y) => <option key={y} value={y}>{y}</option>)}
      </select>
      {reading && <span className="note" role="status"> Reading year {year}.</span>}
    </label>}
    {!study && <Story>{percentile(year5, "users") === null ? "This run has no saved year-5 user count." : `The saved run counts ${fmt(percentile(year5, "users") as number, 1)} productive users in year 5.`}</Story>}
    <Parts label="Uptake and load views" parts={[
      // one table of every activity the run assumes will start, first
      ...(activities ? [{ id: "activities", title: "Every activity", body: <>
        <p className="answer" data-testid="activities-story">{activitiesStory(activities, onMap ?? 0)}</p>
        <ActivitiesTable a={activities} />
        <p className="note">{activities.note} The map shows the year&apos;s businesses in the table&apos;s colours; the Business cases cards count the same year.</p>
      </> }] : []),
      { id: "overview", title: "In this run", body: <>
        <div className="tiles">
          <Tile label="Electricity, year 5" v={cleanValue(b.kwh_year)} digits={0} />
          <Tile label="Peak, year 5" v={cleanValue(b.peak_kw)} digits={1} />
          <Tile label="Electricity tariff" v={cleanValue(b.tariff_usd_kwh)} digits={3} />
        </div>
        {line && <p className="note" data-testid="lever2-line">{words(line)}</p>}
        <p className="note">Household businesses: {((b.parameters as Rec | undefined)?.household_entrepreneurs as Rec | undefined)?.value === true ? "included by this run's setting" : "not enabled in this saved run"}. The page preserves the run's setting.</p>
        {/* the table's counts stand for the year; the stored loads' own list only where it is absent */}
        {!activities && <ActivitySummary groups={groups} />}
      </> },
      { id: "years", title: "Year by year", body: <>
        <LineChart title="Productive electricity in the stored run" x={years.map((y) => Number(y.year))} series={[{ label: "Electricity", values: years.map((y) => percentile(y, "kwh")), color: "--oi-blue" }]} unit="kWh/year" />
        <LineChart title="Productive users in the stored run" x={years.map((y) => Number(y.year))} series={[{ label: "Users", values: users, color: "--oi-blue" }, { label: "Of these, household businesses", values: years.map((y) => percentile(y, "new_entrepreneurs")), color: "--oi-purple" }]} unit="users" />
        {flat && <p className="note">The saved user count stays flat across the reported years. This is the stored assumption, not evidence that businesses will stay unchanged.</p>}
        {planned ? <UsersByActivity years={planned} b={b} plan={plan ?? null} /> : (
          <ProductivePlaceholder id="productive-yearly-change" title="Yearly change">
            Revised uptake by year and activity, with household businesses shown separately, is not available yet. These charts keep the saved values; a placement map for the report also needs the revised results.
          </ProductivePlaceholder>
        )}
      </> },
      // the day by type, found apart from placed, for the year chosen above; the run's stored total
      // where it keeps no plan
      ...(activities && plan ? [{ id: "day-by-type", title: "The day, by type", body: <ProductiveDayByType a={activities} record={plan} growth={growth} /> }] :
        [{ id: "day", title: "The day", body: <ProductiveDay b={b} /> }]),
      ...(study ? [{ id: "inputs", title: "Study inputs", body: <ProductiveInputs study={study} onAll={() => go?.("settings", "assumptions")} /> }] : []),
    ]} />
  </>;
}

/** Users by activity, year by year, from the run's saved plan (the population plan): stacked so each
 * year's bars add to the users the run counts, household businesses in their own colour. */
export function UsersByActivity({ years, b, plan }: { years: PlanYear[]; b: Rec; plan: Rec | null }) {
  const name = activityNames(b);
  const { categories, series } = usersByActivity(years, name);
  const machines = Object.keys(((plan?.machines as Rec | undefined)?.by_activity ?? {}) as Rec).map((id) => {
    const n = name(id);
    return n.charAt(0).toLowerCase() + n.slice(1);
  });
  return <div data-testid="users-by-activity">
    <BarChart title="Productive users by activity, year by year" categories={categories} series={series} unit="users" stacked vertical digits={0} />
    <p className="note">{usersTrendLine(years)} Each placed business counts from the year the plan opens it; household businesses are counted apart.
      {machines.length > 0 && ` Mills and other machines are the ones sized on the harvest or the water: ${machines.join(", ")}.`} <TagChip tag="proxy" /></p>
  </div>;
}

function ProductiveInputs({ study, onAll }: { study: PageProps["study"]; onAll: () => void }) {
  const held = useHeld(study, "productive");
  const switches = ["productive", "entrepreneurs", "seasonality"].map((id) => SWITCHES.find((s) => s.id === id))
    .filter((s): s is WiredSwitch => s?.state === "wired");
  return <>
    {switches.map((s) => <div key={s.id} data-switch={s.id}>
      <label className="productive-select">{s.label}
        <select aria-label={s.label} value={String(held.valueOf(s))} disabled={!held.runId || offWith(s, held.valueOf)}
          onChange={(e) => held.set(s, s.choices ? e.target.value : e.target.value === "true")}>
          {(s.choices ?? [{ id: "true", label: "Yes" }, { id: "false", label: "No" }]).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
      </label>
      {s.source && <p className="note"><TagChip tag={sourceTag(held, s) ?? "default"} /> {words(s.source.reader ?? s.source.text)}</p>}
    </div>)}
    <HeldBar held={held} idle={<button className="link" onClick={onAll}>All study assumptions</button>} />
    <ProductivePlaceholder id="productive-household-default" title="Household businesses in the default run">
      Including household businesses by default requires the revised study calculation. These controls retain the saved setting; changes wait for Run at the top.
    </ProductivePlaceholder>
  </>;
}

function ActivitySummary({ groups }: { groups: { name: string; count: number }[] }) {
  const [activity, setActivity] = useState(groups[0]?.name ?? "");
  const row = groups.find((g) => g.name === activity) ?? groups[0];
  if (!row) return <p className="note">No individual business loads are stored.</p>;
  return <Block title="Recorded loads by activity">
    <ActivitySelect names={groups.map((g) => g.name)} value={row.name} set={setActivity} all={false} />
    <p><b>{row.count}</b> {row.name.toLowerCase()} {row.count === 1 ? "load" : "loads"} in the saved design. <TagChip tag="default" /></p>
    <p className="note">This is the stored list of individual loads. New household businesses can add electricity without a separate connection or map point.</p>
  </Block>;
}

function ProductiveDay({ b }: { b: Rec }) {
  const [year, setYear] = useState(5);
  const all = (b.daily_profile_kw ?? {}) as Record<string, number[]>;
  const available = [1, 5].filter((y) => Array.isArray(all[`year${y}_productive`]));
  const shownYear = available.includes(year) ? year : available[0];
  const parts = dayParts(b, shownYear);
  const values = all[`year${shownYear}_productive`] ?? [];
  const max = Math.max(0, ...available.flatMap((y) => all[`year${y}_productive`] ?? []));
  return <>
    <label className="productive-select">Year <select value={shownYear ?? ""} onChange={(e) => setYear(Number(e.target.value))}>{available.map((y) => <option value={y} key={y}>{y}</option>)}</select></label>
    {values.length === 24 ? <LineChart title={`Business electricity over the day, year ${shownYear}`} x={values.map((_, h) => `${h}:00`)} series={parts.length ? parts : [{ label: "All businesses", values, color: "--oi-blue" }]} unit="kW" area={parts.length > 0} yMax={max || 1} /> : <p className="note">No hourly business profile is stored.</p>}
    <p className="note">Years 1 and 5 use the same scale. {parts.length ? "Household businesses have their own colour wherever the saved profile includes them." : "This run stores a total business profile only; a household-business split is unavailable."}</p>
  </>;
}

function Outcomes({ b }: { b: Rec }) {
  const years = storedYears(b);
  const [year, setYear] = useState(5);
  const selected = years.find((y) => y.year === year) ?? years[0];
  const values = ["p10", "p50", "p90"].map((p) => percentile(selected, "kwh", p));
  return <>
    <Story>The stored range shows uncertainty within this run's selected case. It does not compare the low, central and high cases, or test which combinations of businesses stay profitable.</Story>
    {selected && <>
      <label className="productive-select">Year <select value={Number(selected.year)} onChange={(e) => setYear(Number(e.target.value))}>{years.map((y) => <option key={Number(y.year)} value={Number(y.year)}>{Number(y.year)}</option>)}</select></label>
      <BarChart title="Stored business electricity range" categories={["10th percentile", "Median", "90th percentile"]} series={[{ label: "Annual electricity", values, color: "--oi-blue" }]} unit="kWh/year" />
      <p className="note">The 10th and 90th percentiles enclose the middle 80% of saved estimates. {values.every((v) => v !== null && v === values[0]) ? "They coincide in this run; that does not establish certainty." : "They are estimates, not a forecast."}</p>
    </>}
    <ProductivePlaceholder id="productive-outcomes" title="Range across business combinations">
      Saved results for low, central and high uptake, business combinations and fuel prices are not available yet. The comparison will show which businesses remain viable across that range.
    </ProductivePlaceholder>
  </>;
}
