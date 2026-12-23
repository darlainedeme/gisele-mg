import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { WorkingNotesSwitch, workingNotes } from "./workingNotes";

// The switch is off by default and renders anywhere, markup included
describe("Show working notes", () => {
  it("is off by default, and renders to markup", () => {
    expect(workingNotes()).toBe(false);
    const html = renderToStaticMarkup(<WorkingNotesSwitch explain />);
    expect(html).toContain('role="switch"');
    expect(html).not.toContain("checked");
    expect(html).toContain("Show working notes");
  });
});
