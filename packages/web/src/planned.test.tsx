
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { AlsoPlanned, Planned, PlannedHere } from "./components/Planned";
import { firstSentence } from "./components/WhatsNext";
import { stepDot } from "./components/Shell";
import { ALSO_ON, PLACED_BY_PAGE, PLANNED, plannedOn } from "./content/planned";
import { planFor } from "./content/roadmap";
import { PAGE_DEF, PAGE_DEFS, tabsOf, type MainPage } from "./pagedefs";
import type { Study } from "./study";

describe("the planned boxes", () => {
  it("sit on tabs their page has, and every tab that is only planned shows one", () => {
    for (const b of PLANNED) {
      const slugs = tabsOf(b.page).map((t) => t.slug);
      for (const t of b.tabs) expect(slugs, `${b.id} on ${b.page}/${t}`).toContain(t);
    }
    for (const p of PAGE_DEFS.filter((d) => d.open))
      for (const t of p.tabs.filter((x) => x.boxOnly)) expect(plannedOn(p.id, t.slug).length, `${p.id}/${t.slug}`).toBeGreaterThan(0);
    for (const [page, tab] of Object.entries(ALSO_ON)) expect(tabsOf(page as MainPage).map((t) => t.slug)).toContain(tab);
    for (const k of PLACED_BY_PAGE) {
      const [page, tab] = k.split("/");
      expect(tabsOf(page as MainPage).map((t) => t.slug), k).toContain(tab);
    }
  });

  it("draws the planned feature in reader words", () => {
    const html = renderToStaticMarkup(<Planned box={PLANNED.find((b) => b.id === "Demand.library")!} />);
    expect(html).toContain('<div class="later" data-testid="planned" data-box="Demand.library"><b>Coming later</b> ');
    expect(html).toContain("Household types from census and survey data");
    for (const b of PLANNED) {
      expect(b.text, b.id).not.toMatch(/—|illustrative/i); // no em dashes, no drawing's numbers
      expect(b.milestone, b.id).not.toMatch(/not built yet/);
    }
  });

  it("never call a live feature unbuilt: what is live was cut, and says why", () => {
    const all = PLANNED.map((b) => b.text).join(" ");
    for (const live of [
      "Click a building to change its type", // the Community map's building editor
      "Upload the filled Kobo forms", // Field returns
      "a desk-against-field table", // Field returns
      "Conflict counts from UCDP", // the Risks register's security row
      "Dirichlet", // productive use v2's preview
      "8 m² per kWp", // the plot finder
      "no-go zones excluded", // the plot finder
      "50 and 100 m", // the wind flag at 50 m
      "Wind from the Global Wind Atlas", // the wind reading at each class's tower
      "biomass from MapSPAM residues", // the biomass reading and sizing (rows 10.6 and 10.7)
      "micro-hydro from HydroRIVERS and the Copernicus DEM", // the hydro screening
      "Reliability as a design input", // the unserved energy cap
      "stays at bends", // the bill of quantities
      "Upload supplier quotes", // the price sheet and Assumptions
      "tax-exemption switch", // block8.tax_exempt
      "De-risking toggles (RBF", // Closing the gap
      "legal and governance rows", // the register's regulation row
      "locator map", // the report's cover
      "battery state", // the report's dispatch figure
      "label for anonymous edits", // Field returns' label
      "gisele serve", // the local profile
      "reuses its per-building layers", // the run state's cached steps
      "50 draws", // a run draws 200
      "Dashed bars", // the board's drawing
      "The curve is the batch", // the board's drawing
    ])
      expect(all, live).not.toContain(live);
  });

  it("list the page's Later entries under Also planned here, read from What's next", () => {
    const later = planFor("demand").filter((x) => x.status === "Later");
    expect(later.length).toBeGreaterThan(0);
    const html = renderToStaticMarkup(<AlsoPlanned page="demand" />);
    expect(html).toContain(`${later.length} items · click to open`);
    // Settings draws no Also planned here: its one Later entry, the data-sharing agreement,
    // is the box of its own planned tab
    expect(planFor("settings").filter((x) => x.status === "Later").map((x) => x.tab)).toEqual(["data-sharing-agreement"]);
    expect(ALSO_ON.settings).toBeUndefined();
    for (const t of tabsOf("settings"))
      expect(renderToStaticMarkup(<PlannedHere page="settings" tab={t.slug} />)).not.toContain('data-testid="also-planned"');
  });

  it("draw one Coming later line on the tabs the boards give them", () => {
    const flags = renderToStaticMarkup(<PlannedHere page="context" tab="flags" />);
    const box = plannedOn("context", "flags")[0];
    // the board names its datasets; the line reads the box's first sentence
    expect(flags).toBe(`<div class="later" data-testid="planned-here"><b>Coming later</b> ${firstSentence(box.text).replace(/'/g, "&#x27;")}</div>`);
    expect(flags).not.toMatch(/Explorer|OSM|gridfinder/);
    // no box and no Also planned here on the sub-page: the drawer lists the rest
    expect(flags).not.toContain("data-box=");
    expect(flags).not.toContain('data-testid="also-planned"');
    // where the board's tab is full, the box sits on the planned tab it describes
    expect(renderToStaticMarkup(<PlannedHere page="demand" tab="the-day-and-the-year" />)).toBe("");
    // the archetypes' box went to the drawer when their sub-page joined Households by group
    expect(renderToStaticMarkup(<PlannedHere page="demand" tab="households-by-group" />)).toBe("");
  });
});

describe("the planned tabs whose box is their What's next entry", () => {
  // Walk the line left this list when it was built Terrain left this list when it became a sub-page
  // with its own map
  const TABS: [MainPage, string, string, string][] = [
    ["settings", "data-sharing-agreement", "later", "A text a developer can accept to share anonymised meter data"],
    ["home", "compare", "later", "Compare, on Home"],
  ];

  it.each(TABS)("%s/%s draws its entry as its box, Later in What's next", (page, tab, milestone, words) => {
    expect(tabsOf(page).find((t) => t.slug === tab)?.boxOnly).toBe(true);
    // one line on the sub-page, the milestone with working notes on
    const html = renderToStaticMarkup(<PlannedHere page={page} tab={tab} />);
    expect(html).toContain("<b>Coming later</b> ");
    const box = plannedOn(page, tab).find((b) => b.text.includes(words));
    expect(box?.milestone).toBe(milestone);
    const entry = planFor(page).find((x) => x.tab === tab);
    expect(entry?.status).toBe("Later");
    expect(entry?.milestone).toBe(milestone);
  });
});

describe("the 3D model, live on The model", () => {
  const done = {
    site: { site: { site_id: "s_1" } },
    runId: "r_1",
    status: { run: { run_id: "r_1", status: "done", params: {} }, blocks: [] },
    blocks: { block7: {} },
    blockRun: { block7: "r_1" },
  } as unknown as Study;
  const noNetwork = { ...done, blocks: {}, blockRun: {} } as unknown as Study;

  it("is ready once the network has landed, The model live, walking the line and the image live, the drainage lines and a 3D file still planned", () => {
    expect(PAGE_DEF.model3d.open).toBe(true);
    expect(PAGE_DEF.model3d.block).toBe("block7");
    expect(stepDot(done, PAGE_DEF.model3d)).toBe("ready");
    expect(stepDot(noNetwork, PAGE_DEF.model3d)).toBe("running");
    // the Results map: Map live, the 3D model one mode
    expect(tabsOf("model3d").map((t) => t.slug)).toEqual(["map", "3d-model", "walk-the-line", "export"]);
    expect(tabsOf("model3d").map((t) => t.dot)).toEqual(["live", "live", "live", "live"]);
    // what Map does not draw yet says so in place: the raster layers and the hazards
    expect(plannedOn("model3d", "map")[0].text).toContain("satellite and open-data layers");
    expect(renderToStaticMarkup(<PlannedHere page="model3d" tab="3d-model" />)).toBe("");
    expect(renderToStaticMarkup(<PlannedHere page="model3d" tab="walk-the-line" />)).toContain("<b>Coming later</b> ");
    expect(plannedOn("model3d", "export")[0].text).toBe("A glTF export for a CAD or game engine comes later.");
  });
});
