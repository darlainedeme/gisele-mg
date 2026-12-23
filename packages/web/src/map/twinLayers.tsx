import { GeoJsonLayer } from "@deck.gl/layers";
import { PathStyleExtension } from "@deck.gl/extensions";
import type { TwinFeature } from "../twinEdits";
import { OI, hex, type RGB } from "../pages/legends";

// Nine kinds, nine Okabe-Ito colours, none shared: an unsaved shape is told apart by its dashed
// outline, never by a colour a land class also uses.
export const LAND_COLORS: Record<string, RGB> = {
  no_go_grid: OI.vermillion, no_go_pv: OI.purple, trees: OI.green, water: OI.sky, mountain: OI.sand,
};
const COLORS: Record<string, RGB> = { building_added: OI.ink, building_removed: OI.grey, road: OI.orange, pv_area: OI.blue };
const label = (kind: string) => kind === "pv_area" ? "PV area" : kind.replaceAll("_", " ");
const DASH = [new PathStyleExtension({ dash: true })];

// `faded`: shapes in the open run's snapshot that are no longer in the live list (deleted since,
// or saved under another label), drawn faint so they never read as live edits.
export function twinLayers(features: TwinFeature[], unsaved: string[] = [], faded: string[] = []) {
  return features.map((f) => {
    const color = LAND_COLORS[String(f.properties.land_class)] ?? COLORS[f.kind] ?? OI.ink;
    const draft = unsaved.includes(f.id);
    const faint = faded.includes(f.id);
    return new GeoJsonLayer({
      id: `twin-edit-${f.id}`,
      data: { type: "Feature", id: f.id, geometry: f.geometry, properties: { ...f.properties, kind: f.kind, unsaved: draft } } as GeoJSON.Feature,
      filled: f.kind === "land_class" || f.kind === "building_removed" || draft,
      stroked: true,
      getFillColor: [...color, faint ? 25 : f.kind === "building_removed" ? 150 : 65] as [number, number, number, number],
      getLineColor: [...color, faint ? 110 : 255] as [number, number, number, number],
      getLineWidth: draft ? 4 : faint ? 2 : 3,
      lineWidthUnits: "pixels",
      ...(draft ? { extensions: DASH, getDashArray: [4, 3] as [number, number] } : {}),
      pickable: false,
    });
  });
}

export function TwinLegend({ features, deleted = false, unsaved = false, faded = false }: { features: TwinFeature[]; deleted?: boolean; unsaved?: boolean; faded?: boolean }) {
  if (!features.length && !deleted) return null;
  return <div data-testid="twin-legend"><b>Your edit layer</b>
    {[...new Set(features.map((f) => f.kind))].map((kind) => <div className="item" key={kind}>
      <i className={`swatch${kind === "road" || kind === "pv_area" ? " line" : ""}`} style={{ background: hex(COLORS[kind] ?? OI.green) }} />{label(kind)}
    </div>)}
    {features.some((f) => f.kind === "land_class") && <div className="note">{Object.entries(LAND_COLORS).map(([k, c]) => <span key={k} style={{ color: hex(c), marginRight: 6 }}>{k.replaceAll("_", " ")}</span>)}</div>}
    {deleted && <div className="note">user layer deleted</div>}
    {unsaved && <div className="note">Dashed outline: unsaved</div>}
    {faded && <div className="note">Faint: in the open run, not in your live edits</div>}
  </div>;
}
