// A card's own charts and tables draw most of block 1's figures; this module gives each card the
// ones they don't, in plain words, and says which of its figures are not in the tool yet. No figure
// is lost: the test checks every indicator of both recordings has a card.

import { TagChip, fmt, fmtGrouped } from "../components/Num";
import type { ContextSheet, Indicator, Tag } from "../types";
import { ind } from "./contextPeople";

/** A figure as a card says it: its words, and the indicator (or two, edge then centre). */
export interface CardFigure {
  key: string;
  label: string;
  /** a distance's second reading, from the site's centre */
  centre?: string;
}

/** The figures each card adds, in its order. Every other indicator is drawn by a card's own
 * chart or table (CARD_DRAWS, for the test). */
export const CARD_FIGURES: Record<string, CardFigure[]> = {
  "country-and-region": [
    { key: "as_of.year", label: "data as of" },
    { key: "as_of.run_year", label: "run in" },
    { key: "as_of.hrea_year", label: "night lights from" },
  ],
  flags: [
    { key: "protected.nearest_km", label: "the nearest protected area, from the site's edge" },
    { key: "protected.kba", label: "key biodiversity areas" },
  ],
  "the-grid": [
    { key: "grid.mv_osm.edge_km", centre: "grid.mv_osm.centroid_km", label: "the nearest MV line mapped by volunteers" },
    { key: "grid.mapped_asof.edge_km", label: "the connection point in the data's year" },
    { key: "grid.hv_corridor.edge_km", label: "an HV line that would need a new substation" },
    { key: "dre.existing_lines_km", label: "existing lines, by the settlement atlas (IFC and ESMAP)" },
    { key: "dre.planned_lines_km", label: "planned lines, by the settlement atlas" },
    { key: "grid_arrival.substation_km", label: "the nearest existing substation, where a new line would start" },
    { key: "grid_arrival.transmission_rule", label: "the nearest planned transmission line counts, for the grid's arrival, as" },
    { key: "grid_arrival.planned.mv.year_end", label: "the year the nearest planned MV line is due" },
    { key: "grid_arrival.planned.hv.year_end", label: "the year the nearest planned HV line is due" },
    { key: "grid_arrival.under_construction.mv.year_end", label: "the year the nearest MV line under construction is due" },
    { key: "grid_arrival.under_construction.hv.year_end", label: "the year the nearest HV line under construction is due" },
    { key: "grid_arrival.class_5y", label: "how likely the grid arrives within 5 years" },
    { key: "grid_arrival.class_10y", label: "how likely within 10 years" },
  ],
  "land-cover": [
    { key: "place.slope", label: "the slope" },
    { key: "place.climate_zone", label: "the climate zone" },
  ],
  people: [
    { key: "people.buildings", label: "buildings with their centre inside the site" },
    { key: "people.households_twin", label: "households, by the household rule" },
    { key: "people.persons_per_household", label: "people per household, from the province's survey" },
    { key: "people.population", label: "people estimated from households" },
    { key: "people.population_ghsl", label: "people on the second population grid" },
    { key: "people.gridded_over_twin", label: "the population grid over the households' count" },
    { key: "place.settlement_class", label: "settlement class" },
    { key: "dre.crosscheck", label: "settlement atlas (IFC and ESMAP) settlements on the site" },
    { key: "dre.names", label: "named" },
    { key: "dre.buildings", label: "atlas buildings of 15 m² and more" },
    { key: "dre.population", label: "atlas people" },
    { key: "dre.connections", label: "atlas potential connections" },
    { key: "dre.demand_kwh_day", label: "atlas demand at its flat rate" },
    { key: "dre.nightlight", label: "atlas night light over the settlement" },
  ],
  "around-the-site": [
    { key: "place.mobile_coverage", label: "mobile coverage by generation" },
    { key: "place.shs_presence", label: "solar home systems already here" },
  ],
};

/** The indicators a card's own chart, table or tiles draw (for the test that no figure is lost):
 * by key, or by the start of a key. */
export const CARD_DRAWS: Record<string, string[]> = {
  "country-and-region": ["regulation.", "plan.designation"],
  flags: ["protected.within_1km"],
  "the-grid": [
    // the chart's heading names the nearest line, mapped or predicted, from the edge and the centre
    "grid.mv.edge_km",
    "grid.mv.centroid_km",
    "grid.mapped.",
    "grid.mv_model.",
    "grid.hv.",
    "grid.substation.",
    "grid.transformer.",
    "grid.plant.",
    "grid.unknown.",
    "grid.under_construction.",
    "grid.planned.",
    "grid.under_study.",
    "grid.minigrid.",
  ],
  "served-today": ["served."],
  // People's first tile is the population grid's count for 2025. Age pyramid draws the age structure.
  people: ["people.population_worldpop"],
  "age-and-sex": ["people.age_structure"],
  "land-cover": ["landcover."],
  // the wealth block draws the index, its error over the local spread and the consumption
  wealth: ["place.wealth_index", "place.wealth_index_error_over_spread", "place.consumption_"],
  "around-the-site": ["place.mobile_adoption", "place.economic_mass", "logistics.route"],
};

const UNIT: Record<string, (v: number) => string> = {
  km: (v) => `${fmt(v, 1)} km`,
  buildings: (v) => fmtGrouped(v),
  households: (v) => fmtGrouped(v),
  people: (v) => fmtGrouped(Math.round(v)),
  connections: (v) => fmtGrouped(v),
  settlements: (v) => fmtGrouped(v),
  persons: (v) => fmt(v, 1),
  ratio: (v) => fmt(v, 2),
  "kWh/day": (v) => `${fmtGrouped(Math.round(v))} kWh a day`,
};

function computed(i: Indicator | undefined): boolean {
  return !!i && i.value.status === "computed" && i.value.value !== null && i.value.value !== undefined;
}

/** An indicator's value in words: a count with its thousands, a distance to one decimal, a
 * year as it is, yes or no. */
export function figureText(i: Indicator): string {
  const v = i.value.value as unknown;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") {
    const unit = i.value.unit ?? "";
    if (UNIT[unit]) return UNIT[unit](v);
    // a year is a year, not a count with a thousands comma
    if (!unit && Number.isInteger(v) && v > 1900 && v < 2100) return String(v);
    return unit ? `${fmt(v)} ${unit}` : fmt(v);
  }
  return String(v);
}

export interface CardLine {
  /** the figures a card says, with their tags */
  read: { label: string; text: string; tag: Tag | null }[];
  /** the figures not in the tool yet, by their words */
  notYet: string[];
}

/** What a card adds: its figures that hold a value, and those that don't yet. */
export function cardLine(sheet: ContextSheet, card: string): CardLine {
  const read: CardLine["read"] = [];
  const notYet: string[] = [];
  for (const f of CARD_FIGURES[card] ?? []) {
    const i = ind(sheet, f.key);
    if (!i) continue;
    if (!computed(i)) {
      // a figure the tool doesn't compute yet is named; one it computed and found nothing for
      // (no planned line, so no year it is due) says nothing
      if (i.value.status === "not_yet_computed") notYet.push(f.label);
      continue;
    }
    const c = f.centre ? ind(sheet, f.centre) : undefined;
    const text = c && computed(c) ? `${figureText(i)} from the edge, ${figureText(c)} from the centre` : figureText(i);
    read.push({ label: f.label, text, tag: i.value.tag ?? null });
  }
  return { read, notYet };
}

/** A card's added figures as one short paragraph, then what is not in the tool yet. */
export function CardFigures({ sheet, card, lead = "Also read for this site" }: { sheet: ContextSheet; card: string; lead?: string }) {
  const { read, notYet } = cardLine(sheet, card);
  if (!read.length && !notYet.length) return null;
  return (
    <p className="note card-figures" data-testid={`card-figures-${card}`}>
      {read.length > 0 && (
        <>
          {lead}:{" "}
          {read.map((r, n) => (
            <span key={r.label} className="card-figure">
              {r.label} <b>{r.text}</b> <TagChip tag={r.tag} />
              {n < read.length - 1 ? "; " : ". "}
            </span>
          ))}
        </>
      )}
      {notYet.length > 0 && <span data-testid="not-yet">Not in the tool yet: {notYet.join(", ")}.</span>}
    </p>
  );
}
