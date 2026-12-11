import credit from "../demo/snapshots/credit_default.json";
import ecommerce from "../demo/snapshots/ecommerce_orders.json";
import manifestJson from "../demo/snapshots/manifest.json";
import saas from "../demo/snapshots/saas_retention.json";
import type { Manifest, Snapshot } from "../types";

export const manifest = manifestJson as Manifest;

export const SNAPSHOTS: Record<string, Snapshot> = {
  ecommerce_orders: ecommerce as Snapshot,
  credit_default: credit as Snapshot,
  saas_retention: saas as Snapshot,
};

export const DEMO_DATASETS = [
  {
    id: "ecommerce_orders",
    label: "Ecommerce orders",
    description: "Orders, returns and post-outcome leakage trap",
    parquet: manifest.parquet_files.ecommerce_orders.path,
  },
  {
    id: "credit_default",
    label: "Credit default",
    description: "Applicant risk with missing income and outliers",
    parquet: manifest.parquet_files.credit_default.path,
  },
  {
    id: "saas_retention",
    label: "SaaS retention",
    description: "Cohort activity, MRR and churn signals",
    parquet: manifest.parquet_files.saas_retention.path,
  },
] as const;

export function snapshotFor(id: string): Snapshot | null {
  return SNAPSHOTS[id] ?? null;
}
