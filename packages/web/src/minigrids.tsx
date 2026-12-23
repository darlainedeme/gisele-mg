// Mini-grid evidence beside the stored run.
import { useEffect, useState } from "react";
import { api } from "./api";
import type { Indicator } from "./types";

export const MINIGRID_STATUSES = ["existing", "under_development", "planned", "potential"] as const;

export interface MinigridSource {
  source: string;
  source_date: string;
  licence: string;
  link: string;
  tag: string;
  features: number;
}

interface MinigridFeature {
  geometry: { coordinates: number[] };
  properties: { status: string; [key: string]: unknown };
}

export interface Minigrids {
  available: boolean;
  note: string | null;
  near_km: number;
  count_within: number | null;
  overlap: boolean | null;
  sentence: string | null;
  rows: Indicator[];
  layer: { features: MinigridFeature[] };
  sources: MinigridSource[];
}

export function ringStyle(status: string) {
  return {
    filled: status === "existing" || status === "under_development",
    fillAlpha: status === "existing" ? 220 : status === "under_development" ? 100 : 0,
    lineAlpha: status === "potential" ? 90 : 255,
  };
}

export function minigridLayerProps(fc: { features: MinigridFeature[] }) {
  return {
    id: "minigrids",
    data: fc.features,
    stroked: true,
    filled: true,
    pickable: true,
    radiusUnits: "pixels" as const,
    getRadius: 7,
    lineWidthUnits: "pixels" as const,
    getLineWidth: 2,
    getPosition: (f: MinigridFeature) => f.geometry.coordinates as [number, number],
    getFillColor: (f: MinigridFeature): [number, number, number, number] =>
      [204, 121, 167, ringStyle(f.properties.status).fillAlpha],
    getLineColor: (f: MinigridFeature): [number, number, number, number] =>
      [204, 121, 167, ringStyle(f.properties.status).lineAlpha],
  };
}

export function MinigridLegend({ sources }: { sources: MinigridSource[] }) {
  const labels = ["Existing mini-grid", "Under development", "Planned", "Potential site"];
  return (
    <div>
      {MINIGRID_STATUSES.map((status, i) => {
        const style = ringStyle(status);
        return (
          <div className="item" key={status}>
            <span style={{ display: "inline-block", width: 12, height: 12, borderRadius: "50%",
              border: `2px solid rgba(204,121,167,${style.lineAlpha / 255})`,
              background: `rgba(204,121,167,${style.fillAlpha / 255})` }} /> {labels[i]}
          </div>
        );
      })}
      {sources.map((s) => (
        <div className="note" key={s.source}>
          <a href={s.link} target="_blank" rel="noreferrer">{s.source}</a>, {s.source_date}, {s.tag} ({s.licence})
        </div>
      ))}
    </div>
  );
}

export function MinigridNotice({ sentence, overlap }: { sentence: string | null; overlap: boolean | null }) {
  return sentence ? (
    <div
      data-testid="minigrid-notice"
      className={overlap ? "note warn" : "note"}
      style={overlap ? { borderLeft: "3px solid var(--warn)", paddingLeft: 8 } : undefined}
    >
      {sentence}
    </div>
  ) : null;
}

// The map's own switch for the rings: off by default, in the Context page's map layers beside the
// grid's. The rows, the verdict's sentence and the risk row stay as they are; only the rings and
// their legend wait for the switch.
export const MINIGRID_CHIP = "existing mini-grids";

export function minigridChip(mini: Minigrids | null): { disabled: boolean; title: string } {
  if (mini)
    return { disabled: false, title: "Rings within 50 km of the site, by status, each with its source and date" };
  return {
    disabled: true,
    title: "No mini-grid list for this site's country yet: Kenya's (KPLC and NRECA, 2017) is the only one so far",
  };
}

export function minigridLayers(mini: Minigrids | null, on: boolean) {
  return mini && on ? [minigridLayerProps(mini.layer)] : [];
}

export function withMinigridRows<T extends { key: string }>(sheet: T[], rows: T[] | null): T[] {
  if (rows === null) return sheet;
  return [...sheet.filter((r) => r.key !== "grid.minigrid.existing_km" && r.key !== "grid.minigrid.planned_km"), ...rows];
}

// Older servers do not advertise the optional endpoint. Keep their pages usable.
export function minigridsSupported(config: object): boolean {
  return "minigrids" in config && config.minigrids === true;
}

export function useMinigrids(runId: string | null, config: object): Minigrids | null {
  const supported = minigridsSupported(config);
  const [result, setResult] = useState<{ runId: string; value: Minigrids } | null>(null);
  useEffect(() => {
    let active = true;
    if (runId && supported) {
      void api.minigrids(runId).then((value) => {
        if (active) setResult({ runId, value });
      }).catch(() => { if (active) setResult(null); });
    }
    return () => { active = false; };
  }, [runId, supported]);
  return supported && result?.runId === runId && result?.value.available ? result.value : null;
}
