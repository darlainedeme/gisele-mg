import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { fileName, ticks, toCsv, topOf } from "./frame";
import { BarChart, DistanceChart, Donut, LineChart, RankStrip, Sankey, SparkTile, Treemap, Waterfall, labelledAt, labelledX, rankOf, squarify } from "./kit";

// Every chart states its finding, gives exact values on hover and tap, offers its data as a CSV and
// carries a table a screen reader reads
function csvOf(html: string): string {
  const m = /href="data:text\/csv;charset=utf-8,([^"]+)"/.exec(html);
  expect(m, "a CSV link").not.toBeNull();
  return decodeURIComponent((m as RegExpExecArray)[1].replace(/&amp;/g, "&"));
}

function tips(html: string): string[] {
  return [...html.matchAll(/data-tip="([^"]*)"/g)].map((m) => m[1].replace(/&#x27;/g, "'").replace(/&amp;/g, "&"));
}

describe("the chart kit's frame", () => {
  it("writes a CSV, quoting where a cell needs it", () => {
    expect(toCsv({ name: "x", header: ["", "kWh"], rows: [["a, b", 1.5], ['say "hi"', null]] })).toBe(
      ',kWh\n"a, b",1.5\n"say ""hi""",\n',
    );
    expect(fileName("Who uses the power: households take 70%")).toBe("who-uses-the-power-households-take-70");
  });

  it("leaves out every column that locates a place, and keeps every value", () => {
    const html = renderToStaticMarkup(
      <BarChart
        title="Loads by building"
        categories={["b1", "b2"]}
        series={[
          { label: "lat", values: [-16.23, -16.2] },
          { label: "Longitude", values: [35.3, 35.31] },
          { label: "x", values: [1234, 1235] },
          { label: "y", values: [5678, 5679] },
          { label: "Energy", values: [0.26, 1.5] },
        ]}
        unit="kWh"
      />,
    );
    expect(csvOf(html)).toBe(",Energy (kWh)\nb1,0.26\nb2,1.5\n");
    // every other kind of position, with or without a unit
    const header = ["", "Latitude (°)", "lng", "coordinates", "geometry", "centroid", "households"];
    expect(toCsv({ name: "x", header, rows: [["a", 1, 2, "[1, 2]", "{}", "c", 3]] })).toBe(",households\na,3\n");
    // a lone x is a curve's, and stays
    expect(toCsv({ name: "x", header: ["", "x"], rows: [["a", 0.42]] })).toBe(",x\na,0.42\n");
  });
});

describe("the chart kit's charts", () => {
  it("bars: a mark a value, its exact value on hover, the title and the CSV", () => {
    const html = renderToStaticMarkup(
      <BarChart
        title="Households use most of the energy"
        categories={["Households", "Businesses", "Public"]}
        series={[{ label: "Energy", values: [12345.6, 2300, 410] }]}
        unit="kWh"
      />,
    );
    expect(html).toContain("<figcaption class=\"ck-title\">Households use most of the energy</figcaption>");
    expect(tips(html)).toEqual(["Households: 12,346 kWh", "Businesses: 2300 kWh", "Public: 410 kWh"]);
    expect(csvOf(html)).toBe(",Energy (kWh)\nHouseholds,12345.6\nBusinesses,2300\nPublic,410\n");
    expect(html).toContain("Download data (CSV)");
    // the table a screen reader reads
    expect(html).toContain('<div class="ck-sr"><table><caption>Households use most of the energy</caption>');
  });

  it("stacked bars name each part in its tip", () => {
    const html = renderToStaticMarkup(
      <BarChart
        title="Demand grows every year"
        categories={["1", "2"]}
        series={[
          { label: "Households", values: [10, 12] },
          { label: "Businesses", values: [2, 3] },
        ]}
        stacked
        vertical
        unit="MWh"
      />,
    );
    expect(tips(html)).toEqual(["1, Households: 10 MWh", "1, Businesses: 2 MWh", "2, Households: 12 MWh", "2, Businesses: 3 MWh"]);
  });

  it("lines: one hover band an x, each with every series's value", () => {
    const html = renderToStaticMarkup(
      <LineChart
        title="Night lights rise after 2015"
        x={[2013, 2014, 2015]}
        series={[
          { label: "Site", values: [1, null, 3] },
          { label: "District", values: [2, 2.5, 3.5] },
        ]}
        unit="nW"
      />,
    );
    expect(tips(html)).toEqual(["2013: Site 1 nW; District 2 nW", "2014: Site no value; District 2.5 nW", "2015: Site 3 nW; District 3.5 nW"]);
  });

  it("a flat series (a site never lit, every value 0) reads 0 to 1, every tick inside the chart", () => {
    expect(ticks(0, 1e-9, 4).every((v) => v <= 1e-9 * (1 + 1e-6))).toBe(true);
    expect(topOf(0, 0)).toBe(1);
    expect(topOf(0, 3)).toBe(3);
    const html = renderToStaticMarkup(<LineChart title="No year lit by night lights to 2025" x={[2023, 2024, 2025]} series={[{ label: "Li", values: [0, 0, 0] }]} unit="DN" />);
    const labels = [...html.matchAll(/class="ck-tick"[^>]*y="([-\d.]+)"[^>]*text-anchor="end">([^<]*)</g)].map((m) => ({ y: Number(m[1]), text: m[2] }));
    expect(labels.map((l) => l.text)).toEqual(["0", "0.25", "0.5", "0.75", "1"]);
    expect(labels.every((l) => l.y > 0 && l.y < 190)).toBe(true);
  });

  it("x's at their values: a fee of 0 to 300 USD places each point by its value, labels a width apart", () => {
    // Demand's Uptake: the fee steps are 5, 10 and up to 100 apart
    const fee = [0, 5, 10, 20, 40, 60, 80, 100, 150, 200, 300];
    const html = renderToStaticMarkup(
      <LineChart title="Share connecting" x={fee.map(String)} xAt={fee} series={[{ label: "P50", values: fee.map((f) => 50 - f / 10) }]} unit="%" />,
    );
    const xs = [...html.matchAll(/class="ck-tick" x="([-\d.]+)"[^>]*text-anchor="middle">(\d+)</g)].map((m) => ({ x: Number(m[1]), fee: Number(m[2]) }));
    expect(xs.at(-1)?.fee).toBe(300);
    for (let i = 1; i < xs.length; i++) expect(xs[i].x - xs[i - 1].x).toBeGreaterThanOrEqual(34);
    // 150 sits halfway between 0 and 300, as its value says, not at its slot (the ninth of eleven)
    const at = (f: number) => xs.find((t) => t.fee === f)?.x;
    const x0 = 42;
    const x300 = at(300) as number;
    if (at(150) !== undefined) expect(at(150)).toBeCloseTo(x0 + (x300 - x0) / 2, 1);
    // the hover bands cover the plot from edge to edge with no gap
    const bands = [...html.matchAll(/class="ck-hover" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"/g)].map((m) => [Number(m[1]), Number(m[2])]);
    expect(bands).toHaveLength(fee.length);
    for (let i = 1; i < bands.length; i++) expect(bands[i][0]).toBeCloseTo(bands[i - 1][0] + bands[i - 1][1], 6);
    // the first and the last always show, so the axis says where it starts and ends
    expect(xs[0]?.fee).toBe(0);
    expect([0, 1, 2, 3, 4].filter(labelledAt([0, 10, 20, 100, 200]))).toEqual([0, 3, 4]);
  });

  it("x labels: the last always shows, and no two sit closer than a label's width", () => {
    // GHSL's twelve epochs, 1975 to 2030: the last used to be forced in beside 2025
    const years = [1975, 1980, 1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025, 2030];
    const html = renderToStaticMarkup(<LineChart title="Built-up area" x={years} series={[{ label: "area", values: years.map((_, i) => i) }]} unit="ha" />);
    const xs = [...html.matchAll(/class="ck-tick" x="([-\d.]+)"[^>]*text-anchor="middle">(\d{4})</g)].map((m) => ({ x: Number(m[1]), year: m[2] }));
    expect(xs.at(-1)?.year).toBe("2030");
    expect(xs.map((t) => t.year)).not.toContain("2025");
    for (let i = 1; i < xs.length; i++) expect(xs[i].x - xs[i - 1].x).toBeGreaterThanOrEqual(34);
    const one = labelledX(1, Infinity);
    expect(one(0)).toBe(true);
    const many = labelledX(21, 348 / 20);
    expect([...Array(21).keys()].filter(many).map((i) => 2015 + i)).toEqual([2017, 2020, 2023, 2026, 2029, 2032, 2035]);
  });

  it("distances: nearest first, on a log axis, each row's figures in its tip and its CSV row", () => {
    const html = renderToStaticMarkup(
      <DistanceChart
        title="Nearest: the predicted MV line, 7.1 km from the site's centre"
        rows={[
          { label: "Connection point", centre: 133.2, edge: 132.7, kind: "mapped" },
          { label: "MV line", centre: 7.11, edge: 6.5, kind: "predicted" },
          { label: "Substation", centre: null, edge: null, kind: "mapped" },
        ]}
      />,
    );
    expect(tips(html)).toEqual([
      "MV line (predicted): 7.11 km from the site's centre, 6.5 km from its edge",
      "Connection point (mapped): 133.2 km from the site's centre, 132.7 km from its edge",
    ]);
    // the decades of the axis, and each row's figure at its end
    for (const t of ["0.1 km", "1 km", "10 km", "100 km", "7.1 km", "133 km"]) expect(html).toContain(`>${t}<`);
    expect(csvOf(html).trim().split("\n")).toEqual([",kind,from the centre (km),from the edge (km)", "MV line,predicted,7.11,6.5", "Connection point,mapped,133.2,132.7"]);
  });

  it("a donut: a slice a positive part, with its share", () => {
    const html = renderToStaticMarkup(
      <Donut title="Solar pays for most" parts={[{ label: "PV", value: 75 }, { label: "Battery", value: 25 }, { label: "Wind", value: 0 }]} unit="USD" />,
    );
    expect(tips(html)).toEqual(["PV: 75 USD, 75%", "Battery: 25 USD, 25%"]);
  });

  it("a treemap fills its rectangle, each box its share of the area", () => {
    const boxes = squarify(
      [6, 6, 4, 3, 2, 2, 1].map((v, i) => ({ label: `p${i}`, value: v, color: "red" })),
      600,
      400,
    );
    const area = boxes.reduce((a, b) => a + b.w * b.h, 0);
    expect(area).toBeCloseTo(600 * 400, 6);
    for (const b of boxes) {
      expect(b.w * b.h).toBeCloseTo((b.value / 24) * 600 * 400, 6);
      expect(b.x).toBeGreaterThanOrEqual(-1e-9);
      expect(b.y).toBeGreaterThanOrEqual(-1e-9);
      expect(b.x + b.w).toBeLessThanOrEqual(600 + 1e-6);
      expect(b.y + b.h).toBeLessThanOrEqual(400 + 1e-6);
    }
    const html = renderToStaticMarkup(<Treemap title="Panels are the largest cost" items={[{ label: "PV", value: 3 }, { label: "Poles", value: 1 }]} unit="USD" />);
    expect(tips(html)).toEqual(["PV: 3 USD, 75%", "Poles: 1 USD, 25%"]);
  });

  it("a treemap can show full group labels and preserve a reported percentage denominator", () => {
    const html = renderToStaticMarkup(<Treemap title="Capital shares" items={[{ label: "Development and installation", value: 27 }, { label: "Customer connections", value: 40 }]} unit="%" total={100} fullLabels />);
    expect(tips(html)).toEqual(["Customer connections: 40 %", "Development and installation: 27 %"]);
    expect(html).toContain("Development and installation: 27%");
    expect(html).toContain("Customer connections: 40%");
    expect(html).not.toContain("…");
    const single = renderToStaticMarkup(<Treemap title="Capital" items={[{ label: "Development and installation", value: 27 }]} fullLabels />);
    expect(single).toContain('>Development and installation</text>');
  });

  it("a Sankey: a ribbon a flow, and a node each side", () => {
    const html = renderToStaticMarkup(
      <Sankey
        title="Cropland took most of the shrubland"
        left="2000"
        right="2020"
        flows={[
          { from: "Shrubland", to: "Cropland", value: 30 },
          { from: "Shrubland", to: "Shrubland", value: 10 },
          { from: "Forest", to: "Cropland", value: 5 },
          { from: "Forest", to: "Forest", value: 0 },
        ]}
        unit="ha"
      />,
    );
    const t = tips(html);
    expect(t.filter((x) => x.includes(" to "))).toEqual(["Shrubland to Cropland: 30 ha", "Shrubland to Shrubland: 10 ha", "Forest to Cropland: 5 ha"]);
    expect(t).toContain("2000, Shrubland: 40 ha");
    expect(t).toContain("2020, Cropland: 35 ha");
    expect(csvOf(html)).toContain("Forest,Forest,0\n");
  });

  it("a waterfall keeps the running total", () => {
    const html = renderToStaticMarkup(
      <Waterfall
        title="Grants close most of the gap"
        start={{ label: "Capital", value: 100 }}
        steps={[
          { label: "Grant", value: -60 },
          { label: "Fees", value: -10 },
        ]}
        total="Gap"
        unit="kUSD"
      />,
    );
    expect(csvOf(html)).toBe(",step (kUSD),running total (kUSD)\nCapital,100,100\nGrant,-60,40\nFees,-10,30\nGap,30,30\n");
    expect(tips(html)).toEqual(["Capital: 100 kUSD", "Grant: -60 kUSD, running total 40 kUSD", "Fees: -10 kUSD, running total 30 kUSD", "Gap: 30 kUSD"]);
  });

  it("a small-multiple tile: the figure and a point a year", () => {
    const html = renderToStaticMarkup(
      <SparkTile title="Population grew a third since 2000" label="Population" value={1840} unit="people" x={[2000, 2010, 2020]} series={[1380, 1600, 1840]} />,
    );
    expect(tips(html)).toEqual(["2000: 1380 people", "2010: 1600 people", "2020: 1840 people"]);
    expect(html).toContain('class="ck-tile-v">1840 people<');
  });

  it("a rank strip: this place's rank among each set, 1 the highest", () => {
    expect(rankOf([5, 3, 9, 1], 4)).toEqual({ rank: 3, of: 4 });
    expect(rankOf([5, 3, 9, 1], 9)).toEqual({ rank: 1, of: 4 });
    const html = renderToStaticMarkup(
      <RankStrip
        title="Millbrook is wealthier than most of its district"
        strips={[
          { label: "Country", values: [1, 2, 3, 4, 5, 6, 7, 8], at: 6 },
          { label: "District", values: [1, 2, 3], at: 3 },
        ]}
      />,
    );
    expect(tips(html)).toEqual(["This place among Country: 6, rank 3 of 8", "This place among District: 3, rank 1 of 3"]);
    expect(csvOf(html)).toBe("among,places,rank (1 is highest),this place,lowest,median,highest\nCountry,8,3,6,1,5,8\nDistrict,3,1,3,1,2,3\n");
  });
});
