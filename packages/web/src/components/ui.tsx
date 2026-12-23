// The panel's parts in the v2 design: tiles (s8), the narrative strip (s3), callouts (s4), blocks
// with their "how" link (s6), collapsible sections with a count (s1), key-value lists, and
// FieldTree, which lays out every field of a block output so nothing a block returns is dropped
// (rule zero, s1). Every field FieldTree draws carries data-field="<path>", the path the rule-zero
// test diffs against the block output.

import { useRef, useState, type ReactNode } from "react";
import { useWorkingNotes } from "../workingNotes";
import { EngineTag, NOT_YET_SOURCED, Num, TagChip, fmt, fmtGrouped, sourceText, unitLabel, type EngineName } from "./Num";
import { PriceDate, benchmarkPriceKey, priceKey } from "./PriceDate";
import type { Band, Tag, Value } from "../types";

export function Story({ children }: { children: ReactNode }) {
  return <div className="story">{children}</div>;
}

export function Callout({ children, kind = "warn" }: { children: ReactNode; kind?: "warn" | "info" }) {
  return <div className={`callout${kind === "info" ? " info" : ""}`}>{children}</div>;
}

/** A page's title, question and "What's next": since interface v3 the shell's page header
 * draws them above the map and the panel, with the page's tabs, so
 * the pages' own call draws nothing in the panel. */
export function PageHead(_props: {
  n: number | null;
  title: string;
  question: string;
  page: string; // the page's id, which keys its "What's next"
}) {
  return null;
}

/** A page's answer on its default tab: one sentence in place of the narrative strip, then three
 * headline tiles from numbers the page already shows, each with its tag, value first and label
 * under it as the boards draw them. */
export function Headline({ children, tiles }: { children?: ReactNode; tiles?: ReactNode }) {
  return (
    <>
      {children && (
        <p className="answer" data-testid="answer" data-tour="finding">
          {children}
        </p>
      )}
      {tiles && (
        <div className="tiles t3" data-testid="headline" data-tour="headline-figures">
          {tiles}
        </div>
      )}
    </>
  );
}

/** A tile (s8): the P50 value with its unit in a smaller weight, the tag, and the P10
 * to P90 band underneath where one exists. */
export function Tile({
  label,
  v,
  value,
  unit,
  tag,
  sub,
  digits,
  empty,
  engine,
  notag,
  mark,
  grouped,
  text,
}: {
  label: string;
  v?: Value<unknown> | null;
  value?: number | string | null;
  unit?: string | null;
  tag?: Tag | null;
  sub?: ReactNode;
  digits?: number;
  empty?: string; // what a computed-but-empty figure reads as ("none"), in place of "not yet"
  engine?: EngineName | null; // the engine a supply-derived figure came from
  notag?: boolean; // a run's own bookkeeping (sites done), no model figure: no tag to show
  mark?: ReactNode; // a mark beside the tag on the value's line
  grouped?: boolean; // a count written with its thousands, 1,195 (Baseline's households)
  text?: boolean; // a word or a name, not a figure: set in the body face, wrapping, not the figures' mono
}) {
  const val = v ? v.value : value;
  const u = v ? v.unit : unit;
  const t = v ? v.tag : (tag ?? null);
  // a figure computed as nothing ("no DRE settlement here") reads as `empty`, or "none"
  const none = v ? v.status === "computed" && (val === null || val === undefined) : empty !== undefined && (val === null || val === undefined);
  const missing = !none && (v ? v.status !== "computed" : val === null || val === undefined);
  const band = v?.band ?? null;
  // an assumed figure's hover names its source
  const title = !missing && !none && t === "default" ? (sourceText(v) ? `Source: ${sourceText(v)}` : NOT_YET_SOURCED) : (v?.note ?? undefined);
  let shown: string;
  if (none) shown = empty ?? "none";
  else if (missing) shown = v?.status === "unavailable" ? "unavailable" : "not yet";
  else if (typeof val === "number") shown = u === "share" ? `${fmt(val * 100, 0)}%` : grouped ? fmtGrouped(val) : fmt(val, digits);
  else if (typeof val === "boolean") shown = val ? "yes" : "no";
  else shown = String(val);
  return (
    <div className="tile" title={title}>
      <div className="l">{label}</div>
      <div className={`v${missing ? " ny" : ""}`}>
        <span className={text ? "num txt" : "num"}>{shown}</span>
        {!missing && !none && u && u !== "share" && !label.toLowerCase().startsWith(unitLabel(u).toLowerCase()) && (
          <small>{unitLabel(u)}</small>
        )}
        {!notag && <TagChip tag={missing ? null : t} source={sourceText(v)} />}
        {!missing && <EngineTag engine={engine} />}
        {!missing && mark}
      </div>
      {band && !missing && (
        <div className="sub">
          P10 to P90{" "}
          {u === "share"
            ? `${fmt(band.p10 * 100, 0)}% to ${fmt(band.p90 * 100, 0)}%`
            : grouped
              ? `${fmtGrouped(band.p10)} to ${fmtGrouped(band.p90)}`
              : `${fmt(band.p10, digits)} to ${fmt(band.p90, digits)}`}
        </div>
      )}
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

/** A titled block. Its "how", one to three sentences on the method, the source and why the value
 * carries its tag (s6), is a working note: a reader meets the method in the methodology,
 * not under a chart or a table, so the fold shows only with working notes on. */
export function Block({ title, how, aside, children }: { title: string; how?: ReactNode; aside?: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const notes = useWorkingNotes();
  const shown = notes && how;
  return (
    <div className="block">
      <h2>
        {title}
        {/* a control for the block's own content, on its title's line so it costs no row */}
        {aside && <span className="aside">{aside}</span>}
        {shown && (
          <button className="why" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            How this is calculated
          </button>
        )}
      </h2>
      {shown && open && <div className="why-box">{how}</div>}
      {children}
    </div>
  );
}

/** A list or table in its own frame. It no longer scrolls inside the card: it runs at its full
 * height and the card scrolls as one. The no-scroll test fails anything inside a card that
 * scrolls, this frame included. */
export function ScrollBox({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="scrollbox" data-scrollbox="" role="region" aria-label={label}>
      {children}
    </div>
  );
}

/** A long list shown a few rows at a time, Previous and Next under it, in place of a box that
 * scrolls inside the card. It draws nothing when the list fits at once. `words` names what is on
 * show, where "1 to 5 of 13" would not say it. */
export function Pager({ at, size, total, set, label, words }: { at: number; size: number; total: number; set: (n: number) => void; label: string; words?: string }) {
  if (total <= size) return null;
  return (
    <div className="row pager" role="group" aria-label={label} data-testid="pager">
      <button className="btn" disabled={at === 0} onClick={() => set(Math.max(0, at - size))}>
        Previous
      </button>
      <span>{words ?? `${at + 1} to ${Math.min(at + size, total)} of ${total}`}</span>
      <button className="btn" disabled={at + size >= total} onClick={() => set(at + size)}>
        Next
      </button>
    </div>
  );
}

/** One part of a long tab at a time: a row of buttons under the tab's opening names its parts, and
 * only the chosen part is drawn, so each part keeps to one screen where the whole tab ran to
 * several. A part that ends in a long list or table holds it in its own scroll box, the tab's only
 * one. */
export function Parts({
  label,
  parts,
  initial,
  onChoose,
}: {
  label: string;
  parts: { id: string; title: string; body: ReactNode }[];
  // the part drawn first, the first unless named
  initial?: string;
  // told the part the reader opens, where the page's map follows it (The grid's MV route)
  onChoose?: (id: string) => void;
}) {
  const [chosen, setChosen] = useState(initial ?? parts[0]?.id ?? "");
  const row = useRef<HTMLDivElement>(null);
  const cur = parts.find((p) => p.id === chosen) ?? parts[0];
  // a part shorter than the last can leave the switch above the card's top: bring it back into
  // view, so the switch is never hidden under the page's head
  const choose = (id: string) => {
    setChosen(id);
    onChoose?.(id);
    requestAnimationFrame(() => row.current?.scrollIntoView({ block: "nearest" }));
  };
  if (!cur) return null;
  return (
    <>
      <div className="seg parts" role="group" aria-label={label} data-testid="parts" ref={row}>
        {parts.map((p) => (
          <button key={p.id} className={p.id === cur.id ? "on" : ""} aria-pressed={p.id === cur.id} data-part={p.id} onClick={() => choose(p.id)}>
            {p.title}
          </button>
        ))}
      </div>
      {cur.body}
    </>
  );
}

/** A collapsible section with a count, its children drawn only once opened. */
export function More({
  title,
  count,
  children,
  open = false,
  field,
  output,
}: {
  title: ReactNode;
  count?: ReactNode;
  children: ReactNode | (() => ReactNode);
  open?: boolean;
  field?: string;
  output?: string; // the block output this section renders in full (the B10 field diff reads it)
}) {
  const [isOpen, setOpen] = useState(open);
  return (
    <details
      className="more"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      data-field={field}
      data-output={output}
    >
      <summary>
        {title}
        {count !== undefined && <span className="cnt">{count}</span>}
      </summary>
      {isOpen && <div className="inner">{typeof children === "function" ? children() : children}</div>}
    </details>
  );
}

export type KvRow = [ReactNode, ReactNode, string?];

export function KV({ rows }: { rows: KvRow[] }) {
  return (
    <div className="kv">
      {rows.map(([k, v, field], i) => {
        // a sentence reads under its label, across the row, not squeezed beside it
        const long = typeof v === "string" && v.length > 40;
        return [
          <div key={`k${i}`} className={`k${long ? " full" : ""}`} data-field={field}>
            {k}
          </div>,
          <div key={`v${i}`} className={`v${long ? " wrap" : ""}`}>
            {v}
          </div>,
        ];
      })}
    </div>
  );
}

export function Waiting({ what, failed }: { what: string; failed?: string | null }) {
  if (failed) return <div className="error">{what} failed: {failed}</div>;
  return <div className="waiting">{what} is computing. The page fills in as it lands; the map stays usable.</div>;
}

// ------------------------------------------------------------------ rule zero

export function isValue(o: unknown): o is Value<unknown> {
  return (
    !!o &&
    typeof o === "object" &&
    !Array.isArray(o) &&
    "status" in (o as object) &&
    "value" in (o as object) &&
    "tag" in (o as object)
  );
}

function isBand(o: unknown): o is Band {
  return !!o && typeof o === "object" && "p10" in (o as object) && "p50" in (o as object) && "p90" in (o as object);
}

export function human(key: string): string {
  const s = key.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function isScalar(v: unknown): boolean {
  return v === null || ["string", "number", "boolean"].includes(typeof v);
}

function plain(v: unknown): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return fmt(v);
  if (typeof v === "string") return v;
  if (isBand(v)) return `${fmt(v.p50)} (${fmt(v.p10)} to ${fmt(v.p90)})`;
  const s = JSON.stringify(v);
  return s.length > 140 ? `${s.slice(0, 140)}…` : s;
}

function counts(o: unknown): { values: number; computed: number; leaves: number } {
  if (isValue(o)) return { values: 1, computed: o.status === "computed" ? 1 : 0, leaves: 1 };
  if (Array.isArray(o)) {
    const c = { values: 0, computed: 0, leaves: 0 };
    for (const x of o.slice(0, 500)) {
      const k = counts(x);
      c.values += k.values;
      c.computed += k.computed;
      c.leaves += k.leaves;
    }
    return c;
  }
  if (o && typeof o === "object") {
    const c = { values: 0, computed: 0, leaves: 0 };
    for (const x of Object.values(o as Record<string, unknown>)) {
      const k = counts(x);
      c.values += k.values;
      c.computed += k.computed;
      c.leaves += k.leaves;
    }
    return c;
  }
  return { values: 0, computed: 0, leaves: 1 };
}

function countLabel(o: unknown): string {
  if (Array.isArray(o)) return `${o.length} ${o.length === 1 ? "row" : "rows"}`;
  const c = counts(o);
  if (c.values) return `${c.computed} of ${c.values} computed`;
  return `${c.leaves} ${c.leaves === 1 ? "field" : "fields"}`;
}

const ROWS_SHOWN = 60;

function ObjectTable({ rows, path }: { rows: Record<string, unknown>[]; path: string }) {
  // every key of every row is a column, so no field hides past the rows shown
  const seen = new Set<string>();
  const cols: string[] = [];
  for (const r of rows)
    for (const k of Object.keys(r))
      if (!seen.has(k)) {
        seen.add(k);
        cols.push(k);
      }
  const shown = rows.slice(0, ROWS_SHOWN);
  return (
    <div className="tw">
      <table className="t">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c} data-field={`${path}[].${c}`}>
                {human(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => {
                const v = r[c];
                return (
                  <td key={c} className={typeof v === "number" ? "n" : undefined}>
                    {isValue(v) ? <Num v={v} /> : plain(v)}
                    {priceKey(c) && <PriceDate price={priceKey(c)!} />}
                    {c === "value" && typeof r.key === "string" && priceKey(r.key) && <PriceDate price={priceKey(r.key)!} />}
                    {c === "usd_kwh" && typeof r.benchmark === "string" && benchmarkPriceKey(r.benchmark) && <PriceDate price={benchmarkPriceKey(r.benchmark)!} />}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > ROWS_SHOWN && (
        <div className="note">
          The first {ROWS_SHOWN} of {rows.length} rows; the block's files hold them all.
        </div>
      )}
    </div>
  );
}

function Leaf({ k, v, path }: { k: string; v: unknown; path: string }) {
  const price = priceKey(path) ?? priceKey(k);
  const date = price && <PriceDate price={path === "fuel.diesel_usd_l" ? "block6.diesel_usd_l" : price} />;
  if (isValue(v)) {
    return (
      <KV
        rows={[
          [
            <>
              {human(k)}
              {v.note && <span className="note">{v.note}</span>}
            </>,
            <><Num v={v} />{date}</>,
            path,
          ],
        ]}
      />
    );
  }
  if (Array.isArray(v)) {
    const txt = v.slice(0, 40).map(plain).join("; ");
    return (
      <div className="kv">
        <div className="k" data-field={path}>
          {human(k)}
        </div>
        <div className="v">{v.length ? <span className="note">{v.length} items</span> : <span className="ny">none</span>}</div>
        {v.length > 0 && (
          <div className="v wrap">
            {txt}
            {v.length > 40 ? ` … and ${v.length - 40} more` : ""}
          </div>
        )}
      </div>
    );
  }
  const long = typeof v === "string" && v.length > 48;
  if (long) {
    return (
      <div className="kv">
        <div className="k" data-field={path}>
          {human(k)}
        </div>
        <div className="v" />
        <div className="v wrap">{String(v)}</div>
      </div>
    );
  }
  return <KV rows={[[human(k), <>{v === null ? <span className="ny">none</span> : plain(v)}{date}</>, path]]} />;
}

/** Every field of `data`, nested objects as collapsible sections with their count,
 * lists of records as tables, the rest as key-value rows (rule zero). */
export function FieldTree({ data, path = "", skip = [] }: { data: unknown; path?: string; skip?: string[] }) {
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return <Leaf k={path || "value"} v={data} path={path} />;
  }
  const entries = Object.entries(data as Record<string, unknown>).filter(([k]) => !skip.includes(k));
  return (
    <>
      {entries.map(([k, v]) => {
        const p = path ? `${path}.${k}` : k;
        if (isValue(v) || isScalar(v) || isBand(v)) return <Leaf key={k} k={k} v={v} path={p} />;
        if (Array.isArray(v)) {
          if (!v.length) return <Leaf key={k} k={k} v={v} path={p} />;
          const records = v.every((x) => x && typeof x === "object" && !Array.isArray(x) && !isValue(x));
          if (records)
            return (
              <More key={k} title={human(k)} count={countLabel(v)}>
                {() => <ObjectTable rows={v as Record<string, unknown>[]} path={p} />}
              </More>
            );
          return <Leaf key={k} k={k} v={v} path={p} />;
        }
        const obj = v as Record<string, unknown>;
        if (!Object.keys(obj).length) return <Leaf key={k} k={k} v={[]} path={p} />;
        return (
          <More key={k} title={human(k)} count={countLabel(v)}>
            {() => <FieldTree data={obj} path={p} />}
          </More>
        );
      })}
    </>
  );
}

/** A page's outputs in full (rule zero) on its "In full" tab, in a box of their own: opening one
 * fills the box, never the panel (no fold pushes the panel past one screen; detail that needs
 * hiding moves to a tab). */
export function InFull({ children }: { children: ReactNode }) {
  return <ScrollBox label="Outputs in full">{children}</ScrollBox>;
}

/** A block output in full, in one collapsible section on its page's "In full" tab. */
export function AllOutputs({ title, data, output }: { title: string; data: unknown; output: string }) {
  if (!data) return null;
  return (
    <More title={title} count={countLabel(data)} output={output}>
      {() => <FieldTree data={data} />}
    </More>
  );
}
