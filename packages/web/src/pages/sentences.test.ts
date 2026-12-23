// A record's text parts as sentences: the parts it leaves out print nothing, so a page never
// shows a stray full stop where a part is missing.
import { describe, expect, it } from "vitest";
import { sentences } from "./common";

describe("sentences", () => {
  it("joins the parts with one full stop each", () => {
    expect(sentences("one", "two", "three")).toBe("One. Two. Three.");
  });

  it("leaves out missing, empty and non-text parts", () => {
    expect(sentences(undefined, "", null, 3, "only this")).toBe("Only this.");
    expect(sentences(undefined, null)).toBe("");
  });

  it("never doubles a part's own full stop", () => {
    expect(sentences("ends here.", "  and here..  ")).toBe("Ends here. And here.");
  });
});

describe("sentences' capitals", () => {
  it("starts each part with a capital and leaves the rest as written", () => {
    expect(sentences("wind counts for none of the power floor", "MicroGridsPy re-costs it")).toBe(
      "Wind counts for none of the power floor. MicroGridsPy re-costs it.",
    );
  });
});
