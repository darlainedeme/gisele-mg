// The example village's planner steps as the pages read them: the quick sizing's outputs, and
// MicroGridsPy's re-cost of the verdict's point beside them.
import { RUN, ofRun } from "./example";

type Rec = Record<string, unknown>;
const step = (name: string) => ofRun<Rec>(`/blocks/${name}@planner`);
const costed = (n: number) => ofRun<Rec>(`/blocks/block6_mgpy@planner/file/verdict_block${n}.json`);

export const SWAP: Record<string, unknown> = {
  run_id: RUN,
  status: ofRun(""),
  block3: ofRun("/blocks/block3"),
  block6: step("block6"),
  block6_preview: step("block6_preview"),
  block8: step("block8"),
  block9: step("block9"),
  affordability: step("affordability"),
  block6_mgpy: step("block6_mgpy"),
  annual: ofRun("/blocks/block9@planner/table/annual"),
  costed: { block6: costed(6), block8: costed(8), block9: costed(9) },
  costed_annual: ofRun("/blocks/block6_mgpy@planner/table/verdict_block9_annual"),
};
