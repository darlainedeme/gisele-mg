// A study's card from its dot on Home's map, in each of its states: a finished run
// with its headline, a run in progress, a failed run, a finished run with no figure stored, a study
// with no run, and the headline still on its way.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { DotCard, dotLines, dotState, runDate } from "./homeDotCard";
import { headline, type CardHead } from "../studyCard";
import type { Study } from "../types";

const study = (over: Partial<Study> = {}): Study => ({
  site_id: "s_1",
  site_hash: null,
  name: "Riverbend (North)",
  iso3: "MOZ",
  admin1: "Inhambane",
  admin2: "Funhalouro",
  admin3: null,
  area_km2: 1.2,
  entry_mode: "dre_atlas",
  created_at: "2026-09-01T00:00:00Z",
  run_count: 2,
  last_run_at: "2026-10-06T03:09:54Z",
  last_run: "r_20261006030954_0000abcd",
  last_status: "done",
  centroid_lon: 36.78,
  centroid_lat: -13.68,
  ...over,
});
const head = (subsidy: number | null): CardHead => ({ buildings: 820, subsidy, tariff: 0.21, connections: 722 });
const card = (r: Study, h?: CardHead) =>
  renderToStaticMarkup(<DotCard study={r} title={r.name ?? "Unnamed study"} head={h} open={() => undefined} close={() => undefined} />);

describe("a study's card from its dot", () => {
  it("names a finished study's place, run date and headline with its tag, and opens its run", () => {
    const html = card(study(), head(1001.2));
    expect(html).toContain("Riverbend (North)");
    expect(html).toContain("Funhalouro, Inhambane, MOZ");
    expect(html).toContain("Run of 6 Oct 2026, finished");
    // the study cards' own words for the figure, so a dot and its card in the list agree
    expect(html).toContain(headline(head(1001.2)) as string);
    expect(html).toContain("Needs a grant of USD 1001 per connection at the affordable tariff");
    expect(html).toContain('class="tag default"');
    expect(html).toMatch(/data-run="r_20261006030954_0000abcd"[^>]*>Open study</);
    expect(html).toContain('role="dialog"');
  });

  it("says a run in progress, with its start date, and opens that same run's progress", () => {
    const r = study({ last_status: "running", last_run: "r_20261124120000_abcdef01" });
    expect(dotState(r)).toBe("running");
    const html = card(r);
    expect(html).toContain("Study in progress, started 24 Nov 2026");
    expect(html).toMatch(/data-run="r_20261124120000_abcdef01"[^>]*>Open progress</);
    // no completed headline while it computes
    expect(html).not.toContain("dot-card-headline");
  });

  it("states a failed run plainly, with a way to its saved details", () => {
    const r = study({ last_status: "failed" });
    expect(dotState(r)).toBe("failed");
    const html = card(r);
    expect(html).toContain("The run of 6 Oct 2026 stopped before it finished");
    expect(html).toContain(">Open study<");
    expect(html).not.toContain("dot-card-headline");
  });

  it("keeps a missing figure apart from zero: Result unavailable, with the run's date", () => {
    const html = card(study(), head(null));
    expect(html).toContain("Result unavailable");
    expect(html).toContain("Run of 6 Oct 2026, finished");
    expect(html).not.toContain("USD 0");
    expect(html).not.toContain('class="tag default"');
  });

  it("a study with no run yet has no run to open", () => {
    const r = study({ last_run: null, last_status: null, run_count: 0, last_run_at: null });
    expect(dotState(r)).toBe("none");
    const html = card(r);
    expect(html).toContain("No run yet");
    expect(html).not.toContain("dot-card-open");
  });

  it("shows the name, place, date and Open study while the headline loads", () => {
    const html = card(study());
    expect(html).toContain("Reading the headline");
    expect(html).toContain(">Open study<");
  });

  it("dates the card by the run, never the site", () => {
    // the row's date first, then the run's id, then the study's last run
    expect(runDate(study(), { createdAt: "2026-11-21T14:42:29Z", sha: null })).toBe("21 Nov 2026");
    expect(runDate(study({ last_run: "r_bad", last_run_at: "2026-10-01T00:00:00Z" }))).toBe("1 Oct 2026");
    expect(dotLines(study({ admin1: null, admin2: null, iso3: null }), undefined, head(5)).place).toBe("Place not named");
  });
});
