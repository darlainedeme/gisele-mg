// Supply's page pass: productive use visible in the sizing, as its own part of the load the
// system is sized to serve; and a reader's Sizes, the system's parts only, with the engines
// compared kept for working notes.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Study } from "../study";

vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("../api", () => ({ api: {} }));
import { SupplyServes, servesOf, titleOf } from "./supplyServes";
import { METHOD_PARTS, RunningNotice, mgpyPartsOn } from "./Supply";
import type { MgpyPart } from "./Mgpy";

const v = (value: number) => ({ value, unit: "kWh/year", tag: "default", status: "computed" });
const study = (rows: unknown[] = [{ year: 6, residential_kwh: { p50: 83273.87 }, public_kwh: 2190 }], b4: unknown[] = [{ year: 6, kwh: { p50: 68404.35 } }]) =>
  ({
    blocks: {
      block3: { bundles: { central: { by_year: rows } } },
      block4: { by_year: b4 },
    },
  }) as unknown as Study;
const full = { design_year: 6, energy_kwh: { load_at_meters: v(153868.22), safety_margin: v(0), network_losses: v(15559.0), load: v(169427.22) } };

describe("what the system is sized to serve", () => {
  it("splits the load the sizing serves into households, businesses, public buildings and the network's losses", () => {
    const s = servesOf(study(), full, "central")!;
    expect(s.year).toBe(6);
    expect(s.scaled).toBe(false);
    expect(s.parts.map((x) => x.key)).toEqual(["households", "businesses", "public", "losses"]);
    expect(s.parts.find((x) => x.key === "businesses")!.kwh).toBeCloseTo(68404.35, 1);
    // the parts add up to the load the supply is sized on
    expect(s.total).toBeCloseTo(169427.22, 0);
    expect(s.businessShare).toBeCloseTo(68404.35 / 153868.22, 4);
    expect(titleOf(s)).toBe("What the system is sized to serve, year 6: businesses are 44% of the load at the meters");
  });

  it("splits a sizing whose own year differs from the demand rows in their proportions, and says so", () => {
    const b = { design_year: 6, energy_kwh: { load_at_meters: v(81523.7), network_losses: v(12657.9) } };
    const s = servesOf(study([{ year: 6, residential_kwh: { p50: 43054.25 }, public_kwh: 6205 }], [{ year: 6, kwh: { p50: 33441.08 } }]), b, "central")!;
    expect(s.scaled).toBe(true);
    const classes = s.parts.filter((x) => x.key !== "losses").reduce((t, x) => t + x.kwh, 0);
    expect(classes).toBeCloseTo(81523.7, 1);
    expect(s.businessShare).toBeCloseTo(33441.08 / 82700.33, 4);
    const html = renderToStaticMarkup(<SupplyServes study={study([{ year: 6, residential_kwh: { p50: 43054.25 }, public_kwh: 6205 }], [{ year: 6, kwh: { p50: 33441.08 } }])} b={b} bundle="central" />);
    expect(html).toContain("split in the demand&#x27;s proportions for year 6");
    expect(html).toContain("Businesses (productive use)");
  });

  it("draws nothing on a run that holds no load at the meters or no demand rows", () => {
    expect(servesOf(study(), { design_year: 6 }, "central")).toBeNull();
    expect(servesOf(study([], []), full, "central")).toBeNull();
    expect(renderToStaticMarkup(<SupplyServes study={study()} b={undefined} bundle="central" />)).toBe("");
  });

  it("says so when no business load is in the year", () => {
    const s = servesOf(study(undefined, [{ year: 6, kwh: { p50: 0 } }]), full, "central")!;
    expect(s.parts.map((x) => x.key)).not.toContain("businesses");
    expect(titleOf(s)).toContain("no business load this year");
  });
});

describe("a reader's Supply", () => {
  const part = (id: string): MgpyPart => ({ id, title: id, body: null });
  const all = ["sizes", "preview", "sources", "battery", "generator", "recost", "objective", "given", "days", "charge", "months"].map(part);

  it("shows the system's parts and keeps the engines compared, the inputs and the solver's objective for working notes", () => {
    const reader = mgpyPartsOn("sizes", all, false);
    expect(reader.map((p) => p.id)).toEqual(["sizes", "sources", "battery", "generator"]);
    expect(reader.map((p) => p.title)).toEqual(["Over the project", "Other sources, year by year", "battery", "generator"]);
    for (const id of METHOD_PARTS) expect(reader.map((p) => p.id)).not.toContain(id);
    const notes = mgpyPartsOn("sizes", all, true);
    expect(notes.map((p) => p.id)).toEqual(["sizes", "preview", "sources", "battery", "generator", "recost", "objective", "given"]);
    expect(notes[0].title).toBe("The detailed sizing");
  });

  it("says the figures are preliminary while the detailed sizing waits or runs, with how long it has run", () => {
    expect(renderToStaticMarkup(<RunningNotice waiting startedAt={null} />)).toContain("The final sizing starts once the business model has found the tariff");
    const html = renderToStaticMarkup(<RunningNotice waiting={false} startedAt={Date.now() - 125_000} />);
    expect(html).toMatch(/still running, for 2 min 0\d s so far/);
    expect(html).toContain("replace these on every Supply sub-page on their own");
  });
});
