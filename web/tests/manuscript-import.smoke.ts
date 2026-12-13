import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    writing: "Writing",
    entry: "Import finished chapters",
    file: "Choose a manuscript",
    read: "Read the decoded text",
    check: "Check chapter breaks",
    report: "Read the import report",
    position: "Choose position",
    confirm: "Confirm import",
    remove: "Remove this import",
    removeConfirm: "Remove unchanged scenes",
    done: "1 scene imported",
    removed: "1 unchanged scene removed.",
    omitted: "Leave out",
    download: "Save report as text",
    back: "Back to scenes",
    leave: "Leave import",
    recover: "Recover import result",
    earlier: "Earlier imports",
    menu: "Scene list actions",
    plan: "Planned scenes",
    ending: "Include Chapter 2 South jetty",
    text: "Mira closed the blue gate.",
  },
  "zh-CN": {
    writing: "正文",
    entry: "导入已写好的章节",
    file: "选择原稿",
    read: "查看读出来的文字",
    check: "核对分章",
    report: "看导入报告",
    position: "选择放入位置",
    confirm: "确认导入",
    remove: "移除这次导入",
    removeConfirm: "移除未改动的场",
    done: "已导入 1 场",
    removed: "已移除 1 个未改动的场。",
    omitted: "这次不收",
    download: "保存报告为文本",
    back: "返回正文",
    leave: "离开导入",
    recover: "取回导入结果",
    earlier: "此前的导入",
    menu: "场列表操作",
    plan: "将创建的场",
    ending: "收录 第二章 南码头",
    text: "雨停后，林岚合上了蓝色的大门。",
  },
} as const;

const source = {
  en: "Chapter 1 Blue gate\nMira closed the blue gate.\n\nChapter 2 South jetty\nA pilot lit a lamp.",
  "zh-CN":
    "第一章 蓝色的大门\n雨停后，林岚合上了蓝色的大门。\n\n第二章 南码头\n渡船上的年轻人点起了灯。",
};

async function capture(page: Page, locale: string, state: string) {
  const folder = process.env.INKSTAGE_MANUSCRIPT_SCREENSHOTS;
  if (!folder) return;
  await mkdir(folder, { recursive: true });
  await page.screenshot({
    path: join(folder, `${locale}-${state}.png`),
    fullPage: true,
  });
}

for (const locale of ["en", "zh-CN"] as const) {
  test(`previews, imports and removes finished chapters in ${locale}`, async ({
    page,
  }) => {
    const words = labels[locale];
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    page.on("console", (message) => {
      if (/content security policy|refused to/iu.test(message.text()))
        failures.push(message.text());
    });
    await page.setViewportSize(
      locale === "en"
        ? { width: 1366, height: 768 }
        : { width: 1920, height: 1080 },
    );
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    await expect(
      await page.request.post("/api/auth/login", { data: { email, password } }),
    ).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const created = await page.request.post("/api/projects", {
      data: { name: "港口灯标", writing_language: locale },
    });
    await expect(created).toBeOK();
    const project =
      (await created.json()) as components["schemas"]["ProjectOutput"];
    const path = `/api/projects/${project.id}`;
    try {
      await page.goto(`/p/${project.id}`);
      await page
        .getByRole("link", { name: words.writing, exact: true })
        .click();
      await page
        .getByRole("button", { name: words.entry, exact: true })
        .press("Enter");
      await expect(
        page.getByRole("heading", { name: words.file }),
      ).toBeFocused();
      await capture(page, locale, "01-file");
      await page.locator('input[type="file"]').setInputFiles({
        name: "harbour.txt",
        mimeType: "text/plain",
        buffer: Buffer.from(source[locale]),
      });
      await page.getByRole("button", { name: words.read }).click();
      await expect(
        page.getByText(words.text, { exact: false }).first(),
      ).toBeVisible();
      await capture(page, locale, "02-sample");
      await page.getByRole("button", { name: words.check }).click();
      const checkbox = page.getByRole("checkbox", { name: words.ending });
      await checkbox.press("Space");
      await expect(checkbox).not.toBeChecked();
      await expect(
        page.getByText(words.omitted, { exact: true }),
      ).toBeVisible();
      await capture(page, locale, "03-chapters");
      await page.getByRole("button", { name: words.back, exact: true }).click();
      await page
        .getByRole("button", { name: words.leave, exact: true })
        .click();
      await page
        .getByRole("button", { name: words.entry, exact: true })
        .click();
      await page.locator('input[type="file"]').setInputFiles({
        name: "harbour.txt",
        mimeType: "text/plain",
        buffer: Buffer.from(source[locale]),
      });
      await page.getByRole("button", { name: words.read }).click();
      await page.getByRole("button", { name: words.check }).click();
      await expect(
        page.getByRole("checkbox", { name: words.ending }),
      ).not.toBeChecked();
      await page.getByRole("button", { name: words.report }).click();
      const before = await page.request.get(`${path}/scenes`);
      await expect(before).toBeOK();
      expect(await before.json()).toEqual([]);
      await capture(page, locale, "04-report");
      const downloading = page.waitForEvent("download");
      await page.getByRole("button", { name: words.download }).click();
      expect((await downloading).suggestedFilename()).toMatch(/\.txt$/u);
      await page.getByRole("button", { name: words.position }).click();
      await expect(
        page.getByRole("table", { name: words.plan }).getByRole("row"),
      ).toHaveCount(2);
      await capture(page, locale, "05-position");
      let firstReceipt: components["schemas"]["ImportedManuscript"] | undefined;
      let replayReceipt:
        components["schemas"]["ImportedManuscript"] | undefined;
      await page.route(`**${path}/manuscript-import`, async (route) => {
        if (route.request().method() !== "POST") return route.continue();
        const response = await route.fetch();
        await expect(response).toBeOK();
        const receipt =
          (await response.json()) as components["schemas"]["ImportedManuscript"];
        if (!firstReceipt) {
          firstReceipt = receipt;
          return route.abort("failed");
        }
        replayReceipt = receipt;
        await route.fulfill({ response });
      });
      await page
        .getByRole("button", { name: words.confirm, exact: true })
        .click();
      await expect(
        page.getByRole("button", { name: words.recover, exact: true }),
      ).toBeEnabled();
      expect(firstReceipt?.scene_ids).toHaveLength(1);
      await capture(page, locale, "08-lost-answer");
      await page
        .getByRole("button", { name: words.recover, exact: true })
        .click();
      await expect(
        page.getByRole("heading", { name: words.done }),
      ).toBeVisible();
      expect(replayReceipt).toEqual(firstReceipt);
      await expect(page.getByRole("table").getByRole("row")).toHaveCount(2);
      const after = await page.request.get(`${path}/scenes`);
      await expect(after).toBeOK();
      const scenes =
        (await after.json()) as components["schemas"]["SceneSummary"][];
      expect(scenes).toHaveLength(1);
      expect(scenes[0]?.chosen_version_id).toBeTruthy();
      await capture(page, locale, "06-done");
      await page
        .getByRole("button", { name: words.back, exact: true })
        .last()
        .click();
      await page.getByRole("button", { name: words.menu, exact: true }).click();
      await page
        .getByRole("menuitem", { name: words.entry, exact: true })
        .click();
      await expect(
        page.getByRole("region", { name: words.earlier }),
      ).toBeVisible();
      await capture(page, locale, "09-earlier-imports");
      await page
        .getByRole("button", { name: words.remove, exact: true })
        .click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await capture(page, locale, "07-remove");
      await page.getByRole("button", { name: words.removeConfirm }).click();
      await expect(page.getByText(words.removed)).toBeVisible();
      expect(failures).toEqual([]);
    } finally {
      await expect(await page.request.delete(path)).toBeOK();
      await page.request.patch("/api/me", { data: { locale: "en" } });
    }
  });
}
