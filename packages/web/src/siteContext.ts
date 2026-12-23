// The site's context lines, from GET /api/runs/{id}/site-context: mobile money, access and economy,
// displacement. Read on request and kept; no step of the run reads them, and no page waits on them.

import { useEffect, useState } from "react";
import { api } from "./api";
import { fmt } from "./components/Num";
import type { Tag } from "./types";

export interface ContextLine {
  key: string;
  label: string;
  value: number | string | null;
  unit: string | null;
  text: string;
  tag: Tag | null;
  source: string;
  date: string | null;
  available: boolean;
  note: string | null;
}

export interface SiteContext {
  lines: ContextLine[];
  district: { name: string | null; matched: boolean };
  rule: Record<string, { value: unknown; unit: string | null; basis: string }>;
  code_version: string;
  note: string;
}

/** The lines of a run, read once a run; `error` says why when the read failed. */
export function useSiteContext(runId: string | null): { ctx: SiteContext | null; error: string | null } {
  const [got, setGot] = useState<{ runId: string; ctx: SiteContext | null; error: string | null } | null>(null);
  useEffect(() => {
    let active = true;
    if (!runId) return;
    void api
      .siteContext(runId)
      .then((ctx) => active && setGot({ runId, ctx, error: null }))
      .catch((e: unknown) => active && setGot({ runId, ctx: null, error: e instanceof Error ? e.message : String(e) }));
    return () => {
      active = false;
    };
  }, [runId]);
  return got && got.runId === runId ? { ctx: got.ctx, error: got.error } : { ctx: null, error: null };
}

/** A line's value as the page shows it: a share with its %, a number with its unit. */
export function lineValue(l: ContextLine): string {
  if (!l.available) return "not available";
  if (l.value === null) return l.text;
  if (typeof l.value === "string") return l.value;
  if (l.unit === "%") return `${fmt(l.value, 1)}%`;
  // as the line's own text gives them: hours to one decimal, minutes whole
  const digits = l.unit === "h" ? 1 : l.unit === "min" ? 0 : undefined;
  return l.unit ? `${fmt(l.value, digits)} ${l.unit}` : fmt(l.value, digits);
}

export function line(ctx: SiteContext | null, key: string): ContextLine | undefined {
  return ctx?.lines.find((l) => l.key === key);
}

// block 1's three not-yet rows the lines answer (block 1 itself stays as it is)
const FILLS: Record<string, (ctx: SiteContext) => ContextLine[]> = {
  "place.mobile_adoption": (c) => c.lines.filter((l) => l.key === "money.mobile_money_share"),
  "place.economic_mass": (c) => c.lines.filter((l) => l.key.startsWith("economy.mass_ghijklm_")),
  "logistics.route": (c) => c.lines.filter((l) => l.key === "access.port_km" || l.key === "access.road_surface"),
};

/** What an All indicators row shows from the lines, or null to keep the row as block 1 has it. */
export function fillOf(key: string, ctx: SiteContext | null): string | null {
  const pick = ctx && FILLS[key] ? FILLS[key](ctx).filter((l) => l.available) : [];
  if (!pick.length) return null;
  if (key === "place.economic_mass") {
    // market services at each radius the cells table has: "32 / 32 / 9,732 CCG units ..."
    const km = pick.map((l) => l.key.replace(/^economy\.mass_ghijklm_(\d+)km$/, "$1"));
    const v = pick.map((l) => (typeof l.value === "number" ? fmt(l.value, 0) : "–"));
    return `${v.join(" / ")} CCG units of market services within ${km.join(", ")} km (read on request)`;
  }
  return `${pick.map(lineValue).join("; ")} (read on request)`;
}

/** Activity nearby's finding: the development projects with a point within the run's own radius,
 * read from its line, and the nearest's distance. */
export function projectFigures(ctx: SiteContext | null): Record<string, string> | null {
  const line = ctx?.lines.find((l) => l.key === "projects.nearby");
  if (!line?.available || typeof line.value !== "number") return null;
  const radius = /within (\d+(?:\.\d+)?) km/.exec(line.text)?.[1];
  const nearest = (line as ContextLine & { nearest?: { km?: number }[] }).nearest?.[0]?.km;
  const out: Record<string, string> = { n_projects: String(line.value) };
  if (radius) out.projects_radius_km = radius;
  if (typeof nearest === "number") out.nearest_project_km = String(Math.round(nearest * 10) / 10);
  return out;
}
