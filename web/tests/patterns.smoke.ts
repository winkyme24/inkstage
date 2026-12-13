import {
  expect,
  test,
  type Page,
  type APIRequestContext,
} from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";

const fixturePath = "/tests/fixtures/patterns.html";
const web = fileURLToPath(new URL("../", import.meta.url));
const screenshotDir = process.env.INKSTAGE_PATTERN_SCREENSHOTS;
let assets: Map<string, string | Buffer>;

test.beforeAll(async () => {
  const bundle = await build({
    root: web,
    logLevel: "error",
    build: { write: false, rollupOptions: { input: join(web, fixturePath) } },
  });
  if (Array.isArray(bundle) || !("output" in bundle))
    throw new Error("Expected one pattern fixture bundle.");
  assets = new Map(
    bundle.output.map((entry) => [
      "/" + entry.fileName,
      entry.type === "chunk"
        ? entry.code
        : typeof entry.source === "string"
          ? entry.source
          : Buffer.from(entry.source),
    ]),
  );
  if (screenshotDir) await mkdir(screenshotDir, { recursive: true });
});

async function openFixture(
  page: Page,
  request: APIRequestContext,
  search = "",
) {
  const server = await request.get("/login");
  const csp = server.headers()["content-security-policy"];
  const origin = new URL(server.url()).origin;
  expect(await server.text()).not.toContain("/tests/fixtures/patterns");
  expect(csp).toContain("style-src 'self'");
  expect(csp).toContain("script-src 'self'");
  const violations: string[] = [];
  page.on("console", (message) => {
    if (
      /content security policy|securitypolicyviolation/iu.test(message.text())
    )
      violations.push(message.text());
  });
  page.on("pageerror", (error) => violations.push(error.message));
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) {
      violations.push("Off-origin request: " + url.origin);
      await route.abort();
      return;
    }
    const path = url.pathname;
    const asset = assets.get(path);
    if (asset === undefined) return route.continue();
    const contentType = path.endsWith(".css")
      ? "text/css"
      : path.endsWith(".js")
        ? "text/javascript"
        : "text/html";
    return route.fulfill({
      body: asset,
      contentType,
      headers: { "content-security-policy": csp ?? "" },
    });
  });
  await page.goto(fixturePath + search);
  return violations;
}

async function capture(page: Page, name: string, fullPage = true) {
  if (screenshotDir)
    await page.screenshot({
      path: join(screenshotDir, "patterns-" + name + ".png"),
      fullPage,
    });
}

async function checkContrast(page: Page) {
  const pairs = await page.evaluate(() => {
    const pairs = [
      ["color-text", "color-background", 4.5],
      ["pattern-placeholder", "color-proposal-surface", 4.5],
      ["pattern-field-label", "color-background", 4.5],
      ["color-tree-status", "pattern-disabled-surface", 4.5],
      ["pattern-notice-text", "color-tree-surface", 4.5],
      ["color-error-text", "color-error-surface", 4.5],
      ["color-success-text", "color-success-surface", 4.5],
      ["color-on-action", "pattern-danger", 4.5],
      ["color-control-border", "color-proposal-surface", 3],
      ["color-focus", "color-setup-surface", 3],
    ] as const;
    const palette = getComputedStyle(document.documentElement);
    function luminance(role: string) {
      const hex = palette.getPropertyValue("--" + role).trim();
      const linear = [1, 3, 5].map((index) => {
        const component =
          Number.parseInt(hex.slice(index, index + 2), 16) / 255;
        return component <= 0.04045
          ? component / 12.92
          : ((component + 0.055) / 1.055) ** 2.4;
      });
      return (
        0.2126 * (linear[0] ?? 0) +
        0.7152 * (linear[1] ?? 0) +
        0.0722 * (linear[2] ?? 0)
      );
    }
    return pairs.map(([fg, bg, minimum]) => {
      const foreground = luminance(fg);
      const background = luminance(bg);
      return {
        fg,
        bg,
        minimum,
        ratio:
          (Math.max(foreground, background) + 0.05) /
          (Math.min(foreground, background) + 0.05),
      };
    });
  });
  for (const { fg, bg, minimum, ratio } of pairs) {
    expect(ratio, fg + " on " + bg).toBeGreaterThanOrEqual(minimum);
  }
}

test("Radix dialog and confirmation trap focus under the server CSP", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?lang=en");
  const opener = page.getByRole("button", { name: "Open dialog" });
  await opener.press("Enter");
  const dialog = page.getByRole("dialog", {
    name: "Edit additional information",
  });
  await expect(dialog).toBeVisible();
  await expect(page.locator("body")).toHaveCSS("overflow", "hidden");
  const close = dialog.getByRole("button", { name: "Close" });
  const done = dialog.getByRole("button", { name: "Done" });
  await expect(close).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(done).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  await expect(page.locator("style, script:not([src])")).toHaveCount(0);
  await capture(page, "dialog-1366x768", false);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.locator("body")).not.toHaveCSS("overflow", "hidden");
  await expect(opener).toBeFocused();
  const remove = page.getByRole("button", { name: "Remove item" });
  await remove.press("Enter");
  const confirmation = page.getByRole("dialog", {
    name: "Remove this record?",
  });
  await expect(
    confirmation.getByRole("button", { name: "Cancel" }),
  ).toBeFocused();
  await capture(page, "confirm-1366x768", false);
  await page.keyboard.press("Escape");
  await expect(confirmation).toBeHidden();
  await expect(remove).toBeFocused();
  await expect(
    page.getByRole("button", {
      name: "The old station and the surrounding streets",
    }),
  ).toBeVisible();
  expect(violations).toEqual([]);
});

test("patterns wrap at desktop and narrow widths and expose menu reasons", async ({
  page,
  request,
}) => {
  const violations = await openFixture(page, request);
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
    [360, 740],
  ] as const) {
    await page.setViewportSize({ width, height });
    await expect(
      page.getByRole("heading", { name: "共用页面组件" }),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await capture(page, width + "x" + height);
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.getByRole("button", { name: "更多操作" }).press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  const disabled = page.getByRole("menuitem", { name: "移动记录" });
  await expect(disabled).toBeFocused();
  await expect(disabled).toHaveAccessibleDescription(
    "需要先选择一个有权限的目标位置。",
  );
  await capture(page, "menu-1366x768");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "更多操作" })).toBeFocused();
  const summary = page.locator("summary");
  await summary.press("Space");
  await expect(page.getByRole("textbox", { name: "来源说明" })).toBeVisible();
  await summary.press("Enter");
  await expect(page.getByRole("textbox", { name: "来源说明" })).toBeHidden();
  await checkContrast(page);

  const zhOpener = page.getByRole("button", { name: "打开对话框" });
  await zhOpener.press("Enter");
  await expect(
    page.getByRole("dialog", { name: "编辑补充信息" }),
  ).toBeVisible();
  await capture(page, "dialog-zh-1366x768", false);
  await page.keyboard.press("Escape");
  await expect(zhOpener).toBeFocused();

  await page.goto(fixturePath + "?loading");
  await expect(page.getByRole("status")).toHaveCount(2);
  await capture(page, "loading-1366x768");
  expect(violations).toEqual([]);
});
