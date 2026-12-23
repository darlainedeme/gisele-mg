// The fixture is the route on the test suite's synthetic run (year 5), its days rounded: a
// placeholder place of worship and school, and five household groups from 2 appliances (25 W) to 15
// (500 W).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import fixture from "../fixtures/demand-classes-synthetic.json";
import type { DemandClasses } from "../demandClasses";

vi.mock("../api", () => ({ api: {} }));
vi.mock("../demandClasses", async (orig) => ({
  ...(await orig<typeof import("../demandClasses")>()),
  useDemandClasses: () => ({ data: fixture as unknown as DemandClasses }),
}));
const { GroupAppliances, PublicKinds } = await import("./DemandClasses");
const { hoursText, kindName, monthsText, productiveRows, qualityTag, shapeName, shapeWords, windowText } = await import("../demandClasses");

const plain = (html: string) => html.replace(/<[^>]+>/g, " ").replaceAll("&#x27;", "'").replace(/\s+/g, " ");

describe("What each group runs", () => {
  const html = renderToStaticMarkup(<GroupAppliances runId="r_x" />);

  it("offers each group, with its share of the connected households", () => {
    const buttons = (id: string) =>
      [...(html.match(new RegExp(`data-testid="${id}">(.*?)</span>`))?.[1] ?? "").matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => plain(m[1]).trim());
    // every customer class (households by tier, social, productive and public)
    expect(buttons("classes-class")).toEqual(["Households", "Productive users", "Public facilities"]);
    expect(html.match(/data-testid="classes-level">(.*?)<\/span><div/)?.[1].match(/<button/g)).toHaveLength(5);
    expect(plain(html.match(/data-testid="classes-level">(.*?)<\/span><div/)?.[1] ?? "").trim().split(/ (?=\d+ W)/)).toEqual(["25 W 49%", "50 W 31%", "100 W 14%", "200 W 4.9%", "500 W 0.5%"]);
  });

  it("lists the group's appliances with their units, watts, hours a day and months", () => {
    const rows = [...(html.match(/data-testid="classes-appliances">.*?<tbody>(.*?)<\/tbody>/)?.[1] ?? "").matchAll(/<tr>(.*?)<\/tr>/g)].map((m) => plain(m[1]).trim());
    expect(rows).toEqual(["light bulb 2 20 2 every month", "phone charger 2 7 4 every month"]);
  });

  it("says the time of day is not held, and shows the group's day beside it", () => {
    expect(plain(html)).toContain(
      "Time of day: not held: the run keeps each appliance's hours a day, not the hours it runs; the service level's hourly day beside it shows when the level uses its energy.",
    );
    expect(html).toContain("The 25 W group&#x27;s average day, all its connected households, kW");
    // the source, the load model under its reader's name, tagged as borrowed (a proxy)
    expect(plain(html)).toMatch(/Appliances, hours and the day from Household use through the day: RAMP household archetypes 1\.0\.0/);
    expect(html).toMatch(/data-testid="classes-source".*class="tag proxy"/);
  });
});

describe("an appliance's hours and months, as a reader says them", () => {
  it("says a cooling appliance's months as spans of the year, and its hours as a range by month", () => {
    // the 500 W group's fan in the fixture: the cooling months, its hours by month
    const fan = (fixture as unknown as DemandClasses).households.levels[4].appliances.find((a) => a.appliance === "fan")!;
    expect(monthsText(fan.months)).toBe("October to March");
    expect(hoursText(fan.hours_day)).toEqual({
      text: "2.5 to 5 by month",
      hover: "January 5, February 3.8, March 2.5, October 2.5, November 3.8, December 5",
    });
    expect(monthsText("all")).toBe("every month");
    expect(monthsText([6, 7, 8, 12])).toBe("June to August and December");
    expect(monthsText(null)).toBe("not held");
    // a short use keeps its figure: an iron's 0.14 hours a day is not 0
    expect(hoursText(0.1429).text).toBe("0.14");
    expect(hoursText(12.3).text).toBe("12.3");
  });
});

describe("What each productive use runs (every class)", () => {
  const rows = productiveRows((fixture as unknown as DemandClasses).productive!.activities);

  it("gives each activity's appliances, watts, hours a day, time of day and source tag", () => {
    const barber = rows.find((r) => r.key === "barber")!;
    expect(barber).toMatchObject({ name: "Barber", appliances: "one machine or set", watts: "150", wattsHover: "0.06 to 0.3 kW", hours: "9", window: "10:00 to 21:00", tag: "default" });
    expect(barber.appliancesHover).toMatch(/^not held as a list: the catalogue sizes the barber/);
    const mill = rows.find((r) => r.key === "hammer_mill")!;
    expect(mill.window).toBe("07:00 to 13:00 and 15:00 to 19:00");
    // a business found on the map: its type's appliances, as a list
    expect(rows.find((r) => r.key === "shop/retail_shop")).toMatchObject({ name: "Retail shop", appliances: "chest freezer 150 W, 4 lamps 10 W, phone charging, radio", watts: "350", window: "07:00 to 21:00", tag: "default" });
    // household businesses: each small type with its share
    expect(rows.find((r) => r.key === "new_entrepreneurs/retail_shop")?.name).toBe("Retail shop, 45% of household businesses");
  });

  it("words the windows and the tags as a reader reads them", () => {
    expect(windowText("00-24")).toBe("all day");
    expect(windowText("00-24;07-21;18-21")).toBe("all day and 07:00 to 21:00 and 18:00 to 21:00");
    expect(windowText(null)).toBe("not held");
    expect(qualityTag("ASSUMPTION")).toBe("default");
    expect(qualityTag("placeholder")).toBe("default");
    expect(qualityTag("literature")).toBe("proxy");
  });
});

describe("Each kind of public building", () => {
  const html = renderToStaticMarkup(<PublicKinds runId="r_x" />);

  it("says one plain line", () => {
    expect(plain(html)).toContain("Public loads are estimated per facility kind in kWh a day, not from an appliance list.");
  });

  it("gives each kind's kWh a day, its day and where its hourly shape comes from", () => {
    const kinds = [...html.matchAll(/<tr data-testid="public-kind"><th scope="row">(.*?)<\/th><td>(.*?)<\/td>/g)].map((m) => `${m[1]}: ${plain(m[2]).trim()}`);
    expect(kinds).toEqual(["Places of worship: 2", "Schools: 8"]);
    const shapes = [...html.matchAll(/data-testid="public-shape"[^>]*>(.*?)<\/span><\/td>/g)].map((m) => plain(m[1]).trim());
    // the place of worship's is the demand step's placeholder day; the school's is borrowed from RAMP
    expect(shapes).toEqual([
      "Hourly shape: assumed, not yet sourced D",
      "Hourly shape: the RAMP load model's large school timing, scaled to this facility's stated daily energy; borrowed, not measured P",
    ]);
    // each kind's day as a small line, its peak on the hover
    expect(html).toMatch(/<title>Places of worship: highest at 1[89]:00, 0\.367 kW<\/title>/);
  });

  it("words each kind of shape source in its own words", () => {
    expect(shapeWords({ measured: false, tag: "proxy", words: "", profile: "PS_school_medium" }, "school/medium")).toBe(
      "Hourly shape: the RAMP load model's medium school timing, scaled to this facility's stated daily energy; borrowed, not measured",
    );
    expect(shapeWords({ measured: false, tag: "proxy", words: "", profile: "HC_x" }, "health: Posto de Saúde")).toBe(
      "Hourly shape: the RAMP load model's Posto de Saúde timing, scaled to this facility's stated daily energy; borrowed, not measured",
    );
    expect(shapeWords({ measured: false, tag: "default", words: "", profile: "placeholder:admin" })).toBe("Hourly shape: assumed, not yet sourced");
    expect(shapeWords({ measured: false, tag: "default", words: "", profile: "REopt:FlatLoad_16_5" })).toMatch(/^Hourly shape: an assumed operating schedule \(FlatLoad 16 5\)/);
    expect(shapeWords({ measured: false, tag: null, words: "not held" })).toBeNull();
    expect(shapeName("religious/large (pinned)")).toBe("large place of worship, pinned");
    expect(kindName("admin")).toBe("Administration");
    expect(kindName("water_point")).toBe("Water point");
  });
});

describe("a facility's source as a reader names it (the reader rule)", () => {
  it("reads a known dataset by the lexicon's name, its raw name and version left to the hover", async () => {
    const { sourceName } = await import("../demandClasses");
    expect(sourceName("ingd-schools@2022-12-22")).toBe("Schools (Mozambique's national list)");
    expect(sourceName("a survey nobody named")).toBe("a survey nobody named");
    expect(sourceName(null)).toBeNull();
  });
});
