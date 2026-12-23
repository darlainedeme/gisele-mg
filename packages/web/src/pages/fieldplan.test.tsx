import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { renderToStaticMarkup } from "react-dom/server";
import { SwingBar, fieldHref } from "./FieldPlan";
import { pageHash, parseHash } from "../route";

describe("field plan page", () => {
  it("has its own address", () => {
    expect(pageHash("fieldplan", null, "r_1")).toBe("#/fieldplan/what-to-check-in-order/r_1");
    expect(parseHash("#/fieldplan/r_1")).toEqual({ page: "fieldplan", tab: null, run: "r_1" });
  });

  it("draws the swing bar against the largest score, and says when there is no number", () => {
    expect(renderToStaticMarkup(<SwingBar score={50} max={200} />)).toContain("width:25%");
    expect(renderToStaticMarkup(<SwingBar score={null} max={200} />)).toContain("no number");
  });

  it("links the downloads to the run's field plan", () => {
    expect(fieldHref("r_1", "forms/household.xlsx", { lang: "pt" })).toContain("/api/runs/r_1/fieldplan/forms/household.xlsx?lang=pt");
  });
});
