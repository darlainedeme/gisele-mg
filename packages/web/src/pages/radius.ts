// The pin's circle: its radius goes up to 5 km, and above 1.5 km a note says what a circle that
// size means for the design. Block 0 accepts up to 80 km2, so a 5 km circle (78.5 km2) runs; the
// warning above 5 km2 still shows on the site card.

export const RADIUS_MIN_M = 100;
export const RADIUS_MAX_M = 5000;
export const RADIUS_STEP_M = 50;
export const RADIUS_NOTE_ABOVE_M = 1500;
export const RADIUS_NOTE =
  "A circle this size may cover several settlements, and the tool designs one network across all of them.";

/** The note under the radius slider, or null at 1.5 km and below. */
export function radiusNote(radiusM: number): string | null {
  return radiusM > RADIUS_NOTE_ABOVE_M ? RADIUS_NOTE : null;
}
