// The run's map layers: the hook beside `runLayers`, which stays free of the API so its rules test
// without a browser. Asked for until they are there (`runLayersPoll`), once for every page part
// that reads them.

import { useEffect, useState } from "react";
import { api } from "./api";
import { manifestKey, pollLayers, type LayersPoll, type LayersState } from "./runLayersPoll";
import type { RunLayerManifest } from "./runLayers";
import { FINISHED } from "./study";
import type { RunStatus } from "./types";

interface Shared {
  poll: LayersPoll;
  manifest: RunLayerManifest | null;
  readers: Set<(m: RunLayerManifest) => void>;
  state: LayersState;
  watchers: Set<(s: LayersState) => void>;
  /** whether the run still computes, and what it has finished, as the page last heard */
  running: boolean;
  progress: string | null;
}

const SHARED = new Map<string, Shared>();

/** Where a run's answer has got to: whether it still computes, and one word that changes each
 * time a step of it finishes or it ends. Null where the answer is another run's, or none yet. */
export function runProgress(status: RunStatus | null | undefined, runId: string | null | undefined): { running: boolean; progress: string } | null {
  if (!runId || status?.run.run_id !== runId) return null;
  const running = status.run.status !== "done" && status.run.status !== "failed";
  return { running, progress: `${status.run.status}:${status.blocks.filter((b) => FINISHED.has(b.status)).length}` };
}

function read(runId: string, reader: (m: RunLayerManifest) => void): () => void {
  let s = SHARED.get(runId);
  if (!s) {
    const made: Shared = {
      poll: { nudge: () => {}, again: () => {}, stop: () => {} },
      manifest: null,
      readers: new Set(),
      state: "asking",
      watchers: new Set(),
      running: false,
      progress: null,
    };
    SHARED.set(runId, made);
    made.poll = pollLayers(
      (again) => api.mapLayers(runId, again),
      () => made.running,
      (m) => {
        made.manifest = m;
        made.readers.forEach((r) => r(m));
      },
      undefined,
      (state) => {
        made.state = state;
        made.watchers.forEach((w) => w(state));
      },
    );
    s = made;
  }
  const shared = s;
  shared.readers.add(reader);
  if (shared.manifest) reader(shared.manifest);
  return () => {
    shared.readers.delete(reader);
    if (shared.readers.size) return;
    shared.poll.stop();
    SHARED.delete(runId);
  };
}

/** The run's map layers; none where the API or the run has none. `status` is the run's answer,
 * so the layers a run in progress stores are read as it stores them. */
export function useRunLayers(runId: string | null | undefined, status?: RunStatus | null): RunLayerManifest | null {
  const [got, setGot] = useState<{ runId: string; manifest: RunLayerManifest } | null>(null);
  const heard = runProgress(status, runId);
  const running = heard?.running;
  const progress = heard?.progress;
  useEffect(() => {
    if (!runId) return;
    return read(runId, (manifest) =>
      setGot((cur) => (cur?.runId === runId && manifestKey(cur.manifest) === manifestKey(manifest) ? cur : { runId, manifest })),
    );
  }, [runId]);
  useEffect(() => {
    const s = runId ? SHARED.get(runId) : undefined;
    if (!s || progress === undefined || running === undefined || s.progress === progress) return;
    s.progress = progress;
    s.running = running;
    s.poll.nudge();
  }, [runId, running, progress]);
  return got && got.runId === runId ? got.manifest : null;
}

/** How the run's layers are, for the map's message; read beside `useRunLayers`, which asks. */
export function useLayersState(runId: string | null | undefined): LayersState {
  const [state, setState] = useState<LayersState>("asking");
  useEffect(() => {
    const s = runId ? SHARED.get(runId) : undefined;
    setState(s?.state ?? "asking");
    if (!s) return;
    s.watchers.add(setState);
    return () => void s.watchers.delete(setState);
  }, [runId]);
  return state;
}

/** Asks for the run's layers again: the map's Try again. */
export function askLayersAgain(runId: string | null | undefined): void {
  if (runId) SHARED.get(runId)?.poll.again();
}
