// The seasonal residue limit's panels: the cohorts on Site and resource, and on Supply what the
// gasifier burnt of each, what expired and its burn by month.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { FuelCaseNote, ResidueCohorts, SeasonSizing } from "./residueSeason";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const reading = {
  cohorts: [
    { crop: "maize", maturity_day: 121, released: "05-01", expires: "11-01", clipped: false, residue_t: 25, kwh: 19230.8 },
    { crop: "sorghum", maturity_day: 243, released: "08-31", expires: "02-28", clipped: true, residue_t: 10, kwh: 7692.3 },
  ],
  kwh_year: 26923.1,
  not_evaluated: [{ crop: "millet", residue_t: 2.5, reason: "no GGCMI calendar cell over these MapSPAM cells" }],
  calendar: "ggcmi-crop-calendar@phase3-v1.01-zenodo-5062513",
  transfers: ["the rainfed GGCMI calendar stands for each crop's whole MapSPAM production (D)"],
  note: "each crop's residue released at its GGCMI maturity day",
};

const sizing = {
  status: "computed",
  cohorts: [{ crop: "maize", released: "05-01", expires: "11-01", kwh: 100000, burnt_kwh: 80000, expired_kwh: 20000 }],
  burnt_by_month_kwh: [0, 0, 0, 0, 20000, 20000, 20000, 20000, 0, 0, 0, 0],
  replay: { note: "each cohort's stock replayed day by day" },
  loss: "the zero-loss scenario (D)",
  dung: "the biogas genset keeps its annual fuel budget",
};

describe("the seasonal residue limit", () => {
  it("lists the cohorts on Site and resource, with what is not evaluated", () => {
    const html = text(renderToStaticMarkup(<ResidueCohorts season={reading} />));
    expect(html).toContain('data-testid="residue-cohorts"');
    expect(html).toContain("maize, maturity day 121");
    expect(html).toContain("before 11-01");
    expect(html).toContain("sorghum, maturity day 243 (clipped to the month's end)");
    // the calendar's id stays in the source line: the sentence names the crop calendar
    expect(html).toContain("26.9 MWh a year in 2 cohorts, from the crop calendar.");
    expect(html).not.toContain("ggcmi");
    expect(html).not.toContain("GGCMI");
    expect(html).toContain("Not evaluated: millet 2.5 t (no crop calendar cell over these crop map cells)");
    expect(html).toContain("The calendar's transfers: the rainfed crop calendar stands for");
  });

  it("shows on Supply what each cohort gave and the gasifier by month", () => {
    const html = text(renderToStaticMarkup(<SeasonSizing season={sizing} />));
    expect(html).toContain('data-testid="season-sizing"');
    expect(html).toContain("05-01 to before 11-01");
    expect(html).toContain("80 MWh");
    expect(html).toContain("The gasifier by month: Jan 0, Feb 0, Mar 0, Apr 0, May 20");
    expect(html).toContain("the zero-loss scenario (D); the biogas genset keeps its annual fuel budget");
  });

  it("labels what the representative days give, which carry the cohorts' annual total", () => {
    const label =
      "on representative days, which hold no stock: the gasifier genset on its cohorts' annual total (the annual fuel-budget scenario), not the seasonal residue limit";
    const days = { results: ["the lifetime fixed point (the battery and generator lives the costs use)", "the one-at-a-time sensitivities"], note: label };
    const html = text(renderToStaticMarkup(<SeasonSizing season={{ ...sizing, representative_days: days }} />));
    expect(html).toContain('data-testid="season-representative"');
    expect(html).toContain(`The lifetime fixed point (the battery and generator lives the costs use) and the one-at-a-time sensitivities are ${label}.`);
    const sens = text(renderToStaticMarkup(<FuelCaseNote rows={[{ fuel_case: label }, { fuel_case: label }]} what="These sensitivities" />));
    expect(sens).toContain(`These sensitivities are ${label}.`);
    // without the seasonal limit no row carries a label, and nothing is written
    expect(renderToStaticMarkup(<FuelCaseNote rows={[{ pv_kwp: 1 }]} what="These sensitivities" />)).toBe("");
  });

  it("says a site with no dated cohort is not evaluated with its reason, never computed", () => {
    const why = "the GGCMI calendar is not in the catalogue for this country";
    const site = text(
      renderToStaticMarkup(
        <ResidueCohorts season={{ status: "not_evaluated", reason: why, cohorts: [], not_evaluated: [{ crop: "maize", residue_t: 25, reason: why }] }} />,
      ),
    );
    // the reason reads in plain words: the dataset's name stays in the source line
    const plain = "the crop calendar is not in the catalogue for this country";
    expect(site).toContain(`The seasonal residue limit is not evaluated here: ${plain}. No residue is in the gasifier's seasonal fuel.`);
    expect(site).toContain(`Not evaluated: maize 25 t (${plain})`);
    expect(site).not.toContain("GGCMI");
    expect(site).not.toContain("residue-cohorts");
    const supply = text(
      renderToStaticMarkup(
        <SeasonSizing season={{ status: "not_evaluated", reason: why, note: "not evaluated: no residue cohort has a checked GGCMI date at this site" }} />,
      ),
    );
    expect(supply).toContain(`The seasonal residue limit is not evaluated: no residue cohort has a checked GGCMI date at this site (${why}).`);
    expect(supply).not.toContain("computed");
  });

  it("says a replay that failed its check is not computed, with its reason", () => {
    const html = text(
      renderToStaticMarkup(<SeasonSizing season={{ status: "failed", reason: "cohort 0 gave 5 kWh on days it was not usable", cohorts: [] }} />),
    );
    expect(html).toContain("The seasonal residue limit is not shown as computed: its chronological replay failed its check (cohort 0 gave 5 kWh on days it was not usable).");
    expect(html).not.toContain("The gasifier by month");
  });

  it("says when the limit could not be evaluated, and shows nothing with the switch off", () => {
    const html = text(renderToStaticMarkup(<SeasonSizing season={{ status: "not_evaluated", note: "not evaluated: the sizing ran on representative days" }} />));
    expect(html).toContain("The seasonal residue limit is not evaluated: the sizing ran on representative days.");
    expect(renderToStaticMarkup(<SeasonSizing season={undefined} />)).toBe("");
    expect(renderToStaticMarkup(<ResidueCohorts season={undefined} />)).toBe("");
  });
});
