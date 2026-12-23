import type { Study } from "./study";
import type { FieldPlan, RiskRegister } from "./types";

interface Evidence {
  risks?: RiskRegister;
  fieldPlan?: FieldPlan;
}

// These endpoints still assemble results on request. Summary only reuses a result already viewed in
// this session until saved run outputs are supplied.
const viewed = new Map<string, Evidence>();

export function evidenceKey(study: Study): string | null {
  if (!study.runId || !study.status || study.status.run.status === "running") return null;
  return JSON.stringify([study.runId, study.lens, study.status.blocks.map(b =>
    [b.block, b.status, b.output_sha256, b.finished_at])]);
}

export function rememberSummaryEvidence(key: string | null, evidence: Evidence): void {
  if (key) viewed.set(key, { ...viewed.get(key), ...evidence });
}

export function summaryEvidence(study: Study): Evidence {
  const key = evidenceKey(study);
  return key ? viewed.get(key) ?? {} : {};
}
