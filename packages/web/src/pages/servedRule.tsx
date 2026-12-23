// The served rule on the business page: by default the whole community is treated as unelectrified,
// so no building is left out as served. This line is the sensitivity: the verdict with the served
// buildings excluded (the switch off, where only a mapped line and light serve a building). It
// reads that run when one exists and never starts one by itself; the button starts it. Its own
// module so a test can render it without the map.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import type { ServedRule } from "../types";
import { SHORTFALL_LABEL, headlineFigure, perConnection } from "../grant";
import { num, pct, type Rec } from "./common";

export const SWITCH_KEY = "block2.whole_community_unelectrified";

export interface ServedLookup {
  name: string;
  edits: Record<string, string>;
  this_run: boolean;
  run_id: string | null;
  params: { assumptions?: Record<string, unknown> } & Record<string, unknown>;
}

/** The line's words for a run's served rule, the sensitivity run found (if any) and that
 * run's headline under the lens on screen. */
export function servedLine(rule: ServedRule, lookup: ServedLookup | null, head: Rec | null): string {
  const n = rule.served_by_mapped_line;
  const homes = rule.homesteads_with_a_served_building;
  const evidence = Object.entries(rule.evidence ?? {})
    .filter(([tier, k]) => tier !== "osm_line" && k > 0)
    .reduce((a, [, k]) => a + k, 0);
  const also =
    evidence > 0
      ? ` ${fmt(evidence, 0)} more lit buildings have a predicted power line or settlement atlas record nearby. They remain eligible to connect.`
      : "";
  if (n === 0)
    return `No building is lit with a mapped line within the drop distance, so excluding the served buildings changes nothing here: the line is the headline.${also}`;
  const what = `${fmt(n, 0)} buildings lit with a mapped line within the drop distance, ${fmt(homes, 0)} homesteads with them`;
  if (!rule.unelectrified || lookup?.this_run) return `This run excludes them: ${what}.${also}`;
  const t = num(head, "tariff_usd_kwh");
  // the grant per connection; a run computed before it, its tariff shortfall, labelled
  const pc = perConnection(head);
  const s = headlineFigure(pc);
  const what2 = pc.beforeGrant ? `${SHORTFALL_LABEL}, ` : "a grant of ";
  const share = num(head, "connection_share_p50");
  if (lookup?.run_id && t !== null)
    return `With them excluded (${what}): USD ${t.toFixed(3)}/kWh, ${s === null ? "no grant figure" : `${what2}USD ${fmt(s, 0)} per connection`}${share === null ? "" : `, ${pct(share, 1)} connecting`}.${also}`;
  if (lookup?.run_id) return `With them excluded (${what}): that run has no headline under this lens.${also}`;
  return `Excluding them (${what}) is a run of its own; it hasn't been run.${also}`;
}

export function ServedLineView({
  rule,
  lookup,
  head,
  onRun,
  onOpen,
}: {
  rule: ServedRule | undefined;
  lookup: ServedLookup | null;
  head: Rec | null;
  onRun?: () => void;
  onOpen?: (runId: string) => void;
}) {
  if (!rule) return null;
  const n = rule.served_by_mapped_line;
  const canRun = n > 0 && rule.unelectrified && !lookup?.this_run && !lookup?.run_id && onRun;
  const other = n > 0 && rule.unelectrified && lookup?.run_id && !lookup.this_run ? lookup.run_id : null;
  return (
    <Block
      title="Served buildings excluded, a sensitivity"
      how="By default the whole community is treated as unelectrified: every homestead and facility is a potential customer, and the served evidence stays on the context page as a warning. This line is the verdict with the served buildings excluded, which is 'Treat the whole community as unelectrified' switched off in the Assumptions drawer: a building lit in HREA with an OSM-mapped line within the drop distance is served, with its homestead. A gridfinder line (an estimate) alone or a DRE Atlas record never excludes a building."
    >
      <p className="note" data-testid="served-line">
        {servedLine(rule, lookup, head)}
      </p>
      {canRun && (
        <button onClick={onRun} data-testid="served-run">
          Add it to the run, the served buildings excluded
        </button>
      )}
      {other && onOpen && (
        <button onClick={() => onOpen(other)} data-testid="served-open">
          Open that run
        </button>
      )}
    </Block>
  );
}
