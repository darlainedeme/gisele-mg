// A sentence slot a tab fills from its own read must never be one the run's shared values fill on
// that page: the run's figure would stand in the tab's slot before the tab's read arrives, or for
// good where the tab has nothing to give.

import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p, reportUrl: () => "" }));
import { RUN, examplePaths, example } from "./fixtures/example";
import { fill, rowsFor, type Values } from "./narrative";
import { withExtra } from "./narrativeExtra";
import { narrativeValues } from "./narrativeValues";
import type { Study } from "./study";

const SRC = __dirname;

/** Every tab that hands its own figures to its sentence, read from the code, so a new one is held too. */
function extraScopes(): string[] {
  const found = new Set<string>();
  const walk = (dir: string) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      const p = join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.tsx?$/.test(e.name) && !e.name.includes(".test.") && e.name !== "narrativeExtra.tsx") {
        for (const m of readFileSync(p, "utf8").matchAll(/useNarrativeExtra\(\s*"([a-z0-9-]+\/[a-z0-9-]+)"/g)) found.add(m[1]);
      }
    }
  };
  walk(SRC);
  return [...found].sort();
}

/** The example's run as the app holds it: each stored block (the planner's where it has a lens), its history and its types. */
function recordedStudy() {
  const answers = new Map<string, unknown>();
  for (const url of examplePaths().filter((u) => u.includes(RUN))) {
    const tail = url.split(RUN)[1].split("?")[0];
    // only the answers the app holds as data: the run itself, its blocks, its history and its types
    if (answers.has(tail) || !(tail === "" || /^\/blocks\/[a-z0-9_]+(@planner)?$/.test(tail) || tail === "/history" || tail === "/households/by-type")) continue;
    answers.set(tail, example(url));
  }
  const blocks: Record<string, unknown> = {};
  for (const [tail, body] of answers) {
    const m = /^\/blocks\/([a-z0-9_]+)(@planner)?$/.exec(tail);
    if (m && (m[2] || !blocks[m[1]])) blocks[m[1]] = body;
  }
  const status = (answers.get("") ?? { run: { params: {} }, blocks: [] }) as Record<string, unknown>;
  const study = { runId: RUN, lens: "planner", lensView: () => ({ unswapped: {}, blocks: {} }), site: null, status, blocks } as unknown as Study;
  return {
    study,
    history: (answers.get("/history") ?? null) as Parameters<typeof narrativeValues>[4],
    types: (answers.get("/households/by-type") ?? null) as Parameters<typeof narrativeValues>[6],
  };
}

const slotsOf = (page: string, tab: string) => [
  ...new Set(rowsFor(page as Parameters<typeof rowsFor>[0], tab).flatMap((r) => [...(r.shows ?? "").matchAll(/\{(\w+)\}/g)].map((m) => m[1]))),
];

// Slots the run's own values fill by design, beside the tab's own: PV layout's sentence takes the
// plant's kWp from the run's sizing, and the tab hands over only whether siting is on or off.
const RUN_FILLS: Record<string, string[]> = { "resource/pv-layout": ["array_capacity_kwp"] };

describe("a tab's own sentence slots and the run's shared values", () => {
  const scopes = extraScopes();

  it("finds every tab that hands its own figures, the two that showed the clash among them", () => {
    expect(scopes.length).toBeGreaterThanOrEqual(20);
    expect(scopes).toEqual(expect.arrayContaining(["demand/what-each-group-runs", "site/built-on-the-dre-atlas", "report/pdf"]));
  });

  const { study, history, types } = recordedStudy();
  it("no slot a tab fills itself is filled by the run's own values on that page", () => {
    const clashes: string[] = [];
    for (const scope of scopes) {
      const [page, tab] = scope.split("/");
      const own = narrativeValues(study, page as Parameters<typeof narrativeValues>[1], tab, "central", history, null, types);
      for (const slot of slotsOf(page, tab)) {
        if (RUN_FILLS[scope]?.includes(slot)) continue;
        if (own[slot] !== undefined && own[slot] !== null) clashes.push(`${scope}: {${slot}} = ${own[slot]}`);
      }
    }
    expect(clashes).toEqual([]);
  });

  it("What each group runs and the atlas row say nothing from the run's values alone", () => {
    for (const [page, tab] of [
      ["demand", "what-each-group-runs"],
      ["site", "built-on-the-dre-atlas"],
    ]) {
      const own: Values = narrativeValues(study, page as Parameters<typeof narrativeValues>[1], tab, "central", history, null, types);
      const text = rowsFor(page as Parameters<typeof rowsFor>[0], tab)
        .map((r) => fill(r.shows, withExtra(own, null, `${page}/${tab}`)))
        .filter(Boolean)
        .join(" ");
      expect(text, `${page}/${tab}`).toBe("");
    }
  });
});
