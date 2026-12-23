// The rail's dots are the run's progress on each step, as before v3, and only a page not built yet
// has the dashed ring; a tab has no dot when live and the dashed ring when planned; no dot is
// amber.

import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { PageHeader, StepRail, stepDot } from "./components/Shell";
import { PAGE_DEF, PAGE_DEFS, shownTabsOf } from "./pagedefs";
import type { Study } from "./study";

type Row = { block: string; status: string };

function study(run: "running" | "done" | "failed" | null, rows: Row[] = [], shown: string[] = []): Study {
  return {
    site: run === null ? null : { site: { site_id: "s_1" } },
    runId: run === null ? null : "r_1",
    status: run === null ? null : { run: { run_id: "r_1", status: run, params: {} }, blocks: rows },
    blocks: Object.fromEntries(shown.map((b) => [b, {}])),
    blockRun: Object.fromEntries(shown.map((b) => [b, "r_1"])),
  } as unknown as Study;
}

const dotOf = (html: string, page: string) => html.match(new RegExp(`data-page="${page}"[^>]*>(?:<span[^>]*>[^<]*</span>)?<i class="d ([a-z]+)"`))?.[1];

describe("the rail's dots", () => {
  it("show the run's progress on each step: ready, computing, failed, not in this run", () => {
    const s = study("running", [{ block: "block1", status: "done" }, { block: "block2", status: "failed" }], ["block1"]);
    expect(stepDot(s, PAGE_DEF.site)).toBe("ready");
    expect(stepDot(s, PAGE_DEF.context)).toBe("ready");
    expect(stepDot(s, PAGE_DEF.community)).toBe("failed");
    expect(stepDot(s, PAGE_DEF.demand)).toBe("running");
    // Risks, the field plan and the report read the whole run: computing until it is done
    expect(stepDot(s, PAGE_DEF.risks)).toBe("running");
    expect(stepDot(study("done"), PAGE_DEF.report)).toBe("ready");
    expect(stepDot(study(null), PAGE_DEF.demand)).toBe("none");
    expect(stepDot(study(null), PAGE_DEF.site)).toBe("none");
  });

  it("give only a page not built yet the dashed ring", () => {
    const s = study("done", [], ["block1", "block2", "block3", "block4", "block5", "block6", "block7", "block8", "block9"]);
    const html = renderToStaticMarkup(<StepRail page="site" study={s} go={() => {}} />);
    for (const p of ["site", "context", "demand", "supply", "business", "model3d", "risks", "fieldplan", "report"]) {
      expect(dotOf(html, p), p).toBe("ready");
    }
    // Portfolio, Run map, Study options and Settings are built: no dot
    for (const p of ["portfolio", "runmap", "options", "settings"]) expect(html).not.toMatch(new RegExp(`data-page="${p}"[^>]*><i `));
  });
});

describe("the tabs' dots", () => {
  it("are none on a live tab and the dashed ring on a planned one", () => {
    for (const p of PAGE_DEFS) {
      const html = renderToStaticMarkup(<PageHeader page={p.id} tab={p.defaultTab} setTab={() => {}} />);
      // the reader's tabs: a planned box alone is in the drawer, not a tab
      const planned = shownTabsOf(p.id, false).filter((t) => t.dot === "planned").length;
      expect((html.match(/<i class=" planned"/g) ?? []).length, p.id).toBe(planned);
      expect((html.match(/<i /g) ?? []).length, p.id).toBe(planned);
    }
    const business = renderToStaticMarkup(<PageHeader page="business" tab="the-verdict" setTab={() => {}} />);
    expect(business).toMatch(/data-tab="who-gets-what"><i class=" planned"/);
    expect(business).toMatch(/data-tab="the-verdict">The verdict</);
  });

  it("keep Supply orange until MicroGridsPy has finished, then green", () => {
    const shown = ["block6"];
    const quick = { block: "block6", status: "done" };
    const with_ = (run: "running" | "done" | "failed", rows: Row[], params: Record<string, unknown> = { supply_engine: "preview" }) => {
      const s = study(run, [quick, ...rows], shown);
      (s.status as unknown as { run: { params: unknown } }).run.params = params;
      return s;
    };
    // the quick sizing in, the detailed sizing waiting or computing under either lens: orange
    expect(stepDot(with_("running", [{ block: "block6_mgpy@planner", status: "pending" }, { block: "block6_mgpy@investor", status: "pending" }]), PAGE_DEF.supply)).toBe("partial");
    expect(stepDot(with_("running", [{ block: "block6_mgpy@planner", status: "running" }, { block: "block6_mgpy@investor", status: "done" }]), PAGE_DEF.supply)).toBe("partial");
    // its rows not listed yet on a run that holds the step: still orange
    expect(stepDot(with_("running", []), PAGE_DEF.supply)).toBe("partial");
    // both lenses finished: green; one failed: red
    expect(stepDot(with_("done", [{ block: "block6_mgpy@planner", status: "done" }, { block: "block6_mgpy@investor", status: "cached" }]), PAGE_DEF.supply)).toBe("ready");
    expect(stepDot(with_("done", [{ block: "block6_mgpy@planner", status: "failed" }, { block: "block6_mgpy@investor", status: "done" }]), PAGE_DEF.supply)).toBe("failed");
    // a run with no detailed sizing (Study options, or one saved before the step): the quick sizing is all it has
    expect(stepDot(with_("running", [], { supply_engine: "preview_only" }), PAGE_DEF.supply)).toBe("ready");
    expect(stepDot(with_("done", [], {}), PAGE_DEF.supply)).toBe("ready");
    // the quick sizing itself still computing: the ring, as any step
    expect(stepDot(study("running", [{ block: "block6_mgpy@planner", status: "pending" }]), PAGE_DEF.supply)).toBe("running");
    // no other page takes the state
    const all = with_("running", [{ block: "block6_mgpy@planner", status: "running" }]);
    expect(PAGE_DEFS.filter((p) => stepDot(all, p) === "partial").map((p) => p.id)).toEqual(["supply"]);
  });

  it("are never amber for a page's build status, in the rail or the tabs", () => {
    expect(PAGE_DEFS.flatMap((p) => p.tabs.map((t) => t.dot)).filter((d) => d !== "live" && d !== "planned")).toEqual([]);
    const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
    expect(css).not.toMatch(/\.building\b/);
    const dots = css.slice(css.indexOf("/* the rail's dots"), css.indexOf(".pagemain {"));
    expect(dots).not.toContain("--accent");
  });
});
