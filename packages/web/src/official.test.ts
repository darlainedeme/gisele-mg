// Public facilities from official lists: the rule that placed a building names its list and the
// year the list describes.

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./pages/maps", () => ({ usePageMap: () => undefined }));

import { ruleLabel } from "./pages/Community";

describe("the class rule's label", () => {
  it("names the official list and its year", () => {
    expect(ruleLabel("official:misau")).toBe("official list: the health ministry's facility list (2017)");
    expect(ruleLabel("official:ingd")).toBe("official list: the national school network (2022)");
    expect(ruleLabel("official:ingd:part")).toBe("official list: part of a facility in the national school network (2022)");
  });

  it("keeps the other rules' labels", () => {
    expect(ruleLabel("tag:building")).toBe("tagged: building");
    expect(ruleLabel("size:small")).toBe("size: small");
    expect(ruleLabel("manual")).toBe("your edit");
  });
});
