// The portfolio report as one zip on the Portfolio page: the top N choices, what the job's status
// says, and the button beside the CSV.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { defaultTop, reportStatusText, reportTops } from "./batch";
import { PortfolioZip } from "./components/PortfolioZip";
import type { PortfolioReportJob } from "./types";

// the API client reads the window's origin when it loads; the button never calls it here
vi.mock("./api", () => ({ api: {} }));

const job = (x: Partial<PortfolioReportJob>): PortfolioReportJob => ({
  key: "0123456789abcdef",
  batch_id: "b_20261019222801_moz",
  lens: "planner",
  top: 19,
  threshold: null,
  status: "queued",
  done: 0,
  of: null,
  ...x,
});

describe("the portfolio report zip", () => {
  it("offers twenty sites' reports, or every ranked site when there are fewer, up to fifty", () => {
    expect(reportTops(19)).toEqual([5, 10, 19]);
    expect(reportTops(30)).toEqual([5, 10, 20, 30]);
    expect(reportTops(120)).toEqual([5, 10, 20, 50]);
    expect(reportTops(3)).toEqual([3]);
    expect(reportTops(0)).toEqual([1]);
    expect(defaultTop(19)).toBe(19);
    expect(defaultTop(120)).toBe(20);
    expect(defaultTop(0)).toBe(1);
  });

  it("says what the job is doing", () => {
    expect(reportStatusText(null)).toBe("");
    expect(reportStatusText(job({}))).toBe("Starting the report…");
    expect(reportStatusText(job({ status: "building", done: 7, of: 19 }))).toBe(
      "Building the report: 7 of 19 sites' reports printed…",
    );
    expect(reportStatusText(job({ status: "failed", error: "the job stopped answering" }))).toBe(
      "The report failed: the job stopped answering. Ask again to retry.",
    );
    expect(reportStatusText(job({ status: "done", built: 19, sites: 19, bytes: 52_400_000 }))).toBe(
      "Ready: the comparison, the spreadsheet and 19 sites' reports, 52.4 MB.",
    );
    expect(
      reportStatusText(job({ status: "done", built: 18, sites: 19, bytes: 50_000_000, failed: [{ run_id: "r_1", error: "x" }] })),
    ).toBe("Ready: the comparison, the spreadsheet and 18 sites' reports, 50.0 MB; 1 site report could not be built, listed in the README.");
  });

  it("puts a top N choice and the button beside the CSV", () => {
    const html = renderToStaticMarkup(<PortfolioZip batchId="b_20261019222801_moz" lens="planner" threshold={null} ranked={19} />);
    expect(html).toContain('data-testid="portfolio-zip"');
    expect(html).toContain("Report (zip)");
    expect(html).toContain("all 19");
    expect(html).toContain('<option value="5">5</option>');
    expect(html).not.toContain("Download report");
  });
});
