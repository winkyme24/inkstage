import { expect } from "@playwright/test";
import { test } from "./support/smoke";

test("opens the empty usage screen against the real server", async ({
  page,
}) => {
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account was not configured.");
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).press("Enter");
  await page.getByRole("link", { name: "Usage" }).press("Enter");
  await expect(page).toHaveURL(/\/me\/usage$/u);
  await expect(
    page.getByRole("heading", { name: "No actions yet" }),
  ).toBeVisible();
  await expect(page.getByRole("table", { name: "By key" })).toContainText(
    "No calls for this month.",
  );
  await expect(page.getByRole("table", { name: "By model" })).toContainText(
    "No calls for this month.",
  );
});
