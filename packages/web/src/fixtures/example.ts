// The recorded example the tour replays: one finished study of the invented village, written by
// scripts/record_example.py. No real place is in it. Each answer is read by its address.

import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";

const DIR = join(__dirname, "..", "..", "example");

const read = (file: string) => JSON.parse(readFileSync(join(DIR, file), "utf8"));

export const { run: RUN, site: SITE } = read("ids.json") as { run: string; site: string };

/** One recorded answer's body, by its address. */
export function example<T = any>(path: string): T {
  const key = createHash("sha256").update(`GET ${path}`).digest("hex").slice(0, 24);
  return JSON.parse(gunzipSync(readFileSync(join(DIR, `${key}.gz`))).toString("utf8")) as T;
}

/** An answer of the example's run, by what follows the run in its address. */
export const ofRun = <T = any>(tail: string): T => example<T>(`/api/runs/${RUN}${tail}`);

/** Every address recorded with an answer, less the ones that aren't JSON. */
export function examplePaths(): string[] {
  return readdirSync(DIR)
    .filter((f) => f.endsWith(".json") && f !== "ids.json")
    .map((f) => read(f) as { url: string; status: number; type: string })
    .filter((m) => m.status === 200 && m.type.includes("json"))
    .map((m) => m.url);
}
