// The household record on Demand: a page or sort click keeps the rows on show, marked busy, until
// the next page answers, and the connection-year column, which the model never draws, has no sort
// control that would only pretend.

import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
// reader mode, the default, unless a test turns the working notes on
const notes = vi.hoisted(() => ({ on: false }));
vi.mock("../workingNotes", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../workingNotes")>()),
  useWorkingNotes: () => notes.on,
}));
import { renderToStaticMarkup } from "react-dom/server";
import { HouseholdTable, sortable, type HouseholdPage, type HouseholdRow } from "./HouseholdRecord";


const row = (id: string, over: Partial<HouseholdRow> = {}): HouseholdRow => ({
  id,
  type: "25 W",
  connection_year: null,
  connected: 0.4,
  demand_kwh_month: 1.2,
  bill_usd_month: 0.168,
  ...over,
});

const data = (rows: HouseholdRow[]): HouseholdPage => ({
  status: "stored",
  basis: "Synthetic households.",
  rows,
  total: rows.length,
  year: 3,
  totals: { households: rows.length, connected: 0.8, demand_kwh_month: 2.4, bill_usd_month: 0.336 },
});

const table = (rows: HouseholdRow[], loading: boolean) =>
  renderToStaticMarkup(
    <HouseholdTable data={data(rows)} loading={loading} sort="id" descending={false} onSort={() => {}} />,
  );

describe("Household record", () => {
  it("keeps the rows it has while the next page loads, marked busy", () => {
    const rows = [row("hh_a"), row("hh_b")];
    const busy = table(rows, true);
    expect(busy).toContain('aria-busy="true"');
    expect(busy).toContain("<td>Household 1</td>");
    expect(busy).toContain("<td>Household 2</td>");
    expect(table(rows, false)).toContain('aria-busy="false"');
    // the footer names the year of the rows on show, not the one being read
    expect(busy).toContain("All households (2), year 3");
  });

  it("labels a household Household 1, 2 and so on in the order shown, its id only in working notes (lexicon part B)", () => {
    const rows = [row("hh_b"), row("hh_a")];
    const page = (first: number) =>
      renderToStaticMarkup(<HouseholdTable data={data(rows)} loading={false} sort="id" descending={false} onSort={() => {}} first={first} />);
    expect(page(0)).toContain("<td>Household 1</td><td>25 W</td>");
    expect(page(50)).toContain("<td>Household 51</td>");
    expect(page(50)).toContain("<td>Household 52</td>");
    expect(page(0)).not.toContain("hh_");
    notes.on = true;
    try {
      expect(page(0)).toContain("<td>hh_b</td>");
    } finally {
      notes.on = false;
    }
  });

  it("gives the connection-year column no sort control while no year is drawn", () => {
    const html = table([row("hh_a"), row("hh_b")], false);
    expect(html).toContain("<th>Connection year</th>");
    expect(html).not.toContain("<button>Connection year</button>");
    expect(html).toContain("<button>Type</button>");
    expect(html).toContain('<th aria-sort="ascending"><button>Household</button></th>');
    expect(sortable("connection_year", [row("hh_a")])).toBe(false);
    expect(sortable("connection_year", [row("hh_a", { connection_year: 2 })])).toBe(true);
    expect(sortable("type", [row("hh_a")])).toBe(true);
  });
});
