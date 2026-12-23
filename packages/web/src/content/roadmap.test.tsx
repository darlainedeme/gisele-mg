// "What's next" on every page: one data file keyed by page, the whole plan on Home, and the popup
// listing each item's status and version with the last-updated date.

import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { renderToStaticMarkup } from "react-dom/server";
import { WhatsNextList } from "../components/WhatsNext";
import { PAGE_IDS } from "../route";
import { PAGES, PLAN, UPDATED, planFor, updatedText } from "./roadmap";

describe("What's next", () => {
  it("has a list for every page, and every item is two sentences on one line", () => {
    for (const id of PAGE_IDS) if (id !== "home") expect(id in PAGES, id).toBe(true);
    expect(planFor("mgpy")).toBe(PAGES.supply);
    expect(planFor("home")).toBe(PLAN);
    for (const x of [...PLAN, ...Object.values(PAGES).flat()]) {
      expect(["Now", "Next", "Later", "Done"]).toContain(x.status);
      expect(x.text).not.toMatch(/\n|\u2014/);
      expect(x.text, x.text).toMatch(/[.)]\s+\S.*\.$/);
      expect(x.milestone.length).toBeGreaterThan(0);
    }
    expect(UPDATED).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(updatedText("2026-09-29")).toBe("29 Sept 2026");
  });

  it("lists each item with its status, and the version only with working notes on", () => {
    const html = renderToStaticMarkup(<WhatsNextList page="home" notes={false} />);
    expect(html.match(/<li key|<li data-status/g)?.length).toBe(PLAN.length);
    expect(html).not.toContain("wn-ms");
    expect(renderToStaticMarkup(<WhatsNextList page="home" notes />)).toContain(PLAN[0].milestone);
  });
});
