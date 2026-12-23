// The study the user is working on: its site, the current run, and every block output and map layer
// as it lands. Polls the run while blocks compute and fetches each block the moment it is done, so
// pages fill in as their block lands (compute ahead). A new run for the same site (a new offer, an
// override) keeps the previous outputs on screen until the new ones arrive, so nothing flashes
// empty.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { incomeBlocks } from "./incomeFeedback";
import { pvMarked, pvMarkedLayers } from "./pvMark";
import { api, apiHost, ApiError, type SiteRequest } from "./api";
import {
  branchName,
  FINISHED,
  project,
  projectRows,
  runLenses,
  shownLens,
  splitBranch,
  storedLens,
  storeLens,
} from "./lens";
import { COSTED_FILES, costedReady, swapBlocks, withRange, type Costed } from "./sizing";
import { selectedKey, type Selected } from "./supplySelected";
import type { Blocks, FC, Lens, RunParams, RunStatus, SiteResponse } from "./types";
import { combine, rerunParams, whoOf, withChange, type PendingChange } from "./pending";

// blocks 4 to 7 feed the preview pages 5 to 8; the grid route shows on the context page;
// page 7 shows the supply preview, on the meters alone, until block 6's full sizing with the
// network's losses lands
export const BLOCKS = [
  "block1",
  "block2",
  "block3",
  "block4",
  "block3_income",
  "block4_income",
  "block5",
  "block5_pick",
  "block6_preview",
  "block6",
  "block7",
  "block7_connect",
  "block8",
  "block9",
  "affordability",
  "affordability_range",
  "block9_rates",
  "grid_route",
  "block7_plots",
  "block6_mgpy",
  "block6_wind_check",
  "block6_biomass_check",
] as const;
export type BlockName = (typeof BLOCKS)[number];
// a block from the cache is as finished as one computed now
export { FINISHED };

// a block that failed to load is asked for again twice, 2 s then 5 s later, before the page says it
// could not load it and offers a retry (a page never sits on "computing" for a step that is done)
export const LOAD_WAITS_MS = [2000, 5000];
// the steps MicroGridsPy's re-cost puts in place of the preview's (`swapBlocks`)
const SWAPPED = new Set(["block6", "block8", "block9"]);

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** `fn` again after each wait while it fails; the last failure is thrown. */
export async function withRetries<T>(
  fn: () => Promise<T>,
  waits: number[] = LOAD_WAITS_MS,
  sleep: (ms: number) => Promise<void> = pause,
): Promise<T> {
  for (let i = 0; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i >= waits.length) throw e;
      await sleep(waits[i]);
    }
  }
}
const FAST_MS = 500; // the first ten seconds, while the pages fill
const SLOW_MS = 2000; // then every two seconds until the run is done

/** What the run poll needs from the page, so a test can drive its clock and visibility. */
export interface PollEnv {
  hidden: () => boolean;
  /** calls `fn` whenever the tab is shown again; returns the unsubscribe */
  onShown: (fn: () => void) => () => void;
  setTimer: (fn: () => void, ms: number) => number;
  clearTimer: (id: number) => void;
  now: () => number;
}

export const browserPollEnv: PollEnv = {
  hidden: () => typeof document !== "undefined" && document.hidden,
  onShown: (fn) => {
    if (typeof document === "undefined") return () => {};
    const on = () => {
      if (!document.hidden) fn();
    };
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  },
  setTimer: (fn, ms) => window.setTimeout(fn, ms),
  clearTimer: (id) => window.clearTimeout(id),
  now: () => performance.now(),
};

/** Polls the run while it computes: fast while the pages fill, then every two seconds, and not at
 * all while the tab is hidden (a tab left open on a run kept asking all night).
 * A hidden tab asks nothing; the poll asks again the moment the tab is shown. `onStatus` says
 * whether to keep polling; `onMiss` hears each failed poll with the count in a row. Returns the
 * stop function. */
export function pollRun(
  fetchStatus: () => Promise<RunStatus>,
  onStatus: (s: RunStatus) => boolean,
  onMiss: (misses: number, e: unknown) => void,
  env: PollEnv = browserPollEnv,
): () => void {
  let stop = false;
  let timer = 0;
  let waiting = false; // a tick is due but the tab is hidden
  let misses = 0;
  const started = env.now();
  const next = () => (env.now() - started < 10000 ? FAST_MS : SLOW_MS);
  const later = (ms: number) => {
    timer = env.setTimer(() => void tick(), ms);
  };
  const tick = async () => {
    if (stop) return;
    if (env.hidden()) {
      waiting = true;
      return;
    }
    try {
      const s = await fetchStatus();
      if (stop) return;
      misses = 0;
      if (onStatus(s)) later(next());
    } catch (e) {
      if (stop) return;
      misses += 1;
      onMiss(misses, e);
      later(SLOW_MS);
    }
  };
  const unsubscribe = env.onShown(() => {
    if (waiting && !stop) {
      waiting = false;
      void tick();
    }
  });
  void tick();
  return () => {
    stop = true;
    env.clearTimer(timer);
    unsubscribe();
  };
}

export interface Timing {
  siteMs?: number; // request to site card on screen
  blocksMs: Partial<Record<BlockName, number>>; // site fixed to block output on screen
}

export function useStudy(initialLens?: Lens) {
  const [site, setSite] = useState<SiteResponse | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  // the run's status, its outputs, the run each came from and its layers, all by stored name: a
  // step that varies on the lens once per lens (`block6@planner`), the shared ones by their plain
  // names; the pages read them through the lens below
  const [statusAll, setStatus] = useState<RunStatus | null>(null);
  const [rawBlocks, setBlocks] = useState<Record<string, unknown>>({});
  const [rawBlockRun, setBlockRun] = useState<Record<string, string>>({});
  const [rawLayers, setLayers] = useState<Record<string, FC>>({});
  // MicroGridsPy's re-cost of the verdict's point, blocks 6, 8 and 9 in full, by the stored name of
  // its step (`block6_mgpy@planner`) and the run it came from: once it lands, the pages render it
  // in place of the preview's, every number from one sizing
  const [rawCosted, setCosted] = useState<Record<string, Costed>>({});
  const [rawCostedRun, setCostedRun] = useState<Record<string, string>>({});
  // Supply's figures as the server selects them, by lens, under the key of the choice they answer:
  // asked again only when the run's answer names another choice
  const [rawSelected, setSelected] = useState<Record<string, { key: string; body: Selected }>>({});
  const selectedFetched = useRef(new Set<string>());
  // the lens this browser shows, the planner at first
  const [chosenLens, setChosenLens] = useState<Lens>(() => initialLens ?? storedLens());
  const [error, setError] = useState<string | null>(null);
  // blocks that are done but could not be loaded after the retries, by run and stored
  // name, with why: the page says so and offers a retry
  const [loadErrors, setLoadErrors] = useState<Record<string, string>>({});
  const [connection, setConnection] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [timing, setTiming] = useState<Timing>({ blocksMs: {} });
  const fetched = useRef(new Set<string>());
  const t0 = useRef(0);

  // `block` is the stored name: both lenses' branches load as they land, so the switch
  // between them needs no request
  const loadBlock = useCallback(async (rid: string, block: string) => {
    const key = `${rid}/${block}`;
    if (fetched.current.has(key)) return;
    fetched.current.add(key);
    try {
      const [out, index, fcs] = await withRetries(async () => {
        const [o, ix] = await Promise.all([
          api.block(rid, block),
          api
            .blockIndex(rid, block)
            .catch(() => ({ layers: [] as string[], files: [] })),
        ]);
        const f = await Promise.all(ix.layers.map((name) => api.layer(rid, block, name)));
        return [o, ix, f] as const;
      });
      // MicroGridsPy's step: its blocks 6, 8 and 9 land with it, so the chip turns done
      // and the pages swap to its sizing in the same render
      const costed =
        splitBranch(block)[0] === "block6_mgpy" && costedReady(out)
          ? await Promise.all(
              Object.values(COSTED_FILES).map((f) => api.blockFile(rid, block, f)),
            )
          : null;
      if (costed) {
        const [block6, block8, block9] = costed;
        setCosted((prev) => ({ ...prev, [block]: { block6, block8, block9 } }));
        setCostedRun((prev) => ({ ...prev, [block]: rid }));
      }
      setLayers((prev) => {
        const next = { ...prev };
        index.layers.forEach((name, i) => (next[`${block}/${name}`] = fcs[i]));
        return next;
      });
      setBlocks((prev) => ({ ...prev, [block]: out }));
      setBlockRun((prev) => ({ ...prev, [block]: rid }));
      setLoadErrors((prev) => {
        if (!(key in prev)) return prev;
        const next = { ...prev };
        delete next[key];
        return next;
      });
      if (t0.current) {
        const ms = performance.now() - t0.current;
        const step = splitBranch(block)[0] as BlockName;
        setTiming((prev) =>
          prev.blocksMs[step] !== undefined
            ? prev
            : { ...prev, blocksMs: { ...prev.blocksMs, [step]: ms } },
        );
      }
    } catch (e) {
      // the page names the block it could not load and offers a retry; a later poll or
      // the retry asks again
      fetched.current.delete(key);
      setLoadErrors((prev) => ({ ...prev, [key]: e instanceof Error ? e.message : String(e) }));
    }
  }, []);

  // poll the run while it computes (pollRun: fast, then every two seconds, paused while
  // the tab is hidden); after three failures in a row the pages say which host they lost
  useEffect(() => {
    if (!runId) return;
    return pollRun(
      () => api.run(runId),
      (s) => {
        setConnection(null);
        setStatus(s);
        if (s.run.moved_to) {
          // block 7 moved the power house and the run goes on from block 5 in a new one, as if the
          // user had moved it: follow it
          setRunId(s.run.moved_to);
          return false;
        }
        for (const b of s.blocks) {
          if (
            FINISHED.has(b.status) &&
            (BLOCKS as readonly string[]).includes(splitBranch(b.block)[0])
          ) {
            void loadBlock(runId, b.block);
          }
        }
        return s.run.status !== "done" && s.run.status !== "failed";
      },
      (misses, e) => {
        if (misses >= 3) {
          const why = e instanceof Error ? e.message : String(e);
          setConnection(
            `Lost contact with ${apiHost}: ${why}. Retrying every ${SLOW_MS / 1000} s.`,
          );
        }
      },
    );
  }, [runId, loadBlock]);

  // One that fails to load is asked for again on the next new choice.
  useEffect(() => {
    if (!runId || !statusAll?.supply || statusAll.run.run_id !== runId) return;
    for (const [lens, choice] of Object.entries(statusAll.supply)) {
      const key = selectedKey(runId, lens, choice);
      if (!key || selectedFetched.current.has(key)) continue;
      selectedFetched.current.add(key);
      api
        .supplySelected(runId, lens as Lens)
        .then((body) => setSelected((prev) => ({ ...prev, [lens]: { key, body: body as Selected } })))
        .catch(() => selectedFetched.current.delete(key));
    }
  }, [runId, statusAll]);

  // the edits held for the next run: they survive moving between pages and clear when the run they
  // start begins, or when the study changes
  const [pending, setPending] = useState<PendingChange[]>([]);
  const stage = useCallback((c: PendingChange) => setPending((prev) => withChange(prev, c)), []);
  const unstage = useCallback((id: string) => setPending((prev) => prev.filter((c) => c.id !== id)), []);
  const clearPending = useCallback(() => setPending([]), []);
  const siteId = site?.site.site_id ?? null;
  useEffect(() => setPending([]), [siteId]);

  const reset = useCallback(() => {
    setPending([]);
    setSite(null);
    setRunId(null);
    setStatus(null);
    setBlocks({});
    setBlockRun({});
    setLayers({});
    setCosted({});
    setCostedRun({});
    setSelected({});
    selectedFetched.current.clear();
    setError(null);
    setLoadErrors({});
    setConnection(null);
    fetched.current.clear();
  }, []);

  const adopt = useCallback(
    (res: SiteResponse, started: number) => {
      reset();
      setSite(res);
      t0.current = started;
      setTiming({ siteMs: performance.now() - started, blocksMs: {} });
      if (res.run) setRunId(res.run.run_id);
    },
    [reset],
  );

  const guard = useCallback(
    async <T>(label: string, fn: () => Promise<T>): Promise<T | null> => {
      setBusy(label);
      setError(null);
      try {
        return await fn();
      } catch (e) {
        setError(
          e instanceof ApiError || e instanceof Error ? e.message : String(e),
        );
        return null;
      } finally {
        setBusy(null);
      }
    },
    [],
  );

  // a place picked fixes the site and starts nothing: the first run waits for Run, so what the
  // reader sets before it goes into that run. The server keeps its own default, a run with the
  // site, for the scripts that ask for one
  const [firstYear, setFirstYear] = useState<number | null>(null);
  const createSite = useCallback(
    async (req: SiteRequest) => {
      const started = performance.now();
      const res = await guard("fixing the site", () => api.createSite({ ...req, auto_run: false }));
      if (res) {
        adopt(res, started);
        setFirstYear(req.as_of_year ?? null);
      }
      return res;
    },
    [adopt, guard],
  );

  const uploadSite = useCallback(
    async (
      file: File,
      extra: { crs?: string; name?: string; as_of_year?: number | null },
    ) => {
      const started = performance.now();
      setBusy("reading the file");
      setError(null);
      try {
        const res = await api.uploadSite(file, extra);
        adopt(res, started);
        return { ok: true as const };
      } catch (e) {
        if (
          e instanceof ApiError &&
          (e.detail as { crs_required?: boolean })?.crs_required
        ) {
          return { ok: false as const, crsRequired: true, message: e.message };
        }
        setError(e instanceof Error ? e.message : String(e));
        return { ok: false as const, crsRequired: false };
      } finally {
        setBusy(null);
      }
    },
    [adopt],
  );

  const openRun = useCallback(
    async (rid: string) => {
      const res = await guard("opening the run", async () => {
        const s = await api.run(rid);
        const st = await api.site(s.run.site_id);
        return { s, st };
      });
      if (!res) return;
      reset();
      setSite(res.st);
      setStatus(res.s);
      t0.current = 0;
      setRunId(rid);
    },
    [guard, reset],
  );

  // the study's new name: the server keeps it in the registry only, so no key and no stored output
  // moves, and the header reads it at once
  const renameSite = useCallback(
    async (name: string): Promise<boolean> => {
      if (!site) return false;
      const res = await guard("renaming the study", () => api.renameSite(site.site.site_id, name));
      if (res) setSite((prev) => (prev ? { ...prev, site: res.site } : res));
      return Boolean(res);
    },
    [guard, site],
  );

  // a new run for the same site with some parameters changed; unchanged
  // blocks come back from the block cache at once
  const rerun = useCallback(
    async (changes: Partial<RunParams>, who?: string) => {
      if (!site) return;
      // the stored run's parameters with the changes on top, never fresh nor a field
      // return (pending.ts, rerunParams)
      const params = rerunParams(statusAll?.run.params, changes);
      const res = await guard("starting the run", () =>
        api.startRun(site.site.site_id, params, who),
      );
      if (res) {
        t0.current = performance.now();
        setTiming((prev) => ({ ...prev, blocksMs: {} }));
        setRunId(res.run_id);
      }
    },
    [guard, site, statusAll],
  );

  // the first run of a site fixed with none: the server's defaults, the year the site was fixed as
  // of, and every change held before it. The held changes clear once the run has started, so a
  // refused start keeps them
  const startFirst = useCallback(async () => {
    if (!site || runId) return;
    const params: Partial<RunParams> = { ...(firstYear !== null ? { as_of_year: firstYear } : {}), ...combine({}, pending) };
    const who = whoOf(pending);
    const res = await guard("starting the run", () => api.startRun(site.site.site_id, params, who));
    if (res) {
      setPending([]);
      t0.current = performance.now();
      setTiming((prev) => ({ ...prev, blocksMs: {} }));
      setRunId(res.run_id);
    }
  }, [guard, site, runId, firstYear, pending]);

  // one run with every held change: each on top of the run's parameters and the changes before it,
  // with the twin's author when a change is theirs
  const runPending = useCallback(async () => {
    if (!pending.length) return;
    const { lens: _old, loop_rerun: _rerun, ...base } = statusAll?.run.params ?? ({} as Partial<RunParams>);
    void _old;
    void _rerun;
    const changes = combine(base, pending);
    const who = whoOf(pending);
    setPending([]);
    await rerun(changes, who);
  }, [pending, statusAll, rerun]);

  // follow a run the server started for this site (an imported assumptions file)
  const follow = useCallback((rid: string) => {
    t0.current = performance.now();
    setTiming((prev) => ({ ...prev, blocksMs: {} }));
    setRunId(rid);
  }, []);

  // the lens the page shows: the chosen one when the run holds it, and everything the pages read,
  // projected onto plain names for it
  const lens = shownLens(statusAll, chosenLens);
  const lenses = useMemo(() => runLenses(statusAll), [statusAll]);
  const setLens = useCallback((l: Lens) => {
    setChosenLens(l);
    storeLens(l);
  }, []);
  const runOf = useCallback((key: string) => rawBlockRun[key.split("/")[0]], [rawBlockRun]);
  // the stored name of MicroGridsPy's step under the lens shown, and its re-cost when it
  // belongs to the run on screen
  const costedName = branchName("block6_mgpy", lens, statusAll);
  const costed =
    rawCosted[costedName] && rawCostedRun[costedName] === runId ? rawCosted[costedName] : null;
  // the server's selection for the lens shown, only while it answers the run's current choice
  const selKey = selectedKey(runId, lens, statusAll?.supply?.[lens]);
  const supplySelected = selKey && rawSelected[lens]?.key === selKey ? rawSelected[lens].body : null;
  // once MicroGridsPy is done the pages read its sizing of the verdict's point: blocks 6, 8 and 9
  // in full, and the loop's own facts with its point the verdict's second line lands from its own
  // step after the pages: merged into the loop's output as it lands, `pending` until then
  const rangeStatus =
    statusAll?.blocks.find((b) => b.block === branchName("affordability_range", lens, statusAll))?.status ?? null;
  // whether a page's output under a lens is this very run's: MicroGridsPy's swapped blocks
  // are (their re-cost is taken only from the run on screen), the others by the run each
  // came from, so an earlier run's output shown while this one computes keeps its own words
  const fromThisRun = useCallback(
    (l: Lens, swapped: boolean) => {
      const from = project(rawBlockRun, l, runOf, runId);
      return (name: string) => (swapped && SWAPPED.has(name)) || from[name] === runId;
    },
    [rawBlockRun, runOf, runId],
  );
  const blocks = useMemo(() => {
    const p = incomeBlocks(project(rawBlocks, lens, runOf, runId), statusAll?.run.params, name => rawBlockRun[name] === runId);
    const aff = p.affordability as Record<string, unknown> | undefined;
    const merged = aff
      ? { ...p, affordability: withRange(aff, p.affordability_range as Record<string, unknown> | undefined, rangeStatus) }
      : p;
    return pvMarked(swapBlocks(merged, costed), statusAll?.run.params, fromThisRun(lens, costed !== null)) as Blocks;
  }, [rawBlocks, lens, runOf, runId, costed, rangeStatus, statusAll, rawBlockRun, fromThisRun]);
  // either lens's outputs whatever the lens shown: as the pages read them, MicroGridsPy's re-cost
  // swapped in once it landed, and the loop's own output before the swap, which keeps the
  // affordable tariff's figures (the preview's at every site)
  const lensView = useCallback(
    (l: Lens): { blocks: Blocks; unswapped: Blocks; swapped: boolean; blockRun: Partial<Record<BlockName, string>> } => {
      const p = incomeBlocks(project(rawBlocks, l, runOf, runId), statusAll?.run.params, name => rawBlockRun[name] === runId);
      const aff = p.affordability as Record<string, unknown> | undefined;
      const range =
        statusAll?.blocks.find((b) => b.block === branchName("affordability_range", l, statusAll))?.status ?? null;
      const merged = aff
        ? { ...p, affordability: withRange(aff, p.affordability_range as Record<string, unknown> | undefined, range) }
        : p;
      const name = branchName("block6_mgpy", l, statusAll);
      const c = rawCosted[name] && rawCostedRun[name] === runId ? rawCosted[name] : null;
      const params = statusAll?.run.params;
      return {
        blocks: pvMarked(swapBlocks(merged, c), params, fromThisRun(l, c !== null)) as Blocks,
        unswapped: pvMarked(merged, params, fromThisRun(l, false)) as Blocks,
        swapped: c !== null,
        blockRun: project(rawBlockRun, l, runOf, runId) as Partial<Record<BlockName, string>>,
      };
    },
    [rawBlocks, runOf, runId, statusAll, rawCosted, rawCostedRun, rawBlockRun, fromThisRun],
  );
  const blockRun = useMemo(
    () => project(rawBlockRun, lens, runOf, runId) as Partial<Record<BlockName, string>>,
    [rawBlockRun, lens, runOf, runId],
  );
  const layers = useMemo(
    () => pvMarkedLayers(project(rawLayers, lens, runOf, runId), statusAll?.run.params, (key) => runOf(key) === runId),
    [rawLayers, lens, runOf, runId, statusAll],
  );
  const status = useMemo(
    () => (statusAll ? { ...statusAll, blocks: projectRows(statusAll.blocks, lens) } : null),
    [statusAll, lens],
  );
  // a step's stored name under the lens shown (the business page's year-by-year table)
  const nameOf = useCallback(
    (step: string) => branchName(step, lens, statusAll),
    [lens, statusAll],
  );
  // why a step that is done could not be loaded under the lens shown, and its retry
  const loadError = useCallback(
    (step: string): string | null =>
      runId ? (loadErrors[`${runId}/${branchName(step, lens, statusAll)}`] ?? null) : null,
    [loadErrors, runId, lens, statusAll],
  );
  const retryBlock = useCallback(
    (step: string) => {
      if (!runId) return;
      const name = branchName(step, lens, statusAll);
      setLoadErrors((prev) => {
        const next = { ...prev };
        delete next[`${runId}/${name}`];
        return next;
      });
      void loadBlock(runId, name);
    },
    [runId, lens, statusAll, loadBlock],
  );

  // block 7's recommended plot, applied from pages 5 and 8: the server starts the same pinned rerun
  // a drag starts, and the page follows it; the move is the one the lens on screen recommends
  const applyMove = useCallback(async () => {
    if (!runId) return;
    const res = await guard("moving the power house", () => api.applyMove(runId, lens));
    if (res) {
      t0.current = performance.now();
      setTiming((prev) => ({ ...prev, blocksMs: {} }));
      setRunId(res.run_id);
    }
  }, [guard, runId, lens]);

  return {
    site,
    renameSite,
    runId,
    status,
    statusAll,
    blocks,
    blockRun,
    layers,
    // every sizing-derived number on the pages is MicroGridsPy's (its re-cost landed)
    swapped: costed !== null,
    costedName,
    // Supply's figures as the server selects them under the lens shown, or null
    supplySelected,
    lensView,
    lens,
    lenses,
    chosenLens,
    setLens,
    nameOf,
    error,
    loadError,
    retryBlock,
    connection,
    busy,
    timing,
    setError,
    createSite,
    uploadSite,
    openRun,
    rerun,
    follow,
    applyMove,
    reset,
    pending,
    stage,
    unstage,
    clearPending,
    runPending,
    // a site fixed with no run yet, and the press that starts its first one
    firstRun: Boolean(site) && !runId,
    startFirst,
  };
}

export type Study = ReturnType<typeof useStudy>;

// a block's state for the step bar: not started, running, ready, or stale (an
// earlier output shown while the new run computes it), or failed
export function blockState(
  study: Study,
  block: BlockName,
): "none" | "running" | "ready" | "stale" | "failed" {
  const row = study.status?.blocks.find((b) => b.block === block);
  const shown = study.blocks[block] !== undefined;
  const current = study.blockRun[block] === study.runId;
  if (row?.status === "failed") return "failed";
  if (shown && current) return "ready";
  if (shown) return "stale";
  if (study.runId) return "running";
  return "none";
}
