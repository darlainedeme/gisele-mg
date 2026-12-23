// A site cut in two by a river. Block 7's routing step counts how water divides the buildings that
// could connect: the router adds no crossing of its own, so a far bank with no mapped road or path
// across is routed nowhere. When the side the network serves holds under 90% of them, the Site,
// Network and Summary pages say so in one line, with the side and the counts. The pages draw
// <RiverSplitBanner study={study} />; it draws nothing for a site the river does not split, or a
// run from before the count.

import type { ReactNode } from "react";
import type { Study } from "../study";
import { fmt } from "./Num";
import { Callout } from "./ui";

/** Block 7's `river_split`, from its routing step (gisele.core.block7.split). */
export interface RiverSplit {
  buildings: number; // the buildings that could connect, the ones the routing saw
  served_side_buildings: number; // of which on the power house's side of the water
  cut_by_water: number; // of which cut off by water with no crossing in the graph
  served_side: string | null; // "east", "north-east" and so on, from the far side
  split: boolean; // the served side holds under 90% of the buildings
}

/** The banner's sentence, or null when the river does not split the site. */
export function riverSplitSentence(s: RiverSplit | null | undefined): string | null {
  if (!s?.split || !s.served_side) return null;
  const served = fmt(s.served_side_buildings, 0);
  return `A river splits this site. The network serves the ${s.served_side} side, ${served} of ${fmt(s.buildings, 0)} buildings.`;
}

/** Block 7's count, where the run has one. */
export function riverSplitOf(b7: unknown): RiverSplit | null {
  const s = (b7 as { river_split?: RiverSplit | null } | null | undefined)?.river_split;
  return s ?? null;
}

export function RiverSplitBanner({ study }: { study: Pick<Study, "blocks"> }): ReactNode {
  const text = riverSplitSentence(riverSplitOf(study.blocks.block7));
  return text ? <Callout kind="warn">{text}</Callout> : null;
}
