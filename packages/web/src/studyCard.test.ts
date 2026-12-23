import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { beforeCorrections, headOf, headline, runIdDate, runText, stateText } from "./studyCard";
import { RUN, ofRun } from "./fixtures/example";
import type { Study } from "./types";

const study = (over: Partial<Study>): Study => ({
  site_id: "s_1",
  site_hash: null,
  name: "Riverbend",
  iso3: "MOZ",
  admin1: "Gaza",
  admin2: "Chigubo",
  admin3: null,
  area_km2: 1.6,
  entry_mode: "draw",
  created_at: "2026-10-06T03:09:54Z",
  run_count: 3,
  last_run_at: "2026-10-06T03:09:54Z",
  last_run: RUN,
  last_status: "done",
  ...over,
});

describe("a study's card", () => {
  it("reads the planner's subsidy per connection at the affordable tariff, and the buildings", () => {
    const h = headOf(ofRun("/blocks/affordability@planner"), ofRun("/blocks/block2"));
    expect(h.subsidy).toBe(304.75);
    expect(h.connections).toBe(234.5);
    expect(h.buildings).toBe(296);
    expect(h.tariff).not.toBeNull();
    expect(headline(h)).toBe("Needs a grant of USD 305 per connection at the affordable tariff");
    // a run stored before the grant headline: its shortfall, so named
    expect(headline({ ...h, beforeGrant: true, subsidy: 1008 })).toBe(
      "The present value of the tariff shortfall on billed sales: USD 1008 per connection at the affordable tariff (computed before the grant headline; a new run gives the grant)",
    );
    expect(headline({ ...h, beforeGrant: false, subsidy: 950 })).toBe("Needs a grant of USD 950 per connection at the affordable tariff");
  });

  it("says when nothing is needed, or nothing was stored", () => {
    expect(headline({ buildings: 10, subsidy: 0, tariff: 0.2, connections: 5 })).toBe("Needs no grant at the affordable tariff");
    expect(headline(headOf(null, null))).toBe("No figure at the affordable tariff stored with this run");
    expect(headline(undefined)).toBeNull();
  });

  it("gives the last run's state in words, never a colour", () => {
    expect(stateText(study({}))).toBe("3 runs · last on 6 Oct, done");
    expect(stateText(study({ run_count: 1, last_status: "failed" }))).toBe("1 run · last on 6 Oct, failed");
    expect(stateText(study({ last_run: null, run_count: 0 }))).toBe("no run yet");
  });
});

describe("a run's date, engine and the corrections", () => {
  it("puts the engine beside the state once the run's row is read", () => {
    expect(stateText(study({}), { createdAt: "2026-10-06T03:09:54Z", sha: "abc1234000000000000000000000000000000000" })).toBe(
      "3 runs · last on 6 Oct, done · engine abc1234",
    );
    expect(runText({ createdAt: "2026-10-06T03:17:01Z", sha: "def5678aaaa" })).toBe("6 Oct · engine def5678");
    expect(runText(undefined, runIdDate("r_20261006031701_0000abcd"))).toBe("6 Oct");
  });

  it("tags a run that started before the correction went live, and no later one", () => {
    expect(beforeCorrections("2026-10-06T03:09:54Z")).toBe(true);
    expect(beforeCorrections("2026-10-14T19:54:49Z")).toBe(true);
    expect(beforeCorrections("2026-10-14T20:50:11Z")).toBe(false);
    expect(beforeCorrections("2026-10-15T00:54:54Z")).toBe(false);
    expect(beforeCorrections(null)).toBe(false);
    expect(runIdDate("r_20261006031701_0000abcd")).toBe("2026-10-06T03:17:01Z");
    expect(runIdDate("not a run")).toBeNull();
  });
});
