// The fixture is the record block 3 stores on its test village with block3.ecooking on at the 25%
// preset.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: { table: vi.fn() }, apiHost: "test", apiUrl: (p: string) => p }));

import { ElectricCooking } from "./pages/electricCooking";
import { fill, rowsFor } from "./narrative";
import { narrativeValues } from "./narrativeValues";
import type { Study } from "./study";
import { tabsOf } from "./pagedefs";
import type { EcookingBundle, EcookingRecord } from "./types";

const stored: EcookingRecord = {
  "status": "computed",
  "case": "epc_stacking",
  "case_basis": "H x 0.155 kWh a person-day, H = 3.926 persons per household",
  "rule": "N_part = N_conn q a on the connected households block 3 decides (a frozen cohort); daily energy N_part e for the one selected case, never two summed; E_t = E_day s_t over a 24-hour template on the local clock, the day repeated over the year; no efficiency division (input-meter kWh); the load the supply serves is B + C_new",
  "method": "one cooking case, one cohort, signed replacement of the fuel it had",
  "sources": [
    "Leach et al. 2019, eCook modelling working paper, Table 10 p. 44"
  ],
  "takeup": {
    "value": 0.25,
    "unit": "share",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": null,
    "note": "preset 25%, appliance finance with training (D): a sensitivity, not a forecast"
  },
  "eligible_share": {
    "value": 1.0,
    "unit": "share",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": null,
    "note": "placeholder (D): every connected household eligible; the eligible connected cohort has no published key"
  },
  "template": {
    "shares": [
      0.0,
      0.0,
      0.0,
      0.0,
      0.0,
      0.05,
      0.05,
      0.05,
      0.05,
      0.0,
      0.075,
      0.075,
      0.075,
      0.075,
      0.0,
      0.0,
      0.0,
      0.125,
      0.125,
      0.125,
      0.125,
      0.0,
      0.0,
      0.0
    ],
    "basis": "placeholder hourly shares, D",
    "note": "an energy template, not an event-start law or a peak"
  },
  "overlap": "unresolved: the baseline's service levels take RAMP's appliance baskets, whose cooking component is not separated, so the cooking is additional demand (B + C_new) and the net increment over today's household load is unknown",
  "frozen_cohort": "the connection decision, kWh per connection, ARPU and the households' kWh quantiles stay the baseline service's: cooking does not enter the willingness to pay (a frozen cohort; an affordability rerun is a separate case)",
  "network": "the LV network is designed on the baseline buildings' load: cooking's feeder load and each participant's service capability wait for a network method",
  "device": {
    "input_kw": {
      "value": 1.0,
      "unit": "kW",
      "tag": "proxy",
      "status": "computed",
      "sources": [],
      "band": null,
      "note": "an EPC's input power (ws02.epc_input_power, 0.7 to 1.2 D)"
    },
    "top_service_level_w": 500.0,
    "capability": "not assessed: the offer's service levels top out at 500 W against the device's 1000 W"
  },
  "benchmarks": [
    {
      "what": "residential mean, kWh/month",
      "range": "6 (East and Southern Africa) and 8.1 (West and Central Africa)",
      "source": "AMDA 2024 p. 51, Table 7",
      "note": "a basic-appliance service; cooking adds to it",
      "tag": "reference"
    },
    {
      "what": "cooking, kWh/day",
      "range": "0.3235 (Umeme partial use) to 1.40 (Kenya full electric)",
      "source": "Avila 2025 Table 2; Leach et al. 2019 Table 10",
      "note": "a half menu should fall between",
      "tag": "reference"
    },
    {
      "what": "cooking bill, USD/month",
      "range": "1.08 to 2.11 (UGX 4,100 to 7,900, as printed)",
      "source": "Avila 2025 Table 2, Umeme, cooking at the domestic tariff",
      "note": "",
      "tag": "reference"
    }
  ],
  "kwh_participant_day": {
    "value": 0.60853,
    "unit": "kWh/day",
    "tag": "proxy",
    "status": "computed",
    "sources": [],
    "band": null,
    "note": "H x 0.155 kWh a person-day, H = 3.926 persons per household"
  }
};

// the central bundle's cooking, the same run
const central: EcookingBundle = {
  "participants": {
    "value": 13.25,
    "unit": "households",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": {
      "p10": 11.75,
      "p50": 13.25,
      "p90": 15.05
    },
    "note": "the connected households at the offer times the eligible share and the take-up, before the adoption ramp"
  },
  "kwh_day": {
    "value": 8.063023,
    "unit": "kWh/day",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": {
      "p10": 7.1502275,
      "p50": 8.0630225,
      "p90": 9.158376500000001
    },
    "note": "at the meters"
  },
  "evening_kwh_day": {
    "value": 4.031511,
    "unit": "kWh/day",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": {
      "p10": 3.57511375,
      "p50": 4.03151125,
      "p90": 4.5791882500000005
    },
    "note": "17:00 to 21:00, the template's half of the day"
  },
  "busiest_hour_kw": {
    "value": 1.007878,
    "unit": "kW",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": {
      "p10": 0.8937784375,
      "p50": 1.0078778125,
      "p90": 1.1447970625000001
    },
    "note": "the template's busiest hour, an hourly mean, not a peak"
  },
  "bill_usd_month": {
    "value": 2.591324,
    "unit": "USD/month",
    "tag": "default",
    "status": "computed",
    "sources": [],
    "band": null,
    "note": "one participant's cooking energy at the offer's tariff, the energy charge only: no appliance, finance or fuel saving"
  }
};

const render = (rec: EcookingRecord | undefined, bundle: EcookingBundle | null = central) =>
  renderToStaticMarkup(<ElectricCooking rec={rec} bundle={bundle} />);
// a test id's text, with the markup's escapes read back (an apostrophe is &#x27;)
const unescape = (x: string) => x.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
const testid = (html: string, id: string) => {
  const m = new RegExp(`data-testid="${id}"[^>]*>([^<]*)<`).exec(html);
  return m ? unescape(m[1]) : null;
};
const menu: EcookingRecord = {
  ...stored,
  status: "not_evaluated",
  case: "menu_events",
  case_basis: "the matched recipe records' input electricity",
  reason: "no recipe or batch record is admitted for the site: menu events are not evaluated",
};

describe("the Electric cooking tab", () => {
  it("says cooking is off and where to choose a case when the run holds no record", () => {
    const html = render(undefined, null);
    expect(html).toContain('data-testid="ecooking-off"');
    // the dropdowns above it, not the Assumptions row's key
    expect(html).toContain("Choose a case above");
    expect(html).not.toContain("block3.");
    expect(html).toContain("a sensitivity, not a forecast");
    expect(html).not.toContain('class="tiles"');
    expect(html).not.toContain("<svg");
  });

  it("names the case with its label and basis, and says it is a sensitivity", () => {
    const html = render(stored);
    expect(testid(html, "ecooking-case")).toBe("Electric pressure cookers beside other fuels");
    expect(html).toContain("H x 0.155 kWh a person-day, H = 3.926 persons per household");
    expect(testid(html, "ecooking-sensitivity")).toBe("a sensitivity, not a forecast");
    // the take-up and the eligible share with their notes, as stored
    expect(html).toContain(">25%<");
    expect(html).toContain("preset 25%, appliance finance with training (D)");
    expect(html).toContain(">100%<");
    expect(html).toContain("placeholder (D): every connected household eligible");
  });

  it("labels every case the record can hold", () => {
    const labels: [EcookingRecord["case"], string][] = [
      ["epc_stacking", "Electric pressure cookers beside other fuels"],
      ["full_electric_mixed", "Full electric, mixed menu"],
      ["measured_partial_use", "Measured partial use"],
      ["menu_events", "Menu events"],
    ];
    for (const [c, label] of labels) expect(testid(render({ ...stored, case: c }), "ecooking-case")).toBe(label);
  });

  it("shows the bundle's participants and energy with their tags and bands, and one participant's energy", () => {
    const html = render(stored);
    expect(html).toContain('class="tiles"');
    // 13.25 participants read as a count of households
    expect(html).toContain(">13<");
    expect(html).toContain("P10 to P90 12 to 15");
    expect(html).toContain(">8.1<");
    expect(html).toContain("P10 to P90 7.2 to 9.2");
    expect(html).toContain(">4<");
    expect(html).toContain(">1.01<");
    // one participant's daily energy, tagged proxy as stored
    expect(html).toContain(">0.61<");
    expect(html).toContain('class="tag proxy"');
    // the busiest hour is an hourly mean, never a peak
    expect(html).toContain("an hourly mean, not a peak");
  });

  it("gives one participant's bill as the energy charge only", () => {
    const html = render(stored);
    expect(html).toContain(">2.59<");
    expect(html).toContain("the energy charge only: no appliance, finance or fuel saving");
  });

  it("draws the 24-hour template as 24 bars and says it is an energy template", () => {
    const html = render(stored);
    const chart = /<svg[^>]*data-testid="ecooking-template"[\s\S]*?<\/svg>/.exec(html)?.[0] ?? "";
    expect((chart.match(/<rect /g) ?? []).length).toBe(24);
    expect(html).toContain("an energy template, not an event-start law or a peak");
  });

  it("says the capability is not assessed, in the record's words, and never shows the device as a rating", () => {
    const html = render(stored);
    expect(testid(html, "ecooking-capability")).toBe(
      "not assessed: the offer's service levels top out at 500 W against the device's 1000 W",
    );
    expect(html).not.toMatch(/\brated\b|\brating\b/i);
  });

  it("claims no net increment while the overlap is unresolved, and keeps the cohort and network notes", () => {
    const html = render(stored);
    expect(testid(html, "ecooking-overlap")).toBe(stored.overlap);
    expect(html).not.toMatch(/net increment of|net increase of/i);
    expect(testid(html, "ecooking-cohort")).toBe(stored.frozen_cohort);
    expect(testid(html, "ecooking-network")).toBe(stored.network);
  });

  it("lists the published ranges as references beside the run, three rows", () => {
    const html = render(stored);
    const table = /<table[^>]*data-testid="ecooking-benchmarks"[\s\S]*?<\/table>/.exec(html)?.[0] ?? "";
    expect((table.match(/data-testid="ecooking-benchmark"/g) ?? []).length).toBe(3);
    expect(table).toContain("AMDA 2024 p. 51, Table 7");
    expect(table).toContain("0.3235 (Umeme partial use) to 1.40 (Kenya full electric)");
    expect(table).toContain("reference");
  });

  it("shows the reason alone when the case is not evaluated, never a zero", () => {
    const html = render(menu, null);
    expect(testid(html, "ecooking-case")).toBe("Menu events");
    expect(testid(html, "ecooking-reason")).toBe(menu.reason ?? "");
    expect(html).not.toContain('class="tiles"');
    expect(html).not.toContain("<svg");
    expect(html).not.toContain(">0<");
  });

  it("says so when the case is computed but this bundle holds no cooking", () => {
    const html = render(stored, null);
    expect(html).toContain('data-testid="ecooking-no-bundle"');
    expect(testid(html, "ecooking-case")).toBe("Electric pressure cookers beside other fuels");
  });

  it("is a live tab on the Demand page, after Public and critical loads", () => {
    const tabs = tabsOf("demand");
    const i = tabs.findIndex((t) => t.slug === "electric-cooking");
    expect(i).toBeGreaterThan(-1);
    expect(tabs[i].boxOnly).toBeFalsy();
    expect(tabs[i - 1].slug).toBe("public-and-critical-loads");
  });
});

// The tab's opening sentence filled from the run's cooking record
describe("the Electric cooking tab's opening sentence", () => {
  const study = (ecooking: unknown) =>
    ({ blocks: { block3: { bundles: { central: { connected_households: { value: 100 }, by_year: [], ...(ecooking ? { ecooking } : {}) } } } } }) as unknown as Study;
  const [row] = rowsFor("demand", "electric-cooking");

  it("says what share of connected households cook on electricity and what that adds to the year", () => {
    const v = narrativeValues(study({ participants: { value: 13.25 }, kwh_day: { value: 20 } }), "demand", "electric-cooking", "central");
    expect(fill(row.shows, v)).toBe(
      "If 13% of connected households cooked with electricity, demand would rise by 7300 kWh a year. The page gives the case chosen, how many households take part, how much of their cooking falls in the evening and the monthly bill for one of them, beside published ranges. Each case is a sensitivity, not a forecast.",
    );
  });

  it("says nothing with cooking off, where the note under the dropdowns speaks", () => {
    expect(fill(row.shows, narrativeValues(study(null), "demand", "electric-cooking", "central"))).toBe("");
  });
});
