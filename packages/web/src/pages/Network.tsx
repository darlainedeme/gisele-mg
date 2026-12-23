// Page 8, Network (walkthrough s8, UX v2): how do the wires reach every customer, and
// do they hold?

import { OnMap } from "../map/onMap";
import { useMemo, useState } from "react";
import { PathStyleExtension } from "@deck.gl/extensions";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { fmtShare } from "../components/Num";
import { PageHead } from "../components/ui";
import { NetworkResults } from "./NetworkResults";
import { siteLayer } from "../map/MapView";
import { useCutsDrawn } from "../drawnAt";
import type { PageProps } from "../App";
import { BlockWait, at, type Rec } from "./common";
import {
  OTHER,
  OtherEntries,
  REACH,
  ReachEntries,
  designOf,
  homeLine,
  homeOf,
  hoverLine,
  indexHomes,
  otherKind,
  otherText,
  reachCounts,
  reachKind,
} from "./homesteads";
import { DROP, feederColour, feederSwatch } from "./networkColours";
import { OI, hex } from "./legends";
import { Legend, points, usePageMap, type RGBA } from "./maps";
import { networkMapMode, NETWORK_MAP_HINTS, CHECK_COLOURS, feederCheck, feederEvidence, cableColour } from "./networkMap";
import { cableName, networkLineText } from "./networkDisplay";
import { motorLine } from "./networkChecks";
import { motorPoints, withReasons, type MotorKind } from "./networkFields";
import { useNetworkAlternatives, useNetworkMotors, useOptionRoute } from "./networkFieldsRead";

// the motors on Checks, coloured by their start check
const MOTOR: Record<MotorKind, { colour: typeof OI.blue; words: string }> = {
  fine: { colour: OI.blue, words: "Motor, its start passes or has a fix" },
  flagged: { colour: OI.vermillion, words: "Motor, its start is flagged" },
  unchecked: { colour: OI.grey, words: "Motor not on the design, not checked" },
};


export function NetworkPage(props: PageProps) {
  return <NetworkMapPage key={`${props.study.status?.run.run_id ?? "run"}/${props.tab}`} {...props} />;
}

function NetworkMapPage({ study, bundle, setMap, tab, go }: PageProps) {
  const b = study.blocks.block7 as Rec | undefined;
  const L = study.layers;
  const mode = networkMapMode(tab);
  const conductors = useMemo(() => [...new Set([...(L["block7/backbone"]?.features ?? []), ...(L["block7/mv_line"]?.features ?? [])].map((f) => String(f.properties?.conductor ?? "")))].filter(Boolean).sort(), [L]);
  // the design at the offer, or with what the loop cuts at the fixed point: the map opens at the
  // page's tariff, the offer, and its Drawn at chip switches
  const { cuts: showPruned, setCuts: setShowPruned, chip: drawnAt } = useCutsDrawn(study, "network");
  // the buildings under the network: connected or why not, each homestead outlined, and the
  // homestead under the pointer drawn together
  const demand = study.blocks.block3;
  const rows = useMemo(() => {
    const r = demand?.bundles[bundle] ?? Object.values(demand?.bundles ?? {})[0];
    return r?.buildings ?? [];
  }, [demand, bundle]);
  const byRow = useMemo(() => new Map(rows.map((r) => [r.id, r])), [rows]);
  const homes = useMemo(() => indexHomes(L["block2/buildings"]), [L]);
  const plan = useMemo(
    () => designOf(L["block7/drops"], L["block7/unreachable"], L["block7/not_connected"], rows),
    [L, rows],
  );
  const counts = useMemo(() => reachCounts(homes, plan), [homes, plan]);
  const [outlines, setOutlines] = useState(mode.outlines);
  const [showLV, setShowLV] = useState(mode.lv);
  const [showMV, setShowMV] = useState(mode.mv);
  const [showDrops, setShowDrops] = useState(mode.drops);
  const [hover, setHover] = useState<string | null>(null);
  // the motors where their businesses were recorded, on Checks, and the evaluated options with the
  // route of the one the reader picks, on LV or MV: read once each, view choices only
  const motorAnswer = useNetworkMotors(study.runId, study.lens, tab === "checks");
  const motorFc = useMemo(() => {
    const lines = withReasons(((at(b, "electrical", "motor_starting", "rows") ?? []) as Rec[]).map(motorLine), motorAnswer);
    return motorPoints(motorAnswer, lines);
  }, [b, motorAnswer]);
  const alternatives = useNetworkAlternatives(study.runId, study.lens, tab === "lv-or-mv");
  const [option, setOption] = useState<string | null>(null);
  const route = useOptionRoute(study.runId, study.lens, tab === "lv-or-mv" ? option : null);
  const layers = useMemo(
    () => [
      ...siteLayer(study.site?.geometry ?? null),
      ...(mode.buildings && L["block2/buildings"]
        ? [
            new GeoJsonLayer({
              id: "network-buildings",
              data: L["block2/buildings"],
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Rec;
                const k = reachKind(p, homes, plan);
                return [...(k ? REACH[k].fill : OTHER[otherKind(p, homes)].fill), k === "connected" ? 235 : 215] as RGBA;
              },
              getLineColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Rec;
                const h = hoverLine(p, hover, homes);
                if (h) return h.color;
                const line = reachKind(p, homes, plan) ? undefined : OTHER[otherKind(p, homes)].line;
                return line ?? ([60, 60, 60, 60] as RGBA);
              },
              getLineWidth: (f: GeoJSON.Feature) => hoverLine(f.properties as Rec, hover, homes)?.width ?? 0.5,
              lineWidthUnits: "pixels",
              pickable: true,
              autoHighlight: true,
              highlightColor: [230, 159, 0, 120],
              onHover: (info: PickingInfo) => setHover(homeOf((info.object as GeoJSON.Feature | undefined)?.properties as Rec | undefined) || null),
              updateTriggers: {
                getFillColor: [homes, plan],
                getLineColor: [hover, homes, plan],
                getLineWidth: [hover, homes],
              },
            }),
          ]
        : []),
      ...(outlines && L["block2/homesteads"]
        ? [
            new GeoJsonLayer({
              id: "network-homesteads",
              data: L["block2/homesteads"],
              filled: false,
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) =>
                (f.properties as Rec).dropped
                  ? ([120, 120, 120, 170] as RGBA)
                  : String((f.properties as Rec).homestead) === hover
                    ? ([...OI.ink, 255] as RGBA)
                    : ([...OI.green, 200] as RGBA),
              getLineWidth: (f: GeoJSON.Feature) => (String((f.properties as Rec).homestead) === hover ? 2.5 : 1.25),
              lineWidthUnits: "pixels",
              pickable: false,
              updateTriggers: { getLineColor: hover, getLineWidth: hover },
            }),
          ]
        : []),
      ...(showDrops && L["block7/drops"]
        ? [
            new GeoJsonLayer({
              id: "drops",
              data: L["block7/drops"],
              stroked: true,
              getLineColor: [...DROP, 200] as RGBA,
              getLineWidth: 1,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(showLV && L["block7/backbone"]
        ? [
            new GeoJsonLayer({
              id: "backbone",
              data: L["block7/backbone"],
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) => [...(mode.checks ? CHECK_COLOURS[feederCheck(f.properties?.feeder, b)] : mode.cable ? cableColour(f.properties?.conductor, conductors) : feederColour(Number(f.properties?.feeder ?? 0))), 240] as RGBA,
              updateTriggers: { getLineColor: [tab, b, conductors] },
              getLineWidth: 3,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(showMV && L["block7/mv_line"]
        ? [
            new GeoJsonLayer({
              id: "mv-line",
              data: L["block7/mv_line"],
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) => [...(mode.cable ? cableColour(f.properties?.conductor, conductors) : OI.ink), 230] as RGBA,
              updateTriggers: { getLineColor: [tab, conductors] },
              getLineWidth: 5,
              extensions: [new PathStyleExtension({ dash: true })],
              getDashArray: [4, 2],
              dashJustified: true,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(tab === "design" && showPruned && L["affordability/pruned"]
        ? [
            new GeoJsonLayer({
              id: "pruned",
              data: L["affordability/pruned"],
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) =>
                ((f.properties as Rec).change === "added" ? [...OI.green, 255] : [...OI.vermillion, 255]) as RGBA,
              getLineWidth: 4,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...points("transformers", L["block7/transformers"], OI.purple, 7),
      // what block 7 leaves out, marked where a building is too small to see
      ...(mode.excluded ? points("unreachable", L["block7/unreachable"], REACH.beyond.fill, 5) : []),
      ...(mode.excluded ? points("not-connected", L["block7/not_connected"], REACH.beyond.fill, 5) : []),
      ...(tab === "lv-or-mv" && route
        ? [
            new GeoJsonLayer({
              id: "option-route",
              data: route,
              stroked: true,
              getLineColor: [...OI.orange, 255] as RGBA,
              getLineWidth: 3,
              extensions: [new PathStyleExtension({ dash: true })],
              getDashArray: [3, 2],
              dashJustified: true,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...points("power-house", L["block7/power_house"], OI.ink, 8),
      ...(tab === "checks" && motorFc
        ? [
            new GeoJsonLayer({
              id: "motors",
              data: motorFc,
              pointType: "circle",
              filled: true,
              stroked: true,
              getPointRadius: 6,
              pointRadiusUnits: "pixels",
              getFillColor: (f: GeoJSON.Feature) => [...MOTOR[(f.properties as { kind: MotorKind }).kind].colour, 235] as RGBA,
              getLineColor: [255, 253, 249, 255],
              getLineWidth: 1.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
    ],
    [study.site, L, showPruned, homes, plan, outlines, hover, showLV, showMV, showDrops, tab, b, conductors, route, motorFc],
  );
  // the feeders the map draws, each in its colour in the legend's swatch
  const drawn = useMemo(
    () => (L["block7/backbone"]?.features ?? []).map((f) => Number((f.properties as Rec).feeder ?? 0)),
    [L],
  );
  const legend = useMemo(
    () => (
      <Legend
        title="Network"
        items={[
          ...(mode.cable && (showLV || showMV) ? conductors.map((c) => [cableName(c), hex(cableColour(c, conductors)), "line"] as [string, string, "line"]) : []),
          ...(showLV && !mode.cable ? mode.checks ? [
            ["Within the country voltage limit", hex(CHECK_COLOURS.pass), "line"],
            ["Above the country voltage limit", hex(CHECK_COLOURS.over), "line"],
            ["Voltage check not recorded", hex(CHECK_COLOURS.unknown), "line"],
          ] as [string, string, "line"][] : [["Low-voltage feeders, solid, one colour each", feederSwatch(drawn), "line"] as [string, string, "line"]] : []),
          ...(showDrops && L["block7/drops"] ? [["Service drops", hex(DROP), "line"] as [string, string, "line"]] : []),
          ...(showMV && !mode.cable && L["block7/mv_line"] ? [["Medium-voltage line, thick dashed", hex(OI.ink), "dash"] as [string, string, "dash"]] : []),
          ...(L["block7/transformers"] ? [["Pole transformers", hex(OI.purple), "dot"] as [string, string, "dot"]] : []),
          ["the power house", hex(OI.ink), "dot"],
          ...((tab === "checks" && motorFc
            ? (Object.keys(MOTOR) as MotorKind[])
                .filter((k) => motorFc.features.some((f) => (f.properties as { kind: MotorKind }).kind === k))
                .map((k) => [MOTOR[k].words, hex(MOTOR[k].colour), "dot"])
            : []) as [string, string, "dot"][]),
          ...((tab === "lv-or-mv" && route ? [["The option you picked, dashed", hex(OI.orange), "dash"]] : []) as [string, string, "dash"][]),
          ...((tab === "design" && showPruned && L["affordability/pruned"]
            ? [
                ["removed at the adjusted tariff", hex(OI.vermillion), "line"],
                ["added at the adjusted tariff", hex(OI.green), "line"],
              ]
            : []) as [string, string, "line"][]),
        ]}
      >
        {mode.cable && <p>Solid cables are low voltage; thick dashed cables are medium voltage. Grey means the conductor is not recorded.</p>}
        {mode.buildings && L["block2/buildings"] && (
          <>
            <b>Buildings</b>
            <ReachEntries counts={counts} />
            <OtherEntries n={counts.other} classes={counts.classes} always={[]} />
            <label>Homestead outlines <select aria-label="Homestead outlines" value={String(outlines)} onChange={(e) => setOutlines(e.target.value === "true")}><option value="true">Show</option><option value="false">Hide</option></select></label>
          </>
        )}
      </Legend>
    ),
    [L, drawn, counts, outlines, tab, showLV, showMV, showDrops, showPruned, conductors, motorFc, route],
  );
  // a building's tooltip says whether it is connected or why not; the lines list their own
  const tip = (info: PickingInfo): string | null => {
    const p = (info.object as GeoJSON.Feature | undefined)?.properties as Rec | undefined;
    if (!p) return null;
    if (info.layer?.id === "motors") return `${String(p.what)}: ${String(p.verdict).toLowerCase()}${p.fix ? ` · ${String(p.fix)}` : ""}`;
    if (info.layer?.id === "option-route") return `The option you picked: ${p.kind === "MV" ? "a medium-voltage line" : "a low-voltage line"}, at the ${p.design_set === "P50" ? "central" : "future"} load`;
    if (info.layer?.id !== "network-buildings") return `${networkLineText(info.layer?.id ?? "", p)}${info.layer?.id === "backbone" ? ` · ${feederEvidence(p.feeder, b)}` : ""}`;
    const k = reachKind(p, homes, plan);
    if (!k) return otherText(p, homes, byRow);
    const home = homeLine(p, homes);
    const m = homes.meter.get(homeOf(p)) ?? String(p.id);
    const row = byRow.get(m);
    const chance = row ? ` (its chance of connecting ${fmtShare(row.connection_probability)})` : "";
    const why =
      k === "connected"
        ? "Connected, a service drop in the design"
        : k === "member_connected"
          ? "Another building of a connected homestead"
          : k === "not_taking_up"
            ? `Not connected: a household not connecting${chance}; the design connects the likeliest households up to the central estimate of connections`
            : `Not connected: ${plan.beyond.get(String(p.id)) ?? plan.beyond.get(m) ?? "beyond reach"}`;
    return home ? `${why} · ${home}` : why;
  };
  usePageMap(
    setMap,
    layers,
    tab === "checks" && motorFc
      ? "Feeder voltage drop at future demand: green within the country limit, orange above, grey not recorded. Each motor where its business was recorded, coloured by its start check."
      : tab === "lv-or-mv" && route
        ? "The kept design, with the option you picked dashed over it."
        : NETWORK_MAP_HINTS[tab] ?? "The saved network design.",
    legend,
    { tooltip: tip, onLeave: () => setHover(null), drawnAt: tab === "design" ? drawnAt : null },
  );
  const head = <PageHead page="network" n={8} title="Network" question="How do the wires reach every customer, and do they hold?" />;
  if (!b) {
    return (
      <>
        {head}
        <BlockWait study={study} block="block7" what="The network" />
      </>
    );
  }
  return <>
    <OnMap title="Network layers">
      {([
        ["Low-voltage feeders", showLV, setShowLV],
        ["Medium-voltage lines", showMV, setShowMV],
        ["Service drops", showDrops, setShowDrops],
      ] as const).map(([label, shown, set]) => <label key={label}>{label} <select aria-label={label} value={String(shown)} onChange={(e) => set(e.target.value === "true")}><option value="true">Show</option><option value="false">Hide</option></select></label>)}
      {tab === "design" && at(study.blocks.affordability, "fixed_point", "network", "pruned") != null && <label>Tariff adjustment <select aria-label="Tariff adjustment" value={String(showPruned)} onChange={(e) => setShowPruned(e.target.value === "true")}><option value="false">Original design</option><option value="true">Show changed connections</option></select></label>}
    </OnMap>
    <NetworkResults
      study={study}
      tab={tab}
      go={go}
      motors={motorAnswer}
      motorsDrawn={motorFc?.features.length ?? 0}
      alternatives={alternatives}
      option={option}
      onOption={setOption}
      route={route}
    />
  </>;
}
