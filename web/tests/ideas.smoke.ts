import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    heading: "Idea pool",
    empty: "No kept ideas",
    capture: "Capture an idea",
    draft: "New idea",
    text: "A paper kite lands on the glass roof.",
    convert: "Turn into an unplaced node",
    create: "Create unplaced node",
    typed: "The caretaker keeps a notebook of every bird that visits.",
    samples: [
      {
        text: "A sparrow steals the brass key from a flowerpot.",
        tags: ["birds", "keys"],
      },
      {
        text: "The rain gauge fills before the garden paths get wet.",
        tags: ["weather"],
      },
      {
        text: "A sunflower turns toward the stairwell light.",
        tags: ["garden", "light"],
      },
    ],
    delete: "Delete idea",
    trash: "Recently deleted",
    restore: "Restore idea",
    emptyTrash: "No recently deleted ideas",
    discardDraft: "Discard these changes?",
    keepEditing: "Keep editing",
  },
  "zh-CN": {
    heading: "点子池",
    empty: "还没有保留的点子",
    capture: "记点子",
    draft: "记个点子",
    text: "一只纸风筝落在玻璃顶上。",
    convert: "转为未安放节点",
    create: "创建未安放节点",
    typed: "园丁有一本旧笔记，记着每只来过屋顶的小鸟。",
    samples: [
      { text: "一只麻雀从花盆里叼走了铜钥匙。", tags: ["小鸟", "钥匙"] },
      { text: "花园小路还干着，雨量筒已经满了。", tags: ["天气"] },
      { text: "有一株向日葵朝楼梯口的灯转了过去。", tags: ["花园", "灯光"] },
    ],
    delete: "删除点子",
    trash: "最近删除",
    restore: "恢复点子",
    emptyTrash: "最近没有删除的点子",
    discardDraft: "放弃这些修改？",
    keepEditing: "继续编辑",
  },
};

async function captureState(page: Page, prefix: string, state: string) {
  const directory = process.env.INKSTAGE_IDEAS_SCREENSHOTS;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({
    path: join(directory, `${prefix}-${state}.png`),
    fullPage: true,
  });
}

for (const locale of ["en", "zh-CN"] as const) {
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
  ] as const) {
    const name = `${locale}-${width}x${height}`;
    test(`uses the idea pool against SQLite at ${name}`, async ({ page }) => {
      const email = process.env.INKSTAGE_SMOKE_EMAIL;
      const password = process.env.INKSTAGE_SMOKE_PASSWORD;
      if (!email || !password)
        throw new Error("Smoke account was not configured.");
      const text = labels[locale];
      await expect(
        await page.request.post("/api/auth/login", {
          data: { email, password },
        }),
      ).toBeOK();
      await expect(
        await page.request.patch("/api/me", { data: { locale } }),
      ).toBeOK();
      const project = await page.request.post("/api/projects", {
        data: {
          name: locale === "en" ? "A garden above the city" : "屋顶上的花园",
          writing_language: locale,
        },
      });
      await expect(project).toBeOK();
      const { id } =
        (await project.json()) as components["schemas"]["ProjectOutput"];
      const path = `/p/${id}/ideas`;
      const api = `/api/projects/${id}`;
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
      try {
        await page.setViewportSize({ width, height });
        await page.goto(path);
        await expect(
          page.getByRole("heading", { name: text.heading }),
        ).toBeVisible();
        await expect(page.getByText(text.empty, { exact: true })).toBeVisible();
        await captureState(page, name, "empty");
        for (const sample of text.samples) {
          await expect(
            await page.request.post(`${api}/ideas`, { data: sample }),
          ).toBeOK();
        }
        await page.goto(`/p/${id}`);
        const open = page
          .getByRole("banner")
          .getByRole("button", { name: text.capture });
        await open.click();
        const dialog = page.getByRole("dialog");
        const draft = dialog.getByRole("textbox", { name: text.draft });
        await expect(draft).toBeFocused();
        await draft.fill(text.text);
        await draft.dispatchEvent("compositionstart");
        await draft.press("Enter");
        await expect(dialog).toBeVisible();
        await draft.dispatchEvent("compositionend");
        await draft.fill(text.text);
        await captureState(page, name, "capture");
        await draft.press("Escape");
        const discard = page.getByRole("dialog", { name: text.discardDraft });
        await expect(discard).toBeVisible();
        await captureState(page, name, "discard-draft");
        await discard.getByRole("button", { name: text.keepEditing }).click();
        await expect(draft).toHaveValue(text.text);
        await draft.press("Enter");
        await expect(dialog).toBeHidden();
        await expect(open).toBeFocused();
        await page.goto(path);
        await expect(page.getByText(text.text, { exact: true })).toBeVisible();
        for (const sample of text.samples) {
          await expect(
            page.getByText(sample.text, { exact: true }),
          ).toBeVisible();
        }
        await page.getByRole("textbox", { name: text.draft }).fill(text.typed);
        await page.reload();
        await expect(
          page.getByRole("textbox", { name: text.draft }),
        ).toHaveValue(text.typed);
        await expect(page.getByText(text.text, { exact: true })).toBeVisible();
        for (const sample of text.samples) {
          await expect(
            page.getByText(sample.text, { exact: true }),
          ).toBeVisible();
          for (const tag of sample.tags) {
            await expect(
              page.getByRole("button", { name: tag, exact: true }),
            ).toBeVisible();
          }
        }
        await captureState(page, name, "loaded");
        const row = page.getByRole("listitem").filter({ hasText: text.text });
        await row.getByRole("button", { name: text.convert }).press("Enter");
        await expect(dialog).toBeVisible();
        await captureState(page, name, "conversion");
        await dialog.getByRole("button", { name: text.create }).click();
        await expect(dialog).toBeHidden();
        const outline = await page.request.get(`${api}/outline/nodes`);
        await expect(outline).toBeOK();
        const { unplaced } =
          (await outline.json()) as components["schemas"]["OutlineTree"];
        expect(unplaced.map((node) => node.title)).toEqual([text.text]);
        await row.getByRole("button", { name: text.delete }).click();
        await expect(dialog).toBeVisible();
        await captureState(page, name, "delete");
        await dialog.getByRole("button", { name: text.delete }).press("Enter");
        await expect(row).toHaveCount(0);
        await page.getByRole("link", { name: text.trash }).click();
        const restore = page.getByRole("button", { name: text.restore });
        await expect(restore).toBeVisible();
        await captureState(page, name, "trash");
        await restore.press("Enter");
        await expect(
          page.getByText(text.emptyTrash, { exact: true }),
        ).toBeVisible();
        expect(violations).toEqual([]);
      } finally {
        await page.request.patch("/api/me", { data: { locale: "en" } });
      }
    });
  }
}
