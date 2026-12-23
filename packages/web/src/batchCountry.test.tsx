// A batch's country shows in the Portfolio's batch picker, read from its sites; a batch from an API
// before it reads as it did.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

// the API client reads the window on import; the picker never calls it
vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { BatchPicker, batchCountry } from "./pages/PortfolioBatch";
import type { BatchSummary } from "./types";

const row = (iso3?: string | null): BatchSummary => ({
  batch_id: "b_20261027163336_moz",
  runs: 23,
  done: 22,
  failed: 1,
  created_at: "2026-10-27",
  updated_at: "2026-10-27",
  ...(iso3 === undefined ? {} : { iso3 }),
});

describe("a batch's country", () => {
  it("is named, the code where the tool has no name, several where its sites differ", () => {
    expect(batchCountry(row("MOZ"))).toBe("Mozambique");
    expect(batchCountry(row("UGA"))).toBe("Uganda");
    expect(batchCountry(row("TZA"))).toBe("TZA");
    expect(batchCountry(row(null))).toBe("several countries");
    expect(batchCountry(row())).toBeNull();
  });

  it("shows in the picker beside each batch", () => {
    const b = { batches: [row("MOZ"), { ...row(), batch_id: "b_old_000000" }], id: "b_20261027163336_moz", setId: () => undefined, table: null, error: null };
    const html = renderToStaticMarkup(<BatchPicker b={b as never} />);
    expect(html).toContain("b_20261027163336_moz · Mozambique · 23 runs, 22 done, 1 failed");
    expect(html).toContain("b_old_000000 · 23 runs, 22 done, 1 failed");
  });
});
