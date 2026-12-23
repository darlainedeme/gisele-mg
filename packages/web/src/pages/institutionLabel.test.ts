import { describe, expect, it } from "vitest";
import { institutionLabel } from "./institutions";

describe("institutional compounds on the community map", () => {
  it("names each kind block 2 carves out", () => {
    expect(institutionLabel("school")).toBe("A school");
    expect(institutionLabel("health")).toBe("A health unit");
    expect(institutionLabel("admin")).toBe("A government office");
    expect(institutionLabel("industrial")).toBe("An industrial site");
    expect(institutionLabel("unknown")).toBe("An institution");
  });
});
