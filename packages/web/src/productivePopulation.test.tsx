import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PollClock } from "./productivePoll";

const asks = vi.hoisted(() => ({ stored: [] as Record<string, unknown>[], preview: [] as Record<string, unknown>[] }));
vi.mock("./api", () => {
  class ApiError extends Error {
    status: number;
    constructor(status: number, detail: unknown) {
      super(String(detail));
      this.status = status;
    }
  }
  const next = (list: Record<string, unknown>[]) => Promise.resolve(list.length > 1 ? list.shift()! : list[0]);
  return {
    ApiError,
    apiHost: "test",
    apiUrl: (p: string) => p,
    api: {
      productiveStored: vi.fn(() => next(asks.stored)),
      productiveV2: vi.fn(() => next(asks.preview)),
    },
  };
});
vi.mock("./map/MapView", () => ({ siteLayer: () => [], circlePreview: () => [] }));
import { api } from "./api";
import { ENERGY_WAITING, ProductiveDay, ProductiveEnergy, ProductivePopulation, ProductiveYears, watchStored, type StoredState } from "./pages/ProductivePopulation";
import { placementRows, watchPreview, type PreviewState } from "./pages/ProductiveV2";
import { tooltip } from "./pages/maps";
import { GAVE_UP } from "./productivePoll";
import { productiveStory, usersByType } from "./narratives";

// a clock the test moves: each timer runs when the test ticks past it
function fakeClock(): PollClock & { tick: () => Promise<void> } {
  let now = 0;
  let next: (() => void) | null = null;
  return {
    setTimer: (fn, ms) => {
      next = () => {
        now += ms;
        fn();
      };
      return 1;
    },
    clearTimer: () => {
      next = null;
    },
    now: () => now,
    tick: async () => {
      await new Promise((r) => setTimeout(r, 0));
      const run = next;
      next = null;
      run?.();
      await new Promise((r) => setTimeout(r, 0));
    },
  };
}

beforeEach(() => {
  asks.stored = [];
  asks.preview = [];
  vi.mocked(api.productiveStored).mockClear();
  vi.mocked(api.productiveV2).mockClear();
});
afterEach(() => vi.unstubAllGlobals());

const REFERENCE = { low: 5, central: 8, high: 15 };

describe("population productive users", () => {
  it("shows the reference range, source denominators and evidence limit only when enabled", () => {
    expect(renderToStaticMarkup(<ProductivePopulation data={{}} />)).toBe("");
    const html = renderToStaticMarkup(<ProductivePopulation data={{ population_productive: { rate: 8, reference_rates: REFERENCE } }} />);
    expect(html).toContain("8 per 100 households");
    expect(html).toContain("low 5, central 8, high 15");
    for (const source of ["Tanzania", "NBS and OCGS, March 2024, tables 2.4 and 2.5", "Come Zebra", "sections 2.1 and 2.2", "AMDA", "p. 61", "no study gives a share by size"])
      expect(html).toContain(source);
  });

  it("reads the reference range from the parameter the run saved, not from the page", () => {
    const html = renderToStaticMarkup(<ProductivePopulation data={{ population_productive: { rate: 9, reference_rates: { low: 4, central: 9, high: 20 } } }} />);
    expect(html).toContain("low 4, central 9, high 20");
    expect(html).not.toContain("low 5, central 8, high 15");
    // an edited range is stated beside the reference, and the saved record wins over block 4's
    const edited = renderToStaticMarkup(<ProductivePopulation data={{ parameters: { population_productive: { value: true } } }}
      record={{ rate: 10, tag: "user", rates: { low: 5, central: 10, high: 15 }, reference_rates: REFERENCE }} />);
    expect(edited).toContain("Reference range: low 5, central 8, high 15");
    expect(edited).toContain("Entered range: low 5, central 10, high 15");
  });

  it("uses the year's active units, not every future placement, and keeps entrepreneurs separate", () => {
    const b = {
      parameters: { productive_v2: { value: "on" }, population_productive: { value: true } },
      loads: Array.from({ length: 30 }, (_, i) => ({ id: i, type_id: "shop" })),
      users_by_type: { shop: 10, new_entrepreneurs: 2 },
    };
    expect(usersByType(b)).toEqual({ shop: 10, new_entrepreneurs: 2 });
    const html = renderToStaticMarkup(<>{productiveStory(b)}</>);
    expect(html).toContain("12 productive users by year 5");
    expect(html).toContain("separate class within that total");
    expect(html).not.toContain("come on top");
  });

  it("stacks the entrepreneur class in purple in both count and load charts", () => {
    const years = [{ year: 1, users: { p50: 13 }, new_entrepreneurs: { p50: 4 } }];
    for (const chart of [<ProductiveYears years={years} />, <ProductiveDay total={[10, 12]} entrepreneurs={[2, 3]} />]) {
      const html = renderToStaticMarkup(chart);
      expect(html).toContain("Household entrepreneurs");
      expect(html).toContain("var(--oi-purple)");
    }
  });
});

describe("the productive page never waits for ever", () => {
  it("the energy chart asks again after pending, then shows the saved record", async () => {
    asks.stored = [{ status: "pending" }, { status: "pending" }, { status: "ready", by_year: { "1": { kwh_by_class: { found: 1000 } } } }];
    const seen: StoredState[] = [];
    const clock = fakeClock();
    watchStored("r1", (s) => seen.push(s), clock);
    for (let i = 0; i < 3; i++) await clock.tick();
    expect(api.productiveStored).toHaveBeenCalledTimes(3);
    expect(seen[0]).toEqual({ record: null, message: ENERGY_WAITING, retry: false });
    expect(seen.at(-1)?.record?.status).toBe("ready");
  });

  it("the energy chart stops after a minute with Try again", async () => {
    asks.stored = [{ status: "pending" }];
    const seen: StoredState[] = [];
    const clock = fakeClock();
    watchStored("r1", (s) => seen.push(s), clock);
    for (let i = 0; i < 80; i++) await clock.tick();
    const last = seen.at(-1)!;
    expect(last).toEqual({ record: null, message: GAVE_UP, retry: true });
    const html = renderToStaticMarkup(<ProductiveEnergy stored={{ ...last, again: () => undefined }} />);
    expect(html).toContain(GAVE_UP);
    expect(html).toContain("Try again");
  });

  it("the preview stops after a minute on 202 and shows the message", async () => {
    asks.preview = [{ status: "computing", retry_after_s: 1 }];
    const seen: PreviewState[] = [];
    const clock = fakeClock();
    watchPreview("r2", [], false, "r2|false|[]", (s) => seen.push(s), clock);
    for (let i = 0; i < 80; i++) await clock.tick();
    // the first ask, then one a second up to the minute
    expect(api.productiveV2).toHaveBeenCalledTimes(61);
    expect(seen.at(-1)).toEqual({ v2: null, error: GAVE_UP, busy: false });
  });

  it("a population run's page reads the saved results, through pending, without the preview", async () => {
    asks.stored = [{ status: "pending" }, { status: "ready", v2: { existing: [], candidates: [] } }];
    const seen: PreviewState[] = [];
    const clock = fakeClock();
    watchPreview("r3", [], true, "r3|true|[]", (s) => seen.push(s), clock);
    for (let i = 0; i < 2; i++) await clock.tick();
    expect(api.productiveV2).not.toHaveBeenCalled();
    expect(seen.at(-1)).toEqual({ v2: { existing: [], candidates: [] }, error: null, busy: false });
  });
});

describe("words on the page", () => {
  it("the placement hover names the activity and shows no id", () => {
    const [row] = placementRows(
      { placements: [{ id: "population:hammer_mill:b42", activity_id: "hammer_mill", building_id: "b42", kept: true, lon: 1, lat: 2, score: 0.81, years: [3, 4] }] },
      [{ activity_id: "hammer_mill", name: "Hammer mill", group: "village" }],
    );
    const text = tooltip({ object: { type: "Feature", geometry: null, properties: row.props } } as never) ?? "";
    expect(text).toContain("activity: Hammer mill");
    expect(text).toContain("active years: 3, 4");
    expect(text).not.toMatch(/hammer_mill|population:|b42|placement/);
  });

  it("a shop-like place a household entrepreneur takes reads as a home with a shop", () => {
    const [home, both] = placementRows(
      { placements: [
        { id: "population:shop:b1", activity_id: "shop", kept: true, lon: 1, lat: 2, score: 0.9, years: [], entrepreneur_years: [1, 2] },
        { id: "population:tailoring:b2", activity_id: "tailoring", kept: true, lon: 1, lat: 2, score: 0.8, years: [3], entrepreneur_years: [4] },
      ] },
      [{ activity_id: "shop", name: "Shop", group: "village" }],
    );
    const text = (row: { props: Record<string, unknown> }) =>
      tooltip({ object: { type: "Feature", geometry: null, properties: row.props } } as never) ?? "";
    expect(text(home)).toContain("activity: Shop");
    expect(text(home)).toContain("home with a shop in years: 1, 2");
    expect(text(home)).not.toContain("active years");
    expect(text(both)).toContain("active years: 3");
    expect(text(both)).toContain("home with a shop in years: 4");
  });

  it("leaves the placements the user dropped off the map", () => {
    const rows = placementRows({ placements: [{ activity_id: "shop", kept: false, lon: 0, lat: 0, years: [] }] }, []);
    expect(rows).toEqual([]);
  });

  it("the energy chart speaks plainly", () => {
    const waiting = renderToStaticMarkup(<ProductiveEnergy stored={{ record: null, message: ENERGY_WAITING, retry: false, again: () => undefined }} />);
    expect(waiting).toContain(ENERGY_WAITING);
    expect(waiting).not.toContain("ledger");
    expect(waiting).not.toContain("Try again");
    const html = renderToStaticMarkup(<ProductiveEnergy stored={{
      record: { by_year: { "1": { kwh_by_class: { found: 1000, appliance_finance: 200 } } } }, message: null, retry: false, again: () => undefined,
    }} />);
    expect(html).toContain("Extra use from financed appliances");
    expect(html).not.toContain("increment");
  });
});
