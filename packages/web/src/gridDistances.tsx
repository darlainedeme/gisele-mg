// Display stored distances separately, with their layer and basis.
import { fmt, Num } from "./components/Num";
import { Tile } from "./components/ui";
import type { ContextSheet, Value } from "./types";
import type { Rec } from "./pages/common";
import { lookup } from "./lexicon";

const CROWDSOURCED = "crowdsourced map of existing lines";
const PREDICTED = "predicted lines";
const WORLD_BANK = "World Bank open grid map";
const MAPPED_GRID = `connection point in the ${CROWDSOURCED}`;
export const PREDICTED_GRID = "predicted MV line (an estimate)";
export const LAYER_NAMES: Record<string, string> = {
  current: CROWDSOURCED,
  as_of: CROWDSOURCED,
  gridfinder: PREDICTED,
};
const LAYERS = [[MAPPED_GRID, "grid.mapped"], [PREDICTED_GRID, "grid.mv_model"]];
// the same two layers in a reader's words, for Context's tiles: the map's attribution and the
// Sources list name the datasets
const TILE_LAYERS = [["mapped connection point (MV line or substation)", "grid.mapped"], ["predicted MV line (an estimate)", "grid.mv_model"]];

export function gridSourceLabel(source: unknown): string | null {
  const name = typeof source === "string" ? source.trim() : "";
  if (/^(?:osm|openstreetmap(?: power lines)?)$/i.test(name)) return CROWDSOURCED;
  if (/^gridfinder$/i.test(name)) return PREDICTED;
  if (/^(?:worldbank[-_]africa[-_]grid(?:[-_]\d+)?|World Bank Africa grid|Africa Electricity Grids Explorer)$/i.test(name)) return WORLD_BANK;
  return lookup(name)?.reader ?? (/\s/.test(name) && !name.includes("_") ? name : null);
}

export function distanceText(km: unknown): string {
  return typeof km === "number" && Number.isFinite(km) ? `${fmt(km, 1)} km` : "not assessed";
}

export function gridDistanceLabel(d: Rec): string {
  const key = String(d.key ?? "");
  if (key === "current") return MAPPED_GRID;
  if (key === "as_of") return `${MAPPED_GRID}, ${/\bas of .+$/i.exec(String(d.label ?? ""))?.[0] ?? "as of the study year"}`;
  if (key === "gridfinder") return PREDICTED_GRID;
  // the lexicon's name
  if (key === "hv_corridor") return "High-voltage corridor (needs a new substation)";
  return `${String(d.label ?? "grid distance")} (${gridSourceLabel(d.source) ?? "layer not recorded"})`;
}

// Beyond the band's high end the mini-grid, below its low end the grid. The band's ends are inside.
// No band (a run without one, or a lens with no comparison): no reading.
export type GridReading = "grid" | "mini-grid" | "too close to call";

function bandOf(band: unknown): [number, number] | null {
  if (!Array.isArray(band) || band.length !== 2) return null;
  const [lo, hi] = band;
  return typeof lo === "number" && typeof hi === "number" && Number.isFinite(lo) && Number.isFinite(hi) ? [lo, hi] : null;
}

export function gridReading(km: unknown, band: unknown): GridReading | null {
  const b = bandOf(band);
  if (!b || typeof km !== "number" || !Number.isFinite(km)) return null;
  if (km > b[1]) return "mini-grid";
  if (km < b[0]) return "grid";
  return "too close to call";
}

export function readingText(km: unknown, band: unknown): string | null {
  const r = gridReading(km, band);
  const b = bandOf(band);
  if (r === null || b === null) return null;
  if (r === "mini-grid") return `mini-grid (beyond the band's ${fmt(b[1], 1)} km)`;
  if (r === "grid") return `grid (below the band's ${fmt(b[0], 1)} km)`;
  return `too close to call (band ${fmt(b[0], 1)} to ${fmt(b[1], 1)} km)`;
}

export function storedLayers(comparison: Rec): Rec[] {
  return Array.isArray(comparison.layers) ? comparison.layers as Rec[] : [];
}

export function layerReadingText(layer: Rec): string | null {
  const band = bandOf(layer.breakeven_band_route_km);
  if (!layer.reading || !band || typeof layer.priced_km !== "number") return null;
  const route = `${fmt(layer.priced_km, 1)} km of route`;
  if (layer.reading === "mini-grid") return `mini-grid (${route}, beyond the band's ${fmt(band[1], 1)} km)`;
  if (layer.reading === "grid") return `grid (${route}, below the band's ${fmt(band[0], 1)} km)`;
  if (layer.reading === "too close to call") return `too close to call (${route}, band ${fmt(band[0], 1)} to ${fmt(band[1], 1)} km)`;
  return null;
}

export function layerRows(comparison: Rec): [string, string][] {
  return storedLayers(comparison).map((layer) => [
    `${LAYER_NAMES[String(layer.key)] ?? gridSourceLabel(layer.name) ?? "Grid route"}, from site edge`,
    typeof layer.km !== "number" ? "not assessed" :
      `${distanceText(layer.km)}${typeof layer.priced_km === "number" ? ` (${fmt(layer.priced_km, 1)} km of route)` : ""}` +
      `${typeof layer.grid_per_connection_usd === "number" ? `, grid USD ${fmt(layer.grid_per_connection_usd)}/conn.` : ""}` +
      `: ${layerReadingText(layer) ?? "not assessed"}`,
  ]);
}

export function breakevenRouteText(comparison: Rec): string | null {
  const layer = storedLayers(comparison).find((x) => typeof x.breakeven_route_km === "number");
  const band = bandOf(layer?.breakeven_band_route_km);
  return layer && band ? `${distanceText(layer.breakeven_route_km)} (band ${fmt(band[0], 1)} to ${fmt(band[1], 1)}), the same for both layers` : null;
}

export function predictedFlagText(comparison: Rec): string | null {
  const flag = comparison.predicted_flag as Rec | null | undefined;
  return typeof flag?.text === "string" && flag.text
    ? flag.text.replace(/\(gridfinder, an estimate\)/gi, "(an estimate)")
      .replace(/\bwhere gridfinder draws one\b/gi, "where the map predicts a line")
      .replace(/\bgridfinder\b/gi, "the predicted-line map")
    : null;
}

export function gridVerdict(comparison: Rec): string {
  let text = String(comparison.verdict ?? "");
  for (const d of (comparison.distances ?? []) as Rec[]) {
    if (typeof d.label === "string" && d.label) text = text.split(d.label).join(gridDistanceLabel(d));
  }
  return text;
}

// A run on the v5 catalogue carries neither entry, so it shows no row.
export function breakevenSensitivityRows(comparison: Rec): [string, string][] {
  const rows: [string, string][] = [];
  const t = comparison.terrain_sensitivity as Rec | null | undefined;
  if (t && Array.isArray(t.terrain) && Array.isArray(t.breakeven_km)) {
    const [lo, hi] = t.terrain as unknown[];
    rows.push([
      `Terrain ${Number(lo).toFixed(2)} to ${Number(hi).toFixed(2)}, MV line at its central`,
      (t.breakeven_km as unknown[]).map(distanceText).join(" to "),
    ]);
  }
  const s = comparison.combined_adverse_stress as Rec | null | undefined;
  if (s && typeof s.multiple_of_central === "number") {
    rows.push([
      `Combined adverse stress, MV line's high times terrain's high (${fmt(s.multiple_of_central, 2)} times the central)`,
      `${distanceText(s.breakeven_km)}, not a band`,
    ]);
  }
  return rows;
}

export function comparisonDistances(distances: Rec[]): Rec[] {
  return ["current", "gridfinder"].map((key) => distances.find((d) => d.key === key) ?? { key });
}

export function gridDistanceValue(sheet: ContextSheet | undefined, key: string): Value<unknown> | null {
  const v = sheet?.indicators.find((i) => i.key === key)?.value;
  return v?.status === "computed" && typeof v.value === "number" && Number.isFinite(v.value) ? v : null;
}

export function GridDistanceTiles({ sheet }: { sheet: ContextSheet }) {
  return (
    <>
      {TILE_LAYERS.map(([label, key]) => {
        const v = gridDistanceValue(sheet, `${key}.edge_km`);
        return (
          <Tile
            key={key}
            label={`to ${label}, from site edge`}
            v={v}
            value={v ? undefined : "not assessed"}
            digits={1}
          />
        );
      })}
    </>
  );
}

export function GridEvidence({ sheet }: { sheet: ContextSheet | undefined }) {
  return (
    <span data-testid="grid-evidence">
      {LAYERS.map(([label, key], i) => {
        const v = gridDistanceValue(sheet, `${key}.centroid_km`);
        return (
          <span key={key}>
            {i ? "; " : ""}{label}, from site centre: {v ? <Num v={v} digits={1} /> : "not assessed"}
          </span>
        );
      })}
    </span>
  );
}
