// The Results map's Risks theme: the hazards Risks draws on its map, from the same register, drawn
// by Risks' own layers so a hazard looks the same on both pages. A register Risks already read this
// session is reused.
//
// Three of Risks' four layers: the 100-year flood extent, the network's samples in tree cover, and
// the heritage sites and places of worship near the plant and the lines. Risks' protected areas are
// left out: they come from the same land-use map as the place theme's own protected areas, which
// the Results map already draws (Context, Flags).

import { useEffect, useState } from "react";
import { api } from "../api";
import { fmtGrouped } from "../components/Num";
import { evidenceKey, rememberSummaryEvidence, summaryEvidence } from "../summaryEvidence";
import type { Study } from "../study";
import type { RiskRegister } from "../types";
import { OI, hex } from "./legends";
import type { ResultLayer } from "./resultsMap";
import { evidenceWords } from "./riskBasis";
import { hazardLayers, riskSource, riskWords } from "./Risks";

type Rec = Record<string, unknown>;

/** The register for the run and lens on screen, once the run has finished; null until then, or
 * where it cannot be read (the theme is then absent, as any layer the run does not hold). */
export function useRiskRegister(study: Study): RiskRegister | null {
  const runId = study.runId;
  const ready = Boolean(runId) && Boolean(study.blocks.block2) && study.status?.run.status === "done";
  const key = ready ? `${runId}/${study.lens}` : null;
  const seen = ready ? (summaryEvidence(study).risks ?? null) : null;
  const evidence = evidenceKey(study);
  const [got, setGot] = useState<{ key: string; reg: RiskRegister } | null>(null);
  useEffect(() => {
    if (!key || !runId || seen) return;
    let live = true;
    api
      .risks(runId, study.lens, {}, [])
      .then((r) => {
        if (!live) return;
        rememberSummaryEvidence(evidence, { risks: r });
        setGot({ key, reg: r });
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
    // one read per run and lens: the evidence key changes with the run's rows, not the view
  }, [key, runId, study.lens, seen, evidence]);
  return seen ?? (got && got.key === key ? got.reg : null);
}

const n = (reg: RiskRegister | null, field: keyof RiskRegister["layers"]) => reg?.layers?.[field]?.features?.length ?? 0;
const plural = (k: number, one: string, many = `${one}s`) => `${fmtGrouped(k)} ${k === 1 ? one : many}`;

/** What a layer holds: its count, or where it maps nothing, the register's own reading in Risks'
 * words, so an empty hazard reads as checked, not as missing (as the feedstock layers do). */
function holdsOf(reg: RiskRegister, field: keyof RiskRegister["layers"], row: string, what: string): string {
  const k = n(reg, field);
  if (k > 0) return what;
  const r = reg.rows.find((x) => x.id === row);
  return r ? riskWords(evidenceWords(r)) : "none mapped";
}

/** Where a hazard's reading comes from, in plain words: its register row's sources. */
function sourceOf(reg: RiskRegister, row: string, fallback: string): string {
  const s = reg.rows.find((r) => r.id === row)?.sources ?? [];
  return s.length ? s.map(riskSource).join(", ") : fallback;
}

const WHERE = { page: "risks", tab: "hazards-on-the-map", words: "Risks, Hazards on the map" } as const;

/** The Risks theme's layers for the Results map; none before the register is read. */
export function riskDefs(reg: RiskRegister | null): ResultLayer[] {
  if (!reg?.layers) return [];
  return [
    {
      id: "risk-flood",
      theme: "risks",
      title: "100-year flood extent",
      holds: () => holdsOf(reg, "flood", "flood", plural(n(reg, "flood"), "flooded area")),
      on: false,
      source: sourceOf(reg, "flood", "the risk register's flood map"),
      where: WHERE,
      has: () => Boolean(reg.layers.flood),
      build: () => (n(reg, "flood") ? hazardLayers(reg, {}, { flood: true }) : []),
      legend: () => (n(reg, "flood") ? [["100-year flood extent", hex(OI.blue)]] : []),
      ids: ["risk-flood"],
      tip: (p) => (p.depth_m !== undefined ? `100-year flood depth ${String(p.depth_m)} m` : "100-year flood extent"),
    },
    {
      id: "risk-tree",
      theme: "risks",
      title: "Tree cover along the network",
      holds: () => holdsOf(reg, "tree_points", "tree_cover", plural(n(reg, "tree_points"), "network sample")),
      on: false,
      source: sourceOf(reg, "tree_cover", "the global land-cover map"),
      where: WHERE,
      has: () => Boolean(reg.layers.tree_points),
      build: () => (n(reg, "tree_points") ? hazardLayers(reg, {}, { tree: true }) : []),
      legend: () => (n(reg, "tree_points") ? [["network sample in tree cover", hex(OI.sand), "dot"]] : []),
      ids: ["risk-tree"],
      tip: () => "Network sample in global tree cover; check on site.",
    },
    {
      id: "risk-heritage",
      theme: "risks",
      title: "Heritage sites and places of worship",
      holds: () => holdsOf(reg, "heritage", "heritage", plural(n(reg, "heritage"), "place")),
      on: false,
      source: sourceOf(reg, "heritage", "crowdsourced maps"),
      where: WHERE,
      has: () => Boolean(reg.layers.heritage),
      build: () => (n(reg, "heritage") ? hazardLayers(reg, {}, { heritage: true }) : []),
      legend: () => (n(reg, "heritage") ? [["heritage site or place of worship", hex(OI.purple), "dot"]] : []),
      ids: ["risk-heritage"],
      tip: (p: Rec) => riskWords([p.name, p.class, p.kind].filter(Boolean).map(String).join(", ")) || "Heritage site or place of worship",
    },
  ];
}
