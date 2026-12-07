import type { Row } from "../demo/engine";

const numberFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/**
 * A compact horizontal bar chart for aggregated results. Deliberately dependency
 * free: one bar per row, scaled to the largest absolute value.
 */
export function Bars({
  rows,
  labelKey,
  valueKey,
  maxItems = 9,
}: {
  rows: Row[];
  labelKey: string;
  valueKey: string;
  maxItems?: number;
}) {
  const items = rows
    .map((row) => ({
      label: String(row[labelKey] ?? "—"),
      value: typeof row[valueKey] === "number" ? (row[valueKey] as number) : null,
    }))
    .filter((item) => item.value !== null)
    .slice(0, maxItems) as { label: string; value: number }[];

  if (items.length < 2) return null;
  const peak = Math.max(...items.map((item) => Math.abs(item.value)), 0);
  if (peak === 0) return null;

  return (
    <figure className="bars">
      <figcaption>
        {valueKey} by {labelKey}
      </figcaption>
      <div className="bars-body">
        {items.map((item) => (
          <div className="bar-row" key={item.label}>
            <span className="bar-label" title={item.label}>
              {item.label}
            </span>
            <span className="bar-track">
              <span
                className="bar-fill"
                style={{ width: `${Math.max(2, (Math.abs(item.value) / peak) * 100)}%` }}
              />
            </span>
            <span className="bar-value">{numberFormat.format(item.value)}</span>
          </div>
        ))}
      </div>
    </figure>
  );
}
