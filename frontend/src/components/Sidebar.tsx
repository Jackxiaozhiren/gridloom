import { useRef } from "react";
import type { DatasetSummary, LlmStatus } from "../api";
import type { ColumnInfo } from "../demo/engine";

export function Sidebar({
  datasets,
  selectedId,
  onSelect,
  columns,
  demo,
  llm,
  onUpload,
  uploading,
}: {
  datasets: DatasetSummary[];
  selectedId: string;
  onSelect: (id: string) => void;
  columns: ColumnInfo[];
  demo: boolean;
  llm: LlmStatus | null;
  onUpload: (file: File) => void;
  uploading: boolean;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const shown = columns.slice(0, 14);

  return (
    <aside className="sidebar">
      <section className="side-block">
        <h2 className="eyebrow">Datasets</h2>
        {datasets.length === 0 && <p className="side-note">No datasets yet.</p>}
        <ul className="dataset-list">
          {datasets.map((dataset) => (
            <li key={dataset.id}>
              <button
                type="button"
                className={`dataset${dataset.id === selectedId ? " is-active" : ""}`}
                onClick={() => onSelect(dataset.id)}
              >
                <span className="dataset-name">{dataset.name}</span>
                <span className="dataset-meta">
                  {dataset.rows !== undefined ? `${dataset.rows} rows` : "—"}
                  {dataset.kind === "upload" && <span className="chip">upload</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {!demo && (
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".csv,.tsv,.json"
              className="visually-hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) onUpload(file);
                event.target.value = "";
              }}
            />
            <button
              type="button"
              className="btn ghost full"
              onClick={() => fileInput.current?.click()}
              disabled={uploading}
            >
              {uploading ? "Uploading…" : "Upload CSV or JSON"}
            </button>
          </>
        )}
      </section>

      <section className="side-block">
        <h2 className="eyebrow">Columns</h2>
        {shown.length === 0 && <p className="side-note">Select a dataset.</p>}
        <ul className="column-list">
          {shown.map((column) => (
            <li key={column.name}>
              <span className="column-name">{column.name}</span>
              <span className="column-type">{column.dtype}</span>
            </li>
          ))}
          {columns.length > shown.length && (
            <li className="side-note">+{columns.length - shown.length} more</li>
          )}
        </ul>
      </section>

      <section className="side-block side-foot">
        <h2 className="eyebrow">Runtime</h2>
        <p className="side-note">
          {demo
            ? "Static demo: specs execute in this tab, nothing leaves the page."
            : "Local API on port 8000. Uploads live in memory until restart."}
        </p>
        {!demo && (
          <p className="side-note">
            LLM:{" "}
            {llm?.ready ? `${llm.provider} / ${llm.model}` : "not configured"}
          </p>
        )}
        <p className="side-note muted">gridloom 0.1.0 · MIT</p>
      </section>
    </aside>
  );
}
