// Built on the DRE Atlas: "Your area contains N" from the /dre panel's `contained` (the page's
// request 14), and nothing where an API before it leaves the field out.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { DrePanelView, containedWords, everyWords } from "./DrePanel";

// the panel's module reads the API's address at import; these tests draw from a given panel
vi.mock("../api", () => ({ api: { dre: vi.fn() }, apiHost: "test", apiUrl: (p: string) => p }));
import type { DrePanel } from "../types";

const row = (name: string, share: number, population: number | null = 500) => ({ dre_id: name.toLowerCase(), name, buildings: 200, population, inside_share: share });

describe("Built on the DRE Atlas: the settlements the outline contains", () => {
  it("names up to three, the largest share first as the route sends them, and counts the rest", () => {
    expect(containedWords({ count: 1, settlements: [row("Riverbend (North)", 0.999, 5966)], rule: "" })).toBe(
      "Your area contains 1 settlement of the settlement atlas, each with at least half of its buildings inside: Riverbend (North) (5966 people, 100% of its buildings inside).",
    );
    const four = [row("A", 0.9), row("B", 0.8, null), row("C", 0.7), row("D", 0.6)];
    expect(containedWords({ count: 4, settlements: four, rule: "" })).toBe(
      "Your area contains 4 settlements of the settlement atlas, each with at least half of its buildings inside: A (500 people, 90% of its buildings inside); B (80% of its buildings inside); C (500 people, 70% of its buildings inside), and 1 more.",
    );
    expect(containedWords({ count: 0, settlements: [], rule: "" })).toMatch(/^Your area contains no settlement/);
  });

  it("shows the line where the panel carries it, and none where it does not", () => {
    const base: DrePanel = { status: "computed", release: "v1" } as DrePanel;
    expect(renderToStaticMarkup(<DrePanelView p={{ ...base, contained: { count: 1, settlements: [row("Millbrook", 0.95, 324)], rule: "" } }} />)).toContain(
      'data-testid="dre-contained"',
    );
    expect(renderToStaticMarkup(<DrePanelView p={base} />)).not.toContain("dre-contained");
  });
});

const overlap = (id: string, role: "site" | "neighbour", share: number, people?: number) => ({
  dre_id: id, name: "Millbrook", atlas_buildings: 120, buildings_in_outline: 130, buildings_inside: Math.round(130 * share), inside_share: share, role,
  ...(people === undefined ? {} : { atlas_population: people }),
});

describe("Built on the DRE Atlas: every settlement the outline touches", () => {
  it("counts the contained and the touched in one line", () => {
    expect(everyWords([overlap("a", "site", 1)])).toBe(
      "The outline touches 1 settlement of the settlement atlas: 1 is contained, with at least half of its buildings inside.",
    );
    expect(everyWords([overlap("a", "site", 1), overlap("b", "site", 0.63), overlap("c", "neighbour", 0.06)])).toBe(
      "The outline touches 3 settlements of the settlement atlas: 2 are contained, with at least half of their buildings inside, and 1 is only touched, with less than half inside.",
    );
  });

  it("lists each with its record id, its share inside and the atlas's counts, under named columns", () => {
    const html = renderToStaticMarkup(
      <DrePanelView
        p={{ status: "computed", release: "v1", overlaps: [overlap("kgbsye9m02", "site", 0.6296, 812), overlap("kgbtpum7kr", "neighbour", 0.0602)] } as DrePanel}
        part="overlaps"
      />,
    );
    expect(html).toContain("Every settlement it touches, 2");
    for (const head of ["Settlement and record id", "In the outline", "Buildings", "People"]) expect(html).toContain(`>${head}</th>`);
    expect(html).toContain(">kgbsye9m02<");
    expect(html).toContain(">contained, 63% inside<");
    expect(html).toContain(">touched, 6% inside<");
    expect(html).toContain(">812<");
    // a recording from before the route gave the population says so, not a blank
    expect(html).toContain('<span class="note">not given</span>');
    // the route's own role word never shows
    expect(html).not.toMatch(/>(site|neighbour)</);
  });
});
