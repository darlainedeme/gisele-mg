// The served rule's sensitivity line on the business page.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { ServedRule } from "../types";
import { ServedLineView, servedLine, type ServedLookup } from "./servedRule";

const rule = (over: Partial<ServedRule>): ServedRule => ({
  unelectrified: true,
  label: "Treat the whole community as unelectrified",
  excluded: 0,
  excluded_households: 0,
  served_by_mapped_line: 12,
  homesteads_with_a_served_building: 9,
  evidence: { osm_line: 12, gridfinder_line: 141, dre_minigrid: 0 },
  sensitivity: "served_excluded",
  problems: [],
  ...over,
});
const lookup = (over: Partial<ServedLookup>): ServedLookup => ({
  name: "served_excluded",
  edits: { "block2.whole_community_unelectrified": "off" },
  this_run: false,
  run_id: null,
  params: {},
  ...over,
});

describe("the served buildings' sensitivity line", () => {
  it("says the line is the headline where no mapped line reaches a lit building", () => {
    const text = servedLine(rule({ served_by_mapped_line: 0, homesteads_with_a_served_building: 0 }), null, null);
    expect(text).toContain("changes nothing here");
    expect(text).toContain("141 more lit buildings have a predicted power line or settlement atlas record nearby");
  });

  it("offers the run when it hasn't been run, and reads it when it has", () => {
    const onRun = vi.fn();
    const out = renderToStaticMarkup(<ServedLineView rule={rule({})} lookup={lookup({})} head={null} onRun={onRun} />);
    expect(out).toContain("hasn&#x27;t been run");
    expect(out).toContain('data-testid="served-run"');
    const found = servedLine(
      rule({}),
      lookup({ run_id: "r_2" }),
      { tariff_usd_kwh: 0.1561, subsidy_pv_per_connection_usd: 3212.4, connection_share_p50: 0.52 },
    );
    // the head stored before the grant is read on its shortfall, under its label
    expect(found).toContain("USD 0.156/kWh, the present value of the tariff shortfall on billed sales, USD 3212 per connection, 52% connecting");
    expect(found).toContain("12 buildings lit with a mapped line within the drop distance, 9 homesteads with them");
  });

  it("says when the run on screen already excludes them, and stays out on old runs", () => {
    expect(servedLine(rule({ unelectrified: false, excluded: 20 }), null, null)).toContain("This run excludes them");
    expect(renderToStaticMarkup(<ServedLineView rule={undefined} lookup={null} head={null} />)).toBe("");
  });
});
