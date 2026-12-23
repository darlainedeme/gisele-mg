// The chart kit's gallery: every chart of the kit on one page, for review. Served by the
// development server only (/kit.html); the numbers are illustrative, from no run.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/source-serif-4/latin-600.css";
import "@fontsource/source-sans-3/latin-400.css";
import "@fontsource/source-sans-3/latin-600.css";
import "@fontsource/source-code-pro/latin-400.css";
import "../styles.css";
import "../style.css";
import { BarChart, Donut, LineChart, RankStrip, Sankey, SparkTile, Treemap, Waterfall } from "./kit";

const years = Array.from({ length: 20 }, (_, i) => i + 1);

function Gallery() {
  return (
    <main style={{ maxWidth: 1100, margin: "0 auto", padding: 16 }}>
      <h1 style={{ fontSize: 22 }}>Chart kit</h1>
      <p className="note">Illustrative numbers, from no run. Hover or tap a mark for its value.</p>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 24 }}>
        <BarChart
          title="Households use most of the energy"
          categories={["Households", "Businesses", "Schools", "Health", "Other public"]}
          series={[{ label: "Energy", values: [128613, 23100, 4100, 2900, 800] }]}
          unit="kWh a year"
        />
        <BarChart
          title="Demand grows every year, most of it from households"
          categories={years.map(String)}
          series={[
            { label: "Households", values: years.map((y) => 90 + y * 4) },
            { label: "Businesses", values: years.map((y) => 15 + y * 1.5) },
            { label: "Public", values: years.map(() => 8) },
          ]}
          stacked
          vertical
          unit="MWh"
        />
        <LineChart
          title="The evening peak comes from households"
          x={Array.from({ length: 24 }, (_, h) => `${h}h`)}
          series={[
            { label: "Households", values: Array.from({ length: 24 }, (_, h) => (h >= 18 && h <= 22 ? 14 : h >= 6 && h <= 8 ? 6 : 2)) },
            { label: "Businesses", values: Array.from({ length: 24 }, (_, h) => (h >= 8 && h <= 17 ? 5 : 0.5)) },
            { label: "Public", values: Array.from({ length: 24 }, (_, h) => (h >= 7 && h <= 15 ? 2 : 0.6)) },
          ]}
          area
          unit="kW"
        />
        <LineChart
          title="Night lights rise after 2015"
          x={Array.from({ length: 12 }, (_, i) => 2013 + i)}
          series={[
            { label: "Site", values: [1.1, 1.0, 1.3, 1.9, 2.4, 2.6, null, 3.1, 3.4, 3.6, 3.9, 4.2] },
            { label: "District", values: [0.8, 0.9, 0.9, 1.0, 1.2, 1.3, 1.4, 1.5, 1.6, 1.6, 1.7, 1.8], dashed: true },
          ]}
          unit="nW/cm²/sr"
        />
        <Donut
          title="Solar panels and batteries are two thirds of capital"
          parts={[
            { label: "Solar panels", value: 52 },
            { label: "Batteries", value: 31 },
            { label: "Network", value: 28 },
            { label: "Power house", value: 9 },
            { label: "Other", value: 6 },
          ]}
          unit="kUSD"
        />
        <Treemap
          title="Panels, batteries and poles take most of the capital"
          items={[
            { label: "Solar panels", value: 52 },
            { label: "Batteries", value: 31 },
            { label: "LV cable", value: 17 },
            { label: "Poles", value: 11 },
            { label: "Inverters", value: 9 },
            { label: "Power house", value: 6 },
            { label: "Meters", value: 5 },
            { label: "Logistics", value: 3 },
          ]}
          unit="kUSD"
        />
        <Sankey
          title="Cropland took most of the shrubland"
          left="2000"
          right="2020"
          flows={[
            { from: "Shrubland", to: "Cropland", value: 310 },
            { from: "Shrubland", to: "Shrubland", value: 220 },
            { from: "Forest", to: "Cropland", value: 60 },
            { from: "Forest", to: "Forest", value: 180 },
            { from: "Cropland", to: "Cropland", value: 400 },
            { from: "Cropland", to: "Built-up", value: 40 },
          ]}
          unit="ha"
        />
        <Waterfall
          title="Grants close most of the gap between cost and what customers pay"
          start={{ label: "Capital", value: 380 }}
          steps={[
            { label: "Grant", value: -190 },
            { label: "Fees", value: -40 },
            { label: "Tariff", value: -60 },
          ]}
          total="Gap"
          unit="kUSD"
        />
        <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 1fr)", gap: 10 }}>
          <SparkTile title="Population grew a third since 2000" label="Population" value={1840} unit="people" x={[2000, 2005, 2010, 2015, 2020, 2025]} series={[1380, 1450, 1600, 1690, 1780, 1840]} />
          <SparkTile title="Built-up area doubled" label="Built-up area" value={21.4} unit="ha" x={[2000, 2005, 2010, 2015, 2020, 2025]} series={[10.1, 11.9, 14.2, 16.8, 19.5, 21.4]} color="--oi-orange" />
        </div>
        <RankStrip
          title="This place is wealthier than most of its district"
          strips={[
            { label: "Country", values: Array.from({ length: 300 }, (_, i) => Math.sin(i) * 0.6 + (i % 7) * 0.05), at: 0.31 },
            { label: "Province", values: Array.from({ length: 60 }, (_, i) => Math.cos(i * 1.7) * 0.5), at: 0.31 },
            { label: "District", values: Array.from({ length: 14 }, (_, i) => (i - 7) * 0.05), at: 0.31 },
          ]}
        />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Gallery />
  </StrictMode>,
);
