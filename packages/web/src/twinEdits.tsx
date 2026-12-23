import { api, ApiError } from "./api";
import type { PendingChange } from "./pending";
import type { RunParams } from "./types";

export type TwinKind = "building_added" | "building_removed" | "road" | "land_class" | "pv_area";
export interface TwinShape {
  kind: TwinKind;
  geometry: GeoJSON.Geometry;
  properties: Record<string, unknown>;
}
export interface TwinFeature extends TwinShape {
  id: string;
  who?: string;
  created?: string;
}
export const ROAD_CLASSES = ["motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "service", "track"];
export const LAND_CLASSES = ["no_go_grid", "no_go_pv", "trees", "water", "mountain"];
export const VISIBILITY_NOTE = "Your edits are kept with this site under your label. Only runs you start with that label read them. A run's page is visible to anyone with its link.";
const WHO_KEY = "gisele.who";
let sessionWho = "";

export function readWho(): string {
  try { return localStorage.getItem(WHO_KEY)?.trim() ?? sessionWho; }
  catch { return sessionWho; }
}

function askWho(): string {
  const old = readWho();
  // Field plan stores a label of any length under the same key; one the edits API would refuse
  // (over 64 characters) is asked for again rather than refused on every save
  if (old && [...old].length <= 64) return old;
  const label = window.prompt("How should we label your edits? (at most 64 characters)")?.trim() ?? "";
  if (!label) throw new Error("who: a label is required to save your edits.");
  if ([...label].length > 64) throw new Error("who: at most 64 characters.");
  try { localStorage.setItem(WHO_KEY, label); }
  catch { sessionWho = label; }
  return label;
}

export function editMessage(error: unknown): string {
  if (error instanceof ApiError && Array.isArray(error.detail)) {
    return error.detail.map((p: { loc?: string[]; msg?: string }) => `${p.loc?.filter((k) => k !== "body").join(".") || "edit"}: ${p.msg ?? "not valid"}`).join("; ");
  }
  return error instanceof Error ? error.message : String(error);
}

// The controller owns unsaved shapes too, so a refusal never loses a drawn vertex.
// Writes are serialized: a slow POST cannot be overtaken by a drag or a delete.
export class TwinEdits {
  features: TwinFeature[] = [];
  drafts: Record<string, TwinShape> = {};
  // each unsaved shape keeps its own refusal, so a later save elsewhere never hides why it failed
  errors: Record<string, string> = {};
  error = "";
  pending = 0;
  loading = false;
  // true once the first load has answered, so a count of 0 is the author's, never "not read yet"
  loaded = false;
  private aliases = new Map<string, string>();
  private queue: Promise<void> = Promise.resolve();
  constructor(readonly siteId: string, private changed: () => void) {}

  get runReason(): string {
    return this.loading ? "Loading your edits." : this.pending ? "Saving your edits." : !this.features.length ? "Add an edit before starting a run with your edits." : Object.keys(this.drafts).length ? "Save or discard the unsaved shapes first." : "";
  }

  async load(): Promise<void> {
    this.loading = true;
    this.changed();
    try { this.features = (await api.siteFeatures(this.siteId, readWho())).features; }
    catch (e) { this.error = editMessage(e); }
    finally { this.loading = false; this.loaded = true; this.changed(); }
  }

  private write(action: () => Promise<void>, id?: string): Promise<void> {
    this.pending++;
    this.changed();
    const next = this.queue.then(async () => {
      this.error = "";
      try {
        await action();
        if (id) this.forget(id);
      } catch (e) {
        this.error = editMessage(e);
        if (id && this.drafts[id]) this.errors = { ...this.errors, [id]: this.error };
      } finally { this.pending--; this.changed(); }
    });
    this.queue = next;
    return next;
  }

  save(id: string, shape: TwinShape): Promise<void> {
    this.drafts = { ...this.drafts, [id]: shape };
    return this.write(async () => {
      const who = askWho();
      const storedId = this.aliases.get(id) ?? id;
      const exists = this.features.some((f) => f.id === storedId);
      const result = exists
        ? await api.patchFeature(this.siteId, storedId, { geometry: shape.geometry, properties: shape.properties, who })
        : await api.addFeature(this.siteId, { ...shape, who });
      this.aliases.set(id, result.feature.id);
      // A later drag may already have put a newer draft here.
      if (this.drafts[id] === shape) {
        const drafts = { ...this.drafts };
        delete drafts[id];
        this.drafts = drafts;
      }
      await this.load();
    }, id);
  }

  private forget(id: string): void {
    if (!(id in this.errors)) return;
    const errors = { ...this.errors };
    delete errors[id];
    this.errors = errors;
  }

  remove(id: string): Promise<void> {
    return this.write(async () => {
      const storedId = this.aliases.get(id) ?? id;
      if (this.features.some((f) => f.id === storedId)) {
        await api.deleteFeature(this.siteId, storedId, askWho());
        await this.load();
      }
      const drafts = { ...this.drafts };
      delete drafts[id];
      this.drafts = drafts;
    }, id);
  }

  // Restore the saved geometry when a candidate edit is discarded.
  discard(id: string): void {
    const drafts = { ...this.drafts };
    delete drafts[id];
    this.drafts = drafts;
    this.forget(id);
    if (!Object.keys(drafts).length) this.error = "";
    this.changed();
  }

  get shapes(): TwinFeature[] {
    const replaced = new Set(Object.keys(this.drafts).map((id) => this.aliases.get(id) ?? id));
    return [...this.features.filter((f) => !replaced.has(f.id)), ...Object.entries(this.drafts).map(([id, shape]) => ({ ...shape, id }))];
  }
}

/** The finding sentence's count on Edit the twin: the buildings the author has added or removed so
 * far, once the edits are read. */
export function editFigures(edits: TwinEdits): { n_edits: string } | null {
  if (!edits.loaded || edits.error) return null;
  return { n_edits: String(edits.features.filter((f) => f.kind === "building_added" || f.kind === "building_removed").length) };
}

/** The twin's edits as a change held for the top bar's one run: the run takes the author's saved
 * edits, as POST /edits/rerun did, never fresh and never a field return; null while there is a
 * reason not to run them. */
export function twinChange(edits: TwinEdits): PendingChange | null {
  if (edits.runReason) return null;
  const n = edits.features.length;
  return {
    id: "community.twin_edits",
    label: `Your ${n} ${n === 1 ? "edit" : "edits"} to the twin`,
    page: "community",
    keys: ["run.features"],
    who: askWho(),
    apply: () => ({ fresh: false, field_of: null }) as Partial<RunParams>,
  };
}

export function EditRows({ edits }: { edits: TwinEdits }) {
  return <>
    {edits.features.map((f) => <div className="twin-row" data-testid="edit-row" key={f.id}>
      <span><b>{f.kind.replaceAll("_", " ")}</b><br />{f.who} · <time dateTime={f.created}>{f.created ? new Date(f.created).toLocaleString() : ""}</time></span>
      <button disabled={edits.pending > 0} onClick={() => void edits.remove(f.id)} aria-label={`Delete ${f.kind.replaceAll("_", " ")}`}>Delete</button>
    </div>)}
    {Object.entries(edits.drafts).map(([id, f]) => <div className="twin-row unsaved" key={id}>
      <span>{f.kind.replaceAll("_", " ")} · unsaved{edits.errors[id] && <><br /><span className="note" data-testid="draft-error">{edits.errors[id]}</span></>}</span>
      <button disabled={edits.pending > 0} onClick={() => void edits.save(id, f)}>Retry</button>
      <button disabled={edits.pending > 0} onClick={() => edits.discard(id)}>Discard</button>
    </div>)}
    {!edits.features.length && !Object.keys(edits.drafts).length && <p className="note">{edits.loading ? "Loading your edits." : "No edits under your label yet."}</p>}
  </>;
}
