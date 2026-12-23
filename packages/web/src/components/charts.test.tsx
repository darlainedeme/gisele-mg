import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { BarsH, Lines, Stack, YearChart } from "./charts";

function csv(html: string): string {
  return decodeURIComponent(/href="data:text\/csv;charset=utf-8,([^"]+)"/.exec(html)?.[1] ?? "");
}

describe("shared chart values", () => {
  it("uses the whole share scale and exports the underlying counts", () => {
    const bars = renderToStaticMarkup(<BarsH rows={[{ label: "Section 1", value: 7 }]} total={20} />);
    expect(bars).toContain(">100%</text>");
    expect(bars).toContain('data-tip="Section 1: 7, 35%"');
    expect(csv(bars)).toBe("Category,Count,Share (%)\nSection 1,7,35\n");

    const stack = renderToStaticMarkup(<Stack label="Land cover" parts={[
      { label: "Crops", value: 1, color: "--oi-blue" }, { label: "Trees", value: 3, color: "--oi-green" },
    ]} />);
    expect(stack).toContain(">100%</span>");
    expect(csv(stack)).toBe("Category,Share (%)\nCrops,25\nTrees,75\n");
  });

  it("exports each year's shares and keeps a missing observation empty", () => {
    const html = renderToStaticMarkup(<YearChart yLabel="Land cover" yMax={1} yFormat={(n) => `${n * 100}%`} series={[
      { label: "Crops", color: "--oi-blue", points: [{ year: 2020, value: 0.27 }, { year: 2021, value: null }] },
      { label: "Trees", color: "--oi-green", points: [{ year: 2020, value: 0.73 }, { year: 2021, value: 0.5 }] },
    ]} />);
    expect(html).toContain(">100%</text>");
    expect(html).toContain('data-tip="2021: Trees 50%"');
    expect(csv(html)).toBe("Year,Crops (%),Trees (%)\n2020,27,73\n2021,,50\n");
  });

  it("exports the exact stored values for each month", () => {
    const html = renderToStaticMarkup(<Lines yLabel="kWh per kWp" xLabels={[{ at: 0, text: "Jan" }, { at: 1, text: "Feb" }]}
      series={[{ label: "Typical year", color: "--oi-blue", values: [42.125, 57] }]} />);
    expect(html).toContain('data-tip="Jan: Typical year');
    expect(csv(html)).toBe("Period,Typical year (kWh per kWp)\nJan,42.125\nFeb,57\n");
  });
});
