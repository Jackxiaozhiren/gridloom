import type { ColumnInfo, Row } from "../demo/engine";

const MAX_ROWS = 200;
const NUMERIC = new Set(["int", "float"]);

const numberFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

function renderCell(value: Row[string], dtype: string) {
  if (value === null || value === undefined) return <span className="cell-null">—</span>;
  if (typeof value === "number") return numberFormat.format(value);
  if (typeof value === "boolean") return value ? "true" : "false";
  if (dtype === "date" || /^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  return value;
}

export function DataTable({
  columns,
  rows,
  rowCount,
}: {
  columns: ColumnInfo[];
  rows: Row[];
  rowCount?: number;
}) {
  const visible = rows.slice(0, MAX_ROWS);
  const total = rowCount ?? rows.length;

  return (
    <div className="table-block">
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th className="idx" scope="col">
                #
              </th>
              {columns.map((column) => (
                <th
                  key={column.name}
                  scope="col"
                  className={NUMERIC.has(column.dtype) ? "num" : undefined}
                >
                  <span className="col-name">{column.name}</span>
                  <span className="dtype">{column.dtype}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, index) => (
              <tr key={index}>
                <td className="idx">{index + 1}</td>
                {columns.map((column) => (
                  <td
                    key={column.name}
                    className={NUMERIC.has(column.dtype) ? "num" : undefined}
                  >
                    {renderCell(row[column.name] ?? null, column.dtype)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {visible.length === 0 && <p className="table-empty">No rows matched this spec.</p>}
      </div>
      {total > visible.length && (
        <p className="table-foot">
          Showing the first {visible.length} of {numberFormat.format(total)} rows. Export
          from the CLI for the full result.
        </p>
      )}
    </div>
  );
}
