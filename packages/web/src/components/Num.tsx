import { createContext, useContext } from "react";
import type { Band, Tag, Value } from "../types";
import { lookup } from "../lexicon";
import { useWorkingNotes } from "../workingNotes";

// "What's desk-based" toggle (walkthrough, the frame): outlines every number
// the tool assumed or derived rather than measured.
export const DeskContext = createContext(false);

const TAG_LETTER: Record<Tag, string> = { measured: "M", proxy: "P", default: "D", user: "U", reference: "R" };

export const TAG_TEXT: Record<Tag, string> = {
  measured: "measured: a quote, survey figure or upload the user vouches for",
  proxy: "proxy: derived from a public dataset",
  // never the word "Default" alone: an assumed value names its source, or says it has none yet
  default: "assumed: its source is named on the value, or it is not yet sourced",
  user: "user: a what-if the user entered",
  reference: "reference: another country's or programme's figure, shown for comparison and never applied to a site",
};

/** An assumed value's source and reference as a reader reads them: its sources by
 * the lexicon's names, then its basis; null where it has neither, "not yet sourced". */
export function sourceText(v: { sources?: string[] | null; note?: string | null } | null | undefined): string | null {
  if (!v) return null;
  // a source by the lexicon's reader name only: a dataset's own code never reaches a reader
  const names = [...new Set((v.sources ?? []).map((s) => lookup(s)?.reader ?? "").filter(Boolean))];
  const head = names.length ? names.join("; ") : null;
  if (head && v.note) return `${head}. ${v.note}`;
  return head ?? v.note ?? null;
}

export const NOT_YET_SOURCED = "Not yet sourced: a placeholder, still to source.";

export function TagChip({ tag, source, hover }: { tag: Tag | null; source?: string | null; hover?: string | null }) {
  if (!tag) {
    return <i className="tag none" title="not yet computed in this milestone, or unavailable" />;
  }
  const title = hover ?? (tag === "default" ? (source ? `Source: ${source}` : NOT_YET_SOURCED) : TAG_TEXT[tag]);
  return (
    <i className={`tag ${tag}`} title={title}>
      {TAG_LETTER[tag]}
    </i>
  );
}

// the engine a supply-derived number came from: the preview LP's sizing until MicroGridsPy's is
// done, then MicroGridsPy's
export type EngineName = "preview" | "MicroGridsPy";

export const ENGINE_TEXT: Record<EngineName, string> = {
  preview: "preview: sized by block 6's LP; MicroGridsPy replaces it at the verdict's point when its sizing is done",
  MicroGridsPy: "MicroGridsPy: sized by MicroGridsPy 2.1, the reported engine",
};

// the tag as a reader sees it: a word shorter than the engine's own name, so a figure's line never
// grows, and the lexicon's name and hover in its tooltip. Working notes on show the engine's own
// name, as before.
const READER_ENGINE: Record<EngineName, { label: string; name: string; spelling: string }> = {
  MicroGridsPy: { label: "detailed", name: "Detailed sizing", spelling: "MicroGridsPy" },
  preview: { label: "quick", name: "Quick sizing", spelling: "the preview's LP" },
};

export function EngineTag({ engine }: { engine: EngineName | null | undefined }) {
  const notes = useWorkingNotes();
  if (!engine) return null;
  const reader = READER_ENGINE[engine];
  const title = notes ? ENGINE_TEXT[engine] : `${reader.name}: ${lookup(reader.spelling)?.hover ?? ""}`.trim();
  return (
    <i className={`eng ${engine === "MicroGridsPy" ? "mg" : "pv"}`} title={title} data-engine={engine}>
      {notes ? (engine === "MicroGridsPy" ? "MicroGridsPy" : "preview") : reader.label}
    </i>
  );
}

export function TagLegend() {
  return (
    <span className="legend" aria-label="provenance tags">
      <span title={TAG_TEXT.measured}>
        <TagChip tag="measured" /> measured
      </span>
      <span title={TAG_TEXT.proxy}>
        <TagChip tag="proxy" /> proxy
      </span>
      <span title={TAG_TEXT.default}>
        <TagChip tag="default" source="each value's own source, in its hover" /> assumed
      </span>
      <span title={TAG_TEXT.user}>
        <TagChip tag="user" /> user
      </span>
      <span title="not yet computed in this milestone, or unavailable for this site">
        <TagChip tag={null} /> not yet
      </span>
    </span>
  );
}

const UNIT_LABEL: Record<string, string> = {
  km2: "km²",
  m2: "m²",
  share: "",
  "USD/kWh": "USD/kWh",
};

/** A unit as the page prints it ("km2" reads km²). */
export function unitLabel(unit: string): string {
  return UNIT_LABEL[unit] ?? unit;
}

export function fmt(v: number, digits?: number): string {
  if (!Number.isFinite(v)) return "–";
  const a = Math.abs(v);
  const d = digits ?? (a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3);
  // no thousands separator below 10,000, so years read as years
  return v.toLocaleString("en-GB", {
    maximumFractionDigits: d,
    minimumFractionDigits: 0,
    useGrouping: a >= 10000,
  });
}

/** A count of whole things, connections or households, as a whole number. A P50 over an even number
 * of draws is the mean of the two middle draws and can end in .5 (184 and 185 give 184.5); it
 * shows rounded half up, as the report rounds it. */
export function fmtCount(v: number): string {
  return fmt(Math.floor(v + 0.5), 0);
}

/** A count written with its thousands, 1,195, where it stands beside larger figures that carry
 * theirs (Baseline's households). Counts are never years. */
export function fmtGrouped(v: number): string {
  if (!Number.isFinite(v)) return "–";
  return Math.floor(v + 0.5).toLocaleString("en-GB", { maximumFractionDigits: 0, useGrouping: true });
}

export function fmtShare(v: number): string {
  return `${fmt(v * 100, v < 0.1 ? 1 : 0)}%`;
}

/** A figure with its unit, as Num prints it, without the tag. */
export function fmtValue(value: unknown, unit: string | null, digits?: number, bare = false): string {
  if (value === null || value === undefined) return "–";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") {
    if (unit === "share") return fmtShare(value);
    const u = unit && !bare ? (UNIT_LABEL[unit] ?? unit) : "";
    return u ? `${fmt(value, digits)} ${u}` : fmt(value, digits);
  }
  if (Array.isArray(value)) return value.join(", ");
  return String(value);
}

export function fmtBand(band: Band, unit: string | null, digits?: number): string {
  if (unit === "share") return `${fmtShare(band.p10)} to ${fmtShare(band.p90)}`;
  return `${fmt(band.p10, digits)} to ${fmt(band.p90, digits)}`;
}

function tooltip(v: Value<unknown>): string {
  const parts: string[] = [];
  // an assumed value leads with its source, or says it has none
  if (v.tag === "default") parts.push(sourceText(v) ? `Source: ${sourceText(v)}` : NOT_YET_SOURCED);
  else {
    if (v.tag) parts.push(TAG_TEXT[v.tag]);
    if (v.note) parts.push(v.note);
    // the sources by their reader names, as before by their codes only with working notes on
    const named = v.sources.map((s) => lookup(s)?.reader ?? "").filter(Boolean);
    if (named.length) parts.push(`Sources: ${[...new Set(named)].join(", ")}`);
  }
  if (v.band) parts.push(`P10 to P90 across the Monte Carlo draws`);
  return parts.join("\n");
}

export function Num({
  v,
  digits,
  bare = false,
}: {
  v: Value<unknown> | undefined | null;
  digits?: number;
  bare?: boolean; // leave the unit out where the label already names it
}) {
  const desk = useContext(DeskContext);
  if (!v) return <span className="num missing">–</span>;
  if (v.status !== "computed") {
    const label = v.status === "unavailable" ? "unavailable" : "not yet";
    return (
      <span className="num missing" title={v.note ?? label}>
        {label} <TagChip tag={null} />
      </span>
    );
  }
  const assumed = v.tag !== null && v.tag !== "measured";
  return (
    <span className={`num${desk && assumed ? " desk" : ""}`} title={tooltip(v)}>
      <span>{fmtValue(v.value, v.unit, digits, bare)}</span>
      <TagChip tag={v.tag} source={sourceText(v)} />
      {v.band && <span className="band">P10 to P90 {fmtBand(v.band, v.unit, digits)}</span>}
    </span>
  );
}

// A number the web app computes itself from tagged inputs (a count, a sum):
// it inherits the weakest tag of its inputs.
export function Plain({
  value,
  tag,
  unit,
  note,
  digits,
}: {
  value: number | string | null;
  tag: Tag | null;
  unit?: string | null;
  note?: string;
  digits?: number;
}) {
  return (
    <Num
      v={{
        value,
        unit: unit ?? null,
        tag,
        status: "computed",
        sources: [],
        band: null,
        note: note ?? null,
      }}
      digits={digits}
    />
  );
}
