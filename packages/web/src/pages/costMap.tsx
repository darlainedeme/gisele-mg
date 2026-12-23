import { useMemo, useState } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import { PathStyleExtension } from "@deck.gl/extensions";
import type { PickingInfo } from "@deck.gl/core";
import type { PageProps } from "../App";
import type { FC } from "../types";
import { siteLayer } from "../map/MapView";
import { OnMap } from "../map/onMap";
import { offerDrawn, tariffText } from "../drawnAt";
import { Legend, lines, points, usePageMap, type RGBA } from "./maps";
import { OI, hex } from "./legends";
import { networkLineText } from "./networkDisplay";
import type { Rec } from "./common";

export function costMapDefaults(tab: string) {
  return { plant: tab !== "against-benchmarks", network: ["capital", "running-costs", "in-full"].includes(tab), connections: tab !== "running-costs" };
}

export const COST_MAP_HINTS: Record<string, string> = {
  capital: "The power house, distribution lines and service drops behind the capital bill. Costs are totals for the design, not prices assigned to individual features.",
  "against-benchmarks": "Service drops locate the designed connections. Published cost references have no site geometries; this is not a map of comparison sites or local ranks.",
  "running-costs": "The power house and distribution lines to operate and maintain. Staff, fuel and upkeep are whole-project costs, not costs per mapped line.",
  "replacements-and-taxes": "The power house and metered service drops locate equipment with replacement purchases. Individual equipment positions, replacement years per location and geographic tax amounts are not recorded.",
};

export function costLayers(L: Record<string, FC>, shown: ReturnType<typeof costMapDefaults>) {
  return [
    ...(shown.network ? [
      ...lines("cost-backbone", L["block7/backbone"], OI.blue, 2.5),
      ...(L["block7/mv_line"] ? [new GeoJsonLayer({ id: "cost-mv", data: L["block7/mv_line"], getLineColor: [...OI.ink, 235] as RGBA, getLineWidth: 4, lineWidthUnits: "pixels", extensions: [new PathStyleExtension({ dash: true })], getDashArray: [4, 2], dashJustified: true, pickable: true })] : []),
      ...points("cost-transformers", L["block7/transformers"], OI.purple, 6),
    ] : []),
    ...(shown.connections ? lines("cost-drops", L["block7/drops"], OI.green, 2) : []),
    ...(shown.plant ? points("cost-plant", L["block7/power_house"], OI.orange, 8) : []),
  ];
}

export function costTooltip(info: PickingInfo): string | null {
  const names: Record<string, string> = { "cost-backbone": "backbone", "cost-mv": "mv-line", "cost-drops": "drops", "cost-transformers": "transformers", "cost-plant": "power-house" };
  const p = (info.object as GeoJSON.Feature | undefined)?.properties;
  if (!p) return null;
  return networkLineText(names[info.layer?.id ?? ""] ?? "", { ...p, kva: p.rating_kva ?? p.kva } as Rec);
}

/** Only saved vectors are read. Entering a tab resets its view choices, without a request. */
export function useCostMap({ study, tab, setMap }: Pick<PageProps, "study" | "tab" | "setMap">) {
  const [shown, setShown] = useState(() => costMapDefaults(tab));
  const L = study.layers;
  const offer = offerDrawn(study);
  const basis = `Saved network at ${offer ? tariffText(offer) : "the offer (tariff not recorded)"}.${study.swapped ? " Costs use final sizing." : ""}`;
  const hint = `${basis} ${COST_MAP_HINTS[tab] ?? "The saved assets."}${study.swapped ? " Connection locations at the final sizing tariff are not stored." : ""}`;
  const layers = useMemo(() => [...siteLayer(study.site?.geometry ?? null), ...costLayers(L, shown)], [study.site, L, shown]);
  const legend = useMemo(() => <Legend title="Assets behind these costs" items={[
    ...(shown.plant && L["block7/power_house"] ? [["Power house", hex(OI.orange), "dot"] as [string, string, "dot"]] : []),
    ...(shown.network && L["block7/backbone"] ? [["Low-voltage distribution", hex(OI.blue), "line"] as [string, string, "line"]] : []),
    ...(shown.network && L["block7/mv_line"] ? [["Medium-voltage distribution", hex(OI.ink), "dash"] as [string, string, "dash"]] : []),
    ...(shown.network && L["block7/transformers"] ? [["Transformers", hex(OI.purple), "dot"] as [string, string, "dot"]] : []),
    ...(shown.connections && L["block7/drops"] ? [["Service drops to metered connections", hex(OI.green), "line"] as [string, string, "line"]] : []),
  ]}><p>{hint}</p></Legend>, [L, shown, hint]);
  usePageMap(setMap, layers, basis, legend, { tooltip: costTooltip });
  return <OnMap title="Cost map layers">{([
    ["plant", "Power house"], ["network", "Distribution network"], ["connections", "Metered service drops"],
  ] as const).map(([key, label]) => <label key={key}>{label} <select aria-label={label} value={String(shown[key])} onChange={(e) => setShown({ ...shown, [key]: e.target.value === "true" })}><option value="true">Show</option><option value="false">Hide</option></select></label>)}</OnMap>;
}
