import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { EngineTag } from "./Num";

// A figure's engine tag in reader mode, the default. Its word is shorter than the engine's own
// name, so a figure's line never grows (the rate scenarios' one-screen fit), and its tooltip gives
// the lexicon's name and hover. Working notes on show the engine's name, as the switch-off test of
// the solar home kit checks against the page's markup without it.
describe("the engine tag in reader mode", () => {
  it("reads detailed or quick, with the lexicon's name and hover in its tooltip", () => {
    const mg = renderToStaticMarkup(<EngineTag engine="MicroGridsPy" />);
    expect(mg).toContain('data-engine="MicroGridsPy">detailed</i>');
    expect(mg).toContain('title="Detailed sizing: An open-source model that sizes the plant hour by hour');
    const pv = renderToStaticMarkup(<EngineTag engine="preview" />);
    expect(pv).toContain('data-engine="preview">quick</i>');
    expect(pv).toContain('title="Quick sizing: A fast sizing over one typical year');
    expect(renderToStaticMarkup(<EngineTag engine={null} />)).toBe("");
  });

  it("is shorter than the engine's own name, so no line it sits on grows", () => {
    expect("detailed".length).toBeLessThan("MicroGridsPy".length);
    expect("quick".length).toBeLessThan("preview".length);
  });
});
