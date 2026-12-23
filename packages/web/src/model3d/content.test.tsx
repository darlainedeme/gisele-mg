import { describe, it, expect } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { orderedLabels, VerdictPanel } from "./content";
import { verdictPanel, lensRow } from "../pages/BusinessGrid";
import { businessAnswer } from "../answers";
import { Study } from "../study";

it("unknown icons and shuffled input preserve numbers", () => {
  const rows = [
    { id: "b", kind: "unknown", name: "B", lon: 1, lat: 2, icon: "unknown", number: 0 },
    { id: "a", kind: "school", name: "A", lon: 1, lat: 2, icon: "school", number: 0 },
  ];
  expect(orderedLabels(rows)).toEqual(orderedLabels([...rows].reverse()));
  expect(orderedLabels(rows).find(r => r.id === "b")?.icon).toBe("generic");
});

describe("the shared Business headline", () => {
  for (const lens of ["planner", "investor"] as const) it(lens, () => {
    const study = { lenses: ["planner", "investor"], site: { site: { name: "Site" } }, lensView: () => ({
      unswapped: { affordability: { at_affordable: { tariff_usd_kwh: {value: .1}, connections_year5: {value: 50}, subsidy_pv_per_connection_usd: {value: 1000} } } },
      blocks: { affordability: { status: "fixed_point", fixed_point: { tariff_usd_kwh: {value: .3} } } }, swapped: false,
    }) } as unknown as Study;
    const panel = verdictPanel(study, lens);
    expect(panel.tariff).toBe(lensRow(study, lens).affordable.tariff);
    expect(panel.subsidy).toBe(lensRow(study, lens).affordable.subsidy);
    expect(panel.sentence).toBe(businessAnswer(study.lenses.map(l => lensRow(study, l))));
    const html = renderToStaticMarkup(<VerdictPanel panel={panel} />);
    expect(html).toContain("USD 0.1/kWh");
    expect(html).toContain("1000");
  });
});

// The recorded example's blocks are the same bytes the Business page reads in the tour.
import { fmt } from "../components/Num";
import { ofRun } from "../fixtures/example";
import { BusinessGrid } from "../pages/BusinessGrid";
import type { Blocks, Lens } from "../types";
import type { Sizing } from "../sizing";
import type { Model3D } from "./scene";
it("the example's two stored lenses match the Business grid and sentence", () => {
  const lensView = (lens: Lens) => {
    const blocks = Object.fromEntries(["affordability", "block9"].map(b => [b, ofRun(`/blocks/${b}@${lens}`)])) as Blocks;
    return {blocks, unswapped:blocks, swapped:false};
  };
  const study = {lenses:["planner","investor"], lensView, site:{site:{name:"Riverbend"}}} as unknown as Study;
  const rows = study.lenses.map(l => lensRow(study,l));
  const grid = renderToStaticMarkup(<BusinessGrid rows={rows} sizing={{state:"absent"} as Sizing} study={study} />);
  for (const lens of study.lenses) {
    const panel = verdictPanel(study,lens);
    expect(panel.tariff).toBe(lensRow(study,lens).affordable.tariff);
    expect(panel.subsidy).toBe(lensRow(study,lens).affordable.subsidy);
    expect(grid).toContain(fmt(panel.subsidy!, 0));
    const html = renderToStaticMarkup(<VerdictPanel panel={panel} />);
    expect(html).toContain(fmt(panel.subsidy!, 0));
    expect(panel.sentence).toBe(businessAnswer(rows));
  }
});
it("one recorded tag per productive load and public facility", () => {
  const model = ofRun(`/model3d?lens=planner`) as Model3D;
  const b3 = ofRun(`/blocks/block3`);
  const b4 = ofRun(`/blocks/block4`);
  const publicCount = b3.bundles.central.buildings.filter((b:{customer_class:string}) => b.customer_class.startsWith("public/")).length;
  expect(model.labels?.items).toHaveLength(publicCount + b4.loads.filter((l:{building_id?:string}) => l.building_id).length);
  const items = model.labels?.items ?? [];
  expect(orderedLabels(items).map(l => [l.id,l.number])).toEqual(orderedLabels([...items].reverse()).map(l => [l.id,l.number]));
});
