// Step F12: the rail's steps in groups, each under its heading, numbered 1 to 14 in the groups'
// order, every page at the address it had. Section 4c made the five groups four.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { StepRail } from "./components/Shell";
import { PAGE_DEF, RAIL_GROUPS, STEPS } from "./pagedefs";
import { pageHash, parseHash } from "./route";
import type { Study } from "./study";

const study = { site: { site: { site_id: "s_1" } }, runId: null, status: null, blocks: {}, blockRun: {} } as unknown as Study;

describe("the rail's groups", () => {
  it("are the four, in their order", () => {
    expect(RAIL_GROUPS.map((g) => g.title)).toEqual(["The place", "The system", "The money", "Making it happen"]);
  });

  it("hold every step once, numbered 1 to 14 in the groups' order", () => {
    const ids = RAIL_GROUPS.flatMap((g) => g.pages);
    expect(ids).toEqual(STEPS.map((p) => p.id));
    expect(ids.map((id) => PAGE_DEF[id].n)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]);
    // Costs opens The money, and the 3D model (the Results map to come) follows it there
    expect(PAGE_DEF.costs.n).toBe(9);
    expect(PAGE_DEF.model3d.n).toBe(10);
  });

  it("keep each page's address: a link names the page, not its number", () => {
    for (const id of ["costs", "model3d"] as const) {
      expect(parseHash(pageHash(id, null, "r_1"))).toMatchObject({ page: id, run: "r_1" });
    }
  });

  it("draw each group under its heading, its steps inside", () => {
    const html = renderToStaticMarkup(<StepRail page="costs" study={study} go={() => {}} />);
    const groups = [...html.matchAll(/<div class="railgroup" role="group" aria-label="([^"]+)"><div class="railhead" aria-hidden="true">([^<]+)<\/div>(.*?)<\/div>(?=<div class="railgroup"|<div class="railsep")/g)];
    expect(groups.map((m) => m[1])).toEqual(RAIL_GROUPS.map((g) => g.title));
    for (const [i, m] of groups.entries()) {
      expect(m[2]).toBe(RAIL_GROUPS[i].title);
      expect([...m[3].matchAll(/data-page="([a-z0-9]+)"/g)].map((x) => x[1])).toEqual(RAIL_GROUPS[i].pages);
    }
    // the numbers the rail shows, in order
    const numbers = [...html.matchAll(/<span class="n">(\d+)<\/span>/g)].map((m) => Number(m[1]));
    expect(numbers).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]);
  });
});
