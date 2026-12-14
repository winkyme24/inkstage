import { expect } from "@playwright/test";
import { test } from "./support/smoke";
import { openSmokeSession } from "./support/smoke-session";

test("opens the empty usage screen against the real server", async ({
  page,
}) => {
  await openSmokeSession(page);
  await page.request.put("/api/local/settings/locale", {
    data: { locale: "en" },
  });
  await page.reload();
  await page.getByRole("link", { name: "Usage" }).press("Enter");
  await expect(page).toHaveURL(/\/me\/usage$/u);
  await expect(page.getByRole("table", { name: "By key" })).toBeVisible();
  await expect(page.getByRole("table", { name: "By model" })).toBeVisible();
});
