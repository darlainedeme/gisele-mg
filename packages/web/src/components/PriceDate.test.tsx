import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { OLD_PRICE, PriceDate, PriceDatesContext, benchmarkPriceKey, priceDateStale, priceDateText, priceKey } from "./PriceDate";
import { FieldTree } from "./ui";
import { BarsH } from "./charts";

const runDate = "2026-10-20T12:00:00Z";
const source = (date: string | null) => ({ date, source: "synthetic pump price source" });

describe("dated prices", () => {
  it("shows a fresh price's source date beside the unchanged value", () => {
    const html = renderToStaticMarkup(
      <PriceDatesContext.Provider value={{ runDate, sources: { diesel_usd_l: source("2026-09-22") } }}>
        <span>1.82 USD/l<PriceDate price="diesel_usd_l" /></span>
      </PriceDatesContext.Provider>,
    );
    expect(html).toContain("1.82 USD/l");
    expect(html).toContain("source 2026-09-22");
    expect(html).not.toContain("price-date old");
  });

  it("marks an old price against the run date by its date, regardless of today's clock", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2030-01-01"));
    try {
      const html = renderToStaticMarkup(
        <PriceDatesContext.Provider value={{ runDate, sources: { petrol_usd_l: source("2026-05-07") } }}>
          <span>1.434 USD/l<PriceDate price="petrol_usd_l" /></span>
        </PriceDatesContext.Provider>,
      );
      expect(html).toContain("1.434 USD/l");
      expect(html).toContain('class="price-date old"');
      expect(html).toContain(`title="synthetic pump price source, ${OLD_PRICE}"`);
      expect(html).toContain("source 2026-05-07</small>");
      expect(html).not.toContain("stale");
      expect(priceDateStale(source("2026-09-22"), runDate)).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it("prints date unknown for an undated price and for older servers", () => {
    expect(priceDateText(source(null))).toBe("date unknown");
    expect(priceDateText(source("not a date"))).toBe("date unknown");
    expect(renderToStaticMarkup(<PriceDate price="fx_per_usd" />)).toContain("date unknown");
  });

  it("is fresh at 90 calendar days and old at 91, independent of time of day", () => {
    expect(priceDateStale(source("2026-07-22"), runDate)).toBe(false);
    expect(priceDateStale(source("2026-07-21"), runDate)).toBe(true);
    expect(priceDateStale(source("2026-07-22"), "2026-10-20T23:59:59Z")).toBe(false);
  });

  it("preserves partial dates and rejects impossible dates", () => {
    expect(priceDateText(source("2019-03"))).toBe("source 2019-03");
    expect(priceDateStale(source("2019-03"), runDate)).toBe(true);
    expect(priceDateStale(source("2026-07"), runDate)).toBe(false);
    expect(priceDateText(source("2026-02-30"))).toBe("date unknown");
    expect(priceDateText(source("2026-13"))).toBe("date unknown");
    expect(priceDateStale(source("2026-10-21"), runDate)).toBe(false);
    expect(priceDateStale(source("2026-01-01"))).toBe(false);
  });

  it("shows a benchmark's date below its bar without truncating the date", () => {
    const label = "National grid standard residential tariff";
    const date = "source 2019-03";
    const html = renderToStaticMarkup(<BarsH rows={[{ label, value: 0.104, note: date }]} unit="USD/kWh" />);
    expect(html).toContain('class="price-date"');
    expect(html).toContain(date);
    expect(html).toContain("0.104 USD/kWh");
  });

  it("maps prices in Context, Assumptions and outputs without dating computed tariffs", () => {
    for (const key of ["regulation.diesel", "regulation.petrol", "regulation.utility_tariff_local", "country.fx_per_usd", "country.petrol_usd_l", "block6.diesel_usd_l"]) {
      expect(priceKey(key), key).not.toBeNull();
    }
    expect(priceKey("tariff_usd_kwh")).toBeNull();
    expect(priceKey("fx_path")).toBeNull();
    expect(priceKey("cap")).toBeNull();
    expect(benchmarkPriceKey("cap")).toBe("cap");
    const data = { fx0: 63.82, diesel_usd_l: 1.82, tariff_usd_kwh: 0.5 };
    const before = JSON.stringify(data);
    const html = renderToStaticMarkup(
      <PriceDatesContext.Provider value={{ runDate, sources: { fx_per_usd: source("2026-09-22"), diesel_usd_l: source("2026-05-07") } }}>
        <FieldTree data={data} />
      </PriceDatesContext.Provider>,
    );
    expect(html).toContain("source 2026-09-22");
    expect(html).toContain("source 2026-05-07");
    expect(html.match(/class="price-date( old)?"/g)).toHaveLength(2);
    expect(JSON.stringify(data)).toBe(before);
  });
});
