import { expect, type Locator } from "@playwright/test";
import { validationKeys } from "../src/api/errors";
import { test as base } from "./support/smoke";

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
  const discoveryRequests: string[] = [];
  page.on("request", (request) => {
    const { pathname } = new URL(request.url());
    if (pathname === "/api/features" || pathname === "/api/extensions")
      discoveryRequests.push(pathname);
  });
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
  await expect(
    page.getByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  await expect(page.getByRole("main")).toBeFocused();
  await expect(page.getByRole("main")).toHaveCSS("outline-style", "none");
  await expect(await page.request.get("/api/auth/me")).toBeOK();

  const rejectedPassword = await page.request.post("/api/auth/password", {
    data: { current_password: password, new_password: "short" },
  });
  expect(rejectedPassword.status()).toBe(422);
  const field = (await rejectedPassword.json()).error.params.errors[0];
  expect(field).toEqual({ field: "body.new_password", type: "too_short" });
  expect(validationKeys).toContain(`errors:validation.${field.type}`);

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);
  expect(discoveryRequests).toEqual([]);
});

test("keeps not-found and project status panels inset and compact", async ({
  page,
}) => {
  const width = 1366;
  const height = 768;
  await page.setViewportSize({ width, height });
  await expect(
    await page.request.post("/api/auth/login", {
      data: {
        email: process.env.INKSTAGE_SMOKE_EMAIL,
        password: process.env.INKSTAGE_SMOKE_PASSWORD,
      },
    }),
  ).toBeOK();
  const main = page.getByRole("main");
  const header = page.getByRole("banner");
  async function expectInset(panel: Locator) {
    await expect(panel).toBeVisible();
    const [box, bar] = await Promise.all([
      panel.boundingBox(),
      header.boundingBox(),
    ]);
    expect(box?.x).toBeGreaterThan(0);
    expect((box?.x ?? width) + (box?.width ?? width)).toBeLessThan(width);
    expect(box?.y).toBeGreaterThan((bar?.y ?? 0) + (bar?.height ?? 0));
    expect((box?.y ?? height) + (box?.height ?? height)).toBeLessThan(
      height / 2,
    );
  }
  await page.goto("/missing-screen-example");
  await expect(
    main.getByRole("heading", { name: "Page not found" }),
  ).toBeVisible();
  await expectInset(main.locator("section"));

  const project = "00000000-0000-4000-8000-000000000042";
  let release = () => {};
  const finish = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/api/projects/${project}`, async (route) => {
    await finish;
    await route.continue();
  });
  try {
    await Promise.all([
      page.waitForRequest(
        (request) =>
          new URL(request.url()).pathname === `/api/projects/${project}`,
      ),
      page.goto(`/p/${project}`),
    ]);
    await expect(header).toBeVisible();
    await expectInset(main.getByRole("status"));
  } finally {
    release();
  }
  await expect(
    main.getByRole("heading", { name: "Something went wrong" }),
  ).toBeVisible();
  await expectInset(main.locator("section"));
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

test("maps the validation types the real sign-in route produces", async ({
  request,
}) => {
  const cases = [
    [{ email: "x", password: "invented" }, "too_short"],
    [
      { email: `${"x".repeat(255)}@example.test`, password: "invented" },
      "too_long",
    ],
    [{ email: 12, password: "invented" }, "string_type"],
    [{ email: "invalid", password: "invented" }, "string_pattern_mismatch"],
    [{ password: "invented" }, "missing"],
    [
      { email: "invalid\u0000@example.test", password: "invented" },
      "value_error",
    ],
  ] as const;

  for (const [data, expectedType] of cases) {
    const response = await request.post("/api/auth/login", { data });
    expect(response.status()).toBe(422);
    const body = await response.json();
    expect(body.error.params.errors).toContainEqual({
      field: "body.email",
      type: expectedType,
    });
    for (const { type } of body.error.params.errors) {
      expect(validationKeys).toContain(`errors:validation.${type}`);
    }
  }
});
