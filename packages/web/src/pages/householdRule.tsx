// How block 2 counted households, the user's choice of three, on Community's Homesteads and
// households, beside the homesteads it counts (Baseline, which keeps the count and links here). The
// choice is block 2's input in the Assumptions drawer, so it is part of the run key: switching
// re-runs from block 2, and each choice keeps its own cached run to switch back to.

import { useEffect, useState } from "react";
import { heldValue } from "../pending";
import type { Study } from "../study";
import type { HouseholdRule, WiringSensitivity } from "../types";
import { fmt, fmtCount, fmtShare } from "../components/Num";
import { Block, Callout } from "../components/ui";

export const WIRING_KEY = "block3.wiring_extra_building_usd";

/** The wiring sensitivity: block 3's take-up with the other buildings of each homestead wired at
 * USD 25 each, on the run's own draws, and a button to run it (or, from that run, to go back to
 * the main house only, the default). */
export function WiringSensitivityLine({ study, s }: { study: Study; s: WiringSensitivity | undefined }) {
  if (!s) return null;
  // held for the top bar's one run
  const run = () =>
    study.stage({
      id: "demand.wiring",
      label: `Sensitivity: ${s.label}`,
      page: "demand",
      keys: [WIRING_KEY],
      apply: (p) => {
        const next: Record<string, unknown> = { ...((p.assumptions ?? {}) as Record<string, unknown>) };
        if (s.wiring_extra_building_usd === 0) delete next[WIRING_KEY];
        else next[WIRING_KEY] = s.wiring_extra_building_usd;
        return { assumptions: next };
      },
    });
  return (
    <div className="note" title={s.basis}>
      Sensitivity: {s.label}: {fmtCount(s.connected_p50)} households connect ({fmtShare(s.share_p50)}), against{" "}
      {fmtCount(s.connected_p50_run)} ({fmtShare(s.share_p50_run)}) {s.modelled_only ? "modelled at this run's offer, before the imposed share." : "in this run."}{" "}
      <button className="link" onClick={run}>
        add it to the run
      </button>
    </div>
  );
}

export const HOUSEHOLD_RULES: { value: string; label: string }[] = [
  { value: "homesteads", label: "Households from homesteads" },
  { value: "buildings", label: "Each building is a household (old rule, 1 per 120 m², at most 4 per building)" },
  { value: "buildings_min_area", label: "Each building is a household, ignoring small buildings" },
];
export const RULE_KEY = "block2.household_rule";
// the held change's id: one household rule a run
const RULE_CHANGE = "community.household_rule";
export const AREA_KEY = "block2.household_min_area_m2";
const DEFAULT_RULE = "homesteads";
const DEFAULT_AREA = 15;

function plain(v: unknown): unknown {
  return v && typeof v === "object" && "value" in (v as Record<string, unknown>) ? (v as Record<string, unknown>).value : v;
}

/** The assumptions a choice makes: the default rule, and the default area, are no edit, so
 * choosing them again lands on the run the default already made. */
export function ruleAssumptions(
  base: Record<string, unknown>,
  rule: string,
  area?: number,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...base };
  if (rule === DEFAULT_RULE) delete next[RULE_KEY];
  else next[RULE_KEY] = rule;
  if (rule !== "buildings_min_area" || area === undefined || !Number.isFinite(area) || area === DEFAULT_AREA)
    delete next[AREA_KEY];
  else next[AREA_KEY] = area;
  return next;
}

/** The census as a reader names it: the run writes its basis with the statistics office's acronym
 * ("the 2017 census grown to 2025 (INE, by district)"). */
export function plainCensus(text: string): string {
  return text
    .replace(/\(INE, /g, "(")
    .replace(/\bINE's\b/g, "the national statistics office's")
    .replace(/\bINE\b/g, "the national statistics office");
}

/** The national check in one line: what the rule gives across the country against the census. */
export function nationalLine(rule: HouseholdRule | undefined): string | null {
  const n = rule?.national;
  if (!n || !n.ratio) return null;
  return `Across ${n.country || "the country"} this rule gives ${fmt(n.households / 1e6, 2)} million households against ${fmt(
    n.census_households / 1e6,
    2,
  )} million in ${plainCensus(n.census_basis)}, ${fmt(n.ratio, 2)} times.`;
}

// block 2's note writes its counts with plural nouns even for one ("1 institutional compounds");
// the page reads a count of 1 in the singular. Block 2's stored note keeps its bytes: changing it
// there would re-key every run.
const SINGULAR: [string, string][] = [
  ["residential buildings", "residential building"],
  ["institutional compounds", "institutional compound"],
  ["households", "household"],
  ["homesteads", "homestead"],
  ["buildings", "building"],
  ["smaller ones", "smaller one"],
];
const COUNT_OF_ONE = new RegExp(`(^|[^\\d.,])1 (${SINGULAR.map(([many]) => many).join("|")})\\b`, "g");

/** Block 2's household note with each count of 1 in the singular. */
export function noteWords(note: string | null | undefined): string {
  if (!note) return "";
  return note.replace(COUNT_OF_ONE, (_, before: string, many: string) => {
    const one = SINGULAR.find(([m]) => m === many)?.[1] ?? many;
    return `${before}1 ${one}`;
  });
}

/** Block 2's note as a sentence, then the national check: the note ends without a full stop, so one
 * goes before "Across ...". */
export function ruleNote(note: string, line: string | null): string {
  const s = plainCensus(noteWords(note)).trim();
  const stopped = s === "" || /[.!?]$/.test(s) ? s : `${s}.`;
  return line ? `${stopped} ${line}` : stopped;
}

/** The two building rules' warning, with the national check. */
export function HouseholdWarning({ rule }: { rule: HouseholdRule | undefined }) {
  if (!rule?.warning) return null;
  return (
    <Callout>
      <b>How households are counted.</b> {plainCensus(rule.warning)}
    </Callout>
  );
}

export function HouseholdRuleBlock({ study, rule }: { study: Study; rule: HouseholdRule | undefined }) {
  const assumptions = (study.status?.run.params.assumptions ?? {}) as Record<string, unknown>;
  const ran = String(plain(assumptions[RULE_KEY]) ?? rule?.chosen ?? DEFAULT_RULE);
  const areaNow = Number(plain(assumptions[AREA_KEY]) ?? rule?.min_area_m2 ?? DEFAULT_AREA);
  // a choice is held for the top bar's one run, and shows as chosen until then
  const held = heldValue(study.pending, RULE_CHANGE) as { rule: string; area?: number } | undefined;
  const chosen = held?.rule ?? ran;
  const [area, setArea] = useState(String(areaNow));
  useEffect(() => setArea(String(areaNow)), [areaNow]);
  const pick = (value: string, a?: number) => {
    if (value === ran && (a === undefined || a === areaNow)) return study.unstage(RULE_CHANGE);
    const name = HOUSEHOLD_RULES.find((r) => r.value === value)?.label ?? value;
    study.stage({
      id: RULE_CHANGE,
      label: value === "buildings_min_area" && a !== undefined ? `${name}, from ${a} m²` : name,
      page: "community",
      keys: [RULE_KEY, AREA_KEY],
      value: { rule: value, area: a },
      apply: (p) => ({ assumptions: ruleAssumptions((p.assumptions ?? {}) as Record<string, unknown>, value, a) }),
    });
  };
  const line = nationalLine(rule);
  return (
    <Block
      title="How households are counted"
      how="From homesteads, the default: a family's buildings as one homestead, one household each, calibrated to the census by district. Each building is a household (old rule): the rule before homesteads exactly, one household per 120 m² of residential footprint and at most 4 a building, so nearly every building is one customer. Ignoring small buildings: each building of at least the area you set is one household, smaller ones none. The last two neither group nor calibrate. Each choice is its own run, kept, so you can switch back. The same input is in the Assumptions drawer, under Community."
    >
      <div className="seg" style={{ width: "fit-content", flexWrap: "wrap" }} role="group" aria-label="household rule">
        {HOUSEHOLD_RULES.map((r) => (
          <button
            key={r.value}
            className={`${chosen === r.value ? "on" : ""}${held && held.rule === r.value ? " held" : ""}`}
            onClick={() => {
              if (chosen !== r.value) pick(r.value, r.value === "buildings_min_area" ? Number(area) : undefined);
            }}
          >
            {r.label}
          </button>
        ))}
      </div>
      {chosen === "buildings_min_area" && (
        <div className="row" style={{ marginTop: 8 }}>
          <label>
            Smallest building counted{" "}
            <input
              type="number"
              min={0}
              step={1}
              value={area}
              aria-label="smallest building counted, m2"
              onChange={(e) => setArea(e.target.value)}
              style={{ width: 70 }}
            />{" "}
            m²
          </label>
          <button disabled={!Number.isFinite(Number(area)) || Number(area) < 0 || Number(area) === (held?.area ?? areaNow)} onClick={() => pick(chosen, Number(area))}>
            Use {area} m²
          </button>
        </div>
      )}
      {rule && (
        <p className="note">{ruleNote(rule.note, rule.chosen === DEFAULT_RULE ? line : null)}</p>
      )}
      {rule?.problems?.map((p) => (
        <Callout key={p} kind="info">
          {p}
        </Callout>
      ))}
    </Block>
  );
}
