// A tab that reads its own data (the atlas panel, what is seen and said, the twin's edits) hands
// the figures its finding sentence needs to the block at the top of the tab, so the sentence fills
// from that same read, never a second request. The figures count only on the tab
// that gave them.

import { createContext, useContext, useEffect } from "react";
import type { Values } from "./narrative";

export type NarrativeExtra = { scope: string; values: Values };
export type ExtraSetter = (scope: string, values: Values | null) => void;

export const NarrativeExtraContext = createContext<ExtraSetter>(() => undefined);

/** The next state for a tab's figures: a tab's values replace any other's; a tab clearing its
 * own leaves another tab's alone. */
export function nextExtra(current: NarrativeExtra | null, scope: string, values: Values | null): NarrativeExtra | null {
  if (values) return { scope, values };
  return current?.scope === scope ? null : current;
}

/** The figures a tab adds, merged over the run's own, on that tab only. */
export function withExtra(values: Values, extra: NarrativeExtra | null, scope: string): Values {
  return extra && extra.scope === scope ? { ...values, ...extra.values } : values;
}

/** Give the finding sentence of the tab at `scope` ("page/tab") these figures, or none yet. */
export function useNarrativeExtra(scope: string, values: Values | null): void {
  const set = useContext(NarrativeExtraContext);
  const key = values ? JSON.stringify(values) : "";
  useEffect(() => {
    set(scope, values);
    return () => set(scope, null);
    // the values are compared by content, so a new object with the same figures sets nothing
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope, key, set]);
}
