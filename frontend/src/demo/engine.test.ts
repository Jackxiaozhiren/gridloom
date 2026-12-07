import { describe, expect, it } from "vitest";
import { evaluateExpression, runSpec } from "./engine";
import { DEMO_DATASETS } from "./datasets";
import { PRESETS } from "./presets";

describe("in-browser engine", () => {
  it("evaluates arithmetic and null-safe functions", () => {
    const row = { amount: 12.5, region: null };
    expect(evaluateExpression("amount * 2 + 1", row)).toBe(26);
    expect(evaluateExpression("coalesce(region, 'unknown')", row)).toBe("unknown");
    expect(evaluateExpression("amount > 100", row)).toBe(false);
  });

  it("runs every preset against its bundled dataset", () => {
    const tables = Object.fromEntries(DEMO_DATASETS.map((dataset) => [dataset.id, dataset.table]));
    for (const [datasetId, presets] of Object.entries(PRESETS)) {
      for (const preset of presets) {
        const result = runSpec(tables[datasetId], preset.spec, tables);
        expect(result.rowCount).toBeGreaterThan(0);
        expect(result.columns.length).toBeGreaterThan(0);
      }
    }
  });
});
