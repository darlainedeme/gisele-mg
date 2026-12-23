// Where a study page carries the Relative Wealth Index's credit: once on every page from Demand
// onward, when the study's wealth score reads the index. A site that fell back to the roof-area
// rank has none, Business model's included: its consumption levels are then the national survey's,
// read at those ranks. App draws the line after the sub-page's content; a sub-page in PLACED places
// its own beside the figure it credits (Demand's Baseline, beside the Wealth score).

import { PAGE_DEF, type MainPage } from "./pagedefs";
import type { Blocks } from "./types";

/** The sub-pages that place the credit themselves; App draws it after the content elsewhere. */
export const RWI_CREDIT_PLACED_BY_PAGE = new Set(["demand/baseline"]);

const FROM = PAGE_DEF.demand.n ?? 0;

/** Whether the study's wealth score reads the index. */
export function wealthReadsIndex(blocks: Blocks | null | undefined): boolean {
  const demand = blocks?.block3 ?? blocks?.block3_income;
  return demand?.wealth?.source === "rwi";
}

/** Whether App draws the credit after this sub-page's content. */
export function studyPageCredits(page: MainPage, tab: string, blocks: Blocks | null | undefined): boolean {
  const n = PAGE_DEF[page]?.n;
  if (n === null || n === undefined || n < FROM) return false;
  if (RWI_CREDIT_PLACED_BY_PAGE.has(`${page}/${tab}`)) return false;
  return wealthReadsIndex(blocks);
}
