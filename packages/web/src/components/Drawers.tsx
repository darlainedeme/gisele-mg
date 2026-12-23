// The Data drawer and the Assumptions drawer: what makes the run reproducible and
// every dataset it read; every input it used with its value, unit, default, source and tag,
// searchable, edited lines highlighted, an edit re-running only what lies below it, and assumption
// sets saved, exported and imported as CSV.

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api";
import { takeRow } from "../assumptionLink";
import { CONNECTION_SHARE } from "../options";
import type { Study } from "../study";
import type { AssumptionRow, Dataset, RunParams, Tag } from "../types";
import { Drawer } from "./Drawer";
import { ServeEveryone } from "./ServeEveryone";
import { NOT_YET_SOURCED, TagChip, fmt, fmtGrouped } from "./Num";
import { modelChoiceText, rowAudit, rowSource } from "../sourceAudit";
import { lookup } from "../lexicon";
import { PriceDate, priceKey } from "./PriceDate";
import { ScrollBox } from "./ui";
import { FrameSwitch } from "./FrameSwitch";
import { rerunWords, stepLabel } from "../stepOutputs";
import { WorkingNotesSwitch } from "../workingNotes";
import { useNarrativeExtra } from "../narrativeExtra";

/** A drawer's content in its drawer, or as a page of its own: the Settings page's tabs
 * (the drawer stays reachable from the top bar). */
function Frame({ asPage, title, onClose, children }: { asPage?: boolean; title: string; onClose: () => void; children: ReactNode }) {
  return asPage ? (
    <>{children}</>
  ) : (
    <Drawer title={title} onClose={onClose}>
      {children}
    </Drawer>
  );
}

export function DataDrawer({
  study,
  bundle,
  onClose,
  asPage,
}: {
  study: Study;
  bundle: string;
  onClose: () => void;
  asPage?: boolean;
}) {
  const [rows, setRows] = useState<Dataset[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // the finding sentence's count, on Settings' own tab only: a drawer opened over another page
  // leaves that page's figures alone
  useNarrativeExtra("settings/data-and-licences", asPage && rows ? { n_datasets: fmtGrouped(rows.length) } : null);
  const run = study.status?.run;
  const done = run?.status === "done";
  useEffect(() => {
    if (!study.runId) return;
    api
      .ledger(study.runId)
      .then((r) => setRows(r.datasets))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [study.runId, done]);
  return (
    <Frame asPage={asPage} title="Data used by this run" onClose={onClose}>
      {run && (
        <div className="meta" data-testid="run-meta">
          run {run.run_id} · code {run.code_version} · commit {run.git_sha.slice(0, 10)} · seed {run.seed} ·
          profile {run.profile} · draws {run.params.draws} · bundle {bundle} · tariff{" "}
          {(run.params.mode ?? "cost_reflective") === "cost_reflective" ? "that covers cost" : "fixed"} · lens {study.lens}
          {study.lenses.length > 1 ? " (the run holds both)" : " (the one this run was saved with)"}
        </div>
      )}
      {error && <div className="error">{error}</div>}
      {!rows && !error && <p className="note">Loading…</p>}
      {rows && rows.length === 0 && <p className="note">The ledger is written when the run finishes.</p>}
      {asPage && study.runId && <StepDownloads runId={study.runId} done={done} />}
      {rows && rows.length > 0 && (
        <div className="tw">
          <table className="t" data-reader-keep>
            <thead>
              <tr>
                <th>Dataset</th>
                <th>Version</th>
                <th>Retrieved</th>
                <th>Access</th>
                <th>Licence</th>
                <th>Tag</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={`${d.dataset_id}@${d.version}`}>
                  <td title={d.uri ?? ""}>{d.dataset_id}</td>
                  <td className="num">{d.version}</td>
                  <td className="num">{d.retrieved_at ? d.retrieved_at.slice(0, 10) : "–"}</td>
                  <td>{d.mode}</td>
                  <td style={{ maxWidth: 200 }}>{d.licence ?? "–"}</td>
                  <td>
                    <TagChip tag={d.tag} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Frame>
  );
}

/** The run's outputs, step by step, as JSON: where "In full" went for readers. Each file is made on
 * the server: households appear only as 100 m cells, and no building or household keeps its id or
 * its location. */
function StepDownloads({ runId, done }: { runId: string; done: boolean }) {
  const [steps, setSteps] = useState<string[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api
      .run(runId)
      .then((s) => live && setSteps(s.blocks.filter((b) => b.status === "done").map((b) => b.block)))
      .catch(() => live && setSteps([]));
    return () => {
      live = false;
    };
  }, [runId, done]);
  if (!steps || !steps.length) return null;
  const get = async (step: string) => {
    setBusy(step);
    setError(null);
    try {
      const { blob, name } = await api.stepDownload(runId, step);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name ?? `${runId}-${step}.json`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) {
      setError(`${stepLabel(step)} did not download (${e instanceof Error ? e.message : String(e)}).`);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="stepdownloads" data-testid="step-downloads">
      <h3>The run&apos;s outputs, step by step (JSON)</h3>
      <p className="note">
        Each step&apos;s output as the run stored it, so a number can be traced field by field. Households appear only as 100 m
        cells in anything downloaded: a list of buildings is given as its totals in each cell, and no building or
        household keeps its id or its location.
      </p>
      <div className="stepdownloads-list">
        {steps.map((s) => (
          <button key={s} className="btn" disabled={busy === s} onClick={() => void get(s)} data-step={s}>
            {stepLabel(s)}
          </button>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
    </div>
  );
}

// ------------------------------------------------------------------ assumptions

function show(v: unknown, key?: string): string {
  if (key === CONNECTION_SHARE && v === -1) return "off";
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return fmt(v);
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

function parse(text: string, like: unknown, key?: string): unknown {
  if (key === CONNECTION_SHARE && text.trim().toLowerCase() === "off") return -1;
  if (typeof like === "number" || like === null) {
    const n = Number(text);
    if (text.trim() !== "" && Number.isFinite(n)) return n;
  }
  if (typeof like === "boolean") return text === "true" || text === "yes";
  if (typeof like === "object" && like !== null) {
    try {
      return JSON.parse(text);
    } catch {
      return text;
    }
  }
  return text;
}

interface Pending {
  value: unknown;
  measured: boolean;
}

const SETS_KEY = "gisele.assumption-sets";

interface SavedSet {
  name: string;
  csv: string;
  saved_at: string;
}

function loadSets(): SavedSet[] {
  try {
    return JSON.parse(localStorage.getItem(SETS_KEY) ?? "[]") as SavedSet[];
  } catch {
    return [];
  }
}

function saveSets(sets: SavedSet[]) {
  try {
    localStorage.setItem(SETS_KEY, JSON.stringify(sets));
  } catch {
    /* private mode: the sets live for this page only */
  }
}

/** The run parameters an edit, a reset or an imported set makes. */
function nextParams(
  base: RunParams | undefined,
  pending: Record<string, Pending>,
  reset: Set<string>,
): Partial<RunParams> {
  const assumptions: Record<string, unknown> = { ...(base?.assumptions ?? {}) };
  const offer: Record<string, unknown> = { ...((base?.offer as Record<string, unknown> | null) ?? {}) };
  const supply: Record<string, unknown> = { ...(base?.supply ?? {}) };
  const run: Record<string, unknown> = {};
  let offerTouched = false;
  let supplyTouched = false;
  for (const key of reset) {
    const [prefix, name] = [key.split(".")[0], key.slice(key.indexOf(".") + 1)];
    if (prefix === "offer") {
      delete offer[name];
      offerTouched = true;
    } else if (prefix === "supply") {
      delete supply[name];
      supplyTouched = true;
    } else if (prefix !== "run") delete assumptions[key];
  }
  for (const [key, p] of Object.entries(pending)) {
    const [prefix, name] = [key.split(".")[0], key.slice(key.indexOf(".") + 1)];
    if (prefix === "offer") {
      offer[name] = p.value;
      offerTouched = true;
    } else if (prefix === "supply") {
      supply[name] = p.value;
      supplyTouched = true;
    } else if (prefix === "run") run[name] = p.value;
    else assumptions[key] = p.measured ? { value: p.value, measured: true } : p.value;
  }
  const out: Partial<RunParams> = { assumptions, ...run };
  if (offerTouched) out.offer = Object.keys(offer).length && "tariff_usd_per_kwh" in offer ? (offer as never) : null;
  if (supplyTouched) out.supply = supply;
  return out;
}

export function AssumptionsDrawer({
  study,
  onClose,
  onFocus,
  asPage,
}: {
  study: Study;
  onClose: () => void;
  onFocus?: (key: string) => void;
  asPage?: boolean;
}) {
  const [rows, setRows] = useState<AssumptionRow[] | null>(null);
  useNarrativeExtra("settings/assumptions", asPage && rows ? { n_values: fmtGrouped(rows.length) } : null);
  const [sections, setSections] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  // a page that links to a row opens the list on it (assumptionLink.ts)
  const [q, setQ] = useState(() => takeRow() ?? "");
  const [onlyEdited, setOnlyEdited] = useState(false);
  const [pending, setPending] = useState<Record<string, Pending>>({});
  const [reset, setReset] = useState<Set<string>>(new Set());
  const [sets, setSets] = useState<SavedSet[]>(loadSets);
  const [setName, setSetName] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const runId = study.runId;
  const done = study.status?.run.status === "done";

  // the inputs as the lens on screen used them: its rate, its operating model and the cost cap that
  // follows, each a default of the lens, not an edit
  const lens = study.lens;
  const iso3 = study.status?.run.iso3 ?? null;
  useEffect(() => {
    if (!runId) return;
    api
      .assumptions(runId, lens)
      .then((r) => {
        setRows(r.rows);
        setSections(r.sections);
        setError(null);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [runId, done, lens]);

  const shown = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (rows ?? []).filter(
      (r) =>
        (!onlyEdited || r.edited || r.key in pending) &&
        (!s ||
          r.key.toLowerCase().includes(s) ||
          r.section.toLowerCase().includes(s) ||
          (r.note ?? "").toLowerCase().includes(s) ||
          (r.source ?? "").toLowerCase().includes(s)),
    );
  }, [rows, q, onlyEdited, pending]);

  const grouped = useMemo(() => {
    const g = new Map<string, AssumptionRow[]>();
    for (const r of shown) g.set(r.block, [...(g.get(r.block) ?? []), r]);
    return g;
  }, [shown]);

  const changes = Object.keys(pending).length + reset.size;
  // each edited input held for the top bar's one run, one change an input, so a second batch of
  // edits adds to the first
  const apply = () => {
    const nameOf = (key: string) => rows?.find((r) => r.key === key)?.name ?? key;
    for (const [key, p] of Object.entries(pending)) {
      study.stage({
        id: `assumptions.${key}`,
        label: `${nameOf(key)}: ${typeof p.value === "object" ? JSON.stringify(p.value) : String(p.value)}${p.measured ? " (measured)" : ""}`,
        page: "settings",
        keys: [key],
        apply: (base) => nextParams(base as RunParams, { [key]: p }, new Set()),
      });
    }
    for (const key of reset) {
      study.stage({
        id: `assumptions.${key}`,
        label: `${nameOf(key)} back to its default`,
        page: "settings",
        keys: [key],
        apply: (base) => nextParams(base as RunParams, {}, new Set([key])),
      });
    }
    setPending({});
    setReset(new Set());
    setMsg("Held for the run: the Run button at the top counts it with every other change you made. Only the steps below what you changed re-run; the rest come from the cache.");
  };

  const importText = async (text: string, label: string) => {
    try {
      const header = text.split(/\r?\n/, 1)[0] ?? "";
      if (runId && header.includes("current") && header.includes("id")) {
        const out = await api.importRunAssumptions(runId, text, true, lens);
        if (out.errors.length) {
          setMsg(`${label}: ${out.errors.length} lines refused, nothing re-ran (${out.errors.slice(0, 3).join("; ")})`);
          return;
        }
        if (out.run_id) study.follow(out.run_id);
        setMsg(
          out.same_run_key
            ? `${label}: nothing changed, the same run.`
            : `${label}: ${out.changed.length} inputs changed; ${out.recompute.length} steps re-run on both lenses (${out.recompute.join(", ")}), the rest come from the cache.`,
        );
        return;
      }
      const set = await api.importAssumptions(text);
      if (set.errors.length) setMsg(`${label}: ${set.lines} lines read, ${set.errors.length} refused (${set.errors.slice(0, 3).join("; ")})`);
      // the set's inputs, held as one change for the top bar's one run
      study.stage({
        id: "assumptions.set",
        label: `The assumption set ${label}`,
        page: "settings",
        keys: [...Object.keys(set.assumptions ?? {}), ...(set.offer ? ["run.offer"] : []), ...(set.supply ? ["run.supply"] : []), ...Object.keys(set.run ?? {}).map((k) => `run.${k}`)],
        apply: (base) => ({
          assumptions: set.assumptions,
          offer: (set.offer as never) ?? base.offer ?? null,
          ...(set.supply ? { supply: set.supply } : {}),
          ...set.run,
        }),
      });
      if (!set.errors.length) setMsg(`${label}: ${set.lines} inputs loaded and held for the run; the Run button at the top counts them.`);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const saveCurrent = async () => {
    if (!runId || !setName.trim()) return;
    const csv = await api.assumptionsCsv(runId, lens);
    const next = [...sets.filter((s) => s.name !== setName.trim()), { name: setName.trim(), csv, saved_at: new Date().toISOString() }];
    setSets(next);
    saveSets(next);
    setMsg(`Saved "${setName.trim()}" in this browser.`);
    setSetName("");
  };

  return (
    <Frame asPage={asPage} title="Assumptions" onClose={onClose}>
      {asPage && <WorkingNotesSwitch explain />}
      {asPage && <FrameSwitch />}
      <p className="note">
        Every input this run used, blocks 1 to 9 and the loop, with the value used, its unit, the default,
        the source and the tag. An edit is tagged <TagChip tag="user" /> as a what-if, or{" "}
        <TagChip tag="measured" /> when you mark it as a quote or survey figure. Edits are counted on the
        Run button at the top, which starts one new run; only the blocks below what you changed re-run, on both lenses. The values shown are the{" "}
        {lens}'s: the rate, the operating model that leads and the cost cap it sets are the lens's defaults, not
        edits.
      </p>
      {error && <div className="error">{error}</div>}
      <div className="row">
        <ServeEveryone study={study} rows={rows ?? []} />
      </div>
      <div className="row">
        <input
          type="search"
          placeholder="Search inputs (name, block, source)"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="grow"
          aria-label="search inputs"
        />
        <select aria-label="Show inputs" value={onlyEdited ? "edited" : "all"} onChange={(e) => setOnlyEdited(e.target.value === "edited")}>
          <option value="all">All inputs</option>
          <option value="edited">Edited inputs only</option>
        </select>
      </div>
      <div className="row">
        <button className="primary" disabled={!changes} onClick={apply}>
          Add {changes || ""} {changes === 1 ? "change" : "changes"} to the run
        </button>
        {changes > 0 && (
          <button
            onClick={() => {
              setPending({});
              setReset(new Set());
            }}
          >
            Discard
          </button>
        )}
        <span className="grow" />
        {runId && (
          <a href={api.assumptionsCsvUrl(runId, lens)} download>
            Export this set (CSV)
          </a>
        )}
        <label className="chip">
          Import a set
          <input
            type="file"
            accept=".csv,text/csv"
            style={{ width: 150 }}
            onChange={async (e) => {
              const f = e.target.files?.[0];
              if (f) await importText(await f.text(), f.name);
              e.target.value = "";
            }}
          />
        </label>
      </div>
      <div className="row">
        <input
          type="text"
          placeholder="Name this set"
          value={setName}
          onChange={(e) => setSetName(e.target.value)}
          style={{ width: 180, fontFamily: "var(--body)" }}
        />
        <button disabled={!setName.trim() || !runId} onClick={() => void saveCurrent()}>
          Save in this browser
        </button>
        {sets.map((s) => (
          <span key={s.name} className="chip">
            <button className="link" onClick={() => void importText(s.csv, s.name)} title={`saved ${s.saved_at.slice(0, 16)}`}>
              {s.name}
            </button>
            <button
              className="link"
              aria-label={`delete ${s.name}`}
              onClick={() => {
                const next = sets.filter((x) => x.name !== s.name);
                setSets(next);
                saveSets(next);
              }}
            >
              ×
            </button>
          </span>
        ))}
      </div>
      {msg && <div className="callout info">{msg}</div>}
      {!rows && !error && <p className="note">Loading the inputs…</p>}
      {rows && (
        <p className="note">
          {shown.length} of {rows.length} inputs shown, {rows.filter((r) => r.edited).length} edited.
        </p>
      )}
      {rows && (
        <ScrollBox label="The run's inputs">
          <table className="t asm" data-testid="assumptions" data-reader-keep>
            <thead>
              <tr>
                <th>Input</th>
                <th>Value</th>
                <th>Unit</th>
                <th>Tag</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {[...grouped.entries()].map(([block, list]) => [
                <tr key={`h-${block}`} className="sec">
                  <td colSpan={5}>
                    {sections[block] ?? block} <span className="note">(an edit re-runs from {rerunWords(list[0]?.reruns)})</span>
                  </td>
                </tr>,
                ...list.map((r) => {
                  const p = pending[r.key];
                  const isReset = reset.has(r.key);
                  const edited = (r.edited && !isReset) || !!p;
                  const booleanInput = !r.choices?.length && typeof (r.value ?? r.default) === "boolean";
                  const choices = booleanInput ? [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] : r.choices;
                  const selected = p ? p.value : r.value;
                  // an assumed value as the run left it: the server's own audit, which
                  // covers every key, else, on an answer from before it
                  const audit = !edited && r.tag === "default" ? rowAudit(r, iso3) : null;
                  // the source of a sourced or proxy key
                  const found = audit === "sourced" || audit === "proxy" ? rowSource(r, iso3, (n) => lookup(n)?.reader ?? n) : null;
                  return (
                    <tr key={r.key} className={edited ? "edited" : undefined} data-key={r.key}>
                      <td className="name" title={r.note}>
                        {r.name}
                        {r.note && <div className="note">{r.note.length > 140 ? `${r.note.slice(0, 140)}…` : r.note}</div>}
                        {r.rerun_text && (
                          <div className="note reruns">
                            {r.rerun_text}
                            {onFocus && (
                              <>
                                {" "}
                                <button className="link" onClick={() => onFocus(r.key)}>
                                  on the run map
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="val">
                        {r.editable && choices?.length ? (
                          <select
                            aria-label={r.name}
                            value={String(selected ?? "")}
                            onChange={(e) => {
                              const v = e.target.value;
                              setPending((prev) => {
                                const next = { ...prev };
                                if (v === String(r.value)) delete next[r.key];
                                else next[r.key] = { value: booleanInput ? v === "true" : v, measured: false };
                                return next;
                              });
                            }}
                          >
                            {selected == null && <option value="" disabled>Not set</option>}
                            {choices.map((c) => (
                              <option key={c.value} value={c.value}>
                                {c.label}
                              </option>
                            ))}
                          </select>
                        ) : r.editable ? (
                          <input
                            type="text"
                            aria-label={r.key}
                            defaultValue={show(p ? p.value : r.value, r.key)}
                            key={`${r.key}-${show(r.value)}-${isReset}`}
                            onBlur={(e) => {
                              const text = e.target.value;
                              if (text === show(r.value, r.key)) return;
                              setPending((prev) => ({
                                ...prev,
                                [r.key]: { value: parse(text, r.default ?? r.value, r.key), measured: prev[r.key]?.measured ?? false },
                              }));
                            }}
                          />
                        ) : (
                          <span title={r.reason ?? ""}>{show(r.value, r.key)}</span>
                        )}
                        {priceKey(r.key) && <PriceDate price={priceKey(r.key)!} unknown={!!p} />}
                        {(edited || r.edited) && <div className="default">default {show(r.default, r.key)}</div>}
                        {p && (
                          <label className="note">
                            Evidence{" "}
                            <select
                              value={p.measured ? "measured" : "assumed"}
                              onChange={(e) =>
                                setPending((prev) => ({ ...prev, [r.key]: { ...p, measured: e.target.value === "measured" } }))
                              }
                            >
                              <option value="assumed">Study assumption</option>
                              <option value="measured">Quote or survey figure</option>
                            </select>
                          </label>
                        )}
                        {r.edited && !isReset && !p && (
                          <button className="link" onClick={() => setReset((prev) => new Set([...prev, r.key]))}>
                            reset
                          </button>
                        )}
                      </td>
                      <td className="unit">{r.unit ?? ""}</td>
                      <td className="tagc">
                        <TagChip
                          tag={(p ? (p.measured ? "measured" : "user") : isReset ? "default" : r.tag) as Tag}
                          hover={audit === "unsourced" ? NOT_YET_SOURCED : audit === "model_choice" ? modelChoiceText(r.note) : found?.hover ?? null}
                        />
                      </td>
                      <td className="src" data-audit={audit ?? undefined} title={found?.hover}>
                        {audit === "unsourced" ? (
                          "Not yet sourced"
                        ) : audit === "model_choice" ? (
                          "Model choice"
                        ) : found?.url ? (
                          <a href={found.url} target="_blank" rel="noreferrer">
                            {found.column}
                          </a>
                        ) : (
                          found?.column ?? r.source
                        )}
                      </td>
                    </tr>
                  );
                }),
              ])}
            </tbody>
          </table>
        </ScrollBox>
      )}
    </Frame>
  );
}
