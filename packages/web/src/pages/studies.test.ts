import { describe, expect, it } from "vitest";
import { CARDS_PER_PAGE, NO_FILTER, cardPage, filterChoices, filterStudies, recentStudies } from "./studies";
import type { Study } from "../types";

const row = (over: Partial<Study>): Study => ({
  site_id: "s",
  site_hash: null,
  name: null,
  iso3: "MOZ",
  admin1: null,
  admin2: null,
  admin3: null,
  area_km2: null,
  entry_mode: "draw",
  created_at: "2026-09-28T10:00:00Z",
  run_count: 1,
  last_run_at: null,
  last_run: null,
  last_status: null,
  ...over,
});

describe("Home's study cards", () => {
  const rows = [
    row({ site_id: "a", name: "Example village", admin1: "Inhambane", admin2: "Funhalouro", last_run_at: "2026-09-29T20:00:00Z" }),
    row({ site_id: "b", name: "Fairview", admin1: "Inhambane", admin2: "Funhalouro", last_run_at: "2026-09-29T22:00:00Z" }),
    row({ site_id: "c", name: "Riverbend (North)", admin1: "Cabo Delgado", admin2: "Balama", last_run_at: "2026-10-06T03:09:00Z" }),
    row({ site_id: "d", name: "Lichinga", admin1: "Niassa", created_at: "2026-09-27T09:00:00Z" }),
  ];

  it("puts the most recently run first, a study never run by when it was made", () => {
    expect(recentStudies(rows, "").map((r) => r.site_id)).toEqual(["c", "b", "a", "d"]);
  });

  it("finds every word searched for in the name, country, province or district", () => {
    expect(recentStudies(rows, "inhambane").map((r) => r.site_id)).toEqual(["b", "a"]);
    expect(recentStudies(rows, "funhalouro fairview").map((r) => r.site_id)).toEqual(["b"]);
    expect(recentStudies(rows, "  BALAMA ").map((r) => r.site_id)).toEqual(["c"]);
    expect(recentStudies(rows, "moz niassa").map((r) => r.site_id)).toEqual(["d"]);
    expect(recentStudies(rows, "beira")).toEqual([]);
  });

  it("shows six to a page, the page kept within the pages there are", () => {
    const many = Array.from({ length: 14 }, (_, i) => i);
    expect(CARDS_PER_PAGE).toBe(6);
    expect(cardPage(many, 0)).toEqual({ page: 0, pages: 3, rows: [0, 1, 2, 3, 4, 5], from: 1, to: 6 });
    expect(cardPage(many, 2)).toEqual({ page: 2, pages: 3, rows: [12, 13], from: 13, to: 14 });
    expect(cardPage(many, 9).page).toBe(2);
    expect(cardPage([], 0)).toEqual({ page: 0, pages: 1, rows: [], from: 0, to: 0 });
  });
});

// Home filters by country, province and district, each menu offering only what finds a study
describe("Home's filters", () => {
  const s = (name: string, iso3: string, admin1: string, admin2: string) => ({ name, iso3, admin1, admin2 }) as unknown as Study;
  const rows = [
    s("Riverbend", "MOZ", "Cabo Delgado", "Balama"),
    s("Millbrook", "MOZ", "Zambézia", "Millbrook"),
    s("Kisii", "KEN", "Kisii", "Kitutu"),
  ];

  it("keep the studies every part set matches", () => {
    expect(filterStudies(rows, NO_FILTER)).toHaveLength(3);
    expect(filterStudies(rows, { ...NO_FILTER, country: "MOZ" }).map((r) => r.name)).toEqual(["Riverbend", "Millbrook"]);
    expect(filterStudies(rows, { country: "MOZ", province: "Zambézia", district: "" }).map((r) => r.name)).toEqual(["Millbrook"]);
    expect(filterStudies(rows, { country: "KEN", province: "Zambézia", district: "" })).toEqual([]);
  });

  it("offer each menu's choices within the parts above it, sorted", () => {
    expect(filterChoices(rows, NO_FILTER)).toEqual({
      countries: ["KEN", "MOZ"],
      provinces: ["Cabo Delgado", "Kisii", "Zambézia"],
      districts: ["Balama", "Kitutu", "Millbrook"],
    });
    const moz = filterChoices(rows, { ...NO_FILTER, country: "MOZ" });
    expect(moz.provinces).toEqual(["Cabo Delgado", "Zambézia"]);
    expect(filterChoices(rows, { country: "MOZ", province: "Cabo Delgado", district: "" }).districts).toEqual(["Balama"]);
  });
});
