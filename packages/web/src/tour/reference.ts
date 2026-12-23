// Vite emits its compressed responses as assets; neither these nor this index load before a tour.
// In particular Risks, Field plan and the 3D view must never compute on a cache miss.
import { REFERENCE_RUN, REFERENCE_SITE } from "./state";
import type { RunStatus, RunSummary, SiteResponse, Study } from "../types";

interface Recorded { url: string; status: number; type: string | null }
const records = import.meta.glob<Recorded>(["../../example/*.json", "!../../example/ids.json"], { eager: true, import: "default" });
const files = import.meta.glob<string>("../../example/*.gz", { eager: true, query: "?url", import: "default" });
const byPath = new Map(Object.entries(records).map(([file, metadata]) => [metadata.url, { ...metadata, file: files[file.replace(/\.json$/, ".gz")] }]));
let terrainImage: Promise<string> | undefined;

export async function referenceResponse(path: string): Promise<Response> {
  // The example holds no list of studies: its one study card is built from the same saved
  // site and run used by every page.
  if (/^\/api\/(studies|runs)(\?|$)/.test(path)) {
    const [siteDoc, runDoc] = await Promise.all([
      referenceResponse(`/api/sites/${REFERENCE_SITE}`).then((r) => r.json()) as Promise<SiteResponse>,
      referenceResponse(`/api/runs/${REFERENCE_RUN}`).then((r) => r.json()) as Promise<RunStatus>,
    ]);
    const s = siteDoc.site, r = runDoc.run;
    const study: Study = {
      site_id: REFERENCE_SITE, site_hash: null, name: s.name, iso3: s.country?.value ?? null,
      admin1: s.province?.value ?? null, admin2: s.district?.value ?? null, admin3: null,
      area_km2: s.area_km2?.value ?? null, entry_mode: s.entry_mode,
      created_at: r.created_at, run_count: 1, last_run_at: r.created_at,
      last_run: REFERENCE_RUN, last_status: r.status,
      centroid_lon: s.centroid.lon, centroid_lat: s.centroid.lat,
    };
    const run: RunSummary = { ...study, run_id: REFERENCE_RUN, status: r.status, profile: r.profile };
    return Response.json(path.startsWith("/api/studies") ? { studies: [study] } : { runs: [run] });
  }
  const record = byPath.get(path);
  if (!record) return new Response(JSON.stringify({ message: "This detail is not in the saved reference study." }), { status: 404 });
  const raw = await fetch(record.file);
  if (!raw.ok || !raw.body) throw new Error("Reference study unavailable");
  const received = await raw.arrayBuffer();
  const magic = new Uint8Array(received, 0, Math.min(2, received.byteLength));
  // Static servers may already send Content-Encoding: gzip, which fetch decodes.
  const data = magic[0] === 0x1f && magic[1] === 0x8b
    ? await new Response(new Blob([received]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer()
    : received;
  if (/\/model3d(?:\?|$)/.test(path)) {
    const doc = JSON.parse(new TextDecoder().decode(data));
    if (doc.terrain?.image) {
      terrainImage ??= referenceResponse(doc.terrain.image).then((response) => response.blob()).then((blob) => URL.createObjectURL(blob));
      doc.terrain.image = await terrainImage;
    }
    return Response.json(doc);
  }
  return new Response(data, { status: record.status, headers: { "Content-Type": record.type ?? "application/json" } });
}
