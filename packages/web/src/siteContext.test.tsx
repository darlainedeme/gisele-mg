// The context lines on Flags, the All indicators rows they fill, and the displacement line under
// the Risks register's security row.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { ofRun } from "./fixtures/example";
import { AroundSummary, AroundTheSite, DisplacementEvidence, NOT_FOR_COUNTRY, groupLines, plainMissing, readerText, readingOf } from "./components/AroundTheSite";
import { fillOf, lineValue, type ContextLine, type SiteContext } from "./siteContext";

const L = (over: Partial<ContextLine>): ContextLine => ({
  key: "x",
  label: "X",
  value: null,
  unit: null,
  text: "",
  tag: "proxy",
  source: "src",
  date: null,
  available: true,
  note: null,
  ...over,
});

const CTX: SiteContext = {
  lines: [
    L({ key: "money.mobile_money_share", label: "People aged 15 and over with a mobile money account", value: 45.721, unit: "%", text: "45.7% of people aged 15 and over had a mobile money account in 2024 (Findex, national)", source: "World Bank, Global Findex Database", date: "2024" }),
    L({ key: "money.places_10km", label: "Banks, ATMs and money transfer places nearby", value: 0, unit: "places", text: "none mapped within 10 km; OpenStreetMap and Overture map few agents in rural areas" }),
    L({ key: "access.tt_town_10k", label: "Travel time to a town of 10,000 or more", available: false, tag: null, note: "no travel-time precompute for this country" }),
    L({ key: "access.port_km", label: "Distance to the nearest port", value: 412.3, unit: "km", text: "412 km to the nearest port (AfTS-Db)" }),
    L({ key: "access.road_surface", label: "The access road", value: "unpaved tertiary road", text: "unpaved tertiary road, 40 m from the site" }),
    L({ key: "security.displacement", label: "Displaced people in the district", value: 3096, unit: "people", tag: "measured", text: "3,096 internally displaced people and 0 returnees counted at 9 locations in Funhalouro district (IOM DTM round 23, Oct to Dec 2025)" }),
  ],
  district: { name: "Funhalouro", matched: true },
  rule: {},
  code_version: "site-context/1",
  note: "",
};

describe("the site's context lines", () => {
  it("list each line with its value and tag, and an unavailable one with its note", () => {
    // Around the site and Activity nearby take the groups between them
    const html = renderToStaticMarkup(<AroundTheSite ctx={CTX} error={null} />) + renderToStaticMarkup(<AroundTheSite ctx={CTX} error={null} rest />);
    expect(html).toContain("Around the site");
    expect(html).toContain("Activity nearby");
    expect(html).toContain("45.7%");
    expect(html).toContain('class="tag proxy"');
    expect(html).toContain('class="tag measured"');
    // the server's note means, on hover, what it means to a reader
    expect(html).toContain('title="The tool has no copy of this source for this country yet.">Not yet available for this country.');
    expect(html).toContain("none mapped within 10 km");
    expect(html).toContain('title="World Bank, Global Findex Database, 2024"');
  });

  it("group the tab's lines by nearby places and services", () => {
    const groups = groupLines(CTX.lines);
    expect(groups.map(([name]) => name)).toEqual(["Money and phones", "Getting there and services", "Displacement"]);
    expect(groups[1][1].map((l) => l.key)).toEqual(["access.tt_town_10k", "access.port_km", "access.road_surface"]);
    const html = renderToStaticMarkup(<AroundTheSite ctx={CTX} error={null} />);
    expect(html).toContain(">Money and phones<span class=\"around-why\">How people could pay");
  });

  // Each figure once, and a plain empty state with the server's words on hover
  it("give each line's figure once, and say plainly what is missing", () => {
    const at = (key: string) => CTX.lines.find((l) => l.key === key)!;
    expect(readingOf(at("money.mobile_money_share"))).toEqual({ figure: "45.7%", rest: readerText(at("money.mobile_money_share").text).slice("45.7%".length) });
    // the figure as the sentence writes it, where the page would round it otherwise
    expect(readingOf({ ...at("money.mobile_money_share"), value: 5.0, unit: "h", text: "5.0 h by road to a town of 100,000 or more" })).toEqual({ figure: "5.0 h", rest: " by road to a town of 100,000 or more" });
    // a sentence that does not open with the figure reads alone
    expect(readingOf({ ...at("money.mobile_money_share"), value: 0, unit: "places", text: "none mapped within 10 km" })).toEqual({ figure: null, rest: "none mapped within 10 km" });
    expect(plainMissing("no travel-time precompute for this country")).toBe(NOT_FOR_COUNTRY);
    expect(plainMissing("no MAP mirror here")).toBe(NOT_FOR_COUNTRY);
    expect(plainMissing("Overture places not read")).toBe("Could not be read for this site this time.");
    expect(plainMissing("not assessed in DTM round 23")).toBe("Not assessed in DTM round 23.");
    const html = renderToStaticMarkup(<AroundTheSite ctx={CTX} error={null} />);
    expect(html.split("45.7%").length - 1).toBe(1);
    expect(html).toContain('title="The tool has no copy of this source for this country yet.">Not yet available for this country.');
  });

  it("point to the tab from Flags, with how many lines were read", () => {
    const html = renderToStaticMarkup(<AroundSummary ctx={CTX} error={null} open={() => undefined} />);
    expect(html).toContain("5 of 6 lines read");
    expect(html).toContain("See them grouped");
    expect(renderToStaticMarkup(<AroundSummary ctx={null} error={null} open={() => undefined} />)).toContain("Reading the site");
  });

  it("say they are reading, or why they failed, and never hold the tab", () => {
    expect(renderToStaticMarkup(<AroundTheSite ctx={null} error={null} />)).toContain("Reading the site");
    expect(renderToStaticMarkup(<AroundTheSite ctx={null} error="HTTP 502" />)).toContain("could not be read (HTTP 502)");
  });

  it("fill block 1's not-yet rows with '(read on request)', and leave them when absent", () => {
    expect(fillOf("place.mobile_adoption", CTX)).toBe("45.7% (read on request)");
    expect(fillOf("logistics.route", CTX)).toBe("412 km; unpaved tertiary road (read on request)");
    expect(fillOf("place.mobile_adoption", null)).toBeNull();
    expect(fillOf("place.economic_mass", CTX)).toBeNull(); // no mass line: the row stays not yet
    const mass = { ...CTX, lines: [...CTX.lines, L({ key: "economy.mass_ghijklm_10km", value: 32.2, unit: "CCG units" }), L({ key: "economy.mass_ghijklm_50km", value: 9732.4, unit: "CCG units" }), L({ key: "economy.mass_cdef_10km", value: 0, unit: "CCG units" })] };
    expect(fillOf("place.economic_mass", mass)).toBe("32 / 9732 CCG units of market services within 10, 50 km (read on request)");
    expect(fillOf("people.population", CTX)).toBeNull();
    expect(lineValue(CTX.lines[2])).toBe("not available");
    expect(lineValue(L({ value: 0.311, unit: "h" }))).toBe("0.3 h");
    expect(lineValue(L({ value: 22.4, unit: "min" }))).toBe("22 min");
  });

  it("show the displacement line under the security row", () => {
    expect(renderToStaticMarkup(<DisplacementEvidence ctx={CTX} />)).toContain("3,096 internally displaced people");
    const none = { ...CTX, lines: [L({ key: "security.displacement", available: false, note: "not assessed in DTM round 23 (not the same as no one displaced)" })] };
    expect(renderToStaticMarkup(<DisplacementEvidence ctx={none} />)).toContain("not assessed in DTM round 23");
    expect(renderToStaticMarkup(<DisplacementEvidence ctx={null} />)).toBe("");
  });
});

// A reader sees no raw source name in a line's sentence
describe("Around the site's sentences", () => {
  const RAW = /\b(Findex|OpenStreetMap|Overture|OpenCelliD|AfTS-Db|Malaria Atlas|WPdx|IATI|IOM|DTM|CCG)\b/;
  it("name their sources by reader names", () => {
    const said = ofRun<{ lines: { text: string }[] }>("/site-context").lines.filter((l) => l.text);
    expect(said.length).toBeGreaterThan(0);
    for (const l of said) expect(readerText(l.text), l.text).not.toMatch(RAW);
    expect(readerText("no tower mapped within 10 km; the nearest 142.5 km away. OpenCelliD maps 786 cells in Mozambique, few of them rural")).toBe(
      "no tower mapped within 10 km; the nearest 142.5 km away. The open list of phone masts holds 786 masts in Mozambique, few of them rural",
    );
  });
});
