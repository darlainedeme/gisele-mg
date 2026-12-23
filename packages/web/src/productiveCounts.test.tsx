// The productive users by type are the list the run sizes: with productive use
// v2 sized in, block 4's stored by-type counts are its own from before the wiring, new
// micro-entrepreneurs included, which the run no longer sizes.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { LEVER2_NOTE, LEVER2_SCENARIO, lever2Line, lever2Share, productiveStory, seasonsOn, usersByType, v2Sized } from "./narratives";
import { ofRun } from "./fixtures/example";
import type { Rec } from "./pages/common";

// the example's step with the population-based count off, so v2's list is the one sized
const stored4 = ofRun<Rec>("/blocks/block4");
const b4: Rec = {
  ...stored4,
  parameters: { ...(stored4.parameters as Rec), population_productive: { value: false }, household_entrepreneurs: { value: false }, productive_seasonality: { value: false } },
};
const LISTED = (b4.loads as Rec[]).length;
const COUNTED = Math.round(Object.values(b4.users_by_type as Record<string, number>).reduce((a, v) => a + v, 0));

const total = (x: Record<string, number>) => Object.values(x).reduce((a, v) => a + v, 0);

describe("productive users by type", () => {
  it("count the list the run sizes when v2 is sized in, not the counts by type", () => {
    expect(v2Sized(b4)).toBe(true);
    // the stored counts include modelled new entrepreneurs, which the list doesn't
    expect(COUNTED).toBeGreaterThan(LISTED);
    const byType = usersByType(b4);
    expect(total(byType)).toBe(LISTED);
    expect(byType.new_entrepreneurs).toBeUndefined();
    const story = renderToStaticMarkup(<>{productiveStory(b4)}</>);
    expect(story).toContain(`<b>${LISTED} productive users by year 5</b>`);
    expect(story).toContain("candidates in the strong band");
    expect(story).not.toContain("new micro-businesses");
    // a run stored before the harvest seasons, or with them off, says nothing of them
    expect(seasonsOn(b4)).toBe(false);
    expect(story).not.toContain("harvest");
  });

  it("say the processing loads follow the harvest when the seasons are on", () => {
    const on = { ...b4, parameters: { ...(b4.parameters as Rec), productive_seasonality: { value: true } } };
    expect(seasonsOn(on)).toBe(true);
    expect(renderToStaticMarkup(<>{productiveStory(on)}</>)).toContain("follows the harvest months of FEWS NET");
  });

  it("keep block 4's own counts, its new micro-entrepreneurs included, when v2 is off", () => {
    const off = { ...b4, parameters: { ...(b4.parameters as Rec), productive_v2: { value: "off" } } };
    expect(v2Sized(off)).toBe(false);
    expect(usersByType(off)).toEqual(b4.users_by_type);
    expect(renderToStaticMarkup(<>{productiveStory(off)}</>)).toContain(`<b>${COUNTED} productive users by year 5</b>`);
  });

  it("give lever 2's share a line only with the switch on or a share entered", () => {
    const params = b4.parameters as Rec;
    const withShare = (on: boolean, share: Rec) => ({
      ...b4,
      scenario: "central",
      parameters: { ...params, household_entrepreneurs: { value: on }, "central.lever2_share": share },
    });
    // the switch off and the default share: nothing to say
    const off = withShare(false, { value: 0, tag: "default" });
    expect(lever2Share(off)).toEqual({ value: 0, entered: false });
    expect(lever2Line(off)).toBeNull();
    // on at the default: the named default scenario, and no new micro-businesses in the story
    const on = withShare(true, { value: 0, tag: "default" });
    expect(lever2Line(on)).toBe(`Household entrepreneurs: ${LEVER2_SCENARIO}`);
    expect(LEVER2_SCENARIO).toBe("No additional businesses: 0% of connected households start a small business by year 5.");
    expect(renderToStaticMarkup(<>{productiveStory(on)}</>)).not.toContain("new micro-businesses");
    // a share the user entered: theirs, with the note, wherever it shows
    const entered = withShare(true, { value: 0.05, tag: "user" });
    expect(lever2Share(entered)).toEqual({ value: 0.05, entered: true });
    expect(lever2Line(entered)).toBe(
      `5% of connected households start a small business by year 5, entered by the user. ${LEVER2_NOTE}`,
    );
    expect(LEVER2_NOTE).toBe("No study at rural mini-grid sites yet supports a positive share; this figure is the user's own.");
    expect(renderToStaticMarkup(<>{productiveStory(entered)}</>)).toContain("New micro-businesses started by connected households");
    // entered with the switch off: the share is still the user's and says so
    expect(lever2Line(withShare(false, { value: 0.05, tag: "user" }))).toContain(LEVER2_NOTE);
    // a run stored before the decision, on with its bundle's preset 5%: said as the preset
    const stored = withShare(true, { value: 0.05, tag: "default" });
    expect(lever2Line(stored)).toBe(
      "5% of connected households start a small business by year 5, the growth bundle's preset share this run was stored with, before the presets were withdrawn.",
    );
    expect(renderToStaticMarkup(<>{productiveStory(stored)}</>)).toContain("New micro-businesses started by connected households");
  });
});
