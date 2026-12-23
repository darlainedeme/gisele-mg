// The run's lit areas, read once per run, and only once Served today is opened: no other sub-page
// asks. The rules and the words are in `servedAreas.ts`.

import { useEffect, useState } from "react";
import { api } from "./api";
import type { ServedAreasResponse } from "./servedAreas";

/** The run's lit areas, or null where the API or the run has none yet. */
export function useServedAreas(runId: string | null | undefined, wanted: boolean): ServedAreasResponse | null {
  const [held, setHeld] = useState<{ runId: string; areas: ServedAreasResponse | null } | null>(null);
  const have = Boolean(runId && held?.runId === runId);
  useEffect(() => {
    if (!runId || !wanted || have) return;
    let live = true;
    api
      .servedAreas(runId)
      .then((r) => live && setHeld({ runId, areas: r && typeof r === "object" && "status" in r ? r : null }))
      .catch(() => live && setHeld({ runId, areas: null }));
    return () => {
      live = false;
    };
  }, [runId, wanted, have]);
  return runId && held?.runId === runId ? held.areas : null;
}
