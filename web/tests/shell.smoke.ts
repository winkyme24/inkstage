import { expect, type Locator } from "@playwright/test";
import { validationKeys } from "../src/api/errors";
import { test as base } from "./support/smoke";
import { openSmokeSession, trackSmokeSession } from "./support/smoke-session";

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

test("opens from the shortcut and locks when a start password is set", async ({
  page,
}) => {
  const discoveryRequests: string[] = [];
  page.on("request", (request) => {
    const { pathname } = new URL(request.url());
    if (pathname === "/api/features" || pathname === "/api/extensions")
      discoveryRequests.push(pathname);
  });
  const response = await page.goto("/projects");
  expect(await response?.headerValue("content-security-policy")).toContain(
    "script-src 'self'",
  );
  await expect(
    page.getByRole("heading", {
      name: "Open Inkstage from its shortcut",
    }),
  ).toBeVisible();
  await openSmokeSession(page);
  await page.request.put("/api/local/settings/locale", {
    data: { locale: "en" },
  });
  await page.goto("/projects");
  await expect(
    page.getByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  await expect(page.getByRole("main")).toHaveCSS("outline-style", "none");
  await expect(await page.request.get("/api/current-user")).toBeOK();

  await page.evaluate(() => localStorage.removeItem("inkstage:session-key"));
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Open Inkstage from its shortcut" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/projects$/u);
  await openSmokeSession(page);

  const rejectedPassword = await page.request.put("/api/local/password", {
    data: { new_password: "short" },
  });
  expect(rejectedPassword.status()).toBe(422);
  const field = (await rejectedPassword.json()).error.params.errors[0];
  expect(field).toEqual({ field: "body.new_password", type: "too_short" });
  expect(validationKeys).toContain(`errors:validation.${field.type}`);

  const lock = page.getByRole("button", { name: "Lock Inkstage" });
  await expect(lock).toHaveCount(0);
  await page.goto("/password");
  const password = "invented-smoke-password";
  const next = page.getByLabel("New password", { exact: true });
  const confirm = page.getByLabel("Confirm new password");
  await expect(next).toHaveAccessibleDescription(/10 characters/u);
  await next.fill(password);
  await confirm.fill("invented-typo");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(confirm).toBeFocused();
  await expect(page.getByRole("alert")).toContainText(
    "The passwords don’t match.",
  );
  await confirm.fill(password);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await lock.click();
  await expect(
    page.getByRole("heading", { name: "Open Inkstage", exact: true }),
  ).toBeVisible();
  expect((await page.request.get("/api/current-user")).status()).toBe(401);
  await page.getByLabel("Start password").fill(password);
  await page
    .getByRole("button", { name: "Open Inkstage", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  await expect(await trackSmokeSession(page)).toBeOK();
  await expect(
    await page.request.put("/api/local/password", {
      data: { current_password: password, new_password: null },
    }),
  ).toBeOK();
  expect(discoveryRequests).toEqual([]);
});

test("keeps not-found and project status panels inset and compact", async ({
  page,
}) => {
  const width = 1366;
  const height = 768;
  await page.setViewportSize({ width, height });
  await openSmokeSession(page);
  await page.request.put("/api/local/settings/locale", {
    data: { locale: "en" },
  });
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
  await openSmokeSession(page);
  await page.request.put("/api/local/settings/locale", {
    data: { locale: "en" },
  });
  await page.goto("/password");
  const password = page.getByLabel("New password", { exact: true });
  await password.fill("pending input");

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
  await expect(password).toHaveValue("pending input");
  await reload.click();
  await expect(page.getByText(/reload is paused/iu)).toBeVisible();
  await expect(password).toHaveValue("pending input");

  await password.clear();
  await Promise.all([page.waitForEvent("load"), reload.click()]);
  await expect(
    page.getByRole("heading", { name: "Start password" }),
  ).toBeVisible();
  await expect(reload).toBeHidden();
  await expect(
    page.locator('script:not([src]), style, [style], img[src^="data:"]'),
  ).toHaveCount(0);
});

test("maps the validation types the real handoff route produces", async ({
  request,
}) => {
  const cases = [
    [{ token: "x" }, "string_too_short"],
    [{ token: "x".repeat(255) }, "string_too_long"],
    [{ token: 12 }, "string_type"],
    [{ token: "!".repeat(43) }, "string_pattern_mismatch"],
    [{}, "missing"],
    [{ token: "\u0000".repeat(43) }, "string_pattern_mismatch"],
  ] as const;

  for (const [data, expectedType] of cases) {
    const response = await request.post("/api/local/session", { data });
    expect(response.status()).toBe(422);
    const body = await response.json();
    expect(body.error.params.errors).toContainEqual({
      field: "body.token",
      type: expectedType,
    });
    for (const { type } of body.error.params.errors) {
      expect(validationKeys).toContain(`errors:validation.${type}`);
    }
  }
});
