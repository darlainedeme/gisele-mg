// Seen and said: news leads carry headline, source, date and link, marked unverified; a source that
// does not answer says so while the rest show.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ Legend: () => null, usePageMap: () => null }));
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { SeenView } from "./Seen";
import type { Seen } from "../seen";

const SEEN: Seen = {
  text: {
    available: true,
    note: "pt.wikipedia.org not reached (HTTP 403)",
    licence: "Wikidata CC0 1.0; Wikipedia text CC BY-SA 4.0, with its article's link",
    items: [
      {
        qid: "Q2444738",
        level: "district",
        division: "Funhalouro",
        label: "Funhalouro",
        description: "district in Inhambane Province, Mozambique",
        population: null,
        population_year: null,
        link: "https://www.wikidata.org/wiki/Q2444738",
        wikipedia: { lang: "en", title: "Funhalouro District", extract: "Funhalouro District is a district of Inhambane Province.", link: "https://en.wikipedia.org/wiki/Funhalouro_District" },
      },
    ],
  },
  photos: { available: false, items: [], note: "not reached (HTTP 403)", licence: "each file's own licence" },
  news: {
    available: true,
    note: null,
    licence: "headline, source, date and link only",
    district: "Funhalouro",
    since: "2024-10-28",
    sources: {
      GDELT: { available: false, note: "not reached (HTTP 429)", count: 0, window: "last 3 months (the API's own window)" },
      GDACS: { available: true, note: null, count: 1 },
    },
    items: [
      { headline: "Tropical Cyclone CHIDO-24", source: "GDACS", via: "GDACS", date: "2024-12-10", link: "https://gdacs.org/r", unverified: true },
    ],
  },
  read_on: "2026-10-28",
  rule: { photos_radius_km: { value: 10, unit: "km", basis: "" } },
  note: "read on request and kept for the day; no step of the run reads it",
};

describe("Seen and said", () => {
  it("shows the text, the leads unverified, and why a source is missing", () => {
    const html = renderToStaticMarkup(<SeenView s={SEEN} error={null} />);
    expect(html).toContain("Funhalouro District is a district");
    expect(html).toContain("The article, in English");
    // a storm's alert code reads as its name and year (every code explained)
    expect(html).toContain("Tropical Cyclone Chido (2024)");
    expect(html).toContain(">unverified<");
    expect(html).toContain("Disaster alerts: 1 lead");
    expect(html).toContain("Photos within 10 km");
    expect(html).toContain("Nothing here enters the study");
  });

  // What failed reads plainly, the server's words on hover
  it("says plainly what did not answer, the server's words on hover", () => {
    const html = renderToStaticMarkup(<SeenView s={SEEN} error={null} />);
    // a hover says what a failure means, never a status code
    expect(html).toContain('title="The service did not answer; try again later.">One of the sources did not answer this time');
    expect(html).toContain('<span title="The service was busy; try again later.">News reports: did not answer this time</span>');
    expect(html).toContain('title="The service did not answer; try again later.">Could not be read this time.');
    expect(html).not.toMatch(/HTTP \d{3}|answered \d{3}/);
  });

  it("says in a line what each section is", () => {
    const html = renderToStaticMarkup(<SeenView s={SEEN} error={null} />);
    expect(html.match(/class="note seen-why"/g)).toHaveLength(3);
    expect(html).toContain("leads to follow up on the ground, never facts");
  });

  it("leaves out photos taken from orbit or the air, and those beyond the search radius", () => {
    const photo = { thumb: "https://example.org/thumbnail.jpg", link: null, author: null, licence: null, km: 1 };
    const orbital = { ...photo, title: "ISS020-E-33454 - View of Earth.jpg", km: null };
    const aerial = { ...photo, title: "Aerial view of the town.jpg" };
    const ground = { ...photo, title: "View of the river.jpg" };
    const far = { ...photo, title: "The bridge.jpg", km: 12 };
    const withPhotos = (items: Seen["photos"]["items"]) => renderToStaticMarkup(
      <SeenView s={{ ...SEEN, photos: { ...SEEN.photos, available: true, items } }} error={null} />,
    );
    const html = withPhotos([orbital, aerial, ground, far]);
    expect(html.match(/<img/g)).toHaveLength(1);
    expect(html).toContain(ground.title);
    for (const excluded of [orbital, aerial, far]) expect(html).not.toContain(excluded.title);
    expect(withPhotos([orbital, aerial])).toContain("No photos found near this site.");
  });

  it("says so when it could not be read, and the page still renders", () => {
    const html = renderToStaticMarkup(<SeenView s={null} error="HTTP 502" />);
    expect(html).toContain('title="The service did not answer; try again later."');
    expect(renderToStaticMarkup(<SeenView s={null} error="127.0.0.1 answered 404: not in the recording" />)).toContain('title="The service has nothing for this place."');
    expect(html).toContain("Seen and said could not be read just now. The rest of the study is unaffected");
  });
});

// A reader sees no raw source name and no item id; the names stay in How this is calculated
describe("Seen and said's words", () => {
  it("name sources by reader names, show no item id, and keep the names for How this is calculated", () => {
    const html = renderToStaticMarkup(<SeenView s={SEEN} error={null} />);
    const text = html.replace(/<[^>]+>/g, " ");
    expect(text).not.toMatch(/\b(Wikipedia|Wikidata|GDELT|ReliefWeb|GDACS|Commons)\b/);
    expect(html).not.toContain("Q2444738");
    expect(html).toContain("Disaster alerts: 1 lead");
    expect(html).toContain("(district)");
  });
});
