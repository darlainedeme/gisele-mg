// The run map: the run's declared graph, the steps as chips with their version and time, the edges
// between them, and what a change to the focused input re-runs. The same declaration builds every
// cache key, so the map is the truth about what a change costs, not a drawing of it.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { incomeEnabled } from "../incomeFeedback";
import { api } from "../api";
import { fmt } from "../components/Num";
import { Rail as Progress } from "../components/Rail";
import { Block, Headline, PageHead } from "../components/ui";
import { PlannedHere } from "../components/Planned";
import type { AssumptionRow, BlockStatus, GraphExport, GraphNode } from "../types";
import type { PageProps } from "../App";
import { useNarrativeExtra } from "../narrativeExtra";
import type { Values } from "../narrative";

type Edge = { from: string; to: string; soft: boolean };

// the graph's text is 12 px as drawn; scaled to fit, it stays at 11 px or more
const TEXT_PX = 12;
const MIN_SCALE = 11 / TEXT_PX;

/** The steps in rows by depth: a step sits one row below the deepest step it waits for. */
export function layers(nodes: GraphNode[]): string[][] {
  const depth = new Map<string, number>();
  for (const n of nodes) {
    const d = Math.max(-1, ...[...n.after, ...n.soft].map((x) => depth.get(x) ?? 0));
    depth.set(n.id, d + 1);
  }
  const rows: string[][] = [];
  for (const n of nodes) {
    const d = depth.get(n.id) ?? 0;
    (rows[d] ??= []).push(n.id);
  }
  return rows;
}

/** What a change re-runs' finding, from what the tab already reads: the inputs whose change
 * re-runs the most steps, named by what they set (the drawer's subject: served buildings,
 * households) since several often tie, how many steps that is of the graph's, and, only where the
 * run's own step timings hold it, about how long those steps took: every one of them computed in
 * this run, none read from the cache, from the first one's start to the last one's end. */
export function rerunFigures(rows: AssumptionRow[], g: GraphExport | null, blocks: BlockStatus[]): Values | null {
  if (!g || !rows.length) return null;
  const most = Math.max(...rows.map((r) => (r.recomputes ?? []).length));
  if (!(most > 0)) return null;
  const top = rows.filter((r) => (r.recomputes ?? []).length === most);
  const subjects = [...new Set(top.map((r) => r.subject || r.page_title || r.key))];
  const named = subjects.length > 1 ? `${subjects.slice(0, -1).join(", ")} or ${subjects[subjects.length - 1]}` : subjects[0];
  const steps = new Set(top[0].recomputes ?? []);
  const own = blocks.filter((b) => steps.has(b.block.split("@")[0]));
  const timed = own.length > 0 && own.every((b) => b.status === "done" && b.started_at && b.finished_at);
  const start = timed ? Math.min(...own.map((b) => Date.parse(b.started_at as string))) : NaN;
  const end = timed ? Math.max(...own.map((b) => Date.parse(b.finished_at as string))) : NaN;
  const minutes = end > start ? Math.max(1, Math.round((end - start) / 60000)) : null;
  return {
    top_input: `an input on ${named}`,
    n_rerun: String(most),
    total_steps: String(g.nodes.length),
    minutes_note: minutes === null ? "" : `, about ${minutes} min`,
  };
}

function statusOf(rows: BlockStatus[], id: string, lenses: string[]): BlockStatus[] {
  const own = rows.filter((b) => b.block === id || lenses.some((l) => b.block === `${id}@${l}`));
  return own;
}

const STATE_CLASS: Record<string, string> = {
  done: "done",
  cached: "cached",
  running: "running",
  waiting: "queued",
  pending: "queued",
  failed: "failed",
};

export function RunMapPage({
  study,
  focus,
  setFocus,
  tab,
}: PageProps & { focus: string | null; setFocus: (k: string | null) => void }) {
  const on = (t: string) => tab === t;
  const [g, setG] = useState<GraphExport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rows, setRows] = useState<AssumptionRow[]>([]);
  const [q, setQ] = useState("");
  const runId = study.runId;
  const withIncome = incomeEnabled(study.status?.run.params);

  useEffect(() => {
    api
      .graph(withIncome)
      .then(setG)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [withIncome]);
  useEffect(() => {
    if (!runId) return;
    api
      .assumptions(runId, study.lens)
      .then((r) => setRows(r.rows))
      .catch(() => setRows([]));
  }, [runId, study.lens]);

  // the tab's finding sentence, from the inputs and graph it already reads
  useNarrativeExtra("runmap/what-a-change-re-runs", on("what-a-change-re-runs") ? rerunFigures(rows, g, study.statusAll?.blocks ?? []) : null);

  const focused = rows.find((r) => r.key === focus) ?? null;
  const feeds = new Set(focused?.feeds ?? []);
  const reruns = new Set(focused?.recomputes ?? []);
  const matches = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s) return [];
    return rows.filter((r) => r.key.toLowerCase().includes(s) || (r.subject ?? "").toLowerCase().includes(s)).slice(0, 12);
  }, [q, rows]);

  const head = <PageHead page="runmap" n={null} title="Run map" question="What does each step read, and what does a change re-run?" />;
  if (error) return <>{head}<div className="error">{error}</div></>;
  if (!g) return <>{head}<p className="note">Loading the run's graph…</p></>;

  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  // both lenses' steps: a step that varies on the lens shows a dot for each
  const blocks = study.statusAll?.blocks ?? [];
  const lenses = g.lenses;
  const edges: Edge[] = g.nodes.flatMap((n) => [
    ...n.after.map((d) => ({ from: d, to: n.id, soft: false })),
    ...n.soft.map((d) => ({ from: d, to: n.id, soft: true })),
  ]);
  return (
    <>
      {head}
      {on("the-graph") && (
        <Headline>
          Every step of a run as the graph its cache keys come from declares it: a step waits for the steps above it, dashed
          where it reads them only when they finish, and a step marked with a lens runs once per lens.
        </Headline>
      )}
      {on("what-a-change-re-runs") && (
      <Block
        title="Focus an input"
        how="Pick any input of the Assumptions drawer: the steps whose key reads it are outlined, and everything a change to it re-runs is shaded. The same answer is in the drawer and the CSV (blocks fed)."
      >
        <div className="row">
          <input
            type="search"
            className="grow"
            placeholder={runId ? "Search an input (block6.max_unserved_share, the offer, a unit cost)" : "Open a run to focus its inputs"}
            value={q}
            disabled={!runId}
            onChange={(e) => setQ(e.target.value)}
            aria-label="focus an input"
          />
          {focus && (
            <button className="link" onClick={() => setFocus(null)}>
              clear
            </button>
          )}
        </div>
        {matches.length > 0 && (
          <ul className="results" data-testid="runmap-inputs">
            {matches.map((r) => (
              <li key={r.key}>
                <button
                  className="link"
                  onClick={() => {
                    setFocus(r.key);
                    setQ("");
                  }}
                >
                  {r.key}
                </button>{" "}
                <span className="note">{r.page_title} · {r.subject}</span>
              </li>
            ))}
          </ul>
        )}
        {focused && (
          <div className="callout info" data-testid="runmap-focus">
            <b>{focused.key}</b>: {focused.rerun_text}. Read by {(focused.feeds ?? []).map((s) => byId.get(s)?.title ?? s).join(", ") || "no step"}.
          </div>
        )}
      </Block>
      )}
      {on("timings") && <Progress study={study} />}
      {on("what-a-change-re-runs") && (
        // beside what a change re-runs, which the axes decide; open, not folded, the graph taking
        // the height left below it
        <Block title={`The axes of a run, ${g.axes.length}`}>
          <p className="note">Declared once for every run; each step says which it varies on.</p>
          <ul className="note" style={{ margin: 0, paddingLeft: 18 }} data-testid="runmap-axes">
            {g.axes.map((a) => (
              <li key={a.id}>
                <b>{a.label}</b>
                {a.values.length ? ` (${a.values.join(", ")})` : ""}: {a.note}
              </li>
            ))}
          </ul>
        </Block>
      )}
      {/* "Also planned here" above the graph, which fills the height left */}
      {on("the-graph") && <PlannedHere page="runmap" tab="the-graph" />}
      <GraphView g={g} edges={edges} blocks={blocks} lenses={lenses} feeds={feeds} reruns={reruns} />

    </>
  );
}

function GraphView({
  g,
  edges,
  blocks,
  lenses,
  feeds,
  reruns,
}: {
  g: GraphExport;
  edges: Edge[];
  blocks: BlockStatus[];
  lenses: string[];
  feeds: Set<string>;
  reruns: Set<string>;
}) {
  const fit = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<Record<string, { x: number; y: number; w: number; h: number }>>({});
  const [scale, setScale] = useState(1);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [scrolls, setScrolls] = useState(false);
  const rowsOf = useMemo(() => layers(g.nodes), [g]);
  useLayoutEffect(() => {
    const el = box.current;
    const outer = fit.current;
    if (!el || !outer) return;
    const measure = () => {
      // in the graph's own layout, before it is scaled: each step's place in its row, and
      // the row's in the graph (the edges are drawn in the same box and scale with it)
      const next: Record<string, { x: number; y: number; w: number; h: number }> = {};
      el.querySelectorAll<HTMLElement>("[data-node]").forEach((c) => {
        const row = c.parentElement as HTMLElement;
        next[c.dataset.node!] = {
          x: row.offsetLeft + c.offsetLeft,
          y: row.offsetTop + c.offsetTop,
          w: c.offsetWidth,
          h: c.offsetHeight,
        };
      });
      setPos(next);
      // the whole graph in the room the panel leaves it, never larger than drawn, and never so
      // small that its text falls under 11 px: below that it keeps the floor and scrolls in its own
      // box, across the page's whole width
      const k = Math.min(1, outer.clientHeight / el.offsetHeight, outer.clientWidth / el.offsetWidth);
      const shown = Number.isFinite(k) && k > 0 ? Math.max(MIN_SCALE, k) : 1;
      setScale(shown);
      setSize({ w: el.offsetWidth * shown, h: el.offsetHeight * shown });
      setScrolls(el.offsetHeight * shown > outer.clientHeight + 1 || el.offsetWidth * shown > outer.clientWidth + 1);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(outer);
    ro.observe(el);
    return () => ro.disconnect();
  }, [g]);
  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  return (
    <div
      className={`runmap-fit${scrolls ? " scrollbox" : ""}`}
      ref={fit}
      data-scrollbox={scrolls ? "" : undefined}
      role={scrolls ? "region" : undefined}
      aria-label={scrolls ? "The run's graph" : undefined}
      tabIndex={scrolls ? 0 : undefined}
    >
    <div className="runmap-sizer" style={size ? { height: size.h, minWidth: size.w } : undefined}>
    <div className="runmap" ref={box} data-testid="runmap" data-scale={scale.toFixed(3)} style={{ transform: `scale(${scale})` }}>
      <svg className="runmap-edges" aria-hidden>
        {edges.map((e) => {
          const a = pos[e.from];
          const b = pos[e.to];
          if (!a || !b) return null;
          const x1 = a.x + a.w / 2;
          const y1 = a.y + a.h;
          const x2 = b.x + b.w / 2;
          const y2 = b.y;
          const hot = reruns.has(e.from) && reruns.has(e.to);
          return (
            <path
              key={`${e.from}-${e.to}`}
              d={`M${x1},${y1} C${x1},${(y1 + y2) / 2} ${x2},${(y1 + y2) / 2} ${x2},${y2}`}
              className={`edge${e.soft ? " soft" : ""}${hot ? " hot" : ""}`}
            />
          );
        })}
      </svg>
      {rowsOf.map((row, i) => (
        <div className="runmap-row" key={i}>
          {row.map((id) => {
            const n = byId.get(id)!;
            const st = statusOf(blocks, id, lenses);
            const ms = st.reduce((m, b) => Math.max(m, b.duration_ms ?? 0), 0);
            const cls = [
              "node",
              feeds.has(id) ? "feeds" : "",
              reruns.has(id) ? "reruns" : "",
              n.axes.includes("lens") ? "lens" : "",
            ].join(" ");
            return (
              <div key={id} className={cls} data-node={id} title={`${n.note}${n.note ? "\n" : ""}inputs: ${n.inputs.join(", ")}`}>
                <div className="t">
                  {n.title}{" "}
                  <span className="v">
                    version {n.version.split("/").pop()}
                    {n.content_key ? " · keyed on its output" : ""}
                  </span>
                </div>
                <div className="s">
                  {st.length === 0 ? (
                    <span className="dot queued" />
                  ) : (
                    st.map((b) => (
                      <span key={b.block} className={`dot ${STATE_CLASS[b.status] ?? "queued"}`} title={`${b.block}: ${b.status}`} />
                    ))
                  )}
                  {ms > 0 && <span className="num">{fmt(ms / 1000, 1)} s</span>}
                  {n.axes.includes("lens") && <span className="note">per lens</span>}
                  {n.starts_when_site_fixed && <span className="note">starts at once</span>}
                </div>
              </div>
            );
          })}
        </div>
      ))}
    </div>
    </div>
    </div>
  );
}
