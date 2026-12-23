// the Next and Previous footer names a tab in reader words
import { describe, expect, it } from "vitest";
import { footerWords } from "./footerWords";

describe("the footer's words", () => {
  it("says a dataset's reader name, without its credit, in a tab's title", () => {
    expect(footerWords("Built on the DRE Atlas")).toBe("Built on the Settlement atlas");
    expect(footerWords("Site: Built on the DRE Atlas")).toBe("Site: Built on the Settlement atlas");
  });
  it("leaves a title with no dataset's name as it is", () => {
    expect(footerWords("Night lights")).toBe("Night lights");
    expect(footerWords("Context: Country and region")).toBe("Context: Country and region");
  });
});
