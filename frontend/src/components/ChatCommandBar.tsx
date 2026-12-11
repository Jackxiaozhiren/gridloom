import { useState } from "react";
import type { AuditEntry } from "../types";
import { Icon } from "./Icons";

interface Props {
  onRun: (question: string) => void;
  onExport: (format: "py" | "ipynb" | "html") => void;
  audit: AuditEntry[];
  presets: string[];
  busy?: boolean;
}

export function ChatCommandBar({ onRun, onExport, audit, presets, busy }: Props) {
  const [question, setQuestion] = useState("");

  return (
    <section className="panel command-panel">
      <div className="command-row">
        <div className="command-input">
          <span className="prompt-glyph">›</span>
          <input
            value={question}
            placeholder="Ask for an analysis or edit the pipeline"
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && question.trim()) onRun(question.trim());
            }}
          />
          <button
            className="button primary"
            disabled={busy || !question.trim()}
            onClick={() => {
              onRun(question.trim());
              setQuestion("");
            }}
          >
            <Icon name="play" size={14} /> Run
          </button>
        </div>
        <div className="export-group">
          {(["py", "ipynb", "html"] as const).map((format) => (
            <button className="button subtle" key={format} onClick={() => onExport(format)}>
              <Icon name="download" size={14} /> {format}
            </button>
          ))}
        </div>
      </div>
      <div className="preset-row">
        <span className="muted">Try</span>
        {presets.map((preset) => (
          <button className="preset" key={preset} onClick={() => onRun(preset)}>
            {preset}
          </button>
        ))}
      </div>
      <div className="audit-log" aria-live="polite">
        {audit.slice(-40).map((entry, index) => (
          <div className={`audit ${entry.level}`} key={`${entry.time}-${index}`}>
            <span className="mono muted">{entry.time}</span>
            <span>{entry.text}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
