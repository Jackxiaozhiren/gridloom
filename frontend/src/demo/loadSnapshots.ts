import manifestJson from "./manifest.json";
import type { Manifest, Snapshot } from "../types";

export const manifest = manifestJson as Manifest;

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

export async function loadSnapshot(id: string): Promise<Snapshot | null> {
  const response = await fetch(`${import.meta.env.BASE_URL}demo/snapshots/${id}.json`);
  if (!response.ok) return null;
  return (await response.json()) as Snapshot;
}
