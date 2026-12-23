// The Results map's stored layers: `GET /api/runs/{id}/layers?lens=` lists every vector layer the
// run stored under the lens shown, with the step that wrote it, that step's version and the stored
// file's address, read from the steps' indexes without their geometry. The page links each layer it
// draws to the files it draws it from, and lists apart any stored layer it does not draw. Nothing
// is computed here.

import { useEffect, useState } from "react";
import { api } from "../api";
import { splitBranch } from "../lens";
import { stepLabel } from "../stepOutputs";

export interface StoredLayer {
  id: string;
  name: string;
  theme: string | null;
  page: string | null;
  format: string;
  unit: string;
  url: string;
  source: { step: string; step_version: string | null; url: string };
}

export interface StoredLayers {
  lens: string;
  layers: StoredLayer[];
  unread_indexes: string[];
}

/** The run's stored layers under `lens`; null while they are read, or where the server has no such
 * list or the run none for this lens. */
export function useStoredLayers(runId: string | null, lens: string): StoredLayers | null {
  const key = runId ? `${runId}?${lens}` : null;
  const [got, setGot] = useState<{ key: string; data: StoredLayers | null } | null>(null);
  useEffect(() => {
    if (!key || !runId || got?.key === key) return;
    let live = true;
    api
      .storedLayers(runId, lens)
      .then((d) => live && setGot({ key, data: Array.isArray(d?.layers) ? d : null }))
      .catch(() => live && setGot({ key, data: null }));
    return () => {
      live = false;
    };
  }, [key, runId, lens, got?.key]);
  return got?.key === key ? got.data : null;
}

/** A stored layer under the key the pages read it by: its step without the lens, then its name
 * (`block7@planner/backbone` reads `block7/backbone`). */
export const plainKey = (l: StoredLayer): string => `${splitBranch(l.source.step)[0]}/${l.name}`;

/** The stored files each of the map's layers is drawn from, by the keys the pages read them by,
 * in the order it reads them. The power house is the pick's plot where the run made one, else
 * the siting's points (common.powerHouse). A layer not named here draws nothing stored as a
 * vector layer (the outline, the demand squares, the hydro scheme, the rasters). */
export const DRAWS: Record<string, string[]> = {
  protected: ["block1/protected"],
  grid: ["block1/grid"],
  route: ["grid_route/routes"],
  buildings: ["block2/buildings"],
  homesteads: ["block2/homesteads"],
  meters: ["block2/meters"],
  facilities: ["block2/facilities", "block2/institutions"],
  water: ["block2/water_points"],
  roads: ["block2/roads"],
  lines: ["block2/existing_lines"],
  sections: ["block2/sections"],
  productive: ["block4/loads"],
  powerhouse: ["block5_pick/points", "block5/points"],
  plots: ["block5/plots"],
  power: ["block7/power_house"],
  mv: ["block7/mv_line"],
  lv: ["block7/backbone"],
  drops: ["block7/drops"],
  transformers: ["block7/transformers"],
  "left-out": ["block7/not_connected", "block7/unreachable"],
  pruned: ["affordability/pruned"],
};

/** The stored files the map's layer `id` is drawn from, as the run lists them; the power house
 * reads one only, the first the run holds. */
export function filesOf(m: StoredLayers | null, id: string): StoredLayer[] {
  const keys = DRAWS[id];
  if (!m || !keys) return [];
  const byKey = new Map(m.layers.map((l) => [plainKey(l), l]));
  const found = keys.map((k) => byKey.get(k)).filter((l): l is StoredLayer => l !== undefined);
  return id === "powerhouse" ? found.slice(0, 1) : found;
}

/** The stored layers none of the map's layers `drawn` (their ids) is drawn from, in the run's
 * order: listed apart, so the page names every layer the run stored. */
export function notDrawn(m: StoredLayers | null, drawn: string[]): StoredLayer[] {
  if (!m) return [];
  const used = new Set(drawn.flatMap((id) => filesOf(m, id)).map((l) => l.id));
  return m.layers.filter((l) => !used.has(l.id));
}

/** A step's version as the index records it (`block7/36`), in words: "version 36". */
export const versionWords = (v: string | null): string | null => {
  const n = v?.split("/").pop();
  return n ? `version ${n}` : null;
};

/** What a stored file is, for its link's hover: the step that wrote it, by its reader name, and
 * that step's version; never the step's code. */
export function fileHover(l: StoredLayer): string {
  const v = versionWords(l.source.step_version);
  return `As the run stored it: ${l.format} in ${l.unit}, written by ${stepLabel(l.source.step)}${v ? `, ${v}` : ""}.`;
}

/** A stored layer's name in plain words (`water_points` reads "water points"). */
export const layerWords = (l: StoredLayer): string => l.name.replace(/_/g, " ");

/** The links to the stored files a layer is drawn from: "GeoJSON" for one, each file's name for
 * several. */
export function FileLinks({ files }: { files: StoredLayer[] }) {
  if (!files.length) return null;
  return (
    <span className="stored-files" data-testid="stored-files">
      {files.map((l, i) => (
        <span key={l.id}>
          {i > 0 ? ", " : ""}
          <a href={l.url} download={`${l.id.replace(/[@/]/g, "_")}.geojson`} title={fileHover(l)}>
            {files.length === 1 ? "GeoJSON" : layerWords(l)}
          </a>
        </span>
      ))}
    </span>
  );
}

/** The steps whose list of layers could not be read, by their reader names; null where none. */
export function unreadWords(m: StoredLayers | null): string | null {
  const steps = m?.unread_indexes ?? [];
  if (!steps.length) return null;
  const names = steps.map((s) => stepLabel(s));
  return `The list of layers of ${names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`} could not be read, so ${names.length === 1 ? "its" : "their"} layers may be missing here.`;
}
