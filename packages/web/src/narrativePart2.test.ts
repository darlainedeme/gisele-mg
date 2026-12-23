// The finding sentences, part 2: the figures nine tabs' rows asked for and the page never passed,
// each read from what the tab already holds.
import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { fill, rowsFor, type Values } from "./narrative";
import { nextExtra, withExtra } from "./narrativeExtra";
import { atlasFigures } from "./components/DrePanel";
import { seenFigures } from "./pages/Seen";
import { editFigures, type TwinEdits } from "./twinEdits";
import { closestType, communityTypes, reasonWords } from "./pages/communityType";
import { candidateWords, caseAssumptions } from "./productiveView";
import { firstMitigation } from "./pages/Risks";
import type { DrePanel } from "./types";
import type { Seen } from "./seen";
import type { RiskRegister } from "./types";

describe("a tab's own figures reach its finding sentence", () => {
  it("count on the tab that gave them only, and a tab clearing its own leaves another's", () => {
    const atlas = nextExtra(null, "site/built-on-the-dre-atlas", { atlas_name: "Riverbend (North)" });
    expect(withExtra({ site: "Riverbend" }, atlas, "site/built-on-the-dre-atlas")).toEqual({ site: "Riverbend", atlas_name: "Riverbend (North)" });
    expect(withExtra({ site: "Riverbend" }, atlas, "site/site-card")).toEqual({ site: "Riverbend" });
    expect(nextExtra(atlas, "context/seen-and-said", null)).toBe(atlas);
    expect(nextExtra(atlas, "site/built-on-the-dre-atlas", null)).toBeNull();
  });
});

describe("Built on the DRE Atlas", () => {
  const panel = (entry: string) =>
    ({
      status: "computed",
      entry,
      settlement: { dre_id: "kgbsy662zc", name: "Riverbend (North)", attributes: [{ field: "population", label: "Population", value: 5966, unit: "people", tag: "P", sources: [], place: "beside", status: "computed" }] },
    }) as unknown as DrePanel;
  it("names the atlas entry and the people it records, where the outline started from one", () => {
    expect(atlasFigures(panel("dre_atlas"))).toEqual({ atlas_name: "Riverbend (North)", atlas_population: "5,966" });
    expect(atlasFigures(panel("drawn"))).toBeNull();
    expect(atlasFigures(null)).toBeNull();
  });

  // The run's own Site values carry the twin's people as `population`. Before the panel loads, and
  // always on a drawn or uploaded outline, they must not fill the atlas's slot: the row read "The
  // atlas records 4,692 people there." on such a run.
  const run: Values = { population: "4,692", n_buildings: "1,928", area_km2: "1.03" };
  const scope = "site/built-on-the-dre-atlas";
  const [row] = rowsFor("site", "built-on-the-dre-atlas");
  it("says nothing from the twin's people where the outline did not start from the atlas, or before the panel loads", () => {
    expect(fill(row.shows, withExtra(run, null, scope))).toBe("");
  });
  it("names the atlas's own people, never the twin's, once the panel loads", () => {
    const extra = { scope, values: atlasFigures(panel("dre_atlas")) ?? {} };
    expect(fill(row.shows, withExtra(run, extra, scope))).toBe(
      "The outline starts from the atlas entry Riverbend (North); the atlas records 5,966 people there.",
    );
  });
  it("says the site holds no settlement of the atlas where the panel holds none, and nothing where it holds one", () => {
    const none = { ...panel("draw"), settlement: null } as unknown as DrePanel;
    expect(atlasFigures(none)).toEqual({ no_atlas_settlement: "" });
    expect(fill(row.shows, withExtra(run, { scope, values: atlasFigures(none) ?? {} }, scope))).toBe(
      "This site holds no settlement of the settlement atlas, so its outline does not start from one.",
    );
    // a circle round an atlas settlement holds it, so neither line is said
    expect(atlasFigures(panel("point_radius"))).toBeNull();
    // an outline started from the atlas whose settlement the release no longer holds says neither
    for (const entry of ["dre_atlas", "dre_atlas_combined"])
      expect(atlasFigures({ ...panel(entry), settlement: null } as unknown as DrePanel)).toBeNull();
  });
});

describe("Seen and said", () => {
  it("counts the leads and the ground photos the tab lists", () => {
    const s = {
      news: { available: true, note: null, items: [{ link: "a" }, { link: "b" }] },
      photos: { available: true, note: null, items: [] },
      text: { available: true, note: null, items: [] },
      rule: { photos_radius_km: { value: 10, unit: "km", basis: "" } },
      read_on: "2026-11-21",
      note: "",
    } as unknown as Seen;
    expect(seenFigures(s)).toEqual({ n_items: "2" });
    expect(fill(rowsFor("context", "seen-and-said")[0].shows, seenFigures(s) ?? {})).toBe("2 news items, reports and images mention this place.");
    expect(seenFigures(null)).toBeNull();
  });
});

describe("Edit the twin", () => {
  it("counts the buildings added or removed once the edits are read, and 0 is a count", () => {
    const edits = (loaded: boolean, kinds: string[]) => ({ loaded, error: "", features: kinds.map((kind, i) => ({ id: String(i), kind })) }) as unknown as TwinEdits;
    expect(editFigures(edits(true, ["building_added", "road", "building_removed"]))).toEqual({ n_edits: "2" });
    expect(editFigures(edits(true, []))).toEqual({ n_edits: "0" });
    expect(editFigures(edits(false, []))).toBeNull();
  });
});

describe("Productive use", () => {
  const record = {
    community_type: [
      { archetype_id: "irrigation", name: "Irrigation cluster", triggered: true, strength: 0.0, clauses: [{ feature: "cropland_share_near_water", holds: true, value: 0.31, op: "min", threshold: 0.2 }] },
      { archetype_id: "peri_urban", name: "Peri-urban services", triggered: true, strength: 0.9168, clauses: [
        { feature: "tt_50k_h", holds: true, value: 1.4, op: "max", threshold: 2 },
        { feature: "households", holds: true, value: 1195, op: "min", threshold: 500 },
        { feature: "marketplace", holds: false, value: false, op: "needed", threshold: true },
      ] },
      { archetype_id: "fishing", name: "Fishing landing site with cold chain", triggered: false, strength: 0.38, clauses: [] },
    ],
    v2: {
      candidates: [
        { activity_id: "water_kiosk", name: "Water kiosk", rank: 2, gates_passed: true },
        { activity_id: "feed_mill", name: "Feed mill", rank: 1, gates_passed: true },
        { activity_id: "cinema", name: "Video hall", rank: 3, gates_passed: false },
        { activity_id: "mobile_money", name: "Mobile-money agent", rank: 4, gates_passed: true },
      ],
    },
  };

  it("names the closest community type and the conditions it meets", () => {
    expect(closestType(communityTypes(record))).toEqual({ name: "the peri-urban services type", reasons: "travel time to a town of 50,000 is 1.4 h and 1,195 households" });
    expect(reasonWords({ feature: "marketplace", holds: true, value: true, op: "needed", threshold: true })).toBe("a mapped marketplace");
    expect(closestType(null)).toBeNull();
  });

  it("counts the activities that pass the screen and names the three ranked first", () => {
    expect(candidateWords(record)).toEqual({ count: "3", leading: "feed mill, water kiosk and mobile-money agent" });
    expect(candidateWords({})).toBeNull();
  });

  it("says what a business case depends on, from its stored inputs", () => {
    const inputs = [
      { name: "rated_kw", value: 11, unit: "kW" },
      { name: "hours_day", value: 4, unit: "h/day" },
      { name: "duty_cycle", value: 0.75, unit: "fraction" },
      { name: "days_year", value: 250, unit: "days/yr" },
      { name: "rated_kw", value: 11, unit: "kW" },
    ];
    expect(caseAssumptions({ inputs })).toBe("11 kW of rated power, 4 hours of use a day and 250 days of use a year");
    expect(caseAssumptions({ inputs: [] })).toBeNull();
  });
});

describe("Risks, Mitigations", () => {
  it("names the register's first action by the standard it answers", () => {
    const reg = { screen: { mitigations: { PS2: "Write a labour plan.", PS3: "Recycle batteries." }, standards: [{ ps: "PS2", title: "Labour and working conditions" }] } } as unknown as RiskRegister;
    expect(firstMitigation(reg)).toBe("the action on labour and working conditions");
    expect(firstMitigation({ screen: { mitigations: {}, standards: [] } } as unknown as RiskRegister)).toBeNull();
  });
});

// tables B and C: second wordings and new rows
import { affordabilityValues } from "./narrativeValues";
import { terrainFigures } from "./pages/terrainTab";
import { treeFigures } from "./pages/landChange";
import { projectFigures, type SiteContext } from "./siteContext";
import type { Model3DTerrain } from "./model3d/scene";
import type { TreeLoss } from "./pages/landChange";
import type { Study } from "./study";

describe("the rows read from more than one figure", () => {
  it("Terrain: the lowest and highest ground and the difference, once read", () => {
    const t = { available: true, min_m: 390.9, max_m: 435.0 } as Model3DTerrain;
    expect(terrainFigures(t)).toEqual({ elev_min_m: "391", elev_max_m: "435", relief_m: "44" });
    const values = terrainFigures(t) ?? {};
    expect(fill(rowsFor("context", "terrain")[0].shows, values)).toBe("The ground across the site runs from 391 m to 435 m above sea level, a difference of 44 m.");
    expect(terrainFigures(null)).toBeNull();
  });

  it("Trees and crops: the ring's clause drops, since its width is not stored", () => {
    const tl = { available: true, polygon: { tree_cover_2000_ha: 0, loss_total_ha: 0 }, ring: { tree_cover_2000_ha: 72, loss_total_ha: 17 } } as unknown as TreeLoss;
    expect(fill(rowsFor("context", "trees-and-crops")[0].shows, treeFigures(tl) ?? {})).toBe("The site had 0 ha of tree cover in 2000 and has lost 0 ha since.");
  });

  it("Activity nearby: the projects within the run's own radius, and the nearest", () => {
    const ctx = { lines: [{ key: "projects.nearby", available: true, value: 12, text: "12 activities with a point within 25 km, 10 within 10 km; the nearest: X (6.6 km)", nearest: [{ km: 6.6 }] }] } as unknown as SiteContext;
    expect(fill(rowsFor("context", "activity-nearby")[0].shows, projectFigures(ctx) ?? {})).toBe("12 development projects have a point within 25 km of the site, the nearest 6.6 km away.");
  });

  it("Affordability: the passes and the households where price and uptake meet, nothing where they do not", () => {
    const study = (aff: unknown) => ({ blocks: { affordability: aff } }) as unknown as Study;
    const met = { status: "fixed_point", pass_count: 3, fixed_point: { households: { p50: 652, p10: 631, p90: 676 } } };
    expect(affordabilityValues(study(met))).toEqual({ n_passes: "2", households_p50: "652", households_p10: "631", households_p90: "676" });
    expect(affordabilityValues(study({ status: "never_meet" }))).toEqual({});
  });
});

describe("the rows with a singular and a plural", () => {
  it("keeps a citation's page in its sentence, and drops it whole with its gate", () => {
    const t = "{gate}A study found 1,000 MW (UNIDO and ICSHP, 2022, pp. 14 and 15). The run reads {x} kWh.";
    expect(fill(t, { gate: "", x: "5" })).toBe("A study found 1,000 MW (UNIDO and ICSHP, 2022, pp. 14 and 15). The run reads 5 kWh.");
    expect(fill(t, { gate: null, x: "5" })).toBe("The run reads 5 kWh.");
    expect(fill("{gate}Mozambique had 75 MW (IRENA, 2026, p. 30); these are plants.", { gate: null })).toBe("");
  });

  it("names the atlas entry even where the atlas holds no population", () => {
    const [row] = rowsFor("site", "built-on-the-dre-atlas");
    expect(fill(row.shows, { atlas_name: "Riverbend (North)", atlas_population: "5,966" })).toBe("The outline starts from the atlas entry Riverbend (North); the atlas records 5,966 people there.");
    expect(fill(row.shows, { atlas_name: "Riverbend (North)", atlas_population: null })).toBe("The outline starts from the atlas entry Riverbend (North).");
  });
});

// The six rows, each from figures the page already holds
import { businessValues } from "./narrativeSystem";
import { productiveNarrativeValues } from "./productiveView";
import { singular } from "./narrative";

describe("the six rows of the later pages", () => {
  const study = (aff: unknown) =>
    ({ blocks: { block3: { offer: { tariff_usd_per_kwh: 0.1039 } }, affordability: aff } }) as unknown as Study;
  const row = rowsFor("business", "tariff-and-uptake")[0].shows;

  it("Tariff and uptake: the offered tariff, then the cost-covering one where price and uptake meet", () => {
    const met = { status: "fixed_point", fixed_point: { tariff_usd_kwh: 0.77684, connection_share_p50: 0.5456 }, at_offer: { connection_share_p50: 0.5573 } };
    expect(fill(row, businessValues(study(met), "central", null))).toBe(
      "The tariff offered is USD 0.104 per kWh, at which 56% of households are expected to connect; the tariff that covers the cost is USD 0.777 per kWh, with 55% expected to connect.",
    );
    const never = { status: "never_meet", fixed_point: null, at_offer: { connection_share_p50: 0.5573 } };
    expect(fill(row, businessValues(study(never), "central", null))).toBe("The tariff offered is USD 0.104 per kWh, at which 56% of households are expected to connect.");
  });

  it("What exists today: the second wording only once the run's businesses are read and none is mapped", () => {
    const rows = rowsFor("productive", "what-exists-today");
    expect(rows).toHaveLength(2);
    const read = { site: { site: { name: "Millbrook" } }, blocks: { block4: {} } } as unknown as Study;
    expect(fill(rows[1].shows, productiveNarrativeValues(read))).toBe("The open maps record no business in Millbrook.");
    const notYet = { site: { site: { name: "Millbrook" } }, blocks: {} } as unknown as Study;
    expect(fill(rows[1].shows, productiveNarrativeValues(notYet))).toBe("");
  });

  it("Walk the line and Export read in the singular where there is one", () => {
    expect(singular("1 feeders leave the power house")).toBe("1 feeder leaves the power house");
    expect(singular("the homes as 1 squares of 100 m")).toBe("the homes as 1 square of 100 m");
    expect(singular("3 businesses, 1 public building and 1 other buildings.")).toBe("3 businesses, 1 public building and 1 other building.");
    const walk = rowsFor("model3d", "walk-the-line")[0].shows;
    expect(fill(walk, { n_feeders: "7", walk_feeder: "1", walk_km: "1.50", walk_poles: "38", ground_min_m: "412", ground_max_m: "423" })).toBe(
      "7 feeders leave the power house; feeder 1's longest branch runs 1.50 km over 38 poles, on ground between 412 m and 423 m above sea level.",
    );
    expect(fill(walk, { n_feeders: "1", walk_feeder: "1", walk_km: "0.42", walk_poles: "12" })).toBe("1 feeder leaves the power house.");
  });
});
