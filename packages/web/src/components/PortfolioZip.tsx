// The portfolio report as one zip: the comparison report that ranks the batch's sites, the
// spreadsheet, and the top N sites' own reports in HTML and PDF. Printing twenty reports takes
// minutes, so the API builds the zip as a job; this asks for it, shows how many sites' reports are
// printed, and offers the download once it is kept. The poll waits while the tab is hidden, like
// the run's.

import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { defaultTop, reportStatusText, reportTops, type Lens } from "../batch";
import type { PortfolioReportJob } from "../types";

const POLL_MS = 2000;

export function PortfolioZip({
  batchId,
  lens,
  threshold,
  ranked,
}: {
  batchId: string;
  lens: Lens;
  threshold: number | null;
  ranked: number;
}) {
  const [top, setTop] = useState(() => defaultTop(ranked));
  const [job, setJob] = useState<PortfolioReportJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  // another lens or batch can rank another number of sites: offer its default again
  useEffect(() => setTop(defaultTop(ranked)), [ranked]);
  // a new batch, lens, threshold or N is a new report
  useEffect(() => {
    setJob(null);
    setError(null);
  }, [batchId, lens, threshold, top]);
  useEffect(() => () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
  }, []);

  const poll = (key: string) => {
    timer.current = window.setTimeout(async () => {
      if (typeof document !== "undefined" && document.hidden) return poll(key);
      try {
        const next = await api.batchReportStatus(batchId, key);
        setJob(next);
        if (next.status === "queued" || next.status === "building") poll(key);
      } catch (e) {
        setError(String(e));
      }
    }, POLL_MS);
  };

  const ask = async () => {
    setError(null);
    try {
      const first = await api.batchReport(batchId, lens, top, threshold);
      setJob(first);
      if (first.status === "queued" || first.status === "building") poll(first.key);
    } catch (e) {
      setError(String(e));
    }
  };

  const busy = job !== null && (job.status === "queued" || job.status === "building");
  const choices = reportTops(ranked);
  return (
    <span className="row" style={{ gap: 8, flexWrap: "wrap" }} data-testid="portfolio-zip">
      <label className="row" style={{ gap: 6 }}>
        <span className="note">top</span>
        <select value={top} onChange={(e) => setTop(Number(e.target.value))} aria-label="sites with their own report" disabled={busy}>
          {choices.map((n) => (
            <option key={n} value={n}>
              {n === ranked ? `all ${n}` : n}
            </option>
          ))}
        </select>
      </label>
      {job?.status === "done" ? (
        <a className="btn" href={api.batchReportUrl(batchId, job.key)} download>
          Download report (zip)
        </a>
      ) : (
        <button className="btn" onClick={ask} disabled={busy || ranked === 0} title="The comparison report with the ranking, the spreadsheet, and the top sites' own reports in HTML and PDF">
          Report (zip)
        </button>
      )}
      {(job || error) && (
        <span className="note" role="status">
          {error ?? reportStatusText(job)}
        </span>
      )}
    </span>
  );
}
