import { useEffect, useState } from "react";
import { api } from "../api";
import type { Dataset } from "../types";
import type { Study } from "../study";
import { TagChip } from "./Num";

// The data button (walkthrough, the frame): every dataset the run touched,
// with its version, date, access mode, licence and tag, and what makes the
// run reproducible (code version, commit, seed).
export function DataPanel({
  runId,
  study,
  onClose,
}: {
  runId: string;
  study: Study;
  onClose: () => void;
}) {
  const [rows, setRows] = useState<Dataset[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const done = study.status?.run.status === "done";

  useEffect(() => {
    api
      .ledger(runId)
      .then((r) => setRows(r.datasets))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [runId, done]);

  const run = study.status?.run;
  return (
    <div className="overlay" role="dialog" aria-label="data used by this run">
      <div className="row">
        <h1 className="grow" style={{ fontSize: 18, margin: 0 }}>
          Data used by this run
        </h1>
        <button onClick={onClose}>Close</button>
      </div>
      {run && (
        <p className="note">
          Run {run.run_id} · code {run.code_version} · commit {run.git_sha.slice(0, 10)} · seed{" "}
          {run.seed} · {run.profile}
        </p>
      )}
      {error && <div className="error">{error}</div>}
      {!rows && !error && <p className="note">Loading…</p>}
      {rows && rows.length === 0 && (
        <p className="note">The ledger is written when the run finishes.</p>
      )}
      {rows && rows.length > 0 && (
        <table className="grid">
          <thead>
            <tr>
              <th>Dataset</th>
              <th>Version</th>
              <th>Retrieved</th>
              <th>Access</th>
              <th>Licence</th>
              <th>Tag</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={`${d.dataset_id}@${d.version}`}>
                <td title={d.uri ?? ""}>{d.dataset_id}</td>
                <td>{d.version}</td>
                <td>{d.retrieved_at ? d.retrieved_at.slice(0, 10) : "–"}</td>
                <td>{d.mode}</td>
                <td style={{ maxWidth: 200 }}>{d.licence ?? "–"}</td>
                <td>
                  <TagChip tag={d.tag} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
