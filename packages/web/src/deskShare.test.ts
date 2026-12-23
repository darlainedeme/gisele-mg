import { describe, expect, it, vi } from "vitest";
vi.mock("./api", () => ({ api: { assumptions: vi.fn() } }));
import { api } from "./api";
import { deskShare } from "./deskShare";

describe("Summary and the footer share input provenance", () => {
  it("reads once per run and lens without counting a user assumption as a measurement", async () => {
    vi.mocked(api.assumptions).mockResolvedValue({ rows: ["measured", "proxy", "default", "reference", "user"].map(tag => ({ tag })) } as Awaited<ReturnType<typeof api.assumptions>>);
    const a = deskShare("r_once", "planner");
    expect(deskShare("r_once", "planner")).toBe(a);
    expect(await a).toEqual({ desk: 3, total: 5 });
    await deskShare("r_once", "investor");
    expect(api.assumptions).toHaveBeenCalledTimes(2);
  });

  it("allows a retry after a failed read", async () => {
    vi.mocked(api.assumptions).mockRejectedValueOnce(new Error("unavailable"));
    await expect(deskShare("r_retry", "planner")).rejects.toThrow("unavailable");
    expect(await deskShare("r_retry", "planner")).toEqual({ desk: 3, total: 5 });
  });
});
