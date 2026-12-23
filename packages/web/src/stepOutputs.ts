// A coordinate stays only where the site's own geometry is (Site's centre, the power house's plots
// and the route to the grid); every other is dropped, so a column added later can't hand out a
// home's location by default. The chart kit's CSVs read it (charts/frame.tsx). The steps' JSON
// downloads on Settings, Data and licences are made on the server, which applies the same keep-list
// and gives every list of buildings as 100 m cell totals.

import { PAGE_DEFS } from "./pagedefs";

// the keys that hold a position, and x and y when they come as a pair
const COORDS = new Set(["lat", "lon", "lng", "latitude", "longitude", "coordinates", "geometry", "centroid"]);

function isCoordinate(key: string, o: Record<string, unknown>): boolean {
  if (COORDS.has(key)) return true;
  return (key === "x" || key === "y") && typeof o.x === "number" && typeof o.y === "number";
}

// where a step's output keeps its coordinates, by the path of keys from its top (arrays add
// nothing to the path). Nothing else keeps any.
const KEEP: Record<string, (path: string[]) => boolean> = {
  // Site's centre, which the site card shows
  block0: (p) => p[0] === "centroid",
  // the power house's candidate plots and the chosen one (not the network's root or the
  // load centre, which sit on the routing graph's nodes)
  block5: (p) => p[0] === "candidates" || p[0] === "chosen",
  block5_pick: (p) => p[0] === "chosen",
  // the same plots, weighed by the network
  block7_plots: (p) => p[0] === "plots",
  // the route to the grid: where it starts and where it attaches
  grid_route: () => true,
};

/** A copy of a step's stored output with every coordinate removed but the site's own. */
export function withoutHomeLocations(value: unknown, block: string): unknown {
  const keep = KEEP[block.split("@")[0]] ?? (() => false);
  const walk = (v: unknown, path: string[]): unknown => {
    if (Array.isArray(v)) return v.map((x) => walk(x, path));
    if (v && typeof v === "object") {
      const o = v as Record<string, unknown>;
      const out: Record<string, unknown> = {};
      for (const [k, x] of Object.entries(o)) {
        const here = [...path, k];
        if (isCoordinate(k, o) && !keep(here)) continue;
        out[k] = walk(x, here);
      }
      return out;
    }
    return v;
  };
  return walk(value, []);
}

/** A step's name for a reader: its page, with the lens of a lens's branch. */
export function stepLabel(block: string): string {
  const [step, lens] = block.split("@");
  const page = PAGE_DEFS.find((p) => p.block === step);
  // every step a run can store that is not a page's own (src/fixtures/graph.json, both graphs)
  const extra: Record<string, string> = {
    affordability: "The tariff and uptake loop",
    affordability_range: "The tariff and uptake loop's range",
    grid_route: "The route to the grid",
    block3_high: "Demand, the high case",
    block3_income: "Demand, with the income feedback",
    block4_income: "Productive use, with the income feedback",
    block5_pick: "The power house's plot",
    block6_preview: "Supply, quick sizing",
    block6_mgpy: "Supply, detailed sizing",
    block6_wind_check: "Supply, the full-year wind check",
    block6_biomass_check: "Supply, the full-year biomass check",
    block7_route: "Network, the routing",
    block7_search: "Network, the network search",
    block7_chosen: "Network, the kept design",
    block7_connect: "Network, the connection cost cap",
    block7_plots: "Network, the plots weighed",
    block9_rates: "Business model, the rates",
    row11_study: "Business model, your sensitivity study",
    row11_yield: "The solar yield record",
  };
  const name = extra[step] ?? (page ? page.title : "Another step");
  return lens ? `${name} (${lens})` : name;
}

/** The step an edit re-runs from, in a sentence by its reader name: "block7" reads "the Network
 * step", "grid_route" "the route to the grid", never the step's id (Settings, Assumptions). */
export function rerunWords(block: string | null | undefined): string {
  if (!block) return "its own step";
  const label = stepLabel(block);
  if (/^The /.test(label)) return label.replace(/^The /, "the ");
  if (label === "Another step") return "a later step";
  return `the ${label} step`;
}
