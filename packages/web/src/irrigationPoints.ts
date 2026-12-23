// They show on their own line, read from block 4's `irrigation_points`; a run without one shows
// nothing.

/** "369 irrigation points on field-edge buildings, not counted as connections.", or null. */
export function irrigationPointsLine(block4: unknown): string | null {
  const p = (block4 as { irrigation_points?: { points?: unknown; label?: unknown } } | null | undefined)?.irrigation_points;
  if (!p || typeof p.points !== "number" || p.points <= 0) return null;
  const label = typeof p.label === "string" ? p.label : `${p.points} irrigation points on field-edge buildings`;
  return `${label}, not counted as connections: their meters are in the network, the costs and the load.`;
}
