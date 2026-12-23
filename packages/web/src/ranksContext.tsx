// Where "Where this place sits" goes. By default it follows the sub-page's content, and the panel
// scrolls to it. A sub-page that holds a scroll box places it at the box's end, as Around the
// site's own last line sits, and a sub-page in parts places it in the part it talks about: those
// sub-pages read it from here.

import { createContext, useContext } from "react";
import { RankBlock } from "./components/RankBlock";
import type { RanksResponse } from "./ranks";

export const RanksContext = createContext<{ ranks: RanksResponse | null; scope: string; country?: string | null }>({ ranks: null, scope: "" });

/** The sub-pages that place the block themselves; App draws it after the content elsewhere. */
export const RANKS_PLACED_BY_PAGE = new Set(["context/served-today", "context/around-the-site", "context/the-grid", "resource/wind"]);

/** The block, where a sub-page places it. */
export function RanksHere() {
  const { ranks, scope, country } = useContext(RanksContext);
  return <RankBlock ranks={ranks} scope={scope} country={country} />;
}
