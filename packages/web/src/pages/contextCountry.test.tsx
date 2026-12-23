import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

// the country names sit beside the batch page, which reads the API at load
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { CountryAndRegion, RulesOfTheGame, NOT_SOURCED, NOT_SOURCED_HOVER, PROVINCE_SERIES, SNAPSHOT_KEYS, APPROX_HOVER, countryLines, isApprox, provinceLines, ruleLines, seriesOf, sharedTag, snapText, sourceUrl } from "./contextCountry";
import { lookup } from "../lexicon";
import type { ContextSheet, Indicator, SiteCard, Tag, Value } from "../types";

const v = (value: unknown, unit: string | null = null, tag: Tag | null = "default", status = "computed"): Value<unknown> =>
  ({ value, unit, tag, status, sources: ["country-table@v0"], band: null, note: null }) as Value<unknown>;
const row = (key: string, label: string, value: Value<unknown>): Indicator =>
  ({ key, section: "3.1 Grid and plan", label, value }) as Indicator;

const ROWS: Indicator[] = [
  row("grid.mv.edge_km", "Distance to the nearest MV line", v(6.465, "km", "proxy")),
  row("plan.designation", "National electrification plan designation", v("no plan data")),
  row("regulation.framework", "Mini-grid regulation in force", v("Decreto 93/2021 (off-grid access regulation)")),
  row("regulation.tariff_basis", "Tariff basis", v("Cost-reflective, approved by ARENE")),
  row("regulation.licence_exempt_kw", "Licence-exempt up to", v(150, "kW")),
  row("regulation.utility_tariff", "EDM domestic tariff", v(0.104, "USD/kWh")),
  row("regulation.utility_tariff_local", "EDM domestic tariff, as set in MZN", v(6.63, "MZN/kWh")),
  row("regulation.utility_lifeline", "Utility tariff, lifeline or social", v(0.017, "USD/kWh")),
  row("regulation.utility_lifeline_local", "Utility tariff, lifeline or social, as set in MZN", v(1.07, "MZN/kWh")),
  row("regulation.connection_fee", "Mini-grid connection fee", v(null, null, null, "unavailable")),
  row("regulation.diesel", "Diesel price", v(1.82, "USD/l")),
];
const SHEET = { iso3: "MOZ", indicators: ROWS } as unknown as ContextSheet;

// block 1's snapshot rows (block1/24), as it gives them for a site in Niassa
const WB_URL = "https://data.worldbank.org/indicator/EG.ELC.ACCS.ZS?locations=MZ";
const WB = `World Bank, World Development Indicators / Tracking SDG7 (2024): ${WB_URL}`;
const SSB = "Statistics Norway and Mozambique INE (2022): https://www.ssb.no/report.pdf";
const INE = "Mozambique INE, Estatísticas Vitais, 2024–2025 (2025): https://ine.gov.mz/vital.pdf";
const snap = (key: string, label: string, value: unknown, unit: string | null, cite: string): Indicator =>
  ({ key, section: "3.0 Country and region", label, value: { ...v(value, unit, "proxy"), sources: ["country-table@v0-2026-11-16", cite] } }) as Indicator;
const MOZ_SNAPSHOT: Indicator[] = [
  snap("country.access_share.sdg_7_1_1", "Mozambique, people with electricity: 2024", 36.9, "% of people", WB),
  snap("country.access_share_rural.sdg_7_1_1", "Mozambique, people with electricity, rural: 2024", 12.3, "% of people", WB),
  snap("country.population.un_wpp", "Mozambique, population: mid-2025", 35_632_000, "people", WB),
  snap("country.regulator", "Mozambique, electricity regulator: ARENE, 2017", "Autoridade Reguladora de Energia (ARENE)", null, WB),
  snap("country.population.ine_projection", "Mozambique, population: 2025", 34_090_466, "people", INE),
  snap("country.access_share.ine_ssb_sdg_7_1_1", "Mozambique, people with electricity: 2022", 40, "% of people", SSB),
  snap("country.access_share_rural.ine_ssb_sdg_7_1_1", "Mozambique, people with electricity, rural: 2022, approx.", 25, "% of people", SSB),
  snap("province.population.ine_projection", "Niassa, population: 2025", 2_349_195, "people", INE),
  snap("province.access_share.ine_ssb_sdg_7_1_1", "Niassa, people with electricity: 2022", 33, "% of people", SSB),
  snap("province.access_share.ine_grid_only", "Niassa, households on the grid: 2022", 31.1, "% of households", SSB),
  snap("province.access_share_rural.ine_ssb_sdg_7_1_1", "Niassa, people with electricity, rural: 2022, approx.", 20, "% of people", SSB),
];
const CARD = { name: "Riverbend (North)", province: v("Inhambane", null, "proxy"), district: v("Funhalouro", null, "proxy") } as unknown as SiteCard;

describe("Country and region", () => {
  it("reads the country's snapshot from the country table, and names what it has no column for", () => {
    const lines = countryLines(SHEET);
    expect(lines.map((l) => l.label)).toEqual([
      "People with electricity",
      "Population",
      "Grid tariff (EDM domestic tariff)",
      "Regulator",
      "Mini-grid rules",
    ]);
    expect(lines.map((l) => l.row?.key ?? null)).toEqual([null, null, "regulation.utility_tariff", null, "regulation.framework"]);
  });

  it("shows a snapshot row as soon as block 1 gives it, under its proposed name", () => {
    const sheet = {
      ...SHEET,
      indicators: [...ROWS, snap(SNAPSHOT_KEYS.accessNational, "Mozambique, people with electricity: 2024", 36.9, "% of people", WB), snap(SNAPSHOT_KEYS.provincePopulation, "Niassa, population: 2025", 2_349_195, "people", INE)],
    } as unknown as ContextSheet;
    expect(countryLines(sheet)[0].row?.value.value).toBe(36.9);
    expect(provinceLines(sheet).map((l) => l.row?.value.value ?? null)).toEqual([null, 2_349_195]);
    const html = renderToStaticMarkup(<CountryAndRegion sheet={sheet} card={CARD} />);
    expect(html).toContain("36.9% of people");
    expect(html).toContain("2,349,195 people");
    // the country's population and regulator, the province's share and the connection fee; a rural
    // figure block 1 doesn't give adds nothing to its line the country's population and regulator
    // and the province's share; the connection fee is on Policy and regulation now. Mozambique's
    // population and regulator now read the reference figures, so the province's share alone stays
    expect(html.split(NOT_SOURCED).length - 1).toBe(1);
  });

  // The country snapshot (block1/24): every access figure with its denominator and year, its source
  // linked, and a province's beside the country's on the same series
  it("shows each snapshot figure with its denominator, series, year and source", () => {
    const sheet = { ...SHEET, indicators: [...ROWS, ...MOZ_SNAPSHOT] } as unknown as ContextSheet;
    const lines = provinceLines(sheet);
    // each series on one line, its rural figure beside its total
    expect(lines.map((l) => l.label)).toEqual(["People with electricity", "Households on the grid", "Population"]);
    expect(lines[0].national?.value.value).toBe(40);
    expect(lines[0].rural?.value.value).toBe(20);
    expect(lines[1].rural).toBeNull();
    const html = renderToStaticMarkup(<CountryAndRegion sheet={sheet} card={{ ...CARD, province: v("Niassa", null, "proxy") } as unknown as SiteCard} />);
    expect(html).toContain("36.9% of people");
    expect(html).toContain("World Bank SDG 7.1.1 estimate, 2024");
    expect(html).toContain("35,632,000 people");
    expect(html).toContain("Autoridade Reguladora de Energia (ARENE)");
    expect(html).toContain("33% of people");
    // each series' caption once, over the figures that read it: its reader name and year
    expect(html).toContain('<div class="rule cap">World Bank SDG 7.1.1 estimate, 2024</div>');
    expect(html.split("World Bank SDG 7.1.1 estimate, 2024").length - 1).toBe(1);
    expect(html).toContain('<div class="rule cap">UN population projections, mid-2025</div>');
    expect(html).toContain('<div class="rule cap">Statistics Norway and INE survey analysis, 2022</div>');
    expect(html).toContain('<div class="rule cap">INE household survey, 2022</div>');
    expect(html).toContain('<div class="rule cap">INE population projection, 2025</div>');
    // the rural figure on its total's line; a plotted bar's reading marked before it, and not
    // in the caption
    expect(html).toContain(`<span class="note unit">· rural <span class="note" title="${APPROX_HOVER}">≈</span><span class="num"`);
    expect(html).not.toContain("2022, approx.");
    // each comparison beside its own figure, the total's beside the total and the rural one beside
    // the rural
    const text = html.replace(/<[^>]+>/g, "");
    expect(text).toContain("33% of people P ↗ · Mozambique 40% · rural ≈20% P, Mozambique ≈25%");
    // a share the snapshot has no national figure for says so in its place
    expect(text).toContain("31.1% of households P ↗ · Mozambique not yet sourced");
    // the hover is the lexicon's words for the series, never the citation's raw names
    expect(html).toContain(`title="${lookup("sdg_7_1_1")?.hover}"`);
    expect(html).not.toContain("Tracking SDG7");
    // the country's share on the same series, beside the province's; none for a count
    expect(html).toContain('<span class="note unit">· Mozambique 40%</span>');
    expect(html).not.toContain("Mozambique 34,090,466");
    expect(html).toContain("31.1% of households");
    // each figure's source one short link, named for its line
    expect(html).toContain(`<a class="src" href="${WB_URL}" target="_blank" rel="noreferrer" title="Source: People with electricity" aria-label="Source: People with electricity">↗</a>`);
    expect(html.match(/class="tag proxy"/g)?.length).toBeGreaterThanOrEqual(8);
    // Mozambique's share on the grid, which the snapshot doesn't give
    expect(html.split(NOT_SOURCED).length - 1).toBe(1);
  });

  it("says a blank the source leaves as the source does, not as unsourced", () => {
    const total = snap("province.access_share.ine_ssb_sdg_7_1_1", "Maputo City, people with electricity: 2022", 98, "% of people", SSB);
    const blank = { ...snap("province.access_share_rural.ine_ssb_sdg_7_1_1", "Maputo City, people with electricity, rural: 2022", null, "% of people", SSB), value: v(null, "% of people", null, "unavailable") };
    const note = "Not applicable: The report treats Maputo City as urban and shows no rural bar.";
    const sheet = { ...SHEET, indicators: [...ROWS, total, { ...blank, value: { ...blank.value, note } }] } as unknown as ContextSheet;
    const html = renderToStaticMarkup(<CountryAndRegion sheet={sheet} card={CARD} />);
    expect(html).toContain(`· rural <span class="txt" title="${note}">not applicable</span>`);
    // a line whose total is the blank says it as its own figure
    const alone = { ...SHEET, indicators: [...ROWS, { ...total, value: { ...v(null, "% of people", null, "unavailable"), note } }] } as unknown as ContextSheet;
    expect(renderToStaticMarkup(<CountryAndRegion sheet={alone} card={CARD} />)).toContain(">Not applicable</span>");
  });

  // The series' names come from the lexicon, one row each
  it("names every snapshot series the page reads from the lexicon", () => {
    const keys = [...Object.values(SNAPSHOT_KEYS).filter((k) => !k.startsWith("country.regulator")), ...PROVINCE_SERIES.map((s) => s.key)];
    for (const key of keys) expect(lookup(key.slice(key.lastIndexOf(".") + 1))?.reader, key).toBeTruthy();
    expect(lookup("un_wpp")?.reader).toBe("UN population projections");
  });

  it("reads a snapshot row's series, source and figure", () => {
    const r = snap(SNAPSHOT_KEYS.accessNational, "Mozambique, people with electricity: 2024", 36.9, "% of people", WB);
    expect(seriesOf(r)).toBe("World Bank SDG 7.1.1 estimate, 2024");
    expect(seriesOf(MOZ_SNAPSHOT[10])).toBe("Statistics Norway and INE survey analysis, 2022");
    expect(isApprox(MOZ_SNAPSHOT[10])).toBe(true);
    expect(isApprox(r)).toBe(false);
    expect(seriesOf(MOZ_SNAPSHOT[3])).toBeNull();
    expect(sourceUrl(r)).toBe(WB_URL);
    expect(snapText(r.value)).toBe("36.9% of people");
    expect(snapText(v(60.1, "% reported by ministry") as Indicator["value"])).toBe("60.1% reported by ministry");
    expect(snapText(v("Energy Regulation Board (ERB)") as Indicator["value"])).toBe("Energy Regulation Board (ERB)");
  });

  it("lists each rule once: the snapshot's two left out, the local figure beside its own", () => {
    const rules = ruleLines(SHEET);
    expect(rules.map((r) => r.row.key)).toEqual([
      "plan.designation",
      "regulation.tariff_basis",
      "regulation.licence_exempt_kw",
      "regulation.utility_lifeline",
      "regulation.connection_fee",
      "regulation.diesel",
    ]);
    expect(rules.find((r) => r.row.key === "regulation.utility_lifeline")?.local?.key).toBe("regulation.utility_lifeline_local");
  });

  it("states the rules' tag once where they share it, and gives each its own where they don't", () => {
    expect(sharedTag(ruleLines(SHEET).map((r) => r.row))).toBe("default");
    expect(sharedTag([...ROWS.slice(1), row("regulation.rbf", "Results-based financing", v("BRILHO", null, "measured"))])).toBeNull();
  });

  // The rules of the game have a sub-page of their own; Country and region keeps the grid tariff,
  // the regulator and the mini-grid rules, and one line to the rest
  it("keeps the tariff, the regulator and the mini-grid rules, and links to the rest", () => {
    const html = renderToStaticMarkup(<CountryAndRegion sheet={SHEET} card={CARD} open={vi.fn()} />);
    expect(html).toContain("Grid tariff (EDM domestic tariff)");
    expect(html).toContain(">Regulator<");
    expect(html).toContain("Decreto 93/2021");
    const n = ruleLines(SHEET).length;
    expect(html).toContain(`<div class="around-summary" data-testid="rules-link"><b>Policy and regulation</b> <span class="note">${n} more of Mozambique&#x27;s rules`);
    expect(html).toContain('<button class="link">See them all</button>');
    // no rule of the sub-page, no fold and no box of its own here
    expect(html).not.toContain("Licence-exempt up to");
    expect(html).not.toContain("<details");
    expect(html).not.toContain("data-scrollbox");
    expect(html).not.toContain('data-testid="rules-source"');
  });

  it("shows every rule on Policy and regulation, their tag stated once at the top, no fold, no box", () => {
    const html = renderToStaticMarkup(<RulesOfTheGame sheet={SHEET} />);
    expect(html).toContain("<h2>Policy and regulation in Mozambique</h2>");
    const rules = ruleLines(SHEET);
    expect(rules).toHaveLength(6);
    for (const { row } of rules) expect(html).toContain(`<div class="rk">${row.label}</div>`);
    // the statement first, then the list
    expect(html.indexOf('data-testid="rules-source"')).toBeLessThan(html.indexOf('class="rules snap"'));
    expect(html).toContain("Every line is from the country table and tagged default, until it is checked against the primary text.");
    // one D for all, in the statement
    expect(html.match(/class="tag default"/g)).toHaveLength(1);
    expect(html).toContain("0.017 USD/kWh");
    expect(html).toContain("(1.07 MZN/kWh as set)");
    expect(html.split(NOT_SOURCED).length - 1).toBe(1);
    expect(html).not.toContain("<details");
    expect(html).not.toContain("data-scrollbox");
  });

  it("shows the country and the province, a placeholder plainly", () => {
    const html = renderToStaticMarkup(<CountryAndRegion sheet={SHEET} card={CARD} />);
    expect(html).toContain("Mozambique");
    expect(html).toContain("Inhambane province");
    expect(html).toContain("The site&#x27;s district");
    expect(html).toContain("Funhalouro");
    // three country lines (the rural share sits on the national share's line) and two province
    // lines have no figure yet; Mozambique's three read the reference figures in their place, and
    // Inhambane's two, which the sidecar has none for, stay
    expect(html.split(NOT_SOURCED).length - 1).toBe(2);
    // the grid tariff and the mini-grid rules each carry their own D
    expect(html.match(/class="tag default"/g)).toHaveLength(2);
  });

  // A reader's words on hover, in the body's type; a price's date said once where it is unknown,
  // not on every line
  it("says what a missing value means to a reader, and an unknown price date once", () => {
    const html = renderToStaticMarkup(<CountryAndRegion sheet={SHEET} card={CARD} />);
    expect(html).toContain(`<span class="txt missing" title="${NOT_SOURCED_HOVER}">`);
    expect(html).not.toContain("data session");
    expect(html).not.toContain("date unknown");
    expect(html.split("A price shown with no date has no known date yet.").length - 1).toBe(1);
  });

  it("says so where the site card has no province yet", () => {
    const html = renderToStaticMarkup(<CountryAndRegion sheet={SHEET} card={null} />);
    expect(html).toContain("The province");
    expect(html).not.toContain("district");
  });
});
