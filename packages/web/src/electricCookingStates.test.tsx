// The Electric cooking tab's three bundle states, kept apart: the selected bundle still computing
// (the page says "Computing the ... bundle", so the tab says nothing about the bundle), a computed
// bundle with no cooking record (it says so and claims no count), and a cooking record of zero
// participants (the only state that may say there are none). The fixture is the supplied test's
// stored record and bundle.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ElectricCooking, bundleCooking } from "./pages/electricCooking";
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

const zero: EcookingBundle = { ...central, participants: { ...central.participants, value: 0, band: null } };

describe("the Electric cooking tab's bundle states", () => {
  it("says nothing about the bundle while the page is computing it", () => {
    const html = renderToStaticMarkup(<ElectricCooking rec={stored} bundle={undefined} computing />);
    expect(html).toContain('data-testid="ecooking-case"');
    expect(html).not.toContain('data-testid="ecooking-no-bundle"');
    expect(html).not.toContain('data-testid="ecooking-zero"');
    expect(html.toLowerCase()).not.toContain("participants.");
  });

  it("says a computed bundle holds no cooking record, and claims no count", () => {
    for (const bundle of [undefined, null]) {
      const html = renderToStaticMarkup(<ElectricCooking rec={stored} bundle={bundle} />);
      expect(html).toContain('data-testid="ecooking-no-bundle">This bundle holds no cooking record.</div>');
      expect(html).not.toContain('data-testid="ecooking-zero"');
      expect(html).not.toMatch(/no cooking participants/i);
    }
  });

  it("reads the three states from the Demand page's selected bundle", () => {
    // no result yet: the page shows "Computing the ... bundle", the tab says nothing beside it
    expect(bundleCooking(undefined)).toEqual({ bundle: undefined, computing: true });
    const computing = renderToStaticMarkup(<ElectricCooking rec={stored} {...bundleCooking(undefined)} />);
    expect(computing).not.toContain('data-testid="ecooking-no-bundle"');
    expect(computing).not.toContain('data-testid="ecooking-zero"');
    // a computed bundle without its cooking record
    expect(bundleCooking({})).toEqual({ bundle: undefined, computing: false });
    expect(renderToStaticMarkup(<ElectricCooking rec={stored} {...bundleCooking({})} />)).toContain('data-testid="ecooking-no-bundle"');
    // a computed zero
    const none = renderToStaticMarkup(<ElectricCooking rec={stored} {...bundleCooking({ ecooking: zero })} />);
    expect(none).toContain('data-testid="ecooking-zero"');
    expect(none).not.toContain('data-testid="ecooking-no-bundle"');
  });

  it("says there are no participants only for a computed zero", () => {
    const html = renderToStaticMarkup(<ElectricCooking rec={stored} bundle={zero} />);
    expect(html).toContain('data-testid="ecooking-zero">The run computed no cooking participants in this bundle.</div>');
    expect(html).not.toContain('data-testid="ecooking-no-bundle"');
    const some = renderToStaticMarkup(<ElectricCooking rec={stored} bundle={central} />);
    expect(some).not.toContain('data-testid="ecooking-zero"');
    expect(some).not.toContain('data-testid="ecooking-no-bundle"');
  });
});
