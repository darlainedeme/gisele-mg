// Page 4, Demand (walkthrough s4, UX v2): who connects, at what price, and how much
// will they use?

import type { Study } from "../study";
import { useEffect, useMemo, useState } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import { householdLine } from "../instalments";
import { heldValue } from "../pending";
import { Stack } from "../components/charts";
import { LineChart as KitLineChart } from "../charts/kit";
import { DayByClass, PublicDay, type DemandDay } from "./demandDay";
import { DayByEndUse, EndUseNote, NotSplit, ViewSwitch, YearsChart, useDemandSurface, useDemandYears, type View } from "./demandBreakdown";
import { facilityTooltip, publicTabLayers, PublicFacilityLegend, PublicFacilityProfiles } from "./publicFacilities";
import { GroupAppliances, PublicBuildingsDay, PublicKinds } from "./DemandClasses";
import { GrowthChart } from "./demandGrowth";
import { Num, TagChip, fmt, fmtShare } from "../components/Num";
import { AllOutputs, Block, Callout, Headline, InFull, PageHead, Tile } from "../components/ui";
import { siteLayer } from "../map/MapView";
import { demandAnswer } from "../answers";
import { DrawnAt, offerDrawn } from "../drawnAt";
import type { PageProps } from "../App";
import type { BundleResult, DemandResult, FacilityLoad, Offer, Value } from "../types";
import { BlockWait } from "./common";
import { WiringSensitivityLine } from "./householdRule";
import {
  CUSTOMER,
  ChanceBands,
  KindEntries,
  chanceBands,
  OTHER,
  OutlineSwitch,
  customerText,
  customersOf,
  homeLine,
  homeOf,
  hoverLine,
  indexHomes,
  kindCounts,
  kindOf,
  otherText,
} from "./homesteads";
import { OI, ProbabilityLegend, hex, ramp } from "./legends";
import { Legend } from "./maps";
import { CRITICAL_FACILITY_COLOUR, PUBLIC_FACILITY_COLOUR, facilityMapTip, facilityMarkers, type FacilityMarker } from "./publicFacilityMap";
import { WealthScoreNote } from "./wealthScore";
import { RwiLicence } from "../components/RwiLicence";
import { IncomeFeedbackTable } from "./incomeFeedback";
import { CriticalLoads } from "./criticalLoads";
import { ElectricCooking, bundleCooking } from "./electricCooking";
import { WhoConnectsTable } from "./whoConnects";
import { HouseholdsByType } from "./HouseholdsByType";
import { EveryoneNotice } from "./everyoneConnects";
import { ServeEveryone } from "../components/ServeEveryone";
import { InPlaceOpts } from "../components/InPlaceOpts";
import { type DesignDay, type DrawnCell, demandCells, surfaceCells } from "./demandCells";
import { HeatLegend, heatHint, heatLayers, heatTooltip, useDemandDownload } from "./demandHeat";
import { irrigationPointsLine } from "../irrigationPoints";

type Props = Record<string, unknown>;

// a held pin's id is this and the building's
const PIN_CHANGE = "demand.pin.";

export function DemandPage({ study, config, bundle, setMap, tab, go }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const demand = study.blocks.block3;
  const result = demand?.bundles[bundle];
  // every public facility's load, where block3.all_public_facilities is on (off by default)
  const facilityLoads = demand?.facility_loads ?? result?.facility_loads;
  // the day with productive use in it, read on the day's tab only; an older run or a failed read
  // keeps block 3's classes
  const [day, setDay] = useState<DemandDay | null>(null);
  const dayOn = tab === "the-day-and-the-year";
  useEffect(() => {
    let live = true;
    setDay(null);
    if (!dayOn || !study.runId || !demand) return;
    api.demandDay(study.runId, bundle).then((d) => live && setDay(d)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, [dayOn, study.runId, bundle, demand]);
  const buildings = study.layers["block2/buildings"];
  const facilitiesOn = on("public-and-critical-loads");
  const facilityPoints = study.layers["block2/facilities"];
  const facilities = useMemo(() => facilityMarkers(facilityPoints, demand?.critical?.facilities), [facilityPoints, demand?.critical?.facilities]);
  // the tab's one map: the facilities marked and named, with each one's load beneath where the
  // switch is on
  const facilityMap = useMemo(
    () => (facilitiesOn ? [...siteLayer(study.site?.geometry ?? null), ...publicTabLayers(facilities, facilityLoads ?? [])] : []),
    [facilitiesOn, facilities, facilityLoads, study.site],
  );
  // the run's pins, with the ones held for the top bar's one run drawn already
  const ranPinned = study.status?.run.params.pinned ?? {};
  const pinned = useMemo(() => {
    const out: Record<string, boolean> = { ...ranPinned };
    for (const c of study.pending ?? []) {
      if (!c.id.startsWith(PIN_CHANGE)) continue;
      const id = c.id.slice(PIN_CHANGE.length);
      if (c.value) out[id] = true;
      else delete out[id];
    }
    return out;
  }, [ranPinned, study.pending]);

  const rows = useMemo(() => new Map((result?.buildings ?? []).map((b) => [b.id, b])), [result]);
  // each homestead's buildings and its meter: the outlines, on by default, and the homestead under
  // the pointer drawn together
  const homes = useMemo(() => indexHomes(buildings), [buildings]);
  const [outlines, setOutlines] = useState(true);
  const [hover, setHover] = useState<string | null>(null);
  // what each building is, the report's buildings map's classification
  const customers = useMemo(() => customersOf(result?.buildings ?? [], study.blocks.block4), [result, study.blocks.block4]);
  const counts = useMemo(() => kindCounts(homes, customers), [homes, customers]);
  // F5: the households in bands of their chance at the offer, beside the card's connected
  // households, the median draw; that figure counts something else while everyone connects
  // or a connection share is set, and the line is left out
  const bands = useMemo(() => chanceBands(homes, customers, rows), [homes, customers, rows]);
  const median = result && !result.everyone_connects && !result.connection_override ? result.connected_households.value : null;

  const layers = useMemo(
    () => [
      ...siteLayer(study.site?.geometry ?? null),
      ...(buildings
        ? [
            new GeoJsonLayer({
              id: "demand-buildings",
              data: buildings,
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Props;
                const k = kindOf(p, homes, customers);
                const row = rows.get(String(p.id));
                if (k === "household" && row) return [...ramp(row.connection_probability), 240] as [number, number, number, number];
                const fill = k === "household" || k === "institution" || k === "productive" ? CUSTOMER[k].fill : OTHER[k].fill;
                return [...fill, 230] as [number, number, number, number];
              },
              getLineColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Props;
                if (pinned[String(p.id)]) return [...OI.vermillion, 255] as [number, number, number, number];
                const h = hoverLine(p, hover, homes);
                if (h) return h.color;
                const k = kindOf(p, homes, customers);
                const line = k === "household" || k === "institution" || k === "productive" ? undefined : OTHER[k].line;
                return line ?? ([60, 60, 60, 60] as [number, number, number, number]);
              },
              getLineWidth: (f: GeoJSON.Feature) => {
                const p = f.properties as Props;
                if (pinned[String(p.id)]) return 3;
                return hoverLine(p, hover, homes)?.width ?? 0.5;
              },
              lineWidthUnits: "pixels",
              pickable: true,
              autoHighlight: true,
              highlightColor: [230, 159, 0, 120],
              onHover: (info: PickingInfo) => {
                const h = homeOf((info.object as GeoJSON.Feature | undefined)?.properties as Props | undefined);
                setHover(h || null);
              },
              onClick: (info: PickingInfo) => {
                const id = String(((info.object as GeoJSON.Feature | undefined)?.properties as Props)?.id ?? "");
                if (!id || !rows.has(id)) return;
                // held for the top bar's one run: a home pinned or unpinned
                const target = !pinned[id];
                if (target === Boolean(ranPinned[id])) return study.unstage(`${PIN_CHANGE}${id}`);
                study.stage({
                  id: `${PIN_CHANGE}${id}`,
                  label: target ? `Home ${id} pinned as connected` : `Home ${id} no longer pinned`,
                  page: "demand",
                  keys: ["run.pinned"],
                  value: target,
                  apply: (p) => {
                    const next = { ...((p.pinned ?? {}) as Record<string, boolean>) };
                    if (target) next[id] = true;
                    else delete next[id];
                    return { pinned: next };
                  },
                });
              },
              updateTriggers: {
                getFillColor: [rows, homes, customers],
                getLineColor: [JSON.stringify(pinned), hover, homes, customers],
                getLineWidth: [JSON.stringify(pinned), hover, homes],
              },
            }),
          ]
        : []),
      // each homestead of two or more buildings outlined (block 2's hull of its buildings,
      // 2 m out), green, or grey where the census calibration drops it
      ...(outlines && study.layers["block2/homesteads"]
        ? [
            new GeoJsonLayer({
              id: "demand-homesteads",
              data: study.layers["block2/homesteads"],
              filled: false,
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) =>
                (f.properties as Props).dropped
                  ? ([120, 120, 120, 170] as [number, number, number, number])
                  : String((f.properties as Props).homestead) === hover
                    ? ([...OI.ink, 255] as [number, number, number, number])
                    : ([...OI.green, 200] as [number, number, number, number]),
              getLineWidth: (f: GeoJSON.Feature) => (String((f.properties as Props).homestead) === hover ? 2.5 : 1.25),
              lineWidthUnits: "pixels",
              pickable: false,
              updateTriggers: { getLineColor: hover, getLineWidth: hover },
            }),
          ]
        : []),
    ],
    // study.rerun reads the latest run parameters
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [study.site, buildings, rows, homes, customers, JSON.stringify(pinned), study.stage, study.unstage, outlines, hover, study.layers["block2/homesteads"]],
  );

  // On The day and the year the map is the heat map of the demand step's download's squares, no
  // building drawn
  const heatOn = on("the-day-and-the-year");
  // the run's stored 100 m squares, every class in them, for the design year; a run
  // from before keeps the demand step's download's squares
  // the design year once the sizing's output is read; year 1 where the run gives none
  const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as { design_year?: number } | undefined;
  const b6Done = Boolean(
    study.status?.blocks.some((x) => ["block6", "block6_preview"].includes(x.block.split("@")[0]) && ["done", "cached"].includes(x.status)),
  );
  const surfaceYear = typeof b6?.design_year === "number" ? b6.design_year : study.status && (b6 || !b6Done) ? 1 : null;
  const surface = useDemandSurface(study.runId, bundle, heatOn ? surfaceYear : null, heatOn);
  const surfaceHeat = useMemo(() => surfaceCells(surface), [surface]);
  const heatState = useDemandDownload(study.runId, heatOn && surface !== null && surfaceHeat === null);
  // the design year's use a day, as Baseline gives it: the squares add up to it
  const designDay = useMemo((): DesignDay | null => {
    const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as { design_year?: number } | undefined;
    const row = result?.by_year?.find((y) => y.year === b6?.design_year);
    if (!row) return null;
    const kwhYear = (row.residential_kwh?.p50 ?? 0) + (row.public_kwh ?? 0);
    return kwhYear > 0 ? { year: row.year, kwhDay: kwhYear / 365 } : null;
  }, [study.blocks.block6, study.blocks.block6_preview, result]);
  const heat = useMemo(
    () => surfaceHeat ?? (heatState && "data" in heatState ? demandCells(heatState.data, bundle, designDay) : null),
    [surfaceHeat, heatState, bundle, designDay],
  );
  const heatMap = useMemo(() => [...siteLayer(study.site?.geometry ?? null), ...(heat ? heatLayers(heat) : [])], [study.site, heat]);

  useEffect(() => {
    // each home's chance of connecting is block 3's, at the offer and on both lenses: the run holds
    // it at no other tariff
    const offer = offerDrawn(study);
    if (heatOn) {
      setMap({
        layers: heatMap,
        showTiles: false,
        drawnAt: offer ? <DrawnAt drawn={offer} lens={null} held={["offer"]} /> : undefined,
        legend: <HeatLegend d={heat} state={heatState} />,
        hint: heat ? heatHint(heat.cellM) : null,
        tooltip: (info: PickingInfo) => (heat ? heatTooltip(info.object as DrawnCell | undefined, heat.cellM, heat.designYear) : null),
      });
      return;
    }
    if (facilitiesOn) {
      const loads = facilityLoads ?? [];
      setMap({
        layers: facilityMap,
        showTiles: false,
        hint: loads.length
          ? "Public facilities and their daily loads. Select a facility in the card to see its profile and sources."
          : facilities.length ? "Public facilities within the site outline." : "No public facilities are mapped within the site outline.",
        legend: facilities.length || loads.length ? (
          <>
            {facilities.length > 0 && (
              <Legend title="Public facilities" items={[
                ["Public facility", hex(PUBLIC_FACILITY_COLOUR), "dot"],
                ...(facilities.some((f) => f.critical) ? [["Facility with critical services", hex(CRITICAL_FACILITY_COLOUR), "dot"] as [string, string, "dot"]] : []),
              ]} />
            )}
            {loads.length > 0 && <PublicFacilityLegend rows={loads} />}
          </>
        ) : undefined,
        tooltip: (info: PickingInfo) => {
          const o = info.object as FacilityLoad | FacilityMarker | undefined;
          if (!o) return null;
          return "daily_kw" in o ? facilityTooltip(o) : facilityMapTip(o);
        },
      });
      return;
    }
    setMap({
      layers,
      showTiles: false,
      drawnAt: offer ? <DrawnAt drawn={offer} lens={null} held={["offer"]} /> : undefined,
      legend: (
        <ProbabilityLegend>
          <KindEntries
            n={counts.n}
            households={counts.households}
            classes={counts.classes}
            bands={counts.n.household > 0 ? <ChanceBands bands={bands} median={typeof median === "number" ? median : null} /> : undefined}
          />
          <OutlineSwitch on={outlines} set={setOutlines} />
        </ProbabilityLegend>
      ),
      hint: "Click a home to pin it as connected whatever the numbers say. Point at a building to see its homestead.",
      onLeave: () => setHover(null),
      tooltip: (info: PickingInfo) => {
        const p = (info.object as GeoJSON.Feature | undefined)?.properties as Props | undefined;
        if (!p) return null;
        const row = rows.get(String(p.id));
        const k = kindOf(p, homes, customers);
        if (k === "institution" || k === "productive") return customerText(k, p, row);
        if (k !== "household" || !row) return otherText(p, homes, rows);
        const home = homeLine(p, homes);
        return `${home ? `${home} · ` : ""}${row.households} household${row.households === 1 ? "" : "s"} · ${fmtShare(row.connection_probability)} chance of connecting · ${fmt(row.kwh_day)} kWh/day · click to ${pinned[row.id] ? "unpin" : "pin as connected"}`;
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layers, setMap, rows, homes, customers, counts, bands, median, outlines, heatOn, heatMap, heat, heatState, facilitiesOn, facilityMap, facilities, facilityLoads]);

  const head = <PageHead page="demand" n={4} title="Demand" question="Who connects, at what price, and how much will they use?" />;
  if (!demand) {
    return (
      <>
        {head}
        <BlockWait study={study} block="block3" what="Demand" />
      </>
    );
  }
  const mode = study.status?.run.params.mode ?? "cost_reflective";
  const householdRule = study.blocks.block2?.household_rule;
  return (
    <>
      {head}
      {/* The system sized for the whole community, on every sub-page while it is on */}
      <EveryoneNotice r={result} />
      {on("who-connects") && <ServeEveryone study={study} compact />}
      {on("public-and-critical-loads") && <InPlaceOpts study={study} ids={["all-public-facilities"]} compact />}
      {/* each group's count, connected households, kWh and appliances, no household listed and no
         download; the household record is no longer drawn */}
      {/* the household file only where the server serves it, the granular view */}
      {on("households-by-group") && <HouseholdsByType key={`${study.runId}/${bundle}`} runId={study.runId} bundle={bundle} granular={config.view === "granular"} />}
      {on("what-each-group-runs") && <GroupAppliances runId={study.runId} />}
      {on("price") &&
        demand.warnings.map((w) => (
          <Callout key={w}>{w}</Callout>
        ))}
      {on("the-day-and-the-year") && result && (
        <Headline
          tiles={
            <>
              <Tile label="households connect at the offer" v={result.connected_households} digits={0} />
              <Tile label="use per connection" v={result.kwh_per_connection_month} digits={1} />
              <Tile label="the offer's tariff" v={demand.offer.tariff_usd_per_kwh} digits={3} />
            </>
          }
        >
          {demandAnswer(demand, result, mode)}
        </Headline>
      )}
      {on("the-day-and-the-year") && irrigationPointsLine(study.blocks.block4) && (
        <p className="note" data-testid="irrigation-points">{irrigationPointsLine(study.blocks.block4)}</p>
      )}
      {on("price") && (
        <OfferEditor
          study={study}
          demand={demand}
          mode={mode}
          held={heldValue(study.pending, "demand.offer") as Offer | undefined}
          onRun={(offer) =>
            // held for the top bar's one run
            study.stage({
              id: "demand.offer",
              label: `The offer at USD ${offer.tariff_usd_per_kwh} a kWh`,
              page: "demand",
              keys: ["run.offer"],
              value: offer,
              apply: () => ({ offer }),
            })
          }
        />
      )}
      {on("uptake") && demand.income_feedback && <IncomeFeedbackTable comparison={demand.income_feedback} bundle={bundle} />}
      {on("price") && <WiringSensitivityLine study={study} s={result?.sensitivities?.wiring_extra_building} />}
      {/* how households are counted, with the rule to choose, is on Community's Homesteads and
         households (the method off Demand); Baseline keeps the count */}
      {on("baseline") && householdRule && (
        <p className="note" data-testid="rule-on-community">
          How households are counted, and the rule to choose, are on{" "}
          <button className="link" onClick={() => go("community", "homesteads-and-households")}>
            Community, Homesteads and households
          </button>
          .
        </p>
      )}
      {on("baseline") && <WealthScoreNote wealth={demand.wealth} />}
      {/* the Relative Wealth Index's credit beside the score that reads it; App draws it after the
         content on Demand's other sub-pages (rwiCredit.ts) */}
      {on("baseline") && demand.wealth?.source === "rwi" && <RwiLicence />}
      {!result ? (
        <div className="waiting">Computing the {bundle} bundle.</div>
      ) : !on("households-by-group") && !on("what-each-group-runs") ? (
        <BundleView demand={demand} r={result} runId={study.runId} pinnedCount={Object.keys(ranPinned).length} tab={tab} day={day} />
      ) : null}
      {facilitiesOn && <CriticalLoads rec={demand.critical} facilities={facilities} />}
      {on("electric-cooking") && <InPlaceOpts study={study} ids={["ecooking", "ecooking-takeup"]} onAll={() => go("options")} />}
      {on("electric-cooking") && <ElectricCooking rec={demand.ecooking} {...bundleCooking(result)} />}
      {on("in-full") && (
        <InFull>
          <AllOutputs title="Block 3's output in full" output="block3" data={demand} />
        </InFull>
      )}
    </>
  );
}

function OfferEditor({
  study,
  demand,
  mode,
  held,
  onRun,
}: {
  study: Study;
  demand: DemandResult;
  mode: string;
  // the offer held for the next run, which the fields show until it runs
  held?: Offer;
  onRun: (o: Offer) => void;
}) {
  const o = demand.offer;
  const shown = (): [string, string, string, string] =>
    held
      ? [String(held.tariff_usd_per_kwh), String(held.connection_fee_usd), String(held.instalment_months), String(held.wiring_usd)]
      : [String(o.tariff_usd_per_kwh.value ?? ""), String(o.connection_fee_usd.value ?? 0), String(o.instalment_months.value ?? 0), String(o.wiring_usd.value ?? 0)];
  const [tariff, setTariff] = useState(() => shown()[0]);
  const [fee, setFee] = useState(() => shown()[1]);
  const [months, setMonths] = useState(() => shown()[2]);
  const [wiring, setWiring] = useState(() => shown()[3]);
  useEffect(() => {
    const [t, f, m, w] = shown();
    setTariff(t);
    setFee(f);
    setMonths(m);
    setWiring(w);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [o, held]);
  const valid = Number(tariff) >= 0 && tariff !== "" && Number(fee) >= 0 && Number(months) >= 0 && Number(months) <= 60;
  const offer = (t: number, tag: "measured" | "user"): Offer => ({
    mode: "fixed",
    tariff_usd_per_kwh: t,
    connection_fee_usd: Number(fee),
    instalment_months: Math.round(Number(months)),
    wiring_usd: Number(wiring),
    tag,
  });
  // one run button: the fields hold their offer for the top bar's Run as they change, with no
  // button of their own; an offer the run already has is let go. At once, with no wait: a tariff
  // typed just before the reader leaves the tab counts
  useEffect(() => {
    if (!valid) return;
    {
      const next = offer(Number(tariff), "measured");
      const same = (a?: Pick<Offer, "tariff_usd_per_kwh" | "connection_fee_usd" | "instalment_months" | "wiring_usd">) =>
        !!a &&
        a.tariff_usd_per_kwh === next.tariff_usd_per_kwh &&
        a.connection_fee_usd === next.connection_fee_usd &&
        a.instalment_months === next.instalment_months &&
        a.wiring_usd === next.wiring_usd;
      const own = {
        tariff_usd_per_kwh: Number(o.tariff_usd_per_kwh.value ?? NaN),
        connection_fee_usd: Number(o.connection_fee_usd.value ?? 0),
        instalment_months: Number(o.instalment_months.value ?? 0),
        wiring_usd: Number(o.wiring_usd.value ?? 0),
      };
      if (same(own)) {
        if (held) study.unstage("demand.offer");
        return;
      }
      if (!same(held)) onRun(next);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tariff, fee, months, wiring, valid]);
  return (
    <Block
      title="The offer"
      how={
        <>
          <p>
            {mode === "cost_reflective"
              ? "Cost-reflective mode, the default: this offer is where the tool starts. The Business model page then moves the tariff until what the households who connect pay covers the cost of serving them. A change to the offer runs the demand step and every step after it again; the site's buildings and its context are reused as they are."
              : "Fixed-offer mode: the offer is the price, and the Business model page reports the gap at it. A change to the offer runs the demand step and every step after it again; the site's buildings and its context are reused as they are."}
          </p>
          {/* in the box, so the tab fits one screen */}
          {o.tariff_usd_per_kwh.note && <p>Where the tariff comes from: {o.tariff_usd_per_kwh.note}</p>}
        </>
      }
    >
      <div className="offer two-up">
        <span>
          Tariff, USD/kWh <TagChip tag={o.tariff_usd_per_kwh.tag} />
        </span>
        <input type="number" step="0.01" min={0} value={tariff} onChange={(e) => setTariff(e.target.value)} aria-label="tariff" />
        <span>
          Connection fee, USD <TagChip tag={o.connection_fee_usd.tag} />
        </span>
        <input type="number" step="5" min={0} value={fee} onChange={(e) => setFee(e.target.value)} aria-label="connection fee" />
        <span>
          Instalment months <TagChip tag={o.instalment_months.tag} />
        </span>
        <input type="number" min={0} max={60} value={months} onChange={(e) => setMonths(e.target.value)} aria-label="instalment months" />
        <span>
          House wiring, USD <TagChip tag={o.wiring_usd.tag} />
        </span>
        <input type="number" step="5" min={0} value={wiring} onChange={(e) => setWiring(e.target.value)} aria-label="house wiring" />
      </div>
      {householdLine(o) && (
        <div className="note" data-testid="instalment-household">
          {householdLine(o)}
        </div>
      )}
      {o.local?.label && (
        <div className="note" title={o.local.tariff_per_kwh?.note ?? o.local.status ?? undefined}>
          Tariff as set: {o.local.label}
        </div>
      )}
      {(o.sensitivities ?? []).map((x) => (
        <div key={x.name} className="note">
          Sensitivity: {x.name}, USD {x.tariff_usd_per_kwh}/kWh{" "}
          <button
            className="link"
            onClick={() => {
              setTariff(String(x.tariff_usd_per_kwh));
              onRun(offer(x.tariff_usd_per_kwh, "user"));
            }}
          >
            use this tariff
          </button>
        </div>
      ))}
      {/* one study, one offer: what the fields change, said once; no button of their own */}
      <p className="note" data-testid="offer-replaces">
        These fields set this study&apos;s offer, tagged M as the tariff and fee actually charged. A change replaces the offer; it is
        not a second scenario beside this one. To compare two offers, keep this run and open both on Portfolio, Compare two runs.
      </p>
    </Block>
  );
}

function BundleView({
  demand,
  r,
  runId,
  pinnedCount,
  tab,
  day = null,
}: {
  demand: DemandResult;
  r: BundleResult;
  runId: string | null;
  pinnedCount: number;
  tab: string;
  day?: DemandDay | null;
}) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const fee = r.affordability_fee;
  const tar = r.affordability_tariff;
  const levels = parseLevels(demand.parameters.blocks?.value);
  const prices = demand.offer.level_prices_usd_month;
  const years = r.by_year;
  // by class or by end use, one choice for the day and the years
  const [view, setView] = useState<View>("class");
  const split = day?.breakdown?.status === "available" ? day.breakdown : null;
  const yearsSplit = useDemandYears(runId, r.bundle, on("growth-over-the-years"));
  const yearsAvailable = yearsSplit?.status === "available" ? yearsSplit : null;
  return (
    <>
      <div className="tiles" data-testid="demand-kpis">
        {on("who-connects") && <Tile label="Connected households, year 3 on" v={r.connected_households} digits={0} />}
        {on("who-connects") && <Tile label="Connection share" v={r.connection_share} />}
        {on("uptake") && <Tile label="Use per connection" v={r.kwh_per_connection_month} digits={1} />}
        {on("baseline") && <Tile label="Households (residential)" v={r.households_residential} digits={0} grouped />}
        {on("baseline") && <Tile label="Excluded as served" v={demand.already_served} />}
        {on("public-and-critical-loads") && <Tile label={`Public facilities (${r.public_facilities})`} v={r.public_kwh_day} digits={1} />}
        {/* while the run has no figure, the reason sits in the tile's place, not a "not yet" tile
           and a note under it (Narrow at 420 px) */}
        {on("uptake") && (splitHas(demand.gender_split) ? (
          <Tile label="Female- and male-headed split" v={demand.gender_split} />
        ) : (
          <SplitWhy split={demand.gender_split} />
        ))}
        {on("who-connects") && <Tile label="Pinned as connected" value={pinnedCount} tag="user" />}
      </div>
      {on("uptake") && splitHas(demand.gender_split) && <SplitWhy split={demand.gender_split} />}
      {on("public-and-critical-loads") && (
        <Block
          title="Public buildings over the day"
          how={(demand.facility_loads ?? r.facility_loads)?.length ? "Each facility's average day and sources are stored with the run. Timing and daily energy have separate sources. A proxy schedule is a screening assumption, not a measured load." : "The P50 draw's average day of the public buildings, hour by hour, the same every year. Where the run's answer rebuilds each facility's own day, from its stored kWh a day and its archetype's hourly shape as block 3 builds the kind's day, each listed facility is its own area and each kind's other buildings one more; otherwise the day is stacked by kind. Their energies are placeholders until a public source is found."}
        >
          {(demand.facility_loads ?? r.facility_loads)?.length ? <PublicFacilityProfiles rows={(demand.facility_loads ?? r.facility_loads)!} aggregate={<PublicDay r={r} />} /> : <PublicBuildingsDay runId={runId} fallback={<PublicDay r={r} />} />}
        </Block>
      )}
      {/* each kind's kWh a day and its day, where its hourly shape comes from */}
      {on("public-and-critical-loads") && <PublicKinds runId={runId} />}
      {on("uptake") && (
      <Block
        title="Connection share against the fee and the tariff"
        how="Households decide on 200 draws of a willingness-to-pay model calibrated on AMDA's regional ARPU; the P50 line and the P10 to P90 band, the current offer marked. The tariff curve is the one the affordability loop reads."
      >
        <ShareCurves fee={fee} tar={tar} />
      </Block>
      )}
      {on("the-day-and-the-year") && (
      <Block
        title={split && view === "end_use" ? "The day, by end use" : r.daily_by_class_kw ? "The day, by customer class" : "The average day"}
        aside={split ? <ViewSwitch view={view} set={setView} /> : undefined}
        how="The P50 draw's average day in years 1 and 5, hour by hour, stacked by customer class: households at each service level, lightest the smallest, then each kind of public building in the colour it has on Public and critical loads, then electric cooking while it is on. Productive use comes last, as Supply serves it, its businesses and household entrepreneurs apart where the run stored them. By end use splits the households' load into lighting, appliances, cooling, refrigeration and water heating by the RAMP appliances' hours of use, an estimate, beside electric cooking, the public buildings and productive use whole; both views add up to the same day."
      >
        {split && view === "end_use" ? <DayByEndUse b={split} /> : <DayByClass r={r} day={day} />}
        {split && view === "end_use" && <EndUseNote est={split.end_use_estimate} />}
      </Block>
      )}
      {on("growth-over-the-years") && (
      <Block
        title={yearsAvailable && view === "end_use" ? "Year by year, by end use" : "Year by year"}
        aside={yearsAvailable ? <ViewSwitch view={view} set={setView} /> : undefined}
        how={yearsAvailable
          ? "Each year's use in MWh at the median draw, before the safety margin, the sum of its 8,760 hours: stacked by class (households, electric cooking, public buildings, and productive use's businesses and household entrepreneurs), or by end use, the households' split an estimate from the RAMP appliances' hours of use. For the run's bundle it is the load Supply serves. Every year's figures, with the households connected and the peak with the reserve margin and losses and their P10 to P90 range, download as a CSV, and so does year 1 hour by hour."
          : "Each year's use in MWh, stacked by customer class: households at the P50 draw, then public buildings. Productive use is on its own page. Every year's figures, with the households connected and the peak with the reserve margin and losses and their P10 to P90 range, download as a CSV, and so does year 1 hour by hour."}
      >
        {yearsAvailable ? <YearsChart d={yearsAvailable} view={view} /> : <GrowthChart years={years} />}
        {yearsAvailable && view === "end_use" && <EndUseNote est={yearsAvailable.end_use_estimate} />}
        {yearsSplit?.status === "not_stored" && <NotSplit reason={yearsSplit.reason} testid="years-not-split" />}
        {yearsSplit?.status === "error" && (
          <p className="note" data-testid="years-not-split">
            Demand by class and end use did not load: {yearsSplit.reason}
          </p>
        )}
        {/* no "All twenty years in a table": the chart has its own CSV, and the table's other
           columns are in this file, not lost */}
        <YearsDownloads r={r} runId={runId} />
      </Block>
      )}


      {on("price") && (
      <Block
        title="Service levels"
        how="25 W is lights and phone charging (MTF tier 1). Households take the largest level their appliances use and their monthly budget covers. Each level's share is of the households connected in the run's median draw of demand, so the shares add up to 100%. Block prices follow the tariff."
      >
        <div className="tw">
          <table className="t">
            <thead>
              <tr>
                <th>Block</th>
                <th className="n">kWh a week</th>
                <th className="n">USD a month</th>
                {/* the denominator in the header: a share of what */}
                <th className="n" title="Each level's share of the households connected in the run's median draw of demand; the shares add up to 100%">Share of connected households</th>
              </tr>
            </thead>
            <tbody>
              {levels.map(([w, kwh], i) => {
                const share = r.level_shares?.[`${w} W`];
                return (
                  <tr key={w}>
                    <td>{w} W</td>
                    <td className="n">{fmt(kwh)}</td>
                    <td className="n">{prices[i] !== undefined ? fmt(prices[i], 2) : "–"}</td>
                    <td className="n">{share !== undefined ? fmtShare(share) : "–"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Block>
      )}
      {on("uptake") && (
      <Block title="MTF tiers, at the offer" how="Share of connected households by ESMAP Multi-Tier Framework tier, the P50 draw, at the offer. The curves above are not split by tier: the run keeps the tiers at the offer alone.">
        <Stack
          label="Households by electricity service tier"
          parts={Object.entries(r.mtf_tiers).map(([k, v], i) => ({
            label: k.replace("tier", "tier "),
            value: v,
            color: ["--oi-orange", "--oi-blue", "--oi-green", "--oi-purple", "--oi-vermillion"][i] ?? "--oi-grey",
          }))}
        />
      </Block>
      )}
      {on("who-connects") && (
      <div className="modes" style={{ alignItems: "center" }}>
        <button disabled title="a later milestone">
          Upload surveyed demand
        </button>
        <span className="note"><Num v={r.connected_households} digits={0} /> connected in the {r.bundle} bundle.</span>
      </div>
      )}
      {on("who-connects") && <WhoConnectsTable wc={demand.who_connects} />}
    </>
  );
}

function parseLevels(v: unknown): [number, number][] {
  const text = typeof v === "string" ? v : "";
  const out: [number, number][] = [];
  for (const m of text.matchAll(/\(([\d.]+),\s*([\d.]+)\)/g)) out.push([Number(m[1]), Number(m[2])]);
  return out.length
    ? out
    : [
        [25, 0.7],
        [50, 1.4],
        [100, 3.5],
        [200, 7],
        [500, 14],
      ];
}

/** All twenty years in a table, in a fold under the year chart: the chart's figures at the
 * P50 draw, their P10 to P90 bands on hover, and year 1 hour by hour as a CSV. */
/** Every year's figures as one CSV, the households connected, the household and public kWh and the
 * peak with the reserve margin and losses, each with its P10 to P90 range, and year 1 hour by
 * hour: what the twenty years' table held, as downloads. */
export function yearsCsv(r: BundleResult): string {
  const head = [
    "year",
    "connected_p50",
    "connected_p10",
    "connected_p90",
    "household_kwh_p50",
    "household_kwh_p10",
    "household_kwh_p90",
    "public_kwh",
    "peak_kw_p50",
    "peak_kw_p10",
    "peak_kw_p90",
  ];
  const rows = r.by_year.map((y) => [
    y.year,
    y.connected.p50,
    y.connected.p10,
    y.connected.p90,
    y.residential_kwh.p50,
    y.residential_kwh.p10,
    y.residential_kwh.p90,
    y.public_kwh,
    y.peak_kw_with_margin_and_losses.p50,
    y.peak_kw_with_margin_and_losses.p10,
    y.peak_kw_with_margin_and_losses.p90,
  ]);
  return [head, ...rows].map((row) => row.join(",")).join("\n") + "\n";
}

function YearsDownloads({ r, runId }: { r: BundleResult; runId: string | null }) {
  const href = `data:text/csv;charset=utf-8,${encodeURIComponent(yearsCsv(r))}`;
  return (
    <div className="row downloads" data-testid="years-downloads">
      <a href={href} download={`demand-every-year-${r.bundle}.csv`}>
        Every year, with the connected households and the peak (CSV)
      </a>
      {runId && (
        <a href={api.profileCsvUrl(runId, r.bundle, 1)} download>
          Year 1, hour by hour (CSV)
        </a>
      )}
    </div>
  );
}

/** Why the female- and male-headed split is on Price and uptake: one sentence, and a second while
 * the run has no figure for it. The demand design reports connection, service level and
 * willingness to pay by the sex of the household head, which the census gives with the household
 * library. */
export function splitHas(split: Value | undefined): boolean {
  return split?.status === "computed" && split.value !== null && split.value !== undefined;
}

export function SplitWhy({ split }: { split: Value | undefined }) {
  const has = splitHas(split);
  return (
    <p className="note split-why" data-testid="split-why">
      The female- and male-headed split shows whether households headed by women connect, choose a service level and would pay
      as households headed by men do.
      {!has && " It needs the census's record of who heads each household, so this run has no figure yet."}
    </p>
  );
}

/** The share connecting against the connection fee and against the tariff, both at once, side by
 * side ("show both charts at once, not behind a switch"); drawn with the chart kit, so each point
 * says its values on hover and each chart downloads as a CSV. Each is at most 200 px high, so
 * Uptake keeps one screen at 1440. */
export function ShareCurves({ fee, tar }: { fee: BundleResult["affordability_fee"]; tar: BundleResult["affordability_tariff"] }) {
  const pct = (v: number | null | undefined) => (typeof v === "number" ? Math.round(v * 1000) / 10 : null);
  const chart = (by: "fee" | "tariff", c: BundleResult["affordability_fee"]) => {
    const xs = c.x.map((v) => (by === "fee" ? fmt(v) : v.toFixed(2)));
    const at = by === "fee" ? `the offer's USD ${fmt(c.current_x)} fee` : `the offer's USD ${c.current_x.toFixed(3)} a kWh`;
    return (
      <div className="share-curves" data-testid={`share-by-${by}`}>
        <KitLineChart
          title={`Share connecting by ${by === "fee" ? "connection fee, USD" : "tariff, USD a kWh"}: ${fmtShare(c.current_share.p50)} at ${at}`}
          x={xs}
          xAt={c.x}
          series={[
            { label: "P50", values: c.share.map((b) => pct(b.p50)), color: "--oi-blue" },
            { label: "P10", values: c.share.map((b) => pct(b.p10)), color: "--oi-sky", dashed: true },
            { label: "P90", values: c.share.map((b) => pct(b.p90)), color: "--oi-sky", dashed: true },
          ]}
          unit="%"
          digits={1}
          // a share reads on 0 to 100%, as it did before the move to the kit
          yMax={100}
          height={130}
        />
      </div>
    );
  };
  return (
    <div className="share-curves-both" data-testid="share-against">
      {fee.x.length > 0 && chart("fee", fee)}
      {tar.x.length > 0 && chart("tariff", tar)}
    </div>
  );
}
