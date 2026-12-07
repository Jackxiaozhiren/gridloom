/**
 * Fixtures for the static demo. Generated from the Python sample CSVs so both
 * modes start from identical data.
 */

import type { Table } from "./engine";

export interface DemoDataset {
  id: string;
  label: string;
  description: string;
  table: Table;
}

export const DEMO_DATASETS: DemoDataset[] = [
  {
    id: "orders",
    label: "Orders",
    description: "30 orders with dates, regions, channels and a price column.",
    table: {
      columns: ["order_id", "order_date", "region", "channel", "product", "quantity", "unit_price", "status"],
      rows: [
          {
              "order_id": 1,
              "order_date": "2026-01-05",
              "region": "North",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 2,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 2,
              "order_date": "2026-01-07",
              "region": "South",
              "channel": "Partner",
              "product": "Loom Lite",
              "quantity": 5,
              "unit_price": 89.0,
              "status": "paid"
          },
          {
              "order_id": 3,
              "order_date": "2026-01-09",
              "region": "East",
              "channel": "Online",
              "product": "Loom Pro",
              "quantity": 1,
              "unit_price": 249.0,
              "status": "pending"
          },
          {
              "order_id": 4,
              "order_date": "2026-01-12",
              "region": "West",
              "channel": "Online",
              "product": "Thread Kit",
              "quantity": 10,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 5,
              "order_date": "2026-01-15",
              "region": "North",
              "channel": "Partner",
              "product": "Loom Lite",
              "quantity": 3,
              "unit_price": 89.0,
              "status": "refunded"
          },
          {
              "order_id": 6,
              "order_date": "2026-01-18",
              "region": "South",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 4,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 7,
              "order_date": "2026-01-21",
              "region": "East",
              "channel": "Partner",
              "product": "Thread Kit",
              "quantity": 20,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 8,
              "order_date": "2026-01-24",
              "region": "West",
              "channel": "Online",
              "product": "Loom Lite",
              "quantity": 2,
              "unit_price": 89.0,
              "status": "pending"
          },
          {
              "order_id": 9,
              "order_date": "2026-02-02",
              "region": "North",
              "channel": "Online",
              "product": "Loom Pro",
              "quantity": 1,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 10,
              "order_date": "2026-02-05",
              "region": "South",
              "channel": "Online",
              "product": "Thread Kit",
              "quantity": 15,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 11,
              "order_date": "2026-02-08",
              "region": "East",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 3,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 12,
              "order_date": "2026-02-11",
              "region": "West",
              "channel": "Partner",
              "product": "Loom Lite",
              "quantity": 6,
              "unit_price": 89.0,
              "status": "paid"
          },
          {
              "order_id": 13,
              "order_date": "2026-02-14",
              "region": "North",
              "channel": "Direct",
              "product": "Thread Kit",
              "quantity": 8,
              "unit_price": 19.9,
              "status": "refunded"
          },
          {
              "order_id": 14,
              "order_date": "2026-02-17",
              "region": "South",
              "channel": "Partner",
              "product": "Loom Pro",
              "quantity": 2,
              "unit_price": 249.0,
              "status": "pending"
          },
          {
              "order_id": 15,
              "order_date": "2026-02-20",
              "region": "East",
              "channel": "Online",
              "product": "Loom Lite",
              "quantity": 4,
              "unit_price": 89.0,
              "status": "paid"
          },
          {
              "order_id": 16,
              "order_date": "2026-02-23",
              "region": "West",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 5,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 17,
              "order_date": "2026-03-01",
              "region": "North",
              "channel": "Partner",
              "product": "Loom Lite",
              "quantity": 7,
              "unit_price": 89.0,
              "status": "paid"
          },
          {
              "order_id": 18,
              "order_date": "2026-03-04",
              "region": "South",
              "channel": "Online",
              "product": "Thread Kit",
              "quantity": 25,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 19,
              "order_date": "2026-03-07",
              "region": "East",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 2,
              "unit_price": 249.0,
              "status": "refunded"
          },
          {
              "order_id": 20,
              "order_date": "2026-03-10",
              "region": "West",
              "channel": "Partner",
              "product": "Thread Kit",
              "quantity": 12,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 21,
              "order_date": "2026-03-13",
              "region": "North",
              "channel": "Online",
              "product": "Loom Lite",
              "quantity": 3,
              "unit_price": 89.0,
              "status": "paid"
          },
          {
              "order_id": 22,
              "order_date": "2026-03-16",
              "region": "South",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 6,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 23,
              "order_date": "2026-03-19",
              "region": "East",
              "channel": "Partner",
              "product": "Thread Kit",
              "quantity": 18,
              "unit_price": 19.9,
              "status": "pending"
          },
          {
              "order_id": 24,
              "order_date": "2026-03-22",
              "region": "West",
              "channel": "Online",
              "product": "Loom Pro",
              "quantity": 1,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 25,
              "order_date": "2026-03-25",
              "region": "North",
              "channel": "Direct",
              "product": "Thread Kit",
              "quantity": 9,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 26,
              "order_date": "2026-03-28",
              "region": "South",
              "channel": "Partner",
              "product": "Loom Lite",
              "quantity": 2,
              "unit_price": 89.0,
              "status": "paid"
          },
          {
              "order_id": 27,
              "order_date": "2026-04-02",
              "region": "East",
              "channel": "Online",
              "product": "Loom Pro",
              "quantity": 4,
              "unit_price": 249.0,
              "status": "paid"
          },
          {
              "order_id": 28,
              "order_date": "2026-04-05",
              "region": "West",
              "channel": "Direct",
              "product": "Thread Kit",
              "quantity": 22,
              "unit_price": 19.9,
              "status": "paid"
          },
          {
              "order_id": 29,
              "order_date": "2026-04-08",
              "region": "North",
              "channel": "Online",
              "product": "Loom Lite",
              "quantity": 5,
              "unit_price": 89.0,
              "status": "pending"
          },
          {
              "order_id": 30,
              "order_date": "2026-04-11",
              "region": "South",
              "channel": "Direct",
              "product": "Loom Pro",
              "quantity": 3,
              "unit_price": 249.0,
              "status": "paid"
          }
      ],
    },
  },
  {
    id: "support_tickets",
    label: "Support tickets",
    description: "20 resolved tickets with duration, plan and satisfaction.",
    table: {
      columns: ["ticket_id", "opened_at", "plan", "priority", "channel", "minutes_to_resolve", "satisfied", "region"],
      rows: [
          {
              "ticket_id": "T-1001",
              "opened_at": "2026-02-02",
              "plan": "Team",
              "priority": "high",
              "channel": "email",
              "minutes_to_resolve": 42,
              "satisfied": true,
              "region": "North"
          },
          {
              "ticket_id": "T-1002",
              "opened_at": "2026-02-02",
              "plan": "Free",
              "priority": "low",
              "channel": "chat",
              "minutes_to_resolve": 112,
              "satisfied": false,
              "region": "South"
          },
          {
              "ticket_id": "T-1003",
              "opened_at": "2026-02-03",
              "plan": "Business",
              "priority": "high",
              "channel": "phone",
              "minutes_to_resolve": 18,
              "satisfied": true,
              "region": "East"
          },
          {
              "ticket_id": "T-1004",
              "opened_at": "2026-02-03",
              "plan": "Team",
              "priority": "normal",
              "channel": "chat",
              "minutes_to_resolve": 64,
              "satisfied": true,
              "region": "West"
          },
          {
              "ticket_id": "T-1005",
              "opened_at": "2026-02-04",
              "plan": "Free",
              "priority": "low",
              "channel": "email",
              "minutes_to_resolve": 240,
              "satisfied": false,
              "region": "North"
          },
          {
              "ticket_id": "T-1006",
              "opened_at": "2026-02-04",
              "plan": "Business",
              "priority": "normal",
              "channel": "email",
              "minutes_to_resolve": 58,
              "satisfied": true,
              "region": "South"
          },
          {
              "ticket_id": "T-1007",
              "opened_at": "2026-02-05",
              "plan": "Team",
              "priority": "high",
              "channel": "phone",
              "minutes_to_resolve": 27,
              "satisfied": true,
              "region": "East"
          },
          {
              "ticket_id": "T-1008",
              "opened_at": "2026-02-05",
              "plan": "Free",
              "priority": "normal",
              "channel": "chat",
              "minutes_to_resolve": 96,
              "satisfied": true,
              "region": "West"
          },
          {
              "ticket_id": "T-1009",
              "opened_at": "2026-02-06",
              "plan": "Business",
              "priority": "low",
              "channel": "email",
              "minutes_to_resolve": 150,
              "satisfied": false,
              "region": "North"
          },
          {
              "ticket_id": "T-1010",
              "opened_at": "2026-02-06",
              "plan": "Team",
              "priority": "normal",
              "channel": "phone",
              "minutes_to_resolve": 39,
              "satisfied": true,
              "region": "South"
          },
          {
              "ticket_id": "T-1011",
              "opened_at": "2026-02-07",
              "plan": "Free",
              "priority": "high",
              "channel": "chat",
              "minutes_to_resolve": 88,
              "satisfied": true,
              "region": "East"
          },
          {
              "ticket_id": "T-1012",
              "opened_at": "2026-02-07",
              "plan": "Business",
              "priority": "high",
              "channel": "email",
              "minutes_to_resolve": 22,
              "satisfied": true,
              "region": "West"
          },
          {
              "ticket_id": "T-1013",
              "opened_at": "2026-02-08",
              "plan": "Team",
              "priority": "low",
              "channel": "email",
              "minutes_to_resolve": 205,
              "satisfied": false,
              "region": "North"
          },
          {
              "ticket_id": "T-1014",
              "opened_at": "2026-02-08",
              "plan": "Free",
              "priority": "normal",
              "channel": "chat",
              "minutes_to_resolve": 74,
              "satisfied": true,
              "region": "South"
          },
          {
              "ticket_id": "T-1015",
              "opened_at": "2026-02-09",
              "plan": "Business",
              "priority": "normal",
              "channel": "phone",
              "minutes_to_resolve": 31,
              "satisfied": true,
              "region": "East"
          },
          {
              "ticket_id": "T-1016",
              "opened_at": "2026-02-09",
              "plan": "Team",
              "priority": "high",
              "channel": "email",
              "minutes_to_resolve": 45,
              "satisfied": true,
              "region": "West"
          },
          {
              "ticket_id": "T-1017",
              "opened_at": "2026-02-10",
              "plan": "Free",
              "priority": "low",
              "channel": "chat",
              "minutes_to_resolve": 180,
              "satisfied": false,
              "region": "North"
          },
          {
              "ticket_id": "T-1018",
              "opened_at": "2026-02-10",
              "plan": "Business",
              "priority": "high",
              "channel": "phone",
              "minutes_to_resolve": 15,
              "satisfied": true,
              "region": "South"
          },
          {
              "ticket_id": "T-1019",
              "opened_at": "2026-02-11",
              "plan": "Team",
              "priority": "normal",
              "channel": "chat",
              "minutes_to_resolve": 52,
              "satisfied": true,
              "region": "East"
          },
          {
              "ticket_id": "T-1020",
              "opened_at": "2026-02-11",
              "plan": "Free",
              "priority": "normal",
              "channel": "email",
              "minutes_to_resolve": 132,
              "satisfied": false,
              "region": "West"
          }
      ],
    },
  },
  {
    id: "regions",
    label: "Regions",
    description: "Region metadata; used by the join example.",
    table: {
      columns: ["region", "manager", "quota", "cost_center"],
      rows: [
          {
              "region": "North",
              "manager": "Alice Chen",
              "quota": 120000,
              "cost_center": "CC-01"
          },
          {
              "region": "South",
              "manager": "Diego Ruiz",
              "quota": 110000,
              "cost_center": "CC-02"
          },
          {
              "region": "East",
              "manager": "Mei Tanaka",
              "quota": 130000,
              "cost_center": "CC-03"
          },
          {
              "region": "West",
              "manager": "Sam Okafor",
              "quota": 95000,
              "cost_center": "CC-04"
          }
      ],
    },
  },
];
