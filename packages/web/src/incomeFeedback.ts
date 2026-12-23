import type { RunParams } from "./types";

export function incomeEnabled(params?: Partial<RunParams>): boolean {
  const raw = params?.assumptions?.["ws03.productive_income_feedback"];
  return raw === true || (typeof raw === "object" && raw !== null && "value" in raw && raw.value === true);
}

/** Select only this run's second pass, so turning feedback off never retains an old pass. */
export function incomeBlocks(
  blocks: Record<string, unknown>, params: Partial<RunParams> | undefined,
  current: (name: string) => boolean,
): Record<string, unknown> {
  if (!incomeEnabled(params)) return blocks;
  const out = { ...blocks };
  if (out.block3_income && current("block3_income")) out.block3 = out.block3_income;
  if (out.block4_income && current("block4_income")) out.block4 = out.block4_income;
  return out;
}
