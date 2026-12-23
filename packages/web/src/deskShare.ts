import { api } from "./api";
import type { Lens } from "./types";

// The footer and Summary share this existing read of the run's input register.
const DESK = new Map<string, Promise<{ desk: number; total: number }>>();

export function deskShare(runId: string, lens: Lens): Promise<{ desk: number; total: number }> {
  const key = `${runId}@${lens}`;
  let p = DESK.get(key);
  if (!p) {
    p = api.assumptions(runId, lens).then((a) => ({
      desk: a.rows.filter((r) => r.tag === "default" || r.tag === "proxy" || r.tag === "reference").length,
      total: a.rows.length,
    }));
    p.catch(() => DESK.delete(key));
    DESK.set(key, p);
  }
  return p;
}
