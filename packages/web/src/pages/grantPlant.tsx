// Which plant the grant is costed on. The headline grant is read at the affordable tariff on block
// 6's plant sized again there, for everyone who connects at that price. Supply's sizes are the
// sizing at the business model's tariff, for the fewer who connect there. The two plants are both
// the run's own; this line says which is which, read from the run, never typed in.

import { fmt, fmtGrouped } from "../components/Num";
import { perConnection } from "../grant";
import { at, num, str } from "./common";

/** How the line names the sizes on the page: the sizing that made them, and the tariff they are
 * sized at, as the page's lead sentence names both. */
export type ShownSizing = { sizing: string; tariff: string };

const SIZING_WORDS: Record<string, string> = {
  steps: "the detailed sizing",
  once: "the detailed sizing",
  first: "a first estimate",
};

/** The sizing's words for a kind of sizing (`supplySelected.sizingKind`). */
export const sizingWords = (kind: string | null): string => SIZING_WORDS[kind ?? ""] ?? "the detailed sizing";

const count = (v: number) => (Number.isInteger(v) ? fmtGrouped(v) : `about ${fmtGrouped(v)}`);
const whole = (v: number) => fmt(Math.round(v), 0);
const tenth = (v: number) => (Number.isFinite(v) ? v.toFixed(1) : "–");

/** The two sentences, or null where the run has no affordable point or the two plants are one.
 *  `aff` is the loop's own affordability output, before the detailed sizing's swap (it keeps the
 *  affordable point); `shown` is the supply whose sizes the page shows. */
export function grantPlantLine(aff: unknown, shown: unknown, words: ShownSizing): string | null {
  const conn = num(aff, "at_affordable", "connections_year5");
  const pv = num(aff, "at_affordable", "supply", "pv_kwp");
  const battery = num(aff, "at_affordable", "supply", "battery_kwh");
  const genset = num(aff, "at_affordable", "supply", "genset_kw");
  if (conn === null || pv === null || battery === null || genset === null) return null;
  // a run from before the grant headline has no grant to cost: its point heads the shortfall
  if (perConnection(at(aff, "at_affordable")).beforeGrant) return null;
  // the connections at the point the page's sizes are drawn at: the verdict's kind of point
  const kind = str(aff, "verdict_supply", "kind") ?? str(aff, "status");
  const shownConn = kind ? num(aff, kind, "connections_year5") : null;
  const same =
    shownConn !== null &&
    count(shownConn) === count(conn) &&
    whole(num(shown, "sizes", "pv_kwp") ?? NaN) === whole(pv) &&
    whole(num(shown, "sizes", "battery_kwh_usable") ?? NaN) === whole(battery) &&
    tenth(num(shown, "sizes", "genset_kw") ?? NaN) === tenth(genset);
  if (same) return null;
  const gen = genset > 0 ? `${tenth(genset)} kW generator` : "no generator";
  return (
    `The grant is costed on the plant sized at the affordable tariff for ${count(conn)} connections: ` +
    `${whole(pv)} kWp solar, ${whole(battery)} kWh battery, ${gen}. ` +
    `The sizes shown here are ${words.sizing} at ${words.tariff}${shownConn !== null ? `, ${count(shownConn)} connections` : ""}.`
  );
}

/** The line's hover: why there are two plants, and that both are the run's own. */
export const GRANT_PLANT_WHY =
  "The grant is read at the affordable tariff, so it is costed on a plant sized again for everyone who connects at that price. " +
  "The sizes on this page are sized at the business model's tariff, where fewer connect and each uses less. " +
  "Both plants are this run's own.";

/** The line under Supply's prices: the grant's plant against the sizes the page shows. */
export function GrantPlant({ aff, shown, words }: { aff: unknown; shown: unknown; words: ShownSizing }) {
  const line = grantPlantLine(aff, shown, words);
  return line ? (
    <p className="note" data-testid="grant-plant" title={GRANT_PLANT_WHY}>
      {line}
    </p>
  ) : null;
}

// the business model's tariff by the loop's kind of point, as the pages name it
const POINT_TARIFF: Record<string, string> = {
  fixed_point: "the cost-covering tariff",
  least_subsidy: "the least-subsidy tariff",
  least_gap: "the least-gap tariff",
};
const VIEW_NAME: Record<string, string> = { planner: "Planner", investor: "Investor" };

type SummaryView = { lens: string; aff: unknown; shown: unknown; detailed: boolean };

/** One view's two sentences, in the words the view's own sizing and tariff take. */
function viewLine(v: SummaryView): string | null {
  const kind = str(v.aff, "verdict_supply", "kind") ?? str(v.aff, "status") ?? "";
  return grantPlantLine(v.aff, v.shown, {
    sizing: v.detailed ? sizingWords("steps") : sizingWords("first"),
    tariff: POINT_TARIFF[kind] ?? "the business model's tariff",
  });
}

/** Summary's compact line under each view's system: the grant's plant in two short lines of the
 * view's column, its full two sentences on the hover; null where the full line is left out. The
 * count is the connections card's own figure above it, at the same affordable tariff. */
export function summaryPlantShort(v: SummaryView): { text: string; why: string } | null {
  const full = viewLine(v);
  if (!full) return null;
  const pv = num(v.aff, "at_affordable", "supply", "pv_kwp")!;
  const battery = num(v.aff, "at_affordable", "supply", "battery_kwh")!;
  const genset = num(v.aff, "at_affordable", "supply", "genset_kw")!;
  const gen = genset > 0 ? `${tenth(genset)} kW` : "no generator";
  return {
    text: `Grant's plant: ${whole(pv)} kWp, ${whole(battery)} kWh, ${gen}.`,
    why: full,
  };
}

/** Summary's hover beside the grant: each view's line, named by its view. Summary has no line
 * to spare at 1440, so the card says in a few words which plant the grant is costed on, and the
 * two sentences for each view sit on its hover. */
export function summaryPlantLines(views: SummaryView[]): string | null {
  const lines = views.flatMap(v => {
    const line = viewLine(v);
    return line ? [views.length > 1 ? `${VIEW_NAME[v.lens] ?? v.lens}: ${line}` : line] : [];
  });
  return lines.length ? lines.join(" ") : null;
}
