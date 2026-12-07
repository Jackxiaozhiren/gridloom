import type { Preset } from "../demo/presets";

export function SpecPanel({
  value,
  onChange,
  onRun,
  onFormat,
  onCopy,
  running,
  presets,
  onPreset,
  copied,
  demo,
}: {
  value: string;
  onChange: (next: string) => void;
  onRun: () => void;
  onFormat: () => void;
  onCopy: () => void;
  running: boolean;
  presets: Preset[];
  onPreset: (preset: Preset) => void;
  copied: boolean;
  demo: boolean;
}) {
  return (
    <section className="panel spec-panel" aria-label="Pipeline spec">
      <header className="panel-head">
        <div>
          <h2>Pipeline spec</h2>
          <p className="panel-sub">JSON · validated before anything runs</p>
        </div>
        <div className="spec-actions">
          <select
            className="select"
            value=""
            aria-label="Load a preset"
            onChange={(event) => {
              const preset = presets.find((item) => item.id === event.target.value);
              if (preset) onPreset(preset);
            }}
          >
            <option value="" disabled>
              Presets…
            </option>
            {presets.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.name}
              </option>
            ))}
          </select>
          <button type="button" className="btn ghost" onClick={onFormat}>
            Format
          </button>
          <button type="button" className="btn ghost" onClick={onCopy}>
            {copied ? "Copied" : "Copy"}
          </button>
          <button type="button" className="btn primary" onClick={onRun} disabled={running}>
            {running ? "Running…" : "Run"}
            <kbd>⌘↵</kbd>
          </button>
        </div>
      </header>
      <textarea
        className="spec-editor"
        spellCheck={false}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-label="Pipeline spec JSON"
      />
      <p className="spec-hint">
        12 operators · sandboxed expressions ·{" "}
        {demo ? "runs in your browser" : "runs on the local API"}
      </p>
    </section>
  );
}
