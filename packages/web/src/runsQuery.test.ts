// Compare two runs asks the server for the newest 50 finished runs, of studies or of every kind:
// the filters go in the query so they apply before the server's cap.
import { describe, expect, it } from "vitest";
import { runsQuery } from "./runsQuery";

describe("the runs list's query", () => {
  it("keeps Home's default list as it was and adds each filter only when asked", () => {
    expect(runsQuery(false)).toBe("");
    expect(runsQuery(true)).toBe("?internal=1");
    expect(runsQuery(false, "done")).toBe("?status=done");
    expect(runsQuery(true, "done")).toBe("?internal=1&status=done");
  });
});
