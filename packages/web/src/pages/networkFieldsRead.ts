
import { useEffect, useState } from "react";
import { api } from "../api";
import type { FC } from "../types";
import type { AlternativesAnswer, MotorsAnswer } from "./networkFields";

/** One read while `on`, kept for the run and lens; null while it is read, or where the server has
 * no such route or the run no such output. */
function useRead<T>(key: string | null, read: () => Promise<T>, ok: (d: T) => boolean): T | null {
  const [got, setGot] = useState<{ key: string; data: T | null } | null>(null);
  useEffect(() => {
    if (!key || got?.key === key) return;
    let live = true;
    read()
      .then((d) => live && setGot({ key, data: ok(d) ? d : null }))
      .catch(() => live && setGot({ key, data: null }));
    return () => {
      live = false;
    };
    // `read` and `ok` follow the key
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, got?.key]);
  return got?.key === key ? got.data : null;
}

/** The run's motor checks with their locations and reasons, read on Checks. */
export function useNetworkMotors(runId: string | null, lens: string, on: boolean): MotorsAnswer | null {
  return useRead(on && runId ? `${runId}?${lens}` : null, () => api.networkMotors(runId!, lens), (d) => Array.isArray(d?.rows));
}

/** The options the network search evaluated, read on LV or MV. */
export function useNetworkAlternatives(runId: string | null, lens: string, on: boolean): AlternativesAnswer | null {
  return useRead(on && runId ? `${runId}?${lens}` : null, () => api.networkAlternatives(runId!, lens), (d) => Array.isArray(d?.options));
}

/** The route of the option `id`, read when the reader picks it: undefined while it is read, null
 * where the run stores none for it. */
export function useOptionRoute(runId: string | null, lens: string, id: string | null): FC | null | undefined {
  const key = runId && id ? `${runId}?${lens}&${id}` : null;
  const [got, setGot] = useState<{ key: string; data: FC | null } | null>(null);
  useEffect(() => {
    if (!key || !runId || !id || got?.key === key) return;
    let live = true;
    api
      .networkAlternatives(runId, lens, id)
      .then((d) => live && setGot({ key, data: d?.geometry && Array.isArray(d.geometry.features) && d.geometry.features.length ? d.geometry : null }))
      .catch(() => live && setGot({ key, data: null }));
    return () => {
      live = false;
    };
  }, [key, runId, lens, id, got?.key]);
  if (!key) return null;
  return got?.key === key ? got.data : undefined;
}

