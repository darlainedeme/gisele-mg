// Supply's two fields from the run: the first week by customer class, beside the dispatch, and the
// detailed sizing's time left in the preliminary notice.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("../api", () => ({ api: {} }));
import { WeekChart, businessShareOfWeek, weekByClass, weekClassTitle } from "./supplyWeek";
import { RunningNotice, timeLeft } from "./Supply";
import { sizingOf } from "../sizing";
import type { BlockStatus } from "../types";

const H = 168;
const flat = (v: number) => Array.from({ length: H }, () => v);
const split = { households: flat(2), public: flat(0.5), productive: flat(1.5), cooking: flat(0), losses: flat(0.4) };

describe("the first week by customer class", () => {
  it("reads the server's five series, leaving out a class with no load all week", () => {
    const c = weekByClass({ first_week_by_class: split }, H)!;
    expect(c.map((x) => x.key)).toEqual(["households", "productive", "public", "losses"]);
    expect(c.find((x) => x.key === "productive")!.label).toBe("Businesses (productive use)");
    // businesses' share of the load at the meters, losses left out: 1.5 of 4
    expect(businessShareOfWeek(c)).toBeCloseTo(0.375, 6);
    expect(weekClassTitle(c)).toBe("Who uses each hour's load in the first week: businesses take 38% of it at the meters");
  });

  it("shows the dispatch alone where the sizing carries no split, or a malformed one", () => {
    expect(weekByClass({}, H)).toBeNull();
    expect(weekByClass({ first_week_by_class: null }, H)).toBeNull();
    expect(weekByClass({ first_week_by_class: { ...split, losses: flat(0.4).slice(1) } }, H)).toBeNull();
    expect(weekByClass({ first_week_by_class: { ...split, public: undefined } }, H)).toBeNull();
    const html = renderToStaticMarkup(<WeekChart x={flat(0).map(String)} dispatch={[{ label: "load", values: flat(4.4), color: "--ink-2" }]} classes={null} />);
    expect(html).not.toContain("supply-week-view");
    expect(html).toContain('data-view="supply"');
  });

  it("offers the two views where the split is served, the dispatch first", () => {
    const html = renderToStaticMarkup(
      <WeekChart x={flat(0).map(String)} dispatch={[{ label: "load", values: flat(4.4), color: "--ink-2" }]} classes={weekByClass({ first_week_by_class: split }, H)} />,
    );
    expect(html).toContain("What supplies it");
    expect(html).toContain("Who uses it");
    expect(html).toContain('data-view="supply"');
  });

  it("prints one label a day under the week, on a drawing as wide as the panel", () => {
    const x = Array.from({ length: H }, (_, i) => `day ${Math.floor(i / 24) + 1}, ${String(i % 24).padStart(2, "0")}:00`);
    const html = renderToStaticMarkup(<WeekChart x={x} dispatch={[{ label: "load", values: flat(4.4), color: "--ink-2" }]} classes={null} />);
    const labels = [...html.matchAll(/class="ck-tick"[^>]*>(day [^<]+)</g)].map((m) => m[1]);
    expect(labels).toEqual(["day 1", "day 2", "day 3", "day 4", "day 5", "day 6", "day 7"]);
    expect(html).toContain('viewBox="0 0 800 190"');
    // the hover still names the hour
    expect(html).toContain("day 7, 23:00: load 4.4 kW");
  });
});

describe("the detailed sizing's time left", () => {
  const row = (extra: Partial<BlockStatus>): BlockStatus => ({
    block: "block6_mgpy@planner",
    status: "running",
    cache_key: null,
    output_sha256: null,
    started_at: "2026-11-19T20:00:00Z",
    finished_at: null,
    duration_ms: null,
    error: null,
    ...extra,
  });

  it("reads the estimate from the running step's row, null where the server has none", () => {
    expect(sizingOf({ supply_engine: "preview" }, row({ expected_ms: 300_000 }), null, null).expectedMs).toBe(300_000);
    expect(sizingOf({ supply_engine: "preview" }, row({ expected_ms: null }), null, null).expectedMs).toBeNull();
    expect(sizingOf({ supply_engine: "preview" }, row({}), null, null).expectedMs).toBeNull();
  });

  it("counts down in whole minutes, says under a minute, and says so once past the estimate", () => {
    expect(timeLeft(300_000, 125_000)).toBe("about 3 minutes left, judging by recent sizings of sites this size");
    expect(timeLeft(300_000, 250_000)).toBe("under a minute left, judging by recent sizings of sites this size");
    expect(timeLeft(300_000, 400_000)).toBe("taking longer than recent sizings of sites this size, about 5 minutes");
    expect(timeLeft(null, 1000)).toBeNull();
    expect(timeLeft(0, 1000)).toBeNull();
  });

  it("puts the time left in the preliminary notice, and leaves it out with no estimate", () => {
    const started = Date.now() - 65_000;
    expect(renderToStaticMarkup(<RunningNotice waiting={false} startedAt={started} expectedMs={600_000} />)).toMatch(
      /still running, for 1 min 0\d s so far, about 9 minutes left, judging by recent sizings of sites this size\./,
    );
    expect(renderToStaticMarkup(<RunningNotice waiting={false} startedAt={started} />)).toMatch(/still running, for 1 min 0\d s so far\./);
  });
});
