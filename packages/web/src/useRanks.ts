// The run's ranks, read once per run, and only once a sub-page that places a figure is opened: a
// page that places none never asks. The rules are in `ranks.ts`.

import { useEffect, useState } from "react";
import { api } from "./api";
import type { RanksResponse } from "./ranks";

/** The run's ranks, or null where the API, the run or the country has none yet. */
export function useRanks(runId: string | null | undefined, wanted: boolean): RanksResponse | null {
  const [held, setHeld] = useState<{ runId: string; ranks: RanksResponse | null } | null>(null);
  const have = Boolean(runId && held?.runId === runId);
  useEffect(() => {
    if (!runId || !wanted || have) return;
    let live = true;
    api
      .ranks(runId)
      .then((r) => live && setHeld({ runId, ranks: r && typeof r === "object" && "status" in r ? r : null }))
      .catch(() => live && setHeld({ runId, ranks: null }));
    return () => {
      live = false;
    };
  }, [runId, wanted, have]);
  return runId && held?.runId === runId ? held.ranks : null;
}
