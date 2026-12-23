// With lever 3 on, a kept candidate's case says it is the reference-throughput case, not its first
// years'.

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiUrl: (p: string) => p, BASE: "" }));

const { referenceWords } = await import("./pages/ProductiveV2");

describe("a lever 3 reference-throughput case", () => {
  it("names the year its figures hold from and the first years' throughput", () => {
    expect(referenceWords({ status: "reference throughput", from_year: 4, retained_throughput: 0.3 })).toBe(
      " · reference throughput, from year 4; years before at 30% of throughput",
    );
    expect(referenceWords(undefined)).toBe("");
  });
});
