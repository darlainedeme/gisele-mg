// The tariff each page and map is drawn at: every map and figure names the lens and the tariff it
// is drawn at, and the reader can switch them. The tariffs are the run's own, read from its stored
// outputs: the offer (block 3's), and the verdict's point (the loop's fixed point, where price and
// uptake meet, or the smallest subsidy's or the least gap's tariff when they never meet). A map at
// another tariff needs each building's result there, and the run holds those at the offer only, but
// for the network's cuts at the fixed point: the switch offers what the run holds, and draws the
// rest disabled with the reason. A map opens at its page's tariff, so the top bar's chip and the
// map's agree until the reader switches.

import { useMemo, useState, type ReactNode } from "react";
import { fmt } from "./components/Num";
import type { MainPage } from "./pagedefs";
import { num, str, type Rec } from "./pages/common";
import type { Study } from "./study";
import type { Lens } from "./types";

export type TariffKind = "offer" | "affordable" | "verdict";

/** One tariff a page or a map is drawn at. */
export interface Drawn {
  kind: TariffKind;
  tariff: number | null;
  words: string; // "the offer tariff", "the cost-covering tariff"
}

/** A page whose figures are drawn at more than one tariff, each naming its own. */
export interface Several {
  kind: "several";
  words: string;
  why: string;
}

// the verdict's point in words, by the loop's kind of point: plain names, the same on every page's
// chip, its hover and the map's switch (the loop's "fixed point", where price and uptake meet, is
// the tariff that covers the cost)
export const COST_COVERING = "the cost-covering tariff";
export const OFFER = "the offer tariff";
const VERDICT_WORDS: Record<string, string> = {
  fixed_point: COST_COVERING,
  least_subsidy: "the least-subsidy tariff",
  least_gap: "the least-gap tariff",
  offer: OFFER,
};

/** The run's offer, block 3's: the tariff its demand and its first design are drawn at. */
export function offerDrawn(study: Study): Drawn | null {
  const t = num(study.blocks.block3, "offer", "tariff_usd_per_kwh");
  return t === null ? null : { kind: "offer", tariff: t, words: OFFER };
}

/** The verdict's point under the lens shown: the loop's tariff and what kind it is. */
export function verdictDrawn(study: Study): Drawn | null {
  const aff = study.blocks.affordability as Rec | undefined;
  const t = num(aff, "verdict_supply", "tariff_usd_kwh");
  if (t === null) return null;
  const kind = str(aff, "verdict_supply", "kind") ?? "";
  return { kind: "verdict", tariff: t, words: VERDICT_WORDS[kind] ?? "the business model's tariff" };
}

/** What the figures of a page's tab are drawn at: one tariff, several each named where it
 * is shown, or none where no figure on the page depends on a tariff. The supply and costs
 * are the offer's until MicroGridsPy's sizing of the verdict's point is swapped in, then
 * the verdict's. */
export function pageTariff(study: Study, page: MainPage, tab = ""): Drawn | Several | null {
  switch (page) {
    case "demand":
    case "productive":
    case "network":
    case "model3d": // the design drawn flat, at the offer
      return offerDrawn(study);
    case "supply":
    case "costs":
      return study.swapped ? (verdictDrawn(study) ?? offerDrawn(study)) : offerDrawn(study);
    case "summary":
      // short, so the top bar keeps one row beside a long study name
      return { kind: "several", words: "named in each answer", why: "each answer names its tariff: connections and support at the affordable tariff; the saved design for costs and system sizes" };
    case "business":
      if (tab === "the-verdict") {
        // the two columns by their plain names the chip's
        // short form, as for one tariff (chipText), so the top bar keeps one row beside a long
        // study name; the hover gives the full names, one per column
        const other = verdictDrawn(study)?.words ?? COST_COVERING;
        const short = other.replace(/^the /, "").replace(/ tariff$/, "");
        return {
          kind: "several",
          words: `affordable, ${short}`,
          why: `the affordable tariff and ${other}, one per column: the two by three, on both lenses, each naming its tariff`,
        };
      }
      // Bankability's two columns, each naming its tariff (docs/bankability-spec.md)
      if (tab === "bankability")
        return {
          kind: "several",
          words: "affordable, cost-covering",
          why: "the affordable tariff, and the cost-covering tariff where the run stores its design there, one per column, each naming its tariff",
        };
      if (tab === "tariff-and-uptake")
        return {
          kind: "several",
          words: "every tariff, along the curves",
          why: "the curves run across the tariffs, with the offer tariff, the affordable tariff and the cost-covering tariff marked on them",
        };
      return verdictDrawn(study);
    case "report":
      return { kind: "several", words: "named on each figure", why: "each of the report's figures names the tariff it is drawn at" };
    case "portfolio":
      return {
        kind: "several",
        words: "each site's affordable tariff",
        why: "every site of the batch on one basis, at its own affordable tariff",
      };
    default:
      return null;
  }
}

/** "the offer tariff, USD 0.104/kWh". */
export function tariffText(d: Drawn): string {
  return `${d.words}, USD ${d.tariff === null ? "–" : fmt(d.tariff, 3)}/kWh`;
}

/** The chip's short form, under its label "Tariff shown": the name without "the" and "tariff"
 * ("cost-covering, USD 0.592/kWh"), as the map's switch names them; the hover keeps the full
 * name. The top bar is 32 px narrower over a full-screen map, and the full names wrapped it to a
 * second row there, which stayed open under the pointer and covered the map's Exit button. */
export function chipText(d: Drawn): string {
  return `${d.words.replace(/^the /, "").replace(/ tariff$/, "")}, USD ${d.tariff === null ? "–" : fmt(d.tariff, 3)}/kWh`;
}

/** The top bar's chip: the tariff the tab on screen is drawn at, and nothing on a page where no
 * figure depends on one. */
export function TariffChip({ study, page, tab }: { study: Study; page: MainPage; tab: string }) {
  if (!study.runId) return null;
  const d = pageTariff(study, page, tab);
  if (d === null) return null;
  const text = d.kind === "several" ? d.words : chipText(d);
  const why =
    d.kind === "several"
      ? d.why
      : `this page's figures are drawn at ${tariffText(d)}${d.words === COST_COVERING ? ", the price that covers the cost of the system serving everyone who connects at that price" : ""}`;
  return (
    <span className="chip tariffchip" data-testid="tariff-shown" title={why}>
      Tariff shown: <b>{text}</b>
    </span>
  );
}

const SWITCH: { kind: TariffKind; label: string }[] = [
  { kind: "offer", label: "offer" },
  { kind: "affordable", label: "affordable" },
  { kind: "verdict", label: "cost-covering" },
];

const NOT_HELD =
  "The run holds each building's result at the offer only: a map at this tariff needs them there, which is not built";

/** The map's "Drawn at" chip: the tariff and the lens the map is drawn at, and the switch
 * between the tariffs whose layers the run holds; the others are drawn disabled, each with
 * its reason. A map that reads a step both lenses share says so. */
export function DrawnAt({
  drawn,
  lens,
  held,
  why = {},
  onSwitch,
}: {
  drawn: Drawn;
  lens: Lens | null; // null: the map reads a step both lenses share
  held: TariffKind[];
  why?: Partial<Record<TariffKind, string>>; // a disabled tariff's reason, where not NOT_HELD
  onSwitch?: (k: TariffKind) => void;
}): ReactNode {
  return (
    <span className="chip drawnat" data-testid="drawn-at" data-tariff={drawn.kind}>
      <span>
        Drawn at {drawn.kind === "offer" ? OFFER : drawn.words},{" "}
        <b>USD {drawn.tariff === null ? "–" : fmt(drawn.tariff, 3)}/kWh</b>
        {lens ? `, the ${lens}'s lens` : ", on both lenses"}
      </span>
      <span className="seg" role="group" aria-label="Draw the map at">
        {SWITCH.map(({ kind, label }) => {
          const ok = held.includes(kind);
          return (
            <button
              key={kind}
              type="button"
              className={kind === drawn.kind ? "on" : ""}
              disabled={!ok}
              aria-pressed={kind === drawn.kind}
              title={ok ? `draw the map at the ${label} tariff` : (why[kind] ?? NOT_HELD)}
              onClick={() => ok && onSwitch?.(kind)}
            >
              {label}
            </button>
          );
        })}
      </span>
    </span>
  );
}

/** A map of the design at the offer with the loop's cuts at the fixed point (the Network
 * and Business pages): it opens at its page's tariff, and its switch draws the cuts where
 * the run holds them. `cuts` is the reader's choice, null until they make one. */
export function useCutsDrawn(study: Study, page: MainPage): { cuts: boolean; setCuts: (on: boolean) => void; chip: ReactNode } {
  const [choice, setCuts] = useState<boolean | null>(null);
  const offer = offerDrawn(study);
  const verdict = verdictDrawn(study);
  const held = Boolean(study.layers["affordability/pruned"]) && verdict !== null;
  const opens = pageTariff(study, page);
  const cuts = held && (choice ?? (opens !== null && opens.kind === "verdict"));
  const drawn = cuts ? verdict : offer;
  // why the fixed point is not on the switch, where it is not
  const notHeld =
    verdict === null
      ? "The affordability loop has no point on this lens yet"
      : verdict.words !== COST_COVERING
        ? "No price covers the cost on this lens, so there is no cost-covering tariff to draw"
        : "The loop cuts nothing at the cost-covering tariff on this lens";
  // one chip while what it says holds, so the page's map is set again only when it changes
  const kind = drawn?.kind;
  const tariff = drawn?.tariff;
  const words = drawn?.words;
  const chip = useMemo(
    () =>
      kind && words !== undefined && tariff !== undefined ? (
        <DrawnAt
          drawn={{ kind, tariff, words }}
          lens={study.lens}
          held={held ? ["offer", "verdict"] : ["offer"]}
          why={held ? {} : { verdict: notHeld }}
          onSwitch={(k) => setCuts(k === "verdict")}
        />
      ) : null,
    [kind, tariff, words, study.lens, held, notHeld],
  );
  return { cuts, setCuts, chip };
}
