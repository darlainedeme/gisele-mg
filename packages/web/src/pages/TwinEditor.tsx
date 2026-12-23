import { useEffect, useMemo, useReducer, useState } from "react";
import { useNarrativeExtra } from "../narrativeExtra";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import type { PageProps } from "../App";
import { PlannedHere } from "../components/Planned";
import { PageHead, ScrollBox } from "../components/ui";
import { siteLayer, type DrawMode } from "../map/MapView";
import { twinLayers, TwinLegend } from "../map/twinLayers";
import { EditRows, TwinEdits, editFigures, LAND_CLASSES, ROAD_CLASSES, VISIBILITY_NOTE, twinChange, type TwinFeature, type TwinKind } from "../twinEdits";
import { CLASS, SUBTYPES } from "./legends";

type Tool = TwinKind | "select";
const TOOLS: [Tool, string][] = [["building_added", "Draw a building"], ["building_removed", "Delete a building"], ["road", "Draw a road"], ["land_class", "Paint land"], ["pv_area", "Draw a PV area"], ["select", "Edit a shape"]];

// what each tool does, in a line (Community: explain each tool; "Paint land" is not the PV
// area, so each says which is which)
export const TOOL_HELP: Record<Tool, string> = {
  building_added: "Adds a building the map misses: click each corner, then the first corner again to close it. Choose its class, its type and its households first.",
  building_removed: "Takes out a building that isn't there, or isn't a building: click its footprint.",
  road: "Adds a road or track the map misses: click along it, and Enter finishes the line. The network follows roads, so a missing road can lengthen the lines.",
  land_class: "Says what covers an area (cropland, trees, built-up and so on): click each corner, then the first to close it, and choose the cover. The siting step reads land cover for where the plant may stand. This is not the panels' area: for that, use Draw a PV area.",
  pv_area: "Marks where the plant's panels may stand: click each corner, then the first to close it. The siting step then looks for the plant's plot inside it, and says so if none fits.",
  select: "Changes a shape you drew: click it, then drag it or its corners. Each change is kept when you release.",
};

export function TwinEditor({ study, setMap }: PageProps) {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const site = study.site?.site.site_id ?? study.status?.run.site_id ?? "";
  const edits = useMemo(() => new TwinEdits(site, redraw), [site]);
  const [tool, setTool] = useState<Tool>("select");
  const [klass, setKlass] = useState("residential");
  const [subtype, setSubtype] = useState("house");
  const [households, setHouseholds] = useState(1);
  const [roadClass, setRoadClass] = useState("residential");
  const [landClass, setLandClass] = useState("no_go_grid");
  useEffect(() => { if (site) void edits.load(); }, [site, edits]);
  const shapes = edits.shapes;
  useNarrativeExtra("community/edit-the-twin", editFigures(edits));
  const drafts = Object.keys(edits.drafts);
  const snapshot = study.status?.run.params.features ?? [];
  const faded = snapshot.filter((f) => !shapes.some((live) => live.id === f.id));
  const visible = [...faded, ...shapes];
  const geometryKey = JSON.stringify(shapes);
  // One list per content, not per render: the status polls every 2 s while a run computes, and a
  // new array each time made Terra Draw snap a shape being dragged back to its saved geometry.
  // A removed footprint is drawn by deck.gl only; Terra Draw can't move what block 2 drops by id.
  const editable = useMemo(
    () => (JSON.parse(geometryKey) as TwinFeature[]).filter((f) => f.kind !== "building_removed"),
    [geometryKey],
  );

  useEffect(() => {
    const drawMode: DrawMode = tool === "select" ? "select" : tool === "building_removed" ? "none" : tool === "road" ? "linestring" : "polygon";
    setMap({
      showTiles: false,
      layers: [
        ...siteLayer(study.site?.geometry ?? null),
        ...(study.layers["block2/roads"] ? [new GeoJsonLayer({ id: "twin-roads", data: study.layers["block2/roads"], getLineColor: [140, 140, 140], getLineWidth: 1, lineWidthUnits: "pixels" })] : []),
        ...(study.layers["block2/buildings"] ? [new GeoJsonLayer({
          id: "twin-buildings", data: study.layers["block2/buildings"], filled: true, stroked: true,
          getFillColor: (f: GeoJSON.Feature) => [...(CLASS[String(f.properties?.class)] ?? CLASS.other), 220] as [number, number, number, number],
          getLineColor: [60, 60, 60, 90], getLineWidth: 1, lineWidthUnits: "pixels",
          pickable: tool === "building_removed",
          onClick: (info: PickingInfo) => {
            const f = info.object as GeoJSON.Feature | undefined;
            if (!f?.geometry || f.properties?.id == null) return;
            const buildingId = String(f.properties.id);
            // a footprint already removed (saved or not) is not removed twice
            if (edits.shapes.some((s) => s.kind === "building_removed" && String(s.properties.building_id) === buildingId)) return;
            void edits.save(crypto.randomUUID(), { kind: "building_removed", geometry: f.geometry, properties: { building_id: buildingId } });
          },
        })] : []),
        ...twinLayers(visible, drafts, faded.map((f) => f.id)),
      ],
      legend: <TwinLegend features={visible} unsaved={drafts.length > 0} faded={faded.length > 0} deleted={study.status?.user_layer?.status === "user layer deleted"} />,
      hint: tool === "select" ? "Click a shape, then drag it or its vertices. Changes save when you release." : tool === "building_removed" ? "Click a building footprint to mark it removed." : tool === "road" ? "Click along the road. Enter finishes the line." : "Click each corner, then the first corner to close the shape.",
      drawMode,
      editableFeatures: editable,
      onShape: (id, geometry) => {
        const old = edits.shapes.find((f) => f.id === id);
        if (old) void edits.save(id, { kind: old.kind, geometry, properties: old.properties });
        else if (tool !== "select" && tool !== "building_removed") {
          const properties = tool === "building_added" ? { class: klass, subtype, households } : tool === "road" ? { road_class: roadClass } : tool === "land_class" ? { land_class: landClass } : {};
          void edits.save(id, { kind: tool, geometry, properties });
        }
      },
    });
  }, [edits, editable, geometryKey, tool, klass, subtype, households, roadClass, landClass, setMap, study.layers, study.site, study.status]);

  const reason = edits.runReason || (!study.runId ? "Open a run first." : "");
  return <>
    <PageHead page="community" n={3} title="Edit the twin" question="What needs correcting on the map?" />
    <div data-testid="twin-toolbar" className="twin-toolbar">
      <p className="note">{VISIBILITY_NOTE}</p>
      <div className="modes">{TOOLS.map(([id, name]) => <button key={id} aria-pressed={tool === id} title={TOOL_HELP[id]} disabled={!site || edits.pending > 0} onClick={() => setTool(id)}>{name}</button>)}</div>
      <p className="note" data-testid="tool-help">{TOOL_HELP[tool]}</p>
      {tool === "building_added" && <div className="row">
        <label>Class <select value={klass} onChange={(e) => { setKlass(e.target.value); setSubtype(SUBTYPES[e.target.value][0]); setHouseholds(e.target.value === "residential" ? 1 : 0); }}>{Object.keys(SUBTYPES).map((c) => <option key={c}>{c}</option>)}</select></label>
        <label>Type <select value={subtype} onChange={(e) => setSubtype(e.target.value)}>{SUBTYPES[klass].map((s) => <option key={s}>{s}</option>)}</select></label>
        <label>Households <input type="number" min={0} max={100} step={1} value={households} onChange={(e) => setHouseholds(Number(e.target.value))} /></label>
      </div>}
      {tool === "road" && <label>Road class <select value={roadClass} onChange={(e) => setRoadClass(e.target.value)}>{ROAD_CLASSES.map((c) => <option key={c}>{c}</option>)}</select></label>}
      {tool === "land_class" && <label>Land class <select value={landClass} onChange={(e) => setLandClass(e.target.value)}>{LAND_CLASSES.map((c) => <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}</select></label>}
      {edits.error && <div className="error" role="alert">{edits.error}</div>}
      {/* held for the top bar's one run */}
      <div className="row"><button className="primary" disabled={Boolean(reason)} onClick={() => {
        const c = twinChange(edits);
        if (c) study.stage(c);
      }}>Keep my edits</button><span className="note">{reason}</span></div>
    </div>
    <PlannedHere page="community" tab="edit-the-twin" />
    <ScrollBox label="Your site edits"><EditRows edits={edits} /></ScrollBox>
  </>;
}
