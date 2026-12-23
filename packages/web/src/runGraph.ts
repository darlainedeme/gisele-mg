// The run graph (GET /api/graph), fetched once for every part of the app that asks what a
// change re-runs: Study options' held switches and the top bar's "Run with changes".

import { api } from "./api";
import type { GraphExport } from "./types";

let graphOnce: Promise<GraphExport> | null = null;

/** The run graph, fetched once. */
export function runGraph(): Promise<GraphExport> {
  graphOnce ??= api.graph();
  return graphOnce;
}
