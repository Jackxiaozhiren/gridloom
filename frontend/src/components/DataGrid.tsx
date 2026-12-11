import { useEffect, useMemo, useRef, useState } from "react";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";
import type { Cell, ColumnStats, Row, TableData } from "../types";
import { Icon } from "./Icons";

interface Props {
  table: TableData;
  onFile?: (file: File) => void;
}

function format(value: Cell): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  return String(value);
}

function histogram(values: Cell[]): number[] {
  const buckets = new Array(12).fill(0);
  const numeric = values
    .filter((value): value is number => typeof value === "number" && Number.isFinite(value))
    .slice(0, 500);
  if (numeric.length) {
    const min = Math.min(...numeric);
    const max = Math.max(...numeric);
    numeric.forEach((value) => {
      const index = max === min ? 0 : Math.min(11, Math.floor(((value - min) / (max - min)) * 12));
      buckets[index] += 1;
    });
  } else {
    const counts = new Map<string, number>();
    values.slice(0, 500).forEach((value) => counts.set(String(value), (counts.get(String(value)) ?? 0) + 1));
    [...counts.values()].slice(0, 12).forEach((count, index) => {
      buckets[index] = count;
    });
  }
  const peak = Math.max(...buckets, 1);
  return buckets.map((value) => value / peak);
}

function ColumnBadge({ column }: { column: ColumnStats }) {
  const warnings = column.warnings ?? [];
  const leakage = warnings.some((warning) => /leakage/i.test(warning));
  const key = warnings.some((warning) => /identifier|key/i.test(warning));
  const anomaly = (column.iqr_outlier_ratio ?? 0) > 0.03;
  if (!leakage && !key && !anomaly) return null;
  return (
    <span className={`badge ${leakage ? "badge-danger" : key ? "badge-warn" : "badge-neutral"}`}>
      {leakage ? "Data leakage" : key ? "High-cardinality ID" : "Outliers"}
    </span>
  );
}

export function DataGrid({ table, onFile }: Props) {
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(360);
  const [dragging, setDragging] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const rowHeight = 34;
  const headerHeight = 62;

  useEffect(() => {
    if (!viewport.current) return;
    const observer = new ResizeObserver(() => {
      if (viewport.current) setHeight(viewport.current.clientHeight);
    });
    observer.observe(viewport.current);
    return () => observer.disconnect();
  }, []);

  const stats = useMemo(() => {
    const lookup = new Map((table.profile?.columns ?? []).map((column) => [column.name, column]));
    return table.columns.map(
      (name) =>
        lookup.get(name) ?? {
          name,
          dtype: "value",
          missing_ratio: 0,
          distinct_count: new Set(table.rows.map((row) => row[name])).size,
          iqr_outlier_ratio: null,
          warnings: [],
        },
    );
  }, [table]);

  const columns = useMemo<ColumnDef<Row>[]>(
    () =>
      table.columns.map((name, index) => ({
        id: name,
        accessorFn: (row) => row[name],
        header: () => {
          const stat = stats[index];
          const bars = histogram(table.rows.map((row) => row[name]));
          return (
            <div className="column-head">
              <div className="column-head-top">
                <span className="column-name">{name}</span>
                <span className="dtype">{stat.dtype}</span>
              </div>
              <div className="column-head-meta">
                <span className="spark" aria-hidden="true">
                  {bars.map((value, bar) => (
                    <i key={bar} style={{ height: `${Math.max(8, value * 100)}%` }} />
                  ))}
                </span>
                <span className="muted mono">{((stat.missing_ratio ?? 0) * 100).toFixed(0)}% null</span>
                <ColumnBadge column={stat} />
              </div>
            </div>
          );
        },
        cell: (info) => {
          const value = info.getValue() as Cell;
          const stat = stats[index];
          const anomaly =
            typeof value === "number" &&
            (stat.iqr_outlier_ratio ?? 0) > 0.03 &&
            Math.abs(value) > 1000;
          return <span className={anomaly ? "cell anomaly" : "cell"}>{format(value)}</span>;
        },
      })),
    [table.columns, table.rows, stats],
  );

  const reactTable = useReactTable({ data: table.rows, columns, getCoreRowModel: getCoreRowModel() });
  const rows = reactTable.getRowModel().rows;
  const start = Math.max(0, Math.floor(scrollTop / rowHeight) - 4);
  const end = Math.min(rows.length, start + Math.ceil(height / rowHeight) + 8);
  const visible = rows.slice(start, end);

  return (
    <section
      className="panel grid-panel"
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        const file = event.dataTransfer.files[0];
        if (file) onFile?.(file);
      }}
    >
      <header className="panel-head">
        <div>
          <h2>Data</h2>
          <p className="muted">
            {table.rows.length.toLocaleString()} rows · {table.columns.length} columns · {table.source}
          </p>
        </div>
        {onFile && (
          <label className="button subtle">
            <Icon name="upload" /> Load file
            <input
              type="file"
              accept=".csv,.tsv,.parquet"
              hidden
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) onFile(file);
              }}
            />
          </label>
        )}
      </header>
      <div
        className="grid-viewport"
        ref={viewport}
        onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
      >
        <div className="grid-inner" style={{ width: table.columns.length * 168 }}>
          <div className="grid-header" style={{ height: headerHeight }}>
            {reactTable.getHeaderGroups()[0]?.headers.map((header) => (
              <div className="grid-cell head" key={header.id} style={{ width: 168 }}>
                {flexRender(header.column.columnDef.header, header.getContext())}
              </div>
            ))}
          </div>
          <div className="grid-body" style={{ height: rows.length * rowHeight }}>
            {visible.map((row, index) => (
              <div
                className={`grid-row ${index % 2 ? "odd" : ""}`}
                key={row.id}
                style={{ height: rowHeight, transform: `translateY(${(start + index) * rowHeight}px)` }}
              >
                {row.getVisibleCells().map((cell) => (
                  <div className="grid-cell" key={cell.id} style={{ width: 168 }}>
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
        {dragging && <div className="drop-overlay">Drop CSV or Parquet to analyse locally</div>}
      </div>
    </section>
  );
}
