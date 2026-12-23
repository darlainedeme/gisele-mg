// The report (block 12, #/report): the run as a document, the verdict first, one question per
// section, every number with its tag and source. The API assembles it from the run's stored outputs
// on request; the page shows the same HTML the download gives, and the PDF is printed from it.

import { useEffect, useRef, useState } from "react";
import { api, reportUrl, REPORT_WAIT_MS } from "../api";
import { useViews, viewQuery } from "../views";
import { PageHead } from "../components/ui";
import type { PageProps } from "../App";
import { LENS_LABEL, LENSES } from "../lens";
import type { Lens } from "../types";
import { usePageMap } from "./maps";
import { siteLayer } from "../map/MapView";
import { ReportOverview, ReportComparisonsNote } from "./ReportOverview";
import { reportContents } from "../reportSummary";
import { useNarrativeExtra } from "../narrativeExtra";
import "./Report.css";

export function ReportPage({ study, setMap, tab, bundle }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const [lens, setLens] = useState<Lens>(study.lens);
  usePageMap(setMap, siteLayer(study.site?.geometry ?? null), null);
  // the PDF tab's finding: the contents the preview lists, nothing prepared on open
  useNarrativeExtra("report/pdf", on("pdf") ? { n_sections: String(reportContents(lens).length) } : null);
  // the Study options board's view rows: the report draws the lines that are on
  const view = viewQuery(useViews());
  const [attempt, setAttempt] = useState(0);
  const [late, setLate] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [requested, setRequested] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<"html" | "pdf" | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const section = useRef("summary");
  const selection = `${study.runId}/${lens}/${view}`;
  useEffect(() => { setLens(study.lens); }, [study.runId, study.lens]);
  useEffect(() => {
    setLate(false);
    setError(null);
    setSrc(null);
    if (!study.runId || tab !== "preview" || requested !== selection) {
      if (requested !== null) setRequested(null);
      return;
    }
    const ctl = new AbortController();
    let url: string | undefined;
    void api.report(study.runId, "html", lens, false, ctl.signal, view).then((blob) => {
      if (ctl.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setSrc(url);
    }).catch((e: unknown) => {
      if (ctl.signal.aborted) return;
      if (e instanceof Error && e.message.includes(`no answer in ${REPORT_WAIT_MS / 1000} s`)) setLate(true);
      else setError(e instanceof Error ? e.message : String(e));
    });
    return () => {
      ctl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [study.runId, lens, tab, attempt, view, requested, selection]);
  const openSection = (id: string) => {
    section.current = id;
    if (src) frame.current?.contentDocument?.getElementById(id)?.scrollIntoView();
    else setRequested(selection);
  };
  const download = async (format: "html" | "pdf") => {
    if (!study.runId || downloading) return;
    setError(null);
    setDownloading(format);
    try {
      const blob = await api.report(study.runId, format, lens, true, undefined, view);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `report-${study.runId}.${format}`;
      link.click();
      // Give the browser time to consume the download before releasing its bytes.
      window.setTimeout(() => URL.revokeObjectURL(url), REPORT_WAIT_MS);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setDownloading(null);
    }
  };
  const head = (
    <PageHead n={14} title="Report" question="What does the pre-feasibility study of this site say?" page="report" />
  );
  if (!study.runId) {
    return (
      <div>
        {head}
        <div className="waiting">Choose a site and run the study to prepare its report.</div>
      </div>
    );
  }
  const running = study.status?.run.status === "running";
  return (
    // the preview fills what the panel has left under the row (interface v3: one screen)
    <div className="fillpanel report-page">
      {head}
      {(on("preview") || on("pdf")) && (
      <div className="row">
        <span className="seg" role="radiogroup" aria-label="Report lens">
          {LENSES.map((l) => (
            <button key={l} role="radio" aria-checked={lens === l} className={lens === l ? "on" : ""} onClick={() => setLens(l)}>
              {LENS_LABEL[l]} first
            </button>
          ))}
        </span>
        <a className="btn" href={reportUrl(study.runId, "pdf", lens, false, view)} data-testid="report-pdf" data-tour="report-download" aria-disabled={!!downloading}
          onClick={(e) => { e.preventDefault(); void download("pdf"); }}>
          Download PDF
        </a>
        <a className="btn" href={reportUrl(study.runId, "html", lens, true, view)} data-testid="report-html" aria-disabled={!!downloading}
          onClick={(e) => { e.preventDefault(); void download("html"); }}>
          Download HTML
        </a>
        <span className="muted" data-testid="report-download-note">
          The PDF and HTML use the same saved run. Check the document's map notes before sharing.
        </span>
      </div>
      )}
      {downloading && <p role="status">Preparing your {downloading.toUpperCase()} document. This can take up to a minute.</p>}
      {on("preview") && (running && (
        <div className="note">
          The run is still computing: sections whose steps have not landed say so, and the report fills in when they do.
        </div>
      ))}
      {on("preview") && (late && (
        <div className="note" data-testid="report-late">
          The report has not loaded in {REPORT_WAIT_MS / 1000} s; the hosting layer sometimes holds a request.{" "}
          <button className="btn" onClick={() => setAttempt((a) => a + 1)}>
            Load it again
          </button>
        </div>
      ))}
      {error && <div className="note" role="alert">{error}</div>}
      {(on("preview") || on("pdf")) && <div className={`report-layout${src && on("preview") ? " has-document" : ""}`}>
      <ReportOverview study={study} lens={lens} viewedCase={bundle} />
      {on("preview") && !src && <section className="report-contents" aria-label="Report contents">
        <h2>Read the study</h2>
        <p>The summary reads the saved results already loaded. Open the document to read its evidence, section maps and sources. Downloads use these same results.</p>
        <button className="btn primary" onClick={() => openSection("summary")}>Open report preview</button>
        {requested === selection && !late && !error && <p role="status">Preparing the report preview, up to a minute.</p>}
        <h3>Contents</h3>
        <ol>{reportContents(lens).map(([id, title]) => <li key={id}><button className="link" onClick={() => openSection(id)}>{title}</button></li>)}</ol>
        <ReportComparisonsNote />
        <p className="muted">A desk study for deciding what to investigate next. Field checks, supplier quotes and local approvals are still needed before a design can be built.</p>
      </section>}
      {on("pdf") && <section className="report-contents"><h2>A document to review and share</h2><p>The PDF includes the study name, report scenario, lens, tariff basis, maps, the choices that set the answer and the sources. What the run does not store is said once, with what it needs.</p><p>Download HTML for map layers, chart values and CSV downloads. The PDF preserves the printed figures and their captions.</p><ReportComparisonsNote /><p className="muted">Choose the report lens above before downloading. Preparing a document does not change study inputs.</p></section>}
      {on("preview") && src && (
      <iframe
        ref={frame}
        onLoad={() => frame.current?.contentDocument?.getElementById(section.current)?.scrollIntoView()}
        key={`${src}#${attempt}`}
        title="report"
        src={src ?? undefined}
        className="report-document"
      />
      )}
      </div>}
    </div>
  );
}
