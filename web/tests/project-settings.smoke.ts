import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    discardDraft: "Discard these changes?",
    keepEditing: "Keep editing",
    title: "Project settings",
    name: "Project name",
    draft: "Rule",
    save: "Save settings",
    create: "Add rule",
    edit: "Edit",
    saveRule: "Save rule",
    delete: "Delete",
    restore: "Restore",
    trash: "Recently deleted",
    theme: "Theme",
    conflict: "Discard my draft and keep the current version",
    project: "A garden above the city",
    changed: "The rooftop garden",
    originalTheme: "A quiet place in a growing city",
    editedTheme: "Who is welcome in a shared garden",
    remoteTheme: "A city learns to catch its rain",
    rules: [
      {
        text: "Only the caretaker knows how to open the roof hatch.",
        applies_to: "knowledge",
      },
      {
        text: "The rain barrels stay empty through the first dry week.",
        applies_to: "setting",
      },
      {
        text: "Each change in the garden should come from an earlier decision.",
        applies_to: null,
      },
    ],
    newRule: "The night guard makes one round at dusk.",
  },
  "zh-CN": {
    discardDraft: "放弃这些修改？",
    keepEditing: "继续编辑",
    title: "项目设置",
    name: "项目名称",
    draft: "规则",
    save: "保存设置",
    create: "添加规则",
    edit: "编辑",
    saveRule: "保存规则",
    delete: "删除",
    restore: "恢复",
    trash: "最近删除",
    theme: "主题",
    conflict: "舍弃我的草稿，保留当前版本",
    project: "街区楼顶的花园",
    changed: "屋顶上的小花园",
    originalTheme: "在扩张的城市里留一处安静角落",
    editedTheme: "谁能在共用的花园里占一小块地方",
    remoteTheme: "一座城学会接住落下的雨",
    rules: [
      { text: "只有管理员知道怎么打开通往屋顶的门。", applies_to: "knowledge" },
      {
        text: "第一个无雨周结束前，接雨的木桶都是空的。",
        applies_to: "setting",
      },
      {
        text: "花园里的每个变化都要能追溯到前面做过的决定。",
        applies_to: null,
      },
    ],
    newRule: "夜班保安在天黑时巡楼一次。",
  },
} as const;

async function capture(page: Page, name: string, state: string) {
  const directory = process.env.INKSTAGE_SETTINGS_SCREENSHOTS;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({
    path: join(directory, `${name}-${state}.png`),
    fullPage: true,
  });
}

for (const locale of ["en", "zh-CN"] as const) {
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
  ] as const) {
    const size = `${locale}-${width}x${height}`;
    test(`edits project settings and rules on SQLite at ${size}`, async ({
      page,
    }) => {
      const email = process.env.INKSTAGE_SMOKE_EMAIL;
      const password = process.env.INKSTAGE_SMOKE_PASSWORD;
      if (!email || !password)
        throw new Error("Smoke account was not configured.");
      const words = labels[locale];
      await expect(
        await page.request.post("/api/auth/login", {
          data: { email, password },
        }),
      ).toBeOK();
      await expect(
        await page.request.patch("/api/me", { data: { locale } }),
      ).toBeOK();
      let projectId: string | undefined;
      try {
        const created = await page.request.post("/api/projects", {
          data: { name: words.project, writing_language: locale },
        });
        await expect(created).toBeOK();
        const { id } =
          (await created.json()) as components["schemas"]["ProjectOutput"];
        projectId = id;
        const api = `/api/projects/${id}`;
        const settings: components["schemas"]["ProjectSettings"] = {
          schema_version: 2,
          theme: words.originalTheme,
          genres: ["literary", "mystery"],
          tags: locale === "en" ? ["garden", "neighbors"] : ["花园", "邻里"],
          target_forms: ["novel", "audio_drama"],
          rigour: { logic: "high", setting: "medium" },
        };
        await expect(
          await page.request.put(`${api}/settings`, { data: settings }),
        ).toBeOK();
        for (const rule of words.rules) {
          await expect(
            await page.request.post(`${api}/rules`, { data: rule }),
          ).toBeOK();
        }
        await page.setViewportSize({ width, height });
        await page.goto(`/p/${id}/settings`);
        await expect(
          page.getByRole("heading", { name: words.title }),
        ).toBeVisible();
        await expect(page.getByRole("banner")).toHaveCSS("height", "66px");
        const name = page.getByRole("textbox", { name: words.name });
        await expect(name).toHaveValue(words.project);
        for (const rule of words.rules)
          await expect(page.getByText(rule.text)).toBeVisible();
        await capture(page, size, "settings");
        await name.fill(words.changed);
        await page.reload();
        await expect(
          page.getByRole("textbox", { name: words.name }),
        ).toHaveValue(words.changed);
        await page.getByRole("button", { name: words.save }).click();
        await expect(
          page.getByRole("banner").getByText(words.changed),
        ).toBeVisible();

        const theme = page.getByRole("textbox", { name: words.theme });
        await theme.fill(words.editedTheme);
        const other = await page.context().newPage();
        try {
          await other.goto(`/p/${id}/settings`);
          await other
            .getByRole("textbox", { name: words.theme })
            .fill(words.remoteTheme);
          const saved = other.waitForResponse(
            (response) =>
              new URL(response.url()).pathname === `${api}/settings` &&
              response.request().method() === "PUT",
          );
          await other.getByRole("button", { name: words.save }).click();
          expect((await saved).ok()).toBe(true);
        } finally {
          await other.close();
        }
        await page.getByRole("button", { name: words.save }).press("Enter");
        const dialog = page.getByRole("dialog");
        await expect(dialog.getByText(words.remoteTheme)).toBeVisible();
        await capture(page, size, "conflict");
        await dialog.getByRole("button", { name: words.conflict }).click();
        await expect(dialog).toBeHidden();
        await expect(theme).toHaveValue(words.remoteTheme);

        const existing = page
          .getByRole("listitem")
          .filter({ hasText: words.rules[0].text });
        await existing.getByRole("link", { name: words.edit }).press("Enter");
        await expect(
          dialog.getByRole("textbox", { name: words.draft }),
        ).toHaveValue(words.rules[0].text);
        await capture(page, size, "edit-rule");
        await page.keyboard.press("Escape");
        await expect(dialog).toBeHidden();
        await page.getByRole("link", { name: words.create }).press("Enter");
        await dialog
          .getByRole("textbox", { name: words.draft })
          .fill(words.newRule);
        await capture(page, size, "add-rule");
        await page.keyboard.press("Escape");
        const discard = page.getByRole("dialog", { name: words.discardDraft });
        await expect(discard).toBeVisible();
        await capture(page, size, "discard-rule-draft");
        await discard.getByRole("button", { name: words.keepEditing }).click();
        await expect(
          dialog.getByRole("textbox", { name: words.draft }),
        ).toHaveValue(words.newRule);
        await dialog.getByRole("button", { name: words.saveRule }).click();
        await expect(dialog).toBeHidden();
        const row = page
          .getByRole("listitem")
          .filter({ hasText: words.newRule });
        await row.getByRole("button", { name: words.delete }).click();
        await expect(dialog).toBeVisible();
        await capture(page, size, "delete-rule");
        await dialog.getByRole("button", { name: words.delete }).press("Enter");
        await expect(row).toHaveCount(0);
        await page.getByRole("link", { name: words.trash }).click();
        const restore = page.getByRole("button", { name: words.restore });
        await expect(restore).toBeVisible();
        await capture(page, size, "deleted-rules");
        await restore.press("Enter");
        await expect(restore).toBeHidden();
      } finally {
        await page.request.patch("/api/me", { data: { locale: "en" } });
        if (projectId) {
          await expect(
            await page.request.delete(`/api/projects/${projectId}`),
          ).toBeOK();
        }
      }
    });
  }
}
