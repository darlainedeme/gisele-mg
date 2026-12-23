import type { LensGap } from "./answers";
import type { TwinFeature, TwinShape } from "./twinEdits";
import type { HouseholdTypes } from "./householdTypes";
import type { DemandClasses } from "./demandClasses";
import type { AlternativesAnswer, MotorsAnswer } from "./pages/networkFields";
import type { StoredLayers } from "./pages/storedLayers";
import type { RunLayerManifest } from "./runLayers";
import type { RanksResponse } from "./ranks";
import type { RwiMapResponse } from "./rwiMap";
import type { ServedAreasResponse } from "./servedAreas";
import type { CorridorAnswer } from "./pages/gridCorridor";
import type { FindAnswer, FindConfig, FindQuery, Province, StudyEstimate, Unit } from "./findSites";
import type { Lens } from "./types";
// A thin client for the API. The web app is served by the same origin
// (gisele serve), so paths are relative;
// VITE_API_BASE points a separately hosted build at the API.

import type {
  AcrossLens,
  AcrossView,
  AssumptionRow,
  AssumptionSet,
  BatchSummary,
  BatchTable,
  PortfolioReportJob,
  Comparison,
  Config,
  Dataset,
  FC,
  DrePanel,
  FieldPlan,
  FieldUploadRow,
  FieldValidation,
  RiskRegister,
  GraphExport,
  History,
  RunParams,
  RunStatus,
  RunSummary,
  Study as SavedStudy,
  SiteResponse,
} from "./types";
import type { Minigrids } from "./minigrids";
import type { Model3D } from "./model3d/scene";
import type { Seen } from "./seen";
import type { LandChange } from "./pages/landChange";
import type { DemandDay } from "./pages/demandDay";
import type { DemandSurface, DemandYears } from "./pages/demandBreakdown";
import { runsQuery } from "./runsQuery";
import type { PlannedGrid } from "./plannedGrid";
import type { PvSiting } from "./pvLayout";
import type { SiteContext } from "./siteContext";
import type { HouseholdPage, HouseholdRow } from "./pages/HouseholdRecord";
import { isApiUrl } from "./apiUrl";
import { assertTourRead, tourIsReadOnly, REFERENCE_RUN, REFERENCE_SITE } from "./tour/state";

const BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

/** The API's address: VITE_API_BASE, or the page's own origin. */
export function apiBase(): string {
  return BASE || window.location.origin;
}

/** Whether a URL goes to this tool's API. */
export function isApi(url: string): boolean {
  return isApiUrl(url, BASE);
}

// every request goes to the app's own host (the API serves the pages, the layers, the tiles and the
// basemap); errors name it, so a filtered network says where it failed instead of leaving a spinner
export const apiHost: string = new URL(BASE || window.location.origin).host;

/** An API path as an absolute URL on the API's host (for MapLibre and PMTiles). */
export function apiUrl(path: string): string {
  return new URL(path, BASE || window.location.href).href;
}

const TIMEOUT_MS = 20000;

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(`${apiHost} answered ${status}: ${describe(detail) || "request failed"}`);
    this.status = status;
    this.detail = detail;
  }
}

/** The API's host did not answer at all (blocked, offline, or too slow). */
/** The tool's server gave no answer: said plainly, with what happened in brackets for whoever
 * reports it. */
export class NetError extends Error {
  constructor(reason: string) {
    super(`The tool's server did not answer (${apiHost}, ${reason}). Check the connection and try again.`);
  }
}

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const d = detail as Record<string, unknown>;
    if (typeof d.refused === "string") return d.refused;
    if (typeof d.message === "string") return d.message;
    if (Array.isArray(d.detail)) return "the request was not valid";
  }
  return "";
}

// A host can hold about one request in 250 for over two minutes before it reaches the app. So a status
// or polling GET whose answer has not started in 8 s is sent again, up to 3 more times after 0.5, 1
// and 2 s, each retry logged with its time and endpoint, and an answer already arriving is never
// cut. A GET slow by design waits longer and is not sent again at once. A request that creates or
// reruns a run is sent once: POST /api/runs returns a finished run with the same key but starts a
// second one while the first is still running, so it is not idempotent on the run key, and POST
// /api/sites makes a new site every time.
export const FIRST_BYTE_MS = 8000;
export const GET_RETRIES = 3;
export const BACKOFF_MS = [500, 1000, 2000];

class Stalled extends Error {}

// slow by design, with no fast retry: a site's history (#/context/2) is computed on its first
// request, in about 10 to 20 s, then read from the site store. The report's HTML and PDF wait a
// minute. Timing every GET the pages make found no other over 5 s.
export const HISTORY_WAIT_MS = 30000;
export const REPORT_WAIT_MS = 60000;
// a batch's portfolio table, read from every run of the batch the first time
export const BATCH_WAIT_MS = 60000;

// Keep endpoint selection and backoffs aligned with gisele.api.http_retry.policy_for.
// Non-GETs retain the web client's existing wait and are always sent once.
function policyFor(path: string, method: string): { waitMs: number; retries: number } {
  if (method !== "GET") return { waitMs: TIMEOUT_MS, retries: 0 };
  const endpoint = path.split("?")[0];
  if (/\/api\/runs\/[^/]+\/report\.(html|pdf)$/.test(endpoint)) {
    return { waitMs: REPORT_WAIT_MS, retries: 0 };
  }
  if (/\/api\/runs\/[^/]+\/history$/.test(endpoint)) {
    return { waitMs: HISTORY_WAIT_MS, retries: 0 };
  }
  return { waitMs: FIRST_BYTE_MS, retries: GET_RETRIES };
}

// `view` is the Study options board's view rows that are on (views.ts, viewQuery): the
// report draws those lines; without it the server draws its defaults
function reportPath(runId: string, format: "html" | "pdf", lens: string, download = false, view?: string): string {
  const q = new URLSearchParams({ lens });
  if (download && format === "html") q.set("download", "true");
  if (view !== undefined) q.set("view", view);
  return `/api/runs/${runId}/report.${format}?${q.toString()}`;
}

export function reportUrl(runId: string, format: "html" | "pdf", lens: string, download = false, view?: string): string {
  return apiUrl(reportPath(runId, format, lens, download, view));
}

export interface RetryEntry {
  at: string;
  method: string;
  endpoint: string;
  attempt: number;
  waitMs: number;
  reason: string;
}

// the retries this page made, newest last (for the console and the tests)
export const retryLog: RetryEntry[] = [];

function logRetry(entry: RetryEntry): void {
  retryLog.push(entry);
  if (retryLog.length > 200) retryLog.shift();
  console.warn(
    `GISEle-L retry ${entry.at} ${entry.method} ${entry.endpoint}: ${entry.reason}; ` +
      `attempt ${entry.attempt + 1} after ${entry.waitMs / 1000} s`,
  );
}

const pause = (ms: number) => new Promise<void>((done) => window.setTimeout(done, ms));

// Only failures before an answer starts use the polling backoffs. HTTP errors and
// failures while reading an answer already in flight are returned to the caller.
class NetworkFailure extends NetError {}

async function call<T>(path: string, init?: RequestInit, waitMs?: number): Promise<T> {
  return request(path, init, readJson<T>, waitMs);
}

async function request<T>(
  path: string,
  init: RequestInit | undefined,
  read: (res: Response) => Promise<T>,
  waitMs?: number,
): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  assertTourRead(method);
  if (tourIsReadOnly() && (path.startsWith(`/api/runs/${REFERENCE_RUN}`) || path.startsWith(`/api/sites/${REFERENCE_SITE}`) || /^\/api\/(studies|runs)(\?|$)/.test(path))) {
    const { referenceResponse } = await import("./tour/reference");
    return read(await referenceResponse(path));
  }
  const policy = waitMs === undefined ? policyFor(path, method) : { waitMs, retries: 0 };
  for (let attempt = 0; ; attempt++) {
    try {
      return await once(path, init, read, policy.waitMs, policy.retries ? TIMEOUT_MS : policy.waitMs);
    } catch (e) {
      if (!(e instanceof Stalled || e instanceof NetworkFailure)) throw e;
      const reason = e instanceof Stalled ? `no answer in ${policy.waitMs / 1000} s` : e.message;
      if (attempt >= policy.retries) {
        if (e instanceof NetworkFailure) throw e;
        throw new NetError(`${reason}${attempt ? `, ${attempt + 1} times` : ""}`);
      }
      const waitMs = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
      logRetry({
        at: new Date().toISOString(),
        method,
        endpoint: path.split("?")[0],
        attempt: attempt + 1,
        waitMs,
        reason,
      });
      await pause(waitMs);
    }
  }
}

async function once<T>(
  path: string,
  init: RequestInit | undefined,
  read: (res: Response) => Promise<T>,
  firstByteMs: number,
  wholeMs: number = TIMEOUT_MS,
): Promise<T> {
  assertTourRead(init?.method ?? "GET");
  const ctl = new AbortController();
  const cancel = () => ctl.abort();
  init?.signal?.addEventListener("abort", cancel);
  if (init?.signal?.aborted) ctl.abort();
  let stalled = false;
  let answered = false;
  const first = window.setTimeout(() => {
    stalled = true;
    ctl.abort();
  }, firstByteMs);
  const whole = window.setTimeout(() => ctl.abort(), wholeMs);
  try {
    const res = await fetch(BASE + path, { ...init, signal: ctl.signal });
    answered = true;
    window.clearTimeout(first);
    return await read(res);
  } catch (e) {
    if (init?.signal?.aborted || e instanceof ApiError) throw e;
    const aborted = e instanceof DOMException && e.name === "AbortError";
    if (aborted && stalled) throw new Stalled(path);
    const reason = aborted ? `no answer in ${wholeMs / 1000} s` : e instanceof Error ? e.message : String(e);
    if (!answered && !aborted) throw new NetworkFailure(reason);
    throw new NetError(reason);
  } finally {
    init?.signal?.removeEventListener("abort", cancel);
    window.clearTimeout(first);
    window.clearTimeout(whole);
  }
}

async function readJson<T>(res: Response): Promise<T> {
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : body ?? text.slice(0, 200);
    // no key, or the wrong one: the page asks for it in the server's words
    throw new ApiError(res.status, detail);
  }
  if (body === null && text) throw new ApiError(res.status, "the answer was not JSON (a proxy page?)");
  return body as T;
}

/** What `GET /api/runs/{id}/supply/selected` says of the figures it serves: the engine to name on
 * the page, the stored file read, the state, and the step whose hourly table and download go with
 * them, with that step's engine and, where it is not the figures' own, the line that says so. */
export interface SupplySelected {
  engine: "preview" | "detailed";
  source: string;
  file: string;
  state: "pending" | "running" | "ready" | "failed" | "unavailable";
  tables: { step: string; engine: "preview" | "detailed"; note: string | null };
}

/** A file the server hands out as an attachment: its bytes, and the name it gives it. */
export interface Attachment {
  blob: Blob;
  name: string | null;
}

async function readAttachment(res: Response): Promise<Attachment> {
  // an error answers in JSON, its detail said as every other request says it
  if (!res.ok) return readJson<never>(res);
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? null;
  return { blob: await res.blob(), name };
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  // Newest country batches and the pooled pipeline schedule. Across reads up to twelve batch
  // tables, so give it the batch wait.
  across: (lens: AcrossLens) => call<AcrossView>(`/api/across?lens=${lens}`, undefined, BATCH_WAIT_MS),
  // the batches the page shows (`batchesOf`), so a newer batch landing after the page loaded never
  // changes the file
  acrossScheduleUrl: (lens: AcrossLens, batches: string[] = []) =>
    apiUrl(`/api/across/schedule.csv?lens=${lens}${batches.length ? `&batches=${batches.map(encodeURIComponent).join(",")}` : ""}`),
  households: (runId: string, bundle: string, query: { offset: number; year: number; draw: number | null; sort: keyof HouseholdRow; descending: boolean }) =>
    call<HouseholdPage>(`/api/runs/${encodeURIComponent(runId)}/households?bundle=${encodeURIComponent(bundle)}&offset=${query.offset}&year=${query.year}&sort=${query.sort}&descending=${query.descending}${query.draw === null ? "" : `&draw=${query.draw}`}`),
  // productive use v2, the preview behind the productive page's switch Network's motors with their
  // locations and reasons, and the evaluated options with one option's route on request
  networkMotors: (runId: string, lens: string) =>
    call<MotorsAnswer>(`/api/runs/${encodeURIComponent(runId)}/network/motors?lens=${encodeURIComponent(lens)}`),
  networkAlternatives: (runId: string, lens: string, option?: string) =>
    call<AlternativesAnswer & { geometry?: FC | null }>(
      `/api/runs/${encodeURIComponent(runId)}/network/alternatives?lens=${encodeURIComponent(lens)}${option ? `&option=${encodeURIComponent(option)}` : ""}`,
    ),
  // every vector layer the run stored under a lens, without its geometry
  storedLayers: (runId: string, lens: string) =>
    call<StoredLayers>(`/api/runs/${encodeURIComponent(runId)}/layers?lens=${encodeURIComponent(lens)}`),
  // Community's public facilities: people per facility and the nearest outside the outline
  communityFacilities: (runId: string) => call<Record<string, unknown>>(`/api/runs/${encodeURIComponent(runId)}/community/facilities`),
  // every productive activity the run assumes will start, for the cards' year the cards' year when
  // no year is given; any of the answer's `years` with one
  productiveActivities: (runId: string, year?: number) =>
    call<unknown>(`/api/runs/${encodeURIComponent(runId)}/productive/activities${year === undefined ? "" : `?year=${year}`}`),
  // Demand's Households by group: block 3's stored households summed by group, no household in
  // it
  householdsByType: (runId: string, bundle: string, year: number) =>
    call<HouseholdTypes>(`/api/runs/${encodeURIComponent(runId)}/households/by-type?bundle=${encodeURIComponent(bundle)}&year=${year}`),
  // each customer class's appliances and each public facility kind's day, the median draw, for year
  // 1 or 5
  demandClasses: (runId: string, year: number) =>
    call<DemandClasses>(`/api/runs/${encodeURIComponent(runId)}/demand/classes?year=${year}`),
  productiveStored: (runId: string) =>
    call<Record<string, unknown>>(`/api/runs/${encodeURIComponent(runId)}/productive`),
  productiveV2: (runId: string, body: { pins: Record<string, unknown>[]; overrides: Record<string, number> }) =>
    call<Record<string, unknown>>(`/api/runs/${runId}/productive_v2?async=true`, json(body)),
  config: () => call<Config>("/api/config"),
  // the latest runs of studies; `internal` adds the smoke, probe and test runs, and `status` keeps
  // one status: both filter before the server caps the list at 50
  runs: (internal = false, status?: string) => call<{ runs: RunSummary[] }>(`/api/runs${runsQuery(internal, status)}`),
  // two runs side by side
  compare: (a: string, b: string) =>
    call<Comparison>(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
  // saved studies, a site and its runs, to group and sort studies only, unless `internal` adds the
  // smoke, probe and test runs
  studies: (internal = false) => call<{ studies: SavedStudy[] }>(`/api/studies${internal ? "?internal=1" : ""}`),
  // block 13's batches: the list, and a batch's portfolio table, built from its runs the first time
  // (a minute, no fast retry), kept once every site is final
  batches: () => call<{ batches: BatchSummary[] }>("/api/batches"),
  batch: (batchId: string) => call<BatchTable>(`/api/batches/${batchId}`, undefined, BATCH_WAIT_MS),
  batchCsvUrl: (batchId: string, threshold: number | null) =>
    apiUrl(`/api/batches/${batchId}/portfolio.csv${threshold === null ? "" : `?threshold=${threshold}`}`),
  // the portfolio report as a zip: ask for it, read its job, download it
  batchReport: (batchId: string, lens: string, top: number, threshold: number | null) =>
    call<PortfolioReportJob>(
      `/api/batches/${batchId}/report?lens=${lens}&top=${top}${threshold === null ? "" : `&threshold=${threshold}`}`,
      { method: "POST" },
      BATCH_WAIT_MS,
    ),
  batchReportStatus: (batchId: string, key: string) => call<PortfolioReportJob>(`/api/batches/${batchId}/report/${key}`),
  batchReportUrl: (batchId: string, key: string) => apiUrl(`/api/batches/${batchId}/report/${key}/download`),
  search: (q: string) =>
    call<{ results: SearchHit[]; attribution: string | null }>(`/api/search?q=${encodeURIComponent(q)}`),
  createSite: (body: SiteRequest) => call<SiteResponse>("/api/sites", json(body)),
  uploadSite: (file: File, extra: { crs?: string; name?: string; as_of_year?: number | null }) => {
    const form = new FormData();
    form.append("file", file);
    if (extra.crs) form.append("crs", extra.crs);
    if (extra.name) form.append("name", extra.name);
    if (extra.as_of_year) form.append("as_of_year", String(extra.as_of_year));
    return call<SiteResponse>("/api/sites/upload", { method: "POST", body: form });
  },
  site: (siteId: string) => call<SiteResponse>(`/api/sites/${siteId}`),
  // a study's new name: only the registry's name changes, never a key
  renameSite: (siteId: string, name: string) =>
    call<SiteResponse>(`/api/sites/${encodeURIComponent(siteId)}`, { ...json({ name }), method: "PATCH" }),
  // `who`: the author whose site edits the run takes (Edit the twin); without one the server runs
  //        no site edits, as before
  startRun: (siteId: string, params: Partial<RunParams>, who?: string) =>
    call<{ run_id: string; cached: boolean }>("/api/runs", json(who ? { site_id: siteId, params, who } : { site_id: siteId, params })),
  run: (runId: string) => call<RunStatus>(`/api/runs/${runId}`),
  gridPlanned: (runId: string) => call<PlannedGrid>(`/api/runs/${runId}/grid-planned`),
  // the site's context lines, read on request and kept
  siteContext: (runId: string) => call<SiteContext>(`/api/runs/${runId}/site-context`, undefined, REPORT_WAIT_MS),
  pvSiting: (runId: string) => call<PvSiting>(`/api/runs/${runId}/pv-siting`),
  // the 3D view's heights and ground: the first read of a site takes seconds
  model3d: (runId: string, lens: Lens = "planner") => call<Model3D>(`/api/runs/${runId}/model3d?lens=${lens}`, undefined, REPORT_WAIT_MS),
  // Seen and said: read from public services on request, seconds at first
  seen: (runId: string) => call<Seen>(`/api/runs/${runId}/seen`, undefined, REPORT_WAIT_MS),
  // land-cover change and the crops near the site, read on request
  landChange: (runId: string) => call<LandChange>(`/api/runs/${runId}/land-change`, undefined, REPORT_WAIT_MS),
  // the run's map layers: rasters as PMTiles with legends, Wealth's cells as vectors, each with the
  // sub-pages that switch it on; read once a run, never computed on open by the page (the
  // background pass draws them with the run)
  // `again`: asked before, so answered at once ("computing") rather than held while the run's
  // background pass draws them
  mapLayers: (runId: string, again = false) =>
    call<RunLayerManifest>(`/api/runs/${runId}/map-layers${again ? "?async=true" : ""}`, undefined, REPORT_WAIT_MS),
  // the ranks: the site among its district's, province's and country's DRE Atlas settlements
  ranks: (runId: string) => call<RanksResponse>(`/api/runs/${runId}/ranks`, undefined, REPORT_WAIT_MS),
  // The country's atlas settlements with their relative wealth index, for Wealth's map
  rwiMap: (iso3: string) => call<RwiMapResponse>(`/api/ranks/${encodeURIComponent(iso3)}/rwi-map`, undefined, REPORT_WAIT_MS),
  gridCorridor: (runId: string, q: { route: string | null; band: number; lens: string }, signal?: AbortSignal) => {
    const p = new URLSearchParams({ band_km: String(q.band), lens: q.lens });
    if (q.route) p.set("route", q.route);
    return call<CorridorAnswer>(`/api/runs/${runId}/grid-corridor?${p.toString()}`, signal ? { signal } : undefined, REPORT_WAIT_MS);
  },
  // Served today read per lit area: one reading per area from block 2's stored buildings
  servedAreas: (runId: string) => call<ServedAreasResponse>(`/api/runs/${runId}/served-areas`, undefined, REPORT_WAIT_MS),
  // Demand's day with productive use as its own class, computed on request from the stored outputs
  demandDay: (runId: string, bundle: string) =>
    call<DemandDay>(`/api/runs/${runId}/demand/day?bundle=${encodeURIComponent(bundle)}`),
  // a bundle's kWh in each project year by class, productive use's parts and end use, as
  // the run stored them, or `not_stored` on a run from before
  demandYears: (runId: string, bundle: string) =>
    call<DemandYears>(`/api/runs/${runId}/demand/years?bundle=${encodeURIComponent(bundle)}`),
  // the heat map of one project year, each 100 m square's kWh by class
  demandSurface: (runId: string, year: number, bundle: string) =>
    call<DemandSurface>(`/api/runs/${runId}/demand/surface?year=${year}&bundle=${encodeURIComponent(bundle)}`),
  // block 7's recommended plot pinned in a new run, the one the lens on screen recommends
  applyMove: (runId: string, lens?: string) =>
    call<{ run_id: string; cached: boolean }>(
      `/api/runs/${runId}/move${lens ? `?lens=${lens}` : ""}`,
      { method: "POST" },
    ),
  // a step's output by its stored name: `block6@planner` reads that lens's branch
  block: (runId: string, block: string) => call<unknown>(`/api/runs/${runId}/blocks/${block}`),
  // Supply's figures as the page shows them: the detailed sizing once it is ready for the
  // lens, else block 6's preview, at an address of their own that names the engine; never cached,
  // so the same call turns to the detailed figures
  supplySelected: (runId: string, lens: Lens) =>
    call<Record<string, unknown> & { supply: SupplySelected }>(
      `/api/runs/${runId}/supply/selected?lens=${lens}`,
    ),
  // a step's output as it may be downloaded: made on the server from the stored output, every list
  // of buildings as its totals in 100 m cells, no id that names a building or a household, no
  // coordinate but the site's own
  stepDownload: (runId: string, step: string) =>
    request(`/api/runs/${runId}/download/${encodeURIComponent(step)}`, undefined, readAttachment),
  blockIndex: (runId: string, block: string) =>
    call<{ layers: string[]; files: string[] }>(`/api/runs/${runId}/blocks/${block}/index`),
  // a JSON file a step wrote beside its output (MicroGridsPy's re-cost of the verdict)
  blockFile: (runId: string, block: string, name: string) =>
    call<Record<string, unknown>>(`/api/runs/${runId}/blocks/${block}/file/${name}`),
  layer: (runId: string, block: string, name: string) =>
    call<FC>(`/api/runs/${runId}/layers/${block}/${name}`),
  ledger: (runId: string) => call<{ datasets: Dataset[] }>(`/api/runs/${runId}/ledger`),
  // each activity's business case as the run stored it, at the tariff the lens's block 9 bills a
  // productive kWh at, and each activity's bill
  productiveCases: (runId: string, lens?: string) =>
    call<Record<string, unknown>>(`/api/runs/${runId}/productive_cases${lens ? `?lens=${lens}` : ""}`),
  // every input the run used, as the lens on screen used them
  assumptions: (runId: string, lens?: string) =>
    call<{ rows: AssumptionRow[]; total: number; edited: number; sections: Record<string, string> }>(
      `/api/runs/${runId}/assumptions${lens ? `?lens=${lens}` : ""}`,
    ),
  assumptionsCsvUrl: (runId: string, lens?: string) =>
    `${BASE}/api/runs/${runId}/assumptions.csv${lens ? `?lens=${lens}` : ""}`,
  assumptionsCsv: async (runId: string, lens?: string): Promise<string> => {
    const res = await fetch(`${BASE}/api/runs/${runId}/assumptions.csv${lens ? `?lens=${lens}` : ""}`);
    if (!res.ok) throw new ApiError(res.status, await res.text());
    return res.text();
  },
  importAssumptions: (text: string) => call<AssumptionSet>("/api/assumptions/import", json({ text })),
  // the full CSV back onto a run: the new run, its key and what re-runs
  importRunAssumptions: (runId: string, text: string, start = true, lens?: string) =>
    call<{
      run_id?: string;
      cached?: boolean;
      run_key: string;
      same_run_key: boolean;
      changed: string[];
      recompute: string[];
      errors: string[];
    }>(`/api/runs/${runId}/assumptions`, json({ text, start, lens })),
  graph: (incomeFeedback = false) => call<GraphExport>(incomeFeedback ? "/api/graph?income_feedback=true" : "/api/graph"),
  // a named sensitivity that is a run of its own, found by its key, never started here (the verdict
  // with the served buildings excluded)
  sensitivity: (runId: string, name: string) =>
    call<import("./pages/servedRule").ServedLookup>(`/api/runs/${runId}/sensitivities/${name}`),
  table: (runId: string, block: string, name: string) =>
    call<{ columns: string[]; rows: number; data: Record<string, (number | string | null)[]> }>(
      `/api/runs/${runId}/blocks/${block}/table/${name}`,
    ),
  // the verdict's figures, MicroGridsPy's once done, else the preview's with "preview sizing,
  // MicroGridsPy pending" on every row (the preview-first design) how this place has changed, from
  // the site store once computed the DRE Atlas: the settlements in view and a run's panel
  dreSettlements: (bbox: [number, number, number, number]) =>
    call<GeoJSON.FeatureCollection & { release?: string; truncated?: boolean; too_large?: boolean; count?: number }>(
      `/api/dre/settlements?bbox=${bbox.map((x) => x.toFixed(5)).join(",")}`,
    ),
  // The outline the site would be made from these settlement atlas picks, with block 0's refusal
  // and warnings as creating it would give them; one path for preview and creation
  dreStudyArea: (dreIds: string[]) => call<StudyArea>("/api/dre/study-area", json({ dre_ids: dreIds })),
  dre: (runId: string) => call<DrePanel>(`/api/runs/${runId}/dre`),
  // Find sites: the filters, a country's regions, the screened rows, the same rows as CSV, and a
  // study's estimate before it starts
  findSitesConfig: () => call<FindConfig>("/api/find-sites/config"),
  findSitesRegions: (iso3: string, unit?: Unit | null) =>
    call<{ iso3: string; unit: Unit; version: string; provinces: Province[] }>(
      `/api/find-sites/regions?iso3=${encodeURIComponent(iso3)}${unit ? `&unit=${encodeURIComponent(unit)}` : ""}`,
    ),
  findSites: (q: FindQuery) => call<FindAnswer>("/api/find-sites", json(q)),
  findSitesCsv: (q: FindQuery) => request("/api/find-sites.csv", json(q), readAttachment),
  findSitesEstimate: (iso3: string, dreId: string, unit?: Unit | null) =>
    call<StudyEstimate>(
      `/api/find-sites/${encodeURIComponent(dreId)}/estimate?iso3=${encodeURIComponent(iso3)}${unit ? `&unit=${encodeURIComponent(unit)}` : ""}`,
    ),
  minigrids: (runId: string) => call<Minigrids>(`/api/runs/${runId}/minigrids`),
  history: (runId: string) => call<History>(`/api/runs/${runId}/history`),
  report: (runId: string, format: "html" | "pdf", lens: string, download = false, signal?: AbortSignal, view?: string) =>
    request(reportPath(runId, format, lens, download, view), { signal }, async (res) => {
      if (!res.ok) await readJson(res);
      return res.blob();
    }),
  // the Business model's Bankability sub-page (docs/bankability-spec.md, A to H): read only on the
  // run; the default answer with no terms (kept per deploy), D's what-if loan terms only when a
  // reader edits them. The verdict reads the same default answer for its split of the gap between
  // the lenses; one entry serves both
  bankability: (runId: string, terms: Record<string, string | number> = {}) => {
    const qs = new URLSearchParams(Object.entries(terms).map(([k, v]) => [k, String(v)]));
    const q = qs.toString();
    return call<{ status?: string; lens_gap?: LensGap } & Record<string, unknown>>(
      `/api/runs/${runId}/bankability${q ? `?${q}` : ""}`,
    );
  },
  // block 10, the risk register: thresholds edited in place as t.<name>
  risks: (runId: string, lens: string, thresholds: Record<string, number>, closed: string[]) => {
    const qs = new URLSearchParams({ lens });
    for (const [k, v] of Object.entries(thresholds)) qs.set(`t.${k}`, String(v));
    if (closed.length) qs.set("closed", closed.join(","));
    return call<RiskRegister>(`/api/runs/${runId}/risks?${qs.toString()}`);
  },
  // block 11, the field plan: the plan redrawn by the days, the team and the dropped items; the
  // return files validated and stored; the re-run with field values
  siteFeatures: (site: string, who: string) => call<{ features: TwinFeature[] }>(`/api/sites/${encodeURIComponent(site)}/features?${new URLSearchParams({ who })}`),
  addFeature: (site: string, shape: TwinShape & { who: string }) => call<{ feature: TwinFeature }>(`/api/sites/${encodeURIComponent(site)}/features`, json(shape)),
  patchFeature: (site: string, id: string, shape: { who: string; geometry: GeoJSON.Geometry; properties: Record<string, unknown> }) => call<{ feature: TwinFeature }>(`/api/sites/${encodeURIComponent(site)}/features/${encodeURIComponent(id)}`, { ...json(shape), method: "PATCH" }),
  deleteFeature: (site: string, id: string, who: string) => call<{ deleted: string }>(`/api/sites/${encodeURIComponent(site)}/features/${encodeURIComponent(id)}?${new URLSearchParams({ who })}`, { method: "DELETE" }),
  editsRerun: (run: string, who: string) => call<{ run_id: string }>(`/api/runs/${encodeURIComponent(run)}/edits/rerun`, json({ who })),
  fieldPlan: (runId: string, q: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== "") qs.set(k, String(v));
    return call<FieldPlan>(`/api/runs/${runId}/fieldplan?${qs.toString()}`);
  },
  fieldUpload: (runId: string, body: { kind: string; text: string; filename?: string; who?: string }) =>
    call<{ validation: FieldValidation; upload: FieldUploadRow | null }>(
      `/api/runs/${runId}/fieldplan/uploads`,
      json(body),
    ),
  fieldUploads: (runId: string) => call<{ uploads: FieldUploadRow[] }>(`/api/runs/${runId}/fieldplan/uploads`),
  fieldRerun: (runId: string, uploadIds: string[]) =>
    call<{ run_id: string; cached: boolean; applied: string[]; desk_run: string }>(
      `/api/runs/${runId}/fieldplan/rerun`,
      json({ upload_ids: uploadIds }),
    ),
  fieldCompare: (deskRun: string, fieldRun: string) =>
    call<{ rows: { lens: string; key: string | null; figure: string; unit: string | null; desk: number | null; field: number | null; difference: number | null }[] }>(
      `/api/runs/${deskRun}/fieldplan/compare?field=${fieldRun}`,
    ),
  verdictCsvUrl: (runId: string) => `${BASE}/api/runs/${runId}/verdict.csv`,
  profileCsvUrl: (runId: string, bundle: string, year: number) =>
    `${BASE}/api/runs/${runId}/profile.csv?bundle=${bundle}&year=${year}`,
  // the run's modelled households, one row each with its building and coordinates (the
  // export): granular view only, the route answers 403 in the release view
  householdsCsvUrl: (runId: string, bundle: string, draw: number | null, year: number) =>
    `${BASE}/api/runs/${encodeURIComponent(runId)}/households.csv?bundle=${encodeURIComponent(bundle)}${draw === null ? "" : `&draw=${draw}`}&year=${year}`,
};

export interface SiteRequest {
  mode: "draw" | "point_radius" | "point_cluster" | "search" | "dre_atlas";
  // the DRE Atlas settlement the site starts from (its outline, or the edited one)
  dre_id?: string;
  // Settlement atlas picks the server combines into one outline, or refuses
  dre_ids?: string[];
  geometry?: GeoJSON.Geometry;
  point?: [number, number];
  radius_m?: number;
  name?: string | null;
  as_of_year?: number | null;
  source_label?: string | null;
  // false fixes the site and starts no run; the server's default starts one
  auto_run?: boolean;
}

/** The study area: the combined outline of the picked settlement atlas entries, as the server makes
 * it for the site, with its settlements, area, largest gap and warnings. */
export interface StudyArea {
  geometry: GeoJSON.Polygon | GeoJSON.MultiPolygon;
  name: string;
  combined: boolean;
  anchor_id: string;
  dre_ids: string[];
  settlements: { dre_id: string; name: string; iso3: string; release: string | null; distance_km: number }[];
  area_km2: number;
  largest_gap_m: number;
  radius_km: number;
  source_label: string;
  source: string;
  buildings: number | null;
  warnings: string[];
}

export interface SearchHit {
  name: string;
  display_name: string;
  lat: number;
  lon: number;
  bbox: [number, number, number, number] | null; // west, south, east, north
  category: string | null;
  type: string | null;
  osm: string;
  country_code: string | null;
  geojson: GeoJSON.Geometry | null;
  // a place (zoom 14), an address (16) or coordinates (15)
  kind?: "place" | "address" | "coordinates" | "dre";
  dre_id?: string; // a DRE Atlas settlement
  zoom?: number;
  note?: string | null; // coordinates read in the other order, and why
}
