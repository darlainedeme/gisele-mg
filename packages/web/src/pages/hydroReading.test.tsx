// The hydro screening reading on Site and resource: the mapped streams and their fall, the flag, no
// flow and no power, and what to do with the switch off.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { HydroReading, hydroOf, hydroStatus } from "./hydroReading";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const b5 = {
  hydro: {
    radius_km: 5,
    status: "flagged",
    reason: null,
    flag: { value: true, note: "1 mapped stream(s) within 5 km fall at least 10 m over 1000 m, the largest 20.3 m: a screening flag, with no flow" },
    near_threshold: { value: false, tag: "default", note: null },
    streams: [
      { name: "Rio Exemplo", stream_class: "stream", distance_m: 1830, length_m: 4120, fall_m: 20.3, over_m: 990, passes: true },
      { name: null, stream_class: "river", distance_m: 0, length_m: 2210, fall_m: null, over_m: null, passes: false },
    ],
    streams_read: 2,
    intermittent: 3,
    polygons: 1,
    flow: { status: "unavailable", note: "input required: a mapped stream carries no discharge" },
    power: { status: "unavailable", note: "not evaluated: no flow, so no kW is estimated" },
    source: "Overture Maps water lines and Copernicus GLO-30",
    note: "each stream sampled every 30 m on GLO-30 with a 90 m running median",
  },
};

describe("the hydro screening reading on Site and resource", () => {
  it("lists the streams with their fall, the flag, and no flow or power", () => {
    const html = text(renderToStaticMarkup(<HydroReading b5={b5} />));
    expect(html).toContain('data-testid="hydro-streams"');
    expect(html).toContain("<b>Rio Exemplo</b>, a stream");
    expect(html).toContain("20.3 m over 990 m");
    expect(html).toContain("not read");
    expect(html).toContain("A stream to look at: 1 mapped stream(s) within 5 km fall at least 10 m");
    expect(html).toContain("Not read: 3 marked intermittent; 1 river drawn as an area (a low-head case).");
    expect(html).toContain("No flow and no power: input required");
    expect(html).toContain("A mapped head is not a surveyed one, and nothing is sized on it.");
  });

  it("has no near-threshold note far from the threshold", () => {
    const html = text(renderToStaticMarkup(<HydroReading b5={b5} />));
    expect(html).toContain('data-status="flagged"');
    expect(html).not.toContain('data-testid="hydro-near"');
    expect(html).not.toContain("Not evaluated");
  });

  it("says not evaluated with its reason when an input is missing, never no stream", () => {
    const reason =
      "the DEM window holds no elevation (no GLO-30 tile was read over it), so no fall is read on the 1 stream(s) in reach";
    const missing = {
      hydro: {
        ...b5.hydro,
        status: "not_evaluated",
        reason,
        flag: { value: null, status: "unavailable", note: `not evaluated: ${reason}` },
        streams: [{ name: "Rio Exemplo", stream_class: "stream", distance_m: 1830, length_m: 4120, fall_m: null, over_m: null, passes: false }],
      },
    };
    const html = text(renderToStaticMarkup(<HydroReading b5={missing} />));
    expect(html).toContain('data-status="not_evaluated"');
    // the reason's datasets by plain descriptions
    expect(html).toContain(
      "<b>Not evaluated</b>: the elevation model's window holds no elevation (no tile of the elevation model was read over it), so no fall is read on the 1 stream(s) in reach.",
    );
    expect(html).toContain("It is neither a stream to look at nor a sign that there is none");
    expect(html).not.toContain("No stream to look at");
    expect(html).not.toContain("A stream to look at");
    expect(html).toContain("not read");
  });

  it("tells the two supported falses apart and says near the threshold, survey needed", () => {
    const below = {
      hydro: {
        ...b5.hydro,
        status: "below_threshold",
        flag: {
          value: false,
          tag: "proxy",
          note: "the 1 mapped stream(s) within 5 km were read and none falls 10 m over 1000 m, the largest 10.0 m (just under 10 m before rounding): a screening flag, with no flow",
        },
        near_threshold: {
          value: true,
          tag: "default",
          note: "near the threshold, survey needed: the largest fall read, 10.0 m (just under 10 m before rounding), is within 2.5 m of the 10 m threshold. The 2.5 m band is a placeholder (D), a screening note, not a confidence interval: GLO-30's vertical error can exceed it",
        },
        streams: [{ name: "Rio Exemplo", stream_class: "stream", distance_m: 1830, length_m: 4120, fall_m: 10.0, over_m: 30, passes: false }],
      },
    };
    const html = text(renderToStaticMarkup(<HydroReading b5={below} />));
    expect(html).toContain('data-status="below_threshold"');
    expect(html).toContain("No stream to look at: the 1 mapped stream(s) within 5 km were read and none falls 10 m");
    expect(html).toContain("the largest 10.0 m (just under 10 m before rounding)");
    expect(html).toContain('data-testid="hydro-near"');
    expect(html).toContain("Near the threshold, survey needed: the largest fall read, 10.0 m");
    expect(html).toContain("not a confidence interval");
    expect(html).toContain('<i class="tag default"');
    expect(html).not.toContain('<span class="tag proxy">proxy</span>');

    const empty = {
      hydro: {
        ...b5.hydro,
        status: "no_stream",
        flag: {
          value: false,
          tag: "proxy",
          note: "no mapped river or stream line within 5 km of the outline that is not marked intermittent (the water lines were read): a screening flag, with no flow",
        },
        streams: [],
      },
    };
    const html2 = text(renderToStaticMarkup(<HydroReading b5={empty} />));
    expect(html2).toContain('data-status="no_stream"');
    expect(html2).toContain("No stream to look at: no mapped river or stream line within 5 km");
    expect(html2).not.toContain('data-testid="hydro-streams"');
    expect(html2).not.toContain('data-testid="hydro-near"');
  });

  it("reads a reading stored without its outcome from its flag", () => {
    expect(hydroStatus({ flag: { value: true } })).toBe("flagged");
    expect(hydroStatus({ flag: { value: false } })).toBe("below_threshold");
    expect(hydroStatus({ status: "no_stream", flag: { value: false } })).toBe("no_stream");
  });

  it("says how to read it when the switch is off", () => {
    expect(hydroOf({})).toBeNull();
    const html = text(renderToStaticMarkup(<HydroReading b5={{}} />));
    expect(html).toContain('"Hydro reading" in Study options reads the mapped streams near the site');
  });
});
