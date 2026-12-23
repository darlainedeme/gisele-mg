// Page 6, Site and resource (walkthrough s6, UX v2): where does the power house go, and
// how much sun does it get?

import { useMemo, useState } from "react";
import { GeoJsonLayer, TextLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { BarsH, Lines } from "../components/charts";
import { Num, fmt } from "../components/Num";
import { AllOutputs, Block, Callout, Headline, InFull, KV, PageHead, Parts, Tile } from "../components/ui";
import { bboxOf, siteLayer, type FlyTo } from "../map/MapView";
import type { PageProps } from "../App";
import type { RunParams, Tag } from "../types";
import { changedKeys, heldValue } from "../pending";
import { BlockWait, MoveBanner, at, num, powerHouse, str, usd, val, type Rec } from "./common";
import { OI, hex } from "./legends";
import { BiomassReading } from "./biomassReading";
import { HydroReading } from "./hydroReading";
import { HydroReaches, plain, reachLines, reachNumbers, reachSelectionReason } from "./hydroReaches";
import { OtherResources } from "./otherResources";
import { PvLayoutView } from "./PvLayout";
import { stateText, usePvSiting } from "../pvLayout";
import { panelsZoom, pvBounds, pvDrawable, pvDrawn, pvLayoutLayers, pvLayoutLegend, pvLayoutTip, pvPanels } from "../pvLayoutMap";
import { HOW_PV } from "../pvMark";
import { RanksHere } from "../ranksContext";
import { useNarrativeExtra } from "../narrativeExtra";
import { WindReading, windOf } from "./windReading";
import { Legend, SITE_POINTS, kindPoints, tooltip, usePageMap, type RGBA } from "./maps";

const MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

// the held changes' ids: one power house move, one set of hydro inputs, a run
const MOVE_CHANGE = "resource.power_house";
const HYDRO_CHANGE = "resource.hydro";

const reachColour = (p: { confirmed?: unknown; proposed?: unknown }) => p.confirmed ? OI.green : p.proposed ? OI.orange : OI.blue;

function reachView(site: GeoJSON.Geometry | null, reaches: GeoJSON.FeatureCollection | null): FlyTo | null {
  const selected = reaches?.features.find((f) => f.properties?.confirmed) ?? reaches?.features.find((f) => f.properties?.proposed);
  if (!site || !selected) return null;
  const outline = bboxOf(site);
  const reach = bboxOf(selected.geometry);
  if (!outline || !reach) return null;
  const bounds: NonNullable<FlyTo["bounds"]> = [
    Math.min(outline[0], reach[0]), Math.min(outline[1], reach[1]), Math.max(outline[2], reach[2]), Math.max(outline[3], reach[3]),
  ];
  return { key: `water:${bounds.join(",")}`, bounds, lon: 0, lat: 0, zoom: 0 };
}

export function ResourcePage({ study, setMap , tab }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const b = study.blocks.block5 as Rec | undefined;
  // which plot the power house goes on: block 5's light pick step, so a move re-runs it and block 7
  // onward while the plot analysis stays cached; a run saved before the step keeps its original
  // plot
  const ph = powerHouse(study);
  const pk = ph.fromPick ? (study.blocks.block5_pick as Rec | undefined) : undefined;
  const L = study.layers;
  const [moving, setMoving] = useState(false);
  // the plots and the cells left out share the plot finder's map
  const showPlots = on("power-house-and-plots") || on("cells-left-out");
  const movingPlot = showPlots && moving;
  const water = on("water");
  // PV layout: the PV job's stored result, read while the tab is open, as the tab read it before;
  // its fitted plots, fences, panel tables and lines drawn on this map
  const pvTab = on("pv-layout");
  const pvRead = usePvSiting(pvTab ? study.runId : null);
  // the second wording on PV layout, only while PV siting is off: this tab mounts PvLayoutView
  // itself, so the sentence's gate is passed here and the first wording once the plots are shown
  useNarrativeExtra(
    "resource/pv-layout",
    !pvTab ? null : pvRead.pv?.status === "off" ? { siting_off: "" } : stateText(pvRead.pv, pvRead.error) === null ? { siting_on: "" } : null,
  );
  const pvPlots = useMemo(
    () => {
      const d = pvTab && stateText(pvRead.pv, pvRead.error) === null ? pvDrawn(pvRead.pv) : [];
      return pvDrawable(d) ? d : [];
    },
    [pvTab, pvRead.pv, pvRead.error],
  );
  // each panel over its table once the map is close enough for a panel to be a few pixels wide, cut
  // from the stored tables once per result
  const pvPanelList = useMemo(() => pvPanels(pvPlots), [pvPlots]);
  const pvPanelsFrom = useMemo(() => panelsZoom(pvPlots, pvPanelList), [pvPlots, pvPanelList]);
  const [mapZoom, setMapZoom] = useState<number | null>(null);
  const panelsOn = pvPanelsFrom !== null && mapZoom !== null && mapZoom >= pvPanelsFrom;
  const pvFocus = useMemo((): FlyTo | null => {
    const bb = pvBounds(pvPlots);
    return bb ? { key: `pv:${bb.join(",")}`, bounds: bb, lon: 0, lat: 0, zoom: 0, maxZoom: 17 } : null;
  }, [pvPlots]);
  const params = study.status?.run.params;
  // a move of the power house, held for the top bar's one run
  const movePowerHouse = (label: string, change: Partial<RunParams>) =>
    study.stage({ id: MOVE_CHANGE, label, page: "resource", keys: ["run.root_point", "run.plot_rank"], value: change, apply: () => change });
  const pickedRank = ph.rank;
  // E6: the reach the pointer is on, on the map or in the table, highlighted in both
  const [reachOn, setReachOn] = useState<number | null>(null);
  const reaches = useMemo(() => water ? reachLines(b) : null, [water, b]);
  const reachLabels = useMemo(() => reaches?.features.length ? reachNumbers(b) : [], [reaches, b]);
  const focus = useMemo(() => reachView(study.site?.geometry ?? null, reaches), [study.site, reaches]);
  const layers = useMemo(
    () => [
      ...siteLayer(study.site?.geometry ?? null),
      ...(showPlots && L["block5/plots"]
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
      ...(showPlots ? kindPoints("points", L[ph.points] ?? L["block5/points"], SITE_POINTS) : []),
      ...(reaches?.features.length
        ? [
            new GeoJsonLayer({
              id: "hydro-reaches",
              data: reaches,
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Rec;
                return [...reachColour(p), p.confirmed || p.proposed || p.outcome === "admitted" ? 250 : 145] as RGBA;
              },
              getLineWidth: (f: GeoJSON.Feature) => {
                const p = f.properties as Rec;
                return p.confirmed || p.proposed || p.reach_id === reachOn ? 6 : 3;
              },
              lineWidthUnits: "pixels",
              updateTriggers: { getLineWidth: reachOn },
              // hovering a line highlights its row; clicking it brings its row into view
              pickable: true,
              onHover: (info: { object?: GeoJSON.Feature }) => setReachOn(info.object ? Number((info.object.properties as Rec).reach_id) : null),
              onClick: (info: { object?: GeoJSON.Feature }) => {
                if (!info.object) return;
                const id = Number((info.object.properties as Rec).reach_id);
                setReachOn(id);
                document.querySelector(`tr[data-reach="${id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
              },
            }),
            // each numbered reach's number at its line's midpoint
            ...(reachLabels.length > 0
              ? [
                  new TextLayer({
                    id: "hydro-reach-numbers",
                    data: reachLabels,
                    getPosition: (d: { position: [number, number] }) => d.position,
                    getText: (d: { rank: number }) => String(d.rank),
                    getSize: 13,
                    getColor: [255, 255, 255],
                    background: true,
                    getBackgroundColor: (d: { proposed: boolean; confirmed: boolean }) => [...reachColour(d), 240] as RGBA,
                    backgroundPadding: [4, 2],
                  }),
                ]
              : []),
          ]
        : []),
      ...pvLayoutLayers(pvPlots, pvPanelList, panelsOn),
    ],
    [study.site, L, pickedRank, ph.points, showPlots, reaches, reachLabels, reachOn, pvPlots, pvPanelList, panelsOn],
  );
  const legend = useMemo(
    () => showPlots ? (
      <Legend
        title="Siting"
        items={[
          ["the chosen plot", hex(OI.green)],
          ["other candidate plots", "rgba(0,158,115,0.3)"],
          ["the power house, on the chosen plot", hex(OI.ink), "dot"],
          ["the load centre", hex(OI.sky), "dot"],
        ]}
      />
    ) : pvPlots.length ? (
      <Legend title="PV layout" items={pvLayoutLegend(pvPlots)} />
    ) : reaches?.features.length ? (
      <Legend title="River reaches" items={[
        ["Estimated intake to power house", hex(OI.blue), "line"],
        ...(reaches.features.some((f) => f.properties?.confirmed) ? [["Reach selected for the study", hex(OI.green), "line"] as [string, string, "line"]] : []),
        ...(reaches.features.some((f) => f.properties?.proposed) ? [["Suggested reach", hex(OI.orange), "line"] as [string, string, "line"]] : []),
      ]} />
    ) : undefined,
    [showPlots, reaches, pvPlots],
  );
  const hint = movingPlot ? "Click the map to place the power house. Press Run to apply the change."
    : showPlots && L["block5/plots"]?.features.length ? "The filled plot is the one selected for the power house."
    : reaches?.features.length ? "Each line connects an estimated intake and power house."
    : pvPlots.length && panelsOn ? "The 1st plot is built; the dashed ones are its fallbacks. Each table shows its panels; point at one for its size and rating."
    : pvPlots.length && pvPanelList.length ? "The 1st plot is built; the dashed ones are its fallbacks. Point at a plot, fence, table or line for what it is; zoom in on a table for its panels."
    : pvPlots.length ? "The 1st plot is built; the dashed ones are its fallbacks. Point at a plot, fence, table or line for what it is."
    : null;
  const selection = water ? reachSelectionReason(b) : null;
  usePageMap(
    setMap,
    layers,
    hint,
    legend,
    {
      drawMode: movingPlot ? "point" : "none",
      flyTo: focus ?? pvFocus,
      // the zoom after each move, while there are panels to show
      onView: pvPanelList.length ? (_box: [number, number, number, number], zoom: number) => setMapZoom(zoom) : undefined,
      tooltip: water ? (info: PickingInfo) => {
        const p = (info.object as GeoJSON.Feature | undefined)?.properties;
        if (!p) return null;
        return `Reach ${p.number}${p.confirmed ? ", selected for the study" : p.proposed ? ", suggested" : ""}`;
      } : pvPlots.length ? (info: PickingInfo) =>
        pvLayoutTip(pvPlots, info.layer?.id ?? "", (info.object as GeoJSON.Feature | undefined)?.properties as Rec | undefined) ??
        (info.layer?.id === "pv-ranks" ? null : tooltip(info))
      : tooltip,
      onPoint: (p: [number, number]) => {
        setMoving(false);
        movePowerHouse(`The power house at ${p[1].toFixed(5)}, ${p[0].toFixed(5)}`, { root_point: p, plot_rank: null });
      },
    },
  );
  const head = <PageHead page="resource" n={6} title="Site and resource" question="Where does the power house go, and how much sun does it get?" />;
  if (!b) {
    return (
      <>
        {head}
        <BlockWait study={study} block="block5" what="Siting" />
      </>
    );
  }
  const res = (at(b, "resource") ?? {}) as Rec;
  const monthly = (at(res, "monthly_kwh_per_kwp") ?? []) as number[];
  const monthlyLt = (at(res, "monthly_kwh_per_kwp_longterm") ?? []) as number[];
  const cands = (at(b, "candidates") ?? []) as Rec[];
  const excluded = (at(b, "grid", "excluded_by") ?? {}) as Record<string, number>;
  // every rule a cell fails, whatever the order, and the cells a rule alone keeps out; a run saved
  // before block5/11 has the first rule only
  const fails = at(b, "grid", "fails_by") as Record<string, number> | undefined;
  const only = (at(b, "grid", "fails_only_by") ?? {}) as Record<string, number>;
  // the site inside a protected area (block 1's flag)
  const inside = ((at(study.blocks.block1, "flags") ?? []) as Rec[]).find((f) => f.key === "inside_protected_area");
  const insideText =
    inside === undefined
      ? null
      : inside.state === "yes"
        ? ((inside.evidence ?? []) as string[]).join("; ")
        : inside.state === "no"
          ? "none: no part of the site lies in one"
          : "not assessed";
  const warnings = (at(b, "warnings") ?? []) as string[];
  const chosenRank = pickedRank;
  const { plot, root, land } = ph;
  const move = params?.power_house_move as Rec | null | undefined;
  // the plot-PV loop's pass: which search found the plot and how much land is short
  const fit = at(b, "fit") as Rec | null | undefined;
  // a road is a cost, not a bar: the plot's edge to the nearest mapped road within 5 km, priced by
  // block 8 as an access track; the 300 m rule only as its sensitivity
  const roadRule = at(b, "parameters", "road_exclusion", "value") === true;
  const b8 = study.blocks.block8 as Rec | undefined;
  const track = ((at(b8, "capex_lines") ?? []) as Rec[]).find((x) => x.line === "access_track");
  const unpriced = ((at(b8, "notes") ?? []) as string[]).find((x) => x.startsWith("access track not priced: "));
  const plotRoad = (c: unknown): string => {
    const m = num(c, "access_road_m");
    if (m !== null) return fmt(m);
    if (at(c, "access_note") != null) return "none within 5 km";
    const saved = num(c, "components", "road_m");
    return saved !== null ? fmt(saved) : "–";
  };
  const accessText = (() => {
    const m = num(plot, "access_road_m");
    const where =
      m !== null
        ? `${fmt(m)} m from the nearest mapped road`
        : String(at(plot, "access_note") ?? `${plotRoad(plot)} m from a road (a run saved before access was priced)`);
    if (track) return `${where}; an access track of ${fmt(Number(track.quantity), 2)} km, ${usd(Number(at(track, "amount_usd", "value")), 0)}`;
    if (unpriced) return `${where}; ${unpriced.slice("access track not priced: ".length)}`;
    return where;
  })();
  return (
    <>
      {head}
      {on("power-house-and-plots") && (warnings.map((w) => (
        <Callout key={w}>{plain(w)}</Callout>
      )))}
      {on("power-house-and-plots") && (
      <MoveBanner study={study} />
      )}
      {on("power-house-and-plots") && inside?.state === "yes" && (
        <Callout>
          The site lies inside a protected area: {insideText}. Block 5 places no plot in one, and a mini-grid here needs the area&apos;s
          management to agree.
        </Callout>
      )}
      {on("power-house-and-plots") && (move && (
        <Callout>
          The power house moved from plot {String(move.from_plot_rank)} to block 7&apos;s recommended plot {String(move.to_plot_rank)}: an LV
          network from it costs {usd(Number(move.to_lifetime_usd), 0)} over its life against {usd(Number(move.from_lifetime_usd), 0)}.
        </Callout>
      ))}
      {on("power-house-and-plots") && fit && (
        <Callout>
          {String(at(fit, "text") ?? "")}
        </Callout>
      )}
      {on("power-house-and-plots") && (
        <Headline
          tiles={
            <>
              <Tile label="PV yield a year, typical year" v={val(res, "annual_kwh_per_kwp")} digits={0} />
              <Tile label="first guess of the PV size" v={val(b, "kwp_first_guess")} digits={1} />
              <Tile label="plot area needed" v={val(b, "required_area_m2")} digits={0} />
              {/* the candidate plots' tile, since their sub-page joined the power house's */}
              <Tile label="Suitable share of the site" value={num(b, "grid", "suitable_share")} unit="share" tag="proxy" />
            </>
          }
        >
          {plot
            ? `The power house goes on a ${fmt(num(plot, "area_m2") ?? 0)} m² plot of ${String(at(plot, "landcover") ?? "open land")}, ${fmt(
                (num(plot, "components", "load_km") ?? 0) * 1000,
              )} m from the load centre, ${
                num(plot, "access_road_m") !== null
                  ? `${fmt(num(plot, "access_road_m") ?? 0)} m from the nearest mapped road${track ? `, an access track of ${usd(Number(at(track, "amount_usd", "value")), 0)}` : ""}`
                  : at(plot, "access_note") != null
                    ? "with no mapped road within 5 km"
                    : `${fmt(num(plot, "components", "road_m") ?? 0)} m from a road`
              }.`
            : ph.how === HOW_PV
              ? "The power house stands on the PV siting's 1st plot, fitted on mapped open land, off the plot finder's plots: see PV layout."
              : `The power house goes where ${String(str(root, "source") ?? "the user placed it")}, off the plot finder's plots.`}
        </Headline>
      )}
      <div className="tiles">
        {on("sun") && <Tile label="PV yield, typical year" v={val(res, "annual_kwh_per_kwp")} digits={0} />}
        {on("sun") && <Tile label="PV yield, long-term" v={val(res, "annual_kwh_per_kwp_longterm")} digits={0} />}
        {on("sun") && <Tile label="Capacity factor" value={num(res, "capacity_factor")} unit="share" tag={(str(res, "tag") ?? "proxy") as Tag} />}
      </div>
      {on("sun") && (monthly.length === 12 && (
        <Block title="The sun by month" how="PVGIS SARAH-3, 1 kWp at the site's optimal tilt: the typical year the sizing uses and the long-term average beside it.">
          <Lines
            series={[
              { label: "typical year", values: monthly, color: "--oi-orange" },
              ...(monthlyLt.length === 12 ? [{ label: "long-term", values: monthlyLt, color: "--ink-3", dashed: true }] : []),
            ]}
            xLabels={MONTHS.map((m, i) => ({ at: i, text: m }))}
            yLabel="kWh per kWp"
          />
        </Block>
      ))}
      {on("power-house-and-plots") && (
      <Block
        title="The power house"
        how={
          roadRule
            ? "A plot finder on a grid of cells over the site: out go water, roads, steep ground, land cover that cannot host panels, cells too near homes or more than 300 m from a road (the road rule's sensitivity); the rest are scored by distance to the load, to a road and to anchors, slope and cover."
            : "A plot finder on a grid of cells over the site: out go water, roads, steep ground, land cover that cannot host panels and cells too near homes; the rest are scored by distance to the load and to anchors, slope and cover. A road is a cost, not a bar: the plot's distance to the nearest mapped road is priced as an access track."
        }
      >
        <KV
          rows={[
            ["Where", `${String(str(root, "source") ?? "–")} (${fmt(num(root, "lat") ?? 0, 5)}, ${fmt(num(root, "lon") ?? 0, 5)})`],
            ["Land cover of the plot", String(at(land, "landcover") ?? "–")],
            ...(insideText !== null ? [["Inside a protected area", insideText] as [string, string]] : []),
            ...(plot ? [["Access", accessText] as [string, string]] : []),
            // each overlap's source by what it is, not its name ("(Overture land use)")
            ["Overlaps", ((at(land, "overlaps") ?? []) as string[]).map((o) => o.replace(/\(Overture land use\)/g, "(land use from the open map data)")).join("; ") || (land ? "none" : "–")],
            ["Inside a settlement", <Num v={val(land, "inside_settlement")} />],
            ["Tenure", String(at(land, "tenure") ?? str(pk, "note") ?? "–")],
            ...(ph.how === "saved_before_the_pick_step"
              ? [["Saved", "before block 5's pick step: this run keeps its original plot, never re-picked"] as [string, string]]
              : []),
          ]}
        />
        <div className="row">
          <button className={moving ? "on" : ""} onClick={() => setMoving((m) => !m)}>
            {moving ? "Click the map…" : "Move the power house"}
          </button>
          {cands.slice(1, 4).map((c) => (
            <button key={String(c.rank)} onClick={() => movePowerHouse(`The power house on plot ${String(c.rank)}`, { plot_rank: Number(c.rank), root_point: null })}>
              Use plot {String(c.rank)}
            </button>
          ))}
          {(params?.root_point || params?.plot_rank) && (
            <button className="link" onClick={() => movePowerHouse("The power house back on the finder's choice", { root_point: null, plot_rank: null })}>
              back to the finder's choice
            </button>
          )}
        </div>
        <div className="note">A move is counted on the Run button at the top, whose list says what it re-runs; the rest comes from the cache.</div>
      </Block>
      )}
      {on("power-house-and-plots") && (cands.length > 0 && (
        <Block title="Candidate plots" how="The five best plots by score, lower is better, with their distance to the load centre, their edge's distance to the nearest mapped road within 5 km (priced as an access track), their slope and land cover.">
          <div className="tw">
            <table className="t">
              <thead>
                <tr>
                  <th>Plot</th>
                  <th className="n">Score</th>
                  <th className="n">m²</th>
                  <th className="n">Load m</th>
                  <th className="n">Road m</th>
                  <th className="n">Slope %</th>
                </tr>
              </thead>
              <tbody>
                {cands.map((c) => (
                  <tr key={String(c.rank)} className={Number(c.rank) === chosenRank ? "hi" : undefined}>
                    <td>
                      {String(c.rank)}
                      <div className="note">{String(c.landcover)}</div>
                    </td>
                    <td className="n">{fmt(Number(c.score), 3)}</td>
                    <td className="n">{fmt(Number(c.area_m2))}</td>
                    <td className="n">{fmt(Number(at(c, "components", "load_km") ?? 0) * 1000)}</td>
                    <td className="n">{plotRoad(c)}</td>
                    <td className="n">{fmt(Number(at(c, "components", "slope_pct") ?? 0), 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Block>
      ))}
      {/* the cells left out on their own sub-page */}
      {on("cells-left-out") && Object.keys(excluded).length === 0 && (
        <p className="note" data-testid="cells-left-out-none">The plot finder left no cell out on this run.</p>
      )}
      {on("cells-left-out") && (Object.keys(excluded).length > 0 && (
        <Block title="Why cells were left out" how="The plot finder's cells over the site, each counted once, by the first rule that excludes it.">
          <BarsH
            rows={Object.entries(excluded)
              .sort((a, x) => x[1] - a[1])
              .map(([k, v]) => ({ label: k, value: v, color: "var(--ink-3)" }))}
            total={Number(at(b, "grid", "cells") ?? 0)}
          />
          {/* the first rule's counts are the bars above: the table adds only what a cell
              fails in all and the rule alone keeps out */}
          {fails && (
            <div className="tw" data-testid="fails-by">
              <table className="t">
                <thead>
                  <tr>
                    <th>Rule</th>
                    <th className="n">Fails it</th>
                    <th className="n">Fails it alone</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(fails)
                    .sort((a, x) => x[1] - a[1])
                    .map(([k, v]) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td className="n">{fmt(v)}</td>
                        <td className="n">{fmt(only[k] ?? 0)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
              <div className="note">
                A cell can fail several rules. &quot;Fails it&quot; counts every cell that fails the rule, whatever else it fails; &quot;alone&quot; counts
                the cells that rule by itself keeps out, which dropping it would free.
              </div>
            </div>
          )}
        </Block>
      ))}
      {/* what each switch reads and sizes, and whether it was on for this run; block 5's stored
         flags stay in In full */}
      {on("wind") && <OtherResources b5={b} params={params as Rec | undefined} only="Wind" />}
      {on("wind") && <WindReading b5={b} />}
      {/* the ranks after the content where the run holds no wind reading (ranksContext.tsx) */}
      {on("wind") && !windOf(b) && <RanksHere />}
      {on("biomass") && <OtherResources b5={b} params={params as Rec | undefined} only="Biomass" />}
      {on("biomass") && <BiomassReading b5={b} />}
      {on("residues-by-season") && <BiomassReading b5={b} season />}
      {selection && <p className="note" data-testid="hydro-selection-reason">{selection}</p>}
      {on("water") && <OtherResources b5={b} params={params as Rec | undefined} only="Hydro" />}
      {/* the ranks on Water says why it places nothing: river reaches are not worked out
         country-wide, so there is no reference set to place this site in */}
      {on("water") && (
        <p className="note" data-testid="water-no-rank">
          No comparison with other places: river reaches are not worked out for the whole country, so this site&apos;s water is not
          ranked against its district, province or country.
        </p>
      )}
      {on("water") && (
        // the streams and the river reaches, one at a time, each table in its own box
        <Parts
          label="Parts of the water reading"
          parts={[
            {
              id: "reaches",
              title: "River reaches",
              body: (
            <HydroReaches
              b5={b}
              // the run's parameters with the hydro change held so far, so a second action builds
              // on the first
              params={{ ...params, ...((heldValue(study.pending, HYDRO_CHANGE) ?? {}) as Partial<RunParams>) }}
              onRerun={
                study.site
                  ? (c) =>
                      study.stage({
                        id: HYDRO_CHANGE,
                        label: "The hydro reach and its flow",
                        page: "resource",
                        keys: changedKeys(params?.assumptions, c.assumptions as Record<string, unknown> | undefined),
                        value: c,
                        apply: () => c,
                      })
                  : undefined
              }
              highlight={reachOn}
              onHover={setReachOn}
            />
              ),
            },
            { id: "streams", title: "Streams near the site", body: <HydroReading b5={b} /> },
          ]}
        />
      )}
      {pvTab && <PvLayoutView pv={pvRead.pv} error={pvRead.error} />}
      {on("in-full") && (
        <InFull>
          <AllOutputs title="Block 5's output in full" output="block5" data={b} />
          {pk && <AllOutputs title="The pick in full" output="block5_pick" data={pk} />}
        </InFull>
      )}
    </>
  );
}
