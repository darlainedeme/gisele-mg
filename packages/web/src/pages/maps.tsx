// Map layers the pages 5 to 10 share: points and lines coloured by the palette's fixed
// meanings, a tooltip that lists a feature's properties, and a hook that hands the
// page's layers to the map.

import { useEffect, type ReactNode } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { Layer, PickingInfo } from "@deck.gl/core";
import { fmt } from "../components/Num";
import type { PageProps } from "../App";
import type { FC } from "../types";
import type { Rec } from "./common";
import { OI, hex, type RGB } from "./legends";

export type RGBA = [number, number, number, number];

export function points(id: string, data: FC | undefined, color: RGB, radius = 6, pickable = true): Layer[] {
  if (!data) return [];
  return [
    new GeoJsonLayer({
      id,
      data,
      pointType: "circle",
      filled: true,
      stroked: true,
      getPointRadius: radius,
      pointRadiusUnits: "pixels",
      getFillColor: [...color, 235] as RGBA,
      getLineColor: [255, 253, 249, 255],
      getLineWidth: 1.5,
      lineWidthUnits: "pixels",
      pickable,
    }),
  ];
}

/** Points coloured by a property, one colour per kind (the power house, the load centre). */
export function kindPoints(id: string, data: FC | undefined, colors: Record<string, RGB>, key = "kind", radius = 7): Layer[] {
  if (!data) return [];
  return [
    new GeoJsonLayer({
      id,
      data,
      pointType: "circle",
      filled: true,
      stroked: true,
      getPointRadius: radius,
      pointRadiusUnits: "pixels",
      getFillColor: (f: GeoJSON.Feature) => [...(colors[String((f.properties as Rec)[key])] ?? OI.ink), 235] as RGBA,
      getLineColor: [255, 253, 249, 255],
      getLineWidth: 1.5,
      lineWidthUnits: "pixels",
      pickable: true,
    }),
  ];
}

/** Block 5's two points: the power house in ink, as on every page, the load centre in sky blue. */
export const SITE_POINTS: Record<string, RGB> = { root: OI.ink, load_centre: OI.sky };

export function lines(
  id: string,
  data: FC | undefined,
  color: RGB | ((f: GeoJSON.Feature) => RGBA),
  width = 2,
  dashed = false,
): Layer[] {
  if (!data) return [];
  return [
    new GeoJsonLayer({
      id,
      data,
      stroked: true,
      filled: false,
      getLineColor: typeof color === "function" ? color : ([...color, 235] as RGBA),
      getLineWidth: width,
      lineWidthUnits: "pixels",
      pickable: true,
      ...(dashed ? {} : {}),
    }),
  ];
}

export function tooltip(info: PickingInfo): string | null {
  const p = (info.object as GeoJSON.Feature | undefined)?.properties as Record<string, unknown> | undefined;
  if (!p) return null;
  return Object.entries(p)
    .filter(([, v]) => v !== null && typeof v !== "object")
    .slice(0, 9)
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "number" ? fmt(v) : String(v)}`)
    .join("\n");
}

export function usePageMap(
  setMap: PageProps["setMap"],
  layers: Layer[],
  hint: string | null,
  legend?: ReactNode,
  extra: Partial<Parameters<PageProps["setMap"]>[0]> = {},
) {
  useEffect(() => {
    setMap({ layers, showTiles: false, hint, tooltip, legend, ...extra });
    // the page's layers, legend and Drawn at chip decide the map
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setMap, layers, hint, legend, extra.drawnAt, extra.flyTo?.key, extra.scene, extra.sceneBar, extra.card]);
}

export function Legend({
  title,
  items,
  children,
}: {
  title: string;
  // a ring: a hollow dot, for a point the map draws as a ring (a business the tool places)
  items: [string, string, ("box" | "line" | "dash" | "dot" | "ring")?][];
  children?: ReactNode;
}) {
  return (
    <div>
      <b>{title}</b>
      {items.map(([label, color, kind]) => (
        <div className="item" key={label}>
          <i
            className={`swatch${kind && kind !== "box" ? ` ${kind}` : ""}`}
            style={kind === "ring" ? { borderColor: color } : { background: kind === "dash" ? `repeating-linear-gradient(90deg, ${color} 0 4px, transparent 4px 7px)` : color }}
          />
          {label}
        </div>
      ))}
      {children}
    </div>
  );
}

/** The designed network, drawn quietly under the pages that price it (9) and pay for it
 * (10); with `cut`, what the affordability loop trims or adds at its fixed point. */
export function designLayers(L: Record<string, FC>, cut = false): Layer[] {
  return [
    ...lines("design-drops", L["block7/drops"], [138, 125, 113], 1),
    ...lines("design-backbone", L["block7/backbone"], OI.blue, 2.5),
    ...lines("design-mv", L["block7/mv_line"], OI.ink, 4),
    ...(cut
      ? lines(
          "design-cut",
          L["affordability/pruned"],
          (f) => ((f.properties as Rec).change === "added" ? [...OI.green, 255] : [...OI.vermillion, 255]) as RGBA,
          3.5,
        )
      : []),
    ...points("design-transformers", L["block7/transformers"], OI.purple, 6),
    ...points("design-power-house", L["block7/power_house"], OI.ink, 8),
  ];
}

export function designLegend(L: Record<string, FC>, cut = false): [string, string, ("box" | "line" | "dot")?][] {
  return [
    ["LV lines", hex(OI.blue), "line"],
    ["service drops", "rgb(138,125,113)", "line"],
    ...(L["block7/mv_line"] ? ([["MV line", hex(OI.ink), "line"]] as [string, string, "line"][]) : []),
    ["the power house", hex(OI.ink), "dot"],
    ...(cut && L["affordability/pruned"]
      ? ([
          ["cut at the cost-covering tariff", hex(OI.vermillion), "line"],
          ["added at the cost-covering tariff", hex(OI.green), "line"],
        ] as [string, string, "line"][])
      : []),
  ];
}
