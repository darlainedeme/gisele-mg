// Supply's Sizes: the one note of block 6's a reader needs. Block 6 writes it when the site has a
// health facility. Since In full is a working note, the notes list is out of a reader's sight, so
// this caveat shows on Sizes, in a reader's words, with working notes on or off (moved before it
// was removed).

import { Callout } from "../components/ui";

// block 6's own words, which it writes whenever the site has a health facility
// (packages/core/src/gisele/core/block6/supply.py, STABILITY_NOTE)
const BLOCK6_NOTE = "Energy-only sizing is a pre-feasibility approximation for a system with critical loads";

/** Whether block 6's notes carry the critical-loads caveat. */
export function hasCriticalLoadsNote(notes: readonly unknown[]): boolean {
  return notes.some((n) => typeof n === "string" && n.includes(BLOCK6_NOTE));
}

/** The caveat, in a reader's words, when block 6 wrote it; nothing otherwise. */
export function CriticalLoadsCaveat({ notes }: { notes: readonly unknown[] }) {
  if (!hasCriticalLoadsNote(notes)) return null;
  return (
    <Callout>
      <b>The site has a health facility.</b> These sizes balance energy over the year and nothing more. For a system with critical loads
      that is a first approximation: sizing that also keeps the supply stable is in Caminiti et al., SETA 2025.
    </Callout>
  );
}
