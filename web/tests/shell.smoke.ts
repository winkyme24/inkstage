import { expect, test as base } from "@playwright/test";

const test = base.extend<{ browserContract: void }>({
  browserContract: [
    async ({ page, baseURL }, use) => {
      const violations: string[] = [];
      page.on("console", (message) => {
        if (
          /content security policy|securitypolicyviolation/iu.test(
            message.text(),
          )
        ) {
          violations.push(message.text());
        }
      });
      await page.route("**/*", async (route) => {
        const origin = new URL(route.request().url()).origin;
        if (origin === baseURL) {
          await route.continue();
        } else {
          violations.push(`Off-origin request from the shell: ${origin}`);
          await route.abort();
        }
      });

      await use();
      expect(violations).toEqual([]);
    },
    { auto: true },
  ],
});

test("signs in and out with the SQLite-backed server", async ({ page }) => {
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account was not configured.");

  const response = await page.goto("/projects");
  expect(await response?.headerValue("content-security-policy")).toContain(
    "script-src 'self'",
  );
  await expect(page).toHaveURL(/\/login$/u);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).press("Enter");
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  await expect(page.getByRole("main")).toBeFocused();
  await expect(page.getByRole("main")).toHaveCSS("outline-style", "none");
  await expect(await page.request.get("/api/auth/me")).toBeOK();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);
});

test("recovers from a missing asset without replacing an open form", async ({
  page,
}) => {
  await page.goto("/login");
  const email = page.getByLabel("Email");
  await email.fill("pending input");

  const missingAsset = "/assets/removed-in-upgrade.js";
  const response = page.waitForResponse(
    (result) => new URL(result.url()).pathname === missingAsset,
  );
  await page.evaluate((path) => {
    const script = document.createElement("script");
    script.src = path;
    document.head.append(script);
  }, missingAsset);
  expect((await response).status()).toBe(404);

  const reload = page.getByRole("button", { name: "Reload Inkstage" });
  await expect(reload).toBeVisible();
  await expect(email).toHaveValue("pending input");
  await reload.click();
  await expect(page.getByText(/reload is paused/iu)).toBeVisible();
  await expect(email).toHaveValue("pending input");

  await email.clear();
  await Promise.all([page.waitForEvent("load"), reload.click()]);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(reload).toBeHidden();
  await expect(
    page.locator('script:not([src]), style, [style], img[src^="data:"]'),
  ).toHaveCount(0);
});
