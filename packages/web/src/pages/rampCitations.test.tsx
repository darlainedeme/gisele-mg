// And Public and critical loads stacks each public facility's own day, its kind's unlisted
// buildings as one area, the areas adding up to the kind's stored day.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import fixture from "../fixtures/demand-classes-synthetic.json";
import { ofRun } from "../fixtures/example";
import type { DemandClasses } from "../demandClasses";
import type { HouseholdTypes } from "../householdTypes";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../workingNotes", async (orig) => ({ ...(await orig<typeof import("../workingNotes")>()), useWorkingNotes: () => true }));
let classes = fixture as unknown as DemandClasses;
vi.mock("../demandClasses", async (orig) => ({
  ...(await orig<typeof import("../demandClasses")>()),
  useDemandClasses: () => ({ data: classes }),
}));
vi.mock("../householdTypes", async (orig) => ({
  ...(await orig<typeof import("../householdTypes")>()),
  useHouseholdTypes: () => ({ data: ofRun<HouseholdTypes>("/households/by-type?bundle=central&year=1") }),
}));
const { GroupAppliances, PublicBuildingsDay, PublicKinds, facilityStack, facilityStackTitle } = await import("./DemandClasses");
const { HouseholdsByType } = await import("./HouseholdsByType");

const plain = (html: string) => html.replace(/<[^>]+>/g, " ").replaceAll("&#x27;", "'").replace(/\s+/g, " ").trim();
const cites = (html: string, id: string) => plain(html.match(new RegExp(`data-testid="${id}"[^>]*>(.*?)</p>`))?.[1] ?? "");
const THREE = "Data release: Stevanato (2026) · Archetype method: Stevanato, Sangiorgio, Mereu and Colombo (2023) · RAMP model: Lombardi et al. (2019)";

describe("the RAMP archetypes' three citations on each Demand tab that names them", () => {
  it("What each group runs, under its source line", () => {
    const html = renderToStaticMarkup(<GroupAppliances runId="r_x" />);
    expect(cites(html, "classes-ramp-cites")).toBe(THREE);
    // each linked by its DOI, the full reference on hover; the server's own text kept beside
    expect(html).toContain('href="https://doi.org/10.5281/zenodo.22832973"');
    expect(html).toContain('href="https://doi.org/10.1109/PowerAfrica57932.2023.10363287"');
    expect(html).toContain('href="https://doi.org/10.1016/j.energy.2019.04.097"');
    expect(html).toContain('title="Lombardi et al. (2019), Energy 177, doi 10.1016/j.energy.2019.04.097."');
    expect(plain(html)).toContain("RAMP household archetypes 1.0.0, household_tiers.csv (Stevanato 2026");
    // a line that keeps its sources' own words, as the data ledger does
    expect(html).toMatch(/data-testid="classes-ramp-cites" data-reader-keep="true"/);
  });

  it("Public and critical loads, under the kinds whose shape is a RAMP archetype's", () => {
    const html = renderToStaticMarkup(<PublicKinds runId="r_x" />);
    expect(cites(html, "public-ramp-cites")).toBe(THREE);
    // a run whose every shape is the placeholder day names no RAMP, so no citation
    const placeholder = { ...classes, public: { ...classes.public, kinds: classes.public.kinds.map((k) => ({ ...k, shapes: k.shapes.map((s) => ({ ...s, shape_source: { ...s.shape_source, profile: "placeholder:x" } })) })) } };
    const before = classes;
    classes = placeholder as DemandClasses;
    expect(renderToStaticMarkup(<PublicKinds runId="r_x" />)).not.toContain("public-ramp-cites");
    classes = before;
  });

  it("Households by group, beside its source line under How this is calculated", async () => {
    // the box opens on a click; its content is the block's `how`, rendered here as the box would
    const ui = await import("../components/ui");
    const spy = vi.spyOn(ui, "Block").mockImplementation(({ how, children }) => (
      <div>
        <div className="why-box">{how}</div>
        {children}
      </div>
    ));
    const html = renderToStaticMarkup(<HouseholdsByType runId="r_x" bundle="central" />);
    spy.mockRestore();
    expect(cites(html, "types-ramp-cites")).toBe(THREE);
    expect(plain(html)).toContain("Appliance lists from Household use through the day:");
  });
});

describe("Public and critical loads stacks each facility's own day", () => {
  const day = (peak: number, at: number) => Array.from({ length: 24 }, (_, h) => (h === at ? peak : 0.05));
  const answer = {
    ...classes.public,
    kinds: [
      { ...classes.public.kinds[1], kind: "school", others: { day_kw: day(0.3, 10), kwh_day: 1.45, note: "the kind's other public buildings" } },
      // the route gives every kind it holds a day for its rest, here none left
      { ...classes.public.kinds[0], kind: "religious", others: { day_kw: Array(24).fill(0), kwh_day: 0, note: "none" } },
    ],
    facilities: [
      { ...classes.public.facilities[0], id: "s1", kind: "school", name: "Escola A", day_kw: day(0.8, 10), day_basis: "computed from the stored daily energy and its archetype's hourly shape, as block 3 builds the kind's day" },
      { ...classes.public.facilities[0], id: "s2", kind: "school", name: "Escola B", day_kw: day(0.4, 11) },
      { ...classes.public.facilities[0], id: "r1", kind: "religious", name: "Igreja", day_kw: null, day_note: "not held" },
    ],
  } as unknown as DemandClasses["public"];

  it("stacks every facility with its own day, kind by kind, then the kind's unlisted buildings", () => {
    const series = facilityStack(answer)!;
    expect(series.map((s) => s.label)).toEqual(["Escola A", "Escola B", "Other schools, not listed"]);
    // a second facility of a kind and the kind's rest are hatched to tell them apart
    expect(series.map((s) => Boolean(s.hatch))).toEqual([false, true, true]);
    expect(facilityStackTitle(series)).toBe("The public buildings peak at 1.15 kW at 10:00, Escola A 70% of it");
    expect(facilityStackTitle(series.slice(0, 1))).toBe("The public buildings peak at 0.8 kW at 10:00, all of it at Escola A");
    // a kind's unlisted buildings on top read in lower case inside the sentence
    const rest = facilityStack({ ...answer, kinds: [{ ...answer.kinds[0], others: { day_kw: day(2.0, 15), kwh_day: 3.15, note: "" } }, answer.kinds[1]] } as unknown as DemandClasses["public"])!;
    expect(facilityStackTitle(rest)).toBe("The public buildings peak at 2.1 kW at 15:00; school buildings not listed draw 95% of it");
  });

  it("draws no part of the load: a kind whose day or rest the run doesn't give leaves the stack to the day by kind", () => {
    // a run that keeps no kind's day for the year: the route gives the facility's day but no rest
    const partial = { ...answer, kinds: answer.kinds.map((k) => ({ ...k, others: undefined })) } as unknown as DemandClasses["public"];
    expect(facilityStack(partial)).toBeNull();
    const noDay = { ...answer, kinds: answer.kinds.map((k, i) => (i === 1 ? { ...k, day_kw: null } : k)) } as unknown as DemandClasses["public"];
    expect(facilityStack(noDay)).toBeNull();
    // the recorded runs: the kinds' days not held for the year (kWh a day null too), the facility's day given
    const unheld = { ...answer, kinds: answer.kinds.map((k) => ({ ...k, kwh_day: null, day_kw: null, others: undefined })) } as unknown as DemandClasses["public"];
    expect(facilityStack(unheld)).toBeNull();
  });

  it("draws the stack with the route's own basis, and the page's day before where no facility's day is held", () => {
    classes = { ...classes, public: answer } as DemandClasses;
    const html = renderToStaticMarkup(<PublicBuildingsDay runId="r_x" fallback={<p>by kind</p>} />);
    expect(html).toContain('data-testid="public-facility-stack"');
    expect(plain(html)).toContain("Each listed facility's day is computed from the stored daily energy and its archetype's hourly shape, as block 3 builds the kind's day");
    classes = fixture as unknown as DemandClasses;
    expect(facilityStack(classes.public)).toBeNull();
    expect(renderToStaticMarkup(<PublicBuildingsDay runId="r_x" fallback={<p>by kind</p>} />)).toBe("<p>by kind</p>");
  });
});
