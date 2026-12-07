import { expect, test } from "@playwright/test";

test("workbench shell renders with the local engine contract", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".brand-name")).toHaveText("Gridloom");
  await expect(page.getByRole("heading", { name: "Pipeline spec" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Run/ })).toBeVisible();
  await expect(page.locator(".spec-editor")).toBeVisible();
});
