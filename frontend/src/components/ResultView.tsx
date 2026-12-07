import type { RunResult } from "../demo/engine";
import { Bars } from "./Bars";
import { DataTable } from "./DataTable";

const NUMERIC = new Set(["int", "float"]);
const numberFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });

export function ResultView({
  result,
  stale,
}: {
  result: RunResult | null;
  stale: boolean;
}) {
  if (!result) {
    return (
      <section className="panel result-panel empty-result">
        <h2>Result</h2>
        <p>Run the spec to see rows, timings and a preview chart.</p>
      </section>
    );
  }

  const labelColumn = result.columns.find((column) => !NUMERIC.has(column.dtype));
  const valueColumn = result.columns.find((column) => NUMERIC.has(column.dtype));
  const showChart =
    Boolean(labelColumn && valueColumn) && result.rowCount >= 2 && result.rowCount <= 40;

  return (
    <section className="panel result-panel" aria-label="Result">
      <header className="panel-head">
        <div>
          <h2>
            Result
            {stale && <span className="stale">spec edited</span>}
          </h2>
          <p className="panel-sub">
            {result.columns.length} columns · {result.table.rows.length} previewed
          </p>
        </div>
        <dl className="metrics">
          <div>
            <dt>rows</dt>
            <dd>{numberFormat.format(result.rowCount)}</dd>
          </div>
          <div>
            <dt>time</dt>
            <dd>{result.elapsedMs.toFixed(1)} ms</dd>
          </div>
          <div>
            <dt>input</dt>
            <dd>{numberFormat.format(result.inputRows)}</dd>
          </div>
        </dl>
      </header>

      {result.warnings.map((warning) => (
        <p className="notice warn" key={warning}>
          {warning}
        </p>
      ))}

      {showChart && labelColumn && valueColumn && (
        <Bars rows={result.rows} labelKey={labelColumn.name} valueKey={valueColumn.name} />
      )}

      <DataTable
        columns={result.columns}
        rows={result.rows}
        rowCount={result.rowCount}
      />

      <ol className="timings" aria-label="Step timings">
        {result.steps.map((step) => (
          <li key={step.index}>
            <span className="timing-index">{step.index + 1}</span>
            <span className="timing-op">{step.op}</span>
            <span className="timing-rows">{step.rows_out} rows</span>
            <span className="timing-ms">{step.ms.toFixed(1)} ms</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
