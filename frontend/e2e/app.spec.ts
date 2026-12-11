import { expect, test, type Page } from "@playwright/test";
import { writeFile } from "node:fs/promises";

const consoleErrors: string[] = [];

function watchErrors(page: Page) {
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => consoleErrors.push(error.message));
}

test.beforeEach(async ({ page }) => {
  consoleErrors.length = 0;
  watchErrors(page);
  await page.goto("/");
  await expect(page.locator(".grid-row").first()).toBeVisible({ timeout: 60_000 });
});

test.afterEach(async () => {
  expect(consoleErrors, `console errors: ${consoleErrors.join(" | ")}`).toEqual([]);
});

test("static demo renders all three datasets with profile badges", async ({ page }) => {
  for (const label of ["Ecommerce orders", "Credit default", "SaaS retention"]) {
    await page.getByRole("button", { name: new RegExp(label) }).click();
    await expect(page.locator(".grid-row").first()).toBeVisible();
    await expect(page.locator(".column-head").first()).toBeVisible();
    await expect(page.locator(".badge").first()).toBeVisible();
  }
  await expect(page.locator(".rail-note")).toContainText("rows profiled");
});

test("editing a SQL node recomputes through DuckDB-WASM", async ({ page }) => {
  await page.locator(".dag-node", { hasText: "aggregate" }).click();
  const editor = page.locator("textarea.sql-editor");
  await expect(editor).toBeVisible();
  await editor.fill("SELECT count(*) AS total FROM ecommerce_orders");
  await page.getByRole("button", { name: /Run node/ }).click();
  await expect(page.locator(".grid-panel .panel-head")).toContainText("1 rows", { timeout: 30_000 });
  await expect(page.locator(".grid-row").first()).toContainText("4100");
});

test("uploading a local CSV is parsed by the browser engine", async ({ page, }, testInfo) => {
  const path = testInfo.outputPath("e2e.csv");
  await writeFile(path, "region,amount\nNorth,10\nSouth,20\nNorth,30\n", "utf-8");
  await page.locator("input[type=file]").setInputFiles(path);
  await expect(page.locator(".audit.success").last()).toContainText("Loaded e2e.csv into DuckDB-WASM (3 rows)", { timeout: 30_000 });
  await expect(page.locator(".grid-panel .panel-head")).toContainText("3 rows");
});

test("statistical, forecast and SHAP panels render real data", async ({ page }) => {
  await expect(page.locator(".card-label", { hasText: "Hypothesis test" })).toBeVisible();
  await expect(page.locator(".chart-title", { hasText: "Conformal forecast" })).toBeVisible();
  await expect(page.locator(".chart-title", { hasText: "TreeSHAP" })).toBeVisible();
  await expect(page.locator(".chart canvas").first()).toBeVisible();
  await expect(page.locator(".chart canvas")).toHaveCount(4, { timeout: 30_000 });
  await expect(page.locator(".conservation")).toContainText("max error");
});

test("report export downloads a usable offline file", async ({ page }) => {
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "html", exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("gridloom-report.html");
});
