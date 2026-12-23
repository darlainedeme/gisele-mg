// Dated plans beside today's grid. These distances never feed a run.
import type { DistanceRow } from "./charts/kit";
import type { ExpressionSpecification, LineLayerSpecification } from "maplibre-gl";
import type { FC, Indicator, Tag } from "./types";

export const PLANNED_STATUSES = ["planned", "under_construction", "under_study"] as const;
type PlannedStatus = (typeof PLANNED_STATUSES)[number];
export const PLANNED_DASH: Record<PlannedStatus, number[]> = {
  planned: [0.5, 2],
  under_construction: [4, 2, 0.5, 2],
  under_study: [0.5, 4],
};

export interface PlannedSource {
  source: string;
  source_date: string;
  licence: string;
  link: string;
  features: number;
}

export interface PlannedGrid {
  available: boolean;
  note: string | null;
  rows: Indicator[];
  layer: FC;
  sources: PlannedSource[];
}

const colours: Record<string, string> = { HV: "#c0392b", MV: "#e67e22", unknown: "#7f8c8d" };
export function plannedLinePaint(status: PlannedStatus, voltageClass?: string) {
  const colour: string | ExpressionSpecification = voltageClass
    ? (colours[voltageClass] ?? colours.unknown)
    : ["match", ["get", "voltage_class"], "HV", colours.HV, "MV", colours.MV, colours.unknown];
  return {
    "line-color": colour,
    "line-width": 2,
    "line-opacity": status === "under_study" ? 0.4 : 0.9,
    "line-dasharray": PLANNED_DASH[status],
  };
}

export function plannedTileLayers(source: string, sourceLayer: string) {
  return PLANNED_STATUSES.map((status) => ({
    id: `${source}-${status}`,
    type: "line" as const,
    source,
    "source-layer": sourceLayer,
    filter: ["all", ["==", ["get", "feature"], "line"], ["==", ["get", "status"], status]] as ExpressionSpecification,
    layout: { "line-cap": "round" as const },
    paint: plannedLinePaint(status),
  } satisfies LineLayerSpecification));
}

type Row = { key: string; value: { status: string; value: unknown } };
export function plannedLadder(rows: readonly Row[]) {
  const items = [];
  const distance = (key: string) => {
    const v = rows.find((r) => r.key === key)?.value;
    return v?.status === "computed" && typeof v.value === "number" ? v.value : null;
  };
  for (const status of PLANNED_STATUSES) {
    for (const cls of ["MV", "HV", "unknown"]) {
      const key = `grid.${status}.${cls.toLowerCase()}`;
      const centre = distance(`${key}.centroid_km`);
      const edge = distance(`${key}.edge_km`);
      if (centre === null && edge === null) continue;
      const line = `${cls === "unknown" ? "Unknown-voltage" : cls} line`;
      items.push({
        label: status === "planned" ? `Planned ${cls === "unknown" ? "unknown-voltage" : cls} line` : `${line} ${status.replace(/_/g, " ")}`,
        centre, edge,
        color: cls === "HV" ? "--oi-vermillion" : cls === "MV" ? "--oi-orange" : "--ink-3",
      });
    }
  }
  return items;
}

export function withPlannedRows<T extends { key: string }>(sheet: T[], rows: T[] | null): T[] {
  if (!rows?.length) return sheet;
  // since block1/17 block 1 holds the plan's rows itself: its own, not twice
  const keys = new Set(rows.map((r) => r.key));
  if (sheet.some((r) => keys.has(r.key))) return sheet;
  const placeholders = PLANNED_STATUSES.map((status) => `grid.${status}.centroid_km`);
  return [...sheet.filter((r) => !placeholders.includes(r.key)), ...rows];
}

export function PlannedGridLegend({ sources }: { sources: PlannedSource[] }) {
  return <div className="note">
    {PLANNED_STATUSES.map((status, i) => <div key={status}>
      <svg width="48" height="14" aria-hidden="true">
        <line x1="2" x2="46" y1="7" y2="7" stroke={colours.unknown} strokeWidth="2"
          strokeLinecap="round" strokeDasharray={PLANNED_DASH[status].join(" ")}
          opacity={status === "under_study" ? 0.4 : 0.9} />
      </svg>{["Planned line", "Under construction", "Under study"][i]}
    </div>)}
    {sources.map((s) => <div key={s.source}><a href={s.link}>{s.source}</a>, {s.source_date}</div>)}
  </div>;
}

/** The plan's sources in a line, for the foot of The grid's chart. */
export function PlannedSources({ sources }: { sources: PlannedSource[] }) {
  return (
    <>
      The plan:{" "}
      {sources.map((s, i) => (
        <span key={s.source}>
          {i ? "; " : ""}
          <a href={s.link}>{s.source}</a>, {s.source_date}
        </span>
      ))}
    </>
  );
}

/** The plan's lines as rows of the kit's distance chart: a plain name, coloured by its voltage and
 * dashed by its status as the map draws the plan's layer (one colour per line type, chart and map
 * alike), with the phrase the chart's title names it by ("the MV line under construction"). */
export function plannedDistanceRows(rows: readonly Row[]): (DistanceRow & { phrase: string })[] {
  return plannedLadder(rows).map((it) => {
    const status = PLANNED_STATUSES.find((st) => it.label.toLowerCase().includes(st.replace(/_/g, " "))) ?? "planned";
    const cls = /\bHV\b/.test(it.label) ? "HV" : /\bMV\b/.test(it.label) ? "MV" : "unknown";
    const line = cls === "unknown" ? "line of unknown voltage" : `${cls} line`;
    const words = status.replace(/_/g, " ");
    return {
      // its own name in the chart, so it never reads as today's line of the same voltage
      label: cls === "unknown" ? (status === "planned" ? "Planned line" : `Line ${words}`) : status === "planned" ? `Planned ${cls} line` : `${cls} line ${words}`,
      centre: it.centre,
      edge: it.edge,
      kind: `${cls === "unknown" ? "Line, voltage unknown" : `${cls} line`}, ${words}`,
      color: colours[cls],
      dash: PLANNED_DASH[status].map((v) => v * 2).join(" "),
      phrase: status === "planned" ? `the planned ${line}` : `the ${line} ${words}`,
    };
  });
}

/** The tags the plan's distances carry. */
export function plannedTags(rows: readonly Row[]): Tag[] {
  const tags = rows
    .filter((r) => PLANNED_STATUSES.some((st) => r.key.startsWith(`grid.${st}.`)) && r.key.endsWith(".centroid_km") && r.value.status === "computed")
    .map((r) => (r.value as { tag?: Tag }).tag)
    .filter((t): t is Tag => !!t);
  return [...new Set(tags)];
}
