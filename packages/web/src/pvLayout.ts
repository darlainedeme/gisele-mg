// Read on request; no step of the run waits on it, and opening the page never starts the fit.

import { useEffect, useState } from "react";
import { api } from "./api";

export interface PvCandidate {
  candidate_id: string;
  fitted_kwp: number;
  target_kwp: number;
  fence_area_m2: number;
  fence_length_m: number;
  flags: string[];
  evidence: { minimum_hand_m: number; wet_season_evidence_missing: boolean };
  cost: {
    total_usd: number;
    site_works_usd: Record<string, number>;
    breakdown_usd: Record<string, number>;
    connection: {
      voltage: string;
      length_m: number;
      lv_check?: { voltage_drop_pct?: number };
      // pv-siting/6: where the line goes and how it crosses water
      route?: "straight" | "lv_routed" | "mv_long_span";
      // the load centre, as pv-siting/5 priced it
      target?: { kind: "load_centre" };
      water?: { crosses: boolean; straight_over_water_m?: number };
      // an MV long span's two structures, a placeholder price not yet sourced
      crossing_usd?: number;
    };
  };
}

export interface PvSiting {
  status: string;
  reason?: string;
  code_version?: string;
  candidates?: PvCandidate[];
  field_checks?: { reasons: string[]; alternative: string | null; effect_usd: number | null }[];
  capacity?: { pv_kwp: number };
}

/** The stored PV layout of a run; `error` says why when the read failed. */
export function usePvSiting(runId: string | null): { pv: PvSiting | null; error: string | null } {
  const [got, setGot] = useState<{ runId: string; pv: PvSiting | null; error: string | null } | null>(null);
  useEffect(() => {
    let active = true;
    if (!runId) return;
    void api
      .pvSiting(runId)
      .then((pv) => active && setGot({ runId, pv, error: null }))
      .catch((e: unknown) => active && setGot({ runId, pv: null, error: e instanceof Error ? e.message : String(e) }));
    return () => {
      active = false;
    };
  }, [runId]);
  return got && got.runId === runId ? { pv: got.pv, error: got.error } : { pv: null, error: null };
}

export const RANKS = [
  { label: "1st", caption: "Built here" },
  { label: "2nd", caption: "Fallback if the 1st fails its field check" },
  { label: "3rd", caption: "Second fallback" },
];

/** What the page says while there are no plots to show, or null when there are. */
export function stateText(pv: PvSiting | null, error: string | null): string | null {
  if (error) return "The PV layout could not be read just now. The preview's plot stands.";
  if (!pv) return "Reading the PV layout.";
  switch (pv.status) {
    case "off":
      return "PV siting is off for this study, so the preview's plot stands: see Power house and plots. Turn it on in Study options to fit the panels, fence, power house and access track on mapped open land.";
    case "not_started":
    case "running":
      return "The PV plots are being computed. The study's other pages are ready; this page fills in when the plots land.";
    case "too_large":
      return "Too large for PV siting: the preview's plot stands.";
    case "failed":
    case "unavailable":
      return "PV siting did not complete. The preview's plot stands.";
    case "stale":
      return "The PV plots were computed by an earlier version and are being computed again.";
    case "no_pv":
      return "This study's supply has no PV to lay out.";
    case "no_fit":
      return "No separated plot on mapped open land holds this study's PV. The preview's plot stands.";
    case "unsupported_capacity":
      return "This PV is too large for the mini-grid layout. The preview's plot stands.";
    default:
      return null;
  }
}

const WORKS: Record<string, string> = {
  access_track: "Access track",
  fence: "Fence",
  earthworks: "Earthworks",
  tree_crowns: "Tree removal",
  canopy_area: "Clearing",
  cropland_lease_pv: "Cropland lease",
  flood_margin_penalty: "Low-ground allowance",
  seasonal_water_allowance: "Seasonal water allowance",
};

export function worksLabel(key: string): string {
  return WORKS[key] ?? key.replace(/_/g, " ");
}

/** A connection's words: LV or MV, how long, to what and how (pv-siting/6), or a straight-line
 * estimate for a result from before. */
export function lineText(c: PvCandidate): string {
  const k = c.cost.connection;
  const kind = k.voltage.startsWith("LV") ? "LV" : "MV";
  const m = `${Math.round(k.length_m).toLocaleString("en-US")} m`;
  // round or over water the column's heading and the caption say where the line goes
  if (k.route === "lv_routed") return `LV, ${m} via a mapped crossing`;
  if (k.route === "mv_long_span") {
    const usd = k.crossing_usd ? ` (USD ${Math.round(k.crossing_usd).toLocaleString("en-US")} not yet sourced)` : "";
    return `MV, ${m}, a long span${usd}`;
  }
  if (k.route === "straight") return `${kind}, ${m} to the centre of the load`;
  return `${kind}, ${m} straight-line estimate`;
}

// the PV job's reasons in the reader's words (no acronym or code name reaches the page)
const REASONS: Record<string, string> = {
  "wet-season evidence missing": "too few clear rainy-season images to rule out standing water",
  "minimum HAND under 5 m": "its lowest ground is less than 5 m above the nearest drainage",
  "fence within 30 m of drainage cells": "its fence comes within 30 m of a drainage line",
  "connection crosses mapped water": "its line to the village crosses a river or lake",
  "connection crosses mapped water on a mapped road or path":
    "its line crosses water on a mapped road or path (is it a bridge, a ford or a culvert a line can follow?)",
  "connection crosses mapped water on a long span": "its line spans water, at a crossing price not yet sourced",
};

export function reasonText(r: string): string {
  return REASONS[r] ?? r;
}
