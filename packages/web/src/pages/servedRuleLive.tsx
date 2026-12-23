// The served rule's sensitivity line with its data: the lookup of the run with the served buildings
// excluded, by its key, and that run's headline under the lens on screen. The words and the view
// are in servedRule.tsx, tested without the browser.

import { useEffect, useState } from "react";
import { api } from "../api";
import type { Study } from "../study";
import type { ServedRule } from "../types";
import type { Rec } from "./common";
import { SWITCH_KEY, ServedLineView, type ServedLookup } from "./servedRule";

export function ServedSensitivityLine({ study, rule }: { study: Study; rule: ServedRule | undefined }) {
  const [lookup, setLookup] = useState<ServedLookup | null>(null);
  const [head, setHead] = useState<Rec | null>(null);
  const runId = study.runId;
  const lens = study.lens;
  const wanted = !!rule && rule.served_by_mapped_line > 0 && rule.unelectrified;
  useEffect(() => {
    setLookup(null);
    if (!runId || !wanted) return;
    let live = true;
    api
      .sensitivity(runId, "served_excluded")
      .then((x) => live && setLookup(x))
      .catch(() => live && setLookup(null));
    return () => {
      live = false;
    };
  }, [runId, wanted]);
  useEffect(() => {
    setHead(null);
    const other = lookup?.run_id;
    if (!other || lookup?.this_run) return;
    let live = true;
    api
      .block(other, `affordability@${lens}`)
      .then((x) => live && setHead((((x ?? {}) as Rec).least_subsidy ?? null) as Rec | null))
      .catch(() => live && setHead(null));
    return () => {
      live = false;
    };
  }, [lookup, lens]);
  return (
    <ServedLineView
      rule={rule}
      lookup={lookup}
      head={head}
      onRun={
        study.site
          ? () =>
              // held for the top bar's one run
              study.stage({
                id: "business.served_excluded",
                label: "The served buildings excluded",
                page: "business",
                keys: [SWITCH_KEY],
                apply: (p) => ({ assumptions: { ...((p.assumptions ?? {}) as Record<string, unknown>), [SWITCH_KEY]: "off" } }),
              })
          : undefined
      }
      onOpen={(id) => {
        window.location.hash = `#/business/${id}`;
      }}
    />
  );
}
