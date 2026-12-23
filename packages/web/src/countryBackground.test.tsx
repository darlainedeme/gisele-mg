import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { COUNTRY_BACKGROUND, backgroundFor } from "./content/countryBackground";
import { BackgroundLink, BackgroundText } from "./pages/Risks";
import { Drawer } from "./components/Drawer";
import type { RiskRow } from "./types";

vi.mock("./api", () => ({ apiUrl: (p: string) => p, api: {} }));

// The Risks register's country background for Mozambique
const row = (id: string, item: string) => ({ id, item }) as unknown as RiskRow;

describe("country background", () => {
  it("stands behind its register rows, once each", () => {
    expect(
      Object.fromEntries(COUNTRY_BACKGROUND.MOZ.map((b) => [b.title, b.rows])),
    ).toEqual({
      "Grid arrival": ["grid_arrival"],
      Currency: ["currency"],
      Regulation: ["regulatory", "tariff_cap"],
      Climate: ["cyclone", "flood", "access"],
      Security: ["security"],
      Demand: ["payment"],
    });
    const ids = COUNTRY_BACKGROUND.MOZ.flatMap((b) => b.rows);
    expect(new Set(ids).size).toBe(ids.length);
    expect(backgroundFor("MOZ", "tariff_cap")?.title).toBe("Regulation");
    expect(backgroundFor("MOZ", "access")?.title).toBe("Climate");
    expect(backgroundFor("MOZ", "theft")).toBeNull();
    // no other country has one written yet, and a site with no country reads none
    expect(backgroundFor("UGA", "currency")).toBeNull();
    expect(backgroundFor(null, "currency")).toBeNull();
  });

  it("keeps every fact with its sources, in plain punctuation", () => {
    for (const b of COUNTRY_BACKGROUND.MOZ) {
      expect(b.sources.length, b.title).toBeGreaterThan(0);
      expect(b.text.split(/\s+/).length, b.title).toBeLessThanOrEqual(100);
      for (const s of [b.title, b.text, ...b.sources])
        expect(s).not.toMatch(/\u2014/);
    }
  });

  it("is a link on a matching row, and nothing on another row or in another country", () => {
    const open = () => undefined;
    const html = renderToStaticMarkup(
      <BackgroundLink
        row={row("cyclone", "Cyclone")}
        country="MOZ"
        open={open}
      />,
    );
    expect(html).toContain(">Country background</button>");
    expect(html).toContain('aria-label="Country background for Cyclone"');
    expect(html).not.toContain("<details");
    expect(
      renderToStaticMarkup(
        <BackgroundLink
          row={row("theft", "Theft")}
          country="MOZ"
          open={open}
        />,
      ),
    ).toBe("");
    expect(
      renderToStaticMarkup(
        <BackgroundLink
          row={row("cyclone", "Cyclone")}
          country="UGA"
          open={open}
        />,
      ),
    ).toBe("");
  });

  it("opens in the drawer with the text, the country named and every source listed", () => {
    const b = backgroundFor("MOZ", "grid_arrival")!;
    // the drawer's shell as BackgroundDrawer draws it, at the app's root (a portal the server
    // renderer cannot draw, so the shell is drawn here around the same text)
    const html = renderToStaticMarkup(
      <Drawer
        title={`Country background: ${b.title}`}
        onClose={() => undefined}
      >
        <BackgroundText background={b} country="MOZ" />
      </Drawer>,
    );
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-label="Country background: Grid arrival"');
    expect(html).toContain("Mozambique as a whole, not this site.");
    expect(html).toContain("at least 180 days&#x27; notice");
    expect(html.match(/<li>/g)).toHaveLength(4);
    expect(html).toContain("<li>JICA evaluation, May 2023, p. 3</li>");
  });
});
