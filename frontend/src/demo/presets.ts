import type { SpecLike } from "./engine";

export interface Preset {
  id: string;
  name: string;
  spec: SpecLike;
}

const revenueByRegion: SpecLike = {
  title: "Revenue by region",
  steps: [
    { op: "filter", where: "status == 'paid'" },
    { op: "derive", name: "revenue", expr: "quantity * unit_price" },
    {
      op: "aggregate",
      group_by: ["region"],
      metrics: [
        { name: "revenue", agg: "sum", column: "revenue" },
        { name: "orders", agg: "count" },
      ],
    },
    { op: "sort", by: "revenue", desc: true },
  ],
};

export const PRESETS: Record<string, Preset[]> = {
  orders: [
    { id: "revenue", name: "Revenue by region", spec: revenueByRegion },
    {
      id: "channel",
      name: "Channel mix",
      spec: {
        title: "Channel mix",
        steps: [
          { op: "derive", name: "revenue", expr: "quantity * unit_price" },
          {
            op: "aggregate",
            group_by: ["channel"],
            metrics: [
              { name: "orders", agg: "count" },
              { name: "revenue", agg: "sum", column: "revenue" },
              { name: "avg_price", agg: "avg", column: "unit_price" },
            ],
          },
          { op: "sort", by: "revenue", desc: true },
        ],
      },
    },
    {
      id: "pivot",
      name: "Status by region",
      spec: {
        title: "Revenue by region and status",
        steps: [
          { op: "derive", name: "revenue", expr: "quantity * unit_price" },
          {
            op: "pivot",
            index: ["region"],
            columns: "status",
            values: "revenue",
            agg: "sum",
            fill: 0,
          },
        ],
      },
    },
    {
      id: "top",
      name: "Top orders",
      spec: {
        title: "Top 10 orders by value",
        steps: [
          { op: "derive", name: "revenue", expr: "quantity * unit_price" },
          { op: "sort", by: "revenue", desc: true },
          { op: "limit", n: 10 },
          {
            op: "select",
            columns: ["order_id", "region", "product", "revenue", "status"],
          },
        ],
      },
    },
    {
      id: "managers",
      name: "Manager rollup",
      spec: {
        title: "Revenue by account manager",
        steps: [
          { op: "filter", where: "status != 'refunded'" },
          { op: "derive", name: "revenue", expr: "quantity * unit_price" },
          {
            op: "join",
            right: "regions.csv",
            left_on: "region",
            right_on: "region",
            how: "left",
          },
          {
            op: "aggregate",
            group_by: ["manager"],
            metrics: [
              { name: "revenue", agg: "sum", column: "revenue" },
              { name: "orders", agg: "count" },
            ],
          },
          { op: "sort", by: "revenue", desc: true },
        ],
      },
    },
  ],
  support_tickets: [
    {
      id: "plan",
      name: "Resolution by plan",
      spec: {
        title: "Resolution time by plan",
        steps: [
          {
            op: "aggregate",
            group_by: ["plan"],
            metrics: [
              { name: "tickets", agg: "count" },
              { name: "avg_minutes", agg: "avg", column: "minutes_to_resolve" },
              { name: "median_minutes", agg: "median", column: "minutes_to_resolve" },
            ],
          },
          { op: "sort", by: "avg_minutes", desc: true },
        ],
      },
    },
    {
      id: "slow",
      name: "Slow tickets",
      spec: {
        title: "Tickets over an hour",
        steps: [
          { op: "filter", where: "minutes_to_resolve > 60" },
          { op: "sort", by: "minutes_to_resolve", desc: true },
          {
            op: "select",
            columns: ["ticket_id", "plan", "priority", "minutes_to_resolve", "satisfied"],
          },
        ],
      },
    },
    {
      id: "satisfaction",
      name: "Satisfaction by channel",
      spec: {
        title: "Satisfied vs unsatisfied per channel",
        steps: [
          {
            op: "pivot",
            index: ["channel"],
            columns: "satisfied",
            values: "ticket_id",
            agg: "count",
            fill: 0,
          },
        ],
      },
    },
    {
      id: "priority",
      name: "Priority load",
      spec: {
        title: "Ticket load by priority",
        steps: [
          {
            op: "aggregate",
            group_by: ["priority"],
            metrics: [
              { name: "tickets", agg: "count" },
              { name: "avg_minutes", agg: "avg", column: "minutes_to_resolve" },
            ],
          },
          { op: "sort", by: "tickets", desc: true },
        ],
      },
    },
  ],
  regions: [
    {
      id: "all",
      name: "Region roster",
      spec: {
        title: "Region roster",
        steps: [{ op: "sort", by: "quota", desc: true }],
      },
    },
  ],
};

export const DEFAULT_SPEC: SpecLike = revenueByRegion;

export function presetList(datasetId: string): Preset[] {
  return PRESETS[datasetId] ?? [];
}
