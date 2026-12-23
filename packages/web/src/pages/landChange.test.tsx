import { describe, expect, it } from "vitest";
import { vi } from "vitest";
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { renderToStaticMarkup } from "react-dom/server";
import { readsMapspam } from "../content/licences";
import { GLAD_COLORS, LandChangeView, disagreeLine, landUseSeries, lossSeries, ringLine, type LandChange } from "./landChange";

const years = [2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024];
const shares = (crops: number) => ({ rangeland: 1 - crops - 0.002, crops, "built area": 0.002, trees: 0 });

const body: LandChange = {
  ring_m: 2000,
  land_use: {
    available: true,
    note: null,
    years,
    polygon: Object.fromEntries(years.map((y) => [String(y), shares(y > 2020 ? 0.1 : 0)])),
    ring: Object.fromEntries(years.map((y) => [String(y), { rangeland: 0.97, trees: 0.02, crops: 0.01, water: 0.0001 }])),
    dataset: { id: "io-lulc-annual", version: "v02-2017-2024" },
    attribution: "Impact Observatory, Microsoft and Esri, 10 m annual land use and land cover (9-class), v02, 2017 to 2024, CC BY 4.0",
  },
  land_use_since_2000: {
    available: true,
    note: null,
    years: [2000, 2005, 2010, 2015, 2020],
    polygon: Object.fromEntries(
      [2000, 2005, 2010, 2015, 2020].map((y) => [String(y), { cropland: 0.8, "built-up": 0.15 + (y - 2000) * 0.0045, "dense short vegetation": 0.05 - (y - 2000) * 0.0045 }]),
    ),
    ring: { "2020": { "dense short vegetation": 0.54, cropland: 0.3, trees: 0.13, "built-up": 0.02 } },
    dataset: { id: "glad-glclu", version: "GLCLU2000-2020-v2" },
    attribution: "Potapov, P. et al. (2022), GLAD, Global Land Cover and Land Use 2000-2020 v2, CC BY 4.0",
  },
  maps_disagree: {
    year: 2020,
    threshold_pp: 10,
    classes: [
      { io_class: "crops", glad_class: "cropland", io: 0, glad: 0.739, gap_pp: 73.9 },
      { io_class: "built area", glad_class: "built-up", io: 0.002, glad: 0.239, gap_pp: 23.7 },
    ],
  },
  tree_loss: {
    available: true,
    note: null,
    tile: "10S_030E",
    polygon: { tree_cover_2000_ha: 0, loss_ha: { "2001": 0, "2010": 0 }, loss_total_ha: 0, canopy_pct: 30 },
    ring: { tree_cover_2000_ha: 71.757, loss_ha: { "2001": 1.5, "2010": 15.468 }, loss_total_ha: 16.968, canopy_pct: 30 },
    dataset: { id: "hansen-gfc", version: "GFC-2023-v1.11" },
    attribution: "Hansen et al. (2013), Global Forest Change 2000-2023 v1.11, CC BY 4.0",
  },
  crops: {
    available: true,
    note: null,
    radius_km: 10,
    catchment_km: 10.57,
    rows: [
      { crop: "cassava", t_yr: 6180.4 },
      { crop: "maize", t_yr: 1316.2 },
    ],
    total_t_yr: 7496.6,
    source: "mapspam-2020@2020-v2r2",
  },
};

describe("land-cover change on the Land cover tab", () => {
  it("draws a line only for classes reaching half a per cent in some year", () => {
    const s = landUseSeries(body.land_use, "polygon");
    expect(s.map((x) => x.label).sort()).toEqual(["crops", "rangeland"]);
    expect(s.find((x) => x.label === "crops")!.points.map((p) => p.value)).toEqual([0, 0, 0, 0, 0.1, 0.1, 0.1, 0.1]);
  });

  it("puts the outline's and the ring's loss on one chart, the ring dashed", () => {
    const s = lossSeries(body.tree_loss);
    expect(s.map((x) => [x.label, Boolean(x.dashed)])).toEqual([
      ["inside the outline", false],
      ["in the 2 km ring", true],
    ]);
    expect(s[1].points).toEqual([
      { year: 2001, value: 1.5 },
      { year: 2010, value: 15.468 },
    ]);
  });

  it("says the ring's last year in words, the largest class first", () => {
    expect(ringLine(body.land_use)).toBe("In the 2 km ring in 2024: rangeland 97%, trees 2%, crops 1%.");
  });

  it("draws GLAD's classes in the colour of Impact Observatory's nearest one", () => {
    const s = landUseSeries(body.land_use_since_2000!, "polygon", GLAD_COLORS);
    expect(s.map((x) => [x.label, x.color])).toEqual([
      ["cropland", "--oi-orange"],
      ["built-up", "--oi-grey"],
      ["dense short vegetation", "--oi-purple"],
    ]);
    expect(ringLine(body.land_use_since_2000!)).toBe("In the 2 km ring in 2020: dense short vegetation 54%, cropland 30%, trees 13%, built-up 2%.");
  });

  it("says where the two maps disagree, and nothing when they don't", () => {
    expect(disagreeLine(body.maps_disagree)).toBe(
      "The two maps disagree here in 2020: cropland on 74% of the outline by the 2000 to 2020 map, crops on 0% by the yearly map; built-up on 24% of the outline by the 2000 to 2020 map, built area on 0.2% by the yearly map (a gap of 10 points or more). Both are models of satellite imagery; a field visit settles which is right.",
    );
    expect(disagreeLine({ year: 2020, threshold_pp: 10, classes: [] })).toBeNull();
    expect(disagreeLine(null)).toBeNull();
  });

  it("renders the four blocks with their sources and proxy tags, and no method under a chart", () => {
    const html = renderToStaticMarkup(<LandChangeView body={body} />);
    expect(html).toContain("How the land is used, 2000 to 2020");
    expect(html).toContain("The two maps disagree here in 2020");
    expect(html).toContain("How the land is used, 2017 to 2024");
    expect(html).toContain("Tree cover lost, 2001 to 2023");
    expect(html).toContain("Crops grown within 10 km");
    expect(html).toContain("cassava");
    expect(html).toContain("lost since: 0 ha and 17 ha");
    expect(html).toContain("Impact Observatory, Microsoft and Esri");
    expect(html.match(/class="tag proxy"/g)?.length).toBe(4);
    expect(html).not.toContain("How this is calculated");
    // the maps by name in their source lines only
    expect(html.replace(/<div class="note"(?: data-reader-keep="true")?>(<i[^>]*>[^<]*<\/i>)?\s*(Source: )?[^<]*(Impact Observatory|GLAD|Hansen|MapSPAM)[^<]*<\/div>/g, "")).not.toMatch(/Impact Observatory|GLAD/);
  });

  it("carries MapSPAM's licence line with the crops, linked", () => {
    const html = renderToStaticMarkup(<LandChangeView body={body} />);
    expect(html).toContain('data-testid="mapspam-licence"');
    expect(html).toContain("CC BY-SA 4.0");
    expect(html).toContain("https://creativecommons.org/licenses/by-sa/4.0/legalcode.en");
    expect(html).toContain("https://doi.org/10.7910/DVN/SWPENT");
    expect(readsMapspam(["glw4@x", "block2 twin (run output), mapspam-2020@2020-v2r2"])).toBe(true);
    expect(readsMapspam(["glw4@x", "AMDA 2022"])).toBe(false);
    expect(readsMapspam(undefined)).toBe(false);
  });

  it("says when a source was not reached and still renders the rest", () => {
    const off: LandChange = { ...body, land_use: { ...body.land_use, available: false, note: "Impact Observatory's land use not reached (ConnectError)" } };
    const html = renderToStaticMarkup(<LandChangeView body={off} />);
    expect(html).toContain("not reached (ConnectError)");
    expect(html).toContain("Tree cover lost");
  });
});
