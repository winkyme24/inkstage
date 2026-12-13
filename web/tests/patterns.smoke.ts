import { expect, type Page, type APIRequestContext } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { test } from "./support/smoke";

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

test("project paper starts at the header and fills the viewport", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?look&lang=en");
  const header = page.getByRole("banner");
  const sidebar = page
    .getByRole("complementary")
    .filter({ hasText: "Outline" });
  const [bar, paper] = await Promise.all([
    header.boundingBox(),
    sidebar.boundingBox(),
  ]);
  expect(paper?.x).toBe(0);
  expect(paper?.y).toBe(bar?.height);
  expect((paper?.y ?? 0) + (paper?.height ?? 0)).toBeGreaterThanOrEqual(768);
  const captureAction = page.getByRole("button", { name: "+ Add idea" });
  const account = page.getByRole("button", { name: "Sign out" });
  expect((await captureAction.boundingBox())?.x).toBeLessThan(
    (await account.boundingBox())?.x ?? 0,
  );
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "The ferry landing",
  );
  const body = page.getByRole("textbox", { name: "Body" });
  await expect(body).toHaveCSS("font-family", /^Georgia,/u);
  await expect(page.getByRole("combobox", { name: "Node state" })).toHaveCSS(
    "height",
    "24px",
  );
  const related = page.getByRole("complementary", { name: "Related cards" });
  const [stamp, cardName] = await Promise.all([
    related.getByText("R", { exact: true }).boundingBox(),
    related.getByText("Ferry", { exact: true }).boundingBox(),
  ]);
  expect(cardName?.x).toBeGreaterThan(stamp?.x ?? 0);
  expect(cardName?.y).toBeLessThan((stamp?.y ?? 0) + (stamp?.height ?? 0));
  await expect(body).toHaveCSS(
    "background-image",
    /repeating-linear-gradient/u,
  );
  const initialBody = await body.boundingBox();
  expect(initialBody?.height).toBeGreaterThanOrEqual(172);
  const counter = page.getByText(/4000/u);
  await expect(counter).toBeHidden();
  await body.focus();
  await expect(counter).toBeVisible();
  await body.fill("A line of manuscript.\n".repeat(12));
  expect((await body.boundingBox())?.height).toBeGreaterThan(
    initialBody?.height ?? 0,
  );
  // Keep the screenshot a short document at both desktop sizes.
  await body.fill("The ferry returned after the rain.");
  await page
    .getByRole("combobox", { name: "Node state" })
    .selectOption("rough");
  const pin = page.getByRole("button", { name: "Pin", exact: true });
  await expect(pin).toHaveAttribute("aria-pressed", "true");
  await pin.click();
  await expect(pin).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("combobox", { name: "Node state" })).toHaveValue(
    "rough",
  );
  await page
    .getByRole("combobox", { name: "Node state" })
    .selectOption("fixed");
  await pin.click();
  await body.blur();
  await capture(page, "look-1366x768");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await capture(page, "look-1920x1080");
  expect(violations).toEqual([]);
});

test("project list separates language and time and the landing carries its heading", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?look-account&lang=en");
  const row = page.getByRole("listitem");
  const [title, language, time] = await Promise.all([
    row.getByText("River Notes").boundingBox(),
    row.getByText("English").boundingBox(),
    row.getByText("1 January 2026").boundingBox(),
  ]);
  expect(title?.x).toBeLessThan(language?.x ?? 0);
  expect(language?.x).toBeLessThan(time?.x ?? 0);
  await row.getByRole("button", { name: "Rename" }).click();
  await expect(page.getByRole("main").getByRole("status")).toHaveText(
    "✓ Saved",
  );
  await capture(page, "look-project-list-1366x768");
  await page.goto(fixturePath + "?look-account&empty&lang=en");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Projects");
  await expect(page.getByRole("link", { name: "New project" })).toBeVisible();
  await expect(page.locator('img[src="/assets/lighthouse.svg"]')).toBeVisible();
  await capture(page, "look-project-empty-1366x768");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await capture(page, "look-project-empty-1920x1080");
  expect(violations).toEqual([]);
});

test("keeps the receipt in view without moving header shortcuts", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?look-shell&lang=en");
  const header = page.getByRole("banner");
  const main = page.getByRole("main");
  const shortcut = header.getByRole("button", { name: "Add idea" });
  const label = header.getByText(/^A very long name/u);
  await expect(label).toHaveAttribute("title", /^A very long name/u);
  await expect(label).toHaveCSS("text-overflow", "ellipsis");
  await expect(label).toHaveCSS("white-space", "nowrap");
  const projectTitle = label.locator("..");
  await projectTitle.focus();
  await expect(projectTitle).toBeFocused();
  expect(
    await projectTitle.evaluate(
      (item) => getComputedStyle(item, "::after").content,
    ),
  ).toContain("the furthest edge of the river");
  await expect(header).toHaveCSS("height", "66px");
  await expect(main).toHaveCSS("display", "block");
  expect(
    (await main.getByText("First short paragraph.").boundingBox())?.height,
  ).toBeLessThan(60);
  const disabled = main.getByRole("button", { name: "Delete draft" });
  await expect(disabled).toBeDisabled();
  await expect(disabled).toHaveCSS("text-decoration-line", "none");
  await expect(disabled).toHaveCSS("background-color", "rgb(245, 240, 236)");

  const before = await shortcut.boundingBox();
  await main.getByRole("button", { name: "Show long content" }).click();
  await main.getByRole("button", { name: "Save at the bottom" }).click();
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  const receipt = header.getByRole("status");
  await expect(receipt).toHaveText("✓ Saved");
  await expect(receipt).toBeInViewport();
  expect((await shortcut.boundingBox())?.x).toBeCloseTo(before?.x ?? 0);
  expect((await header.boundingBox())?.y).toBe(0);
  expect(violations).toEqual([]);
});

for (const language of ["en", "zh-CN"]) {
  test(
    "keeps crowded project navigation on one row in " + language,
    async ({ page, request }) => {
      const label = (zh: string, en: string) => (language === "en" ? en : zh);
      const screenshotDir = process.env.INKSTAGE_SCENES_SCREENSHOTS;
      await page.setViewportSize({ width: 1366, height: 768 });
      const violations = await openFixture(
        page,
        request,
        "?look-shell&crowded&lang=" + language,
      );
      const header = page.getByRole("banner");
      const nav = header.getByRole("navigation", {
        name: label("项目导航", "Project navigation"),
      });
      const title = header.getByText(/^A very long name/u);
      const outline = nav.getByRole("link", { name: label("脉络", "Outline") });
      const writing = nav.getByRole("link", { name: label("正文", "Writing") });
      const more = nav.getByRole("button", { name: /^(More|更多)/u });
      const transfer = nav.getByRole("link", {
        name: label("导入导出", "Import and export"),
      });
      const settings = nav.getByRole("link", {
        name: label("项目设置", "Project settings"),
      });

      await expect(title).toHaveAttribute("title", /^A very long name/u);
      await expect(header).toHaveCSS("height", "66px");
      await expect(outline).toBeVisible();
      await expect(writing).toBeVisible();
      const overflowWidth = (await more.isVisible()) ? 1366 : 1300;
      await page.setViewportSize({ width: overflowWidth, height: 768 });
      await expect(transfer).toHaveCount(0);
      await expect(more).toHaveAttribute("data-current", "true");
      await expect(more).toHaveAccessibleName(
        /contains the current page|包含当前页面/u,
      );
      if (screenshotDir) {
        await mkdir(screenshotDir, { recursive: true });
        await page.screenshot({
          path: join(screenshotDir, language + "-06-header.png"),
        });
      }

      await more.focus();
      await more.press("ArrowDown");
      await expect(more).toHaveAttribute("aria-expanded", "true");
      await expect(transfer).toHaveAttribute("aria-current", "page");
      const list = nav.locator("[id]").getByRole("link");
      await expect(list.first()).toBeFocused();
      const order = await list.evaluateAll((links) =>
        links.map((link) =>
          new URL((link as HTMLAnchorElement).href).pathname.split("/").at(-1),
        ),
      );
      const registered = [
        "outline",
        "scenes",
        "cards",
        "ideas",
        "help",
        "adoptions",
        "settings",
        "transfer",
        "books",
        "screenplays",
      ];
      expect(order).toEqual(registered.filter((id) => order.includes(id)));
      if (language === "en") await expect(settings).toBeVisible();
      if (screenshotDir)
        await page.screenshot({
          path: join(screenshotDir, language + "-07-header-more.png"),
        });

      await list.first().press("End");
      await expect(list.last()).toBeFocused();
      await list.last().press("Escape");
      await expect(more).toBeFocused();
      await expect(more).toHaveAttribute("aria-expanded", "false");
      await more.press("Enter");
      await transfer.press("Enter");
      await expect(more).toBeFocused();
      await expect(more).toHaveAttribute("aria-expanded", "false");

      for (const width of [1366, 1300]) {
        await page.setViewportSize({ width, height: 768 });
        await expect(header).toHaveCSS("height", "66px");
        await expect(outline).toBeVisible();
        await expect(writing).toBeVisible();
        await expect
          .poll(() =>
            header.getByRole("link").evaluateAll(
              (links, width) =>
                links.every((link) => {
                  const { left, right } = link.getBoundingClientRect();
                  return left >= 0 && right <= width;
                }),
              width,
            ),
          )
          .toBe(true);
      }

      await more.focus();
      await more.press("Enter");
      await transfer.focus();
      await page.setViewportSize({ width: 1299, height: 768 });
      await expect(more).toHaveCount(0);
      await expect(nav.getByRole("link")).toHaveCount(10);
      await expect(transfer).toHaveAttribute("aria-current", "page");
      await expect(transfer).toBeFocused();

      await page.setViewportSize({ width: overflowWidth, height: 768 });
      await expect(more).toBeFocused();
      await expect(more).toHaveAttribute("aria-expanded", "false");
      await writing.click();
      await expect(writing).toHaveAttribute("aria-current", "page");
      await expect(more).not.toHaveAttribute("data-current");
      expect(violations).toEqual([]);
    },
  );
}

async function checkContrast(page: Page) {
  const pairs = await page.evaluate(() => {
    const pairs = [
      ["color-text", "color-background", 4.5],
      ["pattern-placeholder", "color-proposal-surface", 4.5],
      ["pattern-selected-small", "color-tree-selected", 4.5],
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

test("nested menu Escape and save shortcuts stay in their own surface", async ({
  page,
  request,
}) => {
  const violations = await openFixture(page, request, "?lang=en");
  const opener = page.getByRole("button", { name: "Open dialog" });
  await opener.press("Enter");
  const dialog = page.getByRole("dialog", {
    name: "Edit additional information",
  });
  const title = dialog.getByRole("textbox", { name: "Title" });
  await title.fill("Unsaved dialog title");
  await title.press("Control+s");
  const actions = dialog.getByRole("button", { name: "Dialog actions" });
  await actions.press("ArrowDown");
  const menu = dialog.getByRole("menu", { name: "Dialog actions" });
  await expect(
    menu.getByRole("menuitem", { name: "Inspect details" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(dialog).toBeVisible();
  await expect(actions).toBeFocused();
  await expect(title).toHaveValue("Unsaved dialog title");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.getByText("Not saved", { exact: true })).toBeVisible();
  expect(violations).toEqual([]);
});

test("sub-navigation preserves the draft and pagers keep focus at the ends", async ({
  page,
  request,
}) => {
  const violations = await openFixture(page, request, "?lang=en");
  const search = page.getByRole("searchbox", { name: "Search entries" });
  await search.fill("station");
  const tags = page.getByRole("textbox", { name: "Tags" });
  await tags.fill("Unsubmitted tag");
  await page.getByRole("link", { name: "Results and empty states" }).click();
  await expect(page).toHaveURL(/\/patterns-review\/results#results$/u);
  await expect(search).toHaveValue("station");
  await expect(tags).toHaveValue("Unsubmitted tag");
  await expect(
    page.getByRole("link", { name: "Results and empty states" }),
  ).toHaveAttribute("aria-current", "page");
  await page.getByRole("button", { name: "Next page" }).press("Enter");
  await expect(page.getByText("Page 2", { exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Previous page" }).press("Enter");
  await expect(page.getByText("Page 1", { exact: true })).toBeFocused();
  expect(violations).toEqual([]);
});

test("menus in a table escape clipping on desktop and narrow viewports", async ({
  page,
  request,
}) => {
  const violations = await openFixture(page, request, "?lang=en");
  for (const width of [1366, 360]) {
    await page.setViewportSize({ width, height: 768 });
    const trigger = page.getByRole("button", { name: "Row actions two" });
    await trigger.scrollIntoViewIfNeeded();
    await trigger.press("ArrowDown");
    const menu = page.getByRole("menu", { name: "Row actions two" });
    const last = menu.getByRole("menuitem", { name: "Remove record" });
    await expect(menu).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("End");
    await expect(last).toBeFocused();
    await expect(last).toBeInViewport({ ratio: 1 });
    expect(
      await last.evaluate((item) => {
        const { left, top, width, height } = item.getBoundingClientRect();
        const hit = document.elementFromPoint(
          left + width / 2,
          top + height / 2,
        );
        return item === hit || item.contains(hit);
      }),
    ).toBe(true);
    await capture(page, "table-menu-" + width, false);
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
  }
  expect(violations).toEqual([]);
});

test("text areas grow with wrapping, and long dialogs scroll as a whole", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 760, height: 560 });
  const violations = await openFixture(page, request);
  await page.getByRole("button", { name: "打开对话框" }).press("Enter");
  const dialog = page.getByRole("dialog", { name: "编辑补充信息" });
  const note = dialog.getByRole("textbox", { name: "一句说明" });
  const startingHeight = (await note.boundingBox())?.height ?? 0;
  const value = "这段文字会按字段的实际宽度自动折行并完整保留最后一行。".repeat(
    32,
  );
  await note.fill(value);
  await expect(note).toHaveAccessibleDescription(
    Array.from(value).length + " / 240 个字符",
  );
  expect((await note.boundingBox())?.height).toBeGreaterThan(startingHeight);
  expect(
    await note.evaluate(
      (field) => field.scrollHeight <= field.clientHeight + 1,
    ),
  ).toBe(true);
  expect(
    await dialog.evaluate((frame) => frame.scrollHeight > frame.clientHeight),
  ).toBe(true);
  await capture(page, "growing-dialog-760x560", false);
  const removedRules = await page.evaluate(() => {
    let removed = 0;
    for (const sheet of document.styleSheets) {
      for (let index = sheet.cssRules.length - 1; index >= 0; index--) {
        const rule = sheet.cssRules[index];
        if (
          rule instanceof CSSSupportsRule &&
          rule.conditionText.includes("field-sizing")
        ) {
          sheet.deleteRule(index);
          removed++;
        }
      }
    }
    return removed;
  });
  expect(removedRules).toBeGreaterThan(0);
  await note.fill(value + "\n最后一行");
  expect(
    await note.evaluate(
      (field) => field.scrollHeight <= field.clientHeight + 1,
    ),
  ).toBe(true);
  expect(violations).toEqual([]);
});

test("folded details keep the entire cover and allow it to be hidden", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1299, height: 768 });
  const violations = await openFixture(page, request, "?lang=en");
  await page.getByRole("button", { name: "Show related cards" }).press("Enter");
  const details = page.getByRole("complementary", { name: "Related cards" });
  const cover = details.locator('img[src="/assets/lighthouse.svg"]');
  await expect(cover).toBeVisible();
  const size = await cover.boundingBox();
  expect(size?.width).toBeLessThanOrEqual(238);
  expect((size?.width ?? 0) / (size?.height ?? 1)).toBeCloseTo(340 / 218, 2);
  await details
    .getByRole("button", { name: "Hide cover" })
    .scrollIntoViewIfNeeded();
  await capture(page, "folded-cover-1299x768", false);
  await details.getByRole("button", { name: "Hide cover" }).click();
  await expect(cover).toHaveCount(0);
  expect(violations).toEqual([]);
});

test("a double click runs a confirmation once without caller busy state", async ({
  page,
  request,
}) => {
  const violations = await openFixture(page, request, "?lang=en");
  await page.getByRole("button", { name: "Remove item" }).press("Enter");
  const dialog = page.getByRole("dialog", { name: "Remove this record?" });
  const confirm = dialog.getByRole("button", { name: "Confirm removal" });
  await confirm.dblclick();
  await expect(page.locator('[aria-label="Confirmation count"]')).toHaveText(
    "1",
  );
  expect(violations).toEqual([]);
});

test("the Chinese password warning states the minimum length", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?password");
  await page.getByRole("button", { name: "修改密码" }).click();
  const field = page.getByLabel("新密码", { exact: true });
  await expect(field).toHaveAccessibleDescription("新密码至少需要 10 个字符");
  await expect(field).toBeFocused();
  if (screenshotDir)
    await page.screenshot({
      path: join(screenshotDir, "password-change-warning-1366x768.png"),
    });
  expect(violations).toEqual([]);
});

test("card picker keeps long names, missing selections and keyboard order under CSP", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const violations = await openFixture(page, request, "?picker");
  const search = page.getByRole("searchbox", { name: "搜索卡片" });
  const selected = page.getByRole("list", { name: "已选卡片" });
  const first = page.getByRole("button", { name: "巡路人" });
  await expect(selected.getByText("引用缺失")).toBeVisible();
  await search.focus();
  const ime = await page.context().newCDPSession(page);
  await ime.send("Input.imeSetComposition", {
    text: "ditu",
    selectionStart: 4,
    selectionEnd: 4,
  });
  await expect(search).toHaveValue("ditu");
  await expect(first).toBeVisible();
  await ime.send("Input.insertText", { text: "地图" });
  await expect(search).toHaveValue("地图");
  await expect(first).toHaveCount(0);
  await ime.detach();
  await page.getByRole("button", { name: "清空搜索" }).click();
  await search.press("ArrowDown");
  await expect(first).toBeFocused();
  await first.press("ArrowDown");
  const long = page.getByRole("button", {
    name: "沿着山城旧站一路延伸直到雨水汇入河道之前的那段非常长的街道名称",
    exact: true,
  });
  await expect(long).toBeFocused();
  await long.press("Space");
  await expect(long).toHaveAttribute("aria-pressed", "true");
  await expect(first).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByRole("button", { name: "新建卡片" })).toBeDisabled();
  await page.getByRole("button", { name: "下一页" }).press("Enter");
  await expect(page.getByText("第 2 页", { exact: true })).toBeFocused();
  await expect(selected.getByRole("listitem")).toHaveCount(2);
  await selected.getByRole("button", { name: "移除 旧车票" }).press("Enter");
  await expect(
    selected.getByRole("button", { name: /移除 沿着山城/u }),
  ).toBeFocused();
  await page.getByRole("button", { name: "新建卡片" }).click();
  await expect(page.getByText("页面已收到新建卡片操作")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(violations).toEqual([]);
});

test("keeps card selections and the limit visible while scrolling a 50-result dialog", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?lang=en&picker-dialog");
  await page
    .getByRole("button", { name: "Open the card picker" })
    .press("Enter");
  const dialog = page.getByRole("dialog", { name: "Choose cards for a scene" });
  const search = dialog.getByRole("searchbox");
  const first = dialog.getByRole("button", {
    name: "Fixture card 1",
    exact: true,
  });
  const last = dialog.getByRole("button", {
    name: "Fixture card 50",
    exact: true,
  });
  const selected = dialog.getByRole("list", { name: "Selected cards" });
  await search.press("ArrowDown");
  await expect(first).toBeFocused();
  await first.press("Space");
  await first.press("End");
  await expect(last).toBeFocused();
  await last.press("Space");
  await expect(last).toBeInViewport();
  await expect(
    selected.getByText("Fixture card 1", { exact: true }),
  ).toBeInViewport();
  await expect(
    selected.getByText("Fixture card 50", { exact: true }),
  ).toBeInViewport();
  await expect(
    dialog.getByText("2 of 2 cards selected.", { exact: false }),
  ).toBeInViewport();
  await expect(
    dialog.getByText("Remove a card before adding another."),
  ).toBeInViewport();
  await expect(
    dialog.getByRole("button", { name: "Fixture card 49", exact: true }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(violations).toEqual([]);
});

test("keeps results reachable with 30 long card selections on a desktop", async ({
  page,
  request,
}) => {
  const viewport = { width: 1366, height: 768 };
  await page.setViewportSize(viewport);
  const violations = await openFixture(
    page,
    request,
    "?lang=en&picker-dialog&picker-many",
  );
  await page.getByRole("button", { name: "Open the card picker" }).click();
  const dialog = page.getByRole("dialog", { name: "Choose cards for a scene" });
  const selected = dialog.getByRole("list", { name: "Selected cards" });
  await expect(selected.getByRole("listitem")).toHaveCount(30);
  const dimensions = await selected.evaluate(
    ({ clientHeight, scrollHeight }) => ({
      clientHeight,
      scrollHeight,
    }),
  );
  expect(dimensions.clientHeight).toBeLessThan(viewport.height / 3);
  expect(dimensions.scrollHeight).toBeGreaterThan(dimensions.clientHeight);
  const lastSelected = selected.getByRole("button", {
    name: /^Remove Fixture card 30 /u,
  });
  await lastSelected.focus();
  await expect(lastSelected).toBeInViewport();
  await expect(
    dialog.getByText("Remove a card before adding another."),
  ).toBeInViewport();

  const search = dialog.getByRole("searchbox");
  await search.press("ArrowDown");
  await page.keyboard.press("End");
  const lastResult = dialog.getByRole("button", { name: "Fixture card 50" });
  await expect(lastResult).toBeFocused();
  await expect(lastResult).toBeInViewport();
  await expect(
    dialog.getByText("30 of 30 cards selected.", { exact: false }),
  ).toBeInViewport();
  expect(violations).toEqual([]);
});

test("keeps conflict actions reachable with 30,000 characters at 1366 by 768", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const violations = await openFixture(page, request, "?lang=en&long-conflict");
  const dialog = page.getByRole("dialog", { name: "This version has changed" });
  await expect(dialog).toBeVisible();
  const mine = dialog.locator("dd").first();
  expect((await mine.textContent())?.length).toBe(30_000);
  const scrolls = await dialog.evaluate(
    (element) => element.scrollHeight > element.clientHeight,
  );
  expect(scrolls).toBe(true);
  const keep = dialog.getByRole("button", { name: "Keep my draft" });
  await keep.focus();
  await expect(keep).toBeFocused();
  await expect(keep).toBeInViewport();
  expect(violations).toEqual([]);
});
