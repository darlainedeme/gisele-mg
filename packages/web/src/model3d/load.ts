// The 3D model's heights and ground: one request per run, shared by the page and the prefetch that
// starts once the run's pages have landed, so the tab opens warm (principle 5). The first request
// reads Google's bucket and block 5's elevation model; the API caches both, so it is the only slow
// one.

import type { Lens } from "../types";
import { api } from "../api";
import type { Model3D } from "./scene";
import { tourIsReadOnly } from "../tour/state";

const pending = new Map<string, Promise<Model3D>>();

export function loadModel3d(runId: string, lens: Lens = "planner"): Promise<Model3D> {
  const key = `${tourIsReadOnly() ? "reference/" : ""}${runId}/${lens}`;
  let p = pending.get(key);
  if (!p) {
    p = api.model3d(runId, lens);
    // a failure is not kept, so the page can ask again
    p.catch(() => pending.delete(key));
    pending.set(key, p);
  }
  return p;
}
