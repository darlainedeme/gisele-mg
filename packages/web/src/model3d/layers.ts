// Stored geometry on the terrain, with schematic tags lifted above their buildings.
import type { Layer } from "@deck.gl/core";
import { GeoJsonLayer, IconLayer, PathLayer, ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import { _TerrainExtension as TerrainExtension, PathStyleExtension } from "@deck.gl/extensions";
import { BUILDING, LV, MV, type Model3D } from "./scene";

const urls = import.meta.glob<string>("./icons/*.svg", { eager: true, query: "?url", import: "default" });
export function contentLayers(model: Model3D | null, terrain: boolean): Layer[] {
  if (!model) return [];
  const stand = terrain ? { extensions: [new TerrainExtension()], terrainDrawMode: "offset" as const } : {};
  const drape = terrain ? { extensions: [new TerrainExtension()], terrainDrawMode: "drape" as const } : {};
  const result: Layer[] = [];
  if (model.poles?.available) result.push(new ScatterplotLayer<[number, number, string]>({
    id: "village-poles", data: model.poles.points, getPosition: p => [p[0],p[1],0.5], getRadius: 1, radiusMinPixels: 2,
    getFillColor: p => p[2] === "mv" ? MV : LV, ...stand,
  }));
  const plant = model.plant;
  if (plant?.available) {
    const feature = (geometry: GeoJSON.Geometry): GeoJSON.Feature => ({type:"Feature", properties:{}, geometry});
    if (plant.field) result.push(new GeoJsonLayer({id:"village-pv", data:feature(plant.field), getFillColor:[37,45,51], stroked:false, ...drape}));
    result.push(new GeoJsonLayer({id:"village-pv-rows", data:{type:"FeatureCollection", features:(plant.rows ?? []).map(feature)}, getLineColor:[100,108,114], getLineWidth:0.5, lineWidthMinPixels:1, ...drape}));
    result.push(new GeoJsonLayer({id:"village-plant-boxes", data:{type:"FeatureCollection", features:(plant.boxes ?? []).map(b => ({...feature(b.polygon), properties:{height:b.height_m}}))}, extruded:true, getElevation:f => Number(f.properties?.height), getFillColor:BUILDING, ...stand}));
  }
  const labels = model.labels?.items ?? [];
  if (labels.length) {
    const dashed = terrain ? [new TerrainExtension(), new PathStyleExtension({dash:true})] : [new PathStyleExtension({dash:true})];
    result.push(new PathLayer({id:"village-tag-leaders", data:labels, getPath:l => [[l.lon,l.lat,0],[l.lon,l.lat,24]], getColor:[0,0,0], getWidth:1, widthUnits:"pixels", getDashArray:[3,3], ...stand, extensions:dashed}));
    result.push(new TextLayer({id:"village-tags", data:labels, getPosition:l => [l.lon,l.lat,24], getText:l => `${l.number}  ${l.name}`, getSize:12, getColor:[255,255,255], background:true, getBackgroundColor:[0,0,0,235], backgroundPadding:[22,4,5,4], getPixelOffset:[0,-8], ...stand}));
    result.push(new IconLayer({id:"village-tag-icons", data:labels, getPosition:l => [l.lon,l.lat,24], getIcon:l => ({url:urls[`./icons/${l.icon}.svg`] ?? urls["./icons/generic.svg"], width:24, height:24, mask:true}), getColor:[255,255,255], getSize:16, getPixelOffset:[-48,-8], ...stand}));
    result.push(new ScatterplotLayer({id:"village-item-markers", data:labels, getPosition:l => [l.lon,l.lat,1], getRadius:8, radiusUnits:"pixels", getFillColor:[0,0,0], ...stand}));
    result.push(new TextLayer({id:"village-item-numbers", data:labels, getPosition:l => [l.lon,l.lat,1], getText:l => String(l.number), getColor:[255,255,255], getSize:11, ...stand}));
  }
  const feeders = model.markers?.items ?? [];
  const markerOffset = (id: string): [number,number] => [(Number(id.slice(1)) - (feeders.length+1)/2)*26, -18];
  const circle = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"><circle cx="12" cy="12" r="11" fill="white"/></svg>')}`;
  result.push(new IconLayer({id:"village-feeder-markers", data:feeders, getPosition:f => [f.lon,f.lat,3], getIcon:() => ({url:circle,width:24,height:24,mask:true}), getColor:LV, getSize:24, getPixelOffset:f => markerOffset(f.id), ...stand}));
  result.push(new TextLayer({id:"village-feeder-numbers", data:feeders, getPosition:f => [f.lon,f.lat,3], getText:f => f.id, getColor:[255,255,255], getSize:12, getPixelOffset:f => markerOffset(f.id), ...stand}));
  return result;
}
