// Terrain, a Context sub-page. The panel reads the ground's range from the saved elevation record.
// The map has its own tiles.

import { useEffect, useState } from "react";
import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { loadModel3d } from "../model3d/load";
import type { Model3DTerrain } from "../model3d/scene";
import type { Lens } from "../types";
import { useNarrativeExtra } from "../narrativeExtra";

/** The ground's range in one sentence, or why there is none. */
export function terrainSentence(t: Model3DTerrain | null | undefined): string {
  if (t === undefined) return "Reading the ground's elevation for this site.";
  if (t === null || !t.available || t.min_m == null || t.max_m == null)
    return "The ground's elevation is not read for this site yet.";
  const relief = t.max_m - t.min_m;
  return `The ground across the site runs from ${fmt(t.min_m, 0)} m to ${fmt(t.max_m, 0)} m above sea level, ${fmt(relief, 0)} m of relief.`;
}

/** The finding sentence's figures: the lowest and highest ground and the difference, in whole
 * metres; none until the range is read. */
export function terrainFigures(t: Model3DTerrain | null | undefined): { elev_min_m: string; elev_max_m: string; relief_m: string } | null {
  if (!t?.available || t.min_m == null || t.max_m == null) return null;
  return { elev_min_m: fmt(t.min_m, 0), elev_max_m: fmt(t.max_m, 0), relief_m: fmt(t.max_m - t.min_m, 0) };
}

/** What the reading measures, by the lexicon's reader name for the dataset (Ground height
 * (30 m)) and its maker; its code name and version stay in Data and licences. */
export function terrainSource(t: Model3DTerrain | null | undefined): string | null {
  if (!t?.available) return null;
  const surface = /surface model/i.test(t.note ?? "") ? ", a surface model, so trees and roofs count as ground" : "";
  return `Source: Ground height (30 m), from Copernicus and the European Space Agency${surface}.`;
}

export function TerrainTab({ runId, lens }: { runId: string | null; lens: Lens }) {
  const [terrain, setTerrain] = useState<Model3DTerrain | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    setTerrain(undefined);
    if (!runId) {
      setTerrain(null);
      return;
    }
    loadModel3d(runId, lens)
      .then((m) => live && setTerrain(m.terrain ?? null))
      .catch(() => live && setTerrain(null));
    return () => {
      live = false;
    };
  }, [runId, lens]);
  const source = terrainSource(terrain);
  // the finding at the top of the tab gives the range once it is read; the card keeps the sentence
  // only while it is not
  const figures = terrainFigures(terrain);
  useNarrativeExtra("context/terrain", figures);
  return (
    <Block title="The ground">
      {!figures && <p data-testid="terrain-range">{terrainSentence(terrain)}</p>}
      {source && <div className="note">{source}</div>}
    </Block>
  );
}
