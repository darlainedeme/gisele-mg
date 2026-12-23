import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { fill, rowsFor } from "./narrative";
import { studiesFigures } from "./pages/Home";
import { switchFigures } from "./pages/Options";
import type { Study } from "./types";
import type { Switch, WiredSwitch } from "./options";

const study = (name: string | null, last_run_at: string | null) => ({ name, last_run_at }) as unknown as Study;

describe("Home, Studies", () => {
  it("counts the studies and names the one run last, with its date", () => {
    const values = studiesFigures([study("Millbrook", "2026-11-21T18:46:53Z"), study("Riverbend", "2026-11-23T10:46:12Z"), study("Marlow", null)]);
    expect(values).toEqual({ n_studies: "3", study_name: "Riverbend", date: "23 November 2026" });
    expect(fill(rowsFor("home", "studies")[0].shows, values ?? {})).toBe("You have 3 studies; the latest is Riverbend, run on 23 November 2026.");
    expect(studiesFigures([])).toBeNull();
    expect(studiesFigures([study("Marlow", null)])).toBeNull();
  });
});

describe("Study options, What the study may do", () => {
  const sw = (id: string, key: string): WiredSwitch =>
    ({ id, state: "wired", source: { key }, read: (c: { value: (k: string) => unknown }) => c.value(key) }) as unknown as WiredSwitch;
  const all = [sw("wind", "wind_on"), sw("hydro", "hydro_on"), { id: "later", state: "planned" } as unknown as Switch];
  const rows: Record<string, { default: unknown }> = { wind_on: { default: "on" }, hydro_on: { default: "on" } };

  it("counts the switches that change the study and those set away from their default", () => {
    const values = switchFigures(all, { row: (k) => rows[k], valueOf: (s) => (s.id === "hydro" ? "off" : "on") });
    expect(values).toEqual({ n_switches: "2", n_on: "1" });
    expect(fill(rowsFor("options", "what-the-study-may-do")[0].shows, values ?? {})).toBe("1 of the study's 2 switches are on; the others keep the default design.");
  });

  it("says nothing until the run's rows are read", () => {
    expect(switchFigures(all, { row: () => undefined, valueOf: () => "on" })).toBeNull();
  });
});
