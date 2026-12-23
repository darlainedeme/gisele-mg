import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ofRun } from "../fixtures/example";
import { motorLine } from "./networkChecks";
import {
  exclusionWords,
  hasRoute,
  motorKind,
  motorMapWords,
  motorPoints,
  optionGroups,
  optionName,
  optionResult,
  optionsSentence,
  routeWords,
  withReasons,
  type AlternativesAnswer,
  type MotorsAnswer,
  type RouteOption,
} from "./networkFields";

vi.mock("../api", () => ({ api: {}, apiUrl: (p: string) => p }));

const motors = ofRun<MotorsAnswer>("/network/motors?lens=planner");
// the release view keeps each motor's type and size, never where it is
const release = {
  ...motors,
  individual_locations: "withheld",
  rows: motors.rows.map((r) => ({ ...r, motor_id: null, building_id: null, connection_id: null, location: null })),
} as unknown as MotorsAnswer;
const village = ofRun<AlternativesAnswer>("/network/alternatives?lens=planner");
/** An invented search: eight low-voltage options by what each passes, then the medium-voltage ones. */
const search = (lv: (feeders: number) => boolean, transformers: number[], mv: (asked: number) => boolean) =>
  ({
    lens: "planner",
    options: [
      ...[1, 2, 3, 4, 5, 6, 7, 8].map((n) => ({ id: `lv:${n}`, kind: "lv_only", feeders: n, passes_p50: lv(n), passes_p90: lv(n) })),
      ...transformers.map((n) => ({ id: `mv:three_phase:${n}`, kind: "mv_lv", system: "three_phase", transformers_asked: n, passes_evaluation: mv(n) })),
    ],
  }) as unknown as AlternativesAnswer;
const some = search((n) => n >= 5, [4, 5, 6, 7, 8, 9, 10, 11], () => true);
const none = search(() => false, [6, 7, 8, 9, 10, 11, 12, 13], (n) => n >= 9);
const oneFeeder = search((n) => n === 5, [4, 5, 6, 7, 8, 9, 10, 11], () => true);
// block 7's own motor rows, in the order the route keeps: a checked start each
const lines = motors.rows.map((r) =>
  motorLine({ id: r.motor_id, type: r.type_id, motor_kw: r.motor_kw, phases: 1, status: r.status, verdict: "passes", methods: [] }),
);

describe("the motors on Checks", () => {
  it("puts every motor where its business was recorded, with its check", () => {
    const fc = motorPoints(motors, lines)!;
    expect(fc.features).toHaveLength(12);
    expect(fc.features[0].geometry).toEqual({ type: "Point", coordinates: motors.rows[0].location });
    expect(fc.features.every((f) => (f.properties as { kind: string }).kind === "fine")).toBe(true);
    expect(motorMapWords(motors, 12)).toBe("The map marks the 12 motors where their businesses were recorded; point at one for its check.");
  });

  it("draws none where the release view withholds locations, and says so", () => {
    expect(release.individual_locations).toBe("withheld");
    expect(release.rows.every((r) => r.location === null && r.motor_id === null && r.building_id === null)).toBe(true);
    expect(motorPoints(release, lines)).toBeNull();
    expect(motorMapWords(release, 0)).toBe("Motor locations are withheld in this view, so the map colours feeder voltage results only.");
    expect(motorMapWords(null, 0)).toBe("Motor locations are not recorded with these checks, so the map colours feeder voltage results only.");
  });

  it("gives a motor left off the design its recorded reason, and keeps the advice where none is recorded", () => {
    const off = motors.rows.map((r, i) => (i < 2 ? { ...r, status: "not on the design", exclusion_reason: i === 0 ? "beyond_reach" : null } : r));
    const offLines = off.map((r) => motorLine({ id: r.motor_id, type: r.type_id, motor_kw: r.motor_kw, status: r.status, methods: [] }));
    const shown = withReasons(offLines, { ...motors, rows: off });
    expect(shown[0].fix).toBe("Left out of the design: beyond reach");
    expect(shown[1].fix).toBe("Confirm its location and connection before checking its motor start");
    expect(motorKind(shown[0])).toBe("unchecked");
    expect(exclusionWords(undefined)).toBeNull();
    // an answer that does not line up with block 7's rows changes nothing
    expect(withReasons(offLines, { ...motors, rows: off.slice(1) })).toBe(offLines);
  });
});

describe("the evaluated options on LV or MV", () => {
  it("groups sixteen options by kind and result", () => {
    expect(optionGroups(some).map((g) => `${g.label}: ${g.result}`)).toEqual([
      "Low voltage only, 1 to 4 feeders: does not pass",
      "Low voltage only, 5 to 8 feeders: passes at the central and the future load",
      "Medium and low voltage, three-phase, 4 to 11 transformers asked: passes",
    ]);
    expect(optionGroups(some).flatMap((g) => g.ids)).toHaveLength(16);
  });

  it("reads the example village's own, where every option passes", () => {
    expect(optionsSentence(village)).toBe(
      "The network search evaluated 16 options. Low voltage only passes at the central and the future load with 1 to 8 feeders. Medium and low voltage, three-phase, passes with 9 to 16 transformers asked.",
    );
  });

  it("groups a search where no low-voltage option passes", () => {
    expect(optionGroups(none).map((g) => `${g.label}: ${g.result}`)).toEqual([
      "Low voltage only, 1 to 8 feeders: does not pass",
      "Medium and low voltage, three-phase, 6 to 8 transformers asked: does not pass",
      "Medium and low voltage, three-phase, 9 to 13 transformers asked: passes",
    ]);
  });

  it("says them in one sentence a kind, the passing results first", () => {
    expect(optionsSentence(some)).toBe(
      "The network search evaluated 16 options. Low voltage only passes at the central and the future load with 5 to 8 feeders, and does not pass with 1 to 4. Medium and low voltage, three-phase, passes with 4 to 11 transformers asked.",
    );
    expect(optionsSentence(none)).toBe(
      "The network search evaluated 16 options. Low voltage only does not pass with 1 to 8 feeders. Medium and low voltage, three-phase, passes with 9 to 13 transformers asked, and does not pass with 6 to 8.",
    );
    expect(optionsSentence(oneFeeder)).toBe(
      "The network search evaluated 16 options. Low voltage only passes at the central and the future load with 5 feeders, and does not pass with 1 to 4 or 6 to 8. Medium and low voltage, three-phase, passes with 4 to 11 transformers asked.",
    );
    expect(optionsSentence(null)).toBeNull();
    expect(routeWords(null, undefined)).toBeNull();
    expect(routeWords("lv:5", undefined)).toBe("reading its route…");
    expect(routeWords("lv:5", null)).toBe("the run stores no route for this option");
  });

  it("offers a route only for an option that passed, by its name", () => {
    expect(some.options.filter(hasRoute).map((o) => o.id)).toEqual([
      "lv:5", "lv:6", "lv:7", "lv:8",
      "mv:three_phase:4", "mv:three_phase:5", "mv:three_phase:6", "mv:three_phase:7", "mv:three_phase:8", "mv:three_phase:9", "mv:three_phase:10", "mv:three_phase:11",
    ]);
    const lv1 = { id: "lv:1", kind: "lv_only", feeders: 1, passes_p50: true, passes_p90: false } as RouteOption;
    expect(optionName(lv1)).toBe("Low voltage only, 1 feeder");
    expect(optionResult(lv1)).toBe("passes at the central load only");
    expect(optionName(some.options[8])).toBe("Medium and low voltage, three-phase, 4 transformers asked");
    expect(optionGroups(null)).toEqual([]);
  });

  it("reads an option's route as the run stores it", () => {
    const route = ofRun<{ geometry: GeoJSON.FeatureCollection }>("/network/alternatives?option=lv:1&lens=planner").geometry;
    expect(route.features.length).toBeGreaterThan(0);
    expect(route.features.every((f) => f.geometry.type === "LineString" && (f.properties as { option_id: string }).option_id === "lv:1")).toBe(true);
  });
});

describe("the two tabs", async () => {
  const { NetworkResults } = await import("./NetworkResults");
  const study = {
    blocks: { block7: { status: "computed", electrical: { motor_starting: { rows: [] } }, mv_option: {}, bill: {} } },
    layers: {},
    status: null,
    runId: "r",
    lens: "planner",
  } as never;

  it("lists the options with a picker on LV or MV, and says what the map shows", () => {
    const html = renderToStaticMarkup(<NetworkResults study={study} tab="lv-or-mv" go={() => undefined} alternatives={some} option={null} onOption={() => undefined} route={null} />);
    expect(html).toContain('data-testid="network-options"');
    expect(html).toContain("Low voltage only passes at the central and the future load with 5 to 8 feeders");
    expect(html).toContain('aria-label="Draw an option&#x27;s route"');
    expect(html).toContain('title="Pick a passing option to draw its route, dashed, over the kept design; it changes only the map."');
    expect(html).not.toContain('data-testid="network-option-note"');
    expect(html).not.toContain("The alternative&#x27;s route will appear");
    const picked = renderToStaticMarkup(<NetworkResults study={study} tab="lv-or-mv" go={() => undefined} alternatives={some} option="lv:5" onOption={() => undefined} route={null} />);
    expect(picked).toContain("the run stores no route for this option");
    const before = renderToStaticMarkup(<NetworkResults study={study} tab="lv-or-mv" go={() => undefined} />);
    expect(before).toContain("The alternative&#x27;s route will appear when its geometry is saved");
  });

  it("says on Checks where the motors are", () => {
    const motorStudy = {
      blocks: { block7: { status: "computed", electrical: { motor_starting: { rows: [{ id: "m", type: "Feed mill", motor_kw: 11, status: "checked", verdict: "passes", methods: [] }] } }, mv_option: {}, bill: {} } },
      layers: {},
      status: null,
      runId: "r",
      lens: "planner",
    } as never;
    // with motors on the map, the sentence rides in the table's caption
    const html = renderToStaticMarkup(<NetworkResults study={motorStudy} tab="checks" go={() => undefined} motors={motors} motorsDrawn={12} />);
    expect(html).toMatch(/<caption>.*The map marks the 12 motors where their businesses were recorded.*<\/caption>/);
    // with none, the note as before
    const none = renderToStaticMarkup(<NetworkResults study={motorStudy} tab="checks" go={() => undefined} />);
    expect(none).toContain("Motor locations are not recorded with these checks");
  });
});
