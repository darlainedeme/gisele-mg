import { describe, expect, it, vi } from "vitest";

// the switch-off check compares Business's markup with the page's without the switch, working
// notes on: reader mode (steps F1 and F6) is a display layer over that markup, and the stored
// baseline (tests/fixtures/shs_eligibility_off.json) predates it
vi.mock("./workingNotes", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./workingNotes")>()),
  useWorkingNotes: () => true,
}));
import { renderToStaticMarkup } from "react-dom/server";
import baseline from "../../../tests/fixtures/shs_eligibility_off.json";
import { shsFlag, shsNote, SHS_NOTE } from "./batch";
import { Opt } from "./components/Opt";
import { BusinessGrid, KitMatrix, lensRow } from "./pages/BusinessGrid";
import { SWITCHES, rerunsOf, type WiredSwitch } from "./options";
import fixture from "./fixtures/graph.json";
import type { Rec } from "./pages/common";
import type { Study } from "./study";
import type { Sizing } from "./sizing";
import type { BatchRow, GraphExport, Lens } from "./types";

const lenses: Lens[] = ["planner", "investor"];

function business(results: Record<string, Rec>): string {
  const study = {
    lensView: (lens: Lens) => ({ unswapped: {}, blocks: { block9: results[lens] }, swapped: false }),
  } as unknown as Study;
  const rows = lenses.map((l) => lensRow(study, l));
  return renderToStaticMarkup(<>
    <BusinessGrid rows={rows} sizing={{ state: "absent" } as Sizing} />
    {rows.map((r) => <KitMatrix key={r.lens} rows={r.shsEligibility} />)}
  </>);
}

function enabled(establish: boolean): Record<string, Rec> {
  return Object.fromEntries(lenses.map((lens) => {
    const original = baseline[lens];
    return [lens, { ...original, grid_comparison: {
      ...original.grid_comparison,
      options: { ...original.grid_comparison.options, shs: {
        status: establish ? "established" : "not established",
        per_household_usd: establish ? 321 : null,
      } },
      shs_eligibility: [50, 100].map((w) => ({ service_w: w, kwh_month: w === 50 ? 6 : 15.2,
        per_household_usd: establish && w === 50 ? 321 : null,
        kits: [50, 100, 200].map((kit) => ({ kit_row: `shs_kit_${kit}`,
          status: establish && w === 50 && kit === 200 ? "pass" : "not established" })),
      })),
    } }];
  }));
}

describe("solar home kit eligibility", () => {
  it("keeps the saved solar home system comparison when the switch is off", () => {
    const homeSystem = (html: string) => html.match(/<div>solar home system [\s\S]*?<\/div>/)?.[0];
    const html = business(baseline as unknown as Record<string, Rec>);
    expect(homeSystem(html)).toBeTruthy();
    expect(homeSystem(html)).toBe(baseline.home_system_html);
    expect(html).not.toContain("Kit eligibility by reference service");
    for (const lens of lenses) {
      const row = baseline.batch_row as unknown as BatchRow;
      expect(shsFlag(row, lens)).toBe(row[`shs_below_minigrid@${lens}`] ? "cost less, lower service" : "");
      expect(shsNote(row, lens)).toBe(SHS_NOTE);
    }
  });

  it("shows no kit established and every matrix cell when facts are absent", () => {
    const html = business(enabled(false));
    expect((html.match(/no kit established/g) ?? []).length).toBe(6);
    expect((html.match(/>not established</g) ?? []).length).toBe(12);
    expect(html).not.toContain("a proxy kit");
    for (const lens of lenses) {
      const row = { [`shs_eligibility@${lens}`]: "not established", [`shs_below_minigrid@${lens}`]: null } as BatchRow;
      expect(shsFlag(row, lens)).toBe("no kit established");
      expect(shsNote(row, lens)).not.toContain("proxy");
    }
  });

  it("shows the established kit's cost and retains unestablished cells", () => {
    const html = business(enabled(true));
    expect(html).toContain("321");
    expect(html).toContain(">pass</td>");
    expect(html).toContain(">not established</td>");
    expect((html.match(/no kit established/g) ?? []).length).toBe(2);
    expect(html).not.toContain("a proxy kit");
    expect(shsFlag({ ...baseline.batch_row, "shs_eligibility@planner": "established", "shs_per_household_usd@planner": 321 } as unknown as BatchRow, "planner")).toBe("USD 321 per household");
  });

  it("wires an off-default Money switch to block 9 with its source and tag", () => {
    const sw = SWITCHES.find((s) => s.id === "shs-eligibility") as WiredSwitch;
    const ctx = { params: {}, value: () => undefined };
    expect(sw.group).toBe("money");
    expect(sw.keys).toEqual(["block9.shs_eligibility"]);
    expect(sw.read(ctx)).toBe(false);
    expect(sw.apply(true, ctx)).toEqual({ assumptions: { "block9.shs_eligibility": true } });
    expect(sw.apply(false, { ...ctx, params: { assumptions: { "block9.shs_eligibility": true } } })).toEqual({ assumptions: {} });
    expect(rerunsOf(fixture.graph as unknown as GraphExport, sw.keys)).toContain("block9");
    const html = renderToStaticMarkup(<Opt sw={sw} value={false} onChange={() => {}} />);
    expect(html).toContain("Solar home kit eligibility");
    expect(html).toContain("product facts");
    expect(html).toContain('class="tag default"');
    expect(html).not.toContain('checked=""');
  });
});
