import { TerraDraw, TerraDrawPolygonMode, TerraDrawPointMode, TerraDrawLineStringMode, TerraDrawSelectMode } from "terra-draw";
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter";
import type { Map as MLMap } from "maplibre-gl";
import type { TwinFeature } from "../twinEdits";

export interface DrawingCallbacks {
  onDrawn?: (polygon: GeoJSON.Polygon) => void;
  onPoint?: (point: [number, number]) => void;
  onShape?: (id: string, geometry: GeoJSON.Geometry) => void;
}

export const CLOSE_PX = 10;
/** How near a corner or a side's midpoint a press must land to move that corner. Terra Draw's
 * default of 40 px covered the whole of a building at the twin's zoom, so a press inside a
 * selected building bent it by a corner or midpoint and the shape never moved whole. 12 px is a little over a corner handle's own size. */
export const HANDLE_PX = 12;

export function deliverGeometry(cb: DrawingCallbacks, geometry: GeoJSON.Geometry): void {
  if (geometry.type === "Polygon") cb.onDrawn?.(geometry);
  if (geometry.type === "Point") cb.onPoint?.(geometry.coordinates.slice(0, 2) as [number, number]);
}

export function createDrawing(map: MLMap, current: () => DrawingCallbacks & { editableFeatures?: TwinFeature[] }) {
  const flags = { feature: { draggable: true, coordinates: { draggable: true, deletable: true, midpoints: true } } };
  const draw = new TerraDraw({
    adapter: new TerraDrawMapLibreGLAdapter({ map, coordinatePrecision: 9 }),
    idStrategy: { getId: () => crypto.randomUUID(), isValidId: (id) => typeof id === "string" && id.length > 0 },
    // A shape closes only on a click within 10 px of its first point, as the drawing tool before
    // Terra Draw did; its default of 40 px closed a 10 m house at zoom 18 after three corners.
    modes: [new TerraDrawPolygonMode({ pointerDistance: CLOSE_PX, styles: { fillOpacity: (f) => f.properties.currentlyDrawing ? 0.15 : 0, outlineOpacity: (f) => f.properties.currentlyDrawing ? 1 : 0 } }), new TerraDrawPointMode(), new TerraDrawLineStringMode({ pointerDistance: CLOSE_PX, styles: { lineStringOpacity: (f) => f.properties.currentlyDrawing ? 1 : 0 } }), new TerraDrawSelectMode({
      pointerDistance: HANDLE_PX,
      flags: { polygon: flags, linestring: flags, point: { feature: { draggable: true } } },
      keyEvents: { deselect: "Escape", delete: null, rotate: null, scale: null },
    })],
  });
  const managed = new Set<string>();
  const parts = new Map<string, { parent: string; index: number }>();
  draw.on("finish", (id) => {
    const feature = draw.getSnapshotFeature(id);
    if (!feature) return;
    const cb = current();
    if (cb.onShape) {
      managed.add(String(id));
      const part = parts.get(String(id));
      const parent = part && cb.editableFeatures?.find((f) => f.id === part.parent);
      if (part && parent?.geometry.type === "MultiPolygon" && feature.geometry.type === "Polygon") {
        const geometry = structuredClone(parent.geometry);
        geometry.coordinates[part.index] = feature.geometry.coordinates;
        cb.onShape(part.parent, geometry);
      } else cb.onShape(String(id), feature.geometry);
    } else {
      deliverGeometry(cb, feature.geometry);
      // The old callers own the completed geometry; Terra Draw owns only the draft.
      queueMicrotask(() => { if (draw.enabled && draw.hasFeature(id)) draw.removeFeatures([id]); });
    }
  });
  draw.start();
  // Site has always offered double click as well as Enter to close a polygon.
  // Feed the same keyboard event to the adapter so Terra Draw still closes it.
  const finishPolygon = () => {
    if (draw.getMode() === "polygon" && draw.getModeState() === "drawing") {
      map.getCanvas().dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", bubbles: true }));
    }
  };
  map.on("dblclick", finishPolygon);
  return {
    draw,
    stop() { map.off("dblclick", finishPolygon); draw.stop(); },
    sync(features: TwinFeature[]) {
      const wanted = new Map<string, GeoJSON.Polygon | GeoJSON.Point | GeoJSON.LineString>();
      parts.clear();
      for (const f of features) {
        if (f.geometry.type === "MultiPolygon") f.geometry.coordinates.forEach((coordinates, index) => {
          const id = `${f.id}:part:${index}`;
          wanted.set(id, { type: "Polygon", coordinates });
          parts.set(id, { parent: f.id, index });
        });
        else if (f.geometry.type === "Polygon" || f.geometry.type === "LineString" || f.geometry.type === "Point") wanted.set(f.id, f.geometry);
      }
      for (const id of managed) if (!wanted.has(id)) {
        if (draw.hasFeature(id)) draw.removeFeatures([id]);
        managed.delete(id);
      }
      for (const [id, geometry] of wanted) {
        const old = draw.getSnapshotFeature(id);
        if (!old) draw.addFeatures([{ type: "Feature", id, geometry, properties: { mode: geometry.type === "Polygon" ? "polygon" : geometry.type === "LineString" ? "linestring" : "point" } }]);
        else if (JSON.stringify(old.geometry) !== JSON.stringify(geometry)) draw.updateFeatureGeometry(id, geometry);
        managed.add(id);
      }
    },
  };
}
